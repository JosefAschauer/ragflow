//go:build integration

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
	"testing"
	"time"

	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// The lock pins of the object-lifetime rule, RC-153 unit 3 U1 (design §7
// L5, L6, L6b, L7). They run on the MySQL server of FORKQUERY_TEST_MYSQL_DSN
// (a server DSN ending in "/", never the lab's database) in their own
// database. Each interleaving is driven by explicit steps: a waiter is shown
// to wait by an InnoDB lock wait, not by a sleep.

func fileObjectMySQL(t *testing.T, database string) *gorm.DB {
	t.Helper()
	db := mysqltest.Open(t, database, "")
	if err := db.AutoMigrate(&entity.File{}, &entity.FileCommitItem{}); err != nil {
		t.Fatal(err)
	}
	for _, id := range []string{objF, objG} {
		if err := db.Create(&entity.File{ID: id, ParentID: "root", TenantID: "t", CreatedBy: "u", Name: id, Type: "folder"}).Error; err != nil {
			t.Fatal(err)
		}
	}
	return db
}

// awaitLockWait reports whether some transaction waits for a row lock before
// done closes or the deadline passes.
func awaitLockWait(t *testing.T, db *gorm.DB, done <-chan struct{}) bool {
	t.Helper()
	deadline := time.After(20 * time.Second)
	for {
		var waiting int64
		if err := db.Raw("SELECT COUNT(*) FROM information_schema.innodb_trx WHERE trx_state = 'LOCK WAIT'").Scan(&waiting).Error; err != nil {
			t.Fatal(err)
		}
		if waiting > 0 {
			return true
		}
		select {
		case <-done:
			return false
		case <-deadline:
			return false
		case <-time.After(20 * time.Millisecond):
		}
	}
}

// TestReleaseWaitsForACommitHoldingTheBucketOnMySQL pins L5: a commit holds
// the bucket's folder row with its item not yet committed; a release of the
// same key waits for it and then keeps the object.
func TestReleaseWaitsForACommitHoldingTheBucketOnMySQL(t *testing.T) {
	db := fileObjectMySQL(t, "rc153u3_release_lock_it")
	store := newObjectStoreFake()
	store.put(objF, objKey, "bytes")

	commit := db.Begin()
	var folders []entity.File
	if err := commit.Clauses(clause.Locking{Strength: "UPDATE"}).Where("id = ?", objF).Find(&folders).Error; err != nil {
		t.Fatal(err)
	}
	objectItem(t, commit, "i1", strp(objF), strp(objHash), nil, nil)

	done := make(chan struct{})
	var outcome FileObjectRelease
	var releaseErr error
	go func() {
		defer close(done)
		outcome, _, releaseErr = ReleaseFileObject(context.Background(), db, store, objF, objKey)
	}()
	waited := awaitLockWait(t, db, done)
	if err := commit.Commit().Error; err != nil {
		t.Fatal(err)
	}
	<-done
	if releaseErr != nil || outcome != FileObjectKept || !store.has(objF, objKey) {
		t.Fatalf("waited %v, outcome %q, err %v, present %v; want release to wait and keep the object", waited, outcome, releaseErr, store.has(objF, objKey))
	}
}

// TestAdmissionAfterTheDeleteDropsTheOldSideOnMySQL pins L6: T fixes its
// snapshot first, the deleter then commits the delete of the only namer, and
// T's admission must not find it (a plain read would, from the snapshot).
// The deleter's release then removes the object, and no row names it.
func TestAdmissionAfterTheDeleteDropsTheOldSideOnMySQL(t *testing.T) {
	db := fileObjectMySQL(t, "rc153u3_admission_after_it")
	testAdmissionAfterTheDelete(t, db, false)
}

// TestAdmissionBeforeTheDeleteKeepsTheObjectOnMySQL pins L6b: T's admission
// first; the deleter's row delete waits for T, and its release after T's
// commit keeps the object that T's new item names.
func TestAdmissionBeforeTheDeleteKeepsTheObjectOnMySQL(t *testing.T) {
	db := fileObjectMySQL(t, "rc153u3_admission_before_it")
	testAdmissionBeforeTheDelete(t, db, false)
}

// TestAdmissionWithTheBucketRowGoneOnMySQL pins L7: L6 and L6b with the old
// bucket's folder row already deleted. Neither the admission nor release may
// need it.
func TestAdmissionWithTheBucketRowGoneOnMySQL(t *testing.T) {
	db := fileObjectMySQL(t, "rc153u3_admission_gone_it")
	testAdmissionAfterTheDelete(t, db, true)
	db = fileObjectMySQL(t, "rc153u3_admission_gone_it")
	testAdmissionBeforeTheDelete(t, db, true)
}

func testAdmissionAfterTheDelete(t *testing.T, db *gorm.DB, bucketGone bool) {
	ctx := context.Background()
	store := newObjectStoreFake()
	store.put(objF, objKey, "bytes")
	objectItem(t, db, "i1", strp(objF), strp(objHash), nil, nil)
	if bucketGone {
		if err := db.Where("id = ?", objF).Delete(&entity.File{}).Error; err != nil {
			t.Fatal(err)
		}
	}

	tx := db.Begin()
	defer tx.Rollback()
	var snapshot int64
	if err := tx.Model(&entity.FileCommitItem{}).Count(&snapshot).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Where("id = ?", "i1").Delete(&entity.FileCommitItem{}).Error; err != nil {
		t.Fatal(err)
	}
	namer, err := LockFileObjectNamer(ctx, tx, objF, objHash)
	if err != nil {
		t.Fatal(err)
	}
	if namer != nil {
		t.Fatalf("admission found %v after its delete committed; want no namer", namer)
	}
	if err := tx.Commit().Error; err != nil {
		t.Fatal(err)
	}
	outcome, _, err := ReleaseFileObject(ctx, db, store, objF, objKey)
	if err != nil || outcome != FileObjectRemoved {
		t.Fatalf("release %q, %v; want removed", outcome, err)
	}
}

func testAdmissionBeforeTheDelete(t *testing.T, db *gorm.DB, bucketGone bool) {
	ctx := context.Background()
	store := newObjectStoreFake()
	store.put(objF, objKey, "bytes")
	objectItem(t, db, "i1", strp(objF), strp(objHash), nil, nil)
	if bucketGone {
		if err := db.Where("id = ?", objF).Delete(&entity.File{}).Error; err != nil {
			t.Fatal(err)
		}
	}

	tx := db.Begin()
	defer tx.Rollback()
	var snapshot int64
	if err := tx.Model(&entity.FileCommitItem{}).Count(&snapshot).Error; err != nil {
		t.Fatal(err)
	}
	namer, err := LockFileObjectNamer(ctx, tx, objF, objHash)
	if err != nil || namer == nil {
		t.Fatalf("admission %v, %v; want item i1", namer, err)
	}

	// The deleter: rows first, then release.
	done := make(chan struct{})
	var deleteErr error
	go func() {
		defer close(done)
		if deleteErr = db.Where("id = ?", "i1").Delete(&entity.FileCommitItem{}).Error; deleteErr != nil {
			return
		}
		_, _, deleteErr = ReleaseFileObject(ctx, db, store, objF, objKey)
	}()
	waited := awaitLockWait(t, db, done)
	objectItem(t, tx, "i2", strp(objG), strp("other"), strp(objF), strp(objHash))
	if err := tx.Commit().Error; err != nil {
		t.Fatal(err)
	}
	<-done
	if deleteErr != nil || !waited || !store.has(objF, objKey) {
		t.Fatalf("deleter waited %v, err %v, object present %v; want the delete to wait and the object kept for i2", waited, deleteErr, store.has(objF, objKey))
	}
	var item entity.FileCommitItem
	if err := db.Where("id = ?", "i2").Take(&item).Error; err != nil || item.OldBucket == nil || *item.OldBucket != objF {
		t.Fatalf("item i2 %+v, %v; want its old side (F, S)", item, err)
	}
}

// TestDedupAgainstACommitLockOrderOnMySQL pins the X1 cell "commit against
// dedup" (review r2 R2-1): a commit through a non-root folder P holds P and a
// target X under the duplicate D, then wants D; the merge holds the root, K
// and D and its re-parent needs X. InnoDB aborts one of them. Here the commit
// is a raw transaction in the commit's lock order. Either the merge answers a
// lock conflict with nothing changed (dedup-skipped on conflict, logged), or
// the commit side is the victim and the merge completes.
func TestDedupAgainstACommitLockOrderOnMySQL(t *testing.T) {
	db := fileObjectMySQL(t, "rc153u3_x1_dedup_it")
	for _, row := range []entity.File{
		{ID: "R", ParentID: "R", TenantID: "t", CreatedBy: "u", Name: "/", Type: "folder"},
		{ID: "P", ParentID: "R", TenantID: "t", CreatedBy: "u", Name: ".knowledgebase", Type: "folder"},
		{ID: "K", ParentID: "P", TenantID: "t", CreatedBy: "u", Name: "ds", Type: "folder"},
		{ID: "D", ParentID: "P", TenantID: "t", CreatedBy: "u", Name: "ds", Type: "folder"},
	} {
		if err := db.Create(&row).Error; err != nil {
			t.Fatal(err)
		}
	}
	objectFile(t, db, "X", "D", "k")

	commit := db.Begin()
	defer commit.Rollback()
	var held []entity.File
	for _, id := range []string{"P", "X"} {
		if err := commit.Clauses(clause.Locking{Strength: "UPDATE"}).Where("id = ?", id).Find(&held).Error; err != nil {
			t.Fatal(err)
		}
	}
	done := make(chan struct{})
	var mergeErr error
	go func() {
		defer close(done)
		mergeErr = MergeDuplicateFolders(context.Background(), db, "t", "P", "K", []string{"D"})
	}()
	if !awaitLockWait(t, db, done) {
		t.Fatalf("the merge did not wait for X: %v", mergeErr)
	}
	commitErr := commit.Clauses(clause.Locking{Strength: "UPDATE"}).Where("id = ?", "D").Find(&held).Error
	if commitErr == nil {
		commitErr = commit.Commit().Error
	} else {
		commit.Rollback()
	}
	<-done
	switch {
	case IsLockConflict(mergeErr) && commitErr == nil:
		if parent, ok := parentOf(t, db, "X"); !ok || parent != "D" {
			t.Fatalf("the aborted merge changed X: parent %s, %v", parent, ok)
		}
		if _, ok := parentOf(t, db, "D"); !ok {
			t.Fatal("the aborted merge deleted D")
		}
	case IsLockConflict(commitErr) && mergeErr == nil:
		if parent, _ := parentOf(t, db, "X"); parent != "K" {
			t.Fatalf("X parent %s after the merge, want K", parent)
		}
	default:
		t.Fatalf("merge %v, commit %v; want exactly one lock-conflict victim", mergeErr, commitErr)
	}
}

// TestAdmissionOfAbsentHashesTakesNoRangeLockOnMySQL pins the lock footprint
// of the old-side admission (review r2 R2-2): two commits each admit an old
// side whose hash no row names, then each inserts an item with a hash that
// falls into the other's would-be gap. A range FOR SHARE on the hash index
// would hold next-key and gap locks on the (here empty) index, so each insert
// would wait for the other commit: a deadlock. The primary-key shape locks
// nothing when there is no candidate: both commits go through without waiting.
func TestAdmissionOfAbsentHashesTakesNoRangeLockOnMySQL(t *testing.T) {
	db := fileObjectMySQL(t, "rc153u3_admission_footprint_it")
	ctx := context.Background()
	const absent1 = "1000000000000000000000000000000000000000000000000000000000000000"
	const absent2 = "f000000000000000000000000000000000000000000000000000000000000000"
	first, second := db.Begin(), db.Begin()
	defer first.Rollback()
	defer second.Rollback()
	for i, tx := range []*gorm.DB{first, second} {
		var snapshot int64
		if err := tx.Model(&entity.FileCommitItem{}).Count(&snapshot).Error; err != nil {
			t.Fatal(err)
		}
		hash := absent1
		if i == 1 {
			hash = absent2
		}
		if namer, err := LockFileObjectNamer(ctx, tx, objF, hash); err != nil || namer != nil {
			t.Fatalf("admission %d: %v, %v; want no namer", i, namer, err)
		}
	}
	done := make(chan struct{})
	var secondErr error
	go func() {
		defer close(done)
		secondErr = second.Create(&entity.FileCommitItem{ID: "i-second", CommitID: "c2", FileID: "x2", Operation: "add",
			NewHash: strp("0800000000000000000000000000000000000000000000000000000000000000"), NewBucket: strp(objF)}).Error
	}()
	waited := awaitLockWait(t, db, done)
	firstErr := first.Create(&entity.FileCommitItem{ID: "i-first", CommitID: "c1", FileID: "x1", Operation: "add",
		NewHash: strp("e800000000000000000000000000000000000000000000000000000000000000"), NewBucket: strp(objF)}).Error
	<-done
	if waited || firstErr != nil || secondErr != nil {
		t.Fatalf("an insert waited (%v); first %v, second %v; want no lock between the two admissions", waited, firstErr, secondErr)
	}
	if err := first.Commit().Error; err != nil {
		t.Fatal(err)
	}
	if err := second.Commit().Error; err != nil {
		t.Fatal(err)
	}
}
