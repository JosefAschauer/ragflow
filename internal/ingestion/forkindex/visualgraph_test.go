package forkindex

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"reflect"
	"regexp"
	"sort"
	"strings"
	"sync"
	"testing"

	"ragflow/internal/engine/qdrant"
)

// vgQdrant is a stand-in Qdrant holding points per collection: exists,
// collection info, retrieve, scroll (everything in the collection), count,
// query/batch, upsert, delete by ids and the schema calls.
type vgQdrant struct {
	mu       sync.Mutex
	points   map[string]map[string]map[string]any // collection -> storage id -> payload
	missing  map[string]bool                      // collections answered as absent
	requests []recordedRequest
	// failRetrieve answers the retrieve with 500.
	failRetrieve bool
}

func newVGQdrant() *vgQdrant {
	return &vgQdrant{points: map[string]map[string]map[string]any{}, missing: map[string]bool{}}
}

var vgQdrantRoute = regexp.MustCompile(`^/collections/([^/]+)(/.*)?$`)

func (f *vgQdrant) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	raw, _ := io.ReadAll(r.Body)
	f.mu.Lock()
	defer f.mu.Unlock()
	f.requests = append(f.requests, recordedRequest{r.Method, r.URL.Path, r.URL.RawQuery, string(raw)})
	w.Header().Set("Content-Type", "application/json")
	reply := func(result any) {
		_ = json.NewEncoder(w).Encode(map[string]any{"result": result, "status": "ok"})
	}
	m := vgQdrantRoute.FindStringSubmatch(r.URL.Path)
	if m == nil {
		reply(map[string]any{"title": "qdrant"})
		return
	}
	collection, rest := m[1], m[2]
	var body map[string]any
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	_ = decoder.Decode(&body)
	stored := f.points[collection]
	if stored == nil {
		stored = map[string]map[string]any{}
		f.points[collection] = stored
	}
	switch {
	case r.Method == http.MethodGet && rest == "/exists":
		reply(map[string]any{"exists": !f.missing[collection]})
	case r.Method == http.MethodGet && rest == "":
		reply(map[string]any{"status": "green"})
	case r.Method == http.MethodPost && rest == "/points":
		if f.failRetrieve {
			w.WriteHeader(http.StatusInternalServerError)
			_, _ = w.Write([]byte(`{"status":{"error":"down"}}`))
			return
		}
		var out []any
		ids, _ := body["ids"].([]any)
		for _, id := range ids {
			if payload, ok := stored[pointKey(id)]; ok {
				out = append(out, map[string]any{"id": pointKey(id), "payload": payload})
			}
		}
		reply(out)
	case r.Method == http.MethodPost && rest == "/points/scroll":
		keys := make([]string, 0, len(stored))
		for key := range stored {
			keys = append(keys, key)
		}
		sort.Strings(keys)
		out := []any{}
		for _, key := range keys {
			out = append(out, map[string]any{"id": key, "payload": stored[key]})
		}
		reply(map[string]any{"points": out, "next_page_offset": nil})
	case r.Method == http.MethodPost && rest == "/points/count":
		reply(map[string]any{"count": len(stored)})
	case r.Method == http.MethodPost && rest == "/points/query/batch":
		reply([]any{})
	case r.Method == http.MethodPut && rest == "/points":
		points, _ := body["points"].([]any)
		for _, item := range points {
			point := item.(map[string]any)
			stored[pointKey(point["id"])] = point["payload"].(map[string]any)
		}
		reply(map[string]any{"status": "completed"})
	case r.Method == http.MethodPost && rest == "/points/delete":
		ids, _ := body["points"].([]any)
		for _, id := range ids {
			delete(stored, pointKey(id))
		}
		reply(map[string]any{"status": "completed"})
	default:
		reply(map[string]any{"status": "acknowledged"})
	}
}

func (f *vgQdrant) put(collection string, payload map[string]any) string {
	f.mu.Lock()
	defer f.mu.Unlock()
	storage, _ := qdrant.StorageID(payload["id"].(string))
	key := pointKey(storage)
	if f.points[collection] == nil {
		f.points[collection] = map[string]map[string]any{}
	}
	f.points[collection][key] = payload
	return key
}

func (f *vgQdrant) count(collection string) int {
	f.mu.Lock()
	defer f.mu.Unlock()
	return len(f.points[collection])
}

// mutations are the forwarded requests that change the store.
func (f *vgQdrant) mutations() []recordedRequest {
	f.mu.Lock()
	defer f.mu.Unlock()
	var out []recordedRequest
	for _, req := range f.requests {
		if req.Method == http.MethodPut || req.Method == http.MethodPatch || strings.HasSuffix(req.Path, "/points/delete") {
			out = append(out, req)
		}
	}
	return out
}

// fakeFence is the coordinator's Fence hook: it refuses with refuse, fails with
// backend, or forwards (and then returns after, if set).
type fakeFence struct {
	mu      sync.Mutex
	refuse  error
	backend error
	after   error
	skip    bool
	calls   int
}

func (f *fakeFence) hook(ctx context.Context, forward func(context.Context) error) error {
	f.mu.Lock()
	f.calls++
	refuse, backend, after, skip := f.refuse, f.backend, f.after, f.skip
	f.mu.Unlock()
	switch {
	case refuse != nil:
		return refuse
	case backend != nil:
		return backend
	case skip:
		return nil
	}
	if err := forward(ctx); err != nil {
		return err
	}
	return after
}

func (f *fakeFence) set(apply func(f *fakeFence)) {
	f.mu.Lock()
	defer f.mu.Unlock()
	apply(f)
}

func (f *fakeFence) count() int {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.calls
}

const (
	vgKB         = "kb1"
	vgText       = testCollection
	vgVisionKB   = testCollection + "_kb1_vision"
	vgVisionLegy = testCollection + "_vision"
)

type vgHarness struct {
	gateway *Gateway
	server  *httptest.Server
	qdrant  *vgQdrant
	fence   *fakeFence
	state   *memState
}

func newVGHarness(t *testing.T, edit func(v *VisualGraphAttempt)) *vgHarness {
	t.Helper()
	h := &vgHarness{qdrant: newVGQdrant(), fence: &fakeFence{}, state: &memState{rows: map[string]StateRow{}}}
	upstream := httptest.NewServer(h.qdrant)
	t.Cleanup(upstream.Close)
	v := &VisualGraphAttempt{KB: vgKB, Token: "tok-1", Documents: []string{"doc1", "doc2"}, Fence: h.fence.hook}
	if edit != nil {
		edit(v)
	}
	g, err := New(Attempt{TenantID: testTenant, Collection: vgText, KBID: vgKB, TaskID: "build1", VisualGraph: v},
		upstream.URL, upstream.Client(), h.state, &memTasks{ids: map[string]*string{}}, nil, nil)
	if err != nil {
		t.Fatal(err)
	}
	h.gateway = g
	h.server = httptest.NewServer(g)
	t.Cleanup(h.server.Close)
	return h
}

func (h *vgHarness) call(t *testing.T, method, path, body string) (int, string) {
	t.Helper()
	var reader io.Reader
	if body != "" {
		reader = strings.NewReader(body)
	}
	req, _ := http.NewRequest(method, h.server.URL+path, reader)
	if body != "" {
		req.Header.Set("Content-Type", "application/json")
	}
	resp, err := h.server.Client().Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	out, _ := io.ReadAll(resp.Body)
	return resp.StatusCode, strings.TrimSpace(string(out))
}

// goldenDocument is testdata/vg_point_fields.json.
type goldenDocument struct {
	Schema   string `json:"schema"`
	Source   string `json:"source"`
	Families map[string]struct {
		Discriminators map[string]any `json:"discriminators"`
		PayloadFields  []string       `json:"payload_fields"`
		VectorNames    []string       `json:"vector_names"`
	} `json:"families"`
}

func readGolden(t *testing.T) goldenDocument {
	t.Helper()
	raw, err := os.ReadFile("testdata/vg_point_fields.json")
	if err != nil {
		t.Fatal(err)
	}
	var doc goldenDocument
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	if err := decoder.Decode(&doc); err != nil {
		t.Fatal(err)
	}
	return doc
}

// goldenPayload builds a row of one golden family as the fork's _make_point
// writes it: the golden field set, its discriminators, this dataset, a
// source document of the dataset.
func goldenPayload(t *testing.T, family string, n int) map[string]any {
	t.Helper()
	golden := readGolden(t).Families[family]
	if golden.PayloadFields == nil {
		t.Fatalf("no golden family %s", family)
	}
	payload := map[string]any{}
	for _, field := range golden.PayloadFields {
		payload[field] = "x"
	}
	for key, value := range golden.Discriminators {
		payload[key] = value
	}
	payload["id"] = fmt.Sprintf("%016x", 0xabc000+n)
	payload["kb_id"] = vgKB
	payload["source_id"] = []any{"doc1"}
	return payload
}

func vgPoint(payload map[string]any) map[string]any {
	storage, _ := qdrant.StorageID(payload["id"].(string))
	return map[string]any{"id": storage, "payload": payload, "vector": map[string]any{
		"dense":        []any{0.5, 0.25},
		"sparse":       map[string]any{"indices": []any{1}, "values": []any{0.5}},
		"text_lexical": map[string]any{"indices": []any{2}, "values": []any{1.0}},
	}}
}

func vgUpsertBody(t *testing.T, points ...map[string]any) string {
	t.Helper()
	list := make([]any, 0, len(points))
	for _, p := range points {
		list = append(list, p)
	}
	raw, err := json.Marshal(map[string]any{"points": list})
	if err != nil {
		t.Fatal(err)
	}
	return string(raw)
}

func deleteBody(ids ...string) string {
	quoted := make([]string, 0, len(ids))
	for _, id := range ids {
		quoted = append(quoted, `"`+id+`"`)
	}
	return `{"points":[` + strings.Join(quoted, ",") + `]}`
}

const vgUpsertPath = "/qdrant/collections/" + vgText + "/points?wait=true"
const vgDeletePath = "/qdrant/collections/" + vgText + "/points/delete?wait=true"

// TestVisualGraphGolden is the Go half of the cross-boundary golden: the
// gateway's family table equals testdata/vg_point_fields.json, which
// vision_sidecar/test_canonical_vg.py captures from the fork. A changed,
// added or removed family in the file fails here until the table follows.
func TestVisualGraphGolden(t *testing.T) {
	doc := readGolden(t)
	if doc.Schema != "vg-point-fields.v1" {
		t.Fatalf("golden schema %q", doc.Schema)
	}
	type family struct {
		Discriminators map[string]any
		PayloadFields  []string
		VectorNames    []string
	}
	want := map[string]family{}
	for name, f := range visualGraphFamilies {
		fields := make([]string, 0, len(f.fields))
		for field := range f.fields {
			fields = append(fields, field)
		}
		sort.Strings(fields)
		vectors := append([]string(nil), vgVectorNames...)
		sort.Strings(vectors)
		want[name] = family{f.discriminators, fields, vectors}
	}
	got := map[string]family{}
	for name, f := range doc.Families {
		vectors := append([]string(nil), f.VectorNames...)
		sort.Strings(vectors)
		got[name] = family{f.Discriminators, f.PayloadFields, vectors}
	}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("golden families differ from the gateway's table:\nfile:  %v\ntable: %v", got, want)
	}
	if len(got) != 9 {
		t.Fatalf("golden has %d families, want 9", len(got))
	}
}

// P15b: the real upsert of every golden family is admitted and forwarded
// through the fence.
func TestVisualGraphUpsertEveryGoldenFamily(t *testing.T) {
	h := newVGHarness(t, nil)
	n := 0
	for family := range readGolden(t).Families {
		n++
		if status, body := h.call(t, http.MethodPut, vgUpsertPath, vgUpsertBody(t, vgPoint(goldenPayload(t, family, n)))); status != http.StatusOK {
			t.Fatalf("%s: status %d %s", family, status, body)
		}
	}
	if h.qdrant.count(vgText) != 9 || h.fence.count() != 9 || !h.gateway.Mutated() || h.gateway.Superseded() {
		t.Fatalf("stored %d fence %d mutated %v superseded %v", h.qdrant.count(vgText), h.fence.count(),
			h.gateway.Mutated(), h.gateway.Superseded())
	}
	if err := h.gateway.Refusal(); err != nil {
		t.Fatal(err)
	}
}

// P15: every upsert refusal, one cell per check; none reaches the fence or Qdrant.
func TestVisualGraphUpsertRefusals(t *testing.T) {
	cases := map[string]func(p map[string]any){
		"doc_id":                func(p map[string]any) { p["doc_id"] = "doc1" },
		"foreign kb_id":         func(p map[string]any) { p["kb_id"] = "kb2" },
		"source outside":        func(p map[string]any) { p["source_id"] = []any{"doc1", "doc9"} },
		"source empty string":   func(p map[string]any) { p["source_id"] = []any{""} },
		"source not a list":     func(p map[string]any) { p["source_id"] = "doc1" },
		"extra field":           func(p map[string]any) { p["docnm_kwd"] = "a.pdf" },
		"swapped field":         func(p map[string]any) { delete(p, "rank_flt"); p["docnm_kwd"] = "a.pdf" },
		"missing field":         func(p map[string]any) { delete(p, "rank_flt") },
		"no marker":             func(p map[string]any) { delete(p, "visual_graph_kwd") },
		"other marker":          func(p map[string]any) { p["visual_graph_kwd"] = "vg2" },
		"available_int 1":       func(p map[string]any) { p["available_int"] = json.Number("1") },
		"no entity_type_kwd":    func(p map[string]any) { delete(p, "entity_type_kwd") },
		"unknown entity type":   func(p map[string]any) { p["entity_type_kwd"] = "person" },
		"no knowledge_graph":    func(p map[string]any) { delete(p, "knowledge_graph_kwd") },
		"relation as entity":    func(p map[string]any) { p["knowledge_graph_kwd"] = "relation" },
		"payload id not string": func(p map[string]any) { p["id"] = json.Number("7") },
	}
	reasons := map[string]string{"doc_id": "carries a doc_id", "no marker": "without the vg1 marker",
		"other marker": "without the vg1 marker", "foreign kb_id": "outside this dataset"}
	for name, edit := range cases {
		t.Run(name, func(t *testing.T) {
			h := newVGHarness(t, nil)
			payload := goldenPayload(t, "entity:figure", 1)
			point := vgPoint(payload)
			edit(payload)
			if status, _ := h.call(t, http.MethodPut, vgUpsertPath, vgUpsertBody(t, point)); status != http.StatusForbidden {
				t.Fatalf("status %d, want 403", status)
			}
			if h.fence.count() != 0 || len(h.qdrant.mutations()) != 0 || h.gateway.Mutated() || h.gateway.Refusal() == nil {
				t.Fatalf("fence %d mutations %d mutated %v refusal %v", h.fence.count(), len(h.qdrant.mutations()),
					h.gateway.Mutated(), h.gateway.Refusal())
			}
			// The refusal names its cause (the coordinator reports it).
			if want := reasons[name]; want != "" && !strings.Contains(h.gateway.Refusal().Error(), want) {
				t.Fatalf("refusal %q does not name %q", h.gateway.Refusal(), want)
			}
		})
	}
	relation := map[string]func(p map[string]any){
		"relation type list differs": func(p map[string]any) { p["important_kwd"] = []any{"adjacent", "x"} },
		"relation type unknown":      func(p map[string]any) { p["important_kwd"] = []any{"cites"} },
		"relation without type":      func(p map[string]any) { p["important_kwd"] = []any{} },
		"relation with entity field": func(p map[string]any) { p["entity_kwd"] = "a" },
	}
	for name, edit := range relation {
		t.Run(name, func(t *testing.T) {
			h := newVGHarness(t, nil)
			payload := goldenPayload(t, "relation:adjacent", 1)
			edit(payload)
			if status, _ := h.call(t, http.MethodPut, vgUpsertPath, vgUpsertBody(t, vgPoint(payload))); status != http.StatusForbidden {
				t.Fatalf("status %d, want 403", status)
			}
			if h.fence.count() != 0 || len(h.qdrant.mutations()) != 0 {
				t.Fatal("refused upsert reached the fence or Qdrant")
			}
		})
	}
	// The point shape: id bound to the payload id, the fork's three vectors.
	shapes := map[string]func(p map[string]any){
		"point id not the payload's": func(p map[string]any) { p["id"] = "00000000-0000-5000-8000-000000000001" },
		"no text_lexical vector":     func(p map[string]any) { delete(p["vector"].(map[string]any), "text_lexical") },
		"no vectors":                 func(p map[string]any) { p["vector"] = map[string]any{} },
		"dense not numbers":          func(p map[string]any) { p["vector"].(map[string]any)["dense"] = []any{"a"} },
		"sparse lengths differ": func(p map[string]any) {
			p["vector"].(map[string]any)["sparse"] = map[string]any{"indices": []any{1}, "values": []any{}}
		},
		"text_lexical lengths differ": func(p map[string]any) {
			p["vector"].(map[string]any)["text_lexical"] = map[string]any{"indices": []any{1}, "values": []any{}}
		},
	}
	for name, edit := range shapes {
		t.Run(name, func(t *testing.T) {
			h := newVGHarness(t, nil)
			point := vgPoint(goldenPayload(t, "entity:text_chunk", 1))
			edit(point)
			if status, _ := h.call(t, http.MethodPut, vgUpsertPath, vgUpsertBody(t, point)); status != http.StatusForbidden {
				t.Fatalf("status %d, want 403", status)
			}
			if h.fence.count() != 0 || len(h.qdrant.mutations()) != 0 {
				t.Fatal("refused upsert reached the fence or Qdrant")
			}
		})
	}
	// One refused point refuses the whole batch.
	t.Run("batch with one bad point", func(t *testing.T) {
		h := newVGHarness(t, nil)
		bad := goldenPayload(t, "entity:figure", 2)
		bad["doc_id"] = "doc1"
		if status, _ := h.call(t, http.MethodPut, vgUpsertPath, vgUpsertBody(t, vgPoint(goldenPayload(t, "entity:figure", 1)), vgPoint(bad))); status != http.StatusForbidden {
			t.Fatalf("status %d", status)
		}
		if h.qdrant.count(vgText) != 0 {
			t.Fatal("a refused batch was written")
		}
	})
}

// P15: every vision-collection write is refused, on the per-KB and the legacy
// collection; a foreign collection is refused for reads too.
func TestVisualGraphRefusesVisionWritesAndForeignCollections(t *testing.T) {
	h := newVGHarness(t, nil)
	point := vgUpsertBody(t, vgPoint(goldenPayload(t, "entity:figure", 1)))
	for _, c := range []struct{ method, path, body string }{
		{http.MethodPut, "/qdrant/collections/" + vgVisionKB + "/points?wait=true", point},
		{http.MethodPut, "/qdrant/collections/" + vgVisionLegy + "/points?wait=true", point},
		{http.MethodPost, "/qdrant/collections/" + vgVisionKB + "/points/delete?wait=true", deleteBody("a")},
		{http.MethodPost, "/qdrant/collections/" + vgVisionLegy + "/points/delete?wait=true", deleteBody("a")},
		{http.MethodPut, "/qdrant/collections/" + vgVisionKB + "/index", `{"field_name":"kb_id","field_schema":"keyword"}`},
		{http.MethodPatch, "/qdrant/collections/" + vgVisionKB, `{"sparse_vectors":{"sparse":{"index":{"on_disk":true},"modifier":"idf"}}}`},
		{http.MethodPut, "/qdrant/collections/" + vgVisionKB, `{}`},
		{http.MethodPost, "/qdrant/collections/ragflow_tenant2/points/scroll", `{}`},
		{http.MethodGet, "/qdrant/collections/ragflow_tenant1_kb2_vision/exists", ""},
		{http.MethodPut, "/qdrant/collections/ragflow_tenant2/points?wait=true", point},
	} {
		if status, body := h.call(t, c.method, c.path, c.body); status != http.StatusForbidden {
			t.Fatalf("%s %s: status %d %s", c.method, c.path, status, body)
		}
	}
	if h.fence.count() != 0 || len(h.qdrant.requests) != 0 || h.gateway.Mutated() {
		t.Fatalf("fence %d qdrant %d", h.fence.count(), len(h.qdrant.requests))
	}
}

// P15b: the reads of the build are forwarded on the text collection, the
// per-KB and the legacy vision collection: exists, collection info, scroll,
// count and query/batch; none passes the fence.
func TestVisualGraphReads(t *testing.T) {
	h := newVGHarness(t, nil)
	h.qdrant.missing[vgVisionLegy] = true
	for _, collection := range []string{vgText, vgVisionKB, vgVisionLegy} {
		base := "/qdrant/collections/" + collection
		for _, c := range []struct{ method, path, body string }{
			{http.MethodGet, base + "/exists", ""},
			{http.MethodGet, base, ""},
			{http.MethodPost, base + "/points/scroll", `{"limit":256,"with_payload":true,"with_vector":false}`},
			{http.MethodPost, base + "/points/count", `{"exact":true}`},
			{http.MethodPost, base + "/points/query/batch", `{"searches":[]}`},
		} {
			if status, body := h.call(t, c.method, c.path, c.body); status != http.StatusOK {
				t.Fatalf("%s %s: %d %s", c.method, c.path, status, body)
			}
		}
	}
	// Exists answers what Qdrant answers: the legacy collection is missing here.
	if _, body := h.call(t, http.MethodGet, "/qdrant/collections/"+vgVisionLegy+"/exists", ""); !strings.Contains(body, `"exists":false`) {
		t.Fatalf("legacy exists: %s", body)
	}
	if _, body := h.call(t, http.MethodGet, "/qdrant/collections/"+vgVisionKB+"/exists", ""); !strings.Contains(body, `"exists":true`) {
		t.Fatalf("per-KB exists: %s", body)
	}
	if h.fence.count() != 0 || h.gateway.Mutated() || h.gateway.Refusal() != nil {
		t.Fatalf("fence %d mutated %v refusal %v", h.fence.count(), h.gateway.Mutated(), h.gateway.Refusal())
	}
	// The retrieve by ids stays an enrichment route.
	if status, _ := h.call(t, http.MethodPost, "/qdrant/collections/"+vgText+"/points", `{"ids":["a"]}`); status != http.StatusForbidden {
		t.Fatalf("retrieve on a visual-graph attempt: %d", status)
	}
}

// query/batch is a visual-graph route only.
func TestQueryBatchRefusedOnIndexAttempt(t *testing.T) {
	h := newHarness(t, true)
	if status := h.do(t, http.MethodPost, "/qdrant/collections/"+testCollection+"/points/query/batch", `{"searches":[]}`); status != http.StatusForbidden {
		t.Fatalf("status %d", status)
	}
	if len(h.qdrant.requests) != 0 {
		t.Fatal("forwarded")
	}
}

// P15b: the fork's real delete (run_visual_graph_for_kb): scroll the dataset's
// vg1 rows, delete them by id, scroll again to verify, then the retriever's
// leftover search (exists, scroll). Populated and empty graph.
func TestVisualGraphForkDelete(t *testing.T) {
	scroll := "/qdrant/collections/" + vgText + "/points/scroll"
	filter := `{"filter":{"must":[{"key":"visual_graph_kwd","match":{"any":["vg1"]}},{"key":"kb_id","match":{"value":"kb1"}}]},"limit":512,"with_payload":true,"with_vector":false}`
	run := func(t *testing.T, h *vgHarness) {
		t.Helper()
		status, body := h.call(t, http.MethodPost, scroll, filter)
		if status != http.StatusOK {
			t.Fatalf("scroll %d", status)
		}
		var parsed struct {
			Result struct {
				Points []struct {
					ID string `json:"id"`
				} `json:"points"`
			} `json:"result"`
		}
		_ = json.Unmarshal([]byte(body), &parsed)
		var ids []string
		for _, p := range parsed.Result.Points {
			ids = append(ids, p.ID)
		}
		if len(ids) > 0 {
			if status, body := h.call(t, http.MethodPost, vgDeletePath, deleteBody(ids...)); status != http.StatusOK {
				t.Fatalf("delete %d %s", status, body)
			}
		}
		if status, _ := h.call(t, http.MethodPost, scroll, filter); status != http.StatusOK {
			t.Fatal("verify scroll")
		}
		if status, _ := h.call(t, http.MethodGet, "/qdrant/collections/"+vgText+"/exists", ""); status != http.StatusOK {
			t.Fatal("retriever exists")
		}
		if status, _ := h.call(t, http.MethodPost, scroll, `{"filter":{},"limit":1}`); status != http.StatusOK {
			t.Fatal("retriever scroll")
		}
	}
	t.Run("populated", func(t *testing.T) {
		h := newVGHarness(t, nil)
		for n, family := range []string{"entity:figure", "relation:adjacent", "entity:text_chunk"} {
			h.qdrant.put(vgText, goldenPayload(t, family, n))
		}
		run(t, h)
		if h.qdrant.count(vgText) != 0 || h.fence.count() != 1 || !h.gateway.Mutated() || h.gateway.Refusal() != nil {
			t.Fatalf("left %d fence %d mutated %v refusal %v", h.qdrant.count(vgText), h.fence.count(), h.gateway.Mutated(), h.gateway.Refusal())
		}
	})
	t.Run("empty", func(t *testing.T) {
		h := newVGHarness(t, nil)
		run(t, h)
		if h.fence.count() != 0 || h.gateway.Mutated() || h.gateway.Refusal() != nil {
			t.Fatalf("fence %d mutated %v", h.fence.count(), h.gateway.Mutated())
		}
	})
}

// P15: a delete id that is not a vg1 row of this dataset, or that is absent,
// refuses the whole batch before the fence; a filter delete is refused; a
// failing read-back is a backend failure.
func TestVisualGraphDeleteRefusals(t *testing.T) {
	cases := map[string]func(h *vgHarness) string{
		"not vg1": func(h *vgHarness) string {
			p := goldenPayload(t, "entity:figure", 2)
			delete(p, "visual_graph_kwd")
			return h.qdrant.put(vgText, p)
		},
		"other marker": func(h *vgHarness) string {
			p := goldenPayload(t, "entity:figure", 2)
			p["visual_graph_kwd"] = "vg2"
			return h.qdrant.put(vgText, p)
		},
		"another kb": func(h *vgHarness) string {
			p := goldenPayload(t, "entity:figure", 2)
			p["kb_id"] = "kb2"
			return h.qdrant.put(vgText, p)
		},
		"a text chunk": func(h *vgHarness) string {
			return h.qdrant.put(vgText, map[string]any{"id": "89ec5e71634ee480", "kb_id": vgKB, "doc_id": "doc1"})
		},
		"absent": func(h *vgHarness) string {
			storage, _ := qdrant.StorageID("ffff000000000000")
			return pointKey(storage)
		},
	}
	for name, foreign := range cases {
		t.Run(name, func(t *testing.T) {
			h := newVGHarness(t, nil)
			own := h.qdrant.put(vgText, goldenPayload(t, "entity:figure", 1))
			bad := foreign(h)
			before := h.qdrant.count(vgText)
			if status, _ := h.call(t, http.MethodPost, vgDeletePath, deleteBody(own, bad)); status != http.StatusForbidden {
				t.Fatalf("status %d, want 403", status)
			}
			if h.qdrant.count(vgText) != before || h.fence.count() != 0 || h.gateway.Mutated() || h.gateway.Refusal() == nil {
				t.Fatalf("count %d/%d fence %d mutated %v", h.qdrant.count(vgText), before, h.fence.count(), h.gateway.Mutated())
			}
		})
	}
	t.Run("filter body", func(t *testing.T) {
		h := newVGHarness(t, nil)
		if status, _ := h.call(t, http.MethodPost, vgDeletePath, `{"filter":{"must":[{"key":"kb_id","match":{"value":"kb1"}}]}}`); status != http.StatusForbidden {
			t.Fatalf("status %d", status)
		}
	})
	t.Run("read-back fails", func(t *testing.T) {
		h := newVGHarness(t, nil)
		own := h.qdrant.put(vgText, goldenPayload(t, "entity:figure", 1))
		h.qdrant.failRetrieve = true
		if status, _ := h.call(t, http.MethodPost, vgDeletePath, deleteBody(own)); status != http.StatusBadGateway {
			t.Fatalf("status %d, want 502", status)
		}
		if h.gateway.BackendFailure() == "" || h.gateway.Refusal() != nil || h.fence.count() != 0 {
			t.Fatalf("backend %q refusal %v", h.gateway.BackendFailure(), h.gateway.Refusal())
		}
	})
}

// P15b: index mode's checked schema routes on the text collection, admitted
// and fenced; a body index mode refuses stays refused.
func TestVisualGraphSchemaRoutes(t *testing.T) {
	h := newVGHarness(t, nil)
	base := "/qdrant/collections/" + vgText
	for _, c := range []struct{ method, path, body string }{
		{http.MethodPatch, base, `{"sparse_vectors":{"sparse":{"index":{"on_disk":true},"modifier":"idf"}}}`},
		{http.MethodPut, base + "/index?wait=true", `{"field_name":"content_with_weight","field_schema":{"type":"text","tokenizer":"multilingual","lowercase":true,"on_disk":true}}`},
		{http.MethodPut, base + "/index?wait=true", `{"field_name":"knowledge_graph_kwd","field_schema":"keyword"}`},
	} {
		if status, body := h.call(t, c.method, c.path, c.body); status != http.StatusOK {
			t.Fatalf("%s %s: %d %s", c.method, c.path, status, body)
		}
	}
	if h.fence.count() != 3 || h.gateway.Mutated() {
		t.Fatalf("fence %d mutated %v: schema calls are fenced and change no graph row", h.fence.count(), h.gateway.Mutated())
	}
	if status, _ := h.call(t, http.MethodPut, base+"/index", `{"field_name":"visual_graph_kwd","field_schema":"integer"}`); status != http.StatusForbidden {
		t.Fatalf("unchecked payload index admitted: %d", status)
	}
	if h.fence.count() != 3 {
		t.Fatal("a refused schema call reached the fence")
	}
	// Collection missing: the fork's insert skips its ensures and its upsert
	// carries no text_lexical vector (include_text_lexical False), which no
	// golden family admits.
	h.qdrant.missing[vgText] = true
	if _, body := h.call(t, http.MethodGet, base+"/exists", ""); !strings.Contains(body, `"exists":false`) {
		t.Fatalf("exists: %s", body)
	}
	point := vgPoint(goldenPayload(t, "entity:figure", 1))
	delete(point["vector"].(map[string]any), "text_lexical")
	if status, _ := h.call(t, http.MethodPut, vgUpsertPath, vgUpsertBody(t, point)); status != http.StatusForbidden {
		t.Fatalf("upsert without text_lexical: %d", status)
	}
}

// The text-lexical migration state the fork's insert and delete read, and the
// routes a visual-graph attempt never serves.
func TestVisualGraphStateAndClosedRoutes(t *testing.T) {
	h := newVGHarness(t, nil)
	h.state.rows[StatePrefix+vgText] = StateRow{Name: StatePrefix + vgText, Value: `{"collection":"` + vgText + `","phase":"complete"}`,
		Source: stateSource, DataType: stateDataType}
	status, body := h.call(t, http.MethodGet, "/state/"+StatePrefix+vgText, "")
	if status != http.StatusOK || !strings.Contains(body, `phase`) {
		t.Fatalf("state: %d %s", status, body)
	}
	if status, _ := h.call(t, http.MethodGet, "/state/"+StatePrefix+"ragflow_tenant2", ""); status != http.StatusForbidden {
		t.Fatalf("foreign state: %d", status)
	}
	// The build never writes the migration state, even its own collection's.
	record := `{"value":"{\"collection\":\"` + vgText + `\",\"phase\":\"started\"}","source":"` + stateSource + `","data_type":"json"}`
	before := h.state.rows[StatePrefix+vgText]
	for _, method := range []string{http.MethodPost, http.MethodPut, http.MethodDelete} {
		if status, body := h.call(t, method, "/state/"+StatePrefix+vgText, record); status != http.StatusForbidden {
			t.Fatalf("state %s: %d %s", method, status, body)
		}
	}
	if h.state.rows[StatePrefix+vgText] != before {
		t.Fatal("a visual-graph attempt changed the migration state")
	}
	for _, c := range []struct{ method, path, body string }{
		{http.MethodPut, "/task/chunk_ids", `{"task_id":"build1","chunk_ids":"x"}`},
		{http.MethodGet, "/task/chunk_ids?task_id=build1", ""},
		{http.MethodGet, "/objects/get?bucket=kb1&key=a", ""},
		{http.MethodPost, "/objects/put?bucket=kb1&key=a", "x"},
		{http.MethodPost, "/objects/delete", `{"bucket":"kb1","key":"a"}`},
		{http.MethodGet, "/objects/exists?bucket=kb1&key=a", ""},
		{http.MethodPost, "/llm_cache", "x"},
		{http.MethodGet, "/document/status", ""},
		{http.MethodGet, "/enrichment/document", ""},
	} {
		if status, _ := h.call(t, c.method, c.path, c.body); status != http.StatusForbidden {
			t.Fatalf("%s %s: %d", c.method, c.path, status)
		}
	}
	if err := h.gateway.Compensate(context.Background()); err == nil {
		t.Fatal("Compensate ran on a visual-graph attempt")
	}
}

// Fence: a supersession refuses without forwarding and marks Superseded, also
// for a bare sentinel; another verdict refuses without marking it; a backend
// failure is 502; a forward that fails counts as a mutation; a failure after
// the forward is 502; a fence that never forwards is 502.
func TestVisualGraphFence(t *testing.T) {
	payload := func(t *testing.T) string { return vgUpsertBody(t, vgPoint(goldenPayload(t, "entity:figure", 1))) }
	cases := []struct {
		name       string
		apply      func(f *fakeFence)
		status     int
		superseded bool
		mutated    bool
		refusal    bool
		backend    bool
	}{
		{"superseded verdict", func(f *fakeFence) { f.refuse = Verdict(fmt.Errorf("token moved: %w", ErrVisualGraphSuperseded)) }, http.StatusForbidden, true, false, true, false},
		{"superseded bare", func(f *fakeFence) { f.refuse = ErrVisualGraphSuperseded }, http.StatusForbidden, true, false, true, false},
		{"bump pending", func(f *fakeFence) { f.refuse = Verdict(errors.New("purge pending")) }, http.StatusForbidden, false, false, true, false},
		{"backend", func(f *fakeFence) { f.backend = errors.New("kvrocks down") }, http.StatusBadGateway, false, false, false, true},
		{"after the forward", func(f *fakeFence) { f.after = errors.New("release failed") }, http.StatusBadGateway, false, true, false, true},
		{"never forwards", func(f *fakeFence) { f.skip = true }, http.StatusBadGateway, false, false, false, true},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			h := newVGHarness(t, nil)
			h.fence.set(c.apply)
			if status, body := h.call(t, http.MethodPut, vgUpsertPath, payload(t)); status != c.status {
				t.Fatalf("status %d %s, want %d", status, body, c.status)
			}
			forwarded := len(h.qdrant.mutations()) != 0
			if h.gateway.Superseded() != c.superseded || h.gateway.Mutated() != c.mutated || forwarded != c.mutated ||
				(h.gateway.Refusal() != nil) != c.refusal || (h.gateway.BackendFailure() != "") != c.backend {
				t.Fatalf("superseded %v mutated %v forwarded %v refusal %v backend %q", h.gateway.Superseded(),
					h.gateway.Mutated(), forwarded, h.gateway.Refusal(), h.gateway.BackendFailure())
			}
			if c.superseded && !errors.Is(h.gateway.Refusal(), ErrVisualGraphSuperseded) {
				t.Fatalf("refusal %v does not carry the sentinel", h.gateway.Refusal())
			}
		})
	}
	t.Run("forward fails", func(t *testing.T) {
		h := newVGHarness(t, nil)
		h.server.Close()
		dead := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {}))
		dead.Close()
		g, err := New(Attempt{TenantID: testTenant, Collection: vgText, KBID: vgKB, TaskID: "build1", VisualGraph: &VisualGraphAttempt{KB: vgKB,
			Token: "t", Documents: []string{"doc1"}, Fence: h.fence.hook}}, dead.URL, http.DefaultClient, h.state, nil, nil, nil)
		if err != nil {
			t.Fatal(err)
		}
		server := httptest.NewServer(g)
		defer server.Close()
		req, _ := http.NewRequest(http.MethodPut, server.URL+vgUpsertPath, strings.NewReader(payload(t)))
		req.Header.Set("Content-Type", "application/json")
		resp, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		resp.Body.Close()
		if resp.StatusCode != http.StatusBadGateway || !g.Mutated() || g.BackendFailure() == "" || g.Superseded() {
			t.Fatalf("status %d mutated %v backend %q refusal %v", resp.StatusCode, g.Mutated(), g.BackendFailure(), g.Refusal())
		}
	})
	t.Run("cancelled attempt", func(t *testing.T) {
		h := newVGHarness(t, nil)
		_ = h.gateway.Stop(context.Background())
		if status, _ := h.call(t, http.MethodPut, vgUpsertPath, payload(t)); status != http.StatusConflict {
			t.Fatalf("status %d", status)
		}
		if h.fence.count() != 0 {
			t.Fatal("a stopped attempt reached the fence")
		}
	})
}

// Every mutation goes through the fence; reads never do.
func TestVisualGraphEveryMutationIsFenced(t *testing.T) {
	h := newVGHarness(t, nil)
	var forwards int
	h.gateway.attempt.VisualGraph.Fence = func(ctx context.Context, forward func(context.Context) error) error {
		forwards++
		return forward(ctx)
	}
	own := h.qdrant.put(vgText, goldenPayload(t, "entity:figure", 1))
	base := "/qdrant/collections/" + vgText
	h.call(t, http.MethodPost, base+"/points/scroll", `{}`)
	h.call(t, http.MethodPut, vgUpsertPath, vgUpsertBody(t, vgPoint(goldenPayload(t, "relation:depicted_in", 2))))
	h.call(t, http.MethodPost, vgDeletePath, deleteBody(own))
	h.call(t, http.MethodPatch, base, `{"sparse_vectors":{"sparse":{"index":{"on_disk":true},"modifier":"idf"}}}`)
	h.call(t, http.MethodPut, base+"/index", `{"field_name":"kb_id","field_schema":"keyword"}`)
	h.call(t, http.MethodPost, base+"/points/count", `{}`)
	if forwards != 4 || len(h.qdrant.mutations()) != 4 {
		t.Fatalf("fenced %d, mutations forwarded %d", forwards, len(h.qdrant.mutations()))
	}
}

// P10 gateway half: a purge between two batches (the fence starts refusing)
// refuses the later batch; the earlier one landed.
func TestVisualGraphPurgeBetweenBatches(t *testing.T) {
	h := newVGHarness(t, nil)
	if status, _ := h.call(t, http.MethodPut, vgUpsertPath, vgUpsertBody(t, vgPoint(goldenPayload(t, "entity:figure", 1)))); status != http.StatusOK {
		t.Fatal("first batch")
	}
	h.fence.set(func(f *fakeFence) { f.refuse = Verdict(ErrVisualGraphSuperseded) })
	if status, _ := h.call(t, http.MethodPut, vgUpsertPath, vgUpsertBody(t, vgPoint(goldenPayload(t, "entity:figure", 2)))); status != http.StatusForbidden {
		t.Fatal("second batch admitted after the purge")
	}
	if h.qdrant.count(vgText) != 1 || len(h.qdrant.mutations()) != 1 || !h.gateway.Superseded() || !h.gateway.Mutated() {
		t.Fatalf("stored %d forwarded %d superseded %v", h.qdrant.count(vgText), len(h.qdrant.mutations()), h.gateway.Superseded())
	}
	// It stays superseded for the fork's retries, refused each time.
	h.fence.set(func(f *fakeFence) { f.refuse = nil })
	if !h.gateway.Superseded() {
		t.Fatal("Superseded is not latched")
	}
}

// D-e: the vg-lease routes, each status and body, as canonical_vg.VGGateway
// reads them (a JSON object on 200 and on 409).
func TestVisualGraphLeaseRoutes(t *testing.T) {
	var reason VisualGraphLeaseRefusal
	var acquireErr, releaseErr error
	alive, owned := true, true
	h := newVGHarness(t, func(v *VisualGraphAttempt) {
		v.Acquire = func(context.Context) (VisualGraphLeaseRefusal, error) { return reason, acquireErr }
		v.Extend = func(context.Context) bool { return alive }
		v.Owned = func(context.Context) bool { return owned }
		v.Release = func(context.Context) error { return releaseErr }
	})
	check := func(method, route string, status int, body string) {
		t.Helper()
		got, text := h.call(t, method, "/vg-lease/"+route, "")
		if got != status {
			t.Fatalf("%s %s: status %d %s, want %d", method, route, got, text, status)
		}
		if body != "" && text != body {
			t.Fatalf("%s %s: body %s, want %s", method, route, text, body)
		}
	}
	check(http.MethodPost, "acquire", http.StatusOK, `{"acquired":true}`)
	reason = VisualGraphLeaseContended
	check(http.MethodPost, "acquire", http.StatusConflict, `{"reason":"contended"}`)
	reason = VisualGraphLeaseSettings
	check(http.MethodPost, "acquire", http.StatusConflict, `{"reason":"settings"}`)
	if h.gateway.Refusal() != nil || h.gateway.BackendFailure() != "" {
		t.Fatal("a lease 409 was recorded as a refusal")
	}
	reason = "other"
	check(http.MethodPost, "acquire", http.StatusBadGateway, "")
	reason, acquireErr = "", errors.New("kvrocks")
	check(http.MethodPost, "acquire", http.StatusBadGateway, "")
	check(http.MethodPost, "extend", http.StatusOK, `{"extended":true}`)
	alive = false
	check(http.MethodPost, "extend", http.StatusConflict, `{"extended":false}`)
	check(http.MethodGet, "owned", http.StatusOK, `{"owned":true}`)
	owned = false
	check(http.MethodGet, "owned", http.StatusOK, `{"owned":false}`)
	check(http.MethodPost, "release", http.StatusOK, `{"released":true}`)
	check(http.MethodPost, "release", http.StatusOK, `{"released":true}`)
	releaseErr = errors.New("kvrocks")
	check(http.MethodPost, "release", http.StatusBadGateway, "")
	check(http.MethodGet, "acquire", http.StatusMethodNotAllowed, "")
	check(http.MethodPost, "owned", http.StatusMethodNotAllowed, "")
	check(http.MethodPost, "renew", http.StatusNotFound, "")

	bare := newVGHarness(t, nil)
	for _, c := range []struct{ method, route string }{{http.MethodPost, "acquire"}, {http.MethodPost, "extend"},
		{http.MethodGet, "owned"}, {http.MethodPost, "release"}} {
		if status, _ := bare.call(t, c.method, "/vg-lease/"+c.route, ""); status != http.StatusForbidden {
			t.Fatalf("nil %s hook: %d", c.route, status)
		}
	}
	index := newHarness(t, true)
	if status := index.do(t, http.MethodPost, "/vg-lease/acquire", ""); status != http.StatusForbidden {
		t.Fatalf("lease route on an index attempt: %d", status)
	}
}

// New validates the visual-graph attempt.
func TestNewValidatesTheVisualGraphAttempt(t *testing.T) {
	fence := func(context.Context, func(context.Context) error) error { return nil }
	valid := func() Attempt {
		return Attempt{TenantID: testTenant, Collection: vgText, KBID: vgKB, TaskID: "build1",
			VisualGraph: &VisualGraphAttempt{KB: vgKB, Token: "t", Documents: []string{"doc1"}, Fence: fence}}
	}
	if _, err := New(valid(), "http://qdrant:6333", http.DefaultClient, nil, nil, nil, nil); err != nil {
		t.Fatal(err)
	}
	// The empty token is a dataset's token before its first purge (review r1
	// B-F1): admitted, the fence compares it like any other.
	unpurged := valid()
	unpurged.VisualGraph.Token = ""
	if _, err := New(unpurged, "http://qdrant:6333", http.DefaultClient, nil, nil, nil, nil); err != nil {
		t.Fatalf("empty token: %v", err)
	}
	for name, edit := range map[string]func(a *Attempt){
		"doc id":            func(a *Attempt) { a.DocID = "doc1" },
		"no task":           func(a *Attempt) { a.TaskID = "" },
		"kb differs":        func(a *Attempt) { a.VisualGraph.KB = "kb2" },
		"no fence":          func(a *Attempt) { a.VisualGraph.Fence = nil },
		"empty document":    func(a *Attempt) { a.VisualGraph.Documents = []string{""} },
		"chunks":            func(a *Attempt) { a.Chunks = []Chunk{{ID: "aa"}} },
		"objects":           func(a *Attempt) { a.Objects = [][2]string{{"kb1", "a"}} },
		"object keys":       func(a *Attempt) { a.ObjectKeys = [][2]string{{"kb1", "a"}} },
		"vision collection": func(a *Attempt) { a.VisionCollection = vgVisionKB },
		"chat":              func(a *Attempt) { a.Chat = &ChatModel{} },
		"enrichment":        func(a *Attempt) { a.Enrichment = &EnrichmentAttempt{} },
	} {
		a := valid()
		edit(&a)
		if _, err := New(a, "http://qdrant:6333", http.DefaultClient, nil, nil, nil, nil); err == nil {
			t.Fatalf("%s: admitted", name)
		}
	}
	// An index attempt still needs its document.
	if _, err := New(Attempt{TenantID: testTenant, Collection: vgText, KBID: vgKB, TaskID: "t"}, "http://qdrant:6333", http.DefaultClient, nil, nil, nil, nil); err == nil {
		t.Fatal("index attempt without a document admitted")
	}
}
