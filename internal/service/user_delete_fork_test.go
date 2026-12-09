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

package service

import (
	"context"
	"errors"
	"slices"
	"strings"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"

	"gorm.io/gorm"
)

// qdrantDeletionEngine behaves like the qdrant DocEngine for user deletion: it
// drops a dataset's points but refuses dropping a whole tenant collection.
type qdrantDeletionEngine struct{ deletionEngine }

func (e *qdrantDeletionEngine) GetType() string { return "qdrant" }
func (e *qdrantDeletionEngine) DropChunkStore(_ context.Context, name, datasetID string) error {
	if datasetID == "" {
		return errors.New("qdrant refuses dropping a whole collection")
	}
	e.dropped = append(e.dropped, name+"|"+datasetID)
	return nil
}

// TestDeleteUserOnQdrantDropsPerDataset pins rebase invariant L17 for admin
// user deletion: per-dataset drops, the fork profile removed with the dataset.
func TestDeleteUserOnQdrantDropsPerDataset(t *testing.T) {
	db := setupUserDeletionDB(t)
	for _, q := range [][]interface{}{
		{"INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", "user-1", "user@example.com", "User", "0", "1", "0"},
		{"INSERT INTO tenant (id, parser_ids) VALUES (?, ?)", "user-1", "general"},
		{"INSERT INTO user_tenant (id, user_id, tenant_id, role, invited_by) VALUES (?, ?, ?, ?, ?)", "owner", "user-1", "user-1", "owner", "user-1"},
		{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES (?, ?, ?, ?, ?, ?, ?)", "own-kb", "user-1", "Own", "embd", "me", "user-1", "general"},
		{"INSERT INTO fork_dataset_profile (kb_id, profile) VALUES (?, ?)", "own-kb", entity.ForkProfileV1},
	} {
		if err := db.Exec(q[0].(string), q[1:]...).Error; err != nil {
			t.Fatal(err)
		}
	}
	docEngine := &qdrantDeletionEngine{}
	service := newUserDelete()
	service.deleteEngine = docEngine
	service.deleteStorage = &deletionStorage{}
	if _, err := service.DeleteUser(t.Context(), "user@example.com"); err != nil {
		t.Fatalf("DeleteUser: %v", err)
	}
	if !slices.Contains(docEngine.dropped, "ragflow_user-1|own-kb") {
		t.Fatalf("dropped = %v, want the dataset's points dropped", docEngine.dropped)
	}
	var count int64
	if err := db.Model(&entity.ForkDatasetProfile{}).Count(&count).Error; err != nil || count != 0 {
		t.Fatalf("fork profile rows = %d, %v; want 0", count, err)
	}
}

// TestDeleteUserOnQdrantRefusesMemoriesBeforeTouchingStorage pins that the
// refusal comes before any external data is removed, so a retry finds it intact.
func TestDeleteUserOnQdrantRefusesMemoriesBeforeTouchingStorage(t *testing.T) {
	db := setupUserDeletionDB(t)
	for _, q := range [][]interface{}{
		{"INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", "user-1", "user@example.com", "User", "0", "1", "0"},
		{"INSERT INTO tenant (id, parser_ids) VALUES (?, ?)", "user-1", "general"},
		{"INSERT INTO user_tenant (id, user_id, tenant_id, role, invited_by) VALUES (?, ?, ?, ?, ?)", "owner", "user-1", "user-1", "owner", "user-1"},
		{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES (?, ?, ?, ?, ?, ?, ?)", "own-kb", "user-1", "Own", "embd", "me", "user-1", "general"},
		{"INSERT INTO memory (id, tenant_id, name, embd_id, llm_id, permissions, forgetting_policy) VALUES (?, ?, ?, ?, ?, ?, ?)", "memory", "user-1", "Memory", "embd", "llm", "me", "FIFO"},
	} {
		if err := db.Exec(q[0].(string), q[1:]...).Error; err != nil {
			t.Fatal(err)
		}
	}
	store := &deletionStorage{}
	service := newUserDelete()
	service.deleteEngine = &qdrantDeletionEngine{}
	service.deleteStorage = store
	if _, err := service.DeleteUser(t.Context(), "user@example.com"); err == nil || !strings.Contains(err.Error(), "memories") {
		t.Fatalf("DeleteUser error = %v, want the memory refusal", err)
	}
	if len(store.buckets) != 0 || len(store.files) != 0 {
		t.Fatalf("storage touched before the refusal: buckets %v, files %v", store.buckets, store.files)
	}
	var count int64
	if err := db.Model(&entity.User{}).Where("id = ?", "user-1").Count(&count).Error; err != nil || count != 1 {
		t.Fatalf("user deleted after refusal: %d, %v", count, err)
	}
}

type userDeleteRunLock struct{ free bool }

func (l userDeleteRunLock) AcquireWithin(context.Context) (bool, error) { return l.free, nil }
func (l userDeleteRunLock) Renew(context.Context) bool                  { return true }
func (l userDeleteRunLock) Release(context.Context) bool                { return true }

// forkDocumentUser seeds user-1 with a fork-profile document whose run image
// lives in the shared bucket, named only by the object inventory, and frees
// the purge's visual-graph keys. runLockFree sets whether the document's run
// lease is free.
func forkDocumentUser(t *testing.T) (db *gorm.DB, runLockFree func(bool)) {
	t.Helper()
	db = setupUserDeletionDB(t)
	for _, query := range []string{
		"INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES ('user-1', 'user@example.com', 'User', '0', '1', '0')",
		"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES ('fork-kb', 'team', 'Fork', 'embd', 'me', 'user-1', 'naive')",
		"INSERT INTO document (id, kb_id, parser_id, parser_config, type, created_by, suffix) VALUES ('fork-doc', 'fork-kb', 'naive', '{}', 'pdf', 'user-1', 'pdf')",
	} {
		if err := db.Exec(query).Error; err != nil {
			t.Fatal(err)
		}
	}
	for _, row := range []any{
		&entity.ForkDatasetProfile{KbID: "fork-kb", Profile: entity.ForkProfileV1},
		&entity.ForkObjectInventory{DocID: "fork-doc", Bucket: "ragflow-go", Key: "fork-kb/chunk-1", KbID: "fork-kb", TaskID: "range-1"},
		&entity.Task{ID: "range-1", DocID: "fork-doc"},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	previous := forkrun.RunLocks
	t.Cleanup(func() { forkrun.RunLocks = previous })
	// The purge's visual-graph keys: the fence and the detach mutex are free.
	raise, lower, fence, detach := forkrun.RaiseBumpPending, forkrun.LowerBumpPending, forkrun.VGFenceLocks, forkrun.VGDetachLocks
	t.Cleanup(func() {
		forkrun.RaiseBumpPending, forkrun.LowerBumpPending, forkrun.VGFenceLocks, forkrun.VGDetachLocks = raise, lower, fence, detach
	})
	free := func(string, string) (forkrun.Lock, error) { return userDeleteRunLock{free: true}, nil }
	forkrun.RaiseBumpPending = func(context.Context, string) error { return nil }
	forkrun.LowerBumpPending = func(context.Context, string) error { return nil }
	forkrun.VGFenceLocks, forkrun.VGDetachLocks = free, free
	return db, func(isFree bool) {
		forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return userDeleteRunLock{free: isFree}, nil }
	}
}

// TestDeleteUserPurgesForkDocumentOutput pins L24: a fork-profile document's
// run images (in the shared bucket, named only by the object inventory) and
// ledger are purged under its run lease before the user's rows go, and a
// running fork run refuses the delete with everything intact.
func TestDeleteUserPurgesForkDocumentOutput(t *testing.T) {
	db, runLockFree := forkDocumentUser(t)
	service := newUserDelete()
	service.deleteEngine = &deletionEngine{}

	running := &deletionStorage{}
	service.deleteStorage = running
	runLockFree(false)
	if _, err := service.DeleteUser(t.Context(), "user@example.com"); !errors.Is(err, forkrun.ErrLeaseUnavailable) {
		t.Fatalf("DeleteUser during a fork run = %v; want ErrLeaseUnavailable", err)
	}
	var ledger int64
	if err := db.Model(&entity.Task{}).Where("doc_id = ?", "fork-doc").Count(&ledger).Error; err != nil || ledger != 1 || len(running.files) != 0 {
		t.Fatalf("a refused delete removed ledger=%d files=%v (%v)", ledger, running.files, err)
	}

	store := &deletionStorage{}
	service.deleteStorage = store
	runLockFree(true)
	if _, err := service.DeleteUser(t.Context(), "user@example.com"); err != nil {
		t.Fatalf("DeleteUser: %v", err)
	}
	if !slices.Contains(store.files, "ragflow-go/fork-kb/chunk-1") {
		t.Fatalf("removed objects %v; want the inventoried run image", store.files)
	}
	if err := db.Model(&entity.Task{}).Where("doc_id = ?", "fork-doc").Count(&ledger).Error; err != nil || ledger != 0 {
		t.Fatalf("ledger rows left: %d (%v)", ledger, err)
	}
}

// DX-u: the fork purge is pre-stage work, before the row transaction. A purge
// that fails fails the delete and leaves the user row and the document's
// rows for a retry; post-commit cleanup failures are warnings instead.
func TestDeleteUserFailedForkPurgeKeepsTheUser(t *testing.T) {
	db, runLockFree := forkDocumentUser(t)
	runLockFree(true)
	service := newUserDelete()
	service.deleteEngine = &deletionEngine{}
	service.deleteStorage = &failingRemoveStorage{deletionStorage: &deletionStorage{}, fail: "ragflow-go/fork-kb/chunk-1"}
	_, err := service.DeleteUser(t.Context(), "user@example.com")
	if err == nil || !strings.Contains(err.Error(), "purge fork output of document fork-doc") {
		t.Fatalf("DeleteUser with a failing purge = %v; want the purge error", err)
	}
	for table, id := range map[string]string{"user": "user-1", "document": "fork-doc", "knowledgebase": "fork-kb"} {
		var n int64
		if err := db.Table(table).Where("id = ?", id).Count(&n).Error; err != nil || n != 1 {
			t.Fatalf("%s %s rows = %d (%v) after a failed purge; want it kept", table, id, n, err)
		}
	}
}
