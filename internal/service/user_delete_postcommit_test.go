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
	"slices"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"

	"gorm.io/gorm"
)

func seedPostcommitUser(t *testing.T, db *gorm.DB) {
	t.Helper()
	if err := db.Exec("INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", "user-1", "user@example.com", "User", "0", "1", "0").Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES (?, ?, ?, ?, ?, ?, ?)", "dataset", "team", "Dataset", "embd", "me", "user-1", "general").Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("INSERT INTO document (id, kb_id, parser_id, parser_config, type, created_by, suffix, location) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", "doc", "dataset", "general", "{}", "pdf", "user-1", "pdf", "doc.pdf").Error; err != nil {
		t.Fatal(err)
	}
}

// TestDeleteUserTxLeavesExternalCleanupToTheCaller pins that DeleteTx alone
// removes no storage object and no bucket: the caller cleans up after the commit.
// DeleteTx takes dao.DB (an outer transaction handle is not supported).
func TestDeleteUserTxLeavesExternalCleanupToTheCaller(t *testing.T) {
	db := setupUserDeletionDB(t)
	seedPostcommitUser(t, db)
	store := &deletionStorage{}
	svc := UserDeletionService{engine: &deletionEngine{}, storage: store}
	user := &entity.User{ID: "user-1", Email: "user@example.com"}

	snapshot, _, err := svc.DeleteTx(t.Context(), dao.DB, user)
	if err != nil {
		t.Fatalf("DeleteTx: %v", err)
	}
	for _, item := range [][2]string{{"user", "user-1"}, {"knowledgebase", "dataset"}, {"document", "doc"}} {
		var count int64
		if e := db.Table(item[0]).Where("id = ?", item[1]).Count(&count).Error; e != nil || count != 0 {
			t.Fatalf("%s/%s survived the delete: count=%d, err=%v", item[0], item[1], count, e)
		}
	}
	if len(store.files) != 0 || len(store.buckets) != 0 {
		t.Fatalf("external cleanup ran inside DeleteTx: files=%v buckets=%v", store.files, store.buckets)
	}
	if len(snapshot.documentIDs) == 0 {
		t.Fatalf("snapshot must carry document IDs for later cleanup, got %+v", snapshot)
	}
	hasLocation := false
	for _, doc := range snapshot.documents {
		if doc.Location != nil && *doc.Location != "" {
			hasLocation = true
			break
		}
	}
	if !hasLocation {
		t.Fatalf("snapshot must carry document locations for later cleanup, got %+v", snapshot)
	}
}

func TestDeleteUserTxThenCleanupUserExternal(t *testing.T) {
	db := setupUserDeletionDB(t)
	seedPostcommitUser(t, db)
	store := &deletionStorage{}
	svc := UserDeletionService{engine: &deletionEngine{}, storage: store}
	user := &entity.User{ID: "user-1", Email: "user@example.com"}

	snapshot, result, err := svc.DeleteTx(t.Context(), dao.DB, user)
	if err != nil {
		t.Fatalf("DeleteTx: %v", err)
	}
	if result == nil || result.UserCount != 1 {
		t.Fatalf("unexpected result: %+v", result)
	}
	// dao.DB is standalone: DeleteTx committed on return. Now run external cleanup.
	warnings := svc.CleanupUserExternal(t.Context(), snapshot)
	if len(warnings) != 0 {
		t.Fatalf("unexpected cleanup warnings: %v", warnings)
	}
	if want := []string{"dataset/doc.pdf"}; !slices.Equal(store.files, want) {
		t.Fatalf("removed objects = %v, want %v", store.files, want)
	}
	if want := []string{"dataset"}; !slices.Equal(store.buckets, want) {
		t.Fatalf("removed buckets = %v, want %v", store.buckets, want)
	}
}

func TestCleanupUserExternalIsIdempotent(t *testing.T) {
	db := setupUserDeletionDB(t)
	seedPostcommitUser(t, db)
	store := &deletionStorage{}
	svc := UserDeletionService{engine: &deletionEngine{}, storage: store}
	user := &entity.User{ID: "user-1", Email: "user@example.com"}

	snapshot, _, err := svc.DeleteTx(t.Context(), dao.DB, user)
	if err != nil {
		t.Fatalf("DeleteTx: %v", err)
	}
	// Replaying cleanup against an already-cleaned snapshot must be safe: missing
	// objects are tolerated and no error/panic escapes.
	_ = svc.CleanupUserExternal(t.Context(), snapshot)
	second := svc.CleanupUserExternal(t.Context(), snapshot)
	if len(second) != 0 {
		t.Fatalf("replayed cleanup returned warnings: %v", second)
	}
}
