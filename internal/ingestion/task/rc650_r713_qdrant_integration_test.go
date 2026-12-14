//go:build integration

package task

import (
	"encoding/json"
	"fmt"
	"net/http"
	"reflect"
	"strings"
	"testing"
)

// RC-650 R713 on the lab's qdrant-go: the dirty compile of a fork document that ends in
// the empty exit (no wiki template to compile with, or no source to compile from) must
// finish on the compile view (nil, one publish), not on the router, whose bounded engine
// refuses a fork dataset's read. Where the compile collection does not exist, the exit
// creates nothing. P4 and P5 are the withdrawn binding after a compile: the compiled rows
// go. The cited X6 P2q covers the bound, all-sources-off case on a present collection.

const r713Refusal = "fork datasets are retrieved through POST /api/v1/retrieval"

func r713Page(id string) map[string]any {
	return map[string]any{"id": id, "doc_id": "x6q-doc", "type_kwd": "wiki_page", "compile_kwd": "wiki", "available_int": 0,
		"slug_kwd": "entity/" + id, "content_with_weight": "an earlier generation"}
}

func r713State() map[string]any {
	return map[string]any{"id": "r713-state", "doc_id": "wiki_map_active:x6q-doc", "type_kwd": "wiki_map_active", "compile_kwd": "wiki",
		"scope_kwd": "doc", "source_doc_ids": []string{"x6q-doc"}, "available_int": 0, "content_with_weight": `{"plan":[],"chunks":{}}`}
}

func (f *x6qFix) compileCollectionCode() int {
	code, _ := f.env.raw(http.MethodGet, "/collections/"+f.env.compile(f.kb), nil)
	return code
}

func (f *x6qFix) requireAbsentCompileCollection(t *testing.T, when string) {
	t.Helper()
	if code := f.compileCollectionCode(); code != http.StatusNotFound {
		t.Fatalf("compile collection %s answers %d %s, want 404", f.env.compile(f.kb), code, when)
	}
}

// r713Snapshot is every point of a collection (id, payload and vectors) keyed by id, with
// the exact point count.
type r713Snapshot struct {
	count  int
	points map[string]any
}

func (e *x1bEnv) r713Snapshot(collection string) r713Snapshot {
	e.t.Helper()
	code, body := e.raw(http.MethodPost, "/collections/"+collection+"/points/count", map[string]any{"exact": true})
	if code/100 != 2 {
		e.t.Fatalf("count %s = %d %s", collection, code, body)
	}
	var counted struct {
		Result struct {
			Count int `json:"count"`
		} `json:"result"`
	}
	if err := json.Unmarshal(body, &counted); err != nil {
		e.t.Fatal(err)
	}
	code, body = e.raw(http.MethodPost, "/collections/"+collection+"/points/scroll",
		map[string]any{"limit": counted.Result.Count + 1, "with_payload": true, "with_vector": true})
	if code/100 != 2 {
		e.t.Fatalf("scroll %s = %d %s", collection, code, body)
	}
	var out struct {
		Result struct {
			Points []map[string]any `json:"points"`
			Next   any              `json:"next_page_offset"`
		} `json:"result"`
	}
	if err := json.Unmarshal(body, &out); err != nil {
		e.t.Fatal(err)
	}
	points := map[string]any{}
	for _, p := range out.Result.Points {
		points[fmt.Sprint(p["id"])] = p
	}
	if out.Result.Next != nil || len(points) != counted.Result.Count {
		e.t.Fatalf("scroll %s returned %d points (next %v), count says %d", collection, len(points), out.Result.Next, counted.Result.Count)
	}
	return r713Snapshot{count: counted.Result.Count, points: points}
}

// requireDecoy requires the document's source rows in the tenant collection and returns
// the whole collection.
func (f *x6qFix) requireDecoy(t *testing.T) r713Snapshot {
	t.Helper()
	for id, row := range f.tenantRows() {
		if row == nil {
			t.Fatalf("source row %s is absent before the action", id)
		}
	}
	return f.env.r713Snapshot(f.env.base)
}

// r713Run drives the dirty compile of the document and asserts the end shared by every
// cell: nil, one publish, every point of the tenant collection byte-equal.
func r713Run(t *testing.T, f *x6qFix, tenantBefore r713Snapshot) {
	t.Helper()
	if err := compileDirtyWikiDocument(t.Context(), f.req); err != nil {
		t.Fatalf("compileDirtyWikiDocument: %v", err)
	}
	if f.pub.calls != 1 {
		t.Fatalf("publishes = %d, want 1", f.pub.calls)
	}
	if after := f.env.r713Snapshot(f.env.base); !reflect.DeepEqual(tenantBefore, after) {
		t.Fatalf("the tenant collection changed: before %v, after %v", tenantBefore, after)
	}
}

func r713AbsentCell(t *testing.T, kb string, o x6qOpts, off ...string) {
	t.Helper()
	o.noCompile = true
	f := x6qSetupWith(t, kb, o)
	for _, id := range off {
		f.switchOff(t, id)
	}
	f.requireAbsentCompileCollection(t, "before")
	tenantBefore := f.requireDecoy(t)
	r713Run(t, f, tenantBefore)
	f.requireAbsentCompileCollection(t, "after: the empty exit created it")
}

func TestRC650R713P1_UnboundNeverCompiledEndsOnTheView(t *testing.T) {
	r713AbsentCell(t, "r713p1", x6qOpts{noGroup: true})
}

func TestRC650R713P2_DocumentOffEndsOnTheView(t *testing.T) {
	r713AbsentCell(t, "r713p2", x6qOpts{docStatus: "0"})
}

func TestRC650R713P3_AllSourcesOffEndsOnTheView(t *testing.T) {
	r713AbsentCell(t, "r713p3", x6qOpts{}, "x6q-s1", "x6q-s2", "x6q-s3")
}

func TestRC650R713P6_NoWikiTemplateEndsOnTheView(t *testing.T) {
	r713AbsentCell(t, "r713p6", x6qOpts{templateOf: "graph"})
}

func r713PresentCell(t *testing.T, kb string, o x6qOpts) {
	t.Helper()
	f := x6qSetupWith(t, kb, o, r713Page("r713-old-1"), r713Page("r713-old-2"), r713State())
	ids := []string{"r713-old-1", "r713-old-2", "r713-state"}
	for _, id := range ids {
		if f.env.payload(f.env.compile(kb), id) == nil {
			t.Fatalf("compiled row %s is absent before the action", id)
		}
	}
	tenantBefore := f.requireDecoy(t)
	r713Run(t, f, tenantBefore)
	for _, id := range ids {
		f.env.assertGone(kb, id)
	}
}

func TestRC650R713P4_WithdrawnBindingDeletesTheCompiledRows(t *testing.T) {
	r713PresentCell(t, "r713p4", x6qOpts{noGroup: true})
}

func TestRC650R713P5_DocumentOffDeletesTheCompiledRows(t *testing.T) {
	r713PresentCell(t, "r713p5", x6qOpts{docStatus: "0"})
}

// Control: with the router as the compile store (the shape before the view) the same
// exit as P1 reaches the bounded engine and fails on its refusal. A nil here means P1
// does not bite.
func TestRC650R713K_RouterAsCompileStoreIsRefused(t *testing.T) {
	f := x6qSetupWith(t, "r713k", x6qOpts{noGroup: true, noCompile: true})
	kcWiringDeps.Engine = f.env.router
	err := compileDirtyWikiDocument(t.Context(), f.req)
	if err == nil {
		t.Fatal("compileDirtyWikiDocument returned nil on the router: P1 does not bite")
	}
	if !strings.Contains(err.Error(), r713Refusal) {
		t.Fatalf("error = %v, want the bounded engine's refusal %q", err, r713Refusal)
	}
	if f.pub.calls != 0 {
		t.Fatalf("publishes = %d, want 0 on a refused compile", f.pub.calls)
	}
}
