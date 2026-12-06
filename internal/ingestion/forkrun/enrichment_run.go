package forkrun

import (
	"context"
	"errors"
	"slices"
	"time"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkindex"
)

// enrichmentNow is the enrichment rows' clock; tests replace it.
var enrichmentNow = time.Now

// retryLockConflicts runs a record transaction, retried on a lock conflict
// (dao.RetryLockConflicts); the lock-order pin runs it once, so a wrong order
// shows as a conflict instead of a retry.
var retryLockConflicts = dao.RetryLockConflicts

// What Claim found.
const (
	// EnrichmentClaimed: the row is now at 0.01 with one more execution; this
	// delivery runs it.
	EnrichmentClaimed = "claimed"
	// EnrichmentDuplicate: the row is terminal (1 or -1), or another claim took
	// it; the delivery is a duplicate.
	EnrichmentDuplicate = "duplicate"
	// EnrichmentUnpublished: the row is not published yet; the sweep owns it.
	EnrichmentUnpublished = "unpublished"
	// EnrichmentStale: the document is no longer the row's parse; the row is now
	// -1 "abandoned: reparsed".
	EnrichmentStale = "stale"
	// EnrichmentReconciled: the document already carries the row's expected
	// version; the row is done without a run (design §7.3).
	EnrichmentReconciled = "reconciled"
	// EnrichmentInterrupted: the row was left at 0.01 by an execution that
	// wrote no terminal state; it now waits, interrupted (design §5.3 rule 6).
	EnrichmentInterrupted = "interrupted"
	// EnrichmentGated: a resource the row declares has an open hold whose
	// trial is another row; the row now waits on it without an execution
	// (design §5.3 rule 2).
	EnrichmentGated = "gated"
	// EnrichmentForeign: the row was re-armed for another process's identity
	// (code review r1 F3); this one leaves it untouched and nacks, so the
	// identity's own process runs it.
	EnrichmentForeign = "foreign"
)

// claimedProgress is a claimed row's progress ("enrichment started").
const claimedProgress = 0.01

// claimReconciledMessage is the message of a row Claim found already done
// (the sweep's reconcile writes its own).
const claimReconciledMessage = "done at claim: the document already carries the expected version"

// Claim takes a published row for this delivery under the document's run
// lease (unit 4 design §6), in this order: a terminal row is a duplicate; an
// unpublished one is the sweep's; a row whose document is no longer its parse
// is abandoned; a row whose document carries its expected version is done; a
// row left at 0.01 waits, interrupted, at the cost of the time since its
// claim; a row declaring a resource with an open hold of another trial waits
// on it; a row re-armed for another identity than childIdentity's is
// foreign; otherwise the row is claimed: executions + 1, retry_count the fence
// token, begin_at now, its declared keys recorded. Claim is the only start of
// a run.
func (r EnrichmentRows) Claim(ctx context.Context, id string, declared []string, childIdentity string) (*entity.Task, EnrichmentVerdict, string, error) {
	row, v, err := r.Get(ctx, id)
	if err != nil {
		return nil, v, "", err
	}
	if row.Progress < 0 || row.Progress >= 1 {
		return row, v, EnrichmentDuplicate, nil
	}
	if !v.Published {
		return row, v, EnrichmentUnpublished, nil
	}
	live, err := r.LiveDocument(ctx, row.DocID)
	if err != nil {
		return nil, v, "", err
	}
	db := r.DB.WithContext(ctx)
	if !current(live, v) {
		return row, v, EnrichmentStale, writeTerminal(db, id, v, -1, "abandoned: reparsed", EnrichmentAbandoned, nil, 0)
	}
	if live.Version == v.ExpectedVersion {
		return row, v, EnrichmentReconciled, writeTerminal(db, id, v, 1, claimReconciledMessage, "", nil, 0)
	}
	now := enrichmentNow()
	if row.Progress > 0 {
		cost := 0.0
		if row.BeginAt != nil {
			cost = max(now.Sub(*row.BeginAt).Seconds(), 0)
		}
		w := v
		w.FailedSeconds += cost
		w.Cause, w.Code, w.Lane = EnrichmentWaiting, "", nil
		w.Wait = &EnrichmentWait{Class: WaitInterrupted, LastEnd: now.UnixMilli(), Since: now.UnixMilli()}
		// Claim is no handler write: the row's own 0.01 is the predicate (a row
		// claimed before this build carries another retry_count).
		applied, err := updateRow(db, id, "progress = ?", []any{claimedProgress}, -1,
			"waiting: the previous execution ended without a terminal write", w)
		if err != nil || !applied {
			return row, v, EnrichmentDuplicate, err
		}
		return row, w, EnrichmentInterrupted, nil
	}
	if !identityOwned(v.rearmFor(), childIdentity) {
		return row, v, EnrichmentForeign, nil
	}
	if len(declared) == 0 {
		declared = v.declared()
	}
	held, err := openHolds(db, declared)
	if err != nil {
		return nil, v, "", err
	}
	for _, hold := range held {
		if hold.TrialRow == id {
			continue
		}
		w := v
		w.Resources, w.Cause, w.Code, w.Lane = declared, EnrichmentWaiting, "", nil
		w.Wait = &EnrichmentWait{Class: WaitUnavailable, Resource: hold.Resource, LastEnd: now.UnixMilli(), Since: now.UnixMilli()}
		applied, err := updateRow(db, id, "progress = 0", nil, -1, "waiting: "+hold.Resource+" is held (one trial at a time)", w)
		if err != nil || !applied {
			return row, v, EnrichmentDuplicate, err
		}
		return row, w, EnrichmentGated, nil
	}
	c := v
	c.Executions++
	c.Resources = declared
	verdict, err := encodeVerdict(c)
	if err != nil {
		return nil, v, "", err
	}
	result := db.Model(&entity.Task{}).Where("id = ? AND progress = 0", id).
		Updates(map[string]any{"progress": claimedProgress, "progress_msg": now.Format("15:04:05") + " enrichment started", "begin_at": now,
			"retry_count": fenceToken(c.Executions), "chunk_ids": verdict})
	if result.Error != nil {
		return nil, v, "", result.Error
	}
	if result.RowsAffected == 0 {
		return row, v, EnrichmentDuplicate, nil
	}
	row.Progress, row.BeginAt, row.RetryCount = claimedProgress, &now, fenceToken(c.Executions)
	return row, c, EnrichmentClaimed, nil
}

// updateRow writes progress, message and verdict where id and the predicate
// hold; it reports whether a row changed.
func updateRow(db *gorm.DB, id, predicate string, args []any, progress float64, msg string, v EnrichmentVerdict) (bool, error) {
	verdict, err := encodeVerdict(v)
	if err != nil {
		return false, err
	}
	result := db.Model(&entity.Task{}).Where("id = ? AND "+predicate, append([]any{id}, args...)...).
		Updates(map[string]any{"progress": progress, "progress_msg": msg, "chunk_ids": verdict})
	return result.RowsAffected > 0, result.Error
}

// EnrichmentTerminal is a run's terminal write (ClassifyEnrichment): progress
// 1, -1 or 0 (Requeue: the settings changed, the row is queued unpublished
// with the live generation); the message; the cause; on failed or refused the
// code and the identity it failed under (Identity, set by the handler); on
// waiting its class and the hold key (Resource); the lane; the run's
// duration; and what the run proved of its resources (Evidence by hold key).
type EnrichmentTerminal struct {
	Progress float64
	Message  string
	Cause    string
	Code     string
	Identity string
	Class    string
	Resource string
	Lane     *EnrichmentLane
	Duration float64
	Requeue  bool
	Evidence map[string]forkindex.ResourceCall
}

// errFenced rolls back a handler write whose claim was replaced.
var errFenced = errors.New("fork enrichment: the row's claim was replaced")

// handlerFence is the predicate of every handler write (unit 4 design §3.2):
// the row is still claimed by this execution.
func handlerFence(v EnrichmentVerdict) (string, []any) {
	return "progress = ? AND retry_count = ?", []any{claimedProgress, fenceToken(v.Executions)}
}

// Finish writes the run's terminal state and its resources' records in one
// transaction (unit 4 design §5.2, review r2 R2-4): the task row first, under
// the handler fence (another claim took the row: nothing is written, false
// returned), then the records of every key the run touches, locked in key
// order after an upsert that creates the missing ones. A lock conflict
// retries the whole transaction (retryLockConflicts).
func (r EnrichmentRows) Finish(ctx context.Context, row *entity.Task, v EnrichmentVerdict, t EnrichmentTerminal) (bool, error) {
	db := r.DB.WithContext(ctx)
	next, progress := finishedVerdict(v, t)
	if t.Requeue {
		settings, vision, err := r.generationsOf(ctx, row.DocID)
		if err != nil {
			return false, err
		}
		next.SettingsGeneration, next.VisionGeneration = settings, vision
	}
	keys := holdKeys(v, t)
	applied := false
	err := retryLockConflicts(ctx, "fork enrichment finish", func() error {
		applied = false
		// The upsert runs before the transaction (no gap lock inside it) and is
		// retried with it.
		if err := ensureHolds(db, keys); err != nil {
			return err
		}
		return db.Transaction(func(tx *gorm.DB) error {
			verdict, err := encodeVerdict(next)
			if err != nil {
				return err
			}
			predicate, args := handlerFence(v)
			updates := map[string]any{"progress": progress, "progress_msg": t.Message, "chunk_ids": verdict}
			if t.Requeue {
				updates["vision_generation"] = next.VisionGeneration
			}
			if t.Duration > 0 {
				updates["process_duration"] = t.Duration
			}
			result := tx.Model(&entity.Task{}).Where("id = ? AND "+predicate, append([]any{row.ID}, args...)...).Updates(updates)
			if result.Error != nil {
				return result.Error
			}
			if result.RowsAffected == 0 {
				return errFenced
			}
			if err := applyHolds(tx, keys, row, t, enrichmentNow()); err != nil {
				return err
			}
			applied = true
			return nil
		})
	})
	if errors.Is(err, errFenced) {
		return false, nil
	}
	return applied, err
}

// finishedVerdict is the row's verdict after the run and its progress.
func finishedVerdict(v EnrichmentVerdict, t EnrichmentTerminal) (EnrichmentVerdict, float64) {
	next := v
	next.Cause, next.Code, next.Lane, next.Wait = t.Cause, "", t.Lane, nil
	if !t.Requeue && t.Cause != EnrichmentWaiting {
		// A run under the re-arm's identity ended with an outcome: the re-arm
		// is spent (F3). A run that waits or is handed back has none, so the
		// row stays the identity's.
		next.Rearm = nil
	}
	switch {
	case t.Requeue:
		next.Published, next.Cause = false, ""
		return next, 0
	case t.Progress == 1:
		next.Cause, next.FailedSeconds = "", 0
		return next, 1
	case t.Cause == EnrichmentWaiting:
		now := enrichmentNow().UnixMilli()
		next.FailedSeconds += t.Duration
		next.Wait = &EnrichmentWait{Class: t.Class, Resource: t.Resource, LastEnd: now, Since: now}
	case t.Cause == EnrichmentFailed || t.Cause == EnrichmentRefused:
		next.Code = t.Code
		if t.Identity != "" && !slices.Contains(next.Tried, t.Identity) {
			next.Tried = append(slices.Clone(next.Tried), t.Identity)
		}
	}
	return next, -1
}

// HandBack writes a row whose run stopped with the ingestor (its lease still
// held) back to queued, under the handler fence, so the next delivery runs
// it at once instead of finding an interrupted 0.01 row (unit 4 design §6).
func (r EnrichmentRows) HandBack(ctx context.Context, id string, v EnrichmentVerdict) (bool, error) {
	predicate, args := handlerFence(v)
	return updateRow(r.DB.WithContext(ctx), id, predicate, args, 0, "queued: handed back at the ingestor's shutdown", v)
}

// holdKeys are the record keys a finish touches: the row's declared keys, the
// key it failed on, and the keys the run proved.
func holdKeys(v EnrichmentVerdict, t EnrichmentTerminal) []string {
	keys := slices.Clone(v.declared())
	if t.Cause == EnrichmentWaiting && t.Class == WaitUnavailable && t.Resource != "" {
		keys = append(keys, t.Resource)
	}
	for key := range t.Evidence {
		keys = append(keys, key)
	}
	slices.Sort(keys)
	return slices.Compact(keys)
}

// ensureHolds creates the missing records with an upsert that leaves an
// existing record unchanged, before any record is locked (review r2 R2-4: a
// locking read of an absent key takes a gap lock, two first finishes would
// then deadlock on their inserts).
func ensureHolds(db *gorm.DB, keys []string) error {
	if len(keys) == 0 {
		return nil
	}
	rows := make([]entity.ForkResourceHold, len(keys))
	for i, key := range keys {
		rows[i] = entity.ForkResourceHold{Resource: key}
	}
	return db.Clauses(clause.OnConflict{DoNothing: true}).Create(&rows).Error
}

// lockHolds reads the records of keys for update, in key order.
func lockHolds(tx *gorm.DB, keys []string) ([]entity.ForkResourceHold, error) {
	var holds []entity.ForkResourceHold
	err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).Where("resource IN ?", keys).Order("resource").Find(&holds).Error
	return holds, err
}

// openHolds reads, without a lock, the open records among keys.
func openHolds(db *gorm.DB, keys []string) ([]entity.ForkResourceHold, error) {
	var holds []entity.ForkResourceHold
	err := db.Where("resource IN ? AND open = ?", keys, true).Order("resource").Find(&holds).Error
	return holds, err
}

// applyHolds applies a finished run to its records (unit 4 design §5.3), under
// their locks: rule 1 on the key it failed on, rule 4 on the keys it proved,
// rule 5 (a trial frees its slot whatever it proved).
func applyHolds(tx *gorm.DB, keys []string, row *entity.Task, t EnrichmentTerminal, now time.Time) error {
	if len(keys) == 0 {
		return nil
	}
	holds, err := lockHolds(tx, keys)
	if err != nil {
		return err
	}
	for i := range holds {
		h := holds[i]
		failedOn := t.Cause == EnrichmentWaiting && t.Class == WaitUnavailable && t.Resource == h.Resource
		if failedOn {
			failHold(&h, row.DocID, t.Duration, now)
		} else if proof, ok := t.Evidence[h.Resource]; ok {
			proveHold(&h, row.ID, proof)
		}
		if h.TrialRow == row.ID {
			h.TrialRow = ""
		}
		if h != holds[i] {
			if err := tx.Save(&h).Error; err != nil {
				return err
			}
		}
	}
	return nil
}

// failHold is rule 1: a run of document doc failed on the record's resource
// at the cost of d seconds. An open hold adds the cost; a closed one keeps the
// document as its suspect, or opens when another document is the suspect:
// two documents failed on the resource with no answer between them.
func failHold(h *entity.ForkResourceHold, doc string, d float64, now time.Time) {
	ms := now.UnixMilli()
	switch {
	case h.Open:
		h.FailedSeconds += d
	case h.SuspectDoc == "" || h.SuspectDoc == doc:
		if h.SuspectDoc == "" {
			h.FailedSeconds, h.Since = 0, ms
		}
		h.SuspectDoc = doc
		h.FailedSeconds += d
	default:
		h.Open, h.SuspectDoc, h.TrialRow, h.Since = true, "", "", ms
		h.FailedSeconds += d
	}
	h.LastEnd = ms
}

// proveHold is rule 4: the run's last answer of the resource after the
// episode began (review r2 R2-2) clears a suspect; an open hold closes only
// on its own trial's answer to a call beyond the bind (R2-3).
func proveHold(h *entity.ForkResourceHold, rowID string, proof forkindex.ResourceCall) {
	switch {
	case !h.Open && h.SuspectDoc != "" && proof.Any.UnixMilli() > h.Since:
		h.SuspectDoc, h.FailedSeconds, h.Since = "", 0, 0
	case h.Open && h.TrialRow == rowID && proof.Work.UnixMilli() > h.Since:
		h.Open, h.SuspectDoc, h.FailedSeconds, h.Since, h.TrialRow = false, "", 0, 0, ""
	}
}
