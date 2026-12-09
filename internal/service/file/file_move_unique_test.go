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

package file

import (
	"context"
	"strings"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/storage"
	"ragflow/internal/utility"
)

// countingObjectExistsStorage counts existence probes without changing the
// backend's behavior, so the test measures the I/O cost, not a mock's opinion.
type countingObjectExistsStorage struct {
	storage.Storage
	probes int
}

func (s *countingObjectExistsStorage) ObjectExists(ctx context.Context, bucket, fnm string) (bool, error) {
	s.probes++
	return s.Storage.ObjectExists(ctx, bucket, fnm)
}

// seedMoveUniqueTest seeds root pf1 with folder d1 and file s1 named name
// (its object in pf1), and occupies each of existingKeys in d1.
func seedMoveUniqueTest(t *testing.T, name string, existingKeys ...string) *countingObjectExistsStorage {
	t.Helper()
	setupFolderTestDB(t)
	for _, f := range []*entity.File{
		{ID: "pf1", ParentID: "pf1", TenantID: "tenant-1", CreatedBy: "tenant-1", Name: "root", Type: FileTypeFolder},
		{ID: "d1", ParentID: "pf1", TenantID: "tenant-1", CreatedBy: "tenant-1", Name: "dest", Type: FileTypeFolder},
		{ID: "s1", ParentID: "pf1", TenantID: "tenant-1", CreatedBy: "tenant-1", Name: name, Location: sptr(name), Type: "pdf"},
	} {
		if err := dao.DB.Create(f).Error; err != nil {
			t.Fatalf("seed %s: %v", f.ID, err)
		}
	}
	mem := storage.NewMemoryStorage()
	ctx := t.Context()
	if err := mem.Put(ctx, "pf1", name, []byte("payload")); err != nil {
		t.Fatalf("seed source object: %v", err)
	}
	for _, key := range existingKeys {
		if err := mem.Put(ctx, "d1", key, []byte("taken")); err != nil {
			t.Fatalf("seed destination object %q: %v", key, err)
		}
	}
	store := &countingObjectExistsStorage{Storage: mem}
	factory := storage.GetStorageFactory()
	original := factory.GetStorage()
	factory.SetStorage(store)
	t.Cleanup(func() { factory.SetStorage(original) })
	return store
}

func moveS1IntoD1(t *testing.T) string {
	t.Helper()
	if err := testFileService().MoveFiles(fileTestContext(t, "tenant-1", "tenant-1"), []string{"s1"}, "d1", ""); err != nil {
		t.Fatalf("MoveFiles: %v", err)
	}
	var f entity.File
	if err := dao.DB.Where("id = ?", "s1").Take(&f).Error; err != nil {
		t.Fatalf("read moved file: %v", err)
	}
	if f.Location == nil || *f.Location == "" {
		t.Fatal("moved file has no location")
	}
	return *f.Location
}

// The conflict-free path is the common path: no suffix and two existence
// probes, both intended: folderObjectKey's probe of the destination key
// (moveIntoFolder, file_folder.go) and, after the commit, the release of the
// source object (releaseFileObjects → dao.ReleaseFileObject), which checks
// the object before it removes it.
func TestMoveFilesKeepsOriginalNameWhenFree(t *testing.T) {
	store := seedMoveUniqueTest(t, "report.txt")
	if location := moveS1IntoD1(t); location != "report.txt" {
		t.Errorf("location = %q, want unchanged report.txt", location)
	}
	if store.probes != 2 {
		t.Errorf("ObjectExists calls = %d, want 2 (destination key, source release)", store.probes)
	}
}

// A near-limit name plus a collision must not produce a key longer than one
// object-store path segment: the storage move happens before the row update,
// so an over-long key would leave the file moved but untrackable.
func TestMoveFilesKeepsLongNameWithinLocationLimit(t *testing.T) {
	longName := strings.Repeat("a", utility.StorageKeyMaxBytes-5)
	store := seedMoveUniqueTest(t, longName, longName)
	location := moveS1IntoD1(t)
	if len(location) > utility.StorageKeyMaxBytes {
		t.Errorf("location length = %d, want at most %d", len(location), utility.StorageKeyMaxBytes)
	}
	if location == longName {
		t.Error("location still collides with the existing object")
	}
	if exists, err := store.Storage.ObjectExists(t.Context(), "d1", location); err != nil || !exists {
		t.Errorf("no object at the recorded location %q (%v)", location, err)
	}
}
