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

package document

import (
	"errors"
	"strings"
	"testing"

	"ragflow/internal/dao"

	"gorm.io/gorm"
)

// cleanupKeyFixture is a dataset File row at key k.pdf of kb-b, mapped only to
// the document being deleted, with its object.
func cleanupKeyFixture(t *testing.T) *linkFixture {
	t.Helper()
	f := newLinkFixture(t, "kb-b")
	f.doc("deleted-doc", "kb-b", "k.pdf", "k.pdf", 1000)
	f.file("doc-file", "k.pdf", "k.pdf", "knowledgebase", 2000, "deleted-doc")
	f.put("kb-b", "k.pdf", "object bytes")
	return f
}

// cleanup deletes deleted-doc the way DeleteDocument does: the row and its
// mappings in one transaction, then the best-effort File and object cleanup.
func (f *linkFixture) cleanup() {
	f.t.Helper()
	svc := f.svc.documentSvc
	doc, err := dao.NewDocumentDAO().GetByID(f.t.Context(), f.db, "deleted-doc")
	if err != nil {
		f.t.Fatal(err)
	}
	fileIDs, err := svc.deleteDocRecordWithCounters(f.t.Context(), doc, "kb-b", true, nil)
	if err != nil {
		f.t.Fatal(err)
	}
	svc.cleanupDocumentFiles(f.t.Context(), "deleted-doc", "kb-b", fileIDs)
}

func (f *linkFixture) fileRows(id string) int64 {
	f.t.Helper()
	var count int64
	if err := f.db.Table("file").Where("id = ?", id).Count(&count).Error; err != nil {
		f.t.Fatal(err)
	}
	return count
}

// P23: the last link of a File no other document names: the File row and
// the object go (the deleted document's own row does not keep it).
func TestCleanupDocumentFilesRemovesAnUnnamedObject(t *testing.T) {
	f := cleanupKeyFixture(t)
	f.cleanup()
	if objectPresent(t, f.store, "kb-b", "k.pdf") {
		t.Fatal("object kept, want it removed")
	}
	if f.fileRows("doc-file") != 0 {
		t.Fatal("File row kept, want it deleted")
	}
}

// P22: a legacy key another document of the dataset names keeps its object;
// the unmapped File row still goes.
func TestCleanupDocumentFilesKeepsAnObjectAnotherDocumentNames(t *testing.T) {
	f := cleanupKeyFixture(t)
	f.doc("upload", "kb-b", "upload.pdf", "k.pdf", 500)
	f.cleanup()
	if got := f.read("kb-b", "k.pdf"); got != "object bytes" {
		t.Fatalf("object = %q, want it kept", got)
	}
	if f.fileRows("doc-file") != 0 {
		t.Fatal("File row kept, want it deleted")
	}
}

// P24: a failed key lookup keeps the object.
func TestCleanupDocumentFilesKeepsTheObjectWhenTheKeyLookupFails(t *testing.T) {
	f := cleanupKeyFixture(t)
	if err := f.db.Callback().Query().After("gorm:query").Register("test:fail-key-lookup", func(tx *gorm.DB) {
		if tx.Statement.Table == "document" && strings.Contains(tx.Statement.SQL.String(), "location =") {
			_ = tx.AddError(errors.New("injected key lookup failure"))
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = f.db.Callback().Query().Remove("test:fail-key-lookup") })
	f.cleanup()
	if got := f.read("kb-b", "k.pdf"); got != "object bytes" {
		t.Fatalf("object = %q, want it kept", got)
	}
}
