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

	"ragflow/internal/dao"
	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// keepFixture is fixture X of the user-delete keep design: user-1 (deleted)
// owns tenant t1 with folder P and the LOCAL Files F (P/f.pdf) and G
// (P/g.pdf); user-2 owns tenant t2 with dataset K2, whose document D2 maps F.
type keepFixture struct {
	t     *testing.T
	db    *gorm.DB
	store *deletionStorage
}

func newKeepFixture(t *testing.T) *keepFixture {
	t.Helper()
	k := &keepFixture{t: t, db: setupUserDeletionDB(t), store: &deletionStorage{}}
	k.exec("INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", "user-1", "user@example.com", "User", "0", "1", "0")
	k.exec("INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", "user-2", "other@example.com", "Other", "1", "1", "0")
	for _, owner := range [][2]string{{"user-1", "t1"}, {"user-2", "t2"}} {
		k.exec("INSERT INTO tenant (id, parser_ids) VALUES (?, ?)", owner[1], "general")
		k.exec("INSERT INTO user_tenant (id, user_id, tenant_id, role, invited_by) VALUES (?, ?, ?, ?, ?)", "owner-"+owner[0], owner[0], owner[1], "owner", owner[0])
	}
	k.exec("INSERT INTO file (id, parent_id, tenant_id, created_by, name, type) VALUES (?, ?, ?, ?, ?, ?)", "P", "root-1", "t1", "user-1", "P", "folder")
	k.file("F", "P", "f.pdf", "")
	k.file("G", "P", "g.pdf", "")
	k.dataset("K2", "t2", "user-2")
	k.document("D2", "K2", "user-2", "f.pdf")
	k.link("F", "D2")
	return k
}

func (k *keepFixture) exec(query string, args ...any) {
	k.t.Helper()
	if err := k.db.Exec(query, args...).Error; err != nil {
		k.t.Fatalf("seed: %v", err)
	}
}

// file inserts a non-folder File of user-1's tenant t1.
func (k *keepFixture) file(id, parent, location, sourceType string) {
	k.t.Helper()
	k.exec("INSERT INTO file (id, parent_id, tenant_id, created_by, name, location, type, source_type) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
		id, parent, "t1", "user-1", location, location, "pdf", sourceType)
}

func (k *keepFixture) dataset(id, tenant, creator string) {
	k.t.Helper()
	k.exec("INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id, doc_num) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
		id, tenant, "Dataset "+id, "embd", "team", creator, "general", 1)
}

func (k *keepFixture) document(id, kb, creator, location string) {
	k.t.Helper()
	k.exec("INSERT INTO document (id, kb_id, parser_id, parser_config, type, created_by, suffix, location) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
		id, kb, "general", "{}", "pdf", creator, "pdf", location)
}

func (k *keepFixture) link(fileID, docID string) {
	k.t.Helper()
	k.exec("INSERT INTO file2document (id, file_id, document_id) VALUES (?, ?, ?)", "m-"+fileID+"-"+docID, fileID, docID)
}

// ownDataset gives user-1 the dataset K1 of t1.
func (k *keepFixture) ownDataset() { k.dataset("K1", "t1", "user-1") }

func (k *keepFixture) deleteUser() (*DeleteUserResult, error) {
	k.t.Helper()
	service := newUserDelete()
	service.deleteEngine = &deletionEngine{}
	service.deleteStorage = k.store
	return service.DeleteUser(k.t.Context(), "user@example.com")
}

func (k *keepFixture) mustDelete() *DeleteUserResult {
	k.t.Helper()
	result, err := k.deleteUser()
	if err != nil {
		k.t.Fatalf("DeleteUser: %v", err)
	}
	return result
}

func (k *keepFixture) rows(table, condition string, args ...any) int64 {
	k.t.Helper()
	var n int64
	if err := k.db.Table(table).Where(condition, args...).Count(&n).Error; err != nil {
		k.t.Fatal(err)
	}
	return n
}

func (k *keepFixture) fileRow(id string) int64 { return k.rows("file", "id = ?", id) }

func (k *keepFixture) mapping(fileID, docID string) int64 {
	return k.rows("file2document", "file_id = ? AND document_id = ?", fileID, docID)
}

func (k *keepFixture) removed(object string) bool { return slices.Contains(k.store.files, object) }

// onLinkRead runs fn once, after the first read of the surviving-link set
// that is (inTx) or is not inside the row transaction.
func (k *keepFixture) onLinkRead(inTx bool, fn func(tx *gorm.DB)) *bool {
	k.t.Helper()
	fired := new(bool)
	if err := k.db.Callback().Query().After("gorm:query").Register("test:link-read", func(tx *gorm.DB) {
		if *fired || tx.Statement.Table != "file2document" || !strings.Contains(tx.Statement.SQL.String(), "JOIN document") {
			return
		}
		if _, transaction := tx.Statement.ConnPool.(gorm.TxCommitter); transaction != inTx {
			return
		}
		*fired = true
		fn(tx)
	}); err != nil {
		k.t.Fatal(err)
	}
	k.t.Cleanup(func() { _ = k.db.Callback().Query().Remove("test:link-read") })
	return fired
}

// K1: F, which user-2's D2 maps, keeps its row, D2's mapping and its object;
// G goes; D2 still reads (P, f.pdf).
func TestDeleteUserKeepsAFileASurvivingDocumentMaps(t *testing.T) {
	k := newKeepFixture(t)
	k.mustDelete()
	if k.fileRow("F") != 1 {
		t.Fatal("F's row was deleted")
	}
	if k.mapping("F", "D2") != 1 {
		t.Fatal("the mapping F -> D2 was deleted")
	}
	if k.removed("P/f.pdf") {
		t.Fatalf("removed objects = %v, want P/f.pdf kept", k.store.files)
	}
	if k.fileRow("G") != 0 || !k.removed("P/g.pdf") {
		t.Fatalf("G rows = %d, removed = %v; want G's row and object gone", k.fileRow("G"), k.store.files)
	}
	var d2 entity.Document
	if err := k.db.Where("id = ?", "D2").Take(&d2).Error; err != nil {
		t.Fatal(err)
	}
	// D2's storage address, read as document.GetDocumentStorageAddress reads
	// it: its first mapping's local File. (service/document imports service,
	// so this package's tests cannot call it: import cycle.)
	mappings, err := dao.NewFile2DocumentDAO().GetByDocumentID(t.Context(), dao.DB, d2.ID)
	if err != nil || len(mappings) == 0 || mappings[0].FileID == nil {
		t.Fatalf("D2 mappings %v, %v; want F", mappings, err)
	}
	f, err := dao.NewFileDAO().GetByID(t.Context(), dao.DB, *mappings[0].FileID)
	if err != nil || (f.SourceType != "" && entity.FileSource(f.SourceType) != entity.FileSourceLocal) || f.ParentID != "P" || f.Location == nil || *f.Location != "f.pdf" {
		t.Fatalf("D2 reads %+v, %v; want the local File (P, f.pdf)", f, err)
	}
}

// K2: a File mapped only by the user's own document goes with it.
func TestDeleteUserRemovesAFileOnlyItsOwnDocumentMaps(t *testing.T) {
	k := newKeepFixture(t)
	k.ownDataset()
	k.document("D1", "K1", "user-1", "h.pdf")
	k.file("H", "P", "h.pdf", "")
	k.link("H", "D1")
	k.mustDelete()
	if k.fileRow("H") != 0 || k.mapping("H", "D1") != 0 || !k.removed("P/h.pdf") {
		t.Fatalf("H rows = %d, mapping = %d, removed = %v; want all gone", k.fileRow("H"), k.mapping("H", "D1"), k.store.files)
	}
}

// K3: the user's document D1 and its mapping to F go; F stays for D2.
func TestDeleteUserRemovesItsDocumentsMappingOfAKeptFile(t *testing.T) {
	k := newKeepFixture(t)
	k.ownDataset()
	k.document("D1", "K1", "user-1", "f.pdf")
	k.link("F", "D1")
	k.mustDelete()
	if k.rows("document", "id = ?", "D1") != 0 || k.mapping("F", "D1") != 0 {
		t.Fatalf("D1 rows = %d, mapping F -> D1 = %d; want both gone", k.rows("document", "id = ?", "D1"), k.mapping("F", "D1"))
	}
	if k.fileRow("F") != 1 || k.mapping("F", "D2") != 1 {
		t.Fatal("F or its mapping to D2 was deleted")
	}
}

// K4: another user's document inside the user's deleting dataset is deleted
// too, so it keeps nothing.
func TestDeleteUserIgnoresAnotherUsersDocumentInADeletingDataset(t *testing.T) {
	k := newKeepFixture(t)
	k.ownDataset()
	k.document("D3", "K1", "user-2", "j.pdf")
	k.file("J", "P", "j.pdf", "")
	k.link("J", "D3")
	k.mustDelete()
	if k.fileRow("J") != 0 || !k.removed("P/j.pdf") {
		t.Fatalf("J rows = %d, removed = %v; want J's row and object gone", k.fileRow("J"), k.store.files)
	}
}

// K5: a mapping whose document row is missing keeps nothing, and goes.
func TestDeleteUserIgnoresADanglingMapping(t *testing.T) {
	k := newKeepFixture(t)
	k.exec("DELETE FROM document WHERE id = ?", "D2")
	k.mustDelete()
	if k.fileRow("F") != 0 || !k.removed("P/f.pdf") || k.mapping("F", "D2") != 0 {
		t.Fatalf("F rows = %d, mapping = %d, removed = %v; want all gone", k.fileRow("F"), k.mapping("F", "D2"), k.store.files)
	}
}

// K6: a legacy knowledgebase row of the user's dataset document D4 that
// user-2's D5 also maps keeps its row and D5's mapping.
func TestDeleteUserKeepsALegacyDatasetFileASurvivorMaps(t *testing.T) {
	k := newKeepFixture(t)
	k.ownDataset()
	k.document("D4", "K1", "user-1", "h2.pdf")
	k.document("D5", "K2", "user-2", "h2.pdf")
	k.file("H2", "kb-folder", "h2.pdf", string(entity.FileSourceKnowledgebase))
	k.link("H2", "D4")
	k.link("H2", "D5")
	k.mustDelete()
	if k.fileRow("H2") != 1 || k.mapping("H2", "D5") != 1 {
		t.Fatalf("H2 rows = %d, mapping H2 -> D5 = %d; want both kept", k.fileRow("H2"), k.mapping("H2", "D5"))
	}
	if k.rows("document", "id = ?", "D4") != 0 || k.mapping("H2", "D4") != 0 {
		t.Fatal("D4 or its mapping survived")
	}
}

// K7: folder P holds the kept object: its bucket is not removed, its row is.
func TestDeleteUserKeepsTheFolderBucketOfAKeptFile(t *testing.T) {
	k := newKeepFixture(t)
	k.mustDelete()
	if slices.Contains(k.store.emptyBuckets, "P") {
		t.Fatalf("empty-bucket removals = %v, want none of P", k.store.emptyBuckets)
	}
	if k.fileRow("P") != 0 {
		t.Fatal("P's row was kept")
	}
}

// K8: a failed read of the kept set before the File objects fails the delete
// before any File object is removed.
func TestDeleteUserFailsWhenTheKeptSetCannotBeRead(t *testing.T) {
	k := newKeepFixture(t)
	fired := k.onLinkRead(false, func(tx *gorm.DB) { _ = tx.AddError(errors.New("injected link read failure")) })
	if _, err := k.deleteUser(); err == nil {
		t.Fatal("DeleteUser succeeded, want the read error")
	}
	if !*fired {
		t.Fatal("the read before the File objects did not run")
	}
	for _, object := range k.store.files {
		if strings.HasPrefix(object, "P/") {
			t.Fatalf("removed objects = %v, want no File object removed", k.store.files)
		}
	}
	if k.rows("user", "id = ?", "user-1") != 1 {
		t.Fatal("the user row was deleted")
	}
}

// K9: a failed read of the kept set inside the row transaction fails the
// delete and rolls it back.
func TestDeleteUserFailsWhenTheTransactionKeptSetCannotBeRead(t *testing.T) {
	k := newKeepFixture(t)
	fired := k.onLinkRead(true, func(tx *gorm.DB) { _ = tx.AddError(errors.New("injected link read failure")) })
	if _, err := k.deleteUser(); err == nil {
		t.Fatal("DeleteUser succeeded, want the read error")
	}
	if !*fired {
		t.Fatal("the read in the row transaction did not run")
	}
	if k.rows("user", "id = ?", "user-1") != 1 || k.fileRow("F") != 1 {
		t.Fatal("the user or F row was deleted")
	}
}

// K10: a link to G made after the read before the File objects keeps G's row
// and the link, and now its object too: objects are released after the row
// transaction, from the rows it deleted (RC-153 unit 3 U6 closed the
// recorded race).
func TestDeleteUserKeepsTheRowOfAFileLinkedDuringTheDelete(t *testing.T) {
	k := newKeepFixture(t)
	fired := k.onLinkRead(false, func(*gorm.DB) {
		k.document("D6", "K2", "user-2", "g.pdf")
		k.link("G", "D6")
	})
	k.mustDelete()
	if !*fired {
		t.Fatal("the hook did not run")
	}
	if k.fileRow("G") != 1 || k.mapping("G", "D6") != 1 {
		t.Fatalf("G rows = %d, mapping G -> D6 = %d; want both kept", k.fileRow("G"), k.mapping("G", "D6"))
	}
	if k.removed("P/g.pdf") {
		t.Fatalf("removed objects = %v, want G's object kept with its row", k.store.files)
	}
}

// K11: D2 deleted after the read before the File objects: F keeps its row
// with its object, for the repair's owner-gone.
func TestDeleteUserKeepsTheRowOfAFileWhoseLinkWentDuringTheDelete(t *testing.T) {
	k := newKeepFixture(t)
	fired := k.onLinkRead(false, func(*gorm.DB) {
		k.exec("DELETE FROM file2document WHERE document_id = ?", "D2")
		k.exec("DELETE FROM document WHERE id = ?", "D2")
	})
	k.mustDelete()
	if !*fired {
		t.Fatal("the hook did not run")
	}
	if k.fileRow("F") != 1 || k.removed("P/f.pdf") {
		t.Fatalf("F rows = %d, removed = %v; want F's row and object kept", k.fileRow("F"), k.store.files)
	}
}

// K12: the result names the kept Files.
func TestDeleteUserReportsTheKeptFiles(t *testing.T) {
	k := newKeepFixture(t)
	result := k.mustDelete()
	if !slices.ContainsFunc(result.DeletedDetails, func(line string) bool { return strings.Contains(line, "Kept 1 files") }) {
		t.Fatalf("details = %v, want the kept-files line", result.DeletedDetails)
	}
}

// K20: the user's commit holding an item for a kept File goes with its item.
func TestDeleteUserRemovesCommitsOfAKeptFile(t *testing.T) {
	k := newKeepFixture(t)
	k.exec("INSERT INTO file_commit (id, folder_id, message, author_id) VALUES (?, ?, ?, ?)", "C", "P", "edit", "user-1")
	k.exec("INSERT INTO file_commit_item (id, commit_id, file_id, operation) VALUES (?, ?, ?, ?)", "CI", "C", "F", "modify")
	k.mustDelete()
	if k.rows("file_commit", "id = ?", "C") != 0 || k.rows("file_commit_item", "id = ?", "CI") != 0 {
		t.Fatal("the commit or its item survived")
	}
	if k.fileRow("F") != 1 {
		t.Fatal("F's row was deleted")
	}
}

// K24: the user's unkept File S names the kept F's object (P, f.pdf): the
// object stays, S's row goes.
func TestDeleteUserKeepsAnObjectAKeptFileShares(t *testing.T) {
	k := newKeepFixture(t)
	k.file("S", "P", "f.pdf", "")
	k.mustDelete()
	if k.removed("P/f.pdf") {
		t.Fatalf("removed objects = %v, want P/f.pdf kept", k.store.files)
	}
	if k.fileRow("S") != 0 || k.fileRow("F") != 1 {
		t.Fatalf("S rows = %d, F rows = %d; want S gone, F kept", k.fileRow("S"), k.fileRow("F"))
	}
}

// foreignFile inserts user-2's LOCAL File (tenant t2) in folder parent at key.
func (k *keepFixture) foreignFile(id, parent, key string) {
	k.t.Helper()
	k.exec("INSERT INTO file (id, parent_id, tenant_id, created_by, name, location, type, source_type) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
		id, parent, "t2", "user-2", key, key, "pdf", "")
}

// K25: user-2's File G, moved into user-1's folder P, names the same object
// as user-1's unkept File S and is mapped by user-2's document: the object
// stays, S's row goes, G's row and mapping stay.
func TestDeleteUserKeepsAnObjectAFileOutsideTheDeleteNames(t *testing.T) {
	k := newKeepFixture(t)
	k.file("S", "P", "s.pdf", "")
	k.foreignFile("G2", "P", "s.pdf")
	k.document("D7", "K2", "user-2", "s.pdf")
	k.link("G2", "D7")
	k.mustDelete()
	if k.removed("P/s.pdf") {
		t.Fatalf("removed objects = %v, want P/s.pdf kept", k.store.files)
	}
	if k.fileRow("S") != 0 {
		t.Fatal("S's row was kept")
	}
	if k.fileRow("G2") != 1 || k.mapping("G2", "D7") != 1 {
		t.Fatalf("G2 rows = %d, mapping G2 -> D7 = %d; want both kept", k.fileRow("G2"), k.mapping("G2", "D7"))
	}
}

// K26: user-1's File S, moved into user-2's folder Q, names the same object
// as user-2's live File H: the object stays.
func TestDeleteUserKeepsAnObjectOfAnotherUsersFolder(t *testing.T) {
	k := newKeepFixture(t)
	k.exec("INSERT INTO file (id, parent_id, tenant_id, created_by, name, type) VALUES (?, ?, ?, ?, ?, ?)", "Q", "root-2", "t2", "user-2", "Q", "folder")
	k.file("S", "Q", "q.pdf", "")
	k.foreignFile("H", "Q", "q.pdf")
	k.mustDelete()
	if k.removed("Q/q.pdf") {
		t.Fatalf("removed objects = %v, want Q/q.pdf kept", k.store.files)
	}
	if k.fileRow("S") != 0 || k.fileRow("H") != 1 {
		t.Fatalf("S rows = %d, H rows = %d; want S gone, H kept", k.fileRow("S"), k.fileRow("H"))
	}
}
