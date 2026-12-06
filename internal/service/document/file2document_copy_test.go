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
	"encoding/json"
	"errors"
	"reflect"
	"slices"
	"strings"
	"sync/atomic"
	"testing"

	mysqldriver "github.com/go-sql-driver/mysql"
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

// copySpyStorage counts Copy calls on top of the memory storage. existsErr
// fails ObjectExists for a bucket/key, even when it is occupied; probed
// records the probed keys (single-goroutine tests only).
type copySpyStorage struct {
	storage.Storage
	copies    atomic.Int32
	existsErr map[string]error
	probed    []string
}

func (s *copySpyStorage) ObjectExists(ctx context.Context, bucket, fnm string) (bool, error) {
	key := bucket + "/" + fnm
	if s.existsErr != nil {
		s.probed = append(s.probed, key)
		if err := s.existsErr[key]; err != nil {
			return false, err
		}
	}
	return s.Storage.ObjectExists(ctx, bucket, fnm)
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

// goneAtTheLock deletes kb's dataset folder right before the link locks it,
// on the locking transaction's connection.
func (f *linkFixture) goneAtTheLock(kb string) {
	f.t.Helper()
	done := false
	remove := func(tx *gorm.DB) {
		if _, locking := tx.Statement.Clauses["FOR"]; !locking || tx.Statement.Table != "file" || done {
			return
		}
		done = true
		if _, err := tx.Statement.ConnPool.ExecContext(tx.Statement.Context,
			"DELETE FROM file WHERE type = 'folder' AND name = ?", "Dataset "+kb); err != nil {
			_ = tx.AddError(err)
		}
	}
	if err := f.db.Callback().Query().Before("gorm:query").Register("test:folder-gone", remove); err != nil {
		f.t.Fatal(err)
	}
	f.t.Cleanup(func() { _ = f.db.Callback().Query().Remove("test:folder-gone") })
}

func (f *linkFixture) count(model any) int64 {
	f.t.Helper()
	var n int64
	if err := f.db.Model(model).Count(&n).Error; err != nil {
		f.t.Fatal(err)
	}
	return n
}

// Handover unit 5 fix 2 (audits/u5_small_20261117/design.md, cells A1-A6 and
// V1-V6): a link copy's Document, File row and mapping commit in one
// transaction, so a failure at any step leaves none of them, nor the target's
// fork row, doc_num or copied object, for an object and a virtual source. The
// last column (the File row fails and a document delete would fail too) is
// the old rollback-failed state, which left the document behind.
func TestLinkDatasetFileWritesNothingWhenAStepFails(t *testing.T) {
	isTable := func(table string) func(*gorm.DB) bool {
		return func(tx *gorm.DB) bool { return tx.Statement.Table == table }
	}
	steps := []struct {
		name  string
		state string
		fail  func(*linkFixture)
	}{
		{"1 folder gone at the lock", "file-row-failed", func(f *linkFixture) { f.goneAtTheLock("kb-b") }},
		{"2 document insert", "insert-failed", func(f *linkFixture) { f.failCreates(isTable("document")) }},
		{"3 fork snapshot", "insert-failed", func(f *linkFixture) { f.failCreates(isTable("fork_document_config")) }},
		{"4 File row", "file-row-failed", func(f *linkFixture) { f.failCreates(isDocumentFileRow) }},
		{"5 mapping", "file-row-failed", func(f *linkFixture) { f.failCreates(isTable("file2document")) }},
		{"6 File row, document delete fails", "file-row-failed", func(f *linkFixture) {
			f.failCreates(isDocumentFileRow)
			f.failDeletes(isTable("document"))
		}},
	}
	sources := []struct {
		name  string
		setup func(*linkFixture)
	}{
		{"A object", func(f *linkFixture) { f.source() }},
		{"V virtual", func(f *linkFixture) {
			f.doc("src-doc", "kb-a", "v.txt", "", 1000)
			f.file("src-file", "v.txt", "", "knowledgebase", 2000, "src-doc")
		}},
	}
	for _, source := range sources {
		for _, step := range steps {
			t.Run(source.name+"/"+step.name, func(t *testing.T) {
				f := newLinkFixture(t, "kb-a", "kb-b")
				source.setup(f)
				f.forkTarget("kb-b", `{"layout_recognize":"Docling"}`)
				files, mappings := f.nonFolderFiles(), f.count(&entity.File2Document{})
				step.fail(f)
				core, logs := observer.New(zapcore.WarnLevel)
				previous := common.Logger
				common.Logger = zap.New(core)
				t.Cleanup(func() { common.Logger = previous })
				f.link("add", "src-file", "kb-b")

				f.assertNothingWritten(files)
				if got := f.count(&entity.File2Document{}); got != mappings {
					t.Fatalf("mappings = %d, want %d", got, mappings)
				}
				var forkRows int64
				if err := f.db.Model(&entity.ForkDocumentConfig{}).Where("kb_id = ?", "kb-b").Count(&forkRows).Error; err != nil || forkRows != 0 {
					t.Fatalf("fork rows of the target = %d, %v; want none", forkRows, err)
				}
				entries := logs.FilterMessage("convertFiles: dataset file not linked").All()
				if len(entries) != 1 || entries[0].ContextMap()["state"] != step.state {
					t.Fatalf("link logs = %v, want one with state %s", entries, step.state)
				}
			})
		}
	}
}

// lockEvent is one locking read or insert of a link, with its transaction.
type lockEvent struct {
	what string
	pool gorm.ConnPool
}

// The link copy locks the target's dataset folder before it inserts the
// Document, the order of dataset delete, and writes the Document, its File
// row and its mapping inside that one transaction.
func TestLinkDatasetFileLocksTheFolderBeforeTheDocument(t *testing.T) {
	f := newLinkFixture(t, "kb-a", "kb-b")
	f.source()
	var events []lockEvent
	record := func(kind string) func(*gorm.DB) {
		return func(tx *gorm.DB) {
			if kind == "lock" {
				// The ranked tables' locks are L18's (locktest); this pin
				// orders the folder lock against the inserts.
				if _, locking := tx.Statement.Clauses["FOR"]; !locking || tx.Statement.Table != "file" {
					return
				}
			}
			what := kind + " " + tx.Statement.Table
			if file, ok := tx.Statement.Dest.(*entity.File); ok && kind == "insert" {
				what += " " + map[bool]string{true: "folder", false: "row"}[file.Type == "folder"]
			}
			events = append(events, lockEvent{what: what, pool: tx.Statement.ConnPool})
		}
	}
	if err := f.db.Callback().Query().Before("gorm:query").Register("test:record-lock", record("lock")); err != nil {
		t.Fatal(err)
	}
	if err := f.db.Callback().Create().Before("gorm:create").Register("test:record-insert", record("insert")); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_ = f.db.Callback().Query().Remove("test:record-lock")
		_ = f.db.Callback().Create().Remove("test:record-insert")
	})
	f.link("add", "src-file", "kb-b")
	f.copied("kb-b")

	start := slices.IndexFunc(events, func(e lockEvent) bool { return e.what == "lock file" })
	if start < 0 {
		t.Fatalf("events %v: the dataset folder was never locked", events)
	}
	var got []string
	for _, e := range events[start:] {
		if e.pool != events[start].pool {
			t.Fatalf("events %v: %q ran outside the folder lock's transaction", events, e.what)
		}
		if _, inTx := e.pool.(gorm.TxCommitter); !inTx {
			t.Fatalf("events %v: %q ran outside a transaction", events, e.what)
		}
		got = append(got, e.what)
	}
	if want := []string{"lock file", "insert document", "insert file row", "insert file2document"}; !slices.Equal(got, want) {
		t.Fatalf("link statements from the folder lock = %v, want %v", got, want)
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

// forkTarget gives kb a fork profile whose config is configText.
func (f *linkFixture) forkTarget(kb, configText string) {
	f.t.Helper()
	if err := f.db.Create(&entity.ForkDatasetProfile{KbID: kb, Profile: entity.ForkProfileV1}).Error; err != nil {
		f.t.Fatal(err)
	}
	if err := f.db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", configText, kb).Error; err != nil {
		f.t.Fatal(err)
	}
}

// sourceConfig stores configText as src-doc's fork_document_config.
func (f *linkFixture) sourceConfig(configText string) {
	f.t.Helper()
	if err := f.db.Create(&entity.ForkDocumentConfig{DocID: "src-doc", KbID: "kb-a"}).Error; err != nil {
		f.t.Fatal(err)
	}
	if err := f.db.Exec("UPDATE fork_document_config SET parser_config = ? WHERE doc_id = ?", configText, "src-doc").Error; err != nil {
		f.t.Fatal(err)
	}
}

// decodedJSON decodes a JSON object text for a structural comparison.
func decodedJSON(t *testing.T, text string) map[string]any {
	t.Helper()
	var v map[string]any
	if err := json.Unmarshal([]byte(text), &v); err != nil {
		t.Fatalf("decode %s: %v", text, err)
	}
	return v
}

const (
	linkOCRA      = `{"mode":"explicit","languages":["en"],"scan_policy":"auto"}`
	linkOCRB      = `{"mode":"explicit","languages":["de","fr"],"scan_policy":"never"}`
	linkTargetEnr = `{"enabled":false,"vlm_model":"target-vlm","heading_prefix":true}`
)

// U6 pins 1-8 and 10 (design §10): a link carries the source document's
// active ocr_override whole over the fork target's config; an inactive one
// (absent, null, a non-object, an `inherit` object in any case) or a source
// without a fork row leaves the target's own ocr_override; every other key
// comes from the target.
func TestLinkDatasetFileCarriesTheSourcesActiveOCROverride(t *testing.T) {
	targetWithB := `{"layout_recognize":"Docling","enrichment":` + linkTargetEnr + `,"ocr_override":` + linkOCRB + `}`
	targetWithoutOCR := `{"layout_recognize":"Docling","enrichment":` + linkTargetEnr + `}`
	for _, test := range []struct {
		name   string
		source string // "" writes no fork row for the source
		target string
		want   string
	}{
		{name: "1 explicit object, target without override", source: `{"ocr_override":` + linkOCRA + `}`, target: targetWithoutOCR,
			want: `{"layout_recognize":"Docling","enrichment":` + linkTargetEnr + `,"ocr_override":` + linkOCRA + `}`},
		{name: "2 explicit object replaces the target's", source: `{"ocr_override":` + linkOCRA + `}`, target: targetWithB,
			want: `{"layout_recognize":"Docling","enrichment":` + linkTargetEnr + `,"ocr_override":` + linkOCRA + `}`},
		{name: "3 partial object stays whole", source: `{"ocr_override":{"scan_policy":"force"}}`, target: targetWithB,
			want: `{"layout_recognize":"Docling","enrichment":` + linkTargetEnr + `,"ocr_override":{"scan_policy":"force"}}`},
		{name: "4 no ocr_override key", source: `{"layout_recognize":"DeepDOC"}`, target: targetWithB, want: targetWithB},
		{name: "5 null", source: `{"ocr_override":null}`, target: targetWithB, want: targetWithB},
		{name: "6 inherit", source: `{"ocr_override":{"mode":"inherit","languages":["en"]}}`, target: targetWithB, want: targetWithB},
		{name: "6 INHERIT", source: `{"ocr_override":{"mode":" INHERIT "}}`, target: targetWithB, want: targetWithB},
		{name: "7 non-object", source: `{"ocr_override":"en"}`, target: targetWithB, want: targetWithB},
		{name: "8 no source fork row", source: "", target: targetWithB, want: targetWithB},
		{name: "10 non-OCR keys come from the target",
			source: `{"ocr_override":` + linkOCRA + `,"layout_recognize":"DeepDOC","enrichment":{"enabled":true,"vlm_model":"source-vlm"}}`,
			target: targetWithB,
			want:   `{"layout_recognize":"Docling","enrichment":` + linkTargetEnr + `,"ocr_override":` + linkOCRA + `}`},
	} {
		t.Run(test.name, func(t *testing.T) {
			f := newLinkFixture(t, "kb-a", "kb-b")
			f.source()
			if test.source != "" {
				f.sourceConfig(test.source)
			}
			f.forkTarget("kb-b", test.target)
			f.link("add", "src-file", "kb-b")

			copied := f.copied("kb-b")
			text, ok := forkRowText(t, copied.ID)
			if !ok {
				t.Fatal("the copy has no fork_document_config row")
			}
			if got, want := decodedJSON(t, text), decodedJSON(t, test.want); !reflect.DeepEqual(got, want) {
				t.Fatalf("copy config = %s, want %s", text, test.want)
			}
		})
	}
}

// U6 pin 9: a non-fork target gets no fork row, whatever the source carries.
func TestLinkDatasetFileWritesNoForkRowIntoANonForkTarget(t *testing.T) {
	f := newLinkFixture(t, "kb-a", "kb-b")
	f.source()
	f.sourceConfig(`{"ocr_override":` + linkOCRA + `}`)
	f.link("add", "src-file", "kb-b")

	copied := f.copied("kb-b")
	if text, ok := forkRowText(t, copied.ID); ok {
		t.Fatalf("copy fork config = %s, want no row", text)
	}
}

// U6 pin 11: a failed read of the source's fork config stops the link for the
// file (source-config-failed): no object copied, no document written.
func TestLinkDatasetFileStopsWhenTheSourceConfigReadFails(t *testing.T) {
	f := newLinkFixture(t, "kb-a", "kb-b")
	f.source()
	f.sourceConfig(`{"ocr_override":` + linkOCRA + `}`)
	f.forkTarget("kb-b", `{"layout_recognize":"Docling"}`)
	files := f.nonFolderFiles()
	f.failQueries(func(tx *gorm.DB) bool { return tx.Statement.Table == "fork_document_config" })
	core, logs := observer.New(zapcore.WarnLevel)
	previous := common.Logger
	common.Logger = zap.New(core)
	t.Cleanup(func() { common.Logger = previous })
	f.link("add", "src-file", "kb-b")

	f.assertNothingWritten(files)
	if f.store.copies.Load() != 0 {
		t.Fatalf("copies = %d, want none", f.store.copies.Load())
	}
	entries := logs.FilterMessage("convertFiles: dataset file not linked").All()
	if len(entries) != 1 || entries[0].ContextMap()["state"] != "source-config-failed" {
		t.Fatalf("refusal logs = %v, want one with state source-config-failed", entries)
	}
}

// U6 deep copy: the copy's config shares no state with the override map the
// caller built; mutating it after the insert leaves the snapshot unchanged.
func TestLinkOverrideSnapshotSharesNoStateWithTheCaller(t *testing.T) {
	f := newLinkFixture(t, "kb-b")
	f.forkTarget("kb-b", `{"layout_recognize":"Docling"}`)
	override := map[string]any{"ocr_override": decodedJSON(t, linkOCRA)}
	doc := &entity.Document{ID: "doc-1", KbID: "kb-b", ParserID: "naive", ParserConfig: entity.JSONMap{}, Type: "pdf",
		CreatedBy: "tenant-1", Suffix: "pdf"}
	snapshot, err := f.svc.documentSvc.InsertDocument(f.ctx, doc, override)
	if err != nil {
		t.Fatal(err)
	}
	carried := override["ocr_override"].(map[string]any)
	carried["mode"] = "inherit"
	carried["languages"].([]any)[0] = "xx"
	want := decodedJSON(t, `{"layout_recognize":"Docling","ocr_override":`+linkOCRA+`}`)
	if got := decodedJSON(t, jsonText(t, snapshot)); !reflect.DeepEqual(got, want) {
		t.Fatalf("snapshot after mutating the caller's override = %s, want %s", jsonText(t, snapshot), jsonText(t, want))
	}
	text, ok := forkRowText(t, doc.ID)
	if !ok || !reflect.DeepEqual(decodedJSON(t, text), want) {
		t.Fatalf("stored config = %s (row %v), want %s", text, ok, jsonText(t, want))
	}
}

// localLinkSource writes the shared File the LOCAL link branch links (both
// non-dataset shapes: a LOCAL file and a skill-space row).
func (f *linkFixture) localLinkSource(sourceType, fileType string) {
	f.t.Helper()
	location := "shared.pdf"
	file := &entity.File{ID: "shared-file", ParentID: "user-folder", TenantID: "tenant-1", CreatedBy: "tenant-1", Name: "shared.pdf",
		Location: &location, SourceType: sourceType, Type: fileType, Size: 8}
	if err := f.db.Create(file).Error; err != nil {
		f.t.Fatal(err)
	}
}

// fileGoneAtTheLock deletes fileID right before a transaction locks a file
// row, on that transaction's connection.
func (f *linkFixture) fileGoneAtTheLock(fileID string) {
	f.t.Helper()
	done := false
	remove := func(tx *gorm.DB) {
		if _, locking := tx.Statement.Clauses["FOR"]; !locking || tx.Statement.Table != "file" || done {
			return
		}
		done = true
		if _, err := tx.Statement.ConnPool.ExecContext(tx.Statement.Context, "DELETE FROM file WHERE id = ?", fileID); err != nil {
			_ = tx.AddError(err)
		}
	}
	if err := f.db.Callback().Query().Before("gorm:query").Register("test:file-gone", remove); err != nil {
		f.t.Fatal(err)
	}
	f.t.Cleanup(func() { _ = f.db.Callback().Query().Remove("test:file-gone") })
}

// Handover unit 5 coordinator item 2 (design note "LOCAL branch", cells
// L1-L4 for each non-dataset shape): a LOCAL link's Document and mapping
// commit in one transaction, so a failure at any step leaves neither, nor the
// target's fork row or doc_num; a file gone by the lock refuses the link.
func TestLinkLocalFileWritesNothingWhenAStepFails(t *testing.T) {
	isTable := func(table string) func(*gorm.DB) bool {
		return func(tx *gorm.DB) bool { return tx.Statement.Table == table }
	}
	steps := []struct {
		name  string
		state string
		fail  func(*linkFixture)
	}{
		{"L1 file gone at the lock", "file-gone", func(f *linkFixture) { f.fileGoneAtTheLock("shared-file") }},
		{"L2 document insert", "insert-failed", func(f *linkFixture) { f.failCreates(isTable("document")) }},
		{"L3 fork snapshot", "insert-failed", func(f *linkFixture) { f.failCreates(isTable("fork_document_config")) }},
		{"L4 mapping", "mapping-failed", func(f *linkFixture) { f.failCreates(isTable("file2document")) }},
	}
	for _, shape := range []struct{ name, sourceType, fileType string }{
		{"local file", "", "pdf"},
		{"skill space row", "skill_space", "folder"},
	} {
		for _, step := range steps {
			t.Run(shape.name+"/"+step.name, func(t *testing.T) {
				f := newLinkFixture(t, "kb-b")
				f.localLinkSource(shape.sourceType, shape.fileType)
				f.forkTarget("kb-b", `{"layout_recognize":"Docling"}`)
				mappings := f.count(&entity.File2Document{})
				step.fail(f)
				core, logs := observer.New(zapcore.WarnLevel)
				previous := common.Logger
				common.Logger = zap.New(core)
				t.Cleanup(func() { common.Logger = previous })
				f.link("add", "shared-file", "kb-b")

				if docs := f.docsOf("kb-b"); len(docs) != 0 {
					t.Fatalf("documents in the target = %d, want none", len(docs))
				}
				if f.docNum("kb-b") != 0 {
					t.Fatalf("target doc_num = %d, want 0", f.docNum("kb-b"))
				}
				if got := f.count(&entity.File2Document{}); got != mappings {
					t.Fatalf("mappings = %d, want %d", got, mappings)
				}
				var forkRows int64
				if err := f.db.Model(&entity.ForkDocumentConfig{}).Where("kb_id = ?", "kb-b").Count(&forkRows).Error; err != nil || forkRows != 0 {
					t.Fatalf("fork rows of the target = %d, %v; want none", forkRows, err)
				}
				entries := logs.FilterMessage("convertFiles: file not linked").All()
				if len(entries) != 1 || entries[0].ContextMap()["state"] != step.state {
					t.Fatalf("link logs = %v, want one with state %s", entries, step.state)
				}
			})
		}
	}
}

// A LOCAL link locks the linked file's row before it inserts the Document,
// and writes the Document and its mapping inside that one transaction.
func TestLinkLocalFileLocksTheFileBeforeTheDocument(t *testing.T) {
	f := newLinkFixture(t, "kb-b")
	f.localLinkSource("", "pdf")
	var events []lockEvent
	record := func(kind string) func(*gorm.DB) {
		return func(tx *gorm.DB) {
			if kind == "lock" {
				if _, locking := tx.Statement.Clauses["FOR"]; !locking || tx.Statement.Table != "file" {
					return
				}
			}
			events = append(events, lockEvent{what: kind + " " + tx.Statement.Table, pool: tx.Statement.ConnPool})
		}
	}
	if err := f.db.Callback().Query().Before("gorm:query").Register("test:record-lock", record("lock")); err != nil {
		t.Fatal(err)
	}
	if err := f.db.Callback().Create().Before("gorm:create").Register("test:record-insert", record("insert")); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_ = f.db.Callback().Query().Remove("test:record-lock")
		_ = f.db.Callback().Create().Remove("test:record-insert")
	})
	f.link("add", "shared-file", "kb-b")
	f.copied("kb-b")

	start := slices.IndexFunc(events, func(e lockEvent) bool { return e.what == "lock file" })
	if start < 0 {
		t.Fatalf("events %v: the linked file was never locked", events)
	}
	var got []string
	for _, e := range events[start:] {
		if e.pool != events[start].pool {
			t.Fatalf("events %v: %q ran outside the file lock's transaction", events, e.what)
		}
		if _, inTx := e.pool.(gorm.TxCommitter); !inTx {
			t.Fatalf("events %v: %q ran outside a transaction", events, e.what)
		}
		got = append(got, e.what)
	}
	if want := []string{"lock file", "insert document", "insert file2document"}; !slices.Equal(got, want) {
		t.Fatalf("link statements from the file lock = %v, want %v", got, want)
	}
}

// conflictMappings fails the mapping insert with MySQL 1213, on the first
// attempt only or on every one, and counts the attempts.
func (f *linkFixture) conflictMappings(every bool) *atomic.Int32 {
	f.t.Helper()
	var attempts atomic.Int32
	inject := func(tx *gorm.DB) {
		if tx.Statement.Table != "file2document" {
			return
		}
		if n := attempts.Add(1); every || n == 1 {
			_ = tx.AddError(&mysqldriver.MySQLError{Number: 1213, Message: "injected deadlock"})
		}
	}
	if err := f.db.Callback().Create().Before("gorm:create").Register("test:conflict-mapping", inject); err != nil {
		f.t.Fatal(err)
	}
	f.t.Cleanup(func() { _ = f.db.Callback().Create().Remove("test:conflict-mapping") })
	return &attempts
}

// Code review r1 F1 (handover unit 5): both link transactions run after the
// request was answered, so a lock conflict is retried. A conflict on the
// first attempt is retried and the link completes; a conflict on every
// attempt stops after three, writes nothing, removes the copied object and
// is logged at error level with state lock-conflict.
func TestLinkRetriesALockConflict(t *testing.T) {
	type linkCase struct {
		name, message, fileID string
		setup                 func(*linkFixture)
	}
	for _, link := range []linkCase{
		{name: "dataset file", message: "convertFiles: dataset file not linked", fileID: "src-file",
			setup: func(f *linkFixture) { f.source() }},
		{name: "LOCAL file", message: "convertFiles: file not linked", fileID: "shared-file",
			setup: func(f *linkFixture) { f.localLinkSource("", "pdf") }},
	} {
		for _, every := range []bool{false, true} {
			t.Run(link.name+map[bool]string{false: "/conflict once", true: "/conflict every attempt"}[every], func(t *testing.T) {
				f := newLinkFixture(t, "kb-a", "kb-b")
				link.setup(f)
				attempts := f.conflictMappings(every)
				// common.Error reads the process log level.
				if err := common.InitLogger("info", common.FileOutput{}, "test"); err != nil {
					t.Fatal(err)
				}
				core, logs := observer.New(zapcore.WarnLevel)
				previous := common.Logger
				common.Logger = zap.New(core)
				t.Cleanup(func() { common.Logger = previous })
				f.link("add", link.fileID, "kb-b")

				failures := logs.FilterMessageSnippet(link.message).All()
				if !every {
					if attempts.Load() != 2 || len(failures) != 0 {
						t.Fatalf("attempts %d, failure logs %v; want the retry to complete the link", attempts.Load(), failures)
					}
					copied := f.copied("kb-b")
					if f.docNum("kb-b") != 1 || len(f.mappingsOfFile(f.fileOf(copied.ID).ID)) == 0 {
						t.Fatalf("doc_num %d; want the link complete", f.docNum("kb-b"))
					}
					return
				}
				if attempts.Load() != 3 {
					t.Fatalf("attempts = %d, want 3", attempts.Load())
				}
				if docs := f.docsOf("kb-b"); len(docs) != 0 || f.docNum("kb-b") != 0 {
					t.Fatalf("documents %d, doc_num %d; want nothing written", len(docs), f.docNum("kb-b"))
				}
				if keys := f.objects("kb-b"); len(keys) != 0 {
					t.Fatalf("objects left in the target = %v", keys)
				}
				if len(failures) != 1 || failures[0].Level != zapcore.ErrorLevel || failures[0].ContextMap()["state"] != "lock-conflict" {
					t.Fatalf("failure logs = %v, want one error-level lock-conflict", failures)
				}
			})
		}
	}
}
