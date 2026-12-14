//go:build integration

package qdrant

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"reflect"
	"regexp"
	"testing"
	"time"

	"ragflow/internal/engine/types"
)

// RC-736 engine pins on the lab's qdrant-go. The endpoint and the run id come
// from the gate's runner (U7IT_QDRANT_URL, U7IT_RUN): a private container
// address, never localhost:6333, which is production's Qdrant. Every
// collection the tests create is named under tenant u7it<run>... and dropped
// in the cleanup.

var rc736RunPattern = regexp.MustCompile(`^[a-z0-9]{8,24}$`)

type rc736Env struct {
	t        *testing.T
	endpoint string
	run      string
	engine   *DocEngine
	client   *Client
}

func newRC736Env(t *testing.T) *rc736Env {
	t.Helper()
	endpoint, run := os.Getenv("U7IT_QDRANT_URL"), os.Getenv("U7IT_RUN")
	if endpoint == "" && run == "" {
		t.Skip("U7IT_QDRANT_URL and U7IT_RUN are unset (the lab qdrant-go runner sets them)")
	}
	if !rc736RunPattern.MatchString(run) {
		t.Fatalf("refusing run id %q", run)
	}
	u, err := url.Parse(endpoint)
	if err != nil || u.Scheme != "http" || u.Port() != "6333" {
		t.Fatalf("refusing qdrant endpoint %q", endpoint)
	}
	if ip := net.ParseIP(u.Hostname()); ip == nil || ip.To4() == nil || ip.IsLoopback() || !ip.IsPrivate() {
		t.Fatalf("refusing qdrant endpoint %q: not a private IPv4 container address", endpoint)
	}
	client, err := NewClient(endpoint, &http.Client{Timeout: 30 * time.Second})
	if err != nil {
		t.Fatal(err)
	}
	return &rc736Env{t: t, endpoint: endpoint, run: run, client: client,
		engine: NewDocEngine(client, func(context.Context, string) error { return nil })}
}

// tenant is the tenant id of one test: u7it<run><suffix>.
func (e *rc736Env) tenant(suffix string) string { return "u7it" + e.run + suffix }

func (e *rc736Env) raw(method, path string, body any) (int, []byte) {
	e.t.Helper()
	var data []byte
	if body != nil {
		var err error
		if data, err = json.Marshal(body); err != nil {
			e.t.Fatal(err)
		}
	}
	req, err := http.NewRequestWithContext(context.Background(), method, e.endpoint+path, bytes.NewReader(data))
	if err != nil {
		e.t.Fatal(err)
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := (&http.Client{Timeout: 30 * time.Second}).Do(req)
	if err != nil {
		e.t.Fatal(err)
	}
	defer resp.Body.Close()
	out, err := io.ReadAll(resp.Body)
	if err != nil {
		e.t.Fatal(err)
	}
	return resp.StatusCode, out
}

// collection creates the collection and drops it in the cleanup.
func (e *rc736Env) collection(name string) string {
	e.t.Helper()
	e.drop(name)
	if code, body := e.raw(http.MethodPut, "/collections/"+name, map[string]any{"vectors": map[string]any{"dense": map[string]any{"size": 2, "distance": "Cosine"}}}); code/100 != 2 {
		e.t.Fatalf("create %s = %d %s", name, code, body)
	}
	e.t.Cleanup(func() { e.drop(name) })
	return name
}

func (e *rc736Env) drop(name string) {
	if code, body := e.raw(http.MethodDelete, "/collections/"+name, nil); code/100 != 2 && code != http.StatusNotFound {
		e.t.Errorf("drop %s = %d %s", name, code, body)
	}
}

// upsert writes points with integer storage ids, which Qdrant scrolls in
// ascending order: the call order of the rows is the scroll order.
func (e *rc736Env) upsert(collection string, first int, payloads ...map[string]any) {
	e.t.Helper()
	points := make([]any, len(payloads))
	for i, payload := range payloads {
		points[i] = map[string]any{"id": first + i, "vector": map[string]any{"dense": []float64{0.1, 0.2}}, "payload": payload}
	}
	if code, body := e.raw(http.MethodPut, "/collections/"+collection+"/points?wait=true", map[string]any{"points": points}); code/100 != 2 {
		e.t.Fatalf("upsert %s = %d %s", collection, code, body)
	}
}

func rc736Row(kb, doc, id string, extra map[string]any) map[string]any {
	row := map[string]any{"kb_id": kb, "doc_id": doc, "id": id, "content_with_weight": "text " + id}
	for k, v := range extra {
		row[k] = v
	}
	return row
}

func rowIDs(result *types.SearchResult) []string {
	ids := make([]string, len(result.Chunks))
	for i, row := range result.Chunks {
		ids[i], _ = row["id"].(string)
	}
	return ids
}

func (e *rc736Env) list(q types.DocumentChunkList) *types.SearchResult {
	e.t.Helper()
	result, served, err := e.engine.ListDocumentChunks(context.Background(), q)
	if err != nil || !served || result == nil {
		e.t.Fatalf("ListDocumentChunks = %v, served %v, %v", result, served, err)
	}
	return result
}

func listQuery(index, kb, doc string) types.DocumentChunkList {
	return types.DocumentChunkList{IndexName: index, DatasetID: kb, DocID: doc, Offset: 0, Limit: 100, Fields: []string{"id", "content_with_weight"}}
}

// L1: the plain list drops compile, GROUP and parent rows, keeps the
// navigation row, and counts exactly.
func TestRC736L1_PlainListMixedKinds(t *testing.T) {
	e := newRC736Env(t)
	index := e.collection("ragflow_" + e.tenant("l1"))
	e.upsert(index, 1,
		rc736Row("kb1", "d1", "compile", map[string]any{"compile_kwd": "wiki", "chunk_order_int": 1}),
		rc736Row("kb1", "d1", "group", map[string]any{"artifact_group_kind": "figure", "chunk_order_int": 2}),
		rc736Row("kb1", "d1", "parent", map[string]any{"mom_kwd": "p", "chunk_order_int": 3}),
		rc736Row("kb1", "d1", "nav", map[string]any{"navigation_kind_kwd": "document_index", "chunk_order_int": 4, "available_int": 1}),
		rc736Row("kb1", "d1", "plain-b", map[string]any{"chunk_order_int": 6}),
		rc736Row("kb1", "d1", "plain-a", map[string]any{"chunk_order_int": 5}),
	)
	got := e.list(listQuery(index, "kb1", "d1"))
	if want := []string{"nav", "plain-a", "plain-b"}; !reflect.DeepEqual(rowIDs(got), want) || got.Total != 3 {
		t.Fatalf("rows %v total %d; want %v total 3", rowIDs(got), got.Total, want)
	}
}

// L2: available_int 0 selects the rows below 1; any other value selects the
// rows not below 1, so a row without the field counts as available.
func TestRC736L2_AvailableInt(t *testing.T) {
	e := newRC736Env(t)
	index := e.collection("ragflow_" + e.tenant("l2"))
	e.upsert(index, 1,
		rc736Row("kb1", "d1", "off", map[string]any{"available_int": 0, "chunk_order_int": 1}),
		rc736Row("kb1", "d1", "on", map[string]any{"available_int": 1, "chunk_order_int": 2}),
		rc736Row("kb1", "d1", "unset", map[string]any{"chunk_order_int": 3}),
	)
	zero, one := 0, 1
	for name, tc := range map[string]struct {
		available *int
		want      []string
	}{
		"0":     {&zero, []string{"off"}},
		"1":     {&one, []string{"on", "unset"}},
		"unset": {nil, []string{"off", "on", "unset"}},
	} {
		t.Run(name, func(t *testing.T) {
			q := listQuery(index, "kb1", "d1")
			q.AvailableInt = tc.available
			got := e.list(q)
			if !reflect.DeepEqual(rowIDs(got), tc.want) || got.Total != int64(len(tc.want)) {
				t.Fatalf("rows %v total %d; want %v", rowIDs(got), got.Total, tc.want)
			}
		})
	}
}

// L3: ChunkIDs select the named rows of this document only.
func TestRC736L3_ChunkIDs(t *testing.T) {
	e := newRC736Env(t)
	index := e.collection("ragflow_" + e.tenant("l3"))
	e.upsert(index, 1,
		rc736Row("kb1", "d1", "c1", map[string]any{"chunk_order_int": 1}),
		rc736Row("kb1", "d1", "c2", map[string]any{"chunk_order_int": 2}),
		rc736Row("kb1", "d2", "c9", map[string]any{"chunk_order_int": 1}),
	)
	q := listQuery(index, "kb1", "d1")
	q.ChunkIDs = []string{"c1", "c9"}
	got := e.list(q)
	if want := []string{"c1"}; !reflect.DeepEqual(rowIDs(got), want) || got.Total != 1 {
		t.Fatalf("rows %v total %d; want %v", rowIDs(got), got.Total, want)
	}
}

// L4: the prefix narrows before the total and the window.
func TestRC736L4_Prefix(t *testing.T) {
	e := newRC736Env(t)
	index := e.collection("ragflow_" + e.tenant("l4"))
	e.upsert(index, 1,
		// A non-match sorts first (a window cut before the prefix would answer
		// nothing) and "xab" holds the prefix only inside the id.
		rc736Row("kb1", "d1", "ac1", map[string]any{"chunk_order_int": 1}),
		rc736Row("kb1", "d1", "ab1", map[string]any{"chunk_order_int": 2}),
		rc736Row("kb1", "d1", "xab", map[string]any{"chunk_order_int": 3}),
		rc736Row("kb1", "d1", "ab2", map[string]any{"chunk_order_int": 4}),
		rc736Row("kb1", "d1", "b1", map[string]any{"chunk_order_int": 5}),
	)
	q := listQuery(index, "kb1", "d1")
	q.IDPrefix, q.Limit = "ab", 1
	got := e.list(q)
	if want := []string{"ab1"}; !reflect.DeepEqual(rowIDs(got), want) || got.Total != 2 {
		t.Fatalf("rows %v total %d; want %v total 2", rowIDs(got), got.Total, want)
	}
}

// L6: a window past the total is empty with the exact total; a partial last
// page holds exactly the remaining rows.
func TestRC736L6_Window(t *testing.T) {
	e := newRC736Env(t)
	index := e.collection("ragflow_" + e.tenant("l6"))
	var rows []map[string]any
	for i, id := range []string{"c1", "c2", "c3", "c4", "c5"} {
		rows = append(rows, rc736Row("kb1", "d1", id, map[string]any{"chunk_order_int": i + 1}))
	}
	e.upsert(index, 1, rows...)
	t.Run("offset past the total", func(t *testing.T) {
		q := listQuery(index, "kb1", "d1")
		q.Offset, q.Limit = 7, 3
		got := e.list(q)
		if len(got.Chunks) != 0 || got.Chunks == nil || got.Total != 5 {
			t.Fatalf("chunks %v total %d; want empty and total 5", got.Chunks, got.Total)
		}
	})
	t.Run("partial last page", func(t *testing.T) {
		q := listQuery(index, "kb1", "d1")
		q.Offset, q.Limit = 4, 3
		got := e.list(q)
		if want := []string{"c5"}; !reflect.DeepEqual(rowIDs(got), want) || got.Total != 5 {
			t.Fatalf("rows %v total %d; want %v total 5", rowIDs(got), got.Total, want)
		}
	})
	t.Run("middle page", func(t *testing.T) {
		q := listQuery(index, "kb1", "d1")
		q.Offset, q.Limit = 1, 2
		got := e.list(q)
		if want := []string{"c2", "c3"}; !reflect.DeepEqual(rowIDs(got), want) || got.Total != 5 {
			t.Fatalf("rows %v total %d; want %v total 5", rowIDs(got), got.Total, want)
		}
	})
}

// L7: the sort keys are fetched and stripped unless the caller asked for one.
func TestRC736L7_Projection(t *testing.T) {
	e := newRC736Env(t)
	index := e.collection("ragflow_" + e.tenant("l7"))
	e.upsert(index, 1, rc736Row("kb1", "d1", "c1", map[string]any{"chunk_order_int": 1, "page_num_int": []int{1}, "top_int": []int{2}, "create_timestamp_flt": 3.5}))
	sortKeys := []string{"chunk_order_int", "page_num_int", "top_int", "create_timestamp_flt"}
	t.Run("without the sort keys", func(t *testing.T) {
		got := e.list(listQuery(index, "kb1", "d1"))
		for _, key := range append(sortKeys, "doc_id", "kb_id") {
			if _, ok := got.Chunks[0][key]; ok {
				t.Errorf("row carries %s: %v", key, got.Chunks[0])
			}
		}
		if got.Chunks[0]["id"] != "c1" || got.Chunks[0]["_id"] != "c1" || got.Chunks[0]["content_with_weight"] != "text c1" {
			t.Errorf("row %v; want id, _id and the requested field", got.Chunks[0])
		}
	})
	t.Run("one requested", func(t *testing.T) {
		q := listQuery(index, "kb1", "d1")
		q.Fields = append(q.Fields, "top_int")
		got := e.list(q)
		if !reflect.DeepEqual(got.Chunks[0]["top_int"], []any{2.0}) {
			t.Errorf("top_int = %v; want [2]", got.Chunks[0]["top_int"])
		}
		for _, key := range []string{"chunk_order_int", "page_num_int", "create_timestamp_flt"} {
			if _, ok := got.Chunks[0][key]; ok {
				t.Errorf("row carries %s: %v", key, got.Chunks[0])
			}
		}
	})
}

// L8: a missing text collection is an empty list, not an error.
func TestRC736L8_MissingTextCollection(t *testing.T) {
	e := newRC736Env(t)
	got := e.list(listQuery("ragflow_"+e.tenant("l8absent"), "kb1", "d1"))
	if got.Total != 0 || len(got.Chunks) != 0 {
		t.Fatalf("result %v; want empty with total 0", got)
	}
}

// L10: an available_int stored as a string is classified as prod's float()
// does, with available_int not in the caller's projection. A Qdrant range does
// not match a string, so for AvailableInt=1 only the re-check removes "0", and
// for AvailableInt=0 the filter never selects it.
func TestRC736L10_AvailableIntAsString(t *testing.T) {
	e := newRC736Env(t)
	index := e.collection("ragflow_" + e.tenant("l10"))
	e.upsert(index, 1,
		rc736Row("kb1", "d1", "str-zero", map[string]any{"available_int": "0", "chunk_order_int": 1}),
		rc736Row("kb1", "d1", "str-one", map[string]any{"available_int": "1", "chunk_order_int": 2}),
		rc736Row("kb1", "d1", "num-one", map[string]any{"available_int": 1, "chunk_order_int": 3}),
	)
	zero, one := 0, 1
	q := listQuery(index, "kb1", "d1")
	q.AvailableInt = &one
	got := e.list(q)
	if want := []string{"str-one", "num-one"}; !reflect.DeepEqual(rowIDs(got), want) || got.Total != 2 {
		t.Fatalf("available=1: rows %v total %d; want %v", rowIDs(got), got.Total, want)
	}
	q.AvailableInt = &zero
	got = e.list(q)
	if len(got.Chunks) != 0 || got.Total != 0 {
		t.Fatalf("available=0: rows %v total %d; want none (the range never matches a string)", rowIDs(got), got.Total)
	}
	for _, row := range got.Chunks {
		if _, ok := row["available_int"]; ok {
			t.Errorf("row carries available_int: %v", row)
		}
	}
	q.AvailableInt = &one
	for _, row := range e.list(q).Chunks {
		if _, ok := row["available_int"]; ok {
			t.Errorf("row carries available_int: %v", row)
		}
	}
}

func (e *rc736Env) owner(q types.DocumentImageOwner) string {
	e.t.Helper()
	docID, served, err := e.engine.FindDocumentImageOwner(context.Background(), q)
	if err != nil || !served {
		e.t.Fatalf("FindDocumentImageOwner = %q, served %v, %v", docID, served, err)
	}
	return docID
}

// I1: a text row names the owner of its image id; the document route accepts
// only that document, the legacy route (no document) names it.
func TestRC736I1_TextHitOnBothRoutes(t *testing.T) {
	e := newRC736Env(t)
	tenant := e.tenant("i1")
	index := e.collection("ragflow_" + tenant)
	e.upsert(index, 1,
		rc736Row("kb1", "d1", "c1", map[string]any{"img_id": "kb1-img-a"}),
		rc736Row("kb1", "d2", "c2", map[string]any{"img_id": "kb1-img-b"}),
		rc736Row("kb2", "d3", "c3", map[string]any{"img_id": "kb1-img-c"}),
	)
	q := types.DocumentImageOwner{IndexName: index, DatasetID: "kb1", ImageID: "kb1-img-a"}
	if got := e.owner(q); got != "d1" {
		t.Errorf("legacy route owner = %q; want d1", got)
	}
	q.DocID = "d1"
	if got := e.owner(q); got != "d1" {
		t.Errorf("document route owner = %q; want d1", got)
	}
	q.DocID = "d2"
	if got := e.owner(q); got != "" {
		t.Errorf("document route with another document's image = %q; want none", got)
	}
	// A row of another dataset never proves an image of this one.
	q = types.DocumentImageOwner{IndexName: index, DatasetID: "kb1", ImageID: "kb1-img-c"}
	if got := e.owner(q); got != "" {
		t.Errorf("image of another dataset's row = %q; want none", got)
	}
	q.ImageID = "kb1-img-absent"
	if got := e.owner(q); got != "" {
		t.Errorf("unknown image = %q; want none", got)
	}
}

// visionPoint writes one point of a vision collection (kb_id optional).
func (e *rc736Env) visionCollection(name string, payloads ...map[string]any) {
	e.t.Helper()
	e.collection(name)
	e.upsert(name, 1, payloads...)
}

// I2: an image that only a vision point names is found through the dataset's
// vision collection at a generation the request names.
func TestRC736I2_VisionOnlyImage(t *testing.T) {
	e := newRC736Env(t)
	tenant := e.tenant("i2")
	index := e.collection("ragflow_" + tenant)
	e.upsert(index, 1, rc736Row("kb1", "d1", "c1", map[string]any{"img_id": "kb1-text"}))
	vision, err := VisionName(tenant, "kb1", 2)
	if err != nil {
		t.Fatal(err)
	}
	e.visionCollection(vision, map[string]any{"kb_id": "kb1", "doc_id": "d1", "img_id": "kb1-page-1"})
	q := types.DocumentImageOwner{IndexName: index, DatasetID: "kb1", ImageID: "kb1-page-1", DocID: "d1", Generations: []int64{2}}
	if got := e.owner(q); got != "d1" {
		t.Errorf("vision-only image owner = %q; want d1", got)
	}
	q.Generations = []int64{0}
	if got := e.owner(q); got != "" {
		t.Errorf("image of an unnamed generation = %q; want none", got)
	}
}

// I8s: a per-dataset vision collection that does not exist is skipped, and the
// legacy tenant-wide collection, whose point has no kb_id, is read next.
func TestRC736I8s_AbsentCollectionIsSkipped(t *testing.T) {
	e := newRC736Env(t)
	tenant := e.tenant("i8s")
	index := e.collection("ragflow_" + tenant)
	e.visionCollection(LegacyVisionName(tenant), map[string]any{"doc_id": "d1", "img_id": "kb1-legacy"})
	q := types.DocumentImageOwner{IndexName: index, DatasetID: "kb1", ImageID: "kb1-legacy", Generations: []int64{3}}
	if got := e.owner(q); got != "d1" {
		t.Errorf("legacy collection owner = %q; want d1", got)
	}
}

func (e *rc736Env) graph(index, kb string) *types.SearchResult {
	e.t.Helper()
	result, served, err := e.engine.DatasetGraph(context.Background(), types.DatasetGraphRow{IndexName: index, DatasetID: kb,
		Fields: []string{"content_with_weight", "type_kwd", "knowledge_graph_kwd"}})
	if err != nil || !served || result == nil {
		e.t.Fatalf("DatasetGraph = %v, served %v, %v", result, served, err)
	}
	return result
}

// G1: the graph row of the dataset is read, though plain rows come before it
// in scroll order; a dataset with plain rows only answers nothing.
func TestRC736G1_GraphRowOrNone(t *testing.T) {
	e := newRC736Env(t)
	graph := func(kb, content string) map[string]any {
		return map[string]any{"kb_id": kb, "doc_id": "d1", "id": "graph-" + kb, "knowledge_graph_kwd": "graph", "content_with_weight": content}
	}
	t.Run("seeded row", func(t *testing.T) {
		index := e.collection("ragflow_" + e.tenant("g1"))
		e.upsert(index, 1,
			rc736Row("kb1", "d1", "plain-1", nil),
			rc736Row("kb1", "d1", "plain-2", map[string]any{"knowledge_graph_kwd": "entity"}),
			rc736Row("kb2", "d2", "other", map[string]any{"knowledge_graph_kwd": "graph"}),
			graph("kb1", `{"nodes":[]}`),
		)
		got := e.graph(index, "kb1")
		if len(got.Chunks) != 1 || got.Chunks[0]["content_with_weight"] != `{"nodes":[]}` || got.Chunks[0]["knowledge_graph_kwd"] != "graph" {
			t.Fatalf("chunks %v; want the graph row of kb1", got.Chunks)
		}
		if _, ok := got.Chunks[0]["kb_id"]; ok {
			t.Errorf("row carries kb_id: %v", got.Chunks[0])
		}
	})
	t.Run("none", func(t *testing.T) {
		index := e.collection("ragflow_" + e.tenant("g1none"))
		e.upsert(index, 1, rc736Row("kb1", "d1", "plain-1", nil), rc736Row("kb1", "d1", "plain-2", nil))
		if got := e.graph(index, "kb1"); len(got.Chunks) != 0 {
			t.Fatalf("chunks %v; want none for plain rows only", got.Chunks)
		}
	})
}

// G2e: two graph rows answer one (prod's first row of the read).
func TestRC736G2e_TwoGraphRowsAnswerOne(t *testing.T) {
	e := newRC736Env(t)
	index := e.collection("ragflow_" + e.tenant("g2e"))
	graph := func(id, content string) map[string]any {
		return map[string]any{"kb_id": "kb1", "doc_id": "d1", "id": id, "knowledge_graph_kwd": "graph", "content_with_weight": content}
	}
	e.upsert(index, 1, graph("first", "first"), graph("second", "second"))
	got := e.graph(index, "kb1")
	if len(got.Chunks) != 1 || got.Chunks[0]["content_with_weight"] != "first" {
		t.Fatalf("chunks %v; want exactly the first graph row", got.Chunks)
	}
}
