//go:build integration

package document

import (
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/service"
)

// The IT cells of RC-68 R1 (lazy WebDAV documents). They run the real DocumentService sink on MySQL
// (FORKQUERY_TEST_MYSQL_DSN, a throwaway database): the real DAOs and sync_document.go, an in-memory object
// store and a recording task publisher. The parse start uses the admission and publisher wiring of
// newReparseFixture (newSyncFixture), with its database swapped for the MySQL one; the dataset is the fork
// dataset that wiring admits. Run 1 stores the document the way the eager WebDAV connector did: Blob plus
// Fingerprint = contentFingerprint(blob). Run 2 is what the runner now passes for the same file: the fetched
// blob and an empty Fingerprint.

const (
	rc68Blob = "rc68 golden fingerprint bytes"
	// rc68EagerFingerprint is the xxh3-128 hex of rc68Blob. TestRC68FP_ContentFingerprintGolden in the
	// connector package asserts that contentFingerprint produces this same literal.
	rc68EagerFingerprint = "2b38d6a6a608a53332157607e60a5cdf"
)

type rc68State struct {
	objects, messages, tasks int
	location, hash, name     string
}

func (f *syncFixture) rc68State(docID string) rc68State {
	f.t.Helper()
	var tasks int64
	if err := f.db.Model(&entity.IngestionTask{}).Where("document_id = ?", docID).Count(&tasks).Error; err != nil {
		f.t.Fatal(err)
	}
	row := f.row(docID)
	return rc68State{objects: len(f.store.objects), messages: len(f.publisher.messages), tasks: int(tasks),
		location: stringValue(row.Location), hash: stringValue(row.ContentHash), name: stringValue(row.Name)}
}

// rc68MySQLFixture is newSyncFixture with every database access on MySQL: dao.DB, the fixture's db and the
// admission store. The unused SQLite database of newReparseFixture stays open and is never read.
func rc68MySQLFixture(t *testing.T) *syncFixture {
	t.Helper()
	f := newSyncFixture(t)
	db := mysqltest.Open(t, "rc68_sync_it", "")
	if err := db.AutoMigrate(&entity.Document{}, &entity.Knowledgebase{}, &entity.ForkDatasetProfile{}, &entity.ForkDocumentConfig{},
		&entity.ForkObjectInventory{}, &entity.PipelineOperationLog{}, &entity.Task{}, &entity.IngestionTask{}, &entity.IngestionTaskLog{},
		&entity.File2Document{}, &entity.FileCommit{}, &entity.FileCommitItem{}, &entity.File{}, &entity.User{}, &entity.Tenant{},
		&entity.UserTenant{}, &entity.TenantModelProvider{}, &entity.TenantModelInstance{}, &entity.TenantModel{}, &entity.UserCanvas{},
		&entity.API4Conversation{}, &entity.WikiDocumentDirty{}); err != nil {
		t.Fatal(err)
	}
	migrateDatasetVersionTableEE(t, db)
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	f.db = db
	f.adm.Store = forkrun.SQLStore{DB: db}
	if err := db.Create(&entity.Tenant{ID: "tenant-1", ParserIDs: "naive"}).Error; err != nil {
		t.Fatal(err)
	}
	ensureTestTenantOwner(t, "tenant-1", "tenant-1")
	if err := db.Model(&entity.UserTenant{}).Where("tenant_id = ? AND role = ?", "tenant-1", "owner").
		Updates(map[string]any{"llm_id": "chat@cloud@OpenAI", "embd_id": "embd-1"}).Error; err != nil {
		t.Fatal(err)
	}
	return f
}

// rc68Stored runs run 1: the eager-shaped document is added, parsed (auto_parse on) and stored under the golden hash.
func rc68Stored(t *testing.T) *syncFixture {
	t.Helper()
	f := rc68MySQLFixture(t)
	f.forkDataset("kb-1")
	result, err := f.upsert(f.input("kb-1", "doc-1", rc68Blob, rc68EagerFingerprint, true))
	if err != nil || result.Action != service.DocumentActionAdded {
		t.Fatalf("run 1: Upsert = %+v, %v; want added", result, err)
	}
	state := f.rc68State("doc-1")
	if state.hash != rc68EagerFingerprint || state.tasks != 1 || state.messages != 1 {
		t.Fatalf("run 1 state = %+v; want hash %s, one task, one publish", state, rc68EagerFingerprint)
	}
	return f
}

// lazyInput is run 2's input: the fetched blob and an empty fingerprint.
func (f *syncFixture) lazyInput(autoParse bool) service.DocumentUpsertInput {
	return f.input("kb-1", "doc-1", rc68Blob, "", autoParse)
}

// IT1: the sink's own hash equals the stored eager fingerprint, so run 2 is skipped without a rewrite.
func TestRC68IT1_LazyRunSkippedBySinkHash(t *testing.T) {
	f := rc68Stored(t)
	before := f.rc68State("doc-1")
	result, err := f.upsert(f.lazyInput(true))
	if err != nil || result.Action != service.DocumentActionSkipped {
		t.Fatalf("run 2: Upsert = %+v, %v; want skipped", result, err)
	}
	if after := f.rc68State("doc-1"); after != before {
		t.Fatalf("run 2 changed state: before %+v, after %+v", before, after)
	}
}

// IT2: an unchanged document with no ingestion task gets its parse started (auto_parse on).
func TestRC68IT2_UnchangedWithoutTaskStartsParse(t *testing.T) {
	f := rc68Stored(t)
	if err := f.db.Where("document_id = ?", "doc-1").Delete(&entity.IngestionTask{}).Error; err != nil {
		t.Fatal(err)
	}
	before := f.rc68State("doc-1")
	result, err := f.upsert(f.lazyInput(true))
	if err != nil || result.Action != service.DocumentActionSkipped {
		t.Fatalf("run 2: Upsert = %+v, %v; want skipped", result, err)
	}
	after := f.rc68State("doc-1")
	if after.tasks != 1 || after.messages != before.messages+1 {
		t.Fatalf("run 2 state = %+v after %+v; want one new task and one publish", after, before)
	}
	if after.hash != before.hash || after.location != before.location {
		t.Fatalf("content was rewritten: before %+v, after %+v", before, after)
	}
}

// IT3: with auto_parse off, an unchanged document without a task is not parsed.
func TestRC68IT3_UnchangedWithoutTaskAutoParseOff(t *testing.T) {
	f := rc68Stored(t)
	if err := f.db.Where("document_id = ?", "doc-1").Delete(&entity.IngestionTask{}).Error; err != nil {
		t.Fatal(err)
	}
	before := f.rc68State("doc-1")
	result, err := f.upsert(f.lazyInput(false))
	if err != nil || result.Action != service.DocumentActionSkipped {
		t.Fatalf("run 2: Upsert = %+v, %v; want skipped", result, err)
	}
	if after := f.rc68State("doc-1"); after.tasks != 0 || after != (rc68State{objects: before.objects, messages: before.messages, tasks: 0, location: before.location, hash: before.hash, name: before.name}) {
		t.Fatalf("run 2 state = %+v after %+v; want no task and no publish", after, before)
	}
}

// IT4: a changed name is re-aligned on the document and its file row; the content is not rewritten.
func TestRC68IT4_RenameRealignsWithoutRewrite(t *testing.T) {
	f := rc68Stored(t)
	before := f.rc68State("doc-1")
	input := f.lazyInput(true)
	input.SourceDocument.SemanticIdentifier = "renamed"
	result, err := f.upsert(input)
	if err != nil || result.Action != service.DocumentActionSkipped {
		t.Fatalf("run 2: Upsert = %+v, %v; want skipped", result, err)
	}
	after := f.rc68State("doc-1")
	if after.name != "renamed.pdf" {
		t.Fatalf("document name = %q, want renamed.pdf", after.name)
	}
	var file entity.File
	mappings, err := f.svc.file2DocumentDAO.GetByDocumentID(t.Context(), f.db, "doc-1")
	if err != nil || len(mappings) != 1 || mappings[0].FileID == nil {
		t.Fatalf("file mapping = %+v, %v", mappings, err)
	}
	if err := f.db.Where("id = ?", *mappings[0].FileID).First(&file).Error; err != nil {
		t.Fatal(err)
	}
	if file.Name != "renamed.pdf" {
		t.Fatalf("file row name = %q, want renamed.pdf", file.Name)
	}
	after.name = before.name
	if after != before {
		t.Fatalf("content state changed: before %+v, after %+v", before, after)
	}
}
