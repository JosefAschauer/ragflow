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
			err := NewFileDAO().addFileFromKB(context.Background(), db, doc, "kb-folder", "t", nil)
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
