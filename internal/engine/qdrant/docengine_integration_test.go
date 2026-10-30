//go:build integration

package qdrant

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"strings"
	"testing"
	"time"

	"ragflow/internal/engine/types"
)

// TestDocEngineQdrantLive runs the DocEngine's native methods against a real
// Qdrant (the isolated lab instance) in throwaway collections that the test
// removes again. Set QDRANT_CONFORMANCE_ENDPOINT (the lab instance) and a
// QDRANT_CONFORMANCE_PREFIX matching conformancePrefix.
func TestDocEngineQdrantLive(t *testing.T) {
	endpoint, prefix := os.Getenv("QDRANT_CONFORMANCE_ENDPOINT"), os.Getenv("QDRANT_CONFORMANCE_PREFIX")
	if endpoint == "" && prefix == "" {
		t.Skip("QDRANT_CONFORMANCE_ENDPOINT and QDRANT_CONFORMANCE_PREFIX are unset")
	}
	// The same guard as the VisionStore conformance run: only the isolated lab
	// instance and a throwaway conformance prefix, since setup deletes collections.
	if endpoint != conformanceEndpoint || conformancePrefix.FindStringSubmatch(prefix) == nil {
		t.Fatalf("refusing endpoint %q / prefix %q: want %s and %s", endpoint, prefix, conformanceEndpoint, conformancePrefix)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
	defer cancel()
	httpClient := &http.Client{Timeout: 30 * time.Second}
	client, err := NewClient(endpoint, httpClient)
	if err != nil {
		t.Fatal(err)
	}
	e := NewDocEngine(client, func(context.Context, string) error { return nil })
	text := prefix + "_text"
	tenant := prefix + "tenant"
	raw := func(method, path string, body any) {
		t.Helper()
		var reader *bytes.Reader
		if body != nil {
			data, _ := json.Marshal(body)
			reader = bytes.NewReader(data)
		} else {
			reader = bytes.NewReader(nil)
		}
		req, _ := http.NewRequestWithContext(context.Background(), method, endpoint+path, reader)
		req.Header.Set("Content-Type", "application/json")
		resp, err := httpClient.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		resp.Body.Close()
		if resp.StatusCode/100 != 2 && !(method == http.MethodDelete && resp.StatusCode == http.StatusNotFound) {
			t.Fatalf("%s %s = %d", method, path, resp.StatusCode)
		}
	}
	cleanup := func() {
		raw(http.MethodDelete, "/collections/"+text, nil)
		_ = e.DropMetadataStore(context.Background(), tenant)
	}
	cleanup()
	t.Cleanup(cleanup)

	if err := e.Ping(ctx); err != nil {
		t.Fatalf("Ping: %v", err)
	}
	if ok, err := e.ChunkStoreExists(ctx, text, "kb1"); err != nil || ok {
		t.Fatalf("ChunkStoreExists before create = %v, %v", ok, err)
	}
	raw(http.MethodPut, "/collections/"+text, map[string]any{"vectors": map[string]any{"dense": map[string]any{"size": 2, "distance": "Cosine"}}})
	type chunk struct{ id, kb, doc string }
	chunks := []chunk{{"c1", "kb1", "d1"}, {"c2", "kb1", "d1"}, {"c3", "kb1", "d2"}, {"c4", "kb2", "d1"}}
	points := []any{}
	for _, c := range chunks {
		id, err := StorageID(c.id)
		if err != nil {
			t.Fatal(err)
		}
		points = append(points, map[string]any{"id": id, "vector": map[string]any{"dense": []float64{1, 0}},
			"payload": map[string]any{"id": c.id, "kb_id": c.kb, "doc_id": c.doc, "available_int": 1, "content_with_weight": "x " + c.id}})
	}
	raw(http.MethodPut, "/collections/"+text+"/points?wait=true", map[string]any{"points": points})
	if ok, err := e.ChunkStoreExists(ctx, text, "kb1"); err != nil || !ok {
		t.Fatalf("ChunkStoreExists = %v, %v", ok, err)
	}

	search := func(doc string) *types.SearchResult {
		t.Helper()
		res, err := e.Search(ctx, &types.SearchRequest{IndexNames: []string{text}, KbIDs: []string{"kb1"},
			Filter: map[string]any{"doc_id": doc}, SelectFields: []string{"id", "available_int", "pagerank_fea"}, Limit: 100})
		if err != nil {
			t.Fatalf("Search(%s): %v", doc, err)
		}
		return res
	}
	if res := search("d1"); res.Total != 2 {
		t.Fatalf("Search d1 in kb1 total = %d, want 2 (kb2 excluded)", res.Total)
	}
	got, err := e.GetChunk(ctx, text, "c1", []string{"kb1"})
	if err != nil || got == nil {
		t.Fatalf("GetChunk = %v, %v", got, err)
	}
	if foreign, err := e.GetChunk(ctx, text, "c4", []string{"kb1"}); err != nil || foreign != nil {
		t.Fatalf("GetChunk across datasets = %v, %v; want nil", foreign, err)
	}

	// Availability toggle by document, then by ids; kb2 must stay untouched.
	if err := e.UpdateChunks(ctx, map[string]any{"doc_id": "d1"}, map[string]any{"available_int": 0}, text, "kb1"); err != nil {
		t.Fatalf("UpdateChunks doc toggle: %v", err)
	}
	for _, c := range search("d1").Chunks {
		if fmt.Sprint(c["available_int"]) != "0" {
			t.Fatalf("after toggle chunk %v available_int = %v", c["id"], c["available_int"])
		}
	}
	if c4, _ := e.GetChunk(ctx, text, "c4", []string{"kb2"}); fmt.Sprint(c4.(map[string]any)["available_int"]) != "1" {
		t.Fatal("toggle crossed into another dataset")
	}
	if err := e.UpdateChunks(ctx, map[string]any{"id": []string{"c1"}}, map[string]any{"available_int": 1}, text, "kb1"); err != nil {
		t.Fatalf("UpdateChunks id toggle: %v", err)
	}
	// F-SET-4 v2 E6: the embedding check's sampler scroll counts a point
	// without available_int as available and skips c2 (0) and kb2's c4.
	c5, _ := StorageID("c5")
	raw(http.MethodPut, "/collections/"+text+"/points?wait=true", map[string]any{"points": []any{map[string]any{"id": c5,
		"vector": map[string]any{"dense": []float64{0, 1}}, "payload": map[string]any{"id": "c5", "kb_id": "kb1", "doc_id": "d2"}}}})
	available, err := e.ScrollAvailableIDs(ctx, text, "kb1")
	if err != nil {
		t.Fatalf("ScrollAvailableIDs: %v", err)
	}
	if got := fmt.Sprint(available); len(available) != 3 || !strings.Contains(got, "c1") || !strings.Contains(got, "c3") || !strings.Contains(got, "c5") {
		t.Fatalf("available ids = %v, want c1, c3 and c5", available)
	}
	if doc, err := e.GetChunk(ctx, text, "c5", []string{"kb1"}); err != nil || fmt.Sprint(doc.(map[string]any)["q_2_vec"]) != "[0 1]" {
		t.Fatalf("GetChunk c5 = %v, %v", doc, err)
	}
	// Pagerank set and remove.
	if err := e.UpdateChunks(ctx, map[string]any{"kb_id": "kb1"}, map[string]any{"pagerank_fea": 7}, text, "kb1"); err != nil {
		t.Fatalf("UpdateChunks pagerank: %v", err)
	}
	if err := e.UpdateChunks(ctx, map[string]any{"exists": "pagerank_fea"}, map[string]any{"remove": "pagerank_fea"}, text, "kb1"); err != nil {
		t.Fatalf("UpdateChunks pagerank remove: %v", err)
	}
	for _, c := range search("d1").Chunks {
		if _, ok := c["pagerank_fea"]; ok {
			t.Fatalf("pagerank_fea survived removal on %v", c["id"])
		}
	}
	if err := e.UpdateChunks(ctx, map[string]any{"id": []string{"c1"}}, map[string]any{"title_tks": "x"}, text, "kb1"); !errors.Is(err, ErrUnsupported) {
		t.Fatalf("rename = %v, want ErrUnsupported", err)
	}

	// Deletes: by id, by document, by dataset; each scoped to kb1.
	if n, err := e.DeleteChunks(ctx, map[string]any{"id": []string{"c1"}, "doc_id": "d1"}, text, "kb1"); err != nil || n != 1 {
		t.Fatalf("DeleteChunks id = %d, %v", n, err)
	}
	if n, err := e.DeleteChunks(ctx, map[string]any{"doc_id": "d1"}, text, "kb1"); err != nil || n != 1 {
		t.Fatalf("DeleteChunks doc = %d, %v", n, err)
	}
	if err := e.DropChunkStore(ctx, text, "kb1"); err != nil {
		t.Fatalf("DropChunkStore kb1: %v", err)
	}
	if res := search("d2"); res.Total != 0 {
		t.Fatalf("kb1 points after drop = %d", res.Total)
	}
	if c4, err := e.GetChunk(ctx, text, "c4", []string{"kb2"}); err != nil || c4 == nil {
		t.Fatalf("dataset drop removed another dataset's point: %v, %v", c4, err)
	}

	// Metadata store: the fork's collection and shapes.
	if err := e.CreateMetadataStore(ctx, tenant); err != nil {
		t.Fatalf("CreateMetadataStore: %v", err)
	}
	if ok, err := e.MetadataStoreExists(ctx, tenant); err != nil || !ok {
		t.Fatalf("MetadataStoreExists = %v, %v", ok, err)
	}
	if _, err := e.InsertMetadata(ctx, []map[string]any{{"id": "d1", "kb_id": "kb1", "meta_fields": map[string]any{"a": "1", "b": "2"}}}, tenant); err != nil {
		t.Fatalf("InsertMetadata: %v", err)
	}
	if err := e.UpdateMetadata(ctx, "d1", "kb1", map[string]any{"a": "3", "b": "2"}, tenant); err != nil {
		t.Fatalf("UpdateMetadata: %v", err)
	}
	if err := e.DeleteMetadataKeys(ctx, "d1", "kb1", []string{"a"}, tenant); err != nil {
		t.Fatalf("DeleteMetadataKeys: %v", err)
	}
	res, err := e.SearchMetadata(ctx, &types.SearchMetadataRequest{TenantID: tenant, Filter: map[string]any{"kb_id": []string{"kb1"}}, Limit: 10})
	if err != nil || res == nil {
		t.Fatalf("SearchMetadata = %v, %v", res, err)
	}
	if res.Total != 1 || len(res.MetadataRecords) != 1 {
		t.Fatalf("SearchMetadata records = %+v", res)
	}
	if meta := fmt.Sprint(res.MetadataRecords[0]["meta_fields"]); meta != "map[b:2]" {
		t.Fatalf("meta_fields after update and key delete = %s, want map[b:2]", meta)
	}
	if n, err := e.DeleteMetadata(ctx, map[string]any{"id": "d1"}, tenant); err != nil || n != 1 {
		t.Fatalf("DeleteMetadata = %d, %v", n, err)
	}
}
