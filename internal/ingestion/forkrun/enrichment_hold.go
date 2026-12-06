package forkrun

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"sync/atomic"
	"time"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"

	"ragflow/internal/common"
	"ragflow/internal/entity"
)

// release re-queues a waiting row under the document's run lease (unit 4
// design §5.3 rule 3): its own yield is due, and for every key it declares the
// record is closed, or it is open, its trial is not live, its own yield is due
// and this row heads the trial queue of that key (trialHead). The row then
// becomes the trial of every open record it needs, all in one transaction
// that locks the row first and then the records in key order (review r2
// R2-4); the wake-up is published before (a delivery during the transaction
// meets the run lease and is redelivered).
func (r EnrichmentRows) release(ctx context.Context, publisher TaskPublisher, s EnrichmentSweep, row *entity.Task, v EnrichmentVerdict,
	now time.Time) (string, error) {
	if !waitingDue(v, now) {
		return EnrichmentStillWaiting, nil
	}
	db := r.DB.WithContext(ctx)
	declared := v.declared()
	if err := ensureHolds(db, declared); err != nil {
		return "", err
	}
	open, err := openHolds(db, declared)
	if err != nil {
		return "", err
	}
	for _, h := range open {
		ok, err := trialFree(db, h, row.ID, now)
		if err != nil || !ok {
			return EnrichmentStillWaiting, err
		}
		head, err := r.trialHead(ctx, s, h.Resource, now)
		if err != nil || head != row.ID {
			return EnrichmentStillWaiting, err
		}
	}
	settings, vision, err := r.generationsOf(ctx, row.DocID)
	if err != nil {
		return "", err
	}
	if err := publisher.PublishTaskMessage(common.TaskSubject, common.TaskMessage{TaskID: row.ID, TaskType: common.TaskTypeForkEnrichment}); err != nil {
		return "", fmt.Errorf("publish enrichment row %s: %w", row.ID, err)
	}
	q := v
	q.SettingsGeneration, q.VisionGeneration, q.Published, q.Cause, q.Code, q.Lane, q.Wait = settings, vision, true, "", "", nil, nil
	verdict, err := encodeVerdict(q)
	if err != nil {
		return "", err
	}
	released := false
	err = retryLockConflicts(ctx, "fork enrichment release", func() error {
		released = false
		return db.Transaction(func(tx *gorm.DB) error {
			var locked []entity.Task
			if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).Where("id = ? AND progress = -1 AND chunk_ids = ?", row.ID,
				stringValue(row.ChunkIDs)).Find(&locked).Error; err != nil || len(locked) == 0 {
				return err
			}
			holds, err := lockHolds(tx, declared)
			if err != nil {
				return err
			}
			for i := range holds {
				h := holds[i]
				if !h.Open {
					continue
				}
				ok, err := trialFree(tx, h, row.ID, now)
				if err != nil {
					return err
				}
				if !ok {
					// Another release took the slot since the check: roll back every
					// slot this transaction took.
					return errNotReleased
				}
				h.TrialRow = row.ID
				if err := tx.Save(&h).Error; err != nil {
					return err
				}
			}
			if err := tx.Model(&entity.Task{}).Where("id = ?", row.ID).Updates(map[string]any{"progress": 0.0,
				"progress_msg": "re-queued: its yield is due", "chunk_ids": verdict, "vision_generation": vision}).Error; err != nil {
				return err
			}
			released = true
			return nil
		})
	})
	if errors.Is(err, errNotReleased) {
		return EnrichmentStillWaiting, nil
	}
	if err != nil || !released {
		return EnrichmentStillWaiting, err
	}
	for _, key := range declared {
		delete(s.heads, key)
	}
	return EnrichmentRequeued, nil
}

// errNotReleased rolls back a release whose slot was taken meanwhile.
var errNotReleased = errors.New("fork enrichment: a resource's trial slot was taken")

// trialFree reports whether an open record can take rowID as its trial: its
// own yield is due and its trial is none, this row, or a row that is not
// queued or claimed any more (a purge or supersede ended it; design §5.2:
// trial_row is never trusted alone).
func trialFree(db *gorm.DB, h entity.ForkResourceHold, rowID string, now time.Time) (bool, error) {
	if !due(now, h.LastEnd, h.FailedSeconds) {
		return false, nil
	}
	if h.TrialRow == "" || h.TrialRow == rowID {
		return true, nil
	}
	var live int64
	err := db.Model(&entity.Task{}).Where("id = ? AND task_type = ? AND progress >= 0 AND progress < 1",
		h.TrialRow, EnrichmentTaskType).Count(&live).Error
	return live == 0, err
}

// trialHead is the row that gets the next trial of key, computed once per key
// per pass (code review r1 F5) and forgotten when the pass releases a row of
// the key.
func (r EnrichmentRows) trialHead(ctx context.Context, s EnrichmentSweep, key string, now time.Time) (string, error) {
	if head, ok := s.heads[key]; ok {
		return head, nil
	}
	head, err := r.trialHeadOf(ctx, key, now, s.skip)
	if err == nil && s.heads != nil {
		s.heads[key] = head
	}
	return head, err
}

// trialHeadScans counts the waiting-row scans of trialHeadOf (the F5 pin).
var trialHeadScans atomic.Int64

// trialHeadOf is the row that gets the next trial of key (review r2 R2-1): the
// first, by the time it entered waiting (then by id), of the waiting rows
// whose own yield is due and that declare key, whatever key they wait on, so
// two open holds cannot each wait for a row the other holds back. A row the
// previous pass could not release (its document's lease held by a parse, a
// failed re-decision) is skipped until a sweep re-decides it, so it cannot
// stall the key's queue (code review r1 F4).
func (r EnrichmentRows) trialHeadOf(ctx context.Context, key string, now time.Time, skip map[string]bool) (string, error) {
	trialHeadScans.Add(1)
	var rows []entity.Task
	if err := r.DB.WithContext(ctx).Select("id", "task_type", "chunk_ids").
		Where("task_type = ? AND progress = -1 AND chunk_ids LIKE ?", EnrichmentTaskType, `%"cause":"`+EnrichmentWaiting+`"%`).
		Find(&rows).Error; err != nil {
		return "", err
	}
	head, since := "", int64(0)
	for i := range rows {
		v, err := DecodeEnrichmentVerdict(&rows[i])
		if err != nil || skip[rows[i].ID] || !waitingDue(v, now) || !slices.Contains(v.declared(), key) {
			continue
		}
		if head == "" || v.Wait.Since < since || (v.Wait.Since == since && rows[i].ID < head) {
			head, since = rows[i].ID, v.Wait.Since
		}
	}
	return head, nil
}
