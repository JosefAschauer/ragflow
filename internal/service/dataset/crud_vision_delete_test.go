package dataset

import (
	"context"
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

func (e visionDatasetEngine) GetType() string { return "qdrant" }

// DropChunkStore is the upstream store drop of a dataset without a fork
// profile; it never reaches the vision collections.
func (e visionDatasetEngine) DropChunkStore(context.Context, string, string) error { return nil }

// legacyDeleteBody is the body of a points/delete request on the legacy collection.
type deleteCall struct {
	path string
	body map[string]any
}

func deleteDatasetWithVision(t *testing.T, forkProfile bool) (calls []string, deletes []deleteCall) {
	t.Helper()
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, "kb-1", "tenant-1", "Dataset")
	if forkProfile {
		if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
			t.Fatal(err)
		}
		useDatasetVGKeys(t, db, true)
	}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(storage.NewMemoryStorage())
	t.Cleanup(func() { factory.SetStorage(previous) })
	// The legacy collection holds one point of the dataset until it is deleted.
	legacyPoint := true
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls = append(calls, r.Method+" "+r.URL.Path)
		switch {
		case strings.HasSuffix(r.URL.Path, "/exists"):
			_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": map[string]any{"exists": true}})
		case strings.HasSuffix(r.URL.Path, "/points/scroll"):
			points := []any{}
			if legacyPoint && strings.Contains(r.URL.Path, "/ragflow_tenant-1_vision/") {
				points = append(points, map[string]any{"id": "legacy-1", "payload": map[string]any{"kb_id": "kb-1"}})
			}
			_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": map[string]any{"points": points, "next_page_offset": nil}})
		case strings.HasSuffix(r.URL.Path, "/points/delete"):
			var body map[string]any
			_ = json.NewDecoder(r.Body).Decode(&body)
			deletes = append(deletes, deleteCall{path: r.URL.Path, body: body})
			legacyPoint = false
			_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": true})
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
	if err := service.deleteDataset(t.Context(), kb); err != nil {
		t.Fatal(err)
	}
	return calls, deletes
}

// TestDeleteDatasetDropsVisionData pins L27 (review 10): a fork-profile
// dataset's own vision collection is dropped and its legacy points removed by
// a points/delete on the legacy collection filtered by kb_id; the shared legacy
// collection is never dropped. Plain datasets never reach Qdrant. The vision
// images live in the dataset bucket that the delete removes.
func TestDeleteDatasetDropsVisionData(t *testing.T) {
	calls, deletes := deleteDatasetWithVision(t, true)
	var drops int
	for _, call := range calls {
		switch call {
		case "DELETE /collections/ragflow_tenant-1_kb-1_vision":
			drops++
		case "DELETE /collections/ragflow_tenant-1_vision":
			t.Fatalf("the shared legacy collection must never be dropped: %v", calls)
		}
	}
	if drops != 1 {
		t.Fatalf("drops %d; calls %v", drops, calls)
	}
	if len(deletes) != 1 || deletes[0].path != "/collections/ragflow_tenant-1_vision/points/delete" {
		t.Fatalf("deletes %v, want one points/delete on the legacy collection", deletes)
	}
	raw, _ := json.Marshal(deletes[0].body)
	if !strings.Contains(string(raw), `"key":"kb_id"`) || !strings.Contains(string(raw), `"kb-1"`) || !strings.Contains(string(raw), "legacy-1") {
		t.Fatalf("legacy delete body %s, want the kb_id filter and the scrolled point", raw)
	}
}

func TestDeleteDatasetWithoutForkProfileNeverReachesVision(t *testing.T) {
	if plain, _ := deleteDatasetWithVision(t, false); len(plain) != 0 {
		t.Fatalf("a plain dataset reached Qdrant: %v", plain)
	}
}
