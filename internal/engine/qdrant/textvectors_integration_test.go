//go:build integration

package qdrant

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"testing"
	"time"
)

// TestTextSimilarityVectorDeleteQdrant119 (G5i) runs DeleteTextSimilarityVectors
// against the lab Qdrant in one text collection it creates under a fresh
// conformance prefix and drops again; no other collection is read or written
// beyond the preflight listing. Set QDRANT_CONFORMANCE_ENDPOINT and a fresh
// QDRANT_CONFORMANCE_PREFIX as for TestVisionStoreQdrant119 (CONFORMANCE.md).
func TestTextSimilarityVectorDeleteQdrant119(t *testing.T) {
	endpoint, prefix := os.Getenv("QDRANT_CONFORMANCE_ENDPOINT"), os.Getenv("QDRANT_CONFORMANCE_PREFIX")
	if endpoint == "" && prefix == "" {
		t.Skip("set both QDRANT_CONFORMANCE_ENDPOINT and QDRANT_CONFORMANCE_PREFIX")
	}
	if endpoint != conformanceEndpoint || conformancePrefix.FindStringSubmatch(prefix) == nil {
		t.Fatal("requires exact http://qdrant-go:6333 and a fresh ragflow_conformance_<12-24 lowercase letters/digits> prefix")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
	defer cancel()
	httpClient := &http.Client{Timeout: 15 * time.Second, Transport: &http.Transport{Proxy: nil}}
	httpClient.CheckRedirect = func(*http.Request, []*http.Request) error { return errors.New("redirect refused") }
	preflightQdrant119(t, ctx, httpClient, prefix)
	collection := prefix + "_text"
	raw := func(ctx context.Context, method, path string, body any) (int, json.RawMessage) {
		t.Helper()
		var reader io.Reader
		if body != nil {
			data, err := json.Marshal(body)
			if err != nil {
				t.Fatal(err)
			}
			reader = bytes.NewReader(data)
		}
		req, err := http.NewRequestWithContext(ctx, method, endpoint+path, reader)
		if err != nil {
			t.Fatal(err)
		}
		req.Header.Set("Content-Type", "application/json")
		resp, err := httpClient.Do(req)
		if err != nil {
			t.Fatalf("%s %s: %v", method, path, err)
		}
		defer resp.Body.Close()
		data, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
		var envelope struct {
			Result json.RawMessage `json:"result"`
		}
		_ = json.Unmarshal(data, &envelope)
		return resp.StatusCode, envelope.Result
	}
	sparseParams := map[string]any{"index": map[string]any{"on_disk": true}, "modifier": "idf"}
	status, _ := raw(ctx, http.MethodPut, "/collections/"+collection, map[string]any{
		"vectors":        map[string]any{DenseVector: map[string]any{"size": 4, "distance": "Cosine"}},
		"sparse_vectors": map[string]any{SparseVectorName: sparseParams, TextLexicalVector: sparseParams}, "on_disk_payload": true})
	if status != http.StatusOK {
		t.Fatalf("create %s: HTTP %d; if the server created it anyway, inspect it manually; no cleanup attempted", collection, status)
	}
	// Only the collection this test created may be dropped.
	t.Cleanup(func() {
		cleanupCtx, cleanupCancel := context.WithTimeout(context.Background(), 30*time.Second)
		defer cleanupCancel()
		if status, _ := raw(cleanupCtx, http.MethodDelete, "/collections/"+collection, nil); status != http.StatusOK {
			t.Errorf("cleanup of test-created collection %s: HTTP %d", collection, status)
		}
	})
	const kb, otherKB, docA, docB = "kb-g5i", "kb-g5i-other", "doc-a", "doc-b"
	type row struct{ id, kb, doc string }
	rows := []row{{"a1", kb, docA}, {"a2", kb, docA}, {"b1", kb, docB}, {"x1", otherKB, docA}}
	points := []any{}
	for i, r := range rows {
		id, err := StorageID(r.id)
		if err != nil {
			t.Fatal(err)
		}
		points = append(points, map[string]any{"id": id, "vector": map[string]any{
			DenseVector:       []float64{1, float64(i), 0, 0.5},
			SparseVectorName:  map[string]any{"indices": []int{1, 7}, "values": []float64{1.7, 2.1}},
			TextLexicalVector: map[string]any{"indices": []int{3}, "values": []float64{1.5}},
		}, "payload": map[string]any{"id": r.id, "kb_id": r.kb, "doc_id": r.doc, "content_with_weight": "", "content_ltks": "",
			"text_lexical_generation_kwd": "rag_tokenizer-nfkc-blake2b32-logtf-v2"}})
	}
	if status, _ := raw(ctx, http.MethodPut, "/collections/"+collection+"/points?wait=true", map[string]any{"points": points}); status != http.StatusOK {
		t.Fatalf("upsert: HTTP %d", status)
	}
	count := func(filter map[string]any) int {
		t.Helper()
		body := map[string]any{"exact": true}
		if filter != nil {
			body["filter"] = filter
		}
		status, result := raw(ctx, http.MethodPost, "/collections/"+collection+"/points/count", body)
		var counted struct {
			Count int `json:"count"`
		}
		if status != http.StatusOK || json.Unmarshal(result, &counted) != nil {
			t.Fatalf("count: HTTP %d %s", status, result)
		}
		return counted.Count
	}
	client, err := NewClient(endpoint, httpClient)
	if err != nil {
		t.Fatal(err)
	}
	// a1 and a2 in scope; x1 named under a scope it does not belong to: untouched.
	refs := []ScopedID{{ID: "a1", Scope: Scope{kb, docA}}, {ID: "a2", Scope: Scope{kb, docA}}, {ID: "x1", Scope: Scope{kb, docA}}}
	for round := 0; round < 2; round++ { // the second round deletes absent vectors: a no-op
		if n, err := client.DeleteTextSimilarityVectors(ctx, collection, refs); err != nil || n != 3 {
			t.Fatalf("round %d: n=%d err=%v", round, n, err)
		}
		if total := count(nil); total != 4 {
			t.Fatalf("round %d: %d points, want 4", round, total)
		}
		for _, name := range textSimilarityVectors {
			if n := count(map[string]any{"must": []any{map[string]any{"has_vector": name}}}); n != 2 {
				t.Fatalf("round %d: %d points keep %s, want 2 (b1, x1)", round, n, name)
			}
		}
	}
	for _, r := range rows {
		p, err := client.GetPoint(ctx, collection, r.kb, r.doc, r.id, textSimilarityVectors)
		if err != nil {
			t.Fatalf("read %s: %v", r.id, err)
		}
		wantVectors := 3
		if r.id == "a1" || r.id == "a2" {
			wantVectors = 0
		}
		if len(p.Vector) != wantVectors || p.Payload["text_lexical_generation_kwd"] == nil || p.Payload["content_ltks"] != "" {
			t.Fatalf("%s: vectors %v payload %v", r.id, p.Vector, p.Payload)
		}
	}
	if _, err := client.DeleteTextSimilarityVectors(ctx, collection+"_vision", refs); err == nil {
		t.Fatal("a vision collection name was admitted")
	}
}
