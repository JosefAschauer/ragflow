package task

import (
	"context"
	"errors"
	"fmt"
	"reflect"
	"slices"
	"strings"
	"testing"

	"ragflow/internal/engine"
	enginetypes "ragflow/internal/engine/types"
)

// RC-650 X4: the fork document's compile sources, prod's rule on the fork store.

// x4Store serves rows through Search only: an offset/limit window over rows
// with an exact total, as the bounded engine does. Every other DocEngine
// method panics on the nil embedded interface.
type x4Store struct {
	engine.DocEngine
	rows     []map[string]any
	requests []enginetypes.SearchRequest
	failAt   int // 1-based request number that fails; 0 never
	// change, when set, runs at the start of every request with its 1-based
	// number, so a pin can change the rows between two reads.
	change func(n int, s *x4Store)
}

func (s *x4Store) Search(_ context.Context, req *enginetypes.SearchRequest) (*enginetypes.SearchResult, error) {
	s.requests = append(s.requests, *req)
	if s.change != nil {
		s.change(len(s.requests), s)
	}
	if s.failAt > 0 && len(s.requests) == s.failAt {
		return nil, errors.New("store down")
	}
	end := min(req.Offset+req.Limit, len(s.rows))
	chunks := []map[string]any{}
	for i := req.Offset; i < end; i++ {
		row := map[string]any{}
		for k, v := range s.rows[i] {
			row[k] = v
		}
		chunks = append(chunks, row)
	}
	return &enginetypes.SearchResult{Chunks: chunks, Total: int64(len(s.rows))}, nil
}

func x4Ids(rows []map[string]any) []string {
	ids := []string{}
	for _, r := range rows {
		ids = append(ids, r["id"].(string))
	}
	return ids
}

func x4Load(t *testing.T, rows []map[string]any) []string {
	t.Helper()
	got, err := loadForkSourceChunks(context.Background(), &x4Store{rows: rows}, "t1", "kb1", "doc1")
	if err != nil {
		t.Fatal(err)
	}
	return x4Ids(got)
}

func x4Row(id string, kv ...any) map[string]any {
	row := map[string]any{"id": id, "content_with_weight": "c-" + id}
	for i := 0; i < len(kv); i += 2 {
		row[kv[i].(string)] = kv[i+1]
	}
	return row
}

func TestRC650X4P2_SortKeys(t *testing.T) {
	list := func(v ...float64) []any {
		out := []any{}
		for _, f := range v {
			out = append(out, f)
		}
		return out
	}
	cells := []struct {
		name string
		rows []map[string]any
		want []string
	}{
		{"chunk order ascending", []map[string]any{
			x4Row("b", "chunk_order_int", 2.0), x4Row("a", "chunk_order_int", 1.0), x4Row("c", "chunk_order_int", 10.0),
		}, []string{"a", "b", "c"}},
		{"equal chunk order falls to page", []map[string]any{
			x4Row("b", "chunk_order_int", 1.0, "page_num_int", 2.0), x4Row("a", "chunk_order_int", 1.0, "page_num_int", 1.0),
		}, []string{"a", "b"}},
		{"equal chunk order and page falls to top", []map[string]any{
			x4Row("b", "chunk_order_int", 1.0, "page_num_int", 1.0, "top_int", 9.0),
			x4Row("a", "chunk_order_int", 1.0, "page_num_int", 1.0, "top_int", 3.0),
		}, []string{"a", "b"}},
		{"missing chunk order after present", []map[string]any{
			x4Row("m"), x4Row("p", "chunk_order_int", 5.0),
		}, []string{"p", "m"}},
		{"null chunk order after present", []map[string]any{
			x4Row("m", "chunk_order_int", nil), x4Row("p", "chunk_order_int", 5.0),
		}, []string{"p", "m"}},
		{"missing page after present", []map[string]any{
			x4Row("m", "chunk_order_int", 1.0), x4Row("p", "chunk_order_int", 1.0, "page_num_int", 7.0),
		}, []string{"p", "m"}},
		{"missing top after present", []map[string]any{
			x4Row("m", "chunk_order_int", 1.0, "page_num_int", 1.0), x4Row("p", "chunk_order_int", 1.0, "page_num_int", 1.0, "top_int", 7.0),
		}, []string{"p", "m"}},
		{"missing chunk order is not zero", []map[string]any{
			x4Row("m"), x4Row("z", "chunk_order_int", 0.0),
		}, []string{"z", "m"}},
		{"lists compare element by element", []map[string]any{
			x4Row("b", "chunk_order_int", 1.0, "page_num_int", list(1, 2)), x4Row("a", "chunk_order_int", 1.0, "page_num_int", list(1, 1, 3)),
		}, []string{"a", "b"}},
		{"shorter prefix first", []map[string]any{
			x4Row("long", "chunk_order_int", 1.0, "page_num_int", list(1, 1, 1)), x4Row("short", "chunk_order_int", 1.0, "page_num_int", list(1, 1)),
		}, []string{"short", "long"}},
		{"first element decides", []map[string]any{
			x4Row("b", "chunk_order_int", 1.0, "page_num_int", list(2, 0)), x4Row("a", "chunk_order_int", 1.0, "page_num_int", list(1, 9)),
		}, []string{"a", "b"}},
		{"empty list is present and first", []map[string]any{
			x4Row("one", "chunk_order_int", 1.0, "page_num_int", list(0)), x4Row("none", "chunk_order_int", 1.0),
			x4Row("empty", "chunk_order_int", 1.0, "page_num_int", list()),
		}, []string{"empty", "one", "none"}},
		{"scalar against list is a one-element list", []map[string]any{
			x4Row("list", "chunk_order_int", 1.0, "page_num_int", list(3, 1)), x4Row("scalar", "chunk_order_int", 1.0, "page_num_int", 3.0),
			x4Row("low", "chunk_order_int", 1.0, "page_num_int", list(2, 9)),
		}, []string{"low", "scalar", "list"}},
		{"real row shapes", []map[string]any{
			x4Row("c", "chunk_order_int", 7.0, "page_num_int", list(3, 3, 3, 4), "top_int", list(5)),
			x4Row("a", "chunk_order_int", 0.0, "page_num_int", list(1), "top_int", list(1, 1, 1, 1, 1, 1, 2, 2)),
			x4Row("b", "chunk_order_int", 7.0, "page_num_int", list(1, 1, 2), "top_int", list(9)),
			x4Row("d", "chunk_order_int", 35.0, "page_num_int", list(3, 3, 3, 4, 4), "top_int", list(1)),
		}, []string{"a", "b", "c", "d"}},
		{"integer kinds compare as numbers", []map[string]any{
			x4Row("b", "chunk_order_int", int64(2)), x4Row("a", "chunk_order_int", 1),
		}, []string{"a", "b"}},
	}
	// Beyond twelve rows sort.Slice leaves insertion sort, so equal keys in a
	// scrambled pattern are only kept in store order by a stable sort.
	var stableRows []map[string]any
	var stableWant []string
	for _, order := range []float64{1, 2, 3} {
		for i := 0; i < 20; i++ {
			id := fmt.Sprintf("o%d-%02d", int(order), i)
			stableWant = append(stableWant, id)
		}
	}
	for i := 0; i < 20; i++ {
		for _, order := range []float64{3, 1, 2} {
			stableRows = append(stableRows, x4Row(fmt.Sprintf("o%d-%02d", int(order), i), "chunk_order_int", order))
		}
	}
	cells = append(cells, struct {
		name string
		rows []map[string]any
		want []string
	}{"equal keys keep store order", stableRows, stableWant})
	for _, c := range cells {
		t.Run(c.name, func(t *testing.T) {
			if got := x4Load(t, c.rows); !slices.Equal(got, c.want) {
				t.Fatalf("order = %v, want %v", got, c.want)
			}
		})
	}
}

func TestRC650X4P3_RequestAndPaging(t *testing.T) {
	defer func(n int) { forkSourcePageSize = n }(forkSourcePageSize)
	forkSourcePageSize = 2
	wantFor := func(offset int) enginetypes.SearchRequest {
		return enginetypes.SearchRequest{
			IndexNames: []string{"ragflow_t1"}, KbIDs: []string{"kb1"}, Offset: offset, Limit: 2,
			SelectFields: []string{"id", "doc_id", "docnm_kwd", "content_with_weight", "available_int", "compile_kwd",
				"artifact_group_kind", "chunk_order_int", "page_num_int", "top_int"},
			Filter: map[string]any{"doc_id": "doc1"},
		}
	}
	t.Run("three pages are read in order and merged before the sort", func(t *testing.T) {
		store := &x4Store{rows: []map[string]any{
			x4Row("e", "chunk_order_int", 5.0), x4Row("d", "chunk_order_int", 4.0), x4Row("c", "chunk_order_int", 3.0),
			x4Row("b", "chunk_order_int", 2.0), x4Row("a", "chunk_order_int", 1.0),
		}}
		got, err := loadForkSourceChunks(context.Background(), store, "t1", "kb1", "doc1")
		if err != nil {
			t.Fatal(err)
		}
		if ids := x4Ids(got); !slices.Equal(ids, []string{"a", "b", "c", "d", "e"}) {
			t.Fatalf("ids = %v", ids)
		}
		for _, r := range got {
			if r["text"] != r["content_with_weight"] || r["text"] == nil {
				t.Fatalf("row %v lacks text", r)
			}
		}
		if len(store.requests) != 3 {
			t.Fatalf("%d requests, want 3", len(store.requests))
		}
		for i, req := range store.requests {
			if want := wantFor(2 * i); !reflect.DeepEqual(req, want) {
				t.Fatalf("request %d = %+v, want %+v", i, req, want)
			}
		}
	})
	t.Run("a Total that changes once restarts the read", func(t *testing.T) {
		store := &x4Store{rows: []map[string]any{x4Row("a", "chunk_order_int", 1.0), x4Row("b", "chunk_order_int", 2.0), x4Row("c", "chunk_order_int", 3.0),
			x4Row("d", "chunk_order_int", 4.0), x4Row("e", "chunk_order_int", 5.0)}}
		store.change = func(n int, s *x4Store) {
			if n == 2 {
				s.rows = append(s.rows, x4Row("f", "chunk_order_int", 6.0))
			}
		}
		got, err := loadForkSourceChunks(context.Background(), store, "t1", "kb1", "doc1")
		if err != nil {
			t.Fatal(err)
		}
		if ids := x4Ids(got); !slices.Equal(ids, []string{"a", "b", "c", "d", "e", "f"}) {
			t.Fatalf("ids = %v, want the stable read of six rows", ids)
		}
		if len(store.requests) != 2+3 {
			t.Fatalf("%d requests, want 5 (two on the first attempt, three on the restart)", len(store.requests))
		}
	})
	t.Run("a Total that changes on every attempt is an error and no rows", func(t *testing.T) {
		store := &x4Store{rows: []map[string]any{x4Row("a"), x4Row("b"), x4Row("c"), x4Row("d"), x4Row("e")}}
		store.change = func(n int, s *x4Store) {
			if n%2 == 0 {
				s.rows = append(s.rows, x4Row(fmt.Sprintf("n%d", n)))
			}
		}
		got, err := loadForkSourceChunks(context.Background(), store, "t1", "kb1", "doc1")
		if err == nil || got != nil {
			t.Fatalf("got %v, %v; want nil and an error", got, err)
		}
		if msg := err.Error(); !strings.Contains(msg, "doc1") || !strings.Contains(msg, "source rows changed during the read") {
			t.Fatalf("error %q", msg)
		}
		if len(store.requests) != 6 {
			t.Fatalf("%d requests, want 6 (three attempts of two)", len(store.requests))
		}
	})
	t.Run("an id seen on two pages is kept once", func(t *testing.T) {
		store := &x4Store{rows: []map[string]any{x4Row("a", "chunk_order_int", 1.0), x4Row("b", "chunk_order_int", 2.0),
			x4Row("b", "chunk_order_int", 2.0), x4Row("c", "chunk_order_int", 3.0)}}
		got, err := loadForkSourceChunks(context.Background(), store, "t1", "kb1", "doc1")
		if err != nil {
			t.Fatal(err)
		}
		if ids := x4Ids(got); !slices.Equal(ids, []string{"a", "b", "c"}) {
			t.Fatalf("ids = %v, want [a b c]", ids)
		}
	})
	t.Run("a read error on page 2 returns the error and no rows", func(t *testing.T) {
		store := &x4Store{rows: []map[string]any{x4Row("a"), x4Row("b"), x4Row("c")}, failAt: 2}
		got, err := loadForkSourceChunks(context.Background(), store, "t1", "kb1", "doc1")
		if err == nil || got != nil {
			t.Fatalf("got %v, %v; want nil and an error", got, err)
		}
		if msg := err.Error(); !strings.Contains(msg, "doc1") || !strings.Contains(msg, "store down") {
			t.Fatalf("error %q does not name the document and the cause", msg)
		}
	})
	t.Run("a nil handle errors", func(t *testing.T) {
		got, err := loadForkSourceChunks(context.Background(), nil, "t1", "kb1", "doc1")
		if err == nil || got != nil || !strings.Contains(err.Error(), "doc1") {
			t.Fatalf("got %v, %v", got, err)
		}
	})
	t.Run("an empty store returns an empty list and no error", func(t *testing.T) {
		store := &x4Store{}
		got, err := loadForkSourceChunks(context.Background(), store, "t1", "kb1", "doc1")
		if err != nil || got == nil || len(got) != 0 {
			t.Fatalf("got %#v, %v; want [] and nil", got, err)
		}
		if len(store.requests) != 1 {
			t.Fatalf("%d requests, want 1", len(store.requests))
		}
	})
}

// Prod does not port the recovery of a wiki_doc_page_source row (design X4).
func TestRC650X4P4_WikiSourceRowExcluded(t *testing.T) {
	got := x4Load(t, []map[string]any{
		x4Row("keep"), x4Row("recovered", "compile_kwd", "wiki_doc_page_source"),
	})
	if !slices.Equal(got, []string{"keep"}) {
		t.Fatalf("ids = %v, want [keep]", got)
	}
}

func TestRC650X4P5_FilterCells(t *testing.T) {
	absent := struct{}{}
	field := func(name string, v any) map[string]any {
		row := x4Row("r")
		if v != absent {
			row[name] = v
		}
		return row
	}
	avail := []struct {
		name string
		v    any
		keep bool
	}{
		{"missing", absent, true}, {"null", nil, true}, {"one", 1.0, true}, {"two", 2.0, true}, {"zero", 0.0, false},
		{"string one", "1", true}, {"list", []any{1.0}, false},
		{"half", 0.5, false}, {"minus one", -1.0, false}, {"string zero", "0", false}, {"string text", "abc", false},
		{"true", true, true}, {"false", false, false},
	}
	for _, c := range avail {
		t.Run("available_int "+c.name, func(t *testing.T) {
			if kept := len(x4Load(t, []map[string]any{field("available_int", c.v)})) == 1; kept != c.keep {
				t.Fatalf("kept = %v, want %v", kept, c.keep)
			}
		})
	}
	excl := []struct {
		name string
		v    any
		keep bool
	}{
		{"absent", absent, true}, {"null", nil, true}, {"empty list", []any{}, true},
		{"empty string", "", false}, {"tree", "tree", false}, {"list", []any{"x"}, false},
	}
	for _, f := range []string{"compile_kwd", "artifact_group_kind"} {
		for _, c := range excl {
			t.Run(f+" "+c.name, func(t *testing.T) {
				if kept := len(x4Load(t, []map[string]any{field(f, c.v)})) == 1; kept != c.keep {
					t.Fatalf("kept = %v, want %v", kept, c.keep)
				}
			})
		}
	}
}
