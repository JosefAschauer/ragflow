//
//  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
//  Licensed under the Apache License, Version 2.0 (the "License");
//  you may not use this file except in compliance with the License.
//  You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
//  Unless required by applicable law or agreed to in writing, software
//  distributed under the License is distributed on an "AS IS" BASIS,
//  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
//  See the License for the specific language governing permissions and
//  limitations under the License.

package knowledge_compile

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"strings"
	"sync"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/entity"
	"ragflow/internal/utility"

	"go.uber.org/zap"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// ErrClaimTokenMismatch is returned by Ack/TouchClaim when the supplied token
// no longer identifies the live claim (another worker took over, or the
// sweeper reclaimed it). The caller must abort without writing.
var ErrClaimTokenMismatch = errors.New("knowledge_compile: claim token mismatch")

// ErrAckIncomplete is returned by Ack when the acknowledged batch would leave
// inflight entries behind (an ack of a strict subset of the claimed batch).
// Nothing changes: the batch stays claimed and is retried from the head.
var ErrAckIncomplete = errors.New("knowledge_compile: inflight not empty after ack")

// notifySubject is the Option E wake-up channel (§11.4): publishers push a
// {dataset_id} payload here after appending to a KB's backlog; workers
// subscribe to wake promptly. It carries no routing payload — MySQL is the
// scheduling truth.
const notifySubject = "notify.kc.workers"

// Dataset compile lifecycle states. Defined in entity so the scheduler, the
// dataset service (status API) and tests share one source of truth.
const (
	DatasetStateIdle      = entity.DatasetStateIdle
	DatasetStatePending   = entity.DatasetStatePending
	DatasetStateRunning   = entity.DatasetStateRunning
	DatasetStateCompleted = entity.DatasetStateCompleted
	DatasetStateFailed    = entity.DatasetStateFailed
)

// maxClaimAttempts is the number of consecutive claims of a dataset that may
// end without a successful Ack. The claim after the last of them moves the row
// to failed instead of claiming (RC-649 A3: N = 3, one budget per dataset).
const maxClaimAttempts = 3

// rearmsFailed reports whether a published event re-arms a failed dataset. Only
// the events that follow a user action do (RC-649 A5); doc_completed is also
// emitted by ordinary re-parse traffic, so it appends without re-arming.
func rearmsFailed(eventType string) bool {
	switch EventType(eventType) {
	case EventTypeDeleted, EventTypeEnabled, EventTypeDisabled:
		return true
	}
	return false
}

// terminalClaimMessage is the error_msg of a dataset that reached the attempt
// cap, keeping the last recorded batch error. A retry keeps the previous
// terminal message until a successful Ack, so its own prefix is stripped first
// and never stacks.
func terminalClaimMessage(lastErr string) string {
	msg := fmt.Sprintf("failed after %d attempts", maxClaimAttempts)
	if rest, ok := strings.CutPrefix(lastErr, msg); ok {
		lastErr = strings.TrimPrefix(rest, ": ")
	}
	if lastErr != "" {
		msg += ": " + lastErr
	}
	return utility.TruncateRunes(msg, 4000)
}

// BacklogEntry is one scheduling unit appended to a KB's backlog (Option E
// §11.4). It carries the doc id plus the original event kind so the consumer
// can re-apply the same tombstone handling as the broker-based design without
// re-reading the queue. The backlog is an ordered log; the last event for a
// given doc (by queue position) wins.
//
// Variants records the compile types (tree/structure/wiki/mindmap) produced by
// the doc-level compile for this doc, so the consumer can group a claimed batch
// into per-variant sub-batches and dispatch each to its own dataset-level
// compile path. TaskTypes preserves the original frontend-facing category for
// each template, so structure sub-kinds such as Graph, Timeline, and PageIndex
// can be logged separately. Both fields are empty (nil) for events published
// before they existed; the consumer falls back to the legacy unified path when
// the fields are absent.
type BacklogEntry struct {
	DocID     string   `json:"doc_id"`
	EventType string   `json:"event_type"`
	Variants  []string `json:"variants,omitempty"`
	TaskTypes []string `json:"task_types,omitempty"`
}

// ClaimResult is returned by Scheduler.Claim: the KB's tenant plus the closed
// batch of entries moved into inflight, and the token identifying this claim.
type ClaimResult struct {
	DatasetID string
	TenantID  string
	Entries   []BacklogEntry
	Token     string
}

// Publisher is the producer-side role (Option E §11.4). It appends a document
// event to the dataset's durable backlog and wakes idle workers. MySQL is the
// system of record; NATS notify is only a best-effort wake-up. Publish is the
// single producer entry point so a publisher never forgets to Notify after
// enqueue (the two are now one atomic call site).
type Publisher interface {
	// Provision ensures the backing store (table + notify subject) exists.

	// Publish records one doc event in the dataset's durable backlog and wakes
	// idle workers. It is transactional so concurrent publishers do not clobber
	// each other's backlog, and it always pairs the append with a notify.
	// variants carries the doc-level compile types (tree/structure/wiki/mindmap)
	// for completed events; taskTypes carries the frontend-facing categories for
	// those templates, including the products removed by deleted events.
	// A failed wake-up after the append is logged, not returned. A nil error
	// means the event is enqueued, or deliberately not enqueued: a scheduler
	// without a database, and the package helpers with no publisher installed
	// or for an unscoped delete (PublishDeleted without variants), return nil
	// without enqueuing.
	// A doc_deleted retracts dataset-level products only: whoever publishes it
	// deletes the document's own rows (source chunks and compiled rows) itself.
	Publish(ctx context.Context, tenantID, datasetID, docID, eventType string, variants, taskTypes []string) error
}

// Claimer is the consumer-side role (Option E §11.5). A cluster of competing
// workers claims closed batches (backlog -> inflight, a move not a copy) per
// dataset, keeps the lease alive while processing, and acks when done. The claim
// is per-KB, so the same dataset is serialized by its single live lease.
type Claimer interface {
	// TryClaim finds a dataset with no live lease and queued work (backlog, or
	// inflight entries an expired lease left behind), claims it atomically, and
	// returns the closed batch. ok is false when there is nothing to claim.
	TryClaim(ctx context.Context) (ClaimResult, bool, error)
	// Claim claims datasetID directly (no batch-size argument; the implementation
	// decides the batch boundary). Leftover inflight entries return to the head
	// of the backlog first, so they are the prefix of the batch, in order.
	// acquired=false when a live lease already holds the row (the race was lost),
	// no entry is queued, the row is failed, or this claim found the attempt
	// budget spent and moved the row to failed.
	Claim(ctx context.Context, datasetID string) (ClaimResult, bool, error)
	// TouchClaim extends the lease while processing (heartbeat). Returns false
	// when the lease is gone (taken over) so the worker must abort.
	TouchClaim(ctx context.Context, datasetID, token string, ttl time.Duration) (bool, error)
	// Ack removes the claimed batch from inflight and clears the claim metadata.
	// An Ack that would leave inflight entries behind returns ErrAckIncomplete
	// and changes nothing.
	Ack(ctx context.Context, datasetID, token string, batch []BacklogEntry) (backlogRemaining int, err error)

	// SetError records a diagnostic message for a failed batch without changing
	// the lifecycle state (the batch is left for retry, so state stays running).
	// It is best-effort for observability. token must be the claim token of the
	// batch that failed: the update only applies while that exact claim is still
	// live, so a stale worker whose lease was reclaimed cannot overwrite the
	// status of the worker that took over.
	SetError(ctx context.Context, datasetID, token, errMsg string) error
	// UpdateProgress records the current batch phase and progress while the
	// claim is live. Updates from a stale worker are ignored by token.
	UpdateProgress(ctx context.Context, datasetID, token string, progress float64, phase, message string) error

	// CancelInflight drops the live claim for a dataset back into the backlog so
	// a rewrite can start from a clean index. The token is intentionally NOT
	// checked: this is the rewrite's authoritative cancel. Workers verify their
	// claim token inside the dataset write lock before every destructive write, so
	// a cancelled worker cannot write after the rebuild clears storage. It is a safe no-op when
	// there is no live lease (the dataset is idle or already drained). The dropped
	// batch returns to the head of the backlog (not deleted) and is claimed first.
	CancelInflight(ctx context.Context, datasetID, token string) error

	// WithDatasetLock executes fn while holding an exclusive per-dataset lock
	// that serializes against both writer side effects and dataset rebuilds
	// (RebuildDataset). It is the synchronization that closes the TOCTOU gap
	// between a worker's claim validation and its destructive write: the caller
	// must compare its claim token and perform the write inside fn. fn
	// runs inside a transaction that holds the dataset row lock for its whole
	// duration (MySQL) or a per-row mutex (Fake), so rebuild and writes are
	// mutually exclusive. claimToken is read under the lock; the caller must not
	// re-read it on a separate connection.
	WithDatasetLock(ctx context.Context, datasetID string, fn func(claimToken string) error) error

	// SubscribeNotify returns a channel of dataset ids pushed by Publish, or nil
	// when the implementation has no push wake-up (callers fall back to polling).
	SubscribeNotify(ctx context.Context) (<-chan string, error)
}

// newScheduler is the production constructor: a MySQL-backed scheduler with an
// optional NATS wake-up. holder identifies this ingestor instance; ttl is the
// claim lease duration. The returned *mysqlScheduler satisfies both Publisher
// and Claimer.
func newScheduler(db *gorm.DB, mq engine.MessageQueue, holder string, ttl time.Duration) *mysqlScheduler {
	if ttl <= 0 {
		ttl = 2 * time.Minute
	}
	return &mysqlScheduler{db: db, mq: mq, holder: holder, leaseTTL: ttl, claimBatchSize: defaultClaimBatch}
}

// ---- MySQL-backed scheduler ----

type mysqlScheduler struct {
	db             *gorm.DB
	mq             engine.MessageQueue
	holder         string
	leaseTTL       time.Duration
	claimBatchSize int
}

// defaultClaimBatch is the closed-batch boundary when Claim is invoked without
// an explicit size (the previous batchSize argument).
const defaultClaimBatch = 32

// appendInflightEntries appends entries to the dataset's inflight queue at
// MAX(queue_position) + 1 onwards. The caller holds the dataset scheduling row
// lock, which the claim takes first, and the fold has emptied inflight before
// it, so the read is stable. The backlog is not allocated this way: it uses the
// row's position counter (appendLocked).
func appendInflightEntries(tx *gorm.DB, datasetID string, entries []entity.KnowledgeCompileEntry) error {
	if len(entries) == 0 {
		return nil
	}
	var lastPosition int64
	if err := tx.Table((entity.KnowledgeCompileInflight{}).TableName()).Where("dataset_id = ?", datasetID).
		Select("COALESCE(MAX(queue_position), 0)").Scan(&lastPosition).Error; err != nil {
		return err
	}
	for i := range entries {
		entries[i].DatasetID = datasetID
		entries[i].QueuePosition = lastPosition + int64(i) + 1
	}
	return tx.Table((entity.KnowledgeCompileInflight{}).TableName()).CreateInBatches(&entries, defaultClaimBatch).Error
}

// applyEnqueueState is the state switch of every backlog append, shared by the
// MySQL and the in-memory scheduler. A running row stays running. A failed row
// is re-armed (pending, attempt budget restarted) only when rearm is set and
// some entry's event type re-arms; otherwise it stays failed. Any other row
// becomes pending.
func applyEnqueueState(state *string, attempts *int, entries []BacklogEntry, rearm bool) {
	switch {
	case *state == DatasetStateFailed:
		if rearm && slices.ContainsFunc(entries, func(e BacklogEntry) bool { return rearmsFailed(e.EventType) }) {
			*state = DatasetStatePending
			*attempts = 0
		}
	case *state != DatasetStateRunning:
		*state = DatasetStatePending
	}
}

// appendLocked is the one backlog allocator. The caller holds the dataset row
// (read FOR UPDATE in tx). The entries take the positions row.LastQueuePosition
// + 1 ... + n in order, the counter moves to the last of them, and the row is
// saved with the state switch. It never reads the backlog's MAX: the counter
// only ever grows, so a claim that deletes backlog rows, or a transaction
// whose read view predates a concurrent append, cannot make a position repeat.
// The migration and the test fixtures keep the counter at or above every
// backlog position.
func appendLocked(tx *gorm.DB, row *entity.KnowledgeCompileDataset, entries []BacklogEntry, rearm bool) error {
	if len(entries) == 0 {
		return nil
	}
	rows := make([]entity.KnowledgeCompileEntry, len(entries))
	for i, e := range entries {
		rows[i] = entity.KnowledgeCompileEntry{
			DatasetID: row.DatasetID, DocID: e.DocID, EventType: e.EventType, Variants: e.Variants, TaskTypes: e.TaskTypes,
			QueuePosition: row.LastQueuePosition + int64(i) + 1,
		}
	}
	if err := tx.Table((entity.KnowledgeCompileBacklog{}).TableName()).CreateInBatches(&rows, defaultClaimBatch).Error; err != nil {
		return err
	}
	row.LastQueuePosition += int64(len(entries))
	applyEnqueueState(&row.State, &row.ClaimAttempts, entries, rearm)
	return tx.Save(row).Error
}

// foldInflightToHead moves the dataset's inflight entries to the head of the
// backlog, in their order, ahead of every backlog entry: with P the largest
// inflight position and m the smallest backlog position (1 for an empty
// backlog), position p becomes p - P + m - 1. Positions may become zero or
// negative; appendLocked allocates from the row's counter, which stays at or
// above every backlog position. Claim, cancel and restore all fold, so unacked
// entries are always retried first. The caller holds the dataset row lock,
// which every queue writer takes, so the bounds read here are stable.
func foldInflightToHead(tx *gorm.DB, datasetID string) (int64, error) {
	backlogTable := (entity.KnowledgeCompileBacklog{}).TableName()
	inflightTable := (entity.KnowledgeCompileInflight{}).TableName()
	var last sql.NullInt64
	if err := tx.Table(inflightTable).Where("dataset_id = ?", datasetID).
		Select("MAX(queue_position)").Row().Scan(&last); err != nil {
		return 0, err
	}
	if !last.Valid {
		return 0, nil
	}
	var head int64
	if err := tx.Table(backlogTable).Where("dataset_id = ?", datasetID).
		Select("COALESCE(MIN(queue_position), 1)").Scan(&head).Error; err != nil {
		return 0, err
	}
	// Both table names are fixed entity names. Copying within SQL also bounds
	// memory for an unusually large inflight queue.
	res := tx.Exec("INSERT INTO "+backlogTable+
		" (dataset_id, doc_id, queue_position, event_type, variants, task_types) "+
		"SELECT dataset_id, doc_id, queue_position + ?, event_type, variants, task_types FROM "+inflightTable+
		" WHERE dataset_id = ?", head-1-last.Int64, datasetID)
	if res.Error != nil {
		return 0, res.Error
	}
	if err := tx.Where("dataset_id = ?", datasetID).Delete(&entity.KnowledgeCompileInflight{}).Error; err != nil {
		return 0, err
	}
	return res.RowsAffected, nil
}

// Publish appends one doc event to the dataset's durable backlog and wakes idle
// workers. The append is transactional (concurrent publishers do not clobber
// each other's backlog), and the notify is always paired with the append so a
// producer never needs a separate Notify call.
func (s *mysqlScheduler) Publish(ctx context.Context, tenantID, datasetID, docID, eventType string, variants, taskTypes []string) error {
	return s.publishEntry(ctx, tenantID, datasetID, BacklogEntry{DocID: docID, EventType: eventType, Variants: variants, TaskTypes: taskTypes})
}

// loadRow fetches the dataset scheduling row (no lock). Returns nil (no error)
// when the row does not exist yet.
func (s *mysqlScheduler) loadRow(ctx context.Context, datasetID string) (*entity.KnowledgeCompileDataset, error) {
	var row entity.KnowledgeCompileDataset
	if err := s.db.WithContext(ctx).Where("dataset_id = ?", datasetID).First(&row).Error; err != nil {
		if errors.Is(err, gorm.ErrRecordNotFound) {
			return nil, nil
		}
		return nil, err
	}
	return &row, nil
}

// publishPhase2Hook, when set by a test, runs inside publishEntry's phase-2
// transaction after the knowledgebase row is read and before the scheduling row
// is inserted. It is nil in production.
var publishPhase2Hook func()

// knowledgebaseExistsShared reads the dataset's knowledgebase row under a shared
// lock, in the caller's transaction. A delete takes the exclusive lock of that row
// before it commits, so a creator of the scheduling row either waits for it and
// then finds the row gone, or commits first and has its scheduling rows removed by
// the delete.
func knowledgebaseExistsShared(tx *gorm.DB, datasetID string) (bool, error) {
	var ids []string
	if err := tx.Clauses(clause.Locking{Strength: "SHARE"}).Model(&entity.Knowledgebase{}).
		Where("id = ?", datasetID).Limit(1).Pluck("id", &ids).Error; err != nil {
		return false, err
	}
	return len(ids) > 0, nil
}

func (s *mysqlScheduler) publishEntry(ctx context.Context, tenantID, datasetID string, entry BacklogEntry) error {
	if s.db == nil {
		return nil
	}
	// Phase 1 locks the scheduling row of a dataset that has one. It takes no
	// knowledgebase lock, so a publish waiting on a compile worker's row lock never
	// holds the knowledgebase row. KnowledgeCompileDataset.dataset_id is the PRIMARY
	// KEY, so the lock on a missing row is a gap lock that ends with the phase's
	// commit.
	//
	// Phase 2 runs on a miss, in a new transaction: the knowledgebase row under a
	// shared lock (gone: the dataset was deleted, and no scheduling row is created),
	// then an insert that tolerates a row another publisher created, the row lock
	// and the append. Concurrent first publishers can meet a deadlock the engine
	// detects, so the whole publish is retried: a retry after another publisher
	// created the row ends in phase 1.
	appended := false
	err := dao.RetryLockConflicts(ctx, "publish backlog", func() error {
		appended = false
		err := s.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
			var row entity.KnowledgeCompileDataset
			found := tx.Clauses(clause.Locking{Strength: "UPDATE"}).
				Where("dataset_id = ?", datasetID).Limit(1).Find(&row)
			if found.Error != nil || found.RowsAffected == 0 {
				return found.Error
			}
			if row.TenantID == "" {
				row.TenantID = tenantID
			}
			if err := appendLocked(tx, &row, []BacklogEntry{entry}, true); err != nil {
				return err
			}
			appended = true
			return nil
		})
		if err != nil || appended {
			return err
		}
		return s.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
			exists, err := knowledgebaseExistsShared(tx, datasetID)
			if err != nil || !exists {
				return err
			}
			if publishPhase2Hook != nil {
				publishPhase2Hook()
			}
			created := entity.KnowledgeCompileDataset{DatasetID: datasetID, TenantID: tenantID}
			if err := tx.Clauses(clause.OnConflict{Columns: []clause.Column{{Name: "dataset_id"}}, DoNothing: true}).
				Create(&created).Error; err != nil {
				return err
			}
			var row entity.KnowledgeCompileDataset
			read := tx.Clauses(clause.Locking{Strength: "UPDATE"}).
				Where("dataset_id = ?", datasetID).Limit(1).Find(&row)
			if read.Error != nil {
				return read.Error
			}
			if read.RowsAffected == 0 {
				return fmt.Errorf("the scheduling row disappeared")
			}
			if row.TenantID == "" {
				row.TenantID = tenantID
			}
			if err := appendLocked(tx, &row, []BacklogEntry{entry}, true); err != nil {
				return err
			}
			appended = true
			return nil
		})
	})
	if err != nil {
		return fmt.Errorf("knowledge_compile: publish backlog %s: %w", datasetID, err)
	}
	if !appended {
		common.Info("knowledge_compile: skipped a backlog entry: the dataset has no knowledgebase row",
			zap.String("dataset_id", datasetID),
			zap.String("doc_id", entry.DocID),
			zap.String("event_type", entry.EventType))
		return nil
	}
	common.Info("knowledge_compile: published backlog entry",
		zap.String("dataset_id", datasetID),
		zap.String("tenant_id", tenantID),
		zap.String("doc_id", entry.DocID),
		zap.String("event_type", entry.EventType))
	// The append has committed, so the event is enqueued: a failed wake-up is
	// not a failed publish. notify logs it, and workers find the backlog by
	// polling (Consumer.Run).
	_ = s.notify(ctx, datasetID)
	return nil
}

// EnqueueTx appends entries to the dataset's backlog inside the caller's
// transaction tx (the transactional form of Publish). It never touches s.db:
// the row read, the backlog insert and the counter save all run on tx, so they
// commit or roll back with the caller's own writes. A missing scheduling row is
// a no-op with opts.OnlyIfScheduled and an error otherwise; the row is never
// created here (EnsureScheduled creates it). The returned after logs the
// enqueued entries and wakes idle workers; the caller runs it once tx has
// committed, and nothing is sent before it.
func (s *mysqlScheduler) EnqueueTx(tx *gorm.DB, tenantID, datasetID string, entries []BacklogEntry, opts EnqueueOptions) (func(), error) {
	if len(entries) == 0 {
		return noAfter, nil
	}
	var row entity.KnowledgeCompileDataset
	if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).Where("dataset_id = ?", datasetID).First(&row).Error; err != nil {
		if !errors.Is(err, gorm.ErrRecordNotFound) {
			return noAfter, fmt.Errorf("knowledge_compile: enqueue %s: %w", datasetID, err)
		}
		if opts.OnlyIfScheduled {
			return noAfter, nil
		}
		return noAfter, fmt.Errorf("knowledge_compile: enqueue %s: %w", datasetID, errDatasetNotScheduled)
	}
	if row.TenantID == "" {
		row.TenantID = tenantID
	}
	if err := appendLocked(tx, &row, entries, !opts.NoRearm); err != nil {
		return noAfter, fmt.Errorf("knowledge_compile: enqueue %s: %w", datasetID, err)
	}
	ctx := tx.Statement.Context
	return func() {
		for _, entry := range entries {
			common.Info("knowledge_compile: published backlog entry",
				zap.String("dataset_id", datasetID),
				zap.String("tenant_id", tenantID),
				zap.String("doc_id", entry.DocID),
				zap.String("event_type", entry.EventType))
		}
		_ = s.notify(ctx, datasetID)
	}, nil
}

// EnsureScheduled creates the dataset's scheduling row when it is missing. An
// existing row is left exactly as it is: no state, counter, tenant or claim field
// is written. A dataset whose knowledgebase row is gone gets no row: the
// knowledgebase row is read under a shared lock in the creating transaction, which
// a delete's exclusive lock on it orders against.
func (s *mysqlScheduler) EnsureScheduled(ctx context.Context, tenantID, datasetID string) error {
	if s.db == nil {
		return nil
	}
	var present int64
	if err := s.db.WithContext(ctx).Model(&entity.KnowledgeCompileDataset{}).
		Where("dataset_id = ?", datasetID).Limit(1).Count(&present).Error; err != nil {
		return fmt.Errorf("knowledge_compile: ensure scheduled %s: %w", datasetID, err)
	}
	if present > 0 {
		return nil
	}
	err := s.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		exists, err := knowledgebaseExistsShared(tx, datasetID)
		if err != nil {
			return err
		}
		if !exists {
			common.Info("knowledge_compile: no scheduling row created: the dataset has no knowledgebase row",
				zap.String("dataset_id", datasetID))
			return nil
		}
		row := entity.KnowledgeCompileDataset{DatasetID: datasetID, TenantID: tenantID}
		return tx.Clauses(clause.OnConflict{Columns: []clause.Column{{Name: "dataset_id"}}, DoNothing: true}).
			Create(&row).Error
	})
	if err != nil {
		return fmt.Errorf("knowledge_compile: ensure scheduled %s: %w", datasetID, err)
	}
	return nil
}

// WithDatasetLock executes fn under an exclusive per-dataset row lock. It locks
// the dataset row (SELECT ... FOR UPDATE) and runs fn inside the same
// transaction, so the row lock is held for the entire duration of fn and any
// concurrent WithDatasetLock on the same dataset blocks until fn returns. This
// is what makes a worker's claim-token check + destructive write atomic against
// a concurrent RebuildDataset.
//
// The claim token passed to fn is read within this transaction, so the check in
// fn does not need (and must not attempt) a separate DB read that would deadlock
// against the held row lock. fn runs inside the transaction; if it returns an
// error the transaction is rolled back
// and the error is propagated unchanged (any DB write performed inside fn is
// rolled back, so no partial side effect persists on an aborted write).
func (s *mysqlScheduler) WithDatasetLock(ctx context.Context, datasetID string, fn func(claimToken string) error) error {
	if s.db == nil {
		// No DB (test/no-op scheduler): nothing to serialize against.
		return fn("")
	}
	return s.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		row := entity.KnowledgeCompileDataset{
			DatasetID: datasetID,
		}
		if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).
			Where("dataset_id = ?", datasetID).
			FirstOrCreate(&row).Error; err != nil {
			return err
		}
		return fn(row.ClaimToken)
	})
}

// claimRow atomically claims the closed batch from the row identified by
// datasetID: it takes a FOR UPDATE row lock, refuses a live lease, folds the
// entries an expired claim left in inflight to the head of the backlog, refuses
// a failed row, goes terminal when the attempt budget is spent, and otherwise
// moves up to claimBatchSize entries from backlog to inflight, counts the
// attempt and stamps the lease. The
// callers (Claim and TryClaim) differ only in how they pick the datasetID; the
// claim itself is identical so both share this helper and stay race-free.
func (s *mysqlScheduler) claimRow(ctx context.Context, tx *gorm.DB, datasetID string) (ClaimResult, bool, error) {
	var row entity.KnowledgeCompileDataset
	if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).
		Where("dataset_id = ?", datasetID).First(&row).Error; err != nil {
		if errors.Is(err, gorm.ErrRecordNotFound) {
			return ClaimResult{}, false, nil // nothing to claim
		}
		return ClaimResult{}, false, err
	}
	now := time.Now()
	liveLease := row.ClaimOwner != "" && row.ClaimExpiresAt != nil && row.ClaimExpiresAt.After(now)
	if liveLease {
		return ClaimResult{}, false, nil // a live lease means some worker is already processing this KB
	}
	folded, err := foldInflightToHead(tx, datasetID)
	if err != nil {
		return ClaimResult{}, false, err
	}
	if folded > 0 {
		// The previous claim ended unacked: released (its attempt given back),
		// failed, or lost with its worker (lease expired).
		common.Warn("knowledge_compile: claim folded unacked inflight entries to the backlog head",
			zap.String("dataset_id", datasetID),
			zap.String("tenant_id", row.TenantID),
			zap.Int64("folded_entries", folded),
			zap.Int("claim_attempts", row.ClaimAttempts))
	}
	if row.State == DatasetStateFailed {
		return ClaimResult{}, false, nil // terminal until a re-arming publish or the retry endpoint
	}
	var backlog []entity.KnowledgeCompileEntry
	if err := tx.Table((entity.KnowledgeCompileBacklog{}).TableName()).
		Where("dataset_id = ?", datasetID).Order("queue_position ASC").
		Limit(s.claimBatchSize).Find(&backlog).Error; err != nil {
		return ClaimResult{}, false, err
	}
	if len(backlog) == 0 {
		return ClaimResult{}, false, nil
	}
	// The attempt budget is spent: go terminal instead of claiming. Returning
	// not acquired without an error commits the transition and the fold, so the
	// backlog keeps every entry, unacked prefix first.
	if row.ClaimAttempts >= maxClaimAttempts {
		row.ClaimOwner = ""
		row.ClaimToken = ""
		row.ClaimExpiresAt = nil
		row.State = DatasetStateFailed
		row.ErrorMsg = terminalClaimMessage(row.ErrorMsg)
		if err := tx.Save(&row).Error; err != nil {
			return ClaimResult{}, false, err
		}
		common.Warn("knowledge_compile: dataset failed after the claim attempt cap",
			zap.String("dataset_id", row.DatasetID),
			zap.String("tenant_id", row.TenantID),
			zap.Int("claim_attempts", row.ClaimAttempts),
			zap.String("error_msg", row.ErrorMsg))
		return ClaimResult{}, false, nil
	}
	positions := make([]int64, len(backlog))
	batch := make([]BacklogEntry, len(backlog))
	for i, entry := range backlog {
		positions[i] = entry.QueuePosition
		batch[i] = BacklogEntry{DocID: entry.DocID, EventType: entry.EventType, Variants: entry.Variants, TaskTypes: entry.TaskTypes}
	}
	if err := appendInflightEntries(tx, datasetID, backlog); err != nil {
		return ClaimResult{}, false, err
	}
	if err := tx.Where("dataset_id = ? AND queue_position IN ?", datasetID, positions).
		Delete(&entity.KnowledgeCompileBacklog{}).Error; err != nil {
		return ClaimResult{}, false, err
	}
	var remaining int64
	if err := tx.Model(&entity.KnowledgeCompileBacklog{}).Where("dataset_id = ?", datasetID).Count(&remaining).Error; err != nil {
		return ClaimResult{}, false, err
	}
	row.ClaimOwner = s.holder
	row.ClaimToken = generateHolder()
	exp := now.Add(s.leaseTTL)
	row.ClaimExpiresAt = &exp
	row.State = DatasetStateRunning
	// The previous attempt's error stays visible until a successful Ack.
	row.ClaimAttempts++
	row.Progress = 0
	row.CurrentPhase = "claiming"
	row.ProgressMsg = ""
	if err := tx.Save(&row).Error; err != nil {
		return ClaimResult{}, false, err
	}
	common.Info("knowledge_compile: claimed dataset batch",
		zap.String("dataset_id", row.DatasetID),
		zap.String("tenant_id", row.TenantID),
		zap.Int("batch_size", len(batch)),
		zap.Int64("backlog_remaining", remaining),
		zap.Int("claim_attempts", row.ClaimAttempts),
		zap.String("token", row.ClaimToken),
		zap.Any("batch", batch))
	return ClaimResult{DatasetID: row.DatasetID, TenantID: row.TenantID, Entries: batch, Token: row.ClaimToken}, true, nil
}

func (s *mysqlScheduler) Claim(ctx context.Context, datasetID string) (ClaimResult, bool, error) {
	if s.db == nil {
		return ClaimResult{}, false, nil
	}
	var res ClaimResult
	var acquired bool
	err := s.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		cr, ok, e := s.claimRow(ctx, tx, datasetID)
		if e != nil {
			return e
		}
		res, acquired = cr, ok
		return nil
	})
	if err != nil {
		return ClaimResult{}, false, err
	}
	return res, acquired, nil
}

func (s *mysqlScheduler) Ack(ctx context.Context, datasetID, token string, batch []BacklogEntry) (int, error) {
	if s.db == nil {
		return 0, nil
	}
	var remaining int
	err := s.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var row entity.KnowledgeCompileDataset
		if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).
			Where("dataset_id = ?", datasetID).First(&row).Error; err != nil {
			return err
		}
		if row.ClaimToken != token {
			return ErrClaimTokenMismatch
		}
		if len(batch) > 0 {
			pairs := make([][]interface{}, len(batch))
			for i, entry := range batch {
				pairs[i] = []interface{}{entry.DocID, entry.EventType}
			}
			if err := tx.Where("dataset_id = ? AND (doc_id, event_type) IN ?", datasetID, pairs).
				Delete(&entity.KnowledgeCompileInflight{}).Error; err != nil {
				return err
			}
		}
		var inflight int64
		if err := tx.Model(&entity.KnowledgeCompileInflight{}).Where("dataset_id = ?", datasetID).Count(&inflight).Error; err != nil {
			return err
		}
		// The fold leaves exactly the claimed batch in inflight, so an Ack of the
		// whole batch empties it. Anything left is an Ack of a strict subset: roll
		// back, so the batch stays claimed and is retried from the head.
		if inflight != 0 {
			common.Error("knowledge_compile: inflight not empty after ack", ErrAckIncomplete,
				zap.String("dataset_id", datasetID),
				zap.Int64("inflight_left", inflight),
				zap.Int("batch_size", len(batch)))
			return ErrAckIncomplete
		}
		row.ClaimOwner = ""
		row.ClaimToken = ""
		row.ClaimExpiresAt = nil
		// Only a successful Ack ends the streak and clears its diagnostic.
		row.ClaimAttempts = 0
		row.ErrorMsg = ""
		var backlog int64
		if err := tx.Model(&entity.KnowledgeCompileBacklog{}).Where("dataset_id = ?", datasetID).Count(&backlog).Error; err != nil {
			return err
		}
		remaining = int(backlog)
		// Backlog still has work -> pending; drained to empty -> completed.
		if remaining > 0 {
			row.State = DatasetStatePending
		} else {
			row.State = DatasetStateCompleted
			now := time.Now()
			row.LastCompletedAt = &now
		}
		if err := tx.Save(&row).Error; err != nil {
			return err
		}
		return nil
	})
	if err != nil {
		return 0, err
	}
	common.Info("knowledge_compile: acked dataset batch",
		zap.String("dataset_id", datasetID),
		zap.Int("batch_size", len(batch)),
		zap.Int("backlog_remaining", remaining),
		zap.Any("batch", batch))
	return remaining, nil
}

// SetError records a best-effort diagnostic on the dataset row when a batch
// merge fails (consumer failure path). It does not change the lifecycle state:
// a failed batch is left in backlog for retry, so the row stays running/pending
// and the error message is surfaced by the status API for diagnosis.
//
// token scopes the write to the exact claim that failed: the update only lands
// while that claim token is still live on the row. If the original worker's
// lease expired and another worker took over (a new claim token), a stale
// SetError from the old worker is a no-op and cannot overwrite the new worker's
// status/diagnostic.
func (s *mysqlScheduler) SetError(ctx context.Context, datasetID, token, errMsg string) error {
	if s.db == nil {
		return nil
	}
	msg := utility.TruncateRunes(errMsg, 4000)
	res := s.db.WithContext(ctx).Model(&entity.KnowledgeCompileDataset{}).
		Where("dataset_id = ? AND claim_token = ?", datasetID, token).
		Update("error_msg", msg)
	if res.Error != nil {
		return res.Error
	}
	if res.RowsAffected == 0 {
		common.Warn("knowledge_compile: set_error ignored (claim token mismatch / lease reclaimed)",
			zap.String("dataset_id", datasetID))
	}
	return nil
}

const progressMessageMaxLength = 3000

func timestampProgressMessage(message string) string {
	if message == "" {
		return ""
	}
	return time.Now().Format("15:04:05") + " " + message
}

func appendProgressMessage(previous, message string) string {
	if message == "" {
		return previous
	}
	if previous == "" {
		if len([]rune(message)) > progressMessageMaxLength {
			return string([]rune(message)[len([]rune(message))-progressMessageMaxLength:])
		}
		return message
	}
	joined := previous + "\n" + message
	if len([]rune(joined)) > progressMessageMaxLength {
		runes := []rune(joined)
		return string(runes[len(runes)-progressMessageMaxLength:])
	}
	return joined
}

// UpdateProgress records a best-effort phase update for the active claim. The
// token check prevents a worker whose lease was reclaimed from overwriting the
// progress of the new owner.
func (s *mysqlScheduler) UpdateProgress(ctx context.Context, datasetID, token string, progress float64, phase, message string) error {
	if s.db == nil {
		return nil
	}
	if progress < 0 {
		progress = 0
	}
	if progress > 1 {
		progress = 1
	}
	return s.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var row entity.KnowledgeCompileDataset
		if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).
			Where("dataset_id = ?", datasetID).First(&row).Error; err != nil {
			return err
		}
		if row.ClaimToken != token {
			return nil
		}
		row.Progress = progress
		row.CurrentPhase = phase
		row.ProgressMsg = appendProgressMessage(row.ProgressMsg, message)
		return tx.Save(&row).Error
	})
}

// CancelInflight drops the live claim for a dataset back into the backlog so a
// rewrite can start from a clean index. It is a no-op when there is no live
// lease. The dropped batch returns to the head of the backlog, is re-marked
// pending and is claimed first after the rebuild republishes the documents.
func (s *mysqlScheduler) CancelInflight(ctx context.Context, datasetID, token string) error {
	if s.db == nil {
		return nil
	}
	var folded int64
	err := s.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var row entity.KnowledgeCompileDataset
		if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).
			Where("dataset_id = ?", datasetID).First(&row).Error; err != nil {
			if errors.Is(err, gorm.ErrRecordNotFound) {
				return nil
			}
			return err
		}
		// No live lease (idle or already drained) → nothing to cancel.
		now := time.Now()
		liveLease := row.ClaimOwner != "" && row.ClaimExpiresAt != nil && row.ClaimExpiresAt.After(now)
		if !liveLease {
			return nil
		}
		var err error
		if folded, err = foldInflightToHead(tx, datasetID); err != nil {
			return err
		}
		row.ClaimOwner = ""
		row.ClaimToken = ""
		row.ClaimExpiresAt = nil
		// A failed row stays failed (a restore lease can make its lease live);
		// the attempt count is not touched.
		if row.State != DatasetStateFailed {
			row.State = DatasetStatePending
		}
		return tx.Save(&row).Error
	})
	if err != nil {
		return fmt.Errorf("knowledge_compile: cancel inflight %s: %w", datasetID, err)
	}
	if folded > 0 {
		common.Info("knowledge_compile: cancel folded inflight entries to the backlog head",
			zap.String("dataset_id", datasetID),
			zap.Int64("folded_entries", folded))
	}
	return nil
}

// RetryFailed re-arms a failed dataset for the retry endpoint: under the row
// lock, failed becomes pending and the attempt budget restarts. The backlog is
// untouched and error_msg stays until the next successful Ack. A row in any
// other state, or no row, is left alone and reported as not re-armed. A re-arm
// wakes the workers after the commit.
func (s *mysqlScheduler) RetryFailed(ctx context.Context, datasetID string) (bool, error) {
	if s.db == nil {
		return false, nil
	}
	rearmed := false
	err := s.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var row entity.KnowledgeCompileDataset
		found := tx.Clauses(clause.Locking{Strength: "UPDATE"}).
			Where("dataset_id = ?", datasetID).Limit(1).Find(&row)
		if found.Error != nil {
			return found.Error
		}
		if found.RowsAffected == 0 || row.State != DatasetStateFailed {
			return nil
		}
		row.State = DatasetStatePending
		row.ClaimAttempts = 0
		rearmed = true
		return tx.Save(&row).Error
	})
	if err != nil {
		return false, fmt.Errorf("knowledge_compile: retry failed dataset %s: %w", datasetID, err)
	}
	if rearmed {
		common.Info("knowledge_compile: failed dataset re-armed by retry", zap.String("dataset_id", datasetID))
		_ = s.notify(ctx, datasetID)
	}
	return rearmed, nil
}

// ReleaseClaim gives a claim's attempt back and ends its lease now, for the two
// exits the batch cannot cause (graceful shutdown, rebuild pause). It runs
// under the row lock and only while token is still the live claim, so a worker
// that was superseded cannot refund an attempt it does not own. The inflight
// entries stay and are folded to the head by the next claim.
func (s *mysqlScheduler) ReleaseClaim(ctx context.Context, datasetID, token string) error {
	if s.db == nil || token == "" {
		return nil
	}
	return s.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var row entity.KnowledgeCompileDataset
		found := tx.Clauses(clause.Locking{Strength: "UPDATE"}).
			Where("dataset_id = ?", datasetID).Limit(1).Find(&row)
		if found.Error != nil {
			return found.Error
		}
		if found.RowsAffected == 0 || row.ClaimToken != token {
			common.Warn("knowledge_compile: release ignored (claim token mismatch)",
				zap.String("dataset_id", datasetID))
			return nil
		}
		if row.ClaimAttempts > 0 {
			row.ClaimAttempts--
		}
		now := time.Now()
		row.ClaimExpiresAt = &now
		return tx.Save(&row).Error
	})
}

func (s *mysqlScheduler) TouchClaim(ctx context.Context, datasetID, token string, ttl time.Duration) (bool, error) {
	if s.db == nil {
		return false, nil
	}
	res := s.db.WithContext(ctx).Model(&entity.KnowledgeCompileDataset{}).
		Where("dataset_id = ? AND claim_token = ?", datasetID, token).
		Update("claim_expires_at", time.Now().Add(ttl))
	if res.Error != nil {
		return false, res.Error
	}
	if res.RowsAffected == 0 {
		common.Warn("knowledge_compile: claim touch failed (lease lost or token mismatch)",
			zap.String("dataset_id", datasetID), zap.String("token", token))
	}
	return res.RowsAffected > 0, nil
}

// TryClaim finds a dataset with no live lease and queued work (backlog, or
// inflight entries an expired claim left behind), claims it atomically within a
// single transaction, and returns the closed batch. claimRow folds the leftover
// inflight entries to the head of the backlog first, so a crashed or interrupted
// batch is retried before anything published after it. ok is false when there
// is nothing to claim.
//
// The find and the claim run inside one locked transaction so there is no race
// window between picking a dataset and taking its lease: a concurrent worker
// cannot claim the same row out from under us.
func (s *mysqlScheduler) TryClaim(ctx context.Context) (ClaimResult, bool, error) {
	if s.db == nil {
		return ClaimResult{}, false, nil
	}
	var res ClaimResult
	var acquired bool
	// Candidate reads precede the dataset lock. Read committed ensures the
	// queue reads after that lock see events committed while it was acquired.
	err := s.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		id, ok, err := s.findClaimableID(ctx, tx, time.Now())
		if err != nil || !ok {
			return err
		}
		cr, ok, err := s.claimRow(ctx, tx, id)
		if err != nil {
			return err
		}
		res, acquired = cr, ok
		return nil
	}, &sql.TxOptions{Isolation: sql.LevelReadCommitted})
	if err != nil {
		return ClaimResult{}, false, err
	}
	return res, acquired, nil
}

// findClaimableID returns one dataset id that is not failed, has no live lease
// and has a non-empty backlog or inflight queue, or ok=false when none exists.
// A failed row must be excluded here: the query returns one id by priority and
// age, so a failed row it kept returning would starve every other dataset.
// claimRow locks and rechecks the selected dataset before moving any queue
// entries.
func (s *mysqlScheduler) findClaimableID(ctx context.Context, tx *gorm.DB, now time.Time) (string, bool, error) {
	var id string
	backlog := tx.Model(&entity.KnowledgeCompileBacklog{}).Select("1").
		Where("dataset_id = knowledge_compile_docs.dataset_id")
	inflight := tx.Model(&entity.KnowledgeCompileInflight{}).Select("1").
		Where("dataset_id = knowledge_compile_docs.dataset_id")
	err := tx.Model(&entity.KnowledgeCompileDataset{}).
		Where("state <> ? AND (claim_expires_at IS NULL OR claim_expires_at <= ?) AND (EXISTS (?) OR EXISTS (?))",
			DatasetStateFailed, now, backlog, inflight).
		Order("priority DESC, updated_at ASC").
		Limit(1).
		Pluck("dataset_id", &id).Error
	return id, id != "", err
}

// notify is the best-effort wake-up published after a successful Publish. It is
// a no-op without a configured NATS subject; callers fall back to polling.
func (s *mysqlScheduler) notify(ctx context.Context, datasetID string) error {
	if s.mq == nil {
		return nil
	}
	payload, _ := json.Marshal(map[string]string{"dataset_id": datasetID})
	if err := s.mq.PublishKnowledgeCompile(notifySubject, payload); err != nil {
		common.Warn("knowledge_compile: publish notify failed (workers will poll)",
			zap.String("dataset_id", datasetID), zap.Error(err))
		return err
	}
	common.Info("knowledge_compile: published worker notify", zap.String("dataset_id", datasetID))
	return nil
}

func (s *mysqlScheduler) SubscribeNotify(ctx context.Context) (<-chan string, error) {
	if s.mq == nil {
		return nil, nil
	}
	return s.mq.SubscribeNotify(ctx)
}

// removeEntries drops every entry in batch from the inflight slice (match by
// doc_id + event_type). The batch is the exact set the worker claimed, so
// this is a precise removal, not a "clear all" — any inflight added by a
// concurrent claim is preserved.
//
// The key is doc_id+"\x00"+event_type: BacklogEntry now carries a Variants
// slice which is not comparable, so it cannot be used as a Go map key. Variants
// deliberately does not participate in the removal match — Ack still removes by
// doc_id + event_type so an entry whose Variants differ from the inflight copy
// is still removed exactly once.
func removeEntries(inflight, batch []BacklogEntry) []BacklogEntry {
	if len(batch) == 0 {
		return inflight
	}
	drop := make(map[string]bool, len(batch))
	for _, e := range batch {
		drop[e.DocID+"\x00"+e.EventType] = true
	}
	out := make([]BacklogEntry, 0, len(inflight))
	for _, e := range inflight {
		if drop[e.DocID+"\x00"+e.EventType] {
			continue
		}
		out = append(out, e)
	}
	return out
}

// ---- in-memory scheduler for tests ----

type fakeRow struct {
	tenant       string
	backlog      []BacklogEntry
	inflight     []BacklogEntry
	owner        string
	token        string
	expires      *time.Time
	state        string
	errorMsg     string
	attempts     int
	progress     float64
	currentPhase string
	progressMsg  string
	// writeMu serializes per-dataset writer side effects and rebuilds, mirroring
	// the MySQL scheduler's WithDatasetLock row lock.
	writeMu sync.Mutex
}

// FakeScheduler is an in-memory Publisher + Claimer used by tests. It mirrors
// the MySQL semantics (move-not-copy claim, token-checked ack, lease takeover).
type FakeScheduler struct {
	mu       sync.Mutex
	rows     map[string]*fakeRow
	notifyCh chan string
	holder   string
	leaseTTL time.Duration
}

// NewFakeScheduler constructs an in-memory scheduler for tests.
func NewFakeScheduler() *FakeScheduler {
	return &FakeScheduler{
		rows:     map[string]*fakeRow{},
		notifyCh: make(chan string, 64),
		holder:   generateHolder(),
		leaseTTL: 2 * time.Minute,
	}
}

// Publish appends one doc event and pushes a notify (same contract as MySQL).
func (f *FakeScheduler) Publish(_ context.Context, tenantID, datasetID, docID, eventType string, variants, taskTypes []string) error {
	return f.publishEntry(tenantID, datasetID, BacklogEntry{DocID: docID, EventType: eventType, Variants: variants, TaskTypes: taskTypes})
}

// PublishedCount returns the total number of backlog events published across
// all datasets. Tests use it to assert that a code path did not trigger a
// dataset-level knowledge-compile rebuild (PublishCompleted).
func (f *FakeScheduler) PublishedCount() int {
	f.mu.Lock()
	defer f.mu.Unlock()
	n := 0
	for _, r := range f.rows {
		n += len(r.backlog)
	}
	return n
}

func (f *FakeScheduler) publishEntry(tenantID, datasetID string, entry BacklogEntry) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	r, ok := f.rows[datasetID]
	if !ok {
		r = &fakeRow{tenant: tenantID}
		f.rows[datasetID] = r
	}
	appendFakeEntries(r, tenantID, []BacklogEntry{entry}, true)
	f.pushNotify(datasetID)
	return nil
}

// appendFakeEntries appends entries to r's backlog with the MySQL state switch.
// The caller holds the scheduler's mutex.
func appendFakeEntries(r *fakeRow, tenantID string, entries []BacklogEntry, rearm bool) {
	if r.tenant == "" {
		r.tenant = tenantID
	}
	r.backlog = append(r.backlog, entries...)
	applyEnqueueState(&r.state, &r.attempts, entries, rearm)
}

func (f *FakeScheduler) pushNotify(datasetID string) {
	select {
	case f.notifyCh <- datasetID:
	default:
	}
}

// EnqueueTx mirrors mysqlScheduler.EnqueueTx without a transaction: tx is
// ignored, the entries are recorded at once, and the notify is pushed by the
// returned after.
func (f *FakeScheduler) EnqueueTx(_ *gorm.DB, tenantID, datasetID string, entries []BacklogEntry, opts EnqueueOptions) (func(), error) {
	if len(entries) == 0 {
		return noAfter, nil
	}
	f.mu.Lock()
	defer f.mu.Unlock()
	r, ok := f.rows[datasetID]
	if !ok {
		if opts.OnlyIfScheduled {
			return noAfter, nil
		}
		return noAfter, fmt.Errorf("knowledge_compile: enqueue %s: %w", datasetID, errDatasetNotScheduled)
	}
	appendFakeEntries(r, tenantID, entries, !opts.NoRearm)
	return func() { f.pushNotify(datasetID) }, nil
}

// EnsureScheduled creates the dataset row when it is missing and leaves an
// existing row unchanged.
func (f *FakeScheduler) EnsureScheduled(_ context.Context, tenantID, datasetID string) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	if _, ok := f.rows[datasetID]; !ok {
		f.rows[datasetID] = &fakeRow{tenant: tenantID}
	}
	return nil
}

func (f *FakeScheduler) Claim(_ context.Context, datasetID string) (ClaimResult, bool, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	r, ok := f.rows[datasetID]
	if !ok {
		return ClaimResult{}, false, nil
	}
	now := time.Now()
	live := r.owner != "" && r.expires != nil && r.expires.After(now)
	if live {
		return ClaimResult{}, false, nil
	}
	// Mirror foldInflightToHead: leftover inflight entries go to the head.
	r.backlog = append(r.inflight, r.backlog...)
	r.inflight = nil
	if r.state == DatasetStateFailed {
		return ClaimResult{}, false, nil
	}
	if len(r.backlog) == 0 {
		return ClaimResult{}, false, nil
	}
	// Mirror claimRow's terminal transition at the attempt cap.
	if r.attempts >= maxClaimAttempts {
		r.owner, r.token, r.expires = "", "", nil
		r.state = DatasetStateFailed
		r.errorMsg = terminalClaimMessage(r.errorMsg)
		return ClaimResult{}, false, nil
	}
	n := min(defaultClaimBatch, len(r.backlog))
	batch := append([]BacklogEntry{}, r.backlog[:n]...)
	r.inflight = append(r.inflight, batch...)
	r.backlog = append([]BacklogEntry{}, r.backlog[n:]...)
	r.owner = f.holder
	r.token = generateHolder()
	exp := now.Add(f.leaseTTL)
	r.expires = &exp
	r.state = DatasetStateRunning
	r.attempts++
	r.progress = 0
	r.currentPhase = "claiming"
	r.progressMsg = ""
	return ClaimResult{DatasetID: datasetID, TenantID: r.tenant, Entries: batch, Token: r.token}, true, nil
}

func (f *FakeScheduler) Ack(_ context.Context, datasetID, token string, batch []BacklogEntry) (int, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	r, ok := f.rows[datasetID]
	if !ok {
		return 0, ErrClaimTokenMismatch
	}
	if r.token != token {
		return 0, ErrClaimTokenMismatch
	}
	// Mirror the MySQL scheduler: an Ack that would leave inflight entries
	// behind changes nothing.
	if len(removeEntries(r.inflight, batch)) > 0 {
		return 0, ErrAckIncomplete
	}
	r.inflight = nil
	r.owner, r.token, r.expires = "", "", nil
	r.attempts = 0
	r.errorMsg = ""
	// Mirror the MySQL scheduler: backlog still has work -> pending; drained -> completed.
	if len(r.backlog) > 0 {
		r.state = DatasetStatePending
	} else {
		r.state = DatasetStateCompleted
	}
	return len(r.backlog), nil
}

func (f *FakeScheduler) TouchClaim(_ context.Context, datasetID, token string, _ time.Duration) (bool, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	r, ok := f.rows[datasetID]
	if !ok || r.token != token {
		return false, nil
	}
	exp := time.Now().Add(f.leaseTTL)
	r.expires = &exp
	return true, nil
}

func (f *FakeScheduler) SetError(_ context.Context, datasetID, token, errMsg string) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	r, ok := f.rows[datasetID]
	if !ok || r.token != token {
		return nil
	}
	r.errorMsg = errMsg
	return nil
}

func (f *FakeScheduler) UpdateProgress(_ context.Context, datasetID, token string, progress float64, phase, message string) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	r, ok := f.rows[datasetID]
	if !ok || r.token != token {
		return nil
	}
	if progress < 0 {
		progress = 0
	}
	if progress > 1 {
		progress = 1
	}
	r.progress = progress
	r.currentPhase = phase
	r.progressMsg = appendProgressMessage(r.progressMsg, message)
	return nil
}

// WithDatasetLock executes fn under the per-row write mutex, mirroring the MySQL
// scheduler's row-lock semantics: a rebuild and a writer's destructive side
// effect on the same dataset are mutually exclusive. claimToken is read under
// the lock.
func (f *FakeScheduler) WithDatasetLock(_ context.Context, datasetID string, fn func(claimToken string) error) error {
	f.mu.Lock()
	r, ok := f.rows[datasetID]
	if !ok {
		r = &fakeRow{}
		f.rows[datasetID] = r
	}
	f.mu.Unlock()

	r.writeMu.Lock()
	defer r.writeMu.Unlock()
	f.mu.Lock()
	claimToken := r.token
	f.mu.Unlock()
	return fn(claimToken)
}

// CancelInflight drops the live claim back into the backlog (mirrors MySQL).
func (f *FakeScheduler) CancelInflight(_ context.Context, datasetID, _ string) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	r, ok := f.rows[datasetID]
	if !ok {
		return nil
	}
	now := time.Now()
	live := r.owner != "" && r.expires != nil && r.expires.After(now)
	if !live {
		return nil
	}
	r.backlog = append(r.inflight, r.backlog...)
	r.inflight = nil
	r.owner, r.token, r.expires = "", "", nil
	if r.state != DatasetStateFailed {
		r.state = DatasetStatePending
	}
	return nil
}

// ReleaseClaim mirrors the MySQL release: token-checked, attempt given back,
// lease ended now.
func (f *FakeScheduler) ReleaseClaim(_ context.Context, datasetID, token string) error {
	f.mu.Lock()
	defer f.mu.Unlock()
	r, ok := f.rows[datasetID]
	if !ok || token == "" || r.token != token {
		return nil
	}
	if r.attempts > 0 {
		r.attempts--
	}
	now := time.Now()
	r.expires = &now
	return nil
}

// RetryFailed mirrors the MySQL retry: failed -> pending, attempts 0, notify.
func (f *FakeScheduler) RetryFailed(_ context.Context, datasetID string) (bool, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	r, ok := f.rows[datasetID]
	if !ok || r.state != DatasetStateFailed {
		return false, nil
	}
	r.state = DatasetStatePending
	r.attempts = 0
	select {
	case f.notifyCh <- datasetID:
	default:
	}
	return true, nil
}

// TryClaim mirrors the production flow: claim a dataset that is not failed,
// has no live lease and has queued work (backlog, or inflight an expired claim
// left behind); Claim folds the leftover to the head. Datasets are scanned in
// id order so the pick is deterministic.
func (f *FakeScheduler) TryClaim(ctx context.Context) (ClaimResult, bool, error) {
	f.mu.Lock()
	now := time.Now()
	ids := make([]string, 0, len(f.rows))
	for id := range f.rows {
		ids = append(ids, id)
	}
	slices.Sort(ids)
	var readyID string
	for _, id := range ids {
		r := f.rows[id]
		if r.state != DatasetStateFailed && (len(r.backlog) > 0 || len(r.inflight) > 0) && (r.owner == "" || r.expires == nil || !r.expires.After(now)) {
			readyID = id
			break
		}
	}
	f.mu.Unlock()
	if readyID == "" {
		return ClaimResult{}, false, nil
	}
	return f.Claim(ctx, readyID)
}

func (f *FakeScheduler) SubscribeNotify(_ context.Context) (<-chan string, error) {
	return f.notifyCh, nil
}
