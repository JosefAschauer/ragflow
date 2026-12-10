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

package dao

import (
	"context"
	"errors"
	"fmt"
	"strings"

	"ragflow/internal/common"
	"ragflow/internal/entity"

	"go.uber.org/zap"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// Objects of a folder bucket (the bucket is the id of the File's parent
// folder) have one lifetime rule: an object is removed only by
// ReleaseFileObject, and only when no row names it. The rows that name
// (bucket, key) are:
//   - a File row with parent_id = bucket and location = key;
//   - for a key ".objects/<h>", a commit item with new_bucket = bucket and
//     new_hash = h, or old_bucket = bucket and old_hash = h.
//
// A remover deletes or re-points its naming rows in a committed transaction
// first and releases the pairs those rows named afterwards.

// FileObjectKeyPrefix is the key prefix of the content-addressed objects a
// commit writes: ".objects/<sha256>".
const FileObjectKeyPrefix = ".objects/"

// FileObjectStore is the part of object storage that ReleaseFileObject uses.
// storage.Storage satisfies it.
type FileObjectStore interface {
	ObjectExists(ctx context.Context, bucket, fnm string) (bool, error)
	Remove(ctx context.Context, bucket, fnm string, tenantID ...string) error
}

// FileObjectNamer is a row that names an object.
type FileObjectNamer struct {
	Table string // "file" or "file_commit_item"
	ID    string
}

func (n FileObjectNamer) String() string {
	return n.Table + " " + n.ID
}

// fileObjectHash returns h for a key ".objects/<h>", and "" for any other key.
func fileObjectHash(key string) string {
	if !strings.HasPrefix(key, FileObjectKeyPrefix) {
		return ""
	}
	return key[len(FileObjectKeyPrefix):]
}

// FileObjectNamed reports the first row that names (bucket, key), or nil.
// It reads plainly on db.
func FileObjectNamed(ctx context.Context, db *gorm.DB, bucket, key string) (*FileObjectNamer, error) {
	var ids []string
	if err := db.WithContext(ctx).Model(&entity.File{}).Where("parent_id = ? AND location = ?", bucket, key).
		Order("id").Limit(1).Pluck("id", &ids).Error; err != nil {
		return nil, fmt.Errorf("read files naming %s/%s: %w", bucket, key, err)
	}
	if len(ids) > 0 {
		return &FileObjectNamer{Table: "file", ID: ids[0]}, nil
	}
	hash := fileObjectHash(key)
	if hash == "" {
		return nil, nil
	}
	for _, side := range []string{"new", "old"} {
		if err := db.WithContext(ctx).Model(&entity.FileCommitItem{}).
			Where(side+"_hash = ? AND "+side+"_bucket = ?", hash, bucket).
			Order("id").Limit(1).Pluck("id", &ids).Error; err != nil {
			return nil, fmt.Errorf("read commit items naming %s/%s: %w", bucket, key, err)
		}
		if len(ids) > 0 {
			return &FileObjectNamer{Table: "file_commit_item", ID: ids[0]}, nil
		}
	}
	return nil, nil
}

// lockFileObjectNamerSeam runs between the candidate read and the locking
// read of LockFileObjectNamer. Tests only.
var lockFileObjectNamerSeam func()

// LockFileObjectNamer finds a row that names (bucket, ".objects/"+hash) and
// holds it FOR SHARE until tx ends, so the row cannot be deleted or re-pointed
// (and its object released) before a new row naming the same object commits.
// Candidates come from a plain read; they are then locked by primary key and
// re-checked on the locked rows, which are the latest committed versions
// whatever tx's snapshot. A candidate gone or changed by then does not count;
// a namer committed after tx's snapshot is not seen. nil means no namer: the
// caller must not name the object.
func LockFileObjectNamer(ctx context.Context, tx *gorm.DB, bucket, hash string) (*FileObjectNamer, error) {
	if bucket == "" || hash == "" {
		return nil, nil
	}
	key := FileObjectKeyPrefix + hash
	db := tx.WithContext(ctx)
	var fileIDs, newIDs, oldIDs []string
	if err := db.Model(&entity.File{}).Where("parent_id = ? AND location = ?", bucket, key).Pluck("id", &fileIDs).Error; err != nil {
		return nil, fmt.Errorf("read files naming %s/%s: %w", bucket, key, err)
	}
	if err := db.Model(&entity.FileCommitItem{}).Where("new_hash = ? AND new_bucket = ?", hash, bucket).Pluck("id", &newIDs).Error; err != nil {
		return nil, fmt.Errorf("read commit items naming %s/%s: %w", bucket, key, err)
	}
	if err := db.Model(&entity.FileCommitItem{}).Where("old_hash = ? AND old_bucket = ?", hash, bucket).Pluck("id", &oldIDs).Error; err != nil {
		return nil, fmt.Errorf("read commit items naming %s/%s: %w", bucket, key, err)
	}
	if lockFileObjectNamerSeam != nil {
		lockFileObjectNamerSeam()
	}
	if len(fileIDs) > 0 {
		var files []entity.File
		if err := db.Clauses(clause.Locking{Strength: "SHARE"}).Select("id", "parent_id", "location").
			Where("id IN ?", fileIDs).Order("id").Find(&files).Error; err != nil {
			return nil, fmt.Errorf("lock files naming %s/%s: %w", bucket, key, err)
		}
		for _, file := range files {
			if file.ParentID == bucket && file.Location != nil && *file.Location == key {
				return &FileObjectNamer{Table: "file", ID: file.ID}, nil
			}
		}
	}
	itemIDs := append(newIDs, oldIDs...)
	if len(itemIDs) > 0 {
		var items []entity.FileCommitItem
		if err := db.Clauses(clause.Locking{Strength: "SHARE"}).Select("id", "new_hash", "new_bucket", "old_hash", "old_bucket").
			Where("id IN ?", itemIDs).Order("id").Find(&items).Error; err != nil {
			return nil, fmt.Errorf("lock commit items naming %s/%s: %w", bucket, key, err)
		}
		for _, item := range items {
			if namesHash(item.NewHash, item.NewBucket, hash, bucket) || namesHash(item.OldHash, item.OldBucket, hash, bucket) {
				return &FileObjectNamer{Table: "file_commit_item", ID: item.ID}, nil
			}
		}
	}
	return nil, nil
}

func namesHash(itemHash, itemBucket *string, hash, bucket string) bool {
	return itemHash != nil && itemBucket != nil && *itemHash == hash && *itemBucket == bucket
}

// FileObjectRelease is what ReleaseFileObject did.
type FileObjectRelease string

const (
	// FileObjectKept: a row names the object; it stays.
	FileObjectKept FileObjectRelease = "kept"
	// FileObjectRemoved: nothing named the object; it was removed.
	FileObjectRemoved FileObjectRelease = "removed"
	// FileObjectMissing: nothing named the object and it was already gone.
	FileObjectMissing FileObjectRelease = "missing"
)

// ReleaseFileObject removes the object (bucket, key) when no row names it, in
// its own transaction: it locks the bucket's folder row FOR UPDATE (a creator
// of an object in that bucket holds the same lock from its key choice until
// its row commits), reads the namers after the lock and removes the object
// only when there is none. A missing folder row is no error. Any database or
// storage error, a lock conflict included, keeps the object and is returned.
//
// db must not be a transaction: the folder lock would then belong to the
// caller's transaction, and a caller that holds it while it still writes
// rows would let release judge its uncommitted state.
func ReleaseFileObject(ctx context.Context, db *gorm.DB, store FileObjectStore, bucket, key string) (FileObjectRelease, *FileObjectNamer, error) {
	if bucket == "" || key == "" {
		return "", nil, errors.New("release of a file object needs a bucket and a key")
	}
	if store == nil {
		return "", nil, fmt.Errorf("storage is not configured to release %s/%s", bucket, key)
	}
	var outcome FileObjectRelease
	var namer *FileObjectNamer
	err := db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var err error
		outcome, namer, err = releaseFileObjectTx(ctx, tx, store, bucket, key)
		return err
	})
	if err != nil {
		return "", nil, err
	}
	switch outcome {
	case FileObjectKept:
		common.Info("File object kept: a row names it", zap.String("bucket", bucket), zap.String("key", key), zap.String("namer", namer.String()))
	case FileObjectMissing:
		common.Warn("File object already missing", zap.String("bucket", bucket), zap.String("key", key))
	default:
		common.Info("Removed file object", zap.String("bucket", bucket), zap.String("key", key))
	}
	return outcome, namer, nil
}

// releaseFileObjectTx is the body of ReleaseFileObject on its transaction.
func releaseFileObjectTx(ctx context.Context, tx *gorm.DB, store FileObjectStore, bucket, key string) (FileObjectRelease, *FileObjectNamer, error) {
	var folders []entity.File
	if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).Select("id").Where("id = ?", bucket).Find(&folders).Error; err != nil {
		return "", nil, fmt.Errorf("lock folder %s: %w", bucket, err)
	}
	namer, err := FileObjectNamed(ctx, tx, bucket, key)
	if err != nil {
		return "", nil, err
	}
	if namer != nil {
		return FileObjectKept, namer, nil
	}
	exists, err := store.ObjectExists(ctx, bucket, key)
	if err != nil {
		return "", nil, fmt.Errorf("check object %s/%s: %w", bucket, key, err)
	}
	if !exists {
		return FileObjectMissing, nil, nil
	}
	if err := store.Remove(ctx, bucket, key); err != nil {
		return "", nil, fmt.Errorf("remove object %s/%s: %w", bucket, key, err)
	}
	return FileObjectRemoved, nil, nil
}

// ErrParentFolderGone refuses a row insert or re-parent into a folder whose
// row no longer exists (or is not a folder) under the lock.
var ErrParentFolderGone = errors.New("the parent folder no longer exists")

// LockParentFolder locks the folder row a writer is about to put a row (or an
// object) under, FOR UPDATE, and requires it to be a folder. Every writer that
// inserts or re-parents a row under a folder holds this lock in its writing
// transaction, so a folder delete that re-checks for children under the same
// lock sees every child, and a creator that comes after the delete finds no
// folder.
func LockParentFolder(ctx context.Context, tx *gorm.DB, folderID string) (*entity.File, error) {
	var folders []entity.File
	if err := tx.WithContext(ctx).Clauses(clause.Locking{Strength: "UPDATE"}).Where("id = ?", folderID).Find(&folders).Error; err != nil {
		return nil, fmt.Errorf("lock folder %s: %w", folderID, err)
	}
	if len(folders) == 0 || folders[0].Type != "folder" {
		return nil, fmt.Errorf("%w: %s", ErrParentFolderGone, folderID)
	}
	return &folders[0], nil
}

// ErrDedupSkipped reports a duplicate-folder merge that changed nothing: under
// the tenant root lock the kept folder or every duplicate no longer had the
// name and parent the merge was started for.
var ErrDedupSkipped = errors.New("duplicate folders changed placement; merge skipped")

// mergeDuplicateFoldersSeam runs between the duplicate listing a merge starts
// from and its transaction. Tests only.
var mergeDuplicateFoldersSeam func()

// MergeDuplicateFolders merges the duplicates of keepID (rows with its name
// under parentID) into it: their children are re-parented to keepID and the
// duplicate rows deleted. It writes parent_id of folders, so it takes the
// tenant root row FOR UPDATE first, in its own statement, as a folder move
// does; then it locks the kept and duplicate rows by primary key and re-reads
// their placement on the locked rows. A duplicate that is not a folder, or no
// longer named and placed like keepID, is left alone; when none is left, or
// keepID itself moved or is not a folder, the merge returns ErrDedupSkipped
// with nothing changed. Re-parenting the
// children of a sibling to a sibling cannot close a cycle, and no folder move
// can change either placement while the root row is held.
func MergeDuplicateFolders(ctx context.Context, db *gorm.DB, tenantID, parentID, keepID string, dupIDs []string) error {
	return mergeDuplicateFolders(ctx, db, tenantID, parentID, keepID, dupIDs, nil)
}

// mergeDuplicateFolders is MergeDuplicateFolders with an optional ownership
// predicate: when owned is set, the kept folder and each duplicate must still
// satisfy it on the locked rows, as they did in the caller's listing, so a
// folder whose owner changed in between is never merged into or from.
func mergeDuplicateFolders(ctx context.Context, db *gorm.DB, tenantID, parentID, keepID string, dupIDs []string, owned func(entity.File) bool) error {
	if len(dupIDs) == 0 {
		return nil
	}
	// Root rows never move; the id is read before the transaction.
	var roots []string
	if err := db.WithContext(ctx).Model(&entity.File{}).Where("tenant_id = ? AND parent_id = id", tenantID).
		Order("id").Pluck("id", &roots).Error; err != nil {
		return fmt.Errorf("resolve tenant root: %w", err)
	}
	if len(roots) != 1 {
		return fmt.Errorf("tenant %s has %d root folders; merge skipped", tenantID, len(roots))
	}
	if mergeDuplicateFoldersSeam != nil {
		mergeDuplicateFoldersSeam()
	}
	return db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		return mergeDuplicateFoldersTx(tx, roots[0], parentID, keepID, dupIDs, owned)
	})
}

// mergeDuplicateFoldersTx is the body of mergeDuplicateFolders on its
// transaction.
func mergeDuplicateFoldersTx(tx *gorm.DB, rootID, parentID, keepID string, dupIDs []string, owned func(entity.File) bool) error {
	var locked []entity.File
	if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).Where("id = ?", rootID).Find(&locked).Error; err != nil {
		return fmt.Errorf("lock tenant root: %w", err)
	}
	ids := append([]string{keepID}, dupIDs...)
	var rows []entity.File
	if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).Where("id IN ?", ids).Order("id").Find(&rows).Error; err != nil {
		return fmt.Errorf("lock duplicate folders: %w", err)
	}
	byID := make(map[string]entity.File, len(rows))
	for _, row := range rows {
		byID[row.ID] = row
	}
	keep, ok := byID[keepID]
	if !ok || keep.Type != "folder" || keep.ParentID != parentID || (owned != nil && !owned(keep)) {
		return ErrDedupSkipped
	}
	merged := 0
	for _, dupID := range dupIDs {
		dup, ok := byID[dupID]
		if !ok || dup.Type != "folder" || dup.ParentID != parentID || dup.Name != keep.Name || dup.TenantID != keep.TenantID || (owned != nil && !owned(dup)) {
			continue
		}
		if err := tx.Model(&entity.File{}).Where("parent_id = ? AND id <> ?", dupID, dupID).Update("parent_id", keepID).Error; err != nil {
			return fmt.Errorf("re-parent the children of %s to %s: %w", dupID, keepID, err)
		}
		if err := tx.Unscoped().Where("id = ?", dupID).Delete(&entity.File{}).Error; err != nil {
			return fmt.Errorf("delete duplicate folder %s: %w", dupID, err)
		}
		merged++
	}
	if merged == 0 {
		return ErrDedupSkipped
	}
	return nil
}

// LogDedupResult logs the outcome of a duplicate-folder merge. A skipped
// merge and a lock conflict (1213, 1205: the merge rolled back) change
// nothing and are logged; the next listing repeats the merge.
func LogDedupResult(err error, name, keepID string) {
	switch {
	case err == nil:
		common.Info("Merged duplicate folders", zap.String("name", name), zap.String("kept", keepID))
	case errors.Is(err, ErrDedupSkipped):
		common.Info("Duplicate folders changed placement; merge skipped", zap.String("name", name), zap.String("kept", keepID))
	case IsLockConflict(err):
		common.Warn("Duplicate folder merge hit a lock conflict; skipped", zap.String("name", name), zap.String("kept", keepID), zap.Error(err))
	default:
		common.Error("Failed to merge duplicate folders", err, zap.String("name", name), zap.String("kept", keepID))
	}
}
