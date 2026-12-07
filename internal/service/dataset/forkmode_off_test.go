package dataset

import (
	"errors"
	"net/http"
	"net/http/httptest"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/service"
	"ragflow/internal/storage"
)

// The fork's settings routes follow fork mode alone, not the engine type
// (design D1; the handler and service ForkSettingsMode sites, §2 row 40).
func TestDatasetForkSettingsModeFollowsForkMode(t *testing.T) {
	forkmodetest.On(t)
	if !(&DatasetService{docEngine: fakeChatDocEngine{}}).ForkSettingsMode() {
		t.Error("fork mode on with a non-qdrant engine type: ForkSettingsMode = false")
	}
	forkmodetest.Off(t)
	if (&DatasetService{docEngine: qdrantTypedDocEngine{}}).ForkSettingsMode() {
		t.Error("fork mode off with the qdrant engine type: ForkSettingsMode = true")
	}
}

// Off fork mode the dataset metadata-config routes (design §2 row 7) do not
// refuse a dataset holding a fork profile (a state the startup check forbids
// then) and read no fork table.
func TestMetadataConfigOffForkModeReadsNoProfile(t *testing.T) {
	svc, db := forkUpdateFixture(t, `{"chunk_token_num":128}`, 0)
	svc.tenantDAO = dao.NewTenantDAO()
	if err := db.AutoMigrate(&entity.Tenant{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Where("id = ?", "tenant-1").FirstOrCreate(&entity.Tenant{ID: "tenant-1"}).Error; err != nil {
		t.Fatal(err)
	}
	name := "d.pdf"
	if err := db.Create(&entity.Document{ID: "doc-f", KbID: "kb-f", ParserID: "general", Name: &name, Type: "pdf",
		Suffix: "pdf", CreatedBy: "tenant-1", ParserConfig: entity.JSONMap{}}).Error; err != nil {
		t.Fatal(err)
	}
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
	ctx := withDatasetTestContext(t.Context(), "tenant-1", "tenant-1")
	if _, _, err := svc.UpdateMetadataConfig(ctx, "kb-f", &service.MetadataConfigRequest{}); errors.Is(err, errForkMetadataConfig) {
		t.Errorf("dataset metadata config refused off fork mode: %v", err)
	}
	if _, _, err := svc.UpdateDocumentMetadataConfig(ctx, "kb-f", "doc-f", map[string]any{"metadata": map[string]any{}}); errors.Is(err, errForkMetadataConfig) {
		t.Errorf("document metadata config refused off fork mode: %v", err)
	}
}

// Off fork mode SearchDatasets (design §2 row 9) classifies a dataset holding
// a fork profile as plain without a read: no fork refusal answers.
func TestSearchDatasetsOffForkModeReadsNoProfile(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	valid := string(entity.StatusValid)
	if err := db.Create(&entity.Knowledgebase{ID: "kb-fork", TenantID: "user-1", Name: "fork", EmbdID: "embed@x",
		Permission: string(entity.TenantPermissionMe), CreatedBy: "user-1", ParserID: string(entity.ParserTypeNaive),
		ParserConfig: entity.JSONMap{}, Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-fork", Profile: "fork", ParserConfig: entity.JSONMap{}}).Error; err != nil {
		t.Fatal(err)
	}
	ensureDatasetTestMembership(t, "user-1", "user-1", "owner")
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
	_, err := NewDatasetService().SearchDatasets(withDatasetTestContext(t.Context(), "user-1", "user-1"),
		&service.SearchDatasetsRequest{Question: "q", DatasetIDs: []string{"kb-fork"}})
	if errors.Is(err, dao.ErrForkRetrieval) || errors.Is(err, dao.ErrForkMixedRetrieval) {
		t.Fatalf("SearchDatasets = %v; want the upstream path", err)
	}
}

// Off fork mode GetDataset (design §2 row 27) answers no fork keys and reads
// no fork table.
func TestGetDatasetOffForkModeReadsNoProfile(t *testing.T) {
	db := setupDatasetUpdateTestDB(t)
	pushServiceDB(t, db)
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	forkID := "11111111111141118111111111111111"
	insertDatasetUpdateKB(t, forkID, "tenant-1", "Fork")
	if err := db.Create(&entity.ForkDatasetProfile{KbID: forkID, Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
	result, code, err := testDatasetUpdateService(t).GetDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), forkID)
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("GetDataset = %d, %v", code, err)
	}
	for _, key := range []string{"fork_profile", "fork_parser_config"} {
		if _, has := result[key]; has {
			t.Errorf("GetDataset answers %s off fork mode", key)
		}
	}
}

// Off fork mode the dataset delete (design §2 rows 16, 20, 33) takes no
// document lease (a live lease would refuse it), bumps no visual-graph token
// and deletes no fork row: no fork-table statement runs.
func TestDeleteDatasetOffForkModeTouchesNoForkTable(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, "kb-1", "tenant-1", "Dataset")
	if err := db.Exec("INSERT INTO document (id, kb_id, name, parser_id, parser_config, type, created_by, suffix, location) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", "doc-1", "kb-1", "Document", "naive", "{}", "pdf", "tenant-1", "pdf", "tracked").Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	store := storage.NewMemoryStorage()
	if err := store.Put(t.Context(), "kb-1", "tracked", []byte("content")); err != nil {
		t.Fatal(err)
	}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(store)
	t.Cleanup(func() { factory.SetStorage(previous) })
	previousLocks := forkrun.RunLocks
	forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return busyRunLock{}, nil }
	t.Cleanup(func() { forkrun.RunLocks = previousLocks })
	keys := useDatasetVGKeys(t, db, true)
	kb, err := dao.NewKnowledgebaseDAO().GetByID(t.Context(), db, "kb-1")
	if err != nil {
		t.Fatal(err)
	}
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
	if _, err := testDatasetUpdateService(t).deleteDataset(t.Context(), kb); err != nil {
		t.Fatalf("deleteDataset = %v; want the upstream delete", err)
	}
	var count int64
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-1").Count(&count).Error; err != nil || count != 0 {
		t.Fatalf("dataset row = %d, %v; want deleted", count, err)
	}
	if keys.raised != 0 || len(keys.fences) != 0 {
		t.Fatalf("bump-pending raised %d, fences %v off fork mode", keys.raised, keys.fences)
	}
}

// Off fork mode the dataset delete never reaches the vision store (design §2
// row 39; forkrun.DeleteDatasetLegacyVision and, after the commit,
// forkrun.DropDatasetVisionCollections through engineVision): no legacy
// points delete, no listing, no drop (P-RC267 U6 E21).
func TestDeleteDatasetOffForkModeNeverReachesVision(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, "kb-1", "tenant-1", "Dataset")
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(storage.NewMemoryStorage())
	t.Cleanup(func() { factory.SetStorage(previous) })
	var calls []string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls = append(calls, r.Method+" "+r.URL.Path)
		w.WriteHeader(http.StatusInternalServerError)
	}))
	t.Cleanup(server.Close)
	client, err := qdrant.NewClient(server.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	svc := testDatasetUpdateService(t)
	svc.docEngine = visionDatasetEngine{client: client}
	kb, err := dao.NewKnowledgebaseDAO().GetByID(t.Context(), db, "kb-1")
	if err != nil {
		t.Fatal(err)
	}
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
	if messages, err := svc.deleteDataset(t.Context(), kb); err != nil || len(messages) != 0 {
		t.Fatalf("deleteDataset = %v, %v", messages, err)
	}
	if len(calls) != 0 {
		t.Fatalf("the vision store was reached off fork mode: %v", calls)
	}
}

// The settings route's vision-store probe (design D1) answers none off fork
// mode and the engine's store in fork mode.
func TestForkVisionStoreProbeFollowsForkMode(t *testing.T) {
	client, err := qdrant.NewClient("http://127.0.0.1:1", nil)
	if err != nil {
		t.Fatal(err)
	}
	docEngine := visionDatasetEngine{client: client}
	forkmodetest.On(t)
	if forkVisionStoreOf(docEngine) == nil {
		t.Error("fork mode on: no vision store")
	}
	forkmodetest.Off(t)
	if store := forkVisionStoreOf(docEngine); store != nil {
		t.Errorf("fork mode off: vision store %v", store)
	}
}
