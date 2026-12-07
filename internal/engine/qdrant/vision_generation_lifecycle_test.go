package qdrant

import (
	"context"
	"errors"
	"net/http"
	"reflect"
	"sort"
	"strings"
	"testing"
)

// The vision lifecycle at an explicit generation (P-RC267 U6, design L1). A
// dataset's document has points in its g0, g3 and g17 collections and in the
// legacy tenant-wide one; a call at 17 acts on g17 and the legacy collection
// only.
const (
	genG0     = "ragflow_t1_kb1_vision"
	genG3     = "ragflow_t1_kb1_g3_vision"
	genG17    = "ragflow_t1_kb1_g17_vision"
	genLegacy = "ragflow_t1_vision"
)

func seedGenerations(f *fakeVision, collections ...string) {
	for _, c := range collections {
		f.put(c, "a-"+c, map[string]any{"kb_id": "kb1", "doc_id": "doc-1", "img_id": "kb1-" + c, "available_int": 1})
		f.put(c, "b-"+c, map[string]any{"kb_id": "kb1", "doc_id": "doc-2", "img_id": "kb1-other-" + c, "available_int": 1})
	}
}

// touched lists the collections a call sent any request to, sorted.
func touched(calls []string) []string {
	seen := map[string]bool{}
	for _, call := range calls {
		seen[strings.Fields(call)[1]] = true
	}
	var out []string
	for c := range seen {
		out = append(out, c)
	}
	sort.Strings(out)
	return out
}

// E1: the per-dataset name at 0 is the unsuffixed name, at 17 the g17 name;
// a generation the codec refuses is an error.
func TestVisionCollectionNamesTakeTheGeneration(t *testing.T) {
	for _, c := range []struct {
		generation int64
		perDataset string
	}{{0, genG0}, {17, genG17}} {
		perDataset, legacy, err := VisionCollectionNames("t1", "kb1", c.generation)
		if err != nil || perDataset != c.perDataset || legacy != genLegacy {
			t.Fatalf("VisionCollectionNames(%d) = %q, %q, %v; want %q, %q", c.generation, perDataset, legacy, err, c.perDataset, genLegacy)
		}
	}
	for _, generation := range []int64{-1, MaxVisionGeneration + 1} {
		if _, _, err := VisionCollectionNames("t1", "kb1", generation); !errors.Is(err, ErrVisionName) {
			t.Fatalf("VisionCollectionNames(%d) err = %v; want ErrVisionName", generation, err)
		}
	}
}

// E2: the point delete at 17 empties the document from g17 and the legacy
// collection; g0 and g3 keep their points.
func TestDeleteVisionDocumentPointsActsOnItsGenerationOnly(t *testing.T) {
	f := newFakeVision()
	seedGenerations(f, genG0, genG3, genG17, genLegacy)
	if _, err := f.client(t).DeleteVisionDocumentPoints(context.Background(), "t1", "kb1", 17, "doc-1"); err != nil {
		t.Fatal(err)
	}
	for _, c := range []string{genG17, genLegacy} {
		if got := f.ids(c); !reflect.DeepEqual(got, []string{"b-" + c}) {
			t.Fatalf("%s holds %v; want only the other document's point", c, got)
		}
	}
	for _, c := range []string{genG0, genG3} {
		if got := f.ids(c); len(got) != 2 {
			t.Fatalf("%s holds %v; another generation must keep the document's points", c, got)
		}
	}
	if got := touched(f.calls); !reflect.DeepEqual(got, []string{genG17, genLegacy}) {
		t.Fatalf("requests reached %v; want g17 and legacy only", got)
	}
}

// E3: the image-id read at 17 reads g17 and the legacy collection.
func TestVisionDocumentImageIDsReadsItsGenerationOnly(t *testing.T) {
	f := newFakeVision()
	seedGenerations(f, genG0, genG3, genG17, genLegacy)
	got, err := f.client(t).VisionDocumentImageIDs(context.Background(), "t1", "kb1", 17, "doc-1")
	if err != nil {
		t.Fatal(err)
	}
	sort.Strings(got)
	if want := []string{"kb1-" + genG17, "kb1-" + genLegacy}; !reflect.DeepEqual(got, want) {
		t.Fatalf("image ids %v; want %v", got, want)
	}
	if got := touched(f.calls); !reflect.DeepEqual(got, []string{genG17, genLegacy}) {
		t.Fatalf("requests reached %v; want g17 and legacy only", got)
	}
}

// E4: availability at 17 writes g17 and the legacy collection.
func TestSetVisionDocAvailabilityWritesItsGenerationOnly(t *testing.T) {
	f := newFakeVision()
	seedGenerations(f, genG0, genG3, genG17, genLegacy)
	if err := f.client(t).SetVisionDocAvailability(context.Background(), "t1", "kb1", 17, "doc-1", 0); err != nil {
		t.Fatal(err)
	}
	for c, want := range map[string]string{genG0: "1", genG3: "1", genG17: "0", genLegacy: "0"} {
		if got := fmtAny(f.collections[c]["a-"+c]["available_int"]); got != want {
			t.Fatalf("%s available_int = %v; want %s", c, got, want)
		}
	}
	if got := touched(f.calls); !reflect.DeepEqual(got, []string{genG17, genLegacy}) {
		t.Fatalf("requests reached %v; want g17 and legacy only", got)
	}
}

// fmtAny spells an availability as the fake holds it (int seeded, float64
// written).
func fmtAny(v any) string {
	switch n := v.(type) {
	case int:
		if n == 0 {
			return "0"
		}
		return "1"
	case float64:
		if n == 0 {
			return "0"
		}
		return "1"
	}
	return "?"
}

// E5: the drop at 17 drops g17 alone; the legacy name stays refused.
func TestDropVisionCollectionDropsItsGenerationOnly(t *testing.T) {
	f := newFakeVision()
	seedGenerations(f, genG0, genG3, genG17, genLegacy)
	if err := f.client(t).DropVisionCollection(context.Background(), "t1", "kb1", 17); err != nil {
		t.Fatal(err)
	}
	for _, c := range []string{genG0, genG3, genLegacy} {
		if _, ok := f.collections[c]; !ok {
			t.Fatalf("%s was dropped", c)
		}
	}
	if _, ok := f.collections[genG17]; ok {
		t.Fatal("g17 was not dropped")
	}
	// The legacy name cannot be reached: an empty dataset id is refused.
	f.calls = nil
	if err := f.client(t).DropVisionCollection(context.Background(), "t1", "", 0); err == nil || len(f.calls) != 0 {
		t.Fatalf("a drop without a dataset = %v, calls %v; want a refusal before any request", err, f.calls)
	}
}

// E1b: every lifecycle method refuses a generation the codec refuses before
// any request.
func TestVisionLifecycleRefusesABadGenerationBeforeAnyRequest(t *testing.T) {
	requests := 0
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		requests++
		respond(w, map[string]any{"exists": true})
	})
	ctx := context.Background()
	for _, generation := range []int64{-1, MaxVisionGeneration + 1} {
		for name, call := range map[string]func() error{
			"VisionDocumentImageIDs": func() error {
				_, err := c.VisionDocumentImageIDs(ctx, "t1", "kb1", generation, "doc-1")
				return err
			},
			"DeleteVisionDocumentPoints": func() error {
				_, err := c.DeleteVisionDocumentPoints(ctx, "t1", "kb1", generation, "doc-1")
				return err
			},
			"SetVisionDocAvailability": func() error { return c.SetVisionDocAvailability(ctx, "t1", "kb1", generation, "doc-1", 1) },
			"DropVisionCollection":     func() error { return c.DropVisionCollection(ctx, "t1", "kb1", generation) },
		} {
			if err := call(); err == nil || requests != 0 {
				t.Fatalf("%s at %d = %v after %d request(s); want an error before any request", name, generation, err, requests)
			}
		}
	}
}

// E20: with the g17 collection absent the legacy collection is still read,
// deleted from and written.
func TestVisionLifecycleWithoutItsGenerationStillHandlesLegacy(t *testing.T) {
	ctx := context.Background()
	t.Run("image ids", func(t *testing.T) {
		f := newFakeVision()
		seedGenerations(f, genLegacy)
		got, err := f.client(t).VisionDocumentImageIDs(ctx, "t1", "kb1", 17, "doc-1")
		if err != nil || !reflect.DeepEqual(got, []string{"kb1-" + genLegacy}) {
			t.Fatalf("image ids %v, %v; want the legacy point's", got, err)
		}
	})
	t.Run("point delete", func(t *testing.T) {
		f := newFakeVision()
		seedGenerations(f, genLegacy)
		n, err := f.client(t).DeleteVisionDocumentPoints(ctx, "t1", "kb1", 17, "doc-1")
		if err != nil || n != 1 || !reflect.DeepEqual(f.ids(genLegacy), []string{"b-" + genLegacy}) {
			t.Fatalf("n=%d err=%v legacy=%v; want the legacy point deleted", n, err, f.ids(genLegacy))
		}
	})
	t.Run("availability", func(t *testing.T) {
		f := newFakeVision()
		seedGenerations(f, genLegacy)
		if err := f.client(t).SetVisionDocAvailability(ctx, "t1", "kb1", 17, "doc-1", 0); err != nil {
			t.Fatal(err)
		}
		if got := fmtAny(f.collections[genLegacy]["a-"+genLegacy]["available_int"]); got != "0" {
			t.Fatalf("legacy available_int = %s; want 0", got)
		}
	})
}

// E6: ListCollections answers every name; a transport error, a non-2xx answer
// and an answer without the collections array are errors.
func TestListCollections(t *testing.T) {
	ctx := context.Background()
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "GET" || r.URL.Path != "/collections" {
			t.Fatalf("unexpected request %s %s", r.Method, r.URL)
		}
		respond(w, map[string]any{"collections": []any{map[string]any{"name": "b"}, map[string]any{"name": "a"}}})
	})
	if got, err := c.ListCollections(ctx); err != nil || !reflect.DeepEqual(got, []string{"b", "a"}) {
		t.Fatalf("ListCollections = %v, %v", got, err)
	}
	for name, handler := range map[string]http.HandlerFunc{
		"non-2xx":          func(w http.ResponseWriter, _ *http.Request) { http.Error(w, "down", http.StatusInternalServerError) },
		"no array":         func(w http.ResponseWriter, _ *http.Request) { respond(w, map[string]any{}) },
		"null array":       func(w http.ResponseWriter, _ *http.Request) { respond(w, map[string]any{"collections": nil}) },
		"boolean envelope": func(w http.ResponseWriter, _ *http.Request) { respond(w, true) },
	} {
		if got, err := fixtureClient(t, handler).ListCollections(ctx); err == nil {
			t.Fatalf("%s: ListCollections = %v, nil; want an error", name, got)
		}
	}
	failing := &http.Client{Transport: roundTripFunc(func(*http.Request) (*http.Response, error) {
		return nil, errors.New("connection refused")
	})}
	client, err := NewClient("http://qdrant.test", failing)
	if err != nil {
		t.Fatal(err)
	}
	if got, err := client.ListCollections(ctx); err == nil {
		t.Fatalf("transport error: ListCollections = %v, nil; want an error", got)
	}
}
