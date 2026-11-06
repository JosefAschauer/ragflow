package qdrant

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"reflect"
	"sort"
	"strings"
	"testing"
)

// memQdrant is a stateful double of one text collection: scroll, set_payload
// and delete evaluate the request filter (must, has_id, key match value/any)
// against stored points, so a write lands only where its filter matches.
// Writes by bare point ids are refused: the detach must always filter.
type memQdrant struct {
	t       *testing.T
	exists  bool
	points  map[int]map[string]any
	sticky  map[int]bool // points a delete does not remove
	calls   []wireCall
	fenced  []string
	fence   error
	onWrite func(route string) // runs before the first payload or delete write
}

func newMemEngine(t *testing.T) (*DocEngine, *memQdrant) {
	t.Helper()
	m := &memQdrant{t: t, exists: true, points: map[int]map[string]any{}, sticky: map[int]bool{}}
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
		m.calls = append(m.calls, call)
		respond(w, m.serve(call))
	})
	return NewDocEngine(c, func(_ context.Context, collection string) error {
		m.fenced = append(m.fenced, collection)
		return m.fence
	}), m
}

func (m *memQdrant) put(id int, payload map[string]any) { m.points[id] = payload }

func (m *memQdrant) serve(c wireCall) any {
	switch c.Route {
	case "GET /collections/ragflow_t1/exists":
		return map[string]any{"exists": m.exists}
	case "POST /collections/ragflow_t1/points/scroll":
		return m.scroll(c.Body)
	case "POST /collections/ragflow_t1/points/payload", "POST /collections/ragflow_t1/points/delete":
		if c.Query != "wait=true" {
			m.t.Errorf("%s without wait=true: %q", c.Route, c.Query)
		}
		if _, bare := c.Body["points"]; bare || c.Body["filter"] == nil {
			m.t.Errorf("%s by bare point ids: %s", c.Route, c.Raw)
			return map[string]any{"status": "completed"}
		}
		if m.onWrite != nil {
			hook := m.onWrite
			m.onWrite = nil
			hook(c.Route)
		}
		filter := c.Body["filter"].(map[string]any)
		for _, id := range m.sortedIDs() {
			if !matches(filter, id, m.points[id]) {
				continue
			}
			if strings.HasSuffix(c.Route, "/payload") {
				for k, v := range c.Body["payload"].(map[string]any) {
					m.points[id][k] = v
				}
			} else if !m.sticky[id] {
				delete(m.points, id)
			}
		}
		return map[string]any{"status": "completed"}
	}
	m.t.Errorf("unexpected request %s %s", c.Route, c.Raw)
	return nil
}

func (m *memQdrant) sortedIDs() []int {
	ids := make([]int, 0, len(m.points))
	for id := range m.points {
		ids = append(ids, id)
	}
	sort.Ints(ids)
	return ids
}

// scroll pages in id order; the offset is the first id of the next page.
func (m *memQdrant) scroll(body map[string]any) any {
	filter, _ := body["filter"].(map[string]any)
	limit := int(body["limit"].(float64))
	start := -1
	if off, ok := body["offset"].(float64); ok {
		start = int(off)
	}
	var out []any
	var next any
	for _, id := range m.sortedIDs() {
		if id < start || !matches(filter, id, m.points[id]) {
			continue
		}
		if len(out) == limit {
			next = id
			break
		}
		payload := map[string]any{}
		if fields, ok := body["with_payload"].([]any); ok {
			for _, f := range fields {
				if v, ok := m.points[id][f.(string)]; ok {
					payload[f.(string)] = v
				}
			}
		} else {
			payload = m.points[id]
		}
		out = append(out, point(id, payload))
	}
	return map[string]any{"points": out, "next_page_offset": next}
}

func matches(cond map[string]any, id int, payload map[string]any) bool {
	if must, ok := cond["must"].([]any); ok {
		for _, sub := range must {
			if !matches(sub.(map[string]any), id, payload) {
				return false
			}
		}
		return true
	}
	if ids, ok := cond["has_id"].([]any); ok {
		for _, want := range ids {
			if want == float64(id) {
				return true
			}
		}
		return false
	}
	key, _ := cond["key"].(string)
	match, _ := cond["match"].(map[string]any)
	if key == "" || match == nil {
		panic(fmt.Sprintf("memQdrant: unsupported condition %v", cond))
	}
	var wants []any
	if v, ok := match["value"]; ok {
		wants = []any{v}
	} else {
		wants = match["any"].([]any)
	}
	values, isList := payload[key].([]any)
	if !isList {
		values = []any{payload[key]}
	}
	for _, v := range values {
		for _, w := range wants {
			if v == w {
				return true
			}
		}
	}
	return false
}

func (m *memQdrant) writes() []wireCall {
	var out []wireCall
	for _, c := range m.calls {
		if strings.HasSuffix(c.Route, "/payload") || strings.HasSuffix(c.Route, "/delete") {
			out = append(out, c)
		}
	}
	return out
}

func (m *memQdrant) scrolls() []wireCall {
	var out []wireCall
	for _, c := range m.calls {
		if strings.HasSuffix(c.Route, "/scroll") {
			out = append(out, c)
		}
	}
	return out
}

// assertScopedByIDs checks that a write's filter is kb_id = kb ∧ has_id ids.
func assertScopedByIDs(t *testing.T, c wireCall, kb string, ids ...int) {
	t.Helper()
	wantIDs := make([]any, len(ids))
	for i, id := range ids {
		wantIDs[i] = id
	}
	assertJSON(t, c.Route+" filter", c.Body["filter"], map[string]any{"must": []any{kbCond(kb), map[string]any{"has_id": wantIDs}}})
}

// forkOwnerFields is the fork's owner-field tuple (document_service.py:966).
var forkOwnerFields = []string{"source_doc_ids", "source_id", "doc_ids_kwd"}

func TestDetachDeletesSoleOwnedRowsOfEveryOwnerField(t *testing.T) {
	for _, field := range forkOwnerFields {
		t.Run(field, func(t *testing.T) {
			e, m := newMemEngine(t)
			m.put(1, map[string]any{"id": "r1", "kb_id": "kb1", field: []any{"docA"}})
			m.put(2, map[string]any{"id": "r2", "kb_id": "kb1", field: "docA"})            // scalar owner
			m.put(3, map[string]any{"id": "r3", "kb_id": "kb1", field: []any{"docA", ""}}) // falsy owner dropped
			m.put(4, map[string]any{"id": "r4", "kb_id": "kb1", field: []any{"docA", "docA"}})
			if err := e.DetachDocumentOwner(context.Background(), textCollection, "kb1", "docA"); err != nil {
				t.Fatal(err)
			}
			if len(m.points) != 0 {
				t.Fatalf("sole-owned rows left: %v", m.points)
			}
			w := m.writes()
			if len(w) != 1 || w[0].Route != "POST /collections/ragflow_t1/points/delete" {
				t.Fatalf("writes: %v", w)
			}
			assertScopedByIDs(t, w[0], "kb1", 1, 2, 3, 4)
			var verified []string
			for _, s := range m.scrolls() {
				if s.Body["limit"] == float64(1) {
					must := s.Body["filter"].(map[string]any)["must"].([]any)
					verified = append(verified, must[1].(map[string]any)["key"].(string))
				}
			}
			if !reflect.DeepEqual(verified, forkOwnerFields) {
				t.Fatalf("verification per field: %v", verified)
			}
		})
	}
}

func TestDetachRewritesSharedRowsToTheRemainingOwners(t *testing.T) {
	e, m := newMemEngine(t)
	m.put(1, map[string]any{"id": "r1", "kb_id": "kb1", "source_doc_ids": []any{"docA", "docB"}, "content_with_weight": "kept"})
	m.put(2, map[string]any{"id": "r2", "kb_id": "kb1", "doc_ids_kwd": []any{"docB", "docA", "docC", "docB"}})
	m.put(3, map[string]any{"id": "r3", "kb_id": "kb1", "source_id": []any{"docA", "", "docB"}})
	if err := e.DetachDocumentOwner(context.Background(), textCollection, "kb1", "docA"); err != nil {
		t.Fatal(err)
	}
	assertJSON(t, "rows", m.points, map[int]map[string]any{
		1: {"id": "r1", "kb_id": "kb1", "source_doc_ids": []any{"docB"}, "content_with_weight": "kept"},
		2: {"id": "r2", "kb_id": "kb1", "doc_ids_kwd": []any{"docB", "docC", "docB"}},
		3: {"id": "r3", "kb_id": "kb1", "source_id": []any{"docB"}},
	})
	w := m.writes()
	if len(w) != 3 {
		t.Fatalf("writes: %v", w)
	}
	for i, id := range []int{1, 3, 2} { // field order source_doc_ids, source_id, doc_ids_kwd
		if w[i].Route != "POST /collections/ragflow_t1/points/payload" {
			t.Fatalf("write %d: %s", i, w[i].Route)
		}
		assertScopedByIDs(t, w[i], "kb1", id)
	}
}

func TestDetachLeavesOtherDatasetsAndOwnersUntouched(t *testing.T) {
	e, m := newMemEngine(t)
	m.put(1, map[string]any{"id": "r1", "kb_id": "kb2", "source_doc_ids": []any{"docA"}})
	m.put(2, map[string]any{"id": "r2", "kb_id": "kb1", "source_doc_ids": []any{"docB"}})
	m.put(3, map[string]any{"id": "r3", "kb_id": "kb1", "source_doc_ids": []any{"docA"}})
	if err := e.DetachDocumentOwner(context.Background(), textCollection, "kb1", "docA"); err != nil {
		t.Fatal(err)
	}
	assertJSON(t, "rows", m.points, map[int]map[string]any{
		1: {"id": "r1", "kb_id": "kb2", "source_doc_ids": []any{"docA"}},
		2: {"id": "r2", "kb_id": "kb1", "source_doc_ids": []any{"docB"}},
	})
	for _, c := range m.calls[1:] {
		must := c.Body["filter"].(map[string]any)["must"].([]any)
		assertJSON(t, c.Route+" scope", must[0], kbCond("kb1"))
	}
}

// §10.1 row 3: a build wipe deletes a vg1 row between the detach scroll and
// its rewrite; the filtered rewrite matches nothing and the row stays deleted.
func TestDetachRewriteCannotResurrectAWipedRow(t *testing.T) {
	e, m := newMemEngine(t)
	m.put(1, map[string]any{"id": "vg-edge", "kb_id": "kb1", "source_id": []any{"docA", "docB"}, "visual_graph_kwd": "vg1"})
	m.put(2, map[string]any{"id": "r2", "kb_id": "kb1", "source_id": []any{"docA", "docC"}})
	wiped := false
	m.onWrite = func(string) {
		for id, p := range m.points {
			if p["visual_graph_kwd"] == "vg1" {
				delete(m.points, id)
				wiped = true
			}
		}
	}
	if err := e.DetachDocumentOwner(context.Background(), textCollection, "kb1", "docA"); err != nil {
		t.Fatal(err)
	}
	if !wiped {
		t.Fatal("the wipe did not run between the scroll and the rewrite")
	}
	assertJSON(t, "rows", m.points, map[int]map[string]any{2: {"id": "r2", "kb_id": "kb1", "source_id": []any{"docC"}}})
	w := m.writes()
	if len(w) != 2 {
		t.Fatalf("writes: %v", w)
	}
	assertScopedByIDs(t, w[0], "kb1", 1)
	assertJSON(t, "rewrite payload", w[0].Body["payload"], map[string]any{"source_id": []any{"docB"}})
}

func TestDetachReadsEveryPageBeforeWriting(t *testing.T) {
	e, m := newMemEngine(t)
	const n = 1001 // the fork's page_size 1000, plus one
	for id := 1; id <= n; id++ {
		m.put(id, map[string]any{"id": fmt.Sprintf("r%d", id), "kb_id": "kb1", "doc_ids_kwd": []any{"docA"}})
	}
	m.put(n+1, map[string]any{"id": "shared", "kb_id": "kb1", "doc_ids_kwd": []any{"docA", "docB"}})
	if err := e.DetachDocumentOwner(context.Background(), textCollection, "kb1", "docA"); err != nil {
		t.Fatal(err)
	}
	assertJSON(t, "rows", m.points, map[int]map[string]any{n + 1: {"id": "shared", "kb_id": "kb1", "doc_ids_kwd": []any{"docB"}}})
	var pages []wireCall
	firstWrite := -1
	for i, c := range m.calls {
		if strings.HasSuffix(c.Route, "/scroll") {
			must := c.Body["filter"].(map[string]any)["must"].([]any)
			if must[1].(map[string]any)["key"] == "doc_ids_kwd" && c.Body["limit"] != float64(1) {
				pages = append(pages, c)
				if firstWrite >= 0 {
					t.Fatalf("scroll page after a write")
				}
			}
		} else if firstWrite < 0 && (strings.HasSuffix(c.Route, "/payload") || strings.HasSuffix(c.Route, "/delete")) {
			firstWrite = i
		}
	}
	if len(pages) != 2 || pages[0].Body["limit"] != float64(1000) || pages[1].Body["offset"] != float64(1001) {
		t.Fatalf("pages: %v", pages)
	}
	deletes := 0
	for _, w := range m.writes() {
		if strings.HasSuffix(w.Route, "/delete") {
			deletes++
			if ids := w.Body["filter"].(map[string]any)["must"].([]any)[1].(map[string]any)["has_id"].([]any); len(ids) > scrollBatchSize {
				t.Fatalf("delete slice of %d ids", len(ids))
			}
		}
	}
	if deletes != 4 { // 1,001 ids in 256-id slices
		t.Fatalf("deletes: %d", deletes)
	}
}

func TestDetachFailsWhenARowSurvivesVerification(t *testing.T) {
	e, m := newMemEngine(t)
	m.put(1, map[string]any{"id": "r1", "kb_id": "kb1", "source_id": "docA"})
	m.sticky[1] = true
	err := e.DetachDocumentOwner(context.Background(), textCollection, "kb1", "docA")
	if err == nil || !strings.Contains(err.Error(), "source_id=docA") {
		t.Fatalf("surviving row must fail the detach: %v", err)
	}
}

func TestDetachAndWipeGuardsBeforeWriting(t *testing.T) {
	ctx := context.Background()
	e, m := newMemEngine(t)
	m.exists = false
	if err := e.DetachDocumentOwner(ctx, textCollection, "kb1", "docA"); err != nil || len(m.calls) != 1 {
		t.Fatalf("missing collection detach: err=%v calls=%v", err, m.calls)
	}
	if err := e.WipeVisualGraph(ctx, textCollection, "kb1"); err != nil || len(m.calls) != 2 {
		t.Fatalf("missing collection wipe: err=%v calls=%v", err, m.calls)
	}
	m.calls = nil
	for _, err := range []error{
		e.DetachDocumentOwner(ctx, textCollection, "", "docA"),
		e.DetachDocumentOwner(ctx, textCollection, "kb1", " "),
		e.WipeVisualGraph(ctx, textCollection, ""),
	} {
		if !errors.Is(err, ErrScope) {
			t.Fatalf("empty scope: %v", err)
		}
	}
	for _, err := range []error{
		e.DetachDocumentOwner(ctx, "ragflow_t1_kb1_vision", "kb1", "docA"),
		e.WipeVisualGraph(ctx, metaCollection, "kb1"),
	} {
		if !errors.Is(err, ErrUnsupported) {
			t.Fatalf("non-text collection: %v", err)
		}
	}
	if len(m.calls) != 0 {
		t.Fatalf("refusals reached HTTP: %v", m.calls)
	}

	fenced := errors.New("fenced")
	m.exists = true
	m.fence = fenced
	m.put(1, map[string]any{"id": "r1", "kb_id": "kb1", "source_id": "docA", "visual_graph_kwd": "vg1"})
	m.fenced = nil
	if err := e.DetachDocumentOwner(ctx, textCollection, "kb1", "docA"); !errors.Is(err, fenced) {
		t.Fatalf("fenced detach: %v", err)
	}
	if err := e.WipeVisualGraph(ctx, textCollection, "kb1"); !errors.Is(err, fenced) {
		t.Fatalf("fenced wipe: %v", err)
	}
	if len(m.calls) != 0 || !reflect.DeepEqual(m.fenced, []string{textCollection, textCollection}) {
		t.Fatalf("fence: calls=%v fenced=%v", m.calls, m.fenced)
	}
}

func TestWipeVisualGraphDeletesOnlyTheDatasetsMarkedRows(t *testing.T) {
	e, m := newMemEngine(t)
	m.put(1, map[string]any{"id": "vg1-node", "kb_id": "kb1", "visual_graph_kwd": "vg1"})
	m.put(2, map[string]any{"id": "vg1-edge", "kb_id": "kb1", "visual_graph_kwd": []any{"vg1"}})
	m.put(3, map[string]any{"id": "graphrag", "kb_id": "kb1", "knowledge_graph_kwd": "entity"})
	m.put(4, map[string]any{"id": "other-kb", "kb_id": "kb2", "visual_graph_kwd": "vg1"})
	if err := e.WipeVisualGraph(context.Background(), textCollection, "kb1"); err != nil {
		t.Fatal(err)
	}
	if got := m.sortedIDs(); !reflect.DeepEqual(got, []int{3, 4}) {
		t.Fatalf("rows left: %v", got)
	}
	w := m.writes()
	if len(w) != 1 {
		t.Fatalf("writes: %v", w)
	}
	marker := map[string]any{"key": "visual_graph_kwd", "match": map[string]any{"value": "vg1"}}
	assertJSON(t, "wipe filter", w[0].Body["filter"], map[string]any{"must": []any{kbCond("kb1"),
		map[string]any{"must": []any{map[string]any{"has_id": []any{1, 2}}, marker}}}})
	last := m.calls[len(m.calls)-1]
	if !strings.HasSuffix(last.Route, "/scroll") || last.Body["limit"] != float64(1) {
		t.Fatalf("no verification after the wipe: %v", last)
	}
	assertJSON(t, "verify filter", last.Body["filter"], map[string]any{"must": []any{kbCond("kb1"), marker}})
}

func TestWipeVisualGraphFailsWhenARowSurvives(t *testing.T) {
	e, m := newMemEngine(t)
	m.put(1, map[string]any{"id": "vg1-node", "kb_id": "kb1", "visual_graph_kwd": "vg1"})
	m.sticky[1] = true
	if err := e.WipeVisualGraph(context.Background(), textCollection, "kb1"); err == nil || !strings.Contains(err.Error(), "wipe left") {
		t.Fatalf("surviving row must fail the wipe: %v", err)
	}
}

func TestRemainingOwnersIsPythonTruthy(t *testing.T) {
	for _, tc := range []struct {
		raw  any
		want []any
	}{
		{"docA", []any{}},
		{nil, []any{}},
		{"docB", []any{"docB"}},
		{[]any{json.Number("0"), json.Number("7"), false, nil, "", "docA", "docB"}, []any{json.Number("7"), "docB"}},
	} {
		if got := remainingOwners(tc.raw, "docA"); !reflect.DeepEqual(got, tc.want) {
			t.Fatalf("remainingOwners(%v) = %v, want %v", tc.raw, got, tc.want)
		}
	}
}
