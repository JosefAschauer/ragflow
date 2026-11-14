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
	"context"
	"errors"
	"slices"
	"strings"
	"sync/atomic"
	"testing"

	"go.uber.org/zap"
	"go.uber.org/zap/zapcore"
	"go.uber.org/zap/zaptest/observer"
	"gorm.io/gorm"

	"ragflow/internal/common"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	componentpkg "ragflow/internal/ingestion/component"
	filesvc "ragflow/internal/service/file"
	"ragflow/internal/storage"
)

// copySpyStorage counts Copy calls on top of the memory storage.
type copySpyStorage struct {
	storage.Storage
	copies atomic.Int32
}

func (s *copySpyStorage) Copy(ctx context.Context, srcBucket, srcPath, destBucket, destPath string) bool {
	s.copies.Add(1)
	return s.Storage.Copy(ctx, srcBucket, srcPath, destBucket, destPath)
}

// linkFixture is two or more datasets of tenant-1 and a dataset file of the
// first one, written the way an upload writes them.
type linkFixture struct {
	t     *testing.T
	db    *gorm.DB
	store *copySpyStorage
	svc   *File2DocumentService
	ctx   context.Context
}

const linkSourceBytes = "source bytes"

func newLinkFixture(t *testing.T, kbs ...string) *linkFixture {
	t.Helper()
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	f := &linkFixture{t: t, db: db, store: &copySpyStorage{Storage: storage.NewMemoryStorage()}}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(f.store)
	t.Cleanup(func() { factory.SetStorage(previous) })
	for _, id := range kbs {
		insertTestKB(t, id, "tenant-1", 0, 0, 0)
		if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", id).Update("name", "Dataset "+id).Error; err != nil {
			t.Fatal(err)
		}
	}
	// Not NewFile2DocumentService: NewDocumentService binds the process-wide
	// knowledge_compile publisher to this test's database.
	f.svc = &File2DocumentService{
		fileDAO:          dao.NewFileDAO(),
		file2DocumentDAO: dao.NewFile2DocumentDAO(),
		kbDAO:            dao.NewKnowledgebaseDAO(),
		userTenantDAO:    dao.NewUserTenantDAO(),
		documentSvc:      testDocumentService(t),
		documentDAO:      dao.NewDocumentDAO(),
	}
	f.ctx = documentTestContextFor(t.Context(), "tenant-1")
	return f
}

func ms(v int64) *int64 { return &v }

// doc inserts a document of kb naming location, created at createTime.
func (f *linkFixture) doc(id, kb, name, location string, createTime int64, mutate ...func(*entity.Document)) {
	f.t.Helper()
	status := "1"
	doc := &entity.Document{ID: id, KbID: kb, Name: &name, Location: &location, ParserID: "naive", ParserConfig: entity.JSONMap{},
		CreatedBy: "tenant-1", Type: "pdf", Suffix: "pdf", Size: int64(len(linkSourceBytes)), Status: &status}
	doc.CreateTime = ms(createTime)
	for _, m := range mutate {
		m(doc)
	}
	if err := f.db.Create(doc).Error; err != nil {
		f.t.Fatal(err)
	}
}

// file inserts a non-folder File row with the given source type, created at
// createTime, mapped to the given documents in order.
func (f *linkFixture) file(id, name, location, sourceType string, createTime int64, docIDs ...string) {
	f.t.Helper()
	file := &entity.File{ID: id, ParentID: "folder-" + id, TenantID: "tenant-1", CreatedBy: "tenant-1", Name: name,
		Location: &location, SourceType: sourceType, Type: "pdf", Size: int64(len(linkSourceBytes))}
	file.CreateTime = ms(createTime)
	if err := f.db.Create(file).Error; err != nil {
		f.t.Fatal(err)
	}
	for _, docID := range docIDs {
		insertTestFile2Document(f.t, "f2d-"+id+"-"+docID, id, docID)
	}
}

func (f *linkFixture) put(bucket, key, data string) {
	f.t.Helper()
	if err := f.store.Put(f.t.Context(), bucket, key, []byte(data)); err != nil {
		f.t.Fatal(err)
	}
}

// source is the ordinary dataset file: document src-doc of kb-a at a.pdf with
// its object, and its File row created after it.
func (f *linkFixture) source(mutate ...func(*entity.Document)) {
	f.t.Helper()
	f.doc("src-doc", "kb-a", "a.pdf", "a.pdf", 1000, mutate...)
	f.file("src-file", "a.pdf", "a.pdf", "knowledgebase", 2000, "src-doc")
	f.put("kb-a", "a.pdf", linkSourceBytes)
}

func (f *linkFixture) link(mode string, fileID string, kbIDs ...string) {
	f.t.Helper()
	if err := f.svc.convertFiles(f.ctx, []string{fileID}, kbIDs, mode); err != nil {
		f.t.Fatal(err)
	}
}

func (f *linkFixture) docsOf(kb string) []entity.Document {
	f.t.Helper()
	var docs []entity.Document
	if err := f.db.Where("kb_id = ?", kb).Order("id").Find(&docs).Error; err != nil {
		f.t.Fatal(err)
	}
	return docs
}

// copied returns the one document a link wrote into kb (every fixture
// document id is fixed, the copy's is generated).
func (f *linkFixture) copied(kb string, known ...string) entity.Document {
	f.t.Helper()
	isKnown := map[string]bool{}
	for _, id := range known {
		isKnown[id] = true
	}
	var found []entity.Document
	for _, doc := range f.docsOf(kb) {
		if !isKnown[doc.ID] {
			found = append(found, doc)
		}
	}
	if len(found) != 1 {
		f.t.Fatalf("documents written into %s = %d, want one", kb, len(found))
	}
	return found[0]
}

func (f *linkFixture) mappingsOfFile(fileID string) []*entity.File2Document {
	f.t.Helper()
	mappings, err := dao.NewFile2DocumentDAO().GetByFileID(f.t.Context(), f.db, fileID)
	if err != nil {
		f.t.Fatal(err)
	}
	return mappings
}

// fileOf returns the File row the document is mapped to (one mapping).
func (f *linkFixture) fileOf(docID string) entity.File {
	f.t.Helper()
	mappings, err := dao.NewFile2DocumentDAO().GetByDocumentID(f.t.Context(), f.db, docID)
	if err != nil || len(mappings) != 1 {
		f.t.Fatalf("mappings of %s = %d, %v; want one", docID, len(mappings), err)
	}
	var file entity.File
	if err := f.db.Where("id = ?", *mappings[0].FileID).Take(&file).Error; err != nil {
		f.t.Fatal(err)
	}
	return file
}

func (f *linkFixture) docNum(kb string) int64 {
	f.t.Helper()
	var current entity.Knowledgebase
	if err := f.db.Where("id = ?", kb).Take(&current).Error; err != nil {
		f.t.Fatal(err)
	}
	return current.DocNum
}

func (f *linkFixture) nonFolderFiles() int64 {
	f.t.Helper()
	var count int64
	if err := f.db.Model(&entity.File{}).Where("type <> ?", "folder").Count(&count).Error; err != nil {
		f.t.Fatal(err)
	}
	return count
}

func (f *linkFixture) objects(bucket string) []string {
	f.t.Helper()
	if !f.store.BucketExists(f.t.Context(), bucket) {
		return nil
	}
	keys, err := f.store.ListObjects(f.t.Context(), bucket)
	if err != nil {
		f.t.Fatal(err)
	}
	return keys
}

func (f *linkFixture) read(bucket, key string) string {
	f.t.Helper()
	data, err := f.store.Get(f.t.Context(), bucket, key)
	if err != nil {
		f.t.Fatalf("get %s/%s: %v", bucket, key, err)
	}
	return string(data)
}

// failCreates and failDeletes fail the db statements that match, until the
// test ends.
func (f *linkFixture) failCreates(match func(*gorm.DB) bool) {
	f.t.Helper()
	inject := func(tx *gorm.DB) {
		if match(tx) {
			_ = tx.AddError(errors.New("injected create failure"))
		}
	}
	if err := f.db.Callback().Create().Before("gorm:create").Register("test:fail-create", inject); err != nil {
		f.t.Fatal(err)
	}
	f.t.Cleanup(func() { _ = f.db.Callback().Create().Remove("test:fail-create") })
}

func (f *linkFixture) failDeletes(match func(*gorm.DB) bool) {
	f.t.Helper()
	inject := func(tx *gorm.DB) {
		if match(tx) {
			_ = tx.AddError(errors.New("injected delete failure"))
		}
	}
	if err := f.db.Callback().Delete().Before("gorm:delete").Register("test:fail-delete", inject); err != nil {
		f.t.Fatal(err)
	}
	f.t.Cleanup(func() { _ = f.db.Callback().Delete().Remove("test:fail-delete") })
}

// isDocumentFileRow matches the insert of a non-folder File row.
func isDocumentFileRow(tx *gorm.DB) bool {
	file, ok := tx.Statement.Dest.(*entity.File)
	return ok && file.Type != "folder"
}

// P1: the target holds its own object at the source's key; the copy takes
// another key and reads the source's bytes through every resolver.
func TestLinkDatasetFileKeepsTheTargetObject(t *testing.T) {
	f := newLinkFixture(t, "kb-a", "kb-b")
	f.source()
	f.doc("b-doc", "kb-b", "b.pdf", "a.pdf", 500)
	f.put("kb-b", "a.pdf", "target bytes")
	f.link("add", "src-file", "kb-b")

	copied := f.copied("kb-b", "b-doc")
	if *copied.Location == "a.pdf" {
		t.Fatal("the copy took the key of the target's own object")
	}
	if got := f.read("kb-b", "a.pdf"); got != "target bytes" {
		t.Fatalf("target object = %q, want it unchanged", got)
	}
	ctx := t.Context()
	bucket, key, err := f.svc.documentSvc.GetDocumentStorageAddress(ctx, &copied)
	if err != nil || f.read(bucket, key) != linkSourceBytes {
		t.Fatalf("GetDocumentStorageAddress = %s/%s, %v; want the source bytes", bucket, key, err)
	}
	ref, err := componentpkg.ResolveDocumentStorage(ctx, f.db, copied.ID)
	if err != nil || f.read(ref.Bucket, ref.Path) != linkSourceBytes {
		t.Fatalf("ResolveDocumentStorage = %+v, %v; want the source bytes", ref, err)
	}
	address, err := filesvc.NewFileService(f.svc.documentSvc).GetStorageAddress(ctx, f.fileOf(copied.ID).ID)
	if err != nil || f.read(address.Bucket, address.Name) != linkSourceBytes {
		t.Fatalf("FileService.GetStorageAddress = %+v, %v; want the source bytes", address, err)
	}
}

// P2: a link without collision writes the object into the target, and the
// copy maps to its own File row under the target's dataset folder.
func TestLinkDatasetFileWritesItsOwnRows(t *testing.T) {
	f := newLinkFixture(t, "kb-a", "kb-b")
	f.source()
	f.link("add", "src-file", "kb-b")

	copied := f.copied("kb-b")
	if got := f.read("kb-b", *copied.Location); got != linkSourceBytes {
		t.Fatalf("copied object = %q, want the source bytes", got)
	}
	file := f.fileOf(copied.ID)
	if file.ID == "src-file" || file.SourceType != string(entity.FileSourceKnowledgebase) || file.Location == nil || *file.Location != *copied.Location {
		t.Fatalf("copy's File row = %+v, want its own knowledgebase row at the copy's key", file)
	}
	var folder entity.File
	if err := f.db.Where("id = ?", file.ParentID).Take(&folder).Error; err != nil || folder.Name != "Dataset kb-b" || folder.Type != "folder" {
		t.Fatalf("copy's File parent = %+v, %v; want the target's dataset folder", folder, err)
	}
	if mappings := f.mappingsOfFile("src-file"); len(mappings) != 1 || *mappings[0].DocumentID != "src-doc" {
		t.Fatalf("source File mappings = %d, want only its own document", len(mappings))
	}
	if f.docNum("kb-b") != 1 {
		t.Fatalf("target doc_num = %d, want 1", f.docNum("kb-b"))
	}
}

// P3: a missing source object writes nothing.
func TestLinkDatasetFileWithoutSourceObjectWritesNothing(t *testing.T) {
	f := newLinkFixture(t, "kb-a", "kb-b")
	f.source()
	if err := f.store.Remove(t.Context(), "kb-a", "a.pdf"); err != nil {
		t.Fatal(err)
	}
	files := f.nonFolderFiles()
	f.link("add", "src-file", "kb-b")

	if docs := f.docsOf("kb-b"); len(docs) != 0 {
		t.Fatalf("documents in the target = %d, want none", len(docs))
	}
	if got := f.nonFolderFiles(); got != files {
		t.Fatalf("File rows = %d, want %d", got, files)
	}
	if f.docNum("kb-b") != 0 {
		t.Fatalf("target doc_num = %d, want 0", f.docNum("kb-b"))
	}
}

// P4: an insert failure after the copy removes the copied object.
func TestLinkDatasetFileRemovesTheCopyWhenTheInsertFails(t *testing.T) {
	f := newLinkFixture(t, "kb-a", "kb-b")
	f.source()
	f.failCreates(func(tx *gorm.DB) bool { return tx.Statement.Table == "document" })
	f.link("add", "src-file", "kb-b")

	if f.store.copies.Load() != 1 {
		t.Fatalf("copies = %d, want the copy before the insert", f.store.copies.Load())
	}
	if keys := f.objects("kb-b"); len(keys) != 0 {
		t.Fatalf("objects left in the target = %v, want none", keys)
	}
	if docs := f.docsOf("kb-b"); len(docs) != 0 {
		t.Fatalf("documents in the target = %d, want none", len(docs))
	}
}

// P5: a File row failure after the insert rolls the document back and
// removes the copied object.
func TestLinkDatasetFileRollsBackWhenTheFileRowFails(t *testing.T) {
	f := newLinkFixture(t, "kb-a", "kb-b")
	f.source()
	f.failCreates(isDocumentFileRow)
	f.link("add", "src-file", "kb-b")

	if docs := f.docsOf("kb-b"); len(docs) != 0 {
		t.Fatalf("documents in the target = %d, want the insert rolled back", len(docs))
	}
	if f.docNum("kb-b") != 0 {
		t.Fatalf("target doc_num = %d, want 0", f.docNum("kb-b"))
	}
	if keys := f.objects("kb-b"); len(keys) != 0 {
		t.Fatalf("objects left in the target = %v, want none", keys)
	}
}

// P6: when the rollback fails too, the document and its object both stay.
func TestLinkDatasetFileKeepsTheObjectWhenTheRollbackFails(t *testing.T) {
	f := newLinkFixture(t, "kb-a", "kb-b")
	f.source()
	f.failCreates(isDocumentFileRow)
	f.failDeletes(func(tx *gorm.DB) bool { return tx.Statement.Table == "document" })
	f.link("add", "src-file", "kb-b")

	copied := f.copied("kb-b")
	if got := f.read("kb-b", *copied.Location); got != linkSourceBytes {
		t.Fatalf("object of the kept document = %q, want the source bytes", got)
	}
}

// P7, P8: a dataset file without exactly one mapping is not linked.
func TestLinkDatasetFileRefusesASourceWithoutOneMapping(t *testing.T) {
	for _, test := range []struct {
		name  string
		setup func(*linkFixture)
	}{
		{name: "two mappings", setup: func(f *linkFixture) {
			f.doc("src-doc", "kb-a", "a.pdf", "a.pdf", 1000)
			f.doc("c-doc", "kb-c", "a.pdf", "a.pdf", 3000)
			f.file("src-file", "a.pdf", "a.pdf", "knowledgebase", 2000, "src-doc", "c-doc")
			f.put("kb-a", "a.pdf", linkSourceBytes)
		}},
		{name: "no mapping", setup: func(f *linkFixture) {
			f.file("src-file", "a.pdf", "a.pdf", "knowledgebase", 2000)
			f.put("kb-a", "a.pdf", linkSourceBytes)
		}},
	} {
		t.Run(test.name, func(t *testing.T) {
			f := newLinkFixture(t, "kb-a", "kb-b", "kb-c")
			test.setup(f)
			f.link("add", "src-file", "kb-b")
			if docs := f.docsOf("kb-b"); len(docs) != 0 {
				t.Fatalf("documents in the target = %d, want none", len(docs))
			}
			if f.store.copies.Load() != 0 {
				t.Fatalf("copies = %d, want none", f.store.copies.Load())
			}
		})
	}
}

// P9: the owner's own dataset is no copy target.
func TestLinkDatasetFileSkipsTheOwnersDataset(t *testing.T) {
	f := newLinkFixture(t, "kb-a")
	f.source()
	f.link("add", "src-file", "kb-a")
	if docs := f.docsOf("kb-a"); len(docs) != 1 {
		t.Fatalf("documents in the owner's dataset = %d, want only the owner", len(docs))
	}
}

// P10: a virtual source (empty key) is copied as rows only; another virtual
// document of its dataset does not name its empty key.
func TestLinkDatasetFileCopiesAVirtualSourceAsRows(t *testing.T) {
	f := newLinkFixture(t, "kb-a", "kb-b")
	f.doc("src-doc", "kb-a", "v.txt", "", 1000)
	f.doc("other-virtual", "kb-a", "w.txt", "", 1000)
	f.file("src-file", "v.txt", "", "knowledgebase", 2000, "src-doc")
	f.link("add", "src-file", "kb-b")

	copied := f.copied("kb-b")
	if copied.Location == nil || *copied.Location != "" {
		t.Fatalf("copy location = %v, want empty", copied.Location)
	}
	if file := f.fileOf(copied.ID); file.ID == "src-file" {
		t.Fatal("the copy maps to the source File")
	}
	if f.store.copies.Load() != 0 {
		t.Fatalf("copies = %d, want none for a virtual source", f.store.copies.Load())
	}
}

// P11: the copy carries the source's content hash and not its connector
// source type.
func TestLinkDatasetFileCopiesTheHashNotTheSourceType(t *testing.T) {
	f := newLinkFixture(t, "kb-a", "kb-b")
	hash := "0123456789abcdef0123456789abcdef"
	f.source(func(doc *entity.Document) {
		doc.ContentHash = &hash
		doc.SourceType = "rest_api"
	})
	f.link("add", "src-file", "kb-b")

	copied := f.copied("kb-b")
	if copied.ContentHash == nil || *copied.ContentHash != hash {
		t.Fatalf("copy content hash = %v, want the source's", copied.ContentHash)
	}
	if copied.SourceType != "local" {
		t.Fatalf("copy source_type = %q, want local", copied.SourceType)
	}
}

// P12: replace mode keeps the document a dataset file belongs to.
func TestLinkDatasetFileReplaceKeepsTheOwner(t *testing.T) {
	f := newLinkFixture(t, "kb-a", "kb-b")
	f.source()
	f.link("replace", "src-file", "kb-b")

	if docs := f.docsOf("kb-a"); len(docs) != 1 || docs[0].ID != "src-doc" {
		t.Fatalf("owner dataset documents = %v, want the owner kept", docs)
	}
	f.copied("kb-b")
}

// P13, P14: a LOCAL file and any non-dataset source type keep the shared
// link: no object copied, the new documents map to the linked File.
func TestLinkNonDatasetFileKeepsTheSharedLink(t *testing.T) {
	for _, test := range []struct {
		name       string
		sourceType string
		fileType   string
	}{
		{name: "local file", sourceType: "", fileType: "pdf"},
		{name: "skill space row", sourceType: "skill_space", fileType: "folder"},
	} {
		t.Run(test.name, func(t *testing.T) {
			f := newLinkFixture(t, "kb-b", "kb-c")
			location := "shared.pdf"
			file := &entity.File{ID: "shared-file", ParentID: "user-folder", TenantID: "tenant-1", CreatedBy: "tenant-1", Name: "shared.pdf",
				Location: &location, SourceType: test.sourceType, Type: test.fileType, Size: 8}
			if err := f.db.Create(file).Error; err != nil {
				t.Fatal(err)
			}
			f.put("user-folder", "shared.pdf", linkSourceBytes)
			f.link("add", "shared-file", "kb-b", "kb-c")

			if f.store.copies.Load() != 0 {
				t.Fatalf("copies = %d, want none", f.store.copies.Load())
			}
			mappings := f.mappingsOfFile("shared-file")
			if len(mappings) != 2 {
				t.Fatalf("mappings of the shared File = %d, want two", len(mappings))
			}
			for _, kb := range []string{"kb-b", "kb-c"} {
				copied := f.copied(kb)
				if copied.Location == nil || *copied.Location != "shared.pdf" {
					t.Fatalf("linked document in %s names %v, want the file's key", kb, copied.Location)
				}
				if f.fileOf(copied.ID).ID != "shared-file" {
					t.Fatalf("linked document in %s does not map to the shared File", kb)
				}
			}
		})
	}
}

// P15: a legacy link remnant (the owner gone, one mapping left to a document
// of another dataset) is no copy source. The base fixture is refused by the
// create-time order; the clock-skew variant, whose remnant looks older than
// the File, by the other document of its dataset naming the same key.
func TestLinkDatasetFileRefusesALegacyRemnant(t *testing.T) {
	for _, test := range []struct {
		name  string
		setup func(*linkFixture)
	}{
		{name: "remnant created after the file", setup: func(f *linkFixture) {
			f.doc("remnant", "kb-b", "a.pdf", "a.pdf", 3000)
			f.file("src-file", "a.pdf", "a.pdf", "knowledgebase", 2000, "remnant")
			f.put("kb-b", "a.pdf", "another upload's bytes")
		}},
		{name: "remnant stamped before the file", setup: func(f *linkFixture) {
			f.doc("remnant", "kb-b", "a.pdf", "a.pdf", 1000)
			f.doc("upload", "kb-b", "upload.pdf", "a.pdf", 1500)
			f.file("src-file", "a.pdf", "a.pdf", "knowledgebase", 2000, "remnant")
			f.put("kb-b", "a.pdf", "another upload's bytes")
		}},
	} {
		t.Run(test.name, func(t *testing.T) {
			f := newLinkFixture(t, "kb-b", "kb-c")
			test.setup(f)
			f.link("add", "src-file", "kb-c")
			if docs := f.docsOf("kb-c"); len(docs) != 0 {
				t.Fatalf("documents in the target = %d, want none", len(docs))
			}
			if f.store.copies.Load() != 0 {
				t.Fatalf("copies = %d, want none", f.store.copies.Load())
			}
		})
	}
}

// P1 (object only): an object at the probed key that no document names is
// skipped too, and stays unchanged.
func TestLinkDatasetFileSkipsAnUnnamedObjectInTheTarget(t *testing.T) {
	f := newLinkFixture(t, "kb-a", "kb-b")
	f.source()
	f.put("kb-b", "a.pdf", "stray bytes")
	f.link("add", "src-file", "kb-b")

	copied := f.copied("kb-b")
	if *copied.Location == "a.pdf" {
		t.Fatal("the copy took the key of an object in the target")
	}
	if got := f.read("kb-b", "a.pdf"); got != "stray bytes" {
		t.Fatalf("target object = %q, want it unchanged", got)
	}
	if got := f.read("kb-b", *copied.Location); got != linkSourceBytes {
		t.Fatalf("copied object = %q, want the source bytes", got)
	}
}

// P16: a key named by a document of the target is not taken, even without
// an object there.
func TestLinkDatasetFileSkipsAKeyNamedInTheTarget(t *testing.T) {
	f := newLinkFixture(t, "kb-a", "kb-b")
	f.source()
	f.doc("b-doc", "kb-b", "b.pdf", "a.pdf", 500)
	f.link("add", "src-file", "kb-b")

	copied := f.copied("kb-b", "b-doc")
	if *copied.Location == "a.pdf" {
		t.Fatal("the copy took a key another document of the target names")
	}
	if got := f.read("kb-b", *copied.Location); got != linkSourceBytes {
		t.Fatalf("copied object = %q, want the source bytes", got)
	}
}

// failQueries fails the reads that match, until the test ends.
func (f *linkFixture) failQueries(match func(*gorm.DB) bool) {
	f.t.Helper()
	inject := func(tx *gorm.DB) {
		if match(tx) {
			_ = tx.AddError(errors.New("injected query failure"))
		}
	}
	if err := f.db.Callback().Query().After("gorm:query").Register("test:fail-query", inject); err != nil {
		f.t.Fatal(err)
	}
	f.t.Cleanup(func() { _ = f.db.Callback().Query().Remove("test:fail-query") })
}

// assertNothingWritten asserts the link left no document, File row, object
// or copy in kb-b.
func (f *linkFixture) assertNothingWritten(files int64) {
	f.t.Helper()
	if docs := f.docsOf("kb-b"); len(docs) != 0 {
		f.t.Fatalf("documents in the target = %d, want none", len(docs))
	}
	if got := f.nonFolderFiles(); got != files {
		f.t.Fatalf("File rows = %d, want %d", got, files)
	}
	if keys := f.objects("kb-b"); len(keys) != 0 {
		f.t.Fatalf("objects in the target = %v, want none", keys)
	}
	if f.docNum("kb-b") != 0 {
		f.t.Fatalf("target doc_num = %d, want 0", f.docNum("kb-b"))
	}
}

// A failed lookup of the target's document keys during the probe leaves
// nothing behind (copy-failed).
func TestLinkDatasetFileWritesNothingWhenTheKeyProbeFails(t *testing.T) {
	f := newLinkFixture(t, "kb-a", "kb-b")
	f.source()
	files := f.nonFolderFiles()
	f.failQueries(func(tx *gorm.DB) bool {
		return tx.Statement.Table == "document" && strings.Contains(tx.Statement.SQL.String(), "location =") &&
			slices.Contains(tx.Statement.Vars, any("kb-b"))
	})
	f.link("add", "src-file", "kb-b")
	f.assertNothingWritten(files)
	if f.store.copies.Load() != 0 {
		t.Fatalf("copies = %d, want none", f.store.copies.Load())
	}
}

// A failed dataset folder leaves nothing behind (file-row-failed).
func TestLinkDatasetFileWritesNothingWhenTheFolderFails(t *testing.T) {
	f := newLinkFixture(t, "kb-a", "kb-b")
	f.source()
	files := f.nonFolderFiles()
	f.failCreates(func(tx *gorm.DB) bool {
		file, ok := tx.Statement.Dest.(*entity.File)
		return ok && file.Type == "folder"
	})
	f.link("add", "src-file", "kb-b")
	f.assertNothingWritten(files)
	if f.store.copies.Load() != 0 {
		t.Fatalf("copies = %d, want none", f.store.copies.Load())
	}
}

// A refused source and a failed source lookup are logged as different states.
func TestLinkDatasetFileLogsTheRefusalState(t *testing.T) {
	for _, test := range []struct {
		name  string
		setup func(*linkFixture)
		want  string
	}{
		{name: "no mapping", want: "source-not-single-owner", setup: func(f *linkFixture) {
			f.file("src-file", "a.pdf", "a.pdf", "knowledgebase", 2000)
		}},
		{name: "mapping lookup fails", want: "source-lookup-failed", setup: func(f *linkFixture) {
			f.source()
			f.failQueries(func(tx *gorm.DB) bool { return tx.Statement.Table == "file2document" })
		}},
	} {
		t.Run(test.name, func(t *testing.T) {
			f := newLinkFixture(t, "kb-a", "kb-b")
			test.setup(f)
			core, logs := observer.New(zapcore.WarnLevel)
			previous := common.Logger
			common.Logger = zap.New(core)
			t.Cleanup(func() { common.Logger = previous })
			f.link("add", "src-file", "kb-b")
			entries := logs.FilterMessage("convertFiles: dataset file not linked").All()
			if len(entries) != 1 || entries[0].ContextMap()["state"] != test.want {
				t.Fatalf("refusal logs = %v, want one with state %s", entries, test.want)
			}
		})
	}
}
