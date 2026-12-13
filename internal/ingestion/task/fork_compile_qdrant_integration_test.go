//go:build integration

package task

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"net/url"
	"os"
	"regexp"
	"slices"
	"testing"
	"time"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/engine"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
)

// RC-650 X4 on the lab's qdrant-go: loadForkSourceChunks through the router
// the engine package builds, over a fork-profile dataset whose rows sit in the
// tenant text collection ragflow_u7it<run>. The bounded engine refuses every
// write, so the rows are planted with raw HTTP. The endpoint and run id come
// from the runner (U7IT_QDRANT_URL, U7IT_RUN); the endpoint must be a private
// container address (never localhost:6333, which is production's Qdrant).

var x4QdrantRun = regexp.MustCompile(`^[a-z0-9]{8,24}$`)

func TestRC650X4P1_ForkSourcesOnTheBoundedEngine(t *testing.T) {
	endpoint, run := os.Getenv("U7IT_QDRANT_URL"), os.Getenv("U7IT_RUN")
	if endpoint == "" && run == "" {
		t.Skip("U7IT_QDRANT_URL and U7IT_RUN are unset (the lab qdrant-go runner sets them)")
	}
	if !x4QdrantRun.MatchString(run) {
		t.Fatalf("refusing run id %q", run)
	}
	if _, err := url.Parse(endpoint); err != nil {
		t.Fatalf("endpoint %q: %v", endpoint, err)
	}
	const kb, docID = "x4kb", "x4doc"
	tenant := "u7it" + run
	collection := "ragflow_" + tenant

	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	sqlDB.SetMaxOpenConns(1)
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	valid := string(entity.StatusValid)
	for _, row := range []any{
		&entity.Knowledgebase{ID: kb, TenantID: tenant, Name: kb, EmbdID: "embed@x", Permission: string(entity.TenantPermissionMe),
			CreatedBy: tenant, ParserID: string(entity.ParserTypeNaive), ParserConfig: entity.JSONMap{}, Status: &valid},
		&entity.ForkDatasetProfile{KbID: kb, Profile: "fork", ParserConfig: entity.JSONMap{}},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	t.Cleanup(forkmode.Set(true))
	eng, err := engine.NewQdrantEngineForIntegration(endpoint, func() *gorm.DB { return db })
	if err != nil {
		t.Fatal(err)
	}

	httpClient := &http.Client{Timeout: 30 * time.Second}
	raw := func(method, path string, body any) int {
		t.Helper()
		var data []byte
		if body != nil {
			data, _ = json.Marshal(body)
		}
		req, err := http.NewRequestWithContext(context.Background(), method, endpoint+path, bytes.NewReader(data))
		if err != nil {
			t.Fatal(err)
		}
		req.Header.Set("Content-Type", "application/json")
		resp, err := httpClient.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		resp.Body.Close()
		return resp.StatusCode
	}
	if code := raw(http.MethodGet, "/collections/"+collection, nil); code != http.StatusNotFound {
		t.Fatalf("collection %s answers %d before the test, want 404; nothing created", collection, code)
	}
	t.Cleanup(func() {
		if code := raw(http.MethodDelete, "/collections/"+collection, nil); code/100 != 2 && code != http.StatusNotFound {
			t.Errorf("drop %s = %d", collection, code)
		}
	})
	if code := raw(http.MethodPut, "/collections/"+collection, map[string]any{"vectors": map[string]any{"dense": map[string]any{"size": 2, "distance": "Cosine"}}}); code/100 != 2 {
		t.Fatalf("create %s = %d", collection, code)
	}
	// Point ids are listed against their chunk order on purpose.
	var points []any
	for _, p := range []map[string]any{
		{"id": "x4_a", "doc_id": docID, "chunk_order_int": 3, "page_num_int": []int{1}, "top_int": []int{1}},
		{"id": "x4_b", "doc_id": docID, "chunk_order_int": 1, "page_num_int": []int{1}},
		{"id": "x4_c", "doc_id": docID, "chunk_order_int": 2, "page_num_int": []int{1, 2}},
		{"id": "x4_d", "doc_id": docID, "chunk_order_int": 2, "page_num_int": []int{1, 1, 3}},
		{"id": "x4_e", "doc_id": docID},
		{"id": "x4_f", "doc_id": docID, "chunk_order_int": 9, "available_int": 0},
		{"id": "x4_g", "doc_id": docID, "chunk_order_int": 4},
		{"id": "x4_h", "doc_id": docID, "chunk_order_int": 5, "compile_kwd": "tree"},
		{"id": "x4_i", "doc_id": docID, "chunk_order_int": 6, "compile_kwd": ""},
		{"id": "x4_j", "doc_id": docID, "chunk_order_int": 7, "artifact_group_kind": "x"},
		{"id": "x4_k", "doc_id": docID, "chunk_order_int": 8, "toc_kwd": "toc", "available_int": 0},
		{"id": "x4_other", "doc_id": "x4doc2", "chunk_order_int": 0},
	} {
		id, err := qdrant.StorageID(p["id"])
		if err != nil {
			t.Fatal(err)
		}
		p["kb_id"] = kb
		p["content_with_weight"] = "row " + p["id"].(string)
		if _, ok := p["available_int"]; !ok && p["id"] != "x4_g" {
			p["available_int"] = 1
		}
		points = append(points, map[string]any{"id": id, "vector": map[string]any{"dense": []float64{1, 0}}, "payload": p})
	}
	if code := raw(http.MethodPut, "/collections/"+collection+"/points?wait=true", map[string]any{"points": points}); code/100 != 2 {
		t.Fatalf("seed points = %d", code)
	}

	defer func(n int) { forkSourcePageSize = n }(forkSourcePageSize)
	forkSourcePageSize = 2
	rows, err := loadForkSourceChunks(context.Background(), eng, tenant, kb, docID)
	if err != nil {
		t.Fatal(err)
	}
	if got, want := x4Ids(rows), []string{"x4_b", "x4_d", "x4_c", "x4_a", "x4_g", "x4_e"}; !slices.Equal(got, want) {
		t.Fatalf("ids = %v, want %v", got, want)
	}
	for _, r := range rows {
		if r["text"] != "row "+r["id"].(string) {
			t.Fatalf("row %v lacks text", r)
		}
	}

	// Without the profile row the dataset is upstream kind: the read reaches
	// the upstream store, which holds nothing, so the cell above proves the
	// router sent the fork read to the bounded engine.
	if err := db.Where("kb_id = ?", kb).Delete(&entity.ForkDatasetProfile{}).Error; err != nil {
		t.Fatal(err)
	}
	rows, err = loadForkSourceChunks(context.Background(), eng, tenant, kb, docID)
	if err != nil || len(rows) != 0 {
		t.Fatalf("upstream-kind read = %v, %v; want empty and no error", rows, err)
	}
}
