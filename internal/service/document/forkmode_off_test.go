package document

import (
	"context"
	"errors"
	"fmt"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/service/file"
	"ragflow/internal/storage"
)

// ForkDataset is the per-dataset kind the PATCH, the upload name rule and
// the rename name check read (unit 7 D1): the profile in fork mode; off fork
// mode false without a fork-table statement.
func TestDocumentForkDatasetFollowsTheProfile(t *testing.T) {
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	forkmodetest.On(t)
	svc := &DocumentService{}
	if fork, err := svc.ForkDataset(t.Context(), "kb-1"); err != nil || !fork {
		t.Errorf("fork dataset: %v, %v; want true", fork, err)
	}
	if fork, err := svc.ForkDataset(t.Context(), "kb-up"); err != nil || fork {
		t.Errorf("dataset without a profile: %v, %v; want false", fork, err)
	}
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, f.db)
	if fork, err := svc.ForkDataset(t.Context(), "kb-1"); err != nil || fork {
		t.Errorf("off fork mode: %v, %v; want false", fork, err)
	}
}

// offForkReparse is the re-parse fixture over a dataset holding a fork
// profile (a state the startup check forbids off fork mode), fork mode off
// and the fork-table tripwire armed.
func offForkReparse(t *testing.T) *reparseFixture {
	t.Helper()
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	f.document("doc-1", "kb-1")
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, f.db)
	return f
}

// Off fork mode an ingest with apply_kb and enable_vision_rag (design §2 rows
// 19, 23, 25, 26: the re-parse preparation, the clear's guard, the apply_kb
// and vision-toggle helpers) is upstream's re-parse: no lease, admission or
// purge, one enqueue, no fork-table read.
func TestIngestOffForkModeIsUpstreamsReparse(t *testing.T) {
	f := offForkReparse(t)
	code, err := f.svc.Ingest(documentTestContextFor(t.Context(), "tenant-1"), &IngestDocumentRequest{DocIDs: []string{"doc-1"},
		Run: "1", Delete: true, ApplyKB: true, EnableVisionRAG: []byte("true")})
	if code != common.CodeSuccess || err != nil {
		t.Fatalf("Ingest = %v, %v", code, err)
	}
	if len(f.admitter.calls) != 0 || len(f.purger.docs) != 0 || f.locks.acquired != 0 || len(f.publisher.messages) != 1 {
		t.Fatalf("admissions %d, purges %v, leases %d, enqueued %d; want upstream's re-parse only",
			len(f.admitter.calls), f.purger.docs, f.locks.acquired, len(f.publisher.messages))
	}
}

// Off fork mode the upstream document PATCH (design §2 row 6) is not refused
// for a dataset holding a fork profile and reads no fork table.
func TestUpstreamPatchOffForkModeIsNotRefused(t *testing.T) {
	f := offForkReparse(t)
	code, err := f.patch(&UpdateDatasetDocumentRequest{Name: sptr("renamed.pdf")}, "name")
	if errors.Is(err, dao.ErrForkDocumentPatch) || code != common.CodeSuccess {
		t.Fatalf("PATCH = %v, %v; want upstream's update", code, err)
	}
}

// Off fork mode the dataset parser-config apply (design §2 row 13) takes the
// upstream branch for a dataset holding a fork profile.
func TestApplyDatasetParserConfigOffForkModeIsUpstreams(t *testing.T) {
	db := setupConcurrentServiceTestDB(t)
	pushServiceDB(t, db)
	insertTestKB(t, "kb-1", "tenant-1", 1, 0, 0)
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-1").Updates(map[string]any{
		"parser_id": "general", "parser_config": generalParserConfig(),
	}).Error; err != nil {
		t.Fatal(err)
	}
	insertNamedTestDoc(t, "doc-1", "kb-1", "report.txt", 0, 0)
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
	result, code, err := testDocumentService(t).ApplyDatasetParserConfig(documentTestContext(t.Context()), "kb-1", nil)
	if err != nil || code != common.CodeSuccess || result.UpdatedDocuments != 1 {
		t.Fatalf("apply = %+v, %v, %v", result, code, err)
	}
}

// Off fork mode the document delete paths (design §2 rows 17, 18 and the tx
// site 30) take no run lease (a live one would refuse them) and touch no fork
// table.
func TestDocumentRemovalOffForkModeTakesNoLease(t *testing.T) {
	for name, remove := range map[string]func(*DocumentService, context.Context, string) error{
		"RemoveDocumentKeepFile": (*DocumentService).RemoveDocumentKeepFile,
		"deleteDocumentFull":     (*DocumentService).deleteDocumentFull,
	} {
		t.Run(name, func(t *testing.T) {
			db := setupServiceTestDB(t)
			pushServiceDB(t, db)
			insertTestKB(t, "kb-1", "tenant-1", 1, 0, 0)
			insertTestDoc(t, "doc-1", "kb-1", 0, 0)
			insertTestIngestionTaskWithStatus(t, "task-1", "user-1", "doc-1", "kb-1", common.COMPLETED)
			if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
				t.Fatal(err)
			}
			previous := forkrun.RunLocks
			forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return busyRunLock{}, nil }
			t.Cleanup(func() { forkrun.RunLocks = previous })
			forkmodetest.Off(t)
			forkmodetest.ForbidForkTables(t, db)
			svc := testDocumentService(t)
			if err := remove(svc, t.Context(), "doc-1"); err != nil {
				t.Fatalf("remove = %v; want upstream's removal", err)
			}
			if doc, err := svc.documentDAO.GetByID(t.Context(), db, "doc-1"); err == nil && doc != nil {
				t.Fatal("the document was kept")
			}
		})
	}
}

// Off fork mode an inserted document (design §2 row 29) gets no fork config
// snapshot, also with an override, and its insert reads no fork table.
func TestInsertDocumentOffForkModeWritesNoForkConfig(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertTestKB(t, "kb-1", "tenant-1", 0, 0, 0)
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
	name := "new.pdf"
	doc := &entity.Document{ID: "doc-new", KbID: "kb-1", ParserID: "naive", ParserConfig: entity.JSONMap{}, Type: "pdf",
		Name: &name, Suffix: "pdf", CreatedBy: "tenant-1"}
	config, err := testDocumentService(t).InsertDocument(t.Context(), doc, map[string]any{"ocr_override": map[string]any{}})
	if err != nil || config != nil {
		t.Fatalf("InsertDocument = %v, %v; want no fork config", config, err)
	}
}

// Off fork mode the document responses' fork projection (design §2 row 28)
// answers none without a read.
func TestForkDocumentConfigsOffForkModeReadsNothing(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
	configs, fork, err := testDocumentService(t).ForkDocumentConfigs(t.Context(), "kb-1", []string{"doc-1"})
	if configs != nil || fork || err != nil {
		t.Fatalf("ForkDocumentConfigs = %v, %v, %v; want none", configs, fork, err)
	}
}

// Off fork mode a status toggle (design §2 row 38) never reaches the vision
// store, for a dataset holding a fork profile.
func TestDocumentStatusToggleOffForkModeSkipsVision(t *testing.T) {
	seedVisionStatusDoc(t, true)
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, dao.DB)
	rec := &visionRecorder{}
	svc := testDocumentService(t)
	svc.docEngine = newVisionStatusEngine(t, rec)
	if _, code, err := svc.BatchUpdateDocumentStatus(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", "0", []string{"doc-1"}); err != nil || code != common.CodeSuccess {
		t.Fatalf("toggle = %v, %v", code, err)
	}
	if len(rec.writes) != 0 {
		t.Fatalf("vision writes %d off fork mode", len(rec.writes))
	}
}

// Off fork mode a dataset file linked into another dataset (design §5 gap,
// file2document.go linkDatasetFile) reads no source fork config and writes
// no fork row: the copy is upstream's.
func TestLinkDatasetFileOffForkModeReadsNoForkConfig(t *testing.T) {
	f := newLinkFixture(t, "kb-a", "kb-b")
	f.source()
	f.sourceConfig(`{"ocr_override":` + linkOCRA + `}`)
	f.forkTarget("kb-b", `{"layout_recognize":"Docling"}`)
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, f.db)
	f.link("add", "src-file", "kb-b")
	f.copied("kb-b")
}

// Off fork mode file and folder delete (design §2 row 22, both
// GuardDocumentsByID callers; skill spaces delete through the same
// DeleteFiles) take no lease and purge nothing for a document of a dataset
// holding a fork profile: busy run leases would refuse them.
func TestFileAndFolderDeleteOffForkModeTakeNoLease(t *testing.T) {
	for _, viaFolder := range []bool{false, true} {
		t.Run(fmt.Sprintf("folder=%v", viaFolder), func(t *testing.T) {
			db := setupServiceTestDB(t)
			pushServiceDB(t, db)
			ctx := documentTestContextFor(t.Context(), "tenant-1")
			ensureTestTenantOwner(t, "tenant-1", "tenant-1")
			insertTestKB(t, "kb-1", "tenant-1", 1, 30, 10)
			insertTestDoc(t, "doc-1", "kb-1", 30, 10)
			if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
				t.Fatal(err)
			}
			loc := "doc.pdf"
			parent, target := "kb-1", "file-1"
			if viaFolder {
				for _, f := range []*entity.File{
					{ID: "folder-1", ParentID: "root", TenantID: "tenant-1", CreatedBy: "tenant-1", Name: "folder", Type: "folder"},
					{ID: "folder-2", ParentID: "folder-1", TenantID: "tenant-1", CreatedBy: "tenant-1", Name: "nested", Type: "folder"},
				} {
					if err := db.Create(f).Error; err != nil {
						t.Fatal(err)
					}
				}
				parent, target = "folder-2", "folder-1"
			}
			if err := db.Create(&entity.File{ID: "file-1", ParentID: parent, TenantID: "tenant-1", CreatedBy: "tenant-1",
				Name: "test.pdf", Location: &loc, Type: "pdf"}).Error; err != nil {
				t.Fatal(err)
			}
			insertTestFile2Document(t, "f2d-1", "file-1", "doc-1")
			store := newFakeUploadStorage()
			if err := store.Put(ctx, parent, loc, []byte("document")); err != nil {
				t.Fatal(err)
			}
			factory := storage.GetStorageFactory()
			originalStorage := factory.GetStorage()
			factory.SetStorage(store)
			t.Cleanup(func() { factory.SetStorage(originalStorage) })
			purger := &recordingForkPurger{}
			previousLocks, previousPurgers := forkrun.RunLocks, forkrun.Purgers
			forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return busyRunLock{}, nil }
			forkrun.Purgers = func() (forkrun.Purger, error) { return purger, nil }
			t.Cleanup(func() { forkrun.RunLocks, forkrun.Purgers = previousLocks, previousPurgers })
			forkmodetest.Off(t)
			forkmodetest.ForbidForkTables(t, db)

			if err := file.NewFileService(testDocumentService(t)).DeleteFiles(ctx, []string{target}); err != nil {
				t.Fatalf("DeleteFiles: %v", err)
			}
			if _, err := dao.NewDocumentDAO().GetByID(ctx, db, "doc-1"); err == nil {
				t.Fatal("the document was not removed")
			}
			if len(purger.docs) != 0 {
				t.Fatalf("purged %v off fork mode", purger.docs)
			}
		})
	}
}
