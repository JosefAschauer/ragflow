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

package dataset

import (
	"bytes"
	"context"
	"mime/multipart"
	"net/http/httptest"
	"testing"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/service"
	"ragflow/internal/service/document"
	"ragflow/internal/storage"
)

// linkedDatasets is dataset A with an uploaded document, linked into dataset
// B through the file manager.
type linkedDatasets struct {
	t        *testing.T
	db       *gorm.DB
	ctx      context.Context
	store    storage.Storage
	datasets *DatasetService
	a, b     *entity.Knowledgebase
	srcDoc   string
	srcFile  string
	copyDoc  string
}

func newLinkedDatasets(t *testing.T) *linkedDatasets {
	t.Helper()
	db := setupDatasetUpdateTestDB(t)
	pushServiceDB(t, db)
	insertCreateDatasetTenant(t, "tenant-1")
	l := &linkedDatasets{t: t, db: db, ctx: withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"),
		store: storage.NewMemoryStorage(), datasets: testDatasetCreateService(t)}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(l.store)
	t.Cleanup(func() { factory.SetStorage(previous) })
	l.a, l.b = l.create("Owner"), l.create("Target")

	var body bytes.Buffer
	writer := multipart.NewWriter(&body)
	part, err := writer.CreateFormFile("file", "book.txt")
	if err != nil {
		t.Fatal(err)
	}
	if _, err = part.Write([]byte("book bytes")); err != nil {
		t.Fatal(err)
	}
	if err = writer.Close(); err != nil {
		t.Fatal(err)
	}
	req := httptest.NewRequest("POST", "/", &body)
	req.Header.Set("Content-Type", writer.FormDataContentType())
	if err = req.ParseMultipartForm(1 << 20); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = req.MultipartForm.RemoveAll() })
	results, errs := document.NewDocumentService().UploadLocalDocuments(l.ctx, l.a, req.MultipartForm.File["file"], "", nil)
	if len(errs) != 0 || len(results) != 1 {
		t.Fatalf("upload: results=%v errors=%v", results, errs)
	}
	l.srcDoc = results[0]["id"].(string)
	l.srcFile = l.fileOf(l.srcDoc).ID

	if err := document.NewFile2DocumentService().LinkToDatasets(l.ctx, &document.LinkToDatasetsRequest{
		FileIDs: []string{l.srcFile}, KbIDs: []string{l.b.ID}}, "add"); err != nil {
		t.Fatal(err)
	}
	// The link runs in the background; wait for its document and mapping.
	deadline := time.Now().Add(10 * time.Second)
	for {
		var ids []string
		if err := db.Table("document").Joins("JOIN file2document ON file2document.document_id = document.id").
			Where("document.kb_id = ?", l.b.ID).Pluck("document.id", &ids).Error; err != nil {
			t.Fatal(err)
		}
		if len(ids) == 1 {
			l.copyDoc = ids[0]
			break
		}
		if time.Now().After(deadline) {
			t.Fatalf("linked documents in the target = %v, want one", ids)
		}
		time.Sleep(20 * time.Millisecond)
	}
	return l
}

func (l *linkedDatasets) create(name string) *entity.Knowledgebase {
	l.t.Helper()
	result, code, err := l.datasets.CreateDataset(l.ctx, &service.CreateDatasetRequest{Name: name, ParserID: sptr("general"), ParseType: iptr(1)})
	if err != nil || code != common.CodeSuccess {
		l.t.Fatalf("create %s: code=%v err=%v", name, code, err)
	}
	kb, err := dao.NewKnowledgebaseDAO().GetByID(l.ctx, l.db, result["id"].(string))
	if err != nil {
		l.t.Fatal(err)
	}
	return kb
}

// fileOf returns the File row the document is mapped to (one mapping).
func (l *linkedDatasets) fileOf(docID string) entity.File {
	l.t.Helper()
	var files []entity.File
	if err := l.db.Table("file").Select("file.*").Joins("JOIN file2document ON file2document.file_id = file.id").
		Where("file2document.document_id = ?", docID).Find(&files).Error; err != nil || len(files) != 1 {
		l.t.Fatalf("File rows of %s = %d, %v; want one", docID, len(files), err)
	}
	return files[0]
}

func (l *linkedDatasets) mappingsOfFile(fileID string) int64 {
	l.t.Helper()
	var count int64
	if err := l.db.Model(&entity.File2Document{}).Where("file_id = ?", fileID).Count(&count).Error; err != nil {
		l.t.Fatal(err)
	}
	return count
}

// reads asserts that the document's storage address holds the uploaded bytes.
func (l *linkedDatasets) reads(docID string) {
	l.t.Helper()
	doc, err := dao.NewDocumentDAO().GetByID(l.ctx, l.db, docID)
	if err != nil {
		l.t.Fatal(err)
	}
	bucket, key, err := document.NewDocumentService().GetDocumentStorageAddress(l.ctx, doc)
	if err != nil {
		l.t.Fatalf("storage address of %s: %v", docID, err)
	}
	data, err := l.store.Get(l.ctx, bucket, key)
	if err != nil || string(data) != "book bytes" {
		l.t.Fatalf("document %s reads %q, %v at %s/%s; want the uploaded bytes", docID, data, err, bucket, key)
	}
}

func (l *linkedDatasets) delete(kb *entity.Knowledgebase) {
	l.t.Helper()
	if _, code, err := l.datasets.DeleteDatasets(l.ctx, []string{kb.ID}, false); err != nil || code != common.CodeSuccess {
		l.t.Fatalf("delete %s: code=%v err=%v", kb.Name, code, err)
	}
}

// assertOwnFileRow asserts the document maps to its own File row in the
// dataset folder named folderName.
func (l *linkedDatasets) assertOwnFileRow(docID, folderName string) entity.File {
	l.t.Helper()
	file := l.fileOf(docID)
	var folder entity.File
	if err := l.db.Where("id = ?", file.ParentID).Take(&folder).Error; err != nil || folder.Name != folderName {
		l.t.Fatalf("File row of %s is under %+v, %v; want the folder %s", docID, folder, err, folderName)
	}
	if l.mappingsOfFile(file.ID) != 1 {
		l.t.Fatalf("File row of %s has %d mappings, want one", docID, l.mappingsOfFile(file.ID))
	}
	return file
}

// P17: deleting the owner dataset leaves the linked copy readable, with its
// own File row and mapping under the target's folder.
func TestDeleteOwnerDatasetKeepsTheLinkedCopy(t *testing.T) {
	l := newLinkedDatasets(t)
	l.delete(l.a)
	l.reads(l.copyDoc)
	l.assertOwnFileRow(l.copyDoc, "Target")
}

// P18: deleting the target dataset removes the copy's rows only; the source
// File keeps its one mapping and reads.
func TestDeleteTargetDatasetKeepsTheSource(t *testing.T) {
	l := newLinkedDatasets(t)
	if got := l.mappingsOfFile(l.srcFile); got != 1 {
		t.Fatalf("source File mappings before the delete = %d, want one", got)
	}
	l.assertOwnFileRow(l.copyDoc, "Target")
	l.delete(l.b)
	var files []entity.File
	if err := l.db.Where("source_type = ? AND type <> ?", string(entity.FileSourceKnowledgebase), "folder").Find(&files).Error; err != nil {
		t.Fatal(err)
	}
	if len(files) != 1 || files[0].ID != l.srcFile {
		t.Fatalf("knowledgebase File rows after the delete = %v, want only the source's", files)
	}
	l.reads(l.srcDoc)
}

// P19: a legacy shared File row (one File mapped to documents of two
// datasets) survives the delete of the dataset that linked it; the deleted
// dataset's own File rows go.
func TestDeleteDatasetKeepsAFileStillMappedElsewhere(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, "kb-a", "tenant-1", "A")
	insertDatasetUpdateKB(t, "kb-b", "tenant-1", "B")
	for _, row := range [][3]string{{"a-doc", "kb-a", "a.pdf"}, {"b-link", "kb-b", "a.pdf"}, {"b-own", "kb-b", "b.pdf"}} {
		if err := db.Exec("INSERT INTO document (id, kb_id, name, parser_id, parser_config, type, created_by, suffix, location) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
			row[0], row[1], row[0], "general", "{}", "pdf", "tenant-1", "pdf", row[2]).Error; err != nil {
			t.Fatal(err)
		}
	}
	for _, row := range [][2]string{{"shared-file", "a.pdf"}, {"b-own-file", "b.pdf"}} {
		location := row[1]
		if err := db.Create(&entity.File{ID: row[0], ParentID: "folder", TenantID: "tenant-1", CreatedBy: "tenant-1", Name: row[1],
			Location: &location, SourceType: string(entity.FileSourceKnowledgebase), Type: "pdf"}).Error; err != nil {
			t.Fatal(err)
		}
	}
	for _, row := range [][2]string{{"shared-file", "a-doc"}, {"shared-file", "b-link"}, {"b-own-file", "b-own"}} {
		fileID, docID := row[0], row[1]
		if err := db.Create(&entity.File2Document{ID: fileID + "-" + docID, FileID: &fileID, DocumentID: &docID}).Error; err != nil {
			t.Fatal(err)
		}
	}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(storage.NewMemoryStorage())
	t.Cleanup(func() { factory.SetStorage(previous) })
	kb, err := dao.NewKnowledgebaseDAO().GetByID(t.Context(), db, "kb-b")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := testDatasetUpdateService(t).deleteDataset(t.Context(), kb); err != nil {
		t.Fatal(err)
	}
	for id, want := range map[string]int64{"shared-file": 1, "b-own-file": 0} {
		var count int64
		if err := db.Model(&entity.File{}).Where("id = ?", id).Count(&count).Error; err != nil || count != want {
			t.Fatalf("File %s rows = %d, %v; want %d", id, count, err, want)
		}
	}
	var mappings int64
	if err := db.Model(&entity.File2Document{}).Where("document_id = ?", "a-doc").Count(&mappings).Error; err != nil || mappings != 1 {
		t.Fatalf("mappings of the other dataset's document = %d, %v; want one", mappings, err)
	}
}
