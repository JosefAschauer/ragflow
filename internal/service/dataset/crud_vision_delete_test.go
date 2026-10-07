package dataset

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/storage"
)

type visionDatasetEngine struct {
	engine.DocEngine
	client *qdrant.Client
}

func (e visionDatasetEngine) VisionStore() *qdrant.Client { return e.client }

func deleteDatasetWithVision(t *testing.T, forkProfile bool) (calls []string) {
	t.Helper()
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, "kb-1", "tenant-1", "Dataset")
	if forkProfile {
		if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
			t.Fatal(err)
		}
	}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(storage.NewMemoryStorage())
	t.Cleanup(func() { factory.SetStorage(previous) })
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls = append(calls, r.Method+" "+r.URL.Path)
		switch {
		case strings.HasSuffix(r.URL.Path, "/exists"):
			_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": map[string]any{"exists": true}})
		case strings.HasSuffix(r.URL.Path, "/points/scroll"):
			_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": map[string]any{"points": []any{}, "next_page_offset": nil}})
		default:
			_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": true})
		}
	}))
	t.Cleanup(server.Close)
	client, err := qdrant.NewClient(server.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	service := testDatasetUpdateService(t)
	service.docEngine = visionDatasetEngine{client: client}
	kb, err := dao.NewKnowledgebaseDAO().GetByID(t.Context(), db, "kb-1")
	if err != nil {
		t.Fatal(err)
	}
	if err := service.deleteDataset(t.Context(), "tenant-1", kb); err != nil {
		t.Fatal(err)
	}
	return calls
}

// TestDeleteDatasetDropsVisionData pins L27 (review 10): a fork-profile
// dataset's own vision collection is dropped and its legacy points removed;
// the shared legacy collection is never dropped. Plain datasets never reach
// Qdrant. The vision images live in the dataset bucket that the delete removes.
func TestDeleteDatasetDropsVisionData(t *testing.T) {
	calls := deleteDatasetWithVision(t, true)
	var drops, legacyDeletes int
	for _, call := range calls {
		switch {
		case call == "DELETE /collections/ragflow_tenant-1_kb-1_vision":
			drops++
		case call == "DELETE /collections/ragflow_tenant-1_vision":
			t.Fatalf("the shared legacy collection must never be dropped: %v", calls)
		case call == "POST /collections/ragflow_tenant-1_vision/points/scroll":
			legacyDeletes++
		}
	}
	if drops != 1 || legacyDeletes == 0 {
		t.Fatalf("drops %d, legacy point scans %d; calls %v", drops, legacyDeletes, calls)
	}
}

func TestDeleteDatasetWithoutForkProfileNeverReachesVision(t *testing.T) {
	if plain := deleteDatasetWithVision(t, false); len(plain) != 0 {
		t.Fatalf("a plain dataset reached Qdrant: %v", plain)
	}
}
