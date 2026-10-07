package qdrant

import (
	"context"
	"fmt"
	"net/http"
	"reflect"
	"sort"
	"strings"
	"testing"
)

// fakeVision is an in-memory Qdrant that evaluates the must filters the
// lifecycle primitives send (match on payload keys and has_id), so a wrong
// scope changes what survives.
type fakeVision struct {
	collections map[string]map[string]map[string]any // collection -> point id -> payload
	calls       []string
}

func newFakeVision() *fakeVision {
	return &fakeVision{collections: map[string]map[string]map[string]any{}}
}

func (f *fakeVision) put(collection, id string, payload map[string]any) {
	if f.collections[collection] == nil {
		f.collections[collection] = map[string]map[string]any{}
	}
	f.collections[collection][id] = payload
}

func (f *fakeVision) matches(id string, payload map[string]any, filter any) bool {
	must, _ := filter.(map[string]any)["must"].([]any)
	for _, raw := range must {
		cond := raw.(map[string]any)
		if ids, ok := cond["has_id"].([]any); ok {
			found := false
			for _, want := range ids {
				found = found || fmt.Sprint(want) == id
			}
			if !found {
				return false
			}
			continue
		}
		if nested, ok := cond["must"]; ok {
			if !f.matches(id, payload, map[string]any{"must": nested}) {
				return false
			}
			continue
		}
		if payload[cond["key"].(string)] != cond["match"].(map[string]any)["value"] {
			return false
		}
	}
	return true
}

func (f *fakeVision) client(t *testing.T) *Client {
	return fixtureClient(t, f.handler(t))
}

func (f *fakeVision) handler(t *testing.T) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		parts := strings.Split(strings.TrimPrefix(r.URL.Path, "/collections/"), "/")
		name := parts[0]
		op := strings.Join(parts[1:], "/")
		f.calls = append(f.calls, r.Method+" "+name+" "+op)
		points := f.collections[name]
		switch op {
		case "exists":
			respond(w, map[string]any{"exists": points != nil})
		case "points/scroll":
			body := decode(t, r)
			var ids []string
			for id, payload := range points {
				if f.matches(id, payload, body["filter"]) {
					ids = append(ids, id)
				}
			}
			sort.Strings(ids)
			out := []map[string]any{}
			for _, id := range ids {
				p := map[string]any{"id": id}
				if body["with_payload"] == true {
					p["payload"] = points[id]
				} else if fields, ok := body["with_payload"].([]any); ok {
					sub := map[string]any{}
					for _, field := range fields {
						if v, ok := points[id][field.(string)]; ok {
							sub[field.(string)] = v
						}
					}
					p["payload"] = sub
				}
				out = append(out, p)
			}
			respond(w, map[string]any{"points": out, "next_page_offset": nil})
		case "points/delete":
			body := decode(t, r)
			for id, payload := range points {
				if f.matches(id, payload, body["filter"]) {
					delete(points, id)
				}
			}
			respond(w, map[string]any{"status": "completed"})
		case "points/payload":
			body := decode(t, r)
			for id, payload := range points {
				if f.matches(id, payload, body["filter"]) {
					for k, v := range body["payload"].(map[string]any) {
						payload[k] = v
					}
				}
			}
			respond(w, map[string]any{"status": "completed"})
		default:
			if r.Method == "DELETE" && op == "" {
				delete(f.collections, name)
				respond(w, true)
				return
			}
			t.Fatalf("unexpected request %s %s", r.Method, r.URL)
		}
	}
}

func (f *fakeVision) ids(collection string) []string {
	var ids []string
	for id := range f.collections[collection] {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	return ids
}

func seedVision(f *fakeVision) {
	// per-dataset collection: doc-1 (2 pages) and doc-2; legacy: doc-1 with and
	// without kb_id, doc-2 of another dataset.
	f.put("ragflow_t1_kb1_vision", "p1", map[string]any{"kb_id": "kb1", "doc_id": "doc-1", "img_id": "kb1-page1", "available_int": 1})
	f.put("ragflow_t1_kb1_vision", "p2", map[string]any{"kb_id": "kb1", "doc_id": "doc-1", "img_id": "kb1-page2", "display_img_id": "kb1-page2.d", "available_int": 1})
	f.put("ragflow_t1_kb1_vision", "p3", map[string]any{"kb_id": "kb1", "doc_id": "doc-2", "img_id": "kb1-other", "available_int": 1})
	f.put("ragflow_t1_vision", "l1", map[string]any{"kb_id": "kb1", "doc_id": "doc-1", "img_id": "kb1-legacy1", "available_int": 1})
	f.put("ragflow_t1_vision", "l2", map[string]any{"doc_id": "doc-1", "img_id": "kb1-legacy2", "available_int": 1})
	f.put("ragflow_t1_vision", "l3", map[string]any{"kb_id": "kb9", "doc_id": "doc-9", "img_id": "kb9-x", "available_int": 1})
}

func TestDeleteVisionDocumentPointsCoversBothCollections(t *testing.T) {
	f := newFakeVision()
	seedVision(f)
	n, err := f.client(t).DeleteVisionDocumentPoints(context.Background(), "t1", "kb1", "doc-1")
	if err != nil {
		t.Fatal(err)
	}
	if n != 4 {
		t.Fatalf("deleted %d points, want 4", n)
	}
	if got := f.ids("ragflow_t1_kb1_vision"); !reflect.DeepEqual(got, []string{"p3"}) {
		t.Fatalf("per-dataset survivors %v, want only the other document's p3", got)
	}
	// l2 has no kb_id: only the doc_id-only delete reaches it; l3 is another document.
	if got := f.ids("ragflow_t1_vision"); !reflect.DeepEqual(got, []string{"l3"}) {
		t.Fatalf("legacy survivors %v, want only l3", got)
	}
}

func TestDeleteVisionDocumentPointsSkipsMissingCollections(t *testing.T) {
	f := newFakeVision()
	n, err := f.client(t).DeleteVisionDocumentPoints(context.Background(), "t1", "kb1", "doc-1")
	if err != nil || n != 0 {
		t.Fatalf("n=%d err=%v", n, err)
	}
	for _, call := range f.calls {
		if !strings.HasSuffix(call, " exists") {
			t.Fatalf("a missing collection must only be probed: %v", f.calls)
		}
	}
}

func TestDeleteLegacyDocumentPointsIsDocScopedAndLegacyOnly(t *testing.T) {
	f := newFakeVision()
	seedVision(f)
	c := f.client(t)
	if n, err := c.DeleteLegacyDocumentPoints(context.Background(), "t1", "doc-1"); err != nil || n != 2 {
		t.Fatalf("n=%d err=%v", n, err)
	}
	if len(f.ids("ragflow_t1_kb1_vision")) != 3 {
		t.Fatal("the per-dataset collection must not be touched")
	}
	if _, err := c.DeleteLegacyDocumentPoints(context.Background(), "t1", ""); err == nil {
		t.Fatal("an empty doc_id must be refused: it would match everything")
	}
	if _, err := c.DeleteLegacyDocumentPoints(context.Background(), "bad/tenant", "doc-1"); err == nil {
		t.Fatal("an invalid tenant must be refused")
	}
}

func TestDeleteVisionDocumentPointsFailsWhenPointsRemain(t *testing.T) {
	f := newFakeVision()
	seedVision(f)
	delete(f.collections, "ragflow_t1_vision") // only the per-dataset collection can fail the verify
	// Use the fake for reads, but drop delete effects.
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		if strings.HasSuffix(r.URL.Path, "points/delete") {
			respond(w, map[string]any{"status": "completed"})
			return
		}
		f.handler(t)(w, r)
	})
	if _, err := c.DeleteVisionDocumentPoints(context.Background(), "t1", "kb1", "doc-1"); err == nil || !strings.Contains(err.Error(), "remain") {
		t.Fatalf("surviving points must fail the delete, got %v", err)
	}
}

func TestVisionDocumentImageIDsReadsBothCollections(t *testing.T) {
	f := newFakeVision()
	seedVision(f)
	got, err := f.client(t).VisionDocumentImageIDs(context.Background(), "t1", "kb1", "doc-1")
	if err != nil {
		t.Fatal(err)
	}
	sort.Strings(got)
	want := []string{"kb1-legacy1", "kb1-legacy2", "kb1-page1", "kb1-page2", "kb1-page2.d"}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("image ids %v, want %v", got, want)
	}
}

func TestDropDatasetVisionDropsOwnCollectionAndLegacyPoints(t *testing.T) {
	f := newFakeVision()
	seedVision(f)
	if err := f.client(t).DropDatasetVision(context.Background(), "t1", "kb1"); err != nil {
		t.Fatal(err)
	}
	if _, ok := f.collections["ragflow_t1_kb1_vision"]; ok {
		t.Fatal("per-dataset collection must be dropped")
	}
	if got := f.ids("ragflow_t1_vision"); !reflect.DeepEqual(got, []string{"l2", "l3"}) {
		// l2 carries no kb_id: the fork's delete({"kb_id": kb}) cannot reach it either.
		t.Fatalf("legacy survivors %v, want l2 (no kb_id) and l3 (another dataset)", got)
	}
}

func TestSetVisionDocAvailabilityBothDirections(t *testing.T) {
	f := newFakeVision()
	seedVision(f)
	c := f.client(t)
	avail := func(collection, id string) any { return f.collections[collection][id]["available_int"] }
	if err := c.SetVisionDocAvailability(context.Background(), "t1", "kb1", "doc-1", 0); err != nil {
		t.Fatal(err)
	}
	for _, p := range [][2]string{{"ragflow_t1_kb1_vision", "p1"}, {"ragflow_t1_kb1_vision", "p2"}, {"ragflow_t1_vision", "l1"}, {"ragflow_t1_vision", "l2"}} {
		if avail(p[0], p[1]) != float64(0) && avail(p[0], p[1]) != 0 {
			t.Fatalf("%v not disabled: %v", p, avail(p[0], p[1]))
		}
	}
	for _, p := range [][2]string{{"ragflow_t1_kb1_vision", "p3"}, {"ragflow_t1_vision", "l3"}} {
		if fmt.Sprint(avail(p[0], p[1])) != "1" {
			t.Fatalf("%v of another document changed: %v", p, avail(p[0], p[1]))
		}
	}
	if err := c.SetVisionDocAvailability(context.Background(), "t1", "kb1", "doc-1", 1); err != nil {
		t.Fatal(err)
	}
	for _, p := range [][2]string{{"ragflow_t1_kb1_vision", "p1"}, {"ragflow_t1_kb1_vision", "p2"}, {"ragflow_t1_vision", "l1"}, {"ragflow_t1_vision", "l2"}} {
		if fmt.Sprint(avail(p[0], p[1])) != "1" {
			t.Fatalf("%v not re-enabled: %v", p, avail(p[0], p[1]))
		}
	}
	if err := c.SetVisionDocAvailability(context.Background(), "t1", "kb1", "doc-1", 2); err == nil {
		t.Fatal("only 0 and 1 are availabilities")
	}
	if err := c.SetVisionDocAvailability(context.Background(), "t1", "kb1", "", 1); err == nil {
		t.Fatal("an empty doc_id must be refused")
	}
}

func TestSetVisionDocAvailabilityWritesPayloadOnly(t *testing.T) {
	f := newFakeVision()
	seedVision(f)
	var paths []string
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		paths = append(paths, r.Method+" "+r.URL.Path+"?"+r.URL.RawQuery)
		f.handler(t)(w, r)
	})
	if err := c.SetVisionDocAvailability(context.Background(), "t1", "kb1", "doc-1", 0); err != nil {
		t.Fatal(err)
	}
	for _, p := range paths {
		if strings.Contains(p, "/exists") {
			continue
		}
		if p != "POST /collections/ragflow_t1_kb1_vision/points/payload?wait=true" && p != "POST /collections/ragflow_t1_vision/points/payload?wait=true" {
			t.Fatalf("unexpected write %s: availability must be a waited payload write only", p)
		}
	}
}

func TestSetVisionDocAvailabilityPropagatesFailure(t *testing.T) {
	f := newFakeVision()
	seedVision(f)
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		if strings.HasSuffix(r.URL.Path, "points/payload") {
			http.Error(w, "boom", http.StatusInternalServerError)
			return
		}
		f.handler(t)(w, r)
	})
	if err := c.SetVisionDocAvailability(context.Background(), "t1", "kb1", "doc-1", 0); err == nil {
		t.Fatal("a failed payload write must be an error")
	}
}

func TestDeleteLegacyDocumentPointsFailsWhenPointsRemain(t *testing.T) {
	f := newFakeVision()
	seedVision(f)
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		if strings.HasSuffix(r.URL.Path, "points/delete") {
			respond(w, map[string]any{"status": "completed"}) // acknowledged, nothing deleted
			return
		}
		f.handler(t)(w, r)
	})
	if _, err := c.DeleteLegacyDocumentPoints(context.Background(), "t1", "doc-1"); err == nil || !strings.Contains(err.Error(), "remain") {
		t.Fatalf("surviving legacy points must fail the delete, got %v", err)
	}
}

func TestDeleteLegacyDatasetPointsKeepsTheSharedCollectionAndOtherDatasets(t *testing.T) {
	f := newFakeVision()
	seedVision(f)
	if n, err := f.client(t).DeleteLegacyDatasetPoints(context.Background(), "t1", "kb1"); err != nil || n != 1 {
		t.Fatalf("n=%d err=%v", n, err)
	}
	if got := f.ids("ragflow_t1_vision"); !reflect.DeepEqual(got, []string{"l2", "l3"}) {
		t.Fatalf("legacy survivors %v", got)
	}
	if _, err := f.client(t).DeleteLegacyDatasetPoints(context.Background(), "t1", ""); err == nil {
		t.Fatal("an empty dataset id must be refused")
	}
}
