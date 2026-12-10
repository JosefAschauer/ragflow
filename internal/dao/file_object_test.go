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
	"strings"
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/driver/mysql"
	"gorm.io/gorm"

	"ragflow/internal/entity"
)

// Pins of the object-lifetime rule, RC-153 unit 3 U1
// (docs/develop/audits/rc153_items13_20261116/design.md §3.2, §7 "U1").
// Fixture: folder F (the bucket), folder G, hash S.

const (
	objF    = "folder-f"
	objG    = "folder-g"
	objHash = "5555555555555555555555555555555555555555555555555555555555555555"
	objKey  = FileObjectKeyPrefix + objHash
)

type objectStoreFake struct {
	objects   map[string][]byte
	removes   int
	removeErr error
	existsErr error
}

func newObjectStoreFake() *objectStoreFake {
	return &objectStoreFake{objects: map[string][]byte{}}
}

func (s *objectStoreFake) put(bucket, key string, data string) {
	s.objects[bucket+"\x00"+key] = []byte(data)
}

func (s *objectStoreFake) has(bucket, key string) bool {
	_, ok := s.objects[bucket+"\x00"+key]
	return ok
}

func (s *objectStoreFake) ObjectExists(_ context.Context, bucket, key string) (bool, error) {
	if s.existsErr != nil {
		return false, s.existsErr
	}
	return s.has(bucket, key), nil
}

func (s *objectStoreFake) Remove(_ context.Context, bucket, key string, _ ...string) error {
	s.removes++
	if s.removeErr != nil {
		return s.removeErr
	}
	delete(s.objects, bucket+"\x00"+key)
	return nil
}

func setupFileObjectDB(t *testing.T) *gorm.DB {
	t.Helper()
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{TranslateError: true})
	if err != nil {
		t.Fatalf("open sqlite: %v", err)
	}
	if err := db.AutoMigrate(&entity.File{}, &entity.FileCommitItem{}); err != nil {
		t.Fatalf("migrate: %v", err)
	}
	for _, id := range []string{objF, objG} {
		if err := db.Create(&entity.File{ID: id, ParentID: "root", TenantID: "t", CreatedBy: "u", Name: id, Type: "folder"}).Error; err != nil {
			t.Fatal(err)
		}
	}
	return db
}

func objectFile(t *testing.T, db *gorm.DB, id, parentID, location string) {
	t.Helper()
	if err := db.Create(&entity.File{ID: id, ParentID: parentID, TenantID: "t", CreatedBy: "u", Name: id, Type: "txt", Location: &location}).Error; err != nil {
		t.Fatal(err)
	}
}

func objectItem(t *testing.T, db *gorm.DB, id string, newBucket, newHash, oldBucket, oldHash *string) {
	t.Helper()
	if err := db.Create(&entity.FileCommitItem{ID: id, CommitID: "c-" + id, FileID: "x-" + id, Operation: "modify",
		NewBucket: newBucket, NewHash: newHash, OldBucket: oldBucket, OldHash: oldHash}).Error; err != nil {
		t.Fatal(err)
	}
}

func strp(s string) *string { return &s }

// TestFileObjectNamedCells pins the predicate O2, one cell per clause and
// per precision mutant (N1-N3, N5-N7).
func TestFileObjectNamedCells(t *testing.T) {
	cases := []struct {
		name  string
		seed  func(t *testing.T, db *gorm.DB)
		key   string
		named bool
	}{
		{"N1 another File, same parent and location", func(t *testing.T, db *gorm.DB) { objectFile(t, db, "y", objF, objKey) }, objKey, true},
		{"N1b File with a plain key", func(t *testing.T, db *gorm.DB) { objectFile(t, db, "y", objF, "plain.txt") }, "plain.txt", true},
		{"N2 item new side", func(t *testing.T, db *gorm.DB) { objectItem(t, db, "i", strp(objF), strp(objHash), nil, nil) }, objKey, true},
		{"N3 item old side only", func(t *testing.T, db *gorm.DB) {
			objectItem(t, db, "i", strp(objG), strp("other"), strp(objF), strp(objHash))
		}, objKey, true},
		{"N5 item, same hash, other bucket", func(t *testing.T, db *gorm.DB) {
			objectItem(t, db, "i", strp(objG), strp(objHash), strp(objG), strp(objHash))
		}, objKey, false},
		{"N5b item with the hash and no bucket", func(t *testing.T, db *gorm.DB) { objectItem(t, db, "i", nil, strp(objHash), nil, strp(objHash)) }, objKey, false},
		{"N6 File, same location, other parent", func(t *testing.T, db *gorm.DB) { objectFile(t, db, "y", objG, objKey) }, objKey, false},
		{"N7 plain key equal to the hash, item names the hash", func(t *testing.T, db *gorm.DB) {
			objectItem(t, db, "i", strp(objF), strp(objHash), strp(objF), strp(objHash))
		}, objHash, false},
		{"control: nothing", func(t *testing.T, db *gorm.DB) {}, objKey, false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			db := setupFileObjectDB(t)
			tc.seed(t, db)
			namer, err := FileObjectNamed(context.Background(), db, objF, tc.key)
			if err != nil {
				t.Fatal(err)
			}
			if (namer != nil) != tc.named {
				t.Fatalf("named = %v (%v), want %v", namer != nil, namer, tc.named)
			}
		})
	}
}

// TestReleaseFileObjectCells pins release (L1-L4, L8): a named object is kept
// and stays readable, an unnamed one goes, a missing one is no error, a
// storage error keeps the object and is returned, and a bucket without a
// folder row is no error.
func TestReleaseFileObjectCells(t *testing.T) {
	ctx := context.Background()
	t.Run("L1 named: kept, no Remove", func(t *testing.T) {
		db := setupFileObjectDB(t)
		store := newObjectStoreFake()
		store.put(objF, objKey, "bytes")
		objectItem(t, db, "i", strp(objF), strp(objHash), nil, nil)
		outcome, namer, err := ReleaseFileObject(ctx, db, store, objF, objKey)
		if err != nil || outcome != FileObjectKept || namer == nil || namer.ID != "i" {
			t.Fatalf("outcome %q namer %v err %v; want kept by item i", outcome, namer, err)
		}
		if store.removes != 0 || !store.has(objF, objKey) {
			t.Fatalf("removes %d, present %v; want the object kept", store.removes, store.has(objF, objKey))
		}
	})
	t.Run("L2 not named: removed", func(t *testing.T) {
		db := setupFileObjectDB(t)
		store := newObjectStoreFake()
		store.put(objF, objKey, "bytes")
		objectItem(t, db, "i", strp(objG), strp(objHash), nil, nil)
		outcome, _, err := ReleaseFileObject(ctx, db, store, objF, objKey)
		if err != nil || outcome != FileObjectRemoved || store.has(objF, objKey) {
			t.Fatalf("outcome %q err %v present %v; want removed", outcome, err, store.has(objF, objKey))
		}
	})
	t.Run("L3 already missing: no error", func(t *testing.T) {
		db := setupFileObjectDB(t)
		store := newObjectStoreFake()
		outcome, _, err := ReleaseFileObject(ctx, db, store, objF, objKey)
		if err != nil || outcome != FileObjectMissing || store.removes != 0 {
			t.Fatalf("outcome %q err %v removes %d; want missing without a Remove", outcome, err, store.removes)
		}
	})
	t.Run("L4 Remove fails: error, object intact", func(t *testing.T) {
		db := setupFileObjectDB(t)
		store := newObjectStoreFake()
		store.put(objF, objKey, "bytes")
		store.removeErr = errors.New("storage down")
		_, _, err := ReleaseFileObject(ctx, db, store, objF, objKey)
		if err == nil || !strings.Contains(err.Error(), "storage down") || !store.has(objF, objKey) {
			t.Fatalf("err %v present %v; want the error and the object intact", err, store.has(objF, objKey))
		}
	})
	t.Run("L4b existence check fails: error, no Remove", func(t *testing.T) {
		db := setupFileObjectDB(t)
		store := newObjectStoreFake()
		store.put(objF, objKey, "bytes")
		store.existsErr = errors.New("stat failed")
		_, _, err := ReleaseFileObject(ctx, db, store, objF, objKey)
		if err == nil || store.removes != 0 || !store.has(objF, objKey) {
			t.Fatalf("err %v removes %d; want the error and no Remove", err, store.removes)
		}
	})
	t.Run("L8 no folder row, unnamed: removed", func(t *testing.T) {
		db := setupFileObjectDB(t)
		store := newObjectStoreFake()
		store.put("gone-folder", objKey, "bytes")
		outcome, _, err := ReleaseFileObject(ctx, db, store, "gone-folder", objKey)
		if err != nil || outcome != FileObjectRemoved || store.has("gone-folder", objKey) {
			t.Fatalf("outcome %q err %v; want removed", outcome, err)
		}
	})
}

// TestLockFileObjectNamerCells pins the old-side admission O6 on SQLite (the
// lock itself needs MySQL, see the integration pins): each namer kind admits,
// nothing admits nothing, and the decision is taken on the rows read by
// primary key after the candidate read, not on the candidates.
func TestLockFileObjectNamerCells(t *testing.T) {
	ctx := context.Background()
	cases := []struct {
		name  string
		seed  func(t *testing.T, db *gorm.DB)
		seam  func(t *testing.T, db *gorm.DB)
		admit bool
	}{
		{"File namer", func(t *testing.T, db *gorm.DB) { objectFile(t, db, "y", objF, objKey) }, nil, true},
		{"item new side", func(t *testing.T, db *gorm.DB) { objectItem(t, db, "i", strp(objF), strp(objHash), nil, nil) }, nil, true},
		{"item old side", func(t *testing.T, db *gorm.DB) { objectItem(t, db, "i", nil, nil, strp(objF), strp(objHash)) }, nil, true},
		{"no namer", func(t *testing.T, db *gorm.DB) { objectItem(t, db, "i", strp(objG), strp(objHash), nil, nil) }, nil, false},
		{"item candidate deleted before the lock", func(t *testing.T, db *gorm.DB) {
			objectItem(t, db, "i", strp(objF), strp(objHash), nil, nil)
		}, func(t *testing.T, db *gorm.DB) {
			if err := db.Where("id = ?", "i").Delete(&entity.FileCommitItem{}).Error; err != nil {
				t.Fatal(err)
			}
		}, false},
		{"File candidate moved before the lock", func(t *testing.T, db *gorm.DB) { objectFile(t, db, "y", objF, objKey) },
			func(t *testing.T, db *gorm.DB) {
				if err := db.Model(&entity.File{}).Where("id = ?", "y").Updates(map[string]interface{}{"parent_id": objG, "location": "moved"}).Error; err != nil {
					t.Fatal(err)
				}
			}, false},
		{"item candidate re-pointed before the lock", func(t *testing.T, db *gorm.DB) {
			objectItem(t, db, "i", nil, nil, strp(objF), strp(objHash))
		}, func(t *testing.T, db *gorm.DB) {
			if err := db.Model(&entity.FileCommitItem{}).Where("id = ?", "i").Update("old_bucket", objG).Error; err != nil {
				t.Fatal(err)
			}
		}, false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			db := setupFileObjectDB(t)
			tc.seed(t, db)
			if tc.seam != nil {
				lockFileObjectNamerSeam = func() { tc.seam(t, db) }
				t.Cleanup(func() { lockFileObjectNamerSeam = nil })
			}
			namer, err := LockFileObjectNamer(ctx, db, objF, objHash)
			if err != nil {
				t.Fatal(err)
			}
			if (namer != nil) != tc.admit {
				t.Fatalf("namer %v, want admitted = %v", namer, tc.admit)
			}
		})
	}
}

// TestLockFileObjectNamerSQLOnMySQL pins the admission's SQL on the MySQL
// dialect (a dry run, no server; design review r2 R2-2): the candidate reads
// take no lock, and the locking reads are FOR SHARE by primary key only, so
// they take no range lock on the non-unique hash, parent or location indexes.
func TestLockFileObjectNamerSQLOnMySQL(t *testing.T) {
	db, err := gorm.Open(mysql.New(mysql.Config{DSN: "u:p@tcp(127.0.0.1:1)/ragflow", SkipInitializeWithVersion: true}),
		&gorm.Config{DryRun: true, DisableAutomaticPing: true})
	if err != nil {
		t.Fatal(err)
	}
	var statements []string
	if err := db.Callback().Query().After("gorm:query").Register("test:sql", func(tx *gorm.DB) {
		statements = append(statements, tx.Statement.SQL.String())
		// The dry run returns no rows; give each candidate read one id so the
		// locking reads are built.
		if ids, ok := tx.Statement.Dest.(*[]string); ok {
			*ids = []string{"candidate"}
		}
	}); err != nil {
		t.Fatal(err)
	}
	if _, err := LockFileObjectNamer(context.Background(), db, objF, objHash); err != nil {
		t.Fatal(err)
	}
	if len(statements) != 5 {
		t.Fatalf("statements %q; want three candidate reads and two locking reads", statements)
	}
	for _, sql := range statements[:3] {
		if strings.Contains(sql, " FOR ") {
			t.Fatalf("candidate read %q takes a lock", sql)
		}
	}
	for _, sql := range statements[3:] {
		if !strings.HasSuffix(sql, "FOR SHARE") {
			t.Fatalf("locking read %q; want FOR SHARE", sql)
		}
		where := sql[strings.Index(sql, "WHERE"):]
		if !strings.HasPrefix(where, "WHERE `id` IN (") && !strings.HasPrefix(where, "WHERE id IN (") {
			t.Fatalf("locking read %q; want a WHERE on the primary key only", sql)
		}
		for _, column := range []string{"hash", "bucket", "parent_id", "location"} {
			if strings.Contains(where, column) {
				t.Fatalf("locking read %q filters on %s; want the primary key only", sql, column)
			}
		}
	}
}

// TestReleaseFileObjectLocksTheBucketRowOnMySQL pins release's first
// statement on the MySQL dialect (dry run): the bucket's folder row FOR
// UPDATE, before the namer reads. Lock behaviour itself is pinned by L5 on
// MySQL (integration tier).
func TestReleaseFileObjectLocksTheBucketRowOnMySQL(t *testing.T) {
	db, err := gorm.Open(mysql.New(mysql.Config{DSN: "u:p@tcp(127.0.0.1:1)/ragflow", SkipInitializeWithVersion: true}),
		&gorm.Config{DryRun: true, DisableAutomaticPing: true})
	if err != nil {
		t.Fatal(err)
	}
	var statements []string
	if err := db.Callback().Query().After("gorm:query").Register("test:sql", func(tx *gorm.DB) {
		statements = append(statements, tx.Statement.SQL.String())
	}); err != nil {
		t.Fatal(err)
	}
	if _, _, err := releaseFileObjectTx(context.Background(), db, newObjectStoreFake(), objF, objKey); err != nil {
		t.Fatal(err)
	}
	if len(statements) != 4 {
		t.Fatalf("statements %q; want the lock and three namer reads", statements)
	}
	if !strings.HasSuffix(statements[0], "FOR UPDATE") || !strings.Contains(statements[0], "id = ?") {
		t.Fatalf("first statement %q; want the bucket row FOR UPDATE", statements[0])
	}
}

// TestAddFileFromKBRequiresTheDatasetFolder pins the DAO knowledgebase File
// writer under the parent lock (RC-153 unit 3 U8, design review r2 F5): a
// missing dataset folder refuses the insert and writes neither the File nor
// the mapping; with the folder present both are written (control).
func TestAddFileFromKBRequiresTheDatasetFolder(t *testing.T) {
	for _, present := range []bool{false, true} {
		t.Run(map[bool]string{false: "folder gone", true: "folder present"}[present], func(t *testing.T) {
			db := setupFileObjectDB(t)
			if err := db.AutoMigrate(&entity.File2Document{}); err != nil {
				t.Fatal(err)
			}
			if present {
				if err := db.Create(&entity.File{ID: "kb-folder", ParentID: objF, TenantID: "t", CreatedBy: "t", Name: "kb", Type: "folder"}).Error; err != nil {
					t.Fatal(err)
				}
			}
			name := "doc.pdf"
			doc := &entity.Document{ID: "doc-1", Name: &name, Type: "pdf"}
			err := NewFileDAO().addFileFromKB(context.Background(), db, doc, "kb-folder", "t", "u", nil)
			var files, mappings int64
			db.Model(&entity.File{}).Where("parent_id = ?", "kb-folder").Count(&files)
			db.Model(&entity.File2Document{}).Count(&mappings)
			if present {
				if err != nil || files != 1 || mappings != 1 {
					t.Fatalf("err %v, files %d, mappings %d; want one of each", err, files, mappings)
				}
				return
			}
			if !errors.Is(err, ErrParentFolderGone) || files != 0 || mappings != 0 {
				t.Fatalf("err %v, files %d, mappings %d; want ErrParentFolderGone and nothing written", err, files, mappings)
			}
		})
	}
}

// TestAddFileFromKBMovesAMappedFileUnderTheFolderLock pins WP17 Must-keep 2
// (DK) on the DAO's mapped branch: a document that already has a mapping has
// its File row moved under the dataset folder and re-owned only with the
// folder's row lock held, in the transaction that writes the row. A missing
// folder refuses the move and leaves the row where it was.
func TestAddFileFromKBMovesAMappedFileUnderTheFolderLock(t *testing.T) {
	for _, present := range []bool{false, true} {
		t.Run(map[bool]string{false: "folder gone", true: "folder present"}[present], func(t *testing.T) {
			db := setupFileObjectDB(t)
			if err := db.AutoMigrate(&entity.File2Document{}); err != nil {
				t.Fatal(err)
			}
			if present {
				if err := db.Create(&entity.File{ID: "kb-folder", ParentID: objF, TenantID: "t", CreatedBy: "t", Name: "kb", Type: "folder"}).Error; err != nil {
					t.Fatal(err)
				}
			}
			if err := db.Create(&entity.File{ID: "linked", ParentID: objF, TenantID: "t", UserID: "old", CreatedBy: "old",
				Name: "doc.pdf", Type: "pdf", SourceType: string(entity.FileSourceKnowledgebase)}).Error; err != nil {
				t.Fatal(err)
			}
			fileID, docID := "linked", "doc-1"
			if err := db.Create(&entity.File2Document{ID: "m-1", FileID: &fileID, DocumentID: &docID}).Error; err != nil {
				t.Fatal(err)
			}
			type event struct {
				what string
				pool gorm.ConnPool
			}
			var events []event
			if err := db.Callback().Query().Before("gorm:query").Register("test:mapped-lock", func(tx *gorm.DB) {
				if _, locking := tx.Statement.Clauses["FOR"]; locking && tx.Statement.Table == "file" {
					events = append(events, event{"lock file", tx.Statement.ConnPool})
				}
			}); err != nil {
				t.Fatal(err)
			}
			if err := db.Callback().Update().Before("gorm:update").Register("test:mapped-update", func(tx *gorm.DB) {
				if tx.Statement.Table == "file" {
					events = append(events, event{"update file", tx.Statement.ConnPool})
				}
			}); err != nil {
				t.Fatal(err)
			}
			doc := &entity.Document{ID: docID, Type: "pdf"}
			err := NewFileDAO().addFileFromKB(context.Background(), db, doc, "kb-folder", "t", "u", NewFile2DocumentDAO())
			var row entity.File
			if e := db.Where("id = ?", "linked").Take(&row).Error; e != nil {
				t.Fatal(e)
			}
			if !present {
				if !errors.Is(err, ErrParentFolderGone) || row.ParentID != objF || row.UserID != "old" {
					t.Fatalf("err %v, parent %s, owner %s; want ErrParentFolderGone and the row unchanged", err, row.ParentID, row.UserID)
				}
				return
			}
			if err != nil || row.ParentID != "kb-folder" || row.UserID != "u" {
				t.Fatalf("err %v, parent %s, owner %s; want the row under kb-folder, owned by u", err, row.ParentID, row.UserID)
			}
			if len(events) != 2 || events[0].what != "lock file" || events[1].what != "update file" {
				t.Fatalf("statements %v; want the folder lock, then the update", events)
			}
			if _, inTx := events[0].pool.(gorm.TxCommitter); !inTx || events[1].pool != events[0].pool {
				t.Fatalf("the folder lock (%T) and the update are not on one transaction", events[0].pool)
			}
		})
	}
}

// TestLockParentFolderRequiresAFolder pins the parent check: a missing row
// and a non-folder row are both parent-gone; a folder is returned.
func TestLockParentFolderRequiresAFolder(t *testing.T) {
	db := setupFileObjectDB(t)
	objectFile(t, db, "a-file", objF, "k")
	for id, want := range map[string]bool{objF: true, "a-file": false, "missing": false} {
		folder, err := LockParentFolder(context.Background(), db, id)
		if want != (err == nil && folder != nil && folder.ID == id) || (!want && !errors.Is(err, ErrParentFolderGone)) {
			t.Fatalf("LockParentFolder(%s) = %v, %v; want ok = %v", id, folder, err, want)
		}
	}
}

// dedupTree seeds tenant t's root R with duplicates K (kept) and D named
// "dup" under R, C under D, and a File under D.
func dedupTree(t *testing.T) *gorm.DB {
	t.Helper()
	db := setupFileObjectDB(t)
	for _, row := range []entity.File{
		{ID: "R", ParentID: "R", TenantID: "t", CreatedBy: "u", Name: "/", Type: "folder"},
		{ID: "K", ParentID: "R", TenantID: "t", CreatedBy: "u", Name: "dup", Type: "folder"},
		{ID: "D", ParentID: "R", TenantID: "t", CreatedBy: "u", Name: "dup", Type: "folder"},
		{ID: "C", ParentID: "D", TenantID: "t", CreatedBy: "u", Name: "c", Type: "folder"},
	} {
		if err := db.Create(&row).Error; err != nil {
			t.Fatal(err)
		}
	}
	objectFile(t, db, "in-d", "D", "k")
	return db
}

func parentOf(t *testing.T, db *gorm.DB, id string) (string, bool) {
	t.Helper()
	var rows []entity.File
	if err := db.Where("id = ?", id).Find(&rows).Error; err != nil {
		t.Fatal(err)
	}
	if len(rows) == 0 {
		return "", false
	}
	return rows[0].ParentID, true
}

// DD1 (review F4): K moves under D's child C after the duplicate listing and
// before the merge's transaction. The merge re-reads placement under the root
// lock and skips; nothing changes, so no parent_id cycle (K -> C -> K).
func TestMergeDuplicateFolders_DD1_SkipsWhenPlacementChanged(t *testing.T) {
	cases := map[string]func(db *gorm.DB) error{
		"kept folder moved under the duplicate's child": func(db *gorm.DB) error {
			return db.Model(&entity.File{}).Where("id = ?", "K").Update("parent_id", "C").Error
		},
		"duplicate moved away": func(db *gorm.DB) error {
			return db.Model(&entity.File{}).Where("id = ?", "D").Update("parent_id", objG).Error
		},
		"duplicate renamed": func(db *gorm.DB) error {
			return db.Model(&entity.File{}).Where("id = ?", "D").Update("name", "other").Error
		},
	}
	for name, change := range cases {
		t.Run(name, func(t *testing.T) {
			db := dedupTree(t)
			mergeDuplicateFoldersSeam = func() {
				if err := change(db); err != nil {
					t.Fatal(err)
				}
			}
			t.Cleanup(func() { mergeDuplicateFoldersSeam = nil })
			if err := MergeDuplicateFolders(context.Background(), db, "t", "R", "K", []string{"D"}); !errors.Is(err, ErrDedupSkipped) {
				t.Fatalf("merge err %v, want ErrDedupSkipped", err)
			}
			if _, ok := parentOf(t, db, "D"); !ok {
				t.Fatal("the duplicate was deleted")
			}
			if parent, _ := parentOf(t, db, "C"); parent != "D" {
				t.Fatalf("C re-parented to %s", parent)
			}
			if parent, _ := parentOf(t, db, "in-d"); parent != "D" {
				t.Fatalf("the File under D re-parented to %s", parent)
			}
		})
	}
}

// DD2 (control): plain duplicates merge: D's children go to K and D goes;
// with two duplicates of which one moved away, the other still merges.
func TestMergeDuplicateFolders_DD2_MergesPlainDuplicates(t *testing.T) {
	t.Run("one duplicate", func(t *testing.T) {
		db := dedupTree(t)
		if err := MergeDuplicateFolders(context.Background(), db, "t", "R", "K", []string{"D"}); err != nil {
			t.Fatal(err)
		}
		if _, ok := parentOf(t, db, "D"); ok {
			t.Fatal("the duplicate stays")
		}
		for _, child := range []string{"C", "in-d"} {
			if parent, _ := parentOf(t, db, child); parent != "K" {
				t.Fatalf("%s parent %s, want K", child, parent)
			}
		}
	})
	t.Run("one of two duplicates moved away", func(t *testing.T) {
		db := dedupTree(t)
		if err := db.Create(&entity.File{ID: "D2", ParentID: objG, TenantID: "t", CreatedBy: "u", Name: "dup", Type: "folder"}).Error; err != nil {
			t.Fatal(err)
		}
		if err := MergeDuplicateFolders(context.Background(), db, "t", "R", "K", []string{"D2", "D"}); err != nil {
			t.Fatal(err)
		}
		if _, ok := parentOf(t, db, "D2"); !ok {
			t.Fatal("the duplicate that moved away was deleted")
		}
		if _, ok := parentOf(t, db, "D"); ok {
			t.Fatal("the duplicate in place stays")
		}
	})
}

// DD2 for the two DAO writers: InitDatasetDocs merges duplicate
// ".knowledgebase" folders, newAFileFromDataset duplicate dataset folders.
func TestDatasetFolderWritersMergeDuplicates(t *testing.T) {
	ctx := context.Background()
	seed := func(t *testing.T, db *gorm.DB, name, parent string) {
		t.Helper()
		first, second := int64(1), int64(2)
		for _, row := range []entity.File{
			{ID: "R", ParentID: "R", TenantID: "t", CreatedBy: "u", Name: "/", Type: "folder"},
			{ID: "P", ParentID: "R", TenantID: "t", CreatedBy: "u", Name: DatasetFolderName, Type: "folder"},
		} {
			if err := db.Create(&row).Error; err != nil {
				t.Fatal(err)
			}
		}
		keep := entity.File{ID: "K", ParentID: parent, TenantID: "t", UserID: "u", CreatedBy: "u", Name: name, Type: "folder", SourceType: "knowledgebase"}
		keep.CreateTime = &first
		dup := entity.File{ID: "D", ParentID: parent, TenantID: "t", UserID: "u", CreatedBy: "u", Name: name, Type: "folder", SourceType: "knowledgebase"}
		dup.CreateTime = &second
		for _, row := range []entity.File{keep, dup} {
			if err := db.Create(&row).Error; err != nil {
				t.Fatal(err)
			}
		}
		objectFile(t, db, "in-d", "D", "k")
	}
	t.Run("InitDatasetDocs", func(t *testing.T) {
		db := setupFileObjectDB(t)
		seed(t, db, DatasetFolderName, "R")
		if err := db.Where("id = ?", "P").Delete(&entity.File{}).Error; err != nil {
			t.Fatal(err)
		}
		// InitDatasetDocs merges only for a tenant that has a dataset.
		if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.Document{}); err != nil {
			t.Fatal(err)
		}
		if err := db.Create(&entity.Knowledgebase{ID: "kb-1", TenantID: "t", Name: "dataset", CreatedBy: "u"}).Error; err != nil {
			t.Fatal(err)
		}
		if err := NewFileDAO().InitDatasetDocs(ctx, db, "R", "t", nil); err != nil {
			t.Fatal(err)
		}
		if _, ok := parentOf(t, db, "D"); ok {
			t.Fatal("the duplicate stays")
		}
		if parent, _ := parentOf(t, db, "in-d"); parent != "K" {
			t.Fatalf("child parent %s, want K", parent)
		}
	})
	t.Run("newAFileFromDataset", func(t *testing.T) {
		db := setupFileObjectDB(t)
		seed(t, db, "dataset", "P")
		kept, err := NewFileDAO().newAFileFromDataset(ctx, db, "t", "u", "dataset", "P")
		if err != nil || kept.ID != "K" {
			t.Fatalf("kept %v, %v; want K", kept, err)
		}
		if _, ok := parentOf(t, db, "D"); ok {
			t.Fatal("the duplicate stays")
		}
		if parent, _ := parentOf(t, db, "in-d"); parent != "K" {
			t.Fatalf("child parent %s, want K", parent)
		}
	})
}

// S2-F1 / RC-592: a regular file named like a dataset folder is never taken as
// the folder. newAFileFromDataset creates the folder beside a same-name file;
// InitDatasetDocs takes the ".knowledgebase" folder as the container, not an
// older same-name file; both files stay as they were.
func TestDatasetFolderWritersSelectFoldersOnly(t *testing.T) {
	ctx := context.Background()
	t.Run("newAFileFromDataset", func(t *testing.T) {
		db := setupFileObjectDB(t)
		for _, row := range []entity.File{
			{ID: "R", ParentID: "R", TenantID: "t", CreatedBy: "u", Name: "/", Type: "folder"},
			{ID: "P", ParentID: "R", TenantID: "t", CreatedBy: "u", Name: DatasetFolderName, Type: "folder", SourceType: "knowledgebase"},
			{ID: "F", ParentID: "P", TenantID: "t", UserID: "u", CreatedBy: "u", Name: "dataset", Type: "txt"},
		} {
			if err := db.Create(&row).Error; err != nil {
				t.Fatal(err)
			}
		}
		got, err := NewFileDAO().newAFileFromDataset(ctx, db, "t", "u", "dataset", "P")
		if err != nil {
			t.Fatal(err)
		}
		if got.ID == "F" || got.Type != "folder" || got.ParentID != "P" {
			t.Fatalf("dataset folder %s (type %s, parent %s); want a new folder under P", got.ID, got.Type, got.ParentID)
		}
		var file entity.File
		if err := db.Where("id = ?", "F").Take(&file).Error; err != nil || file.ParentID != "P" || file.Type != "txt" || file.UserID != "u" {
			t.Fatalf("file F %+v, %v; want it untouched", file, err)
		}
	})
	t.Run("InitDatasetDocs container", func(t *testing.T) {
		db := setupFileObjectDB(t)
		if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.Document{}); err != nil {
			t.Fatal(err)
		}
		older, newer := int64(1), int64(2)
		file := entity.File{ID: "F", ParentID: "R", TenantID: "t", UserID: "u", CreatedBy: "u", Name: DatasetFolderName, Type: "txt", SourceType: "knowledgebase"}
		file.CreateTime = &older
		folder := entity.File{ID: "P", ParentID: "R", TenantID: "t", CreatedBy: "u", Name: DatasetFolderName, Type: "folder", SourceType: "knowledgebase"}
		folder.CreateTime = &newer
		for _, row := range []entity.File{
			{ID: "R", ParentID: "R", TenantID: "t", CreatedBy: "u", Name: "/", Type: "folder"}, file, folder,
		} {
			if err := db.Create(&row).Error; err != nil {
				t.Fatal(err)
			}
		}
		if err := db.Create(&entity.Knowledgebase{ID: "kb-1", TenantID: "t", Name: "dataset", CreatedBy: "u"}).Error; err != nil {
			t.Fatal(err)
		}
		// Precondition: the untyped container select (create_time order) would
		// list the file first.
		var untyped []entity.File
		if err := db.Where("name = ? AND parent_id = ? AND tenant_id = ? AND source_type = ?", DatasetFolderName, "R", "t", "knowledgebase").
			Order("create_time ASC").Find(&untyped).Error; err != nil || len(untyped) != 2 || untyped[0].ID != "F" {
			t.Fatalf("precondition: untyped container listing %v, %v; want F first", untyped, err)
		}
		if err := NewFileDAO().InitDatasetDocs(ctx, db, "R", "t", nil); err != nil {
			t.Fatal(err)
		}
		var datasetFolders []entity.File
		if err := db.Where("name = ? AND tenant_id = ?", "dataset", "t").Find(&datasetFolders).Error; err != nil || len(datasetFolders) != 1 {
			t.Fatalf("dataset folders %v, %v; want one", datasetFolders, err)
		}
		if datasetFolders[0].ParentID != "P" {
			t.Fatalf("dataset folder parent_id %s; want the .knowledgebase folder P", datasetFolders[0].ParentID)
		}
		var kept entity.File
		if err := db.Where("id = ?", "F").Take(&kept).Error; err != nil || kept.ParentID != "R" || kept.Type != "txt" || kept.UserID != "u" {
			t.Fatalf("file F %+v, %v; want it untouched", kept, err)
		}
	})
}

// S2-F1 / RC-592 guard: the merge re-checks the type on the rows it locked. A
// same-name regular file is neither merged into a folder nor kept in place of
// one: ErrDedupSkipped, and every row and child stays.
func TestMergeDuplicateFoldersRefusesANonFolder(t *testing.T) {
	t.Run("duplicate is a file", func(t *testing.T) {
		db := dedupTree(t)
		if err := db.Create(&entity.File{ID: "F", ParentID: "R", TenantID: "t", CreatedBy: "u", Name: "dup", Type: "txt"}).Error; err != nil {
			t.Fatal(err)
		}
		// A row pointing at the file (the schema does not forbid it).
		if err := db.Create(&entity.File{ID: "under-f", ParentID: "F", TenantID: "t", CreatedBy: "u", Name: "x", Type: "txt"}).Error; err != nil {
			t.Fatal(err)
		}
		if err := MergeDuplicateFolders(context.Background(), db, "t", "R", "K", []string{"F"}); !errors.Is(err, ErrDedupSkipped) {
			t.Fatalf("merge err %v, want ErrDedupSkipped", err)
		}
		if _, ok := parentOf(t, db, "F"); !ok {
			t.Fatal("the file was deleted")
		}
		if parent, _ := parentOf(t, db, "under-f"); parent != "F" {
			t.Fatalf("the row under the file re-parented to %s", parent)
		}
	})
	t.Run("kept row is a file", func(t *testing.T) {
		db := dedupTree(t)
		if err := db.Create(&entity.File{ID: "F", ParentID: "R", TenantID: "t", CreatedBy: "u", Name: "dup", Type: "txt"}).Error; err != nil {
			t.Fatal(err)
		}
		if err := MergeDuplicateFolders(context.Background(), db, "t", "R", "F", []string{"D"}); !errors.Is(err, ErrDedupSkipped) {
			t.Fatalf("merge err %v, want ErrDedupSkipped", err)
		}
		if _, ok := parentOf(t, db, "D"); !ok {
			t.Fatal("the folder was deleted")
		}
		for _, child := range []string{"C", "in-d"} {
			if parent, _ := parentOf(t, db, child); parent != "D" {
				t.Fatalf("%s re-parented to %s", child, parent)
			}
		}
	})
}

// TestDatasetFolderWriterMergesOnlyItsOwnersFolders pins C11 and the owner
// re-check of the dataset-folder merge (WP17 U2 layer 2): newAFileFromDataset
// lists the dataset owner's folders under the parent, and the merge re-checks
// that ownership on the locked rows. A same-name folder of another owner is
// neither returned nor merged; a duplicate or kept folder whose owner changes
// between the listing and the lock is left alone.
func TestDatasetFolderWriterMergesOnlyItsOwnersFolders(t *testing.T) {
	ctx := context.Background()
	seed := func(t *testing.T, keepOwner, dupOwner string) *gorm.DB {
		t.Helper()
		db := setupFileObjectDB(t)
		first, second := int64(1), int64(2)
		for _, row := range []entity.File{
			{ID: "R", ParentID: "R", TenantID: "t", CreatedBy: "u", Name: "/", Type: "folder"},
			{ID: "P", ParentID: "R", TenantID: "t", CreatedBy: "u", Name: DatasetFolderName, Type: "folder"},
		} {
			if err := db.Create(&row).Error; err != nil {
				t.Fatal(err)
			}
		}
		keep := entity.File{ID: "K", ParentID: "P", TenantID: "t", UserID: keepOwner, CreatedBy: keepOwner, Name: "dataset", Type: "folder"}
		keep.CreateTime = &first
		dup := entity.File{ID: "D", ParentID: "P", TenantID: "t", UserID: dupOwner, CreatedBy: dupOwner, Name: "dataset", Type: "folder"}
		dup.CreateTime = &second
		for _, row := range []entity.File{keep, dup} {
			if err := db.Create(&row).Error; err != nil {
				t.Fatal(err)
			}
		}
		objectFile(t, db, "in-d", "D", "k")
		return db
	}
	t.Run("other owner's folder", func(t *testing.T) {
		db := seed(t, "other", "other")
		got, err := NewFileDAO().newAFileFromDataset(ctx, db, "t", "u", "dataset", "P")
		if err != nil || got.ID == "K" || got.ID == "D" || got.UserID != "u" {
			t.Fatalf("got %+v, %v; want a new folder owned by u", got, err)
		}
		if _, ok := parentOf(t, db, "D"); !ok {
			t.Fatal("another owner's folder was merged")
		}
	})
	t.Run("legacy tenant-owned folder", func(t *testing.T) {
		db := seed(t, "u", "u")
		if err := db.Model(&entity.File{}).Where("id = ?", "K").Update("user_id", "t").Error; err != nil {
			t.Fatal(err)
		}
		got, err := NewFileDAO().newAFileFromDataset(ctx, db, "t", "u", "dataset", "P")
		if err != nil || got.ID != "K" || got.UserID != "u" {
			t.Fatalf("got %+v, %v; want K re-owned by u", got, err)
		}
		if owner, _ := ownerOf(t, db, "K"); owner != "u" {
			t.Fatalf("stored owner of K %q, want u", owner)
		}
		if _, ok := parentOf(t, db, "D"); ok {
			t.Fatal("the same owner's duplicate stays")
		}
	})
	flips := map[string]string{"duplicate re-owned": "D", "kept folder re-owned": "K"}
	for name, id := range flips {
		t.Run(name, func(t *testing.T) {
			db := seed(t, "u", "u")
			mergeDuplicateFoldersSeam = func() {
				if err := db.Model(&entity.File{}).Where("id = ?", id).Update("user_id", "other").Error; err != nil {
					t.Fatal(err)
				}
			}
			t.Cleanup(func() { mergeDuplicateFoldersSeam = nil })
			if _, err := NewFileDAO().newAFileFromDataset(ctx, db, "t", "u", "dataset", "P"); err != nil {
				t.Fatal(err)
			}
			if _, ok := parentOf(t, db, "D"); !ok {
				t.Fatal("the merge ran across an owner change")
			}
			if parent, _ := parentOf(t, db, "in-d"); parent != "D" {
				t.Fatalf("child parent %s, want D", parent)
			}
		})
	}
}

func ownerOf(t *testing.T, db *gorm.DB, id string) (string, bool) {
	t.Helper()
	var rows []entity.File
	if err := db.Where("id = ?", id).Find(&rows).Error; err != nil {
		t.Fatal(err)
	}
	if len(rows) == 0 {
		return "", false
	}
	return rows[0].UserID, true
}

// TestMergeDuplicateFoldersLocksTheRootFirstOnMySQL pins the merge's lock
// order on the MySQL dialect (a dry run; review r2 R2-1): the tenant root row
// FOR UPDATE alone, first, then the kept and duplicate rows by primary key in
// id order. A folder move takes the root first too, so the two never wait on
// each other in opposite orders. DD3 pins the waiting on MySQL.
func TestMergeDuplicateFoldersLocksTheRootFirstOnMySQL(t *testing.T) {
	db, err := gorm.Open(mysql.New(mysql.Config{DSN: "u:p@tcp(127.0.0.1:1)/ragflow", SkipInitializeWithVersion: true}),
		&gorm.Config{DryRun: true, DisableAutomaticPing: true})
	if err != nil {
		t.Fatal(err)
	}
	var statements []string
	if err := db.Callback().Query().After("gorm:query").Register("test:sql", func(tx *gorm.DB) {
		statements = append(statements, tx.Statement.SQL.String())
	}); err != nil {
		t.Fatal(err)
	}
	if err := mergeDuplicateFoldersTx(db, "R", "R", "K", []string{"D"}, nil); !errors.Is(err, ErrDedupSkipped) {
		t.Fatalf("dry run err %v, want ErrDedupSkipped (no rows)", err)
	}
	if len(statements) != 2 {
		t.Fatalf("statements %q; want the root lock, then the duplicate set", statements)
	}
	if !strings.HasSuffix(statements[0], "FOR UPDATE") || !strings.Contains(statements[0], "id = ?") {
		t.Fatalf("first statement %q; want the root row alone FOR UPDATE", statements[0])
	}
	if !strings.HasSuffix(statements[1], "FOR UPDATE") || !strings.Contains(statements[1], "IN (?,?)") || strings.Contains(statements[1], "parent_id") {
		t.Fatalf("second statement %q; want the kept and duplicate rows by primary key FOR UPDATE", statements[1])
	}
}
