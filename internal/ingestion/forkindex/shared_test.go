package forkindex

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"strings"
	"testing"
)

// Rebase invariant L26 (operator decision 2026-11-08): an index call that
// holds the tenant lock shared changes no schema. The ensure PUT is answered
// from the live collection, every other schema step is refused by name.

const sharedTextIndex = `{"field_name":"content_with_weight","field_schema":{"type":"text","tokenizer":"multilingual","lowercase":true,"on_disk":true}}`

// liveInfo is Qdrant's collection info with the text index's params and a
// keyword index on kb_id.
func liveInfo(textParams string) string {
	return `{"result":{"status":"green","payload_schema":{"content_with_weight":{"data_type":"text","params":` + textParams +
		`,"points":3},"kb_id":{"data_type":"keyword","points":3}}},"status":"ok","time":0.001}`
}

func (f *fakeQdrant) methods(method string) []string {
	f.mu.Lock()
	defer f.mu.Unlock()
	var out []string
	for _, r := range f.requests {
		if r.Method == method {
			out = append(out, r.Path)
		}
	}
	return out
}

func TestSharedGatewayAnswersTheEnsureFromTheLiveCollection(t *testing.T) {
	matching := `{"type":"text","tokenizer":"multilingual","lowercase":true,"on_disk":true}`
	indexPath := "/qdrant/collections/" + testCollection + "/index?wait=true"
	for name, c := range map[string]struct {
		shared  bool
		info    string
		status  int
		body    string
		code    int
		refused bool
		puts    int
	}{
		"matching text index":         {shared: true, info: liveInfo(matching), body: sharedTextIndex, code: 200},
		"matching keyword index":      {shared: true, info: liveInfo(matching), body: `{"field_name":"kb_id","field_schema":"keyword"}`, code: 200},
		"text index of another token": {shared: true, info: liveInfo(strings.Replace(matching, "multilingual", "word", 1)), body: sharedTextIndex, code: 403, refused: true},
		"field not indexed":           {shared: true, info: liveInfo(matching), body: `{"field_name":"doc_id","field_schema":"keyword"}`, code: 403, refused: true},
		"qdrant down":                 {shared: true, status: 500, body: sharedTextIndex, code: 502},
		"exclusive forwards":          {info: liveInfo(matching), body: sharedTextIndex, code: 200, puts: 1},
	} {
		t.Run(name, func(t *testing.T) {
			h := newHarness(t, true)
			h.gateway.Shared = c.shared
			h.qdrant.info, h.qdrant.status = c.info, c.status
			if code := h.do(t, http.MethodPut, indexPath, c.body); code != c.code {
				t.Fatalf("ensure PUT = %d, want %d", code, c.code)
			}
			if puts := h.qdrant.methods(http.MethodPut); len(puts) != c.puts {
				t.Fatalf("PUTs reaching Qdrant = %v, want %d", puts, c.puts)
			}
			refusal := h.gateway.SharedRefusal()
			if c.refused != errors.Is(refusal, ErrSharedSchemaMutation) || c.refused != errors.Is(h.gateway.Refusal(), ErrSharedSchemaMutation) {
				t.Fatalf("shared refusal = %v, first refusal = %v; want refused %v", refusal, h.gateway.Refusal(), c.refused)
			}
			if c.status != 0 && h.gateway.BackendFailure() == "" {
				t.Fatal("a failed collection read is not kept as a backend failure")
			}
		})
	}
}

func TestSharedGatewayRefusesEverySchemaMutation(t *testing.T) {
	name := StatePrefix + testCollection
	record := fmt.Sprintf(`{"value":%q,"source":"qdrant_text_lexical_migration","data_type":"json"}`,
		fmt.Sprintf(`{"collection":%q,"phase":"complete"}`, testCollection))
	for label, c := range map[string][3]string{
		"create":       {http.MethodPut, "/qdrant/collections/" + testCollection, `{"vectors":{"dense":{"size":2048,"distance":"Cosine"}},"sparse_vectors":{"sparse":{"index":{"on_disk":true},"modifier":"idf"},"text_lexical":{"index":{"on_disk":true},"modifier":"idf"}},"on_disk_payload":true}`},
		"sparse patch": {http.MethodPatch, "/qdrant/collections/" + testCollection, `{"sparse_vectors":{"sparse":{"index":{"on_disk":true},"modifier":"idf"}}}`},
		"vector":       {http.MethodPut, "/qdrant/collections/" + testCollection + "/vectors/text_lexical?wait=true", `{"sparse":{"modifier":"idf"}}`},
		"state insert": {http.MethodPost, "/state/" + name, record},
		"state update": {http.MethodPut, "/state/" + name, record},
		"state delete": {http.MethodDelete, "/state/" + name, ""},
	} {
		t.Run(label, func(t *testing.T) {
			h := newHarness(t, true)
			h.gateway.Shared = true
			if code := h.do(t, c[0], c[1], c[2]); code != http.StatusForbidden {
				t.Fatalf("%s %s = %d; want the shared-schema refusal", c[0], c[1], code)
			}
			if !errors.Is(h.gateway.SharedRefusal(), ErrSharedSchemaMutation) {
				t.Fatalf("shared refusal = %v", h.gateway.SharedRefusal())
			}
			if len(h.qdrant.requests) != 0 || len(h.state.rows) != 0 {
				t.Fatalf("refused step reached Qdrant %v or the state %v", h.qdrant.requests, h.state.rows)
			}
		})
	}
	// Reads and point writes stay admitted.
	h := newHarness(t, true)
	h.gateway.Shared = true
	if code := h.do(t, http.MethodGet, "/state/"+name, ""); code != 200 {
		t.Fatalf("state read = %d", code)
	}
	if code := h.do(t, http.MethodPut, "/qdrant/collections/"+testCollection+"/points?wait=true", upsertFor(t, "89ec5e71634ee480", "kb1", "doc1", "1")); code != 200 {
		t.Fatalf("upsert = %d", code)
	}
	if h.gateway.SharedRefusal() != nil {
		t.Fatalf("shared refusal = %v after a read and a point write", h.gateway.SharedRefusal())
	}
}

// A vision create under a shared hold is refused before the settings record
// step; a vision upsert still passes the settings check.
func TestSharedGatewayRefusesTheVisionCreateBeforeTheRecord(t *testing.T) {
	raw, _ := os.ReadFile("testdata/vision_qdrant_bodies.json")
	var recorded struct {
		Cases map[string][]struct{ Body json.RawMessage }
	}
	if err := json.Unmarshal(raw, &recorded); err != nil {
		t.Fatal(err)
	}
	page1, _, _, _ := unitHashes("doc1")
	h := newVisionHarness(t, visionAttempt("none"))
	h.gateway.Shared = true
	if code, body := h.request(t, http.MethodPut, "/qdrant/collections/"+visionTestCollection, recorded.Cases["create_none_g0"][0].Body); code != http.StatusForbidden ||
		!strings.Contains(body, "fork_index_shared_schema") {
		t.Fatalf("vision create = %d %s", code, body)
	}
	if len(h.snapshots) != 0 || len(h.qdrant.requests) != 0 {
		t.Fatalf("the refused create reached the settings record %v or Qdrant %v", h.snapshots, h.qdrant.requests)
	}
	h.putImage(t, page1)
	if code, body := h.request(t, http.MethodPut, visionPoints, upsertBody(t, visionPoint(page1, nil))); code != 200 {
		t.Fatalf("vision upsert = %d %s", code, body)
	}
	if len(h.snapshots) != 1 {
		t.Fatalf("settings checks = %d; want the upsert's", len(h.snapshots))
	}
}
