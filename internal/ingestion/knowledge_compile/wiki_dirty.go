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
	"encoding/json"
	"fmt"
	"sort"
	"sync"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/permission"

	"go.uber.org/zap"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

const (
	wikiDirtyDebounce = 20 * time.Second
	wikiDirtyLease    = 10 * time.Minute
	wikiDirtyPoll     = time.Second
)

// WikiDirtyRequest describes one debounced document-level Wiki refresh.
type WikiDirtyRequest struct {
	TenantID   string
	DatasetID  string
	DocumentID string
	Revision   uint64
	// SourceVersion is the dataset version the mutation that scheduled this
	// regeneration produced; the regenerated rows are stamped with it. Zero means
	// the writer predates the column, and the compiler stamps them with the
	// dataset's current version instead.
	SourceVersion    int64
	AffectedChunkIDs []string
	// Actor is the user the regeneration is attributed to. The request is rebuilt
	// from the dirty row minutes after the edit, so the id travels on the row
	// rather than in the worker's context. Empty means nobody: a restore or a
	// sweep scheduled it.
	Actor string
	// Owner is the claim owner of the worker that took the row. The product
	// write is accepted only while the row is running under this owner at
	// Revision: a row that was reclaimed, or deleted and marked again, is
	// pending or held by another owner even when its revision matches.
	Owner string
}

// WikiDirtyCompiler regenerates the affected document-level Wiki products.
type WikiDirtyCompiler func(context.Context, WikiDirtyRequest) error

var wikiDirtyCompilerState struct {
	sync.RWMutex
	compiler WikiDirtyCompiler
}

// SetWikiDirtyCompiler installs the document-level compiler owned by the task
// composition root.
func SetWikiDirtyCompiler(compiler WikiDirtyCompiler) {
	wikiDirtyCompilerState.Lock()
	wikiDirtyCompilerState.compiler = compiler
	wikiDirtyCompilerState.Unlock()
}

// MarkWikiDocumentDirty durably applies a trailing-edge debounce. Repeated
// mutations merge chunk ids and postpone execution until twenty seconds after
// the most recent successful mutation.
func MarkWikiDocumentDirty(ctx context.Context, tenantID, datasetID, documentID string, chunkIDs []string, sourceVersion int64) error {
	return markWikiDocumentDirty(ctx, tenantID, datasetID, documentID, chunkIDs, sourceVersion,
		time.Now().Add(wikiDirtyDebounce))
}

// MarkWikiDocumentDirtyNow schedules the rebuild for the next worker poll instead
// of after the debounce window.
//
// A restore names every document it strands at once: the backlog it cleared holds
// no earlier mark to merge with, and a second restore seconds later is a different
// operation the worker's revision check already sorts out. Waiting twenty seconds
// there buys nothing and delays the pages the restore just made inconsistent.
func MarkWikiDocumentDirtyNow(ctx context.Context, tenantID, datasetID, documentID string, chunkIDs []string, sourceVersion int64) error {
	return markWikiDocumentDirty(ctx, tenantID, datasetID, documentID, chunkIDs, sourceVersion, time.Now())
}

// markWikiDocumentDirty is the writer both entry points share: they differ only in
// when the worker may pick the row up.
func markWikiDocumentDirty(ctx context.Context, tenantID, datasetID, documentID string, chunkIDs []string, sourceVersion int64, runAfter time.Time) error {
	// The publishing path (wiki_refresh, chunk) calls this from processes that
	// own the canonical DAO handle; it is an out-of-scope external API, so it
	// reads the global dao.DB rather than a package-scoped kcDB.
	db := dao.DB
	if db == nil {
		return fmt.Errorf("mark Wiki document dirty: database is unavailable")
	}
	if tenantID == "" || datasetID == "" || documentID == "" {
		return fmt.Errorf("mark Wiki document dirty: tenant, dataset, and document ids are required")
	}
	// The worker that regenerates the pages runs on its own context, so the user
	// behind this mark has to be stored here or the version it writes names
	// nobody.
	actor := permission.UserIDFromContext(ctx)
	return db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		row := entity.WikiDocumentDirty{DocumentID: documentID}
		err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).Where("document_id = ?", documentID).First(&row).Error
		if err != nil && err != gorm.ErrRecordNotFound {
			return err
		}
		if err == gorm.ErrRecordNotFound {
			row = entity.WikiDocumentDirty{
				DocumentID:       documentID,
				DatasetID:        datasetID,
				TenantID:         tenantID,
				Revision:         1,
				SourceVersion:    sourceVersion,
				Actor:            actor,
				AffectedChunkIDs: marshalDirtyChunkIDs(chunkIDs),
				RunAfter:         runAfter,
				State:            entity.WikiDirtyStatePending,
			}
			return tx.Create(&row).Error
		}
		row.TenantID = tenantID
		row.DatasetID = datasetID
		row.Revision++
		// The merge keeps the newest mutation's version: the regenerated rows
		// describe the content after every edit in the window, so they belong to
		// the version the last of them produced.
		if sourceVersion > row.SourceVersion {
			row.SourceVersion = sourceVersion
		}
		// A mark with no user (a restore, a sweep) must not erase the person whose
		// edit caused the regeneration: the pages still exist because of that edit.
		if actor != "" {
			row.Actor = actor
		}
		row.AffectedChunkIDs = marshalDirtyChunkIDs(append(parseDirtyChunkIDs(row.AffectedChunkIDs), chunkIDs...))
		row.RunAfter = runAfter
		row.State = entity.WikiDirtyStatePending
		row.ErrorMsg = ""
		row.ClaimOwner = ""
		row.ClaimExpiresAt = nil
		return tx.Save(&row).Error
	})
}

// BumpWikiDocumentDirtyRevision raises the document's dirty revision by one
// and changes nothing else (state, owner and lease stay). A re-parse cleanup
// calls it before its first delete and again after the source chunks are gone:
// a dirty compile that claimed an earlier revision has its product write
// refused by the revision check under the dirty-row lock, and the row is
// claimed again at the new revision after its lease. The update takes that
// row lock, so it waits for a product write in flight. A document without a
// dirty row is not an error.
func BumpWikiDocumentDirtyRevision(ctx context.Context, documentID string) error {
	db := dao.DB
	if db == nil {
		return fmt.Errorf("bump Wiki document dirty revision: database is unavailable")
	}
	if documentID == "" {
		return fmt.Errorf("bump Wiki document dirty revision: document id is required")
	}
	return db.WithContext(ctx).Model(&entity.WikiDocumentDirty{}).Where("document_id = ?", documentID).
		UpdateColumn("revision", gorm.Expr("revision + 1")).Error
}

// dirtyBatch bounds the ids of one IN list the delete fence locks.
const dirtyBatch = 1000

// dirtyDocumentIDs reads the document ids of the datasets' dirty rows without a
// lock, sorted.
func dirtyDocumentIDs(tx *gorm.DB, datasetIDs []string) ([]string, error) {
	var ids []string
	if err := tx.Model(&entity.WikiDocumentDirty{}).Where("dataset_id IN ?", datasetIDs).
		Order("document_id").Pluck("document_id", &ids).Error; err != nil {
		return nil, err
	}
	sort.Strings(ids)
	return ids, nil
}

// lockDirtyRows locks the rows by primary key, in sorted order and batches, and
// returns what it read under the lock.
func lockDirtyRows(tx *gorm.DB, ids []string) ([]entity.WikiDocumentDirty, error) {
	var locked []entity.WikiDocumentDirty
	for start := 0; start < len(ids); start += dirtyBatch {
		end := min(start+dirtyBatch, len(ids))
		var batch []entity.WikiDocumentDirty
		if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).
			Select("document_id", "dataset_id", "state", "claim_expires_at").
			Where("document_id IN ?", ids[start:end]).Order("document_id").Find(&batch).Error; err != nil {
			return nil, err
		}
		locked = append(locked, batch...)
	}
	return locked, nil
}

// RevokeWikiDirtyClaims puts every running wiki-dirty row of the dataset back to
// pending. A delete calls it once its lease has committed: the worker whose claim
// is reset fails its owner check, and writes and publishes nothing.
//
// The rows are locked by primary key, in sorted order, after a plain read of the
// ids: record locks on existing keys, and no dependence on the planner's index
// choice. A row deleted between the read and the locking read leaves a gap lock
// on its key; the wait is bounded and no lock cycle was found. The lock waits for an in-flight
// claim or product write of the dataset, so the reset sees what that transaction
// committed. A lock conflict is ErrDatasetLeaseBusy.
func RevokeWikiDirtyClaims(ctx context.Context, datasetID string) error {
	db := dao.DB
	if db == nil || datasetID == "" {
		return nil
	}
	err := db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		ids, err := dirtyDocumentIDs(tx, []string{datasetID})
		if err != nil {
			return err
		}
		locked, err := lockDirtyRows(tx, ids)
		if err != nil {
			return err
		}
		var running []string
		for _, row := range locked {
			if row.DatasetID == datasetID && row.State == entity.WikiDirtyStateRunning {
				running = append(running, row.DocumentID)
			}
		}
		for start := 0; start < len(running); start += dirtyBatch {
			end := min(start+dirtyBatch, len(running))
			if err := tx.Model(&entity.WikiDocumentDirty{}).
				Where("document_id IN ? AND state = ?", running[start:end], entity.WikiDirtyStateRunning).
				Updates(map[string]any{
					"state":            entity.WikiDirtyStatePending,
					"claim_owner":      "",
					"claim_expires_at": nil,
				}).Error; err != nil {
				return err
			}
		}
		return nil
	})
	if err != nil {
		if dao.IsLockConflict(err) {
			return fmt.Errorf("%w: revoke the wiki dirty claims of %s: %v", ErrDatasetLeaseBusy, datasetID, err)
		}
		return fmt.Errorf("knowledge_compile: revoke the wiki dirty claims of %s: %w", datasetID, err)
	}
	return nil
}

// LockWikiDirtyForDeleteTx is the commit-time dirty check of a delete, run in
// its row transaction. It reads the dirty document ids of the datasets without a
// lock, locks those rows by primary key in sorted order, and refuses with
// ErrDatasetLeaseLost when one still belonging to the set is running under a
// live claim: after the revoke a claim taken after a lapse can be, and so can one
// whose claim statement's snapshot predates the lease; the check then returns a
// retryable ErrDatasetLeaseLost under a live lease. It returns the sorted keys it locked whose dataset is
// still in the set; the dataset route deletes by them.
func LockWikiDirtyForDeleteTx(tx *gorm.DB, datasetIDs []string) ([]string, error) {
	if len(datasetIDs) == 0 {
		return nil, nil
	}
	ids, err := dirtyDocumentIDs(tx, datasetIDs)
	if err != nil {
		return nil, err
	}
	locked, err := lockDirtyRows(tx, ids)
	if err != nil {
		return nil, err
	}
	inSet := make(map[string]struct{}, len(datasetIDs))
	for _, id := range datasetIDs {
		inSet[id] = struct{}{}
	}
	now := leaseNow()
	var keys []string
	for _, row := range locked {
		if _, ok := inSet[row.DatasetID]; !ok {
			continue
		}
		if row.State == entity.WikiDirtyStateRunning && row.ClaimExpiresAt != nil && row.ClaimExpiresAt.After(now) {
			return nil, fmt.Errorf("%w: the wiki dirty row of document %s in %s is running under a live claim", ErrDatasetLeaseLost, row.DocumentID, row.DatasetID)
		}
		keys = append(keys, row.DocumentID)
	}
	sort.Strings(keys)
	return keys, nil
}

func runWikiDirtyWorker(ctx context.Context, db *gorm.DB, owner string) {
	ticker := time.NewTicker(wikiDirtyPoll)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			for {
				row, ok, err := claimWikiDirty(ctx, db, owner)
				if err != nil {
					common.Warn("wiki dirty worker: claim failed", zap.Error(err))
					break
				}
				if !ok {
					break
				}
				processWikiDirty(ctx, db, owner, row)
			}
		}
	}
}

// wikiDirtyClaimHook, when set by a test, runs inside claimWikiDirty's
// transaction after the row is locked and before it is marked running. It is nil
// in production.
var wikiDirtyClaimHook func()

// claimWikiDirty takes one row whose debounce has elapsed.
//
// A dataset under a restore or delete lease is skipped: this worker is a separate path from
// the compile scheduler (SKIP LOCKED on its own table), so it would otherwise
// regenerate pages and publish events against a dataset whose content is being
// rewritten or removed. The rows keep pending and are picked up once the lease is gone.
func claimWikiDirty(ctx context.Context, db *gorm.DB, owner string) (entity.WikiDocumentDirty, bool, error) {
	var claimed entity.WikiDocumentDirty
	err := db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		now := time.Now()
		leaseTable := (entity.KnowledgeCompileDataset{}).TableName()
		dirtyTable := (entity.WikiDocumentDirty{}).TableName()
		liveLease, liveArgs := liveLeaseSQL(now)
		underLease := tx.Table(leaseTable).Select("1").
			Where(leaseTable+".dataset_id = "+dirtyTable+".dataset_id").
			Where(liveLease, liveArgs...)
		query := tx.Clauses(clause.Locking{Strength: "UPDATE", Options: "SKIP LOCKED"}).
			Where("run_after <= ? AND (state = ? OR (state = ? AND claim_expires_at <= ?))",
				now, entity.WikiDirtyStatePending, entity.WikiDirtyStateRunning, now).
			Where("NOT EXISTS (?)", underLease).
			Order("run_after ASC").Limit(1)
		if err := query.First(&claimed).Error; err != nil {
			return err
		}
		if wikiDirtyClaimHook != nil {
			wikiDirtyClaimHook()
		}
		expires := now.Add(wikiDirtyLease)
		return tx.Model(&entity.WikiDocumentDirty{}).Where("document_id = ? AND revision = ?", claimed.DocumentID, claimed.Revision).
			Updates(map[string]interface{}{
				"state":            entity.WikiDirtyStateRunning,
				"claim_owner":      owner,
				"claim_expires_at": expires,
			}).Error
	})
	if err == gorm.ErrRecordNotFound {
		return entity.WikiDocumentDirty{}, false, nil
	}
	return claimed, err == nil, err
}

func processWikiDirty(ctx context.Context, db *gorm.DB, owner string, row entity.WikiDocumentDirty) {
	wikiDirtyCompilerState.RLock()
	compiler := wikiDirtyCompilerState.compiler
	wikiDirtyCompilerState.RUnlock()
	request := WikiDirtyRequest{
		TenantID:         row.TenantID,
		DatasetID:        row.DatasetID,
		DocumentID:       row.DocumentID,
		Revision:         row.Revision,
		SourceVersion:    row.SourceVersion,
		Actor:            row.Actor,
		AffectedChunkIDs: parseDirtyChunkIDs(row.AffectedChunkIDs),
		// claimWikiDirty returns the row as read before its update, so the
		// row's claim_owner is the previous owner; the claim set this one.
		Owner: owner,
	}
	var err error
	if compiler == nil {
		err = fmt.Errorf("Wiki dirty compiler is not configured")
	} else {
		err = compiler(ctx, request)
	}
	if err == nil {
		db.WithContext(ctx).Where("document_id = ? AND revision = ? AND claim_owner = ?", row.DocumentID, row.Revision, owner).
			Delete(&entity.WikiDocumentDirty{})
		return
	}
	common.Warn("wiki dirty worker: compile failed",
		zap.String("document_id", row.DocumentID), zap.Uint64("revision", row.Revision), zap.Error(err))
	next := time.Now().Add(wikiDirtyDebounce)
	db.WithContext(ctx).Model(&entity.WikiDocumentDirty{}).
		Where("document_id = ? AND revision = ? AND claim_owner = ?", row.DocumentID, row.Revision, owner).
		Updates(map[string]interface{}{
			"state":            entity.WikiDirtyStatePending,
			"run_after":        next,
			"claim_owner":      "",
			"claim_expires_at": nil,
			"error_msg":        err.Error(),
		})
}

func parseDirtyChunkIDs(raw string) []string {
	var ids []string
	_ = json.Unmarshal([]byte(raw), &ids)
	return common.DeduplicateSorted(ids)
}

func marshalDirtyChunkIDs(ids []string) string {
	payload, _ := json.Marshal(common.DeduplicateSorted(ids))
	return string(payload)
}
