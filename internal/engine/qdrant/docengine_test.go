package qdrant

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"net/http"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/engine/types"
)

const (
	textCollection = "ragflow_t1"
	metaCollection = "ragflow_doc_meta_t1"
)

type wireCall struct {
	Route string // "METHOD /path"
	Query string
	Raw   string
	Body  map[string]any
}

// wireFake records every request and answers from per-route handlers. An
// unknown route fails the test, so a refusal that reaches HTTP is caught.
type wireFake struct {
	t      *testing.T
	calls  []wireCall
	routes map[string]func(wireCall) any
	fenced []string // collections whose text write fence was consulted
}

func newWireEngine(t *testing.T, routes map[string]func(wireCall) any) (*DocEngine, *wireFake) {
	t.Helper()
	f := &wireFake{t: t, routes: routes}
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		var raw []byte
		if r.Body != nil {
			raw, _ = io.ReadAll(r.Body)
		}
		call := wireCall{Route: r.Method + " " + r.URL.Path, Query: r.URL.RawQuery, Raw: string(raw)}
		if len(raw) > 0 {
			if err := json.Unmarshal(raw, &call.Body); err != nil {
				t.Fatalf("%s body: %v", call.Route, err)
			}
		}
		f.calls = append(f.calls, call)
		handler, ok := f.routes[call.Route]
		if !ok {
			t.Errorf("unexpected request %s?%s %s", call.Route, call.Query, raw)
			w.WriteHeader(http.StatusInternalServerError)
			return
		}
		respond(w, handler(call))
	})
	return NewDocEngine(c, func(_ context.Context, collection string) error {
		f.fenced = append(f.fenced, collection)
		return nil
	}), f
}

func (f *wireFake) routesCalled() []string {
	out := make([]string, 0, len(f.calls))
	for _, c := range f.calls {
		out = append(out, c.Route)
	}
	return out
}

func (f *wireFake) only(route string) []wireCall {
	var out []wireCall
	for _, c := range f.calls {
		if c.Route == route {
			out = append(out, c)
		}
	}
	return out
}

func exists(value bool) func(wireCall) any {
	return func(wireCall) any { return map[string]any{"exists": value} }
}
func completed(wireCall) any { return map[string]any{"status": "completed"} }

func jsonValue(t *testing.T, v any) any {
	t.Helper()
	raw, err := json.Marshal(v)
	if err != nil {
		t.Fatal(err)
	}
	var out any
	if err := json.Unmarshal(raw, &out); err != nil {
		t.Fatal(err)
	}
	return out
}

func assertJSON(t *testing.T, label string, got, want any) {
	t.Helper()
	if g, w := jsonValue(t, got), jsonValue(t, want); !reflect.DeepEqual(g, w) {
		gotRaw, _ := json.Marshal(got)
		wantRaw, _ := json.Marshal(w)
		t.Fatalf("%s:\n got %s\nwant %s", label, gotRaw, wantRaw)
	}
}

func kbCond(kb string) map[string]any {
	return map[string]any{"key": "kb_id", "match": map[string]any{"value": kb}}
}

func point(id any, payload map[string]any) map[string]any {
	return map[string]any{"id": id, "payload": payload}
}

// chunkScroll answers the snapshot scroll (limit 256) with points and the
// verification scroll (limit 1) with leftover.
func chunkScroll(points, leftover []any) func(wireCall) any {
	return func(c wireCall) any {
		if c.Body["limit"] == float64(1) {
			return map[string]any{"points": leftover, "next_page_offset": nil}
		}
		return map[string]any{"points": points, "next_page_offset": nil}
	}
}

func TestDocEnginePingTypeAndClose(t *testing.T) {
	e, f := newWireEngine(t, map[string]func(wireCall) any{
		"GET /collections": func(wireCall) any { return map[string]any{"collections": []any{}} },
	})
	if err := e.Ping(context.Background()); err != nil {
		t.Fatal(err)
	}
	if e.GetType() != "qdrant" || e.Close() != nil || !e.SupportsPageRank() {
		t.Fatal("type, close or pagerank capability")
	}
	if got := f.routesCalled(); !reflect.DeepEqual(got, []string{"GET /collections"}) {
		t.Fatalf("calls %v", got)
	}
}

func TestDeleteChunksSupportedShapesWire(t *testing.T) {
	docA := map[string]any{"id": "c1", "kb_id": "kb1", "doc_id": "docA"}
	docB := map[string]any{"id": "c2", "kb_id": "kb1", "doc_id": "docA"}
	cases := []struct {
		name       string
		condition  map[string]any
		additional any // the condition after the kb_id (and doc_id) scope; nil when none
		docScope   string
	}{
		{"doc_id string", map[string]any{"doc_id": "docA"}, nil, "docA"},
		{"doc_id list", map[string]any{"doc_id": []string{"docA", "docB"}}, map[string]any{"key": "doc_id", "match": map[string]any{"any": []string{"docA", "docB"}}}, ""},
		{"id list with repeated kb", map[string]any{"id": []string{"c1", "c2"}, "kb_id": "kb1"}, map[string]any{"key": "id", "match": map[string]any{"any": []string{"c1", "c2"}}}, ""},
		{"selected ids of one document (chunk API)", map[string]any{"id": []string{"c1", "c2"}, "doc_id": "docA"}, map[string]any{"key": "id", "match": map[string]any{"any": []string{"c1", "c2"}}}, "docA"},
		{"whole dataset", map[string]any{"kb_id": "kb1"}, kbCond("kb1"), ""},
		{"generated rows of a document", map[string]any{"doc_id": "docA", "kb_id": "kb1", "available_int": 0}, map[string]any{"key": "available_int", "range": map[string]any{"lt": 1}}, "docA"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			e, f := newWireEngine(t, map[string]func(wireCall) any{
				"GET /collections/ragflow_t1/exists":         exists(true),
				"POST /collections/ragflow_t1/points/scroll": chunkScroll([]any{point(11, docA), point(12, docB)}, nil),
				"POST /collections/ragflow_t1/points/delete": completed,
			})
			n, err := e.DeleteChunks(context.Background(), tc.condition, textCollection, "kb1")
			if err != nil || n != 2 {
				t.Fatalf("n=%d err=%v", n, err)
			}
			want := []any{kbCond("kb1")}
			if tc.docScope != "" {
				want = append(want, map[string]any{"key": "doc_id", "match": map[string]any{"value": tc.docScope}})
			}
			scrollFilter := append([]any{}, want...)
			if tc.additional != nil {
				scrollFilter = append(scrollFilter, tc.additional)
			}
			scrolls := f.only("POST /collections/ragflow_t1/points/scroll")
			if len(scrolls) != 2 {
				t.Fatalf("snapshot and verification scrolls, got %v", f.routesCalled())
			}
			for _, s := range scrolls {
				assertJSON(t, "scroll filter", s.Body["filter"], map[string]any{"must": scrollFilter})
				if s.Body["with_vector"] != false {
					t.Fatalf("scroll fetched vectors: %v", s.Body)
				}
			}
			deletes := f.only("POST /collections/ragflow_t1/points/delete")
			if len(deletes) != 1 || deletes[0].Query != "wait=true" {
				t.Fatalf("delete must be one synchronous call: %+v", deletes)
			}
			var selector any = map[string]any{"has_id": []any{11, 12}}
			if tc.additional != nil {
				selector = map[string]any{"must": []any{selector, tc.additional}}
			}
			assertJSON(t, "delete filter", deletes[0].Body["filter"], map[string]any{"must": append(append([]any{}, want...), selector)})
		})
	}
}

func TestDeleteChunksRefusesOtherShapesBeforeHTTP(t *testing.T) {
	e, f := newWireEngine(t, nil)
	ctx := context.Background()
	refused := []map[string]any{
		{"knowledge_graph_kwd": []string{"graph"}},
		{"doc_id": "docA", "knowledge_graph_kwd": "entity"},
		{"kb_id": "kb2"},
		{"kb_id": []string{"kb1"}},
		{"doc_id": "docA", "kb_id": []string{"kb1"}},
		{"id": "c1"},
		{"id": []any{"c1", 2}},
		{"doc_id": 5},
		{"doc_id": ""},
		{"id": []string{"c1"}, "doc_id": []string{"docA"}},
		{"available_int": 0},
		{"id": []string{"c1"}, "available_int": 0},
		{"doc_id": "docA", "available_int": "0"},
		{"exists": "pagerank_fea"},
		{"must_not": map[string]any{"exists": "compile_kwd"}},
		{},
	}
	for _, condition := range refused {
		if _, err := e.DeleteChunks(ctx, condition, textCollection, "kb1"); !errors.Is(err, ErrUnsupported) {
			t.Fatalf("%v: want ErrUnsupported, got %v", condition, err)
		}
	}
	for _, name := range []string{"ragflow_t1_kb1_vision", metaCollection, "memory_t1", "skill_t1"} {
		if _, err := e.DeleteChunks(ctx, map[string]any{"doc_id": "docA"}, name, "kb1"); !errors.Is(err, ErrUnsupported) {
			t.Fatalf("%s: want ErrUnsupported, got %v", name, err)
		}
	}
	if _, err := e.DeleteChunks(ctx, map[string]any{"doc_id": "docA"}, textCollection, " "); !errors.Is(err, ErrScope) {
		t.Fatalf("blank dataset: %v", err)
	}
	if n, err := e.DeleteChunks(ctx, map[string]any{"id": []string{}}, textCollection, "kb1"); n != 0 || err != nil {
		t.Fatalf("empty id list matches nothing: %d %v", n, err)
	}
	if len(f.calls) != 0 {
		t.Fatalf("refusal reached HTTP: %v", f.routesCalled())
	}
}

func TestDeleteChunksMissingCollectionAndFailedVerification(t *testing.T) {
	e, f := newWireEngine(t, map[string]func(wireCall) any{"GET /collections/ragflow_t1/exists": exists(false)})
	if n, err := e.DeleteChunks(context.Background(), map[string]any{"doc_id": "docA"}, textCollection, "kb1"); n != 0 || err != nil || len(f.calls) != 1 {
		t.Fatalf("missing collection: n=%d err=%v calls=%v", n, err, f.routesCalled())
	}
	left := map[string]any{"id": "c1", "kb_id": "kb1", "doc_id": "docA"}
	e, _ = newWireEngine(t, map[string]func(wireCall) any{
		"GET /collections/ragflow_t1/exists":         exists(true),
		"POST /collections/ragflow_t1/points/scroll": chunkScroll([]any{point(11, left)}, []any{point(11, left)}),
		"POST /collections/ragflow_t1/points/delete": completed,
	})
	if _, err := e.DeleteChunks(context.Background(), map[string]any{"doc_id": "docA"}, textCollection, "kb1"); err == nil || !strings.Contains(err.Error(), "verification") {
		t.Fatalf("leftover point must fail the delete: %v", err)
	}
}

func TestSearchLifecycleShapesScrollAndProject(t *testing.T) {
	pages := []any{
		map[string]any{"points": []any{
			point(1, map[string]any{"id": "c1", "kb_id": "kb1", "doc_id": "docA", "compile_kwd": "", "available_int": 0}),
			point(2, map[string]any{"id": "c2", "kb_id": "kb1", "doc_id": "docA", "compile_kwd": "tree"}),
		}, "next_page_offset": 3},
		map[string]any{"points": []any{
			point(3, map[string]any{"id": "c3", "kb_id": "kb1", "doc_id": "docA", "img_id": "kb1-img"}),
		}, "next_page_offset": nil},
	}
	var scrolls []wireCall
	e, f := newWireEngine(t, map[string]func(wireCall) any{
		"GET /collections/ragflow_t1/exists": exists(true),
		"POST /collections/ragflow_t1/points/scroll": func(c wireCall) any {
			scrolls = append(scrolls, c)
			if c.Body["offset"] == nil {
				return pages[0]
			}
			return pages[1]
		},
	})
	req := &types.SearchRequest{
		IndexNames: []string{textCollection}, KbIDs: []string{"kb1"}, Offset: 1, Limit: 1000,
		SelectFields:       []string{"compile_kwd", "compilation_template_kind_kwd", "available_int"},
		Filter:             map[string]any{"doc_id": []string{"docA"}},
		IncludeUnavailable: true,
	}
	res, err := e.Search(context.Background(), req)
	if err != nil {
		t.Fatal(err)
	}
	if res.Total != 3 || len(res.Chunks) != 2 {
		t.Fatalf("window: total=%d chunks=%v", res.Total, res.Chunks)
	}
	assertJSON(t, "rows", res.Chunks, []any{
		map[string]any{"id": "c2", "_id": "c2", "compile_kwd": "tree"},
		map[string]any{"id": "c3", "_id": "c3"},
	})
	if len(scrolls) != 2 || scrolls[1].Body["offset"] != float64(3) {
		t.Fatalf("cursor not followed: %v", f.routesCalled())
	}
	for _, s := range scrolls {
		assertJSON(t, "search filter", s.Body["filter"], map[string]any{"must": []any{kbCond("kb1"), map[string]any{"key": "doc_id", "match": map[string]any{"any": []string{"docA"}}}}})
		assertJSON(t, "projection", s.Body["with_payload"], []string{"id", "kb_id", "doc_id", "compile_kwd", "compilation_template_kind_kwd", "available_int"})
		if s.Body["with_vector"] != false || s.Body["limit"] != float64(scrollBatchSize) {
			t.Fatalf("scroll body %v", s.Body)
		}
	}

	// deleteDocumentChunkImages: a single doc_id string is the document scope.
	scrolls = nil
	res, err = e.Search(context.Background(), &types.SearchRequest{
		IndexNames: []string{textCollection}, KbIDs: []string{"kb1"}, Limit: 1000,
		SelectFields: []string{"id", "img_id", "compile_kwd"}, Filter: map[string]any{"doc_id": "docA"},
	})
	if err != nil || res.Total != 3 {
		t.Fatalf("doc string search: %v %v", res, err)
	}
	assertJSON(t, "doc scope", scrolls[0].Body["filter"], map[string]any{"must": []any{kbCond("kb1"), map[string]any{"key": "doc_id", "match": map[string]any{"value": "docA"}}}})
	if res.Chunks[0]["available_int"] != nil || res.Chunks[2]["img_id"] != "kb1-img" {
		t.Fatalf("projection: %v", res.Chunks)
	}
}

func TestSearchRefusesUnboundedShapesBeforeHTTP(t *testing.T) {
	e, f := newWireEngine(t, nil)
	base := func() *types.SearchRequest {
		return &types.SearchRequest{IndexNames: []string{textCollection}, KbIDs: []string{"kb1"}, Limit: 10, SelectFields: []string{"id"}, Filter: map[string]any{"doc_id": "docA"}}
	}
	mutations := map[string]func(*types.SearchRequest){
		"text match":      func(r *types.SearchRequest) { r.MatchExprs = []any{&types.MatchTextExpr{MatchingText: "x"}} },
		"dense match":     func(r *types.SearchRequest) { r.MatchExprs = []any{&types.MatchDenseExpr{EmbeddingData: []float64{1}}} },
		"rank feature":    func(r *types.SearchRequest) { r.RankFeature = map[string]float64{"pagerank_fea": 1} },
		"order":           func(r *types.SearchRequest) { r.OrderBy = (&types.OrderByExpr{}).Asc("id") },
		"two indexes":     func(r *types.SearchRequest) { r.IndexNames = append(r.IndexNames, "ragflow_t2") },
		"two datasets":    func(r *types.SearchRequest) { r.KbIDs = []string{"kb1", "kb2"} },
		"no dataset":      func(r *types.SearchRequest) { r.KbIDs = nil },
		"vision":          func(r *types.SearchRequest) { r.IndexNames = []string{"ragflow_t1_kb1_vision"} },
		"metadata":        func(r *types.SearchRequest) { r.IndexNames = []string{metaCollection} },
		"id filter":       func(r *types.SearchRequest) { r.Filter = map[string]any{"id": []string{"c1"}} },
		"extra filter":    func(r *types.SearchRequest) { r.Filter = map[string]any{"doc_id": "docA", "available_int": 1} },
		"empty filter":    func(r *types.SearchRequest) { r.Filter = nil },
		"vector field":    func(r *types.SearchRequest) { r.SelectFields = []string{"q_1024_vec"} },
		"star projection": func(r *types.SearchRequest) { r.SelectFields = []string{"*"} },
	}
	for name, mutate := range mutations {
		req := base()
		mutate(req)
		if _, err := e.Search(context.Background(), req); !errors.Is(err, ErrUnsupported) {
			t.Fatalf("%s: want ErrUnsupported, got %v", name, err)
		}
	}
	req := base()
	req.Limit = 0
	if _, err := e.Search(context.Background(), req); err == nil {
		t.Fatal("nonpositive limit accepted")
	}
	if len(f.calls) != 0 {
		t.Fatalf("refusal reached HTTP: %v", f.routesCalled())
	}
}

// RC-619: a kb_id that repeats the request's one dataset - the condition
// qdrant_conn.py search merges and engine.VisitChunkGroups adds - is served as
// the plain doc_id read: the same scroll filter and projection.
func TestSearchAcceptsTheScopeKbID(t *testing.T) {
	var scrolls []wireCall
	e, f := newWireEngine(t, map[string]func(wireCall) any{
		"GET /collections/ragflow_t1/exists": exists(true),
		"POST /collections/ragflow_t1/points/scroll": func(c wireCall) any {
			scrolls = append(scrolls, c)
			return map[string]any{"points": []any{}, "next_page_offset": nil}
		},
	})
	search := func(filter map[string]any) (*types.SearchResult, error) {
		return e.Search(context.Background(), &types.SearchRequest{
			IndexNames: []string{textCollection}, KbIDs: []string{"kb1"}, Limit: 1000,
			SelectFields: []string{"compile_kwd", "type_kwd"}, Filter: filter,
		})
	}
	for _, docID := range []any{"docA", []string{"docA"}} {
		scrolls = nil
		if _, err := search(map[string]any{"doc_id": docID}); err != nil || len(scrolls) != 1 {
			t.Fatalf("plain doc_id %v: %v %v", docID, err, f.routesCalled())
		}
		plain := scrolls[0]
		for _, kbID := range []any{"kb1", []string{"kb1"}, []any{"kb1"}} {
			scrolls = nil
			if _, err := search(map[string]any{"doc_id": docID, "kb_id": kbID}); err != nil || len(scrolls) != 1 {
				t.Fatalf("doc_id %v kb_id %v: %v", docID, kbID, err)
			}
			assertJSON(t, fmt.Sprintf("filter doc_id %v kb_id %v", docID, kbID), scrolls[0].Body["filter"], plain.Body["filter"])
			assertJSON(t, fmt.Sprintf("projection doc_id %v kb_id %v", docID, kbID), scrolls[0].Body["with_payload"], plain.Body["with_payload"])
		}
	}
	// An empty doc_id list matches nothing, with or without the scope kb_id.
	calls := len(f.calls)
	res, err := search(map[string]any{"doc_id": []string{}, "kb_id": []string{"kb1"}})
	if err != nil || len(res.Chunks) != 0 || len(f.calls) != calls {
		t.Fatalf("empty doc_id list: %v %v %v", res, err, f.routesCalled()[calls:])
	}
}

// Every kb_id the bounded Search does not serve is refused before HTTP, by
// the gate that names the fork's retrieval route (Gate Q1).
func TestSearchRefusesOtherKbIDsNamingTheForkRoute(t *testing.T) {
	e, f := newWireEngine(t, nil)
	refused := map[string]map[string]any{
		"another dataset":       {"doc_id": "docA", "kb_id": "kb2"},
		"another dataset list":  {"doc_id": "docA", "kb_id": []string{"kb2"}},
		"two datasets":          {"doc_id": "docA", "kb_id": []string{"kb1", "kb2"}},
		"empty list":            {"doc_id": "docA", "kb_id": []string{}},
		"blank":                 {"doc_id": "docA", "kb_id": ""},
		"blank in list":         {"doc_id": "docA", "kb_id": []string{" "}},
		"non-string in list":    {"doc_id": "docA", "kb_id": []any{1}},
		"int":                   {"doc_id": "docA", "kb_id": 7},
		"kb_id without doc_id":  {"kb_id": "kb1"},
		"kb_id and a third key": {"doc_id": "docA", "kb_id": "kb1", "available_int": 1},
		"second key not kb_id":  {"doc_id": "docA", "available_int": 1},
	}
	for name, filter := range refused {
		_, err := e.Search(context.Background(), &types.SearchRequest{
			IndexNames: []string{textCollection}, KbIDs: []string{"kb1"}, Limit: 10, Filter: filter,
		})
		if !errors.Is(err, ErrUnsupported) || !strings.Contains(err.Error(), "POST /api/v1/retrieval") {
			t.Errorf("%s: want ErrUnsupported naming the fork route, got %v", name, err)
		}
	}
	if len(f.calls) != 0 {
		t.Fatalf("refusal reached HTTP: %v", f.routesCalled())
	}
}

func TestSearchRejectsForeignDocumentAndReadsMissingCollectionAsEmpty(t *testing.T) {
	e, _ := newWireEngine(t, map[string]func(wireCall) any{
		"GET /collections/ragflow_t1/exists": exists(true),
		"POST /collections/ragflow_t1/points/scroll": func(wireCall) any {
			return map[string]any{"points": []any{point(1, map[string]any{"id": "c1", "kb_id": "kb1", "doc_id": "docZ"})}, "next_page_offset": nil}
		},
	})
	req := &types.SearchRequest{IndexNames: []string{textCollection}, KbIDs: []string{"kb1"}, Limit: 10, Filter: map[string]any{"doc_id": []string{"docA"}}}
	if _, err := e.Search(context.Background(), req); !errors.Is(err, ErrScope) {
		t.Fatalf("foreign doc: %v", err)
	}
	e, f := newWireEngine(t, map[string]func(wireCall) any{"GET /collections/ragflow_t1/exists": exists(false)})
	res, err := e.Search(context.Background(), req)
	if err != nil || res.Total != 0 || res.Chunks == nil || len(f.calls) != 1 {
		t.Fatalf("missing collection: %v %v %v", res, err, f.routesCalled())
	}
}

func TestGetChunkReturnsPayloadVectorAliasAndID(t *testing.T) {
	storage, _ := StorageID("c1")
	payload := map[string]any{"id": "c1", "kb_id": "kb1", "doc_id": "docA", "content_with_weight": "text", "available_int": 1}
	found := true
	e, f := newWireEngine(t, map[string]func(wireCall) any{
		"POST /collections/ragflow_t1/points": func(wireCall) any {
			if !found {
				return []any{}
			}
			return []any{map[string]any{"id": storage, "payload": payload, "vector": map[string]any{"dense": []float64{0.5, 1, 0.25}}}}
		},
	})
	got, err := e.GetChunk(context.Background(), textCollection, "c1", []string{"kb0", "kb1"})
	if err != nil {
		t.Fatal(err)
	}
	assertJSON(t, "chunk", got, map[string]any{"id": "c1", "kb_id": "kb1", "doc_id": "docA", "content_with_weight": "text", "available_int": 1, "q_3_vec": []float64{0.5, 1, 0.25}})
	if v := got.(map[string]any)["available_int"]; v != float64(1) {
		t.Fatalf("numbers must decode as float64 like the Elasticsearch engine: %T", v)
	}
	assertJSON(t, "retrieve", f.calls[0].Body, map[string]any{"ids": []any{storage}, "with_payload": true, "with_vector": []string{"dense"}})
	if got, err := e.GetChunk(context.Background(), textCollection, "c1", []string{"kb2"}); got != nil || err != nil {
		t.Fatalf("other dataset must read as absent: %v %v", got, err)
	}
	found = false
	if got, err := e.GetChunk(context.Background(), textCollection, "c1", []string{"kb1"}); got != nil || err != nil {
		t.Fatalf("missing: %v %v", got, err)
	}
	if _, err := e.GetChunk(context.Background(), textCollection, "c1", nil); !errors.Is(err, ErrScope) {
		t.Fatalf("unscoped read: %v", err)
	}
}

func TestUpdateChunksAvailabilityAndPagerankWire(t *testing.T) {
	cases := []struct {
		name      string
		condition map[string]any
		value     map[string]any
		suffix    string
		want      map[string]any
	}{
		{"toggle ids", map[string]any{"id": []string{"c1", "c2"}}, map[string]any{"available_int": 0}, "/points/payload",
			map[string]any{"payload": map[string]any{"available_int": 0}, "filter": map[string]any{"must": []any{kbCond("kb1"), map[string]any{"key": "id", "match": map[string]any{"any": []string{"c1", "c2"}}}}}}},
		{"toggle document", map[string]any{"doc_id": "docA", "kb_id": "kb1"}, map[string]any{"available_int": 1}, "/points/payload",
			map[string]any{"payload": map[string]any{"available_int": 1}, "filter": map[string]any{"must": []any{kbCond("kb1"), map[string]any{"key": "doc_id", "match": map[string]any{"value": "docA"}}}}}},
		{"set pagerank", map[string]any{"kb_id": "kb1"}, map[string]any{"pagerank_fea": int64(7)}, "/points/payload",
			map[string]any{"payload": map[string]any{"pagerank_fea": 7}, "filter": map[string]any{"must": []any{kbCond("kb1")}}}},
		{"remove pagerank", map[string]any{"exists": "pagerank_fea"}, map[string]any{"remove": "pagerank_fea"}, "/points/payload/delete",
			map[string]any{"keys": []string{"pagerank_fea"}, "filter": map[string]any{"must": []any{kbCond("kb1"), map[string]any{"must_not": []any{map[string]any{"is_empty": map[string]any{"key": "pagerank_fea"}}}}}}}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			e, f := newWireEngine(t, map[string]func(wireCall) any{
				"GET /collections/ragflow_t1/exists":       exists(true),
				"POST /collections/ragflow_t1" + tc.suffix: completed,
			})
			if err := e.UpdateChunks(context.Background(), tc.condition, tc.value, textCollection, "kb1"); err != nil {
				t.Fatal(err)
			}
			writes := f.only("POST /collections/ragflow_t1" + tc.suffix)
			if len(writes) != 1 || writes[0].Query != "wait=true" {
				t.Fatalf("writes %+v", f.calls)
			}
			assertJSON(t, "update body", writes[0].Body, tc.want)
		})
	}
	e, _ := newWireEngine(t, map[string]func(wireCall) any{"GET /collections/ragflow_t1/exists": exists(false)})
	if err := e.UpdateChunks(context.Background(), map[string]any{"kb_id": "kb1"}, map[string]any{"pagerank_fea": 3}, textCollection, "kb1"); !errors.Is(err, types.ErrIndexNotFound) {
		t.Fatalf("missing collection must be ErrIndexNotFound: %v", err)
	}
}

func TestUpdateChunksRefusesOtherShapesBeforeHTTP(t *testing.T) {
	e, f := newWireEngine(t, nil)
	refused := []struct {
		condition, value map[string]any
	}{
		{map[string]any{"doc_id": "docA"}, map[string]any{"docnm_kwd": "n", "title_tks": "n", "title_sm_tks": "n"}},
		{map[string]any{"id": "c1"}, map[string]any{"available_int": 0}},
		{map[string]any{"id": []string{"c1"}}, map[string]any{"available_int": 0, "content_with_weight": "x"}},
		{map[string]any{"id": []string{"c1"}}, map[string]any{"available_int": "0"}},
		{map[string]any{"doc_id": []string{"docA"}}, map[string]any{"available_int": 0}},
		{map[string]any{"id": []string{"c1"}, "doc_id": "docA"}, map[string]any{"available_int": 0}},
		{map[string]any{"kb_id": "kb1"}, map[string]any{"available_int": 0}},
		{map[string]any{"id": []string{"c1"}, "kb_id": []string{"kb1"}}, map[string]any{"available_int": 0}},
		{map[string]any{"doc_id": "docA"}, map[string]any{"pagerank_fea": 3}},
		{map[string]any{"kb_id": "kb2"}, map[string]any{"pagerank_fea": 3}},
		{map[string]any{"kb_id": "kb1"}, map[string]any{"pagerank_fea": "3"}},
		{map[string]any{"kb_id": "kb1"}, map[string]any{"remove": "pagerank_fea"}},
		{map[string]any{"exists": "tag_feas"}, map[string]any{"remove": "pagerank_fea"}},
		{map[string]any{"id": []string{"c1"}}, map[string]any{"content_with_weight": "x", "q_1024_vec": []float64{1}}},
	}
	for _, tc := range refused {
		if err := e.UpdateChunks(context.Background(), tc.condition, tc.value, textCollection, "kb1"); !errors.Is(err, ErrUnsupported) {
			t.Fatalf("%v %v: want ErrUnsupported, got %v", tc.condition, tc.value, err)
		}
	}
	if len(f.calls) != 0 {
		t.Fatalf("refusal reached HTTP: %v", f.routesCalled())
	}
}

func TestDropChunkStoreDeletesOnlyTheDataset(t *testing.T) {
	e, f := newWireEngine(t, map[string]func(wireCall) any{
		"GET /collections/ragflow_t1/exists":         exists(true),
		"POST /collections/ragflow_t1/points/scroll": chunkScroll([]any{point(11, map[string]any{"id": "c1", "kb_id": "kb1", "doc_id": "d"})}, nil),
		"POST /collections/ragflow_t1/points/delete": completed,
	})
	if err := e.DropChunkStore(context.Background(), textCollection, "kb1"); err != nil {
		t.Fatal(err)
	}
	del := f.only("POST /collections/ragflow_t1/points/delete")
	assertJSON(t, "drop filter", del[0].Body["filter"], map[string]any{"must": []any{kbCond("kb1"), map[string]any{"must": []any{map[string]any{"has_id": []any{11}}, kbCond("kb1")}}}})
	for _, c := range f.calls {
		if c.Route == "DELETE /collections/ragflow_t1" {
			t.Fatal("dataset drop removed the tenant collection")
		}
	}
	if err := e.DropChunkStore(context.Background(), textCollection, ""); !errors.Is(err, ErrUnsupported) {
		t.Fatalf("whole-collection drop: %v", err)
	}
}

func TestMetadataStoreLifecycleWire(t *testing.T) {
	present := false
	e, f := newWireEngine(t, map[string]func(wireCall) any{
		"GET /collections/ragflow_doc_meta_t1/exists": func(wireCall) any { return map[string]any{"exists": present} },
		"PUT /collections/ragflow_doc_meta_t1":        func(wireCall) any { return true },
		"DELETE /collections/ragflow_doc_meta_t1":     func(wireCall) any { return true },
	})
	ctx := context.Background()
	if err := e.CreateMetadataStore(ctx, "t1"); err != nil {
		t.Fatal(err)
	}
	creates := f.only("PUT /collections/ragflow_doc_meta_t1")
	if len(creates) != 1 {
		t.Fatalf("create calls %v", f.routesCalled())
	}
	assertJSON(t, "metadata schema", creates[0].Body, map[string]any{"vectors": map[string]any{"dense": map[string]any{"size": 1, "distance": "Cosine"}}, "on_disk_payload": true})
	present = true
	if err := e.CreateMetadataStore(ctx, "t1"); err != nil || len(f.only("PUT /collections/ragflow_doc_meta_t1")) != 1 {
		t.Fatalf("idempotent create: %v", err)
	}
	if ok, err := e.MetadataStoreExists(ctx, "t1"); !ok || err != nil {
		t.Fatalf("exists: %v %v", ok, err)
	}
	if err := e.DropMetadataStore(ctx, "t1"); err != nil || len(f.only("DELETE /collections/ragflow_doc_meta_t1")) != 1 {
		t.Fatalf("drop: %v", err)
	}
	present = false
	if err := e.DropMetadataStore(ctx, "t1"); err != nil || len(f.only("DELETE /collections/ragflow_doc_meta_t1")) != 1 {
		t.Fatalf("drop absent: %v", err)
	}
	if err := e.CreateMetadataStore(ctx, ""); err == nil {
		t.Fatal("blank tenant accepted")
	}
}

func TestExistsCallsReturnErrors(t *testing.T) {
	e := NewDocEngine(fixtureClient(t, func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusServiceUnavailable)
	}), nil)
	if _, err := e.ChunkStoreExists(context.Background(), textCollection, "kb1"); err == nil {
		t.Fatal("chunk store exists swallowed a transport error")
	}
	if _, err := e.MetadataStoreExists(context.Background(), "t1"); err == nil {
		t.Fatal("metadata store exists swallowed a transport error")
	}
}

func TestInsertMetadataPointShape(t *testing.T) {
	e, f := newWireEngine(t, map[string]func(wireCall) any{"PUT /collections/ragflow_doc_meta_t1/points": completed})
	res, err := e.InsertMetadata(context.Background(), []map[string]any{{"id": "docA", "kb_id": "kb1", "meta_fields": map[string]any{"author": "x"}}}, "t1")
	if err != nil || res == nil || len(res) != 0 {
		t.Fatalf("insert: %v %v", res, err)
	}
	storage, _ := StorageID("docA")
	call := f.calls[0]
	if call.Query != "wait=true" || !strings.Contains(call.Raw, `"dense":[0.0]`) {
		t.Fatalf("metadata point must be synchronous with a float [0.0] vector: %s?%s", call.Raw, call.Query)
	}
	assertJSON(t, "metadata point", call.Body, map[string]any{"points": []any{map[string]any{"id": storage, "vector": map[string]any{"dense": []float64{0}}, "payload": map[string]any{"id": "docA", "kb_id": "kb1", "meta_fields": map[string]any{"author": "x"}}}}})
	for _, bad := range []map[string]any{{"id": "docA"}, {"id": "", "kb_id": "kb1"}, {"id": "docA", "kb_id": "kb1", "q_1_vec": []float64{1}}} {
		if _, err := e.InsertMetadata(context.Background(), []map[string]any{bad}, "t1"); err == nil {
			t.Fatalf("accepted %v", bad)
		}
	}
	if len(f.calls) != 1 {
		t.Fatalf("invalid rows reached HTTP: %v", f.routesCalled())
	}
}

func metaRoutes(record map[string]any, leftover bool) map[string]func(wireCall) any {
	return map[string]func(wireCall) any{
		"GET /collections/ragflow_doc_meta_t1/exists": exists(true),
		"POST /collections/ragflow_doc_meta_t1/points": func(c wireCall) any {
			if record == nil {
				return []any{}
			}
			return []any{map[string]any{"id": c.Body["ids"].([]any)[0], "payload": record}}
		},
		"POST /collections/ragflow_doc_meta_t1/points/scroll": func(c wireCall) any {
			if record == nil || (c.Body["limit"] == float64(1) && !leftover) {
				return map[string]any{"points": []any{}, "next_page_offset": nil}
			}
			return map[string]any{"points": []any{point(5, record)}, "next_page_offset": nil}
		},
		"POST /collections/ragflow_doc_meta_t1/points/delete": completed,
		"PUT /collections/ragflow_doc_meta_t1/points":         completed,
	}
}

func TestUpdateMetadataDeletesThenInserts(t *testing.T) {
	record := map[string]any{"id": "docA", "kb_id": "kb1", "meta_fields": map[string]any{"old": "v"}}
	e, f := newWireEngine(t, metaRoutes(record, false))
	if err := e.UpdateMetadata(context.Background(), "docA", "kb1", map[string]any{"new": "v"}, "t1"); err != nil {
		t.Fatal(err)
	}
	want := []string{
		"GET /collections/ragflow_doc_meta_t1/exists",
		"POST /collections/ragflow_doc_meta_t1/points",
		"POST /collections/ragflow_doc_meta_t1/points/scroll",
		"POST /collections/ragflow_doc_meta_t1/points/delete",
		"POST /collections/ragflow_doc_meta_t1/points/scroll",
		"PUT /collections/ragflow_doc_meta_t1/points",
	}
	if got := f.routesCalled(); !reflect.DeepEqual(got, want) {
		t.Fatalf("update sequence\n got %v\nwant %v", got, want)
	}
	idOnly := map[string]any{"must": []any{map[string]any{"key": "id", "match": map[string]any{"value": "docA"}}}}
	assertJSON(t, "delete scroll filter (no kb_id on metadata deletes)", f.calls[2].Body["filter"], idOnly)
	if f.calls[3].Query != "wait=true" {
		t.Fatal("async metadata delete")
	}
	assertJSON(t, "delete filter", f.calls[3].Body["filter"], map[string]any{"must": []any{map[string]any{"has_id": []any{5}}, map[string]any{"key": "id", "match": map[string]any{"value": "docA"}}}})
	assertJSON(t, "replacement payload", f.calls[5].Body["points"].([]any)[0].(map[string]any)["payload"], map[string]any{"id": "docA", "kb_id": "kb1", "meta_fields": map[string]any{"new": "v"}})

	e, f = newWireEngine(t, metaRoutes(nil, false))
	if err := e.UpdateMetadata(context.Background(), "docA", "kb1", nil, "t1"); err != nil {
		t.Fatal(err)
	}
	if got := f.routesCalled(); !reflect.DeepEqual(got, []string{want[0], want[1], want[5]}) {
		t.Fatalf("absent record inserts directly: %v", got)
	}
	assertJSON(t, "empty meta_fields", f.calls[2].Body["points"].([]any)[0].(map[string]any)["payload"].(map[string]any)["meta_fields"], map[string]any{})
}

// A replacement encoding/json refuses fails before the stored record is
// deleted (review_round7 N1: the delete ran first and the insert then failed,
// leaving the document without metadata).
func TestUpdateMetadataRefusesAnUnencodableRecordBeforeDeleting(t *testing.T) {
	record := map[string]any{"id": "docA", "kb_id": "kb1", "meta_fields": map[string]any{"old": "v"}}
	for _, value := range []float64{math.Inf(1), math.Inf(-1), math.NaN()} {
		e, f := newWireEngine(t, metaRoutes(record, false))
		err := e.UpdateMetadata(context.Background(), "docA", "kb1", map[string]any{"n": value, "s": "a"}, "t1")
		var unsupported *json.UnsupportedValueError
		if !errors.As(err, &unsupported) {
			t.Fatalf("UpdateMetadata(%v) = %v, want the encoding error", value, err)
		}
		for _, route := range f.routesCalled() {
			if strings.HasSuffix(route, "/points/delete") || strings.HasPrefix(route, "PUT ") {
				t.Fatalf("UpdateMetadata(%v) wrote before failing: %v", value, f.routesCalled())
			}
		}
	}
}

func TestDeleteMetadataShapesWire(t *testing.T) {
	record := map[string]any{"id": "docA", "kb_id": "kb1"}
	cases := []struct {
		name      string
		condition map[string]any
		filter    []any
	}{
		{"document", map[string]any{"id": "docA", "kb_id": "kb1"}, []any{map[string]any{"key": "id", "match": map[string]any{"value": "docA"}}, kbCond("kb1")}},
		{"id list", map[string]any{"id": []string{"docA", "docB"}}, []any{map[string]any{"key": "id", "match": map[string]any{"any": []string{"docA", "docB"}}}}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			e, f := newWireEngine(t, metaRoutes(record, false))
			n, err := e.DeleteMetadata(context.Background(), tc.condition, "t1")
			if err != nil || n != 1 {
				t.Fatalf("n=%d err=%v", n, err)
			}
			scrolls := f.only("POST /collections/ragflow_doc_meta_t1/points/scroll")
			assertJSON(t, "scroll filter", scrolls[0].Body["filter"], map[string]any{"must": tc.filter})
			del := f.only("POST /collections/ragflow_doc_meta_t1/points/delete")
			if len(del) != 1 || del[0].Query != "wait=true" {
				t.Fatalf("delete %+v", del)
			}
			assertJSON(t, "delete filter", del[0].Body["filter"], map[string]any{"must": append([]any{map[string]any{"has_id": []any{5}}}, tc.filter...)})
		})
	}
	e, f := newWireEngine(t, nil)
	for _, condition := range []map[string]any{{"kb_id": "kb1"}, {"id": 5}, {"author": "x"}, {"id": "docA", "doc_id": "docA"}, {}} {
		if _, err := e.DeleteMetadata(context.Background(), condition, "t1"); !errors.Is(err, ErrUnsupported) {
			t.Fatalf("%v: %v", condition, err)
		}
	}
	if len(f.calls) != 0 {
		t.Fatalf("refusal reached HTTP: %v", f.routesCalled())
	}
	e, _ = newWireEngine(t, metaRoutes(record, true))
	if _, err := e.DeleteMetadata(context.Background(), map[string]any{"id": "docA"}, "t1"); err == nil {
		t.Fatal("leftover metadata must fail verification")
	}
}

func TestDeleteMetadataKeys(t *testing.T) {
	record := map[string]any{"id": "docA", "kb_id": "kb1", "meta_fields": map[string]any{"a": 1, "b": "x"}}
	e, f := newWireEngine(t, metaRoutes(record, false))
	if err := e.DeleteMetadataKeys(context.Background(), "docA", "kb1", []string{"a"}, "t1"); err != nil {
		t.Fatal(err)
	}
	puts := f.only("PUT /collections/ragflow_doc_meta_t1/points")
	if len(puts) != 1 || !strings.Contains(puts[0].Raw, `"meta_fields":{"b":"x"}`) {
		t.Fatalf("remainder must be rewritten: %+v", puts)
	}
	e, f = newWireEngine(t, metaRoutes(record, false))
	if err := e.DeleteMetadataKeys(context.Background(), "docA", "kb1", []string{"a", "b"}, "t1"); err != nil {
		t.Fatal(err)
	}
	if len(f.only("PUT /collections/ragflow_doc_meta_t1/points")) != 0 || len(f.only("POST /collections/ragflow_doc_meta_t1/points/delete")) != 1 {
		t.Fatalf("emptied record must be deleted: %v", f.routesCalled())
	}
	assertJSON(t, "scoped delete", f.only("POST /collections/ragflow_doc_meta_t1/points/scroll")[0].Body["filter"], map[string]any{"must": []any{map[string]any{"key": "id", "match": map[string]any{"value": "docA"}}, kbCond("kb1")}})
	e, f = newWireEngine(t, metaRoutes(record, false))
	if err := e.DeleteMetadataKeys(context.Background(), "docA", "kb1", []string{"zzz"}, "t1"); err != nil || len(f.calls) != 2 {
		t.Fatalf("no matching key is a no-op: %v %v", err, f.routesCalled())
	}
	if err := e.DeleteMetadataKeys(context.Background(), "docA", "kb2", []string{"a"}, "t1"); err == nil || !strings.Contains(err.Error(), "not found") {
		t.Fatalf("other dataset: %v", err)
	}
	e, _ = newWireEngine(t, map[string]func(wireCall) any{"GET /collections/ragflow_doc_meta_t1/exists": exists(false)})
	if err := e.DeleteMetadataKeys(context.Background(), "docA", "kb1", []string{"a"}, "t1"); !errors.Is(err, types.ErrIndexNotFound) {
		t.Fatalf("missing collection: %v", err)
	}
}

func TestSearchMetadataLookupAndEnumeration(t *testing.T) {
	rows := []any{
		point(5, map[string]any{"id": "docA", "kb_id": "kb1", "meta_fields": map[string]any{"year": 2020}}),
		point(6, map[string]any{"id": "docB", "kb_id": "kb1", "meta_fields": map[string]any{}}),
	}
	e, f := newWireEngine(t, map[string]func(wireCall) any{
		"GET /collections/ragflow_doc_meta_t1/exists": exists(true),
		"POST /collections/ragflow_doc_meta_t1/points/scroll": func(wireCall) any {
			return map[string]any{"points": rows, "next_page_offset": nil}
		},
	})
	res, err := e.SearchMetadata(context.Background(), &types.SearchMetadataRequest{TenantID: "t1", Limit: 1, Filter: map[string]any{"id": []string{"docA", "docB"}, "kb_id": "kb1"}})
	if err != nil || res.Total != 2 || len(res.MetadataRecords) != 1 {
		t.Fatalf("lookup: %+v %v", res, err)
	}
	assertJSON(t, "record", res.MetadataRecords[0], map[string]any{"id": "docA", "_id": "docA", "kb_id": "kb1", "meta_fields": map[string]any{"year": 2020}})
	assertJSON(t, "lookup filter", f.calls[1].Body["filter"], map[string]any{"must": []any{map[string]any{"key": "id", "match": map[string]any{"any": []string{"docA", "docB"}}}, kbCond("kb1")}})
	if _, err := e.SearchMetadata(context.Background(), &types.SearchMetadataRequest{TenantID: "t1", Limit: 10000, Filter: map[string]any{"kb_id": []string{"kb1"}}}); err != nil {
		t.Fatal(err)
	}
	assertJSON(t, "enumeration filter", f.calls[3].Body["filter"], map[string]any{"must": []any{kbCond("kb1")}})

	calls := len(f.calls)
	res, err = e.SearchMetadata(context.Background(), &types.SearchMetadataRequest{TenantID: "t1", Limit: 1, Filter: map[string]any{"id": []string{}, "kb_id": "kb1"}})
	if err != nil || len(res.MetadataRecords) != 0 || len(f.calls) != calls {
		t.Fatalf("empty id list matches nothing: %v %v", res, err)
	}
	for _, req := range []*types.SearchMetadataRequest{
		{TenantID: "t1", Filter: map[string]any{"id": []string{"docA"}}},
		{TenantID: "t1", Filter: map[string]any{"kb_id": "kb1", "meta_fields.author": "x"}},
		{TenantID: "t1", Filter: map[string]any{"kb_id": "kb1"}, OrderBy: (&types.OrderByExpr{}).Asc("id")},
	} {
		if _, err := e.SearchMetadata(context.Background(), req); !errors.Is(err, ErrUnsupported) {
			t.Fatalf("%+v: %v", req, err)
		}
	}
	if len(f.calls) != calls {
		t.Fatalf("refusal reached HTTP: %v", f.routesCalled())
	}
	e, _ = newWireEngine(t, map[string]func(wireCall) any{
		"GET /collections/ragflow_doc_meta_t1/exists": exists(true),
		"POST /collections/ragflow_doc_meta_t1/points/scroll": func(wireCall) any {
			return map[string]any{"points": []any{point(7, map[string]any{"id": "docZ", "kb_id": "kb9"})}, "next_page_offset": nil}
		},
	})
	if _, err := e.SearchMetadata(context.Background(), &types.SearchMetadataRequest{TenantID: "t1", Limit: 5, Filter: map[string]any{"kb_id": "kb1"}}); !errors.Is(err, ErrScope) {
		t.Fatalf("foreign metadata row: %v", err)
	}
}

func TestPushdownIsNotClaimed(t *testing.T) {
	e, f := newWireEngine(t, nil)
	if got := e.FilterDocIdsByMetaPushdown(context.Background(), nil, []string{"kb1"}, []map[string]any{{"key": "a", "op": "=", "value": "x"}}, "and"); got != nil {
		t.Fatalf("pushdown must be nil (not pushed down), got %#v", got)
	}
	if len(f.calls) != 0 {
		t.Fatal("pushdown performed I/O")
	}
}

func TestUnsupportedDocEngineSurface(t *testing.T) {
	e, f := newWireEngine(t, nil)
	ctx := context.Background()
	_, insertErr := e.InsertChunks(ctx, []map[string]any{{"id": "c1"}}, textCollection, "kb1", "English")
	_, bulkErr := e.BulkIndex(ctx, "skill_t1", nil)
	_, sqlErr := e.RunSQL(ctx, "select 1", "json")
	_, knnErr := e.KNNScores(ctx, []map[string]any{{"id": "c1"}}, []float64{1}, 1)
	for name, err := range map[string]error{
		"CreateChunkStore": e.CreateChunkStore(ctx, textCollection, "kb1", 1024, "naive", "English"),
		"InsertChunks":     insertErr,
		"IndexDocument":    e.IndexDocument(ctx, "skill_t1", "d", map[string]any{}),
		"DeleteDocument":   e.DeleteDocument(ctx, "skill_t1", "d"),
		"BulkIndex":        bulkErr,
		"RunSQL":           sqlErr,
		"KNNScores":        knnErr,
	} {
		if !errors.Is(err, ErrUnsupported) {
			t.Fatalf("%s: %v", name, err)
		}
	}
	if len(f.calls) != 0 {
		t.Fatalf("unsupported call reached HTTP: %v", f.routesCalled())
	}
}

func TestPureResultHelpers(t *testing.T) {
	e := NewDocEngine(nil, nil)
	chunks := []map[string]any{
		{"id": "c1", "docnm_kwd": "A", "available_int": float64(1), "tag_kwd": []any{"x", "y"}, "content_with_weight": "Hello worlds"},
		{"_id": "c2", "docnm_kwd": "A", "tag_kwd": []any{"x"}, "important_kwd": []any{"solo"}},
	}
	if got := e.GetChunkIDs(chunks); !reflect.DeepEqual(got, []string{"c1", "c2"}) {
		t.Fatalf("ids %v", got)
	}
	fields := e.GetFields(chunks, []string{"docnm_kwd", "available_int", "important_kwd"})
	assertJSON(t, "fields", fields, map[string]any{"c1": map[string]any{"docnm_kwd": "A", "available_int": 1}, "c2": map[string]any{"docnm_kwd": "A", "important_kwd": "solo"}})
	assertJSON(t, "aggregation", e.GetAggregation(chunks, "tag_kwd"), []any{map[string]any{"key": "x", "count": 2}, map[string]any{"key": "y", "count": 1}})
	if got := e.GetHighlight(chunks, []string{"world"}, "content_with_weight"); got["c1"] != "Hello <em>worlds</em>" {
		t.Fatalf("highlight %v", got)
	}
	scores := e.GetScores(map[string]any{"hits": map[string]any{"hits": []any{map[string]any{"_id": "c1", "_score": 0.5}}}})
	if !reflect.DeepEqual(scores, map[string]float64{"c1": 0.5}) {
		t.Fatalf("scores %v", scores)
	}
}

func TestTextWriteFenceGuardsEveryTextWrite(t *testing.T) {
	ctx := context.Background()
	fenceErr := errors.New("Text lexical migration is active for ragflow_t1")
	readErr := errors.New("system_settings unreachable")
	writes := map[string]func(*DocEngine) error{
		"delete": func(e *DocEngine) error {
			_, err := e.DeleteChunks(ctx, map[string]any{"doc_id": "docA"}, textCollection, "kb1")
			return err
		},
		"toggle": func(e *DocEngine) error {
			return e.UpdateChunks(ctx, map[string]any{"id": []string{"c1"}}, map[string]any{"available_int": 0}, textCollection, "kb1")
		},
		"pagerank": func(e *DocEngine) error {
			return e.UpdateChunks(ctx, map[string]any{"kb_id": "kb1"}, map[string]any{"pagerank_fea": 2}, textCollection, "kb1")
		},
		"drop dataset":      func(e *DocEngine) error { return e.DropChunkStore(ctx, textCollection, "kb1") },
		"detach owner":      func(e *DocEngine) error { return e.DetachDocumentOwner(ctx, textCollection, "kb1", "docA") },
		"wipe visual graph": func(e *DocEngine) error { return e.WipeVisualGraph(ctx, textCollection, "kb1") },
	}
	for name, write := range writes {
		for _, want := range []error{fenceErr, readErr} {
			_, f := newWireEngine(t, nil)
			var consulted []string
			e := NewDocEngine(fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
				f.calls = append(f.calls, wireCall{Route: r.Method + " " + r.URL.Path})
				t.Errorf("%s: fenced write sent %s %s", name, r.Method, r.URL.Path)
			}), func(_ context.Context, collection string) error {
				consulted = append(consulted, collection)
				return want
			})
			if err := write(e); !errors.Is(err, want) {
				t.Fatalf("%s: fence error must surface, got %v", name, err)
			}
			if !reflect.DeepEqual(consulted, []string{textCollection}) || len(f.calls) != 0 {
				t.Fatalf("%s: consulted %v, requests %v", name, consulted, f.routesCalled())
			}
		}
		unfenced := NewDocEngine(fixtureClient(t, func(_ http.ResponseWriter, r *http.Request) {
			t.Errorf("%s: write without a fence sent %s", name, r.URL.Path)
		}), nil)
		if err := write(unfenced); !errors.Is(err, ErrTextWriteFenced) {
			t.Fatalf("%s: a nil fence must fail closed, got %v", name, err)
		}
	}
}

func TestMetadataAndReadsNeverConsultTextFence(t *testing.T) {
	record := map[string]any{"id": "docA", "kb_id": "kb1", "meta_fields": map[string]any{"a": 1, "b": 2}}
	routes := metaRoutes(record, false)
	routes["PUT /collections/ragflow_doc_meta_t1"] = func(wireCall) any { return true }
	routes["DELETE /collections/ragflow_doc_meta_t1"] = func(wireCall) any { return true }
	routes["POST /collections/ragflow_t1/points"] = func(wireCall) any { return []any{} }
	routes["GET /collections/ragflow_t1/exists"] = exists(true)
	routes["POST /collections/ragflow_t1/points/scroll"] = chunkScroll(nil, nil)
	e, f := newWireEngine(t, routes)
	ctx := context.Background()
	steps := []error{
		e.CreateMetadataStore(ctx, "t1"),
		e.UpdateMetadata(ctx, "docA", "kb1", map[string]any{"a": 1}, "t1"),
		e.DeleteMetadataKeys(ctx, "docA", "kb1", []string{"a"}, "t1"),
		e.DropMetadataStore(ctx, "t1"),
	}
	_, err := e.InsertMetadata(ctx, []map[string]any{{"id": "docB", "kb_id": "kb1"}}, "t1")
	steps = append(steps, err)
	_, err = e.DeleteMetadata(ctx, map[string]any{"id": "docA"}, "t1")
	steps = append(steps, err)
	_, err = e.SearchMetadata(ctx, &types.SearchMetadataRequest{TenantID: "t1", Filter: map[string]any{"kb_id": "kb1"}})
	steps = append(steps, err)
	_, err = e.GetChunk(ctx, textCollection, "c1", []string{"kb1"})
	steps = append(steps, err)
	_, err = e.Search(ctx, &types.SearchRequest{IndexNames: []string{textCollection}, KbIDs: []string{"kb1"}, Limit: 5, Filter: map[string]any{"doc_id": "docA"}})
	steps = append(steps, err)
	for i, err := range steps {
		if err != nil {
			t.Fatalf("step %d: %v", i, err)
		}
	}
	if len(f.fenced) != 0 {
		t.Fatalf("metadata/read path consulted the text fence: %v", f.fenced)
	}
	// Vision collections are refused before the fence is consulted.
	if _, err := e.DeleteChunks(ctx, map[string]any{"doc_id": "docA"}, "ragflow_t1_kb1_vision", "kb1"); !errors.Is(err, ErrUnsupported) || len(f.fenced) != 0 {
		t.Fatalf("vision delete: %v fenced=%v", err, f.fenced)
	}
}

// TestNormalizeNumbersKeepsLargeIntegersExact pins that a read never rounds an
// integer beyond float64's exact range, while ordinary numbers stay float64.
func TestNormalizeNumbersKeepsLargeIntegersExact(t *testing.T) {
	got := normalizeNumbers(map[string]any{
		"big":   json.Number("9007199254740993"),
		"small": json.Number("7"),
		"frac":  json.Number("1.5"),
	}).(map[string]any)
	if got["big"] != int64(9007199254740993) {
		t.Fatalf("big = %#v, want exact int64", got["big"])
	}
	if got["small"] != float64(7) || got["frac"] != 1.5 {
		t.Fatalf("small = %#v, frac = %#v, want float64", got["small"], got["frac"])
	}
}

// The fork's TOC chunk is an ordinary text point of its document (doc_id, kb_id)
// that is created unavailable (available_int 0): the document-wide delete the
// purge, rerun and delete use must scroll and delete it with the rest, so its
// filter carries no availability or TOC clause.
func TestDeleteChunksByDocumentCoversTheUnavailableTOCPoint(t *testing.T) {
	toc := map[string]any{"id": "toc-1", "kb_id": "kb1", "doc_id": "docA", "toc_kwd": "toc", "available_int": 0}
	text := map[string]any{"id": "c1", "kb_id": "kb1", "doc_id": "docA", "available_int": 1}
	e, f := newWireEngine(t, map[string]func(wireCall) any{
		"GET /collections/ragflow_t1/exists":         exists(true),
		"POST /collections/ragflow_t1/points/scroll": chunkScroll([]any{point(11, text), point(12, toc)}, nil),
		"POST /collections/ragflow_t1/points/delete": completed,
	})
	n, err := e.DeleteChunks(context.Background(), map[string]any{"doc_id": "docA"}, textCollection, "kb1")
	if err != nil || n != 2 {
		t.Fatalf("n=%d err=%v; want both points, the TOC point included", n, err)
	}
	wantScope := []any{kbCond("kb1"), map[string]any{"key": "doc_id", "match": map[string]any{"value": "docA"}}}
	for _, s := range f.only("POST /collections/ragflow_t1/points/scroll") {
		assertJSON(t, "scroll filter", s.Body["filter"], map[string]any{"must": wantScope})
	}
	deletes := f.only("POST /collections/ragflow_t1/points/delete")
	if len(deletes) != 1 {
		t.Fatalf("deletes: %+v", deletes)
	}
	assertJSON(t, "delete filter", deletes[0].Body["filter"], map[string]any{"must": append(append([]any{}, wantScope...), map[string]any{"has_id": []any{11, 12}})})
}

// TestDocumentChunksIndexedFollowsTheForksRenameScope pins the rename probe:
// a missing collection is false after the existence check alone (the fork's
// index_exist skip); otherwise one point of the {kb_id, doc_id} scroll
// decides; a bad scope or a non-text collection is refused before HTTP and
// a transport failure is returned.
func TestDocumentChunksIndexedFollowsTheForksRenameScope(t *testing.T) {
	ctx := context.Background()
	e, f := newWireEngine(t, map[string]func(wireCall) any{"GET /collections/ragflow_t1/exists": exists(false)})
	if got, err := e.DocumentChunksIndexed(ctx, textCollection, "kb1", "docA"); got || err != nil || len(f.calls) != 1 {
		t.Fatalf("missing collection = %v, %v, calls %v", got, err, f.routesCalled())
	}
	for _, points := range [][]any{nil, {point(11, map[string]any{"id": "c1", "kb_id": "kb1", "doc_id": "docA"})}} {
		e, f = newWireEngine(t, map[string]func(wireCall) any{
			"GET /collections/ragflow_t1/exists": exists(true),
			"POST /collections/ragflow_t1/points/scroll": func(wireCall) any {
				return map[string]any{"points": points, "next_page_offset": nil}
			},
		})
		got, err := e.DocumentChunksIndexed(ctx, textCollection, "kb1", "docA")
		if err != nil || got != (len(points) > 0) {
			t.Fatalf("points %v = %v, %v", points, got, err)
		}
		scroll := f.only("POST /collections/ragflow_t1/points/scroll")
		if len(scroll) != 1 {
			t.Fatalf("scrolls = %v", f.routesCalled())
		}
		assertJSON(t, "probe filter", scroll[0].Body["filter"], map[string]any{"must": []any{kbCond("kb1"),
			map[string]any{"key": "doc_id", "match": map[string]any{"value": "docA"}}}})
		if scroll[0].Body["limit"] != float64(1) || scroll[0].Body["with_vector"] != false {
			t.Fatalf("probe body = %s", scroll[0].Raw)
		}
	}
	e, f = newWireEngine(t, map[string]func(wireCall) any{})
	for _, c := range []struct{ collection, kb, doc string }{
		{textCollection, "", "docA"}, {textCollection, "kb1", " "}, {"ragflow_t1_kb1_vision", "kb1", "docA"}, {metaCollection, "kb1", "docA"},
	} {
		if got, err := e.DocumentChunksIndexed(ctx, c.collection, c.kb, c.doc); got || err == nil {
			t.Fatalf("%+v = %v, %v; want a refusal", c, got, err)
		}
	}
	if len(f.calls) != 0 {
		t.Fatalf("refused probes reached HTTP: %v", f.routesCalled())
	}
	// A scroll answer outside the scope is an error, not "indexed".
	e, _ = newWireEngine(t, map[string]func(wireCall) any{
		"GET /collections/ragflow_t1/exists": exists(true),
		"POST /collections/ragflow_t1/points/scroll": func(wireCall) any {
			return map[string]any{"points": []any{point(12, map[string]any{"id": "c2", "kb_id": "kb2", "doc_id": "docA"})}, "next_page_offset": nil}
		},
	})
	if got, err := e.DocumentChunksIndexed(ctx, textCollection, "kb1", "docA"); got || !errors.Is(err, ErrScope) {
		t.Fatalf("out-of-scope scroll = %v, %v; want ErrScope", got, err)
	}
}
