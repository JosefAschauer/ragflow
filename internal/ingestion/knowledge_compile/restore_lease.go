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
//

package knowledge_compile

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/go-sql-driver/mysql"
	"go.uber.org/zap"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
)

// The three lease operations below resolve the process-wide dao.DB. They are
// package-level APIs and their only production caller is the content restore in
// internal/service/datasetcontent, an out-of-scope service package that owns the
// canonical DAO handle in the API server process and carries no compile handle
// to thread through. The access is declared in globalAccessWhitelist
// (internal/ingestion/arch_test.go).

// ErrDatasetLeaseBusy means the dataset's scheduling row could not be leased
// because another writer holds it - a live restore or delete lease, a row that
// appeared between the lookup and the insert, a lock wait, or a deadlock. It is
// a conflict the caller may retry, not a failure of the operation itself.
var ErrDatasetLeaseBusy = errors.New("knowledge_compile: the dataset is held by another writer")

// ErrRestoreLeaseBusy is ErrDatasetLeaseBusy under the name the restore caller
// matches with errors.Is.
var ErrRestoreLeaseBusy = ErrDatasetLeaseBusy

// ErrDatasetLeaseLost means a lease this caller took is gone: the token changed,
// the lease lapsed, or the scheduling row is missing. The delete routes refuse
// to commit on it.
var ErrDatasetLeaseLost = errors.New("knowledge_compile: the dataset lease was lost")

// ErrDatasetGone means the dataset has no knowledgebase row: it was deleted. A
// take that finds no scheduling row for it returns this and writes nothing.
var ErrDatasetGone = errors.New("knowledge_compile: the dataset has no knowledgebase row")

// leaseNow is the clock of the lease operations. Tests replace it to lapse a
// lease through the real path.
var leaseNow = time.Now

// isLeaseConflict separates contention from a database that is not answering. The
// distinction is what the caller reports: a 409 tells the user to retry once the
// other operation finishes, and answering that for a dead connection sends them
// to wait for something that is not running.
func isLeaseConflict(err error) bool {
	if err == nil {
		return false
	}
	if errors.Is(err, gorm.ErrDuplicatedKey) {
		return true
	}
	var dbErr *mysql.MySQLError
	if errors.As(err, &dbErr) {
		// 1205 lock wait timeout, 1213 deadlock.
		return dbErr.Number == 1205 || dbErr.Number == 1213
	}
	return false
}

// RestoreLeaseOwnerPrefix marks the claim owner a restore leaves behind. The
// scheduler skips a dataset whose lease is live whatever the owner says
// (findClaimableID reads only claim_expires_at), so taking the lease is all the
// exclusion a restore needs.
const RestoreLeaseOwnerPrefix = "restore:"

// DeleteLeaseOwnerPrefix marks the claim owner a dataset or user delete leaves
// behind while it removes the dataset's content.
const DeleteLeaseOwnerPrefix = "delete:"

// leaseOwnerPrefixes are the owners of an operation lease: the wiki-dirty claim
// and the dirty-write fence both skip a dataset under one.
var leaseOwnerPrefixes = []string{RestoreLeaseOwnerPrefix, DeleteLeaseOwnerPrefix}

// LiveOperationLease reports whether the owner and expiry of a scheduling row
// are a live restore or delete lease. It is the one predicate the wiki-dirty
// claim (as SQL, from the same prefixes) and the dirty-write fence share.
func LiveOperationLease(owner string, expiresAt *time.Time, now time.Time) bool {
	if expiresAt == nil || !expiresAt.After(now) {
		return false
	}
	for _, prefix := range leaseOwnerPrefixes {
		if strings.HasPrefix(owner, prefix) {
			return true
		}
	}
	return false
}

// liveLeaseSQL is LiveOperationLease for a query on the scheduling table: the
// condition and its arguments.
func liveLeaseSQL(now time.Time) (string, []any) {
	conds := make([]string, len(leaseOwnerPrefixes))
	args := make([]any, 0, len(leaseOwnerPrefixes)+1)
	for i, prefix := range leaseOwnerPrefixes {
		conds[i] = "claim_owner LIKE ?"
		args = append(args, prefix+"%")
	}
	args = append(args, now)
	return "(" + strings.Join(conds, " OR ") + ") AND claim_expires_at > ?", args
}

// leaseRefused applies the takeover matrix to a lease that is live: a delete
// takes over none, a restore takes over everything but a delete.
func leaseRefused(asking, liveOwner string) bool {
	if asking == DeleteLeaseOwnerPrefix {
		return strings.HasPrefix(liveOwner, RestoreLeaseOwnerPrefix) || strings.HasPrefix(liveOwner, DeleteLeaseOwnerPrefix)
	}
	return strings.HasPrefix(liveOwner, DeleteLeaseOwnerPrefix)
}

// RestoreLeaseTTL is how long one restore lease survives without a touch. A
// restore renews it while it runs; a crashed one lets it lapse, and the scheduler
// reclaims the dataset by itself.
const RestoreLeaseTTL = 30 * time.Minute

// BeginRestoreLease takes the dataset's compile lease for a restore and returns
// the token End and Touch check.
//
// The batch a worker had in flight returns to the head of the backlog first,
// whichever lease it held: that worker's merge must not write after the restore
// starts, and requeuing is what keeps its documents from being lost when the
// lease changes hands; at the head they are retried before anything published
// after them. No inflight row is created.
//
// The row lock is held only for this transaction. The exclusion itself lives in
// claim_expires_at, not in a long-lived row lock, because the content phase that
// follows touches the engine, the object store and the page histories, none of
// which participates in a database transaction. A live delete lease refuses the
// restore.
func BeginRestoreLease(ctx context.Context, datasetID string, ttl time.Duration) (string, error) {
	return beginDatasetLease(ctx, datasetID, RestoreLeaseOwnerPrefix, ttl)
}

// BeginDeleteLease takes the dataset's compile lease for a delete and returns
// the token the commit-time check and the lease keeper use. It takes over a
// missing, expired or compile-worker lease and refuses a live restore or delete
// lease with ErrDatasetLeaseBusy. A dataset with no knowledgebase row answers
// ErrDatasetGone with an empty token and no scheduling row is created for it.
func BeginDeleteLease(ctx context.Context, datasetID string) (string, error) {
	return beginDatasetLease(ctx, datasetID, DeleteLeaseOwnerPrefix, RestoreLeaseTTL)
}

// beginLeasePhase2Hook, when set by a test, runs in beginDatasetLease between
// phase 1 (which found no scheduling row) and phase 2's transaction, outside
// both. It is nil in production.
var beginLeasePhase2Hook func()

// beginDatasetLease holds the body of the restore and delete leases. The
// takeover decision is made under the row lock, on the row's live lease; a busy
// answer returns before any write, so the transaction rolls back.
//
// Phase 1 locks the dataset's scheduling row. A found row is taken over there.
// On a miss phase 1 commits with nothing written and phase 2 opens a new
// transaction, the order of publish phase 2: the knowledgebase row under a
// shared lock (gone: ErrDatasetGone, nothing is written), then the insert that
// tolerates a row another writer created, the row lock and the takeover. The
// takeover check is repeated there because another take or a publish may have
// created and leased the row between the phases. A deadlock between two first
// takes maps to ErrDatasetLeaseBusy and is not retried here.
func beginDatasetLease(ctx context.Context, datasetID, ownerPrefix string, ttl time.Duration) (string, error) {
	db := dao.DB
	if db == nil || datasetID == "" {
		return "", nil
	}
	if ttl <= 0 {
		ttl = RestoreLeaseTTL
	}
	token := generateHolder()
	now := leaseNow()
	expires := now.Add(ttl)
	var folded int64
	missed := false
	err := db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var row entity.KnowledgeCompileDataset
		found := tx.Clauses(clause.Locking{Strength: "UPDATE"}).
			Where("dataset_id = ?", datasetID).Limit(1).Find(&row)
		if found.Error != nil {
			return found.Error
		}
		if found.RowsAffected == 0 {
			missed = true
			return nil
		}
		var err error
		folded, err = takeLockedLease(tx, &row, ownerPrefix, token, now, expires)
		return err
	})
	if err == nil && missed {
		if beginLeasePhase2Hook != nil {
			beginLeasePhase2Hook()
		}
		err = db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
			exists, err := knowledgebaseExistsShared(tx, datasetID)
			if err != nil {
				return err
			}
			if !exists {
				return ErrDatasetGone
			}
			// Two leases can pass the lookup together. The second insert is a
			// no-op, and reading the row back after it is what keeps the Save below
			// from writing a half-initialized record over the one that won.
			created := entity.KnowledgeCompileDataset{DatasetID: datasetID}
			if err := tx.Clauses(clause.OnConflict{DoNothing: true}).Create(&created).Error; err != nil {
				return err
			}
			var row entity.KnowledgeCompileDataset
			read := tx.Clauses(clause.Locking{Strength: "UPDATE"}).
				Where("dataset_id = ?", datasetID).Limit(1).Find(&row)
			if read.Error != nil {
				return read.Error
			}
			if read.RowsAffected == 0 {
				return fmt.Errorf("knowledge_compile: take the %s lease of %s: the scheduling row disappeared", strings.TrimSuffix(ownerPrefix, ":"), datasetID)
			}
			folded, err = takeLockedLease(tx, &row, ownerPrefix, token, now, expires)
			return err
		})
	}
	if err != nil {
		if errors.Is(err, ErrDatasetLeaseBusy) || errors.Is(err, ErrDatasetGone) {
			return "", err
		}
		if isLeaseConflict(err) {
			return "", fmt.Errorf("%w: %s: %v", ErrDatasetLeaseBusy, datasetID, err)
		}
		return "", fmt.Errorf("knowledge_compile: take the %s lease of %s: %w", strings.TrimSuffix(ownerPrefix, ":"), datasetID, err)
	}
	if folded > 0 {
		common.Info("knowledge_compile: "+strings.TrimSuffix(ownerPrefix, ":")+" lease folded inflight entries to the backlog head",
			zap.String("dataset_id", datasetID),
			zap.Int64("folded_entries", folded))
	}
	return token, nil
}

// takeLockedLease is the takeover both phases share, on a scheduling row the
// caller holds locked: refuse a live lease the asking operation may not take
// over, fold the inflight batch to the backlog head, and save the lease.
func takeLockedLease(tx *gorm.DB, row *entity.KnowledgeCompileDataset, ownerPrefix, token string, now, expires time.Time) (int64, error) {
	if row.ClaimOwner != "" && row.ClaimExpiresAt != nil && row.ClaimExpiresAt.After(now) &&
		leaseRefused(ownerPrefix, row.ClaimOwner) {
		return 0, fmt.Errorf("%w: %s is under a live %s lease", ErrDatasetLeaseBusy, row.DatasetID, strings.TrimSuffix(leaseOwnerKind(row.ClaimOwner), ":"))
	}
	folded, err := foldInflightToHead(tx, row.DatasetID)
	if err != nil {
		return 0, err
	}
	row.ClaimOwner = ownerPrefix + token
	row.ClaimToken = token
	row.ClaimExpiresAt = &expires
	return folded, tx.Save(row).Error
}

// leaseOwnerKind names the operation prefix of a claim owner, or the owner
// itself when it carries none.
func leaseOwnerKind(owner string) string {
	for _, prefix := range leaseOwnerPrefixes {
		if strings.HasPrefix(owner, prefix) {
			return prefix
		}
	}
	return owner
}

// touchDatasetLease extends a lease the token names. It is one transaction: the
// row is read under its lock, and the new expiry is written only while the token
// matches and the lease has not lapsed, so a lapsed lease is never re-armed and
// the answer never depends on RowsAffected (MySQL reports changed rows, and a
// touch in the second the lease was taken changes nothing visible).
func touchDatasetLease(ctx context.Context, datasetID, token string, ttl time.Duration) (time.Time, bool, error) {
	db := dao.DB
	if db == nil || datasetID == "" || token == "" {
		return time.Time{}, false, nil
	}
	if ttl <= 0 {
		ttl = RestoreLeaseTTL
	}
	var expires time.Time
	ok := false
	err := db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var row entity.KnowledgeCompileDataset
		found := tx.Clauses(clause.Locking{Strength: "UPDATE"}).
			Where("dataset_id = ?", datasetID).Limit(1).Find(&row)
		if found.Error != nil {
			return found.Error
		}
		now := leaseNow()
		if found.RowsAffected == 0 || row.ClaimToken != token || row.ClaimExpiresAt == nil || !row.ClaimExpiresAt.After(now) {
			return nil
		}
		expires = now.Add(ttl)
		if err := tx.Model(&entity.KnowledgeCompileDataset{}).Where("dataset_id = ?", datasetID).
			UpdateColumn("claim_expires_at", expires).Error; err != nil {
			return err
		}
		ok = true
		return nil
	})
	if err != nil {
		return time.Time{}, false, err
	}
	return expires, ok, nil
}

// CheckDatasetLeaseTx is the commit-time check of a delete: inside the row
// transaction it locks the scheduling row and refuses with ErrDatasetLeaseLost
// unless the row still carries the token and a live expiry. A caller locking
// several datasets does so in sorted order.
func CheckDatasetLeaseTx(tx *gorm.DB, datasetID, token string) error {
	var row entity.KnowledgeCompileDataset
	found := tx.Clauses(clause.Locking{Strength: "UPDATE"}).
		Where("dataset_id = ?", datasetID).Limit(1).Find(&row)
	if found.Error != nil {
		return found.Error
	}
	switch {
	case found.RowsAffected == 0:
		return fmt.Errorf("%w: %s has no scheduling row", ErrDatasetLeaseLost, datasetID)
	case token == "" || row.ClaimToken != token:
		return fmt.Errorf("%w: %s is no longer held by this delete", ErrDatasetLeaseLost, datasetID)
	case row.ClaimExpiresAt == nil || !row.ClaimExpiresAt.After(leaseNow()):
		return fmt.Errorf("%w: the lease of %s lapsed", ErrDatasetLeaseLost, datasetID)
	}
	return nil
}

// TouchRestoreLease extends the lease while the restore runs. It reports false
// when the token no longer matches - the lease lapsed and someone claimed the
// dataset, or a rebuild cleared it - which the caller has to treat as the
// exclusion being gone rather than as an error.
func TouchRestoreLease(ctx context.Context, datasetID, token string, ttl time.Duration) (bool, error) {
	db := dao.DB
	if db == nil || datasetID == "" || token == "" {
		return false, nil
	}
	if ttl <= 0 {
		ttl = RestoreLeaseTTL
	}
	res := db.WithContext(ctx).Model(&entity.KnowledgeCompileDataset{}).
		Where("dataset_id = ? AND claim_token = ?", datasetID, token).
		Update("claim_expires_at", time.Now().Add(ttl))
	if res.Error != nil {
		return false, res.Error
	}
	return res.RowsAffected > 0, nil
}

// EndRestoreLease releases the lease the token names and returns the dataset to
// the state its backlog implies, or keeps it failed. A token that no longer matches is left alone:
// whoever holds the dataset now is not this restore's to unlock.
func EndRestoreLease(ctx context.Context, datasetID, token string) error {
	db := dao.DB
	if db == nil || datasetID == "" || token == "" {
		return nil
	}
	return db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var row entity.KnowledgeCompileDataset
		found := tx.Clauses(clause.Locking{Strength: "UPDATE"}).
			Where("dataset_id = ?", datasetID).Limit(1).Find(&row)
		if found.Error != nil {
			return found.Error
		}
		if found.RowsAffected == 0 || row.ClaimToken != token {
			return nil
		}
		var backlog int64
		if err := tx.Model(&entity.KnowledgeCompileBacklog{}).
			Where("dataset_id = ?", datasetID).Count(&backlog).Error; err != nil {
			return err
		}
		state := DatasetStateIdle
		switch {
		case row.State == DatasetStateFailed:
			// A failed row stays failed; only a re-arming publish or the retry
			// endpoint leaves it.
			state = DatasetStateFailed
		case backlog > 0:
			state = DatasetStatePending
		}
		if err := tx.Model(&entity.KnowledgeCompileDataset{}).
			Where("dataset_id = ? AND claim_token = ?", datasetID, token).
			Updates(map[string]any{
				"claim_owner": "",
				"claim_token": "",
				"state":       state,
			}).Error; err != nil {
			return err
		}
		// Nulled in a statement of its own: a map update and a struct save both
		// leave the column alone for a nil pointer depending on how the field is
		// tagged, and the scheduler decides from this column alone.
		// RowsAffected is not checked: MySQL reports changed rows here, so a value
		// that is already NULL answers 0 and would look like a failed release. The
		// row was read under the lock and its token matched, so the write is the
		// one this call intends.
		return tx.Model(&entity.KnowledgeCompileDataset{}).
			Where("dataset_id = ?", datasetID).
			UpdateColumn("claim_expires_at", gorm.Expr("NULL")).Error
	})
}
