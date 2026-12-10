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
	"errors"
	"slices"
	"strings"
	"testing"

	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// seedSharedKeyDocuments seeds user-1's two documents in another tenant's
// surviving dataset: one whose key a remaining document of that dataset also
// names, one with its own key.
func seedSharedKeyDocuments(t *testing.T, db *gorm.DB) {
	t.Helper()
	for _, statement := range []struct {
		query string
		args  []any
	}{
		{"INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", []any{"user-1", "user@example.com", "User", "0", "1", "0"}},
		{"INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", []any{"user-2", "other@example.com", "Other", "1", "1", "0"}},
		{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id, doc_num) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", []any{"team-kb", "team", "Team", "embd", "team", "user-2", "general", 3}},
	} {
		if err := db.Exec(statement.query, statement.args...).Error; err != nil {
			t.Fatal(err)
		}
	}
	for _, doc := range [][3]string{{"joined-shared", "user-1", "shared.pdf"}, {"joined-own", "user-1", "mine.pdf"}, {"other-doc", "user-2", "shared.pdf"}} {
		if err := db.Exec("INSERT INTO document (id, kb_id, parser_id, parser_config, type, created_by, suffix, location) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
			doc[0], "team-kb", "general", "{}", "pdf", doc[1], "pdf", doc[2]).Error; err != nil {
			t.Fatal(err)
		}
	}
}

// P25: deleting a user keeps the object of their document in a surviving
// dataset while a remaining document of that dataset names its key, and
// removes their document's own object.
func TestDeleteUserKeepsAnObjectARemainingDocumentNames(t *testing.T) {
	db := setupUserDeletionDB(t)
	seedSharedKeyDocuments(t, db)
	store := &deletionStorage{}
	service := newUserDelete()
	service.deleteEngine = &deletionEngine{}
	service.deleteStorage = store
	if _, err := service.DeleteUser(t.Context(), "user@example.com"); err != nil {
		t.Fatalf("DeleteUser: %v", err)
	}
	if !slices.Equal(store.files, []string{"team-kb/mine.pdf"}) {
		t.Fatalf("removed objects = %v, want only the user's own key", store.files)
	}
	var left int64
	if err := db.Model(&entity.Document{}).Where("kb_id = ?", "team-kb").Count(&left).Error; err != nil || left != 1 {
		t.Fatalf("documents left in the surviving dataset = %d, %v; want the other user's", left, err)
	}
}

// P24 (user delete): a failed key lookup keeps the object and the delete
// goes on.
func TestDeleteUserKeepsTheObjectWhenTheKeyLookupFails(t *testing.T) {
	db := setupUserDeletionDB(t)
	seedSharedKeyDocuments(t, db)
	if err := db.Callback().Query().After("gorm:query").Register("test:fail-key-lookup", func(tx *gorm.DB) {
		if tx.Statement.Table == "document" && strings.Contains(tx.Statement.SQL.String(), "location <>") {
			_ = tx.AddError(errors.New("injected key lookup failure"))
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Query().Remove("test:fail-key-lookup") })
	store := &deletionStorage{}
	service := newUserDelete()
	service.deleteEngine = &deletionEngine{}
	service.deleteStorage = store
	if _, err := service.DeleteUser(t.Context(), "user@example.com"); err != nil {
		t.Fatalf("DeleteUser: %v", err)
	}
	if len(store.files) != 0 {
		t.Fatalf("removed objects = %v, want none while the key lookup fails", store.files)
	}
	var users int64
	if err := db.Model(&entity.User{}).Where("id = ?", "user-1").Count(&users).Error; err != nil || users != 0 {
		t.Fatalf("user rows = %d, %v; want the user deleted", users, err)
	}
}
