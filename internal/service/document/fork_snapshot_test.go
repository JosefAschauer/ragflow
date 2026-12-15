package document

import (
	"encoding/json"
	"mime/multipart"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/dao/locktest"
	"ragflow/internal/entity"
	"ragflow/internal/storage"
)

const forkProfileText = `{"layout_recognize":"Docling","table_column_mode":"off","w":2.0}`

// insertForkKB inserts a dataset (a canvas-pipeline one, so the parser
// selection loads no DSL) and, when profileText is set, its fork profile.
func insertForkKB(t *testing.T, id, profileText string) *entity.Knowledgebase {
	t.Helper()
	pipelineID := "pipe-1"
	kb := &entity.Knowledgebase{ID: id, TenantID: "tenant-1", Name: id, ParserID: "naive", PipelineID: &pipelineID,
		ParserConfig: entity.JSONMap{"upstream": "column"}}
	if err := dao.DB.Create(kb).Error; err != nil {
		t.Fatal(err)
	}
	if profileText == "" {
		return kb
	}
	if err := dao.DB.Create(&entity.ForkDatasetProfile{KbID: id, Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	if err := dao.DB.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", profileText, id).Error; err != nil {
		t.Fatal(err)
	}
	return kb
}

func forkRowText(t *testing.T, docID string) (string, bool) {
	t.Helper()
	var texts []string
	if err := dao.DB.Table("fork_document_config").Where("doc_id = ?", docID).Pluck("parser_config", &texts).Error; err != nil {
		t.Fatal(err)
	}
	if len(texts) == 0 {
		return "", false
	}
	return texts[0], true
}

func jsonText(t *testing.T, v any) string {
	t.Helper()
	b, err := json.Marshal(v)
	if err != nil {
		t.Fatal(err)
	}
	return string(b)
}

// TestUploadsWriteTheForkSnapshot pins Gate F F16/F14 on the upload paths: a
// fork dataset's new document gets a full snapshot of the dataset's fork
// config in its insert transaction (the local upload's admitted form keys
// shallow over it, file_service.py:593), the response answers that snapshot,
// and the upstream column keeps the upstream config. A dataset without a
// profile gets no row and answers the upstream column.
func TestUploadsWriteTheForkSnapshot(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	mockStorage := newFakeUploadStorage()
	factory := storage.GetStorageFactory()
	origStorage := factory.GetStorage()
	factory.SetStorage(mockStorage)
	t.Cleanup(func() { factory.SetStorage(origStorage) })
	ctx := documentTestContext(t.Context())
	svc := testDocumentService(t)

	fork := insertForkKB(t, "kb-fork", forkProfileText)
	fh := makeTestFileHeader(t, "file", "a.pdf", []byte("%PDF-1.4"))
	got, errs := svc.UploadLocalDocuments(ctx, fork, []*multipart.FileHeader{fh}, "", map[string]interface{}{"table_column_mode": "assist"})
	if len(errs) != 0 || len(got) != 1 {
		t.Fatalf("upload = %v, %v", got, errs)
	}
	wantLocal := `{"layout_recognize":"Docling","table_column_mode":"assist","w":2.0}`
	docID := got[0]["id"].(string)
	if text, ok := forkRowText(t, docID); !ok || text != wantLocal {
		t.Fatalf("local upload row = %q (present %v), want %s", text, ok, wantLocal)
	}
	if s := jsonText(t, got[0]["parser_config"]); s != wantLocal {
		t.Fatalf("local upload response parser_config = %s, want the snapshot %s", s, wantLocal)
	}
	var stored entity.Document
	if err := db.Where("id = ?", docID).First(&stored).Error; err != nil {
		t.Fatal(err)
	}
	if stored.ParserConfig["upstream"] != "column" || stored.ParserConfig["layout_recognize"] != nil {
		t.Fatalf("upstream document.parser_config = %v, want the upstream config", stored.ParserConfig)
	}

	empty, code, err := svc.UploadEmptyDocument(ctx, fork, "draft.md")
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("empty upload = %d, %v", code, err)
	}
	if text, ok := forkRowText(t, empty["id"].(string)); !ok || text != forkProfileText {
		t.Fatalf("empty upload row = %q (present %v), want the dataset config %s", text, ok, forkProfileText)
	}
	if s := jsonText(t, empty["parser_config"]); s != forkProfileText {
		t.Fatalf("empty upload response parser_config = %s", s)
	}
	assertKBDocNum(t, fork.ID, 2)

	plain := insertForkKB(t, "kb-plain", "")
	other, code, err := svc.UploadEmptyDocument(ctx, plain, "draft.md")
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("plain upload = %d, %v", code, err)
	}
	if _, ok := forkRowText(t, other["id"].(string)); ok {
		t.Fatal("a dataset without a fork profile got a fork document row")
	}
	if s := jsonText(t, other["parser_config"]); s != `{"upstream":"column"}` {
		t.Fatalf("plain upload response parser_config = %s, want the upstream column", s)
	}
}

// TestInsertDocumentWritesNoDocumentWithoutItsSnapshot pins that a document
// row and its fork row commit together: when the snapshot cannot be written,
// neither the document nor the counter bump remains.
func TestInsertDocumentWritesNoDocumentWithoutItsSnapshot(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	kb := insertForkKB(t, "kb-fork", forkProfileText)
	if err := db.Migrator().DropTable(&entity.ForkDocumentConfig{}); err != nil {
		t.Fatal(err)
	}
	svc := testDocumentService(t)
	doc := &entity.Document{ID: "doc-1", KbID: kb.ID, ParserID: "naive", ParserConfig: entity.JSONMap{}, Type: "pdf",
		CreatedBy: "u", Suffix: "pdf"}
	if _, err := svc.InsertDocument(t.Context(), doc, nil); err == nil {
		t.Fatal("InsertDocument succeeded without writing the fork row")
	}
	var n int64
	if err := db.Model(&entity.Document{}).Where("id = ?", "doc-1").Count(&n).Error; err != nil {
		t.Fatal(err)
	}
	if n != 0 {
		t.Fatal("the document row survived a failed snapshot")
	}
	assertKBDocNum(t, kb.ID, 0)
}

// TestForkDocumentConfigsForResponses pins the response projection's source:
// a fork dataset answers each document's row ({} for a document without one),
// any other dataset is not projected.
func TestForkDocumentConfigsForResponses(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertForkKB(t, "kb-fork", forkProfileText)
	insertForkKB(t, "kb-plain", "")
	if _, err := dao.NewForkProfileDAO().SnapshotDocumentConfig(t.Context(), db, "doc-1", "kb-fork", nil); err != nil {
		t.Fatal(err)
	}
	svc := testDocumentService(t)
	configs, fork, err := svc.ForkDocumentConfigs(t.Context(), "kb-fork", []string{"doc-1", "doc-none"})
	if err != nil || !fork {
		t.Fatalf("fork dataset = %v, %v", fork, err)
	}
	if s := jsonText(t, configs["doc-1"]); s != forkProfileText {
		t.Fatalf("doc-1 = %s", s)
	}
	if c, ok := configs["doc-none"]; !ok || len(c) != 0 {
		t.Fatalf("document without a row = %#v (present %v), want {}", c, ok)
	}
	if configs, fork, err := svc.ForkDocumentConfigs(t.Context(), "kb-plain", []string{"doc-x"}); err != nil || fork || configs != nil {
		t.Fatalf("plain dataset = %v, %v, %v; want not projected", configs, fork, err)
	}
}

// TestInsertAndDeleteDocumentFollowTheL18LockOrder pins rebase invariant
// L18's lock order on the document writers (review_f_d finding 1): an insert
// locks the new document row, the knowledgebase row (doc_num), the profile
// row and the new fork row; a delete locks the document row, the
// knowledgebase row (counters) and then the document's fork row, so it
// cannot hold a fork row a dataset delete waits for while it waits for the
// knowledgebase row the dataset delete holds.
func TestInsertAndDeleteDocumentFollowTheL18LockOrder(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	kb := insertForkKB(t, "kb-fork", forkProfileText)
	svc := testDocumentService(t)
	locks := locktest.Record(t, db)
	doc := &entity.Document{ID: "doc-1", KbID: kb.ID, ParserID: "naive", ParserConfig: entity.JSONMap{}, Type: "pdf",
		CreatedBy: "u", Suffix: "pdf"}
	if _, err := svc.InsertDocument(t.Context(), doc, nil); err != nil {
		t.Fatal(err)
	}
	locks.AssertSequence(t, "document", "knowledgebase", "fork_dataset_profile", "fork_document_config")

	locks.Reset()
	if _, err := svc.deleteDocRecordWithCounters(t.Context(), doc, kb.ID, false, nil); err != nil {
		t.Fatal(err)
	}
	locks.AssertSequence(t, "document", "knowledgebase", "fork_document_config")
	if _, ok := forkRowText(t, "doc-1"); ok {
		t.Fatal("the document's fork row survived its delete")
	}
}

// TestLinkAndSyncInsertsWriteTheForkSnapshot pins review_f_d finding 7 on the
// file-manager link (convertFiles, file2document_api.py:80) and the connector
// sync (connector_service.py:571): both store the dataset's fork config
// unchanged as the new document's row. The web upload reaches the same
// InsertDocument call but fetches its URL through the SSRF-safe client, which
// a unit test cannot serve.
func TestLinkAndSyncInsertsWriteTheForkSnapshot(t *testing.T) {
	t.Run("file-manager link", func(t *testing.T) {
		db := setupServiceTestDB(t)
		pushServiceDB(t, db)
		kb := insertForkKB(t, "kb-fork", forkProfileText)
		location := "a.pdf"
		if err := db.Create(&entity.File{ID: "file-1", ParentID: "root", TenantID: "tenant-1", CreatedBy: "u",
			Name: "a.pdf", Type: "pdf", Location: &location, Size: 8}).Error; err != nil {
			t.Fatal(err)
		}
		svc := NewFile2DocumentService()
		svc.documentSvc = testDocumentService(t)
		if err := svc.convertFiles(documentTestContextFor(t.Context(), "u"), []string{"file-1"}, []string{kb.ID}, "add"); err != nil {
			t.Fatal(err)
		}
		var docIDs []string
		if err := db.Model(&entity.Document{}).Where("kb_id = ?", kb.ID).Pluck("id", &docIDs).Error; err != nil || len(docIDs) != 1 {
			t.Fatalf("linked documents = %v, %v; want one", docIDs, err)
		}
		if text, ok := forkRowText(t, docIDs[0]); !ok || text != forkProfileText {
			t.Fatalf("linked document row = %q (present %v), want the dataset config %s", text, ok, forkProfileText)
		}
	})
	t.Run("connector sync", func(t *testing.T) {
		f := newSyncFixture(t)
		f.forkDataset("kb-1")
		if _, err := f.upsert(f.input("kb-1", "doc-1", syncBlob0, "", false)); err != nil {
			t.Fatal(err)
		}
		if text, ok := forkRowText(t, "doc-1"); !ok || text != `{"layout_recognize":"DeepDOC"}` {
			t.Fatalf("synced document row = %q (present %v), want the dataset config", text, ok)
		}
	})
}
