package qdrant

import (
	"context"
	"errors"
	"fmt"
	"reflect"
	"testing"

	"ragflow/internal/engine/types"
)

// RC-736 U1: the chunk list's sort and the Q1 backstop. The engine pins that
// need a real Qdrant are in rc736_fork_reads_integration_test.go.

func sortIDs(rows []map[string]any) []string {
	ids := make([]string, len(rows))
	for i, row := range rows {
		ids[i], _ = row["id"].(string)
	}
	return ids
}

// L5: the list order is prod's multi-pass stable sort. More than 12 rows tie on
// every key of the stability case: Go's pdqsort sorts 12 rows or fewer with an
// insertion sort, which is stable, so a smaller fixture lets sort.Slice pass.
func TestRC736L5_SortKeys(t *testing.T) {
	t.Run("ties keep the scroll order", func(t *testing.T) {
		var rows []map[string]any
		var even, odd []string
		for i := 0; i < 40; i++ {
			id := fmt.Sprintf("r%02d", i)
			order := float64(1 + i%2)
			rows = append(rows, map[string]any{"id": id, "chunk_order_int": order,
				"page_num_int": []any{float64(1)}, "top_int": []any{float64(0)}, "create_timestamp_flt": 5.0})
			if i%2 == 0 {
				even = append(even, id)
			} else {
				odd = append(odd, id)
			}
		}
		sortChunkRows(rows)
		if want := append(even, odd...); !reflect.DeepEqual(sortIDs(rows), want) {
			t.Fatalf("order %v; want %v", sortIDs(rows), want)
		}
	})
	t.Run("keys", func(t *testing.T) {
		rows := []map[string]any{
			{"id": "no-order", "page_num_int": []any{1.0}},
			{"id": "o2", "chunk_order_int": 2.0},
			{"id": "o1-page2", "chunk_order_int": 1.0, "page_num_int": []any{2.0}},
			{"id": "o1-page1-top9", "chunk_order_int": 1.0, "page_num_int": []any{1.0}, "top_int": []any{9.0}},
			{"id": "o1-page1-top1", "chunk_order_int": 1.0, "page_num_int": []any{1.0}, "top_int": []any{1.0}},
			// Same order, page and top: the newest first, and a row without a timestamp before them.
			{"id": "o3-old", "chunk_order_int": 3.0, "create_timestamp_flt": 10.0},
			{"id": "o3-new", "chunk_order_int": 3.0, "create_timestamp_flt": 20.0},
			{"id": "o3-none", "chunk_order_int": 3.0},
		}
		sortChunkRows(rows)
		want := []string{"o1-page1-top1", "o1-page1-top9", "o1-page2", "o2", "o3-none", "o3-new", "o3-old", "no-order"}
		if !reflect.DeepEqual(sortIDs(rows), want) {
			t.Fatalf("order %v; want %v", sortIDs(rows), want)
		}
	})
	// Integers beyond 2^53 stay int64 (normalizeNumbers) and still sort by
	// value, also against a float64; as text "1e16" would sort first.
	t.Run("integers beyond float64 precision", func(t *testing.T) {
		// 9999999999999999 rounds to 1e16 as a float64: a lossy compare would
		// tie it with both 1e16 rows and keep this input order.
		rows := []map[string]any{
			{"id": "int-1e16", "chunk_order_int": int64(10000000000000000)},
			{"id": "float-1e16", "chunk_order_int": 1e16},
			{"id": "int-odd-below", "chunk_order_int": int64(9999999999999999)},
			{"id": "float-5", "chunk_order_int": 5.0},
		}
		sortChunkRows(rows)
		want := []string{"float-5", "int-odd-below", "int-1e16", "float-1e16"}
		if !reflect.DeepEqual(sortIDs(rows), want) {
			t.Fatalf("order %v; want %v", sortIDs(rows), want)
		}
	})
	// Prod's Python sort counts a bool as the integer 0 or 1.
	t.Run("booleans as integers", func(t *testing.T) {
		rows := []map[string]any{
			{"id": "two", "chunk_order_int": 2.0},
			{"id": "true", "chunk_order_int": true},
			{"id": "half", "chunk_order_int": 0.5},
			{"id": "false", "chunk_order_int": false},
		}
		sortChunkRows(rows)
		want := []string{"false", "half", "true", "two"}
		if !reflect.DeepEqual(sortIDs(rows), want) {
			t.Fatalf("order %v; want %v", sortIDs(rows), want)
		}
	})
}

// L9: an empty list is a present value (before every non-empty list and
// before a missing key), and a number meets a list as a one-element list.
func TestRC736L9_EmptyListAndNumberAgainstList(t *testing.T) {
	rows := []map[string]any{
		{"id": "missing"},
		{"id": "two-three", "top_int": []any{2.0, 3.0}},
		{"id": "two", "top_int": 2.0},
		{"id": "half-nine", "top_int": []any{0.5, 9.0}},
		{"id": "one", "top_int": 1.0},
		{"id": "empty", "top_int": []any{}},
		// Equal first elements: the second decides.
		{"id": "two-five", "top_int": []any{2.0, 5.0}},
		{"id": "two-four", "top_int": []any{2.0, 4.0}},
	}
	sortChunkRows(rows)
	want := []string{"empty", "half-nine", "one", "two", "two-three", "two-four", "two-five", "missing"}
	if !reflect.DeepEqual(sortIDs(rows), want) {
		t.Fatalf("order %v; want %v", sortIDs(rows), want)
	}
}

// L15 (Gate Q1): the lifecycle Search keeps refusing the shapes the named
// reads carry, so the chunk list does not widen it.
func TestRC736L15_SearchStillRefusesOrderAndMatch(t *testing.T) {
	e := NewDocEngine(nil, nil)
	base := func() *types.SearchRequest {
		return &types.SearchRequest{IndexNames: []string{"ragflow_t1"}, KbIDs: []string{"kb1"}, Limit: 10,
			Filter: map[string]any{"doc_id": "d1"}}
	}
	order := base()
	order.OrderBy = (&types.OrderByExpr{}).Asc("chunk_order_int")
	match := base()
	match.MatchExprs = []interface{}{"text"}
	for name, req := range map[string]*types.SearchRequest{"order": order, "match": match} {
		if _, err := e.Search(context.Background(), req); !errors.Is(err, ErrUnsupported) {
			t.Errorf("%s: Search = %v; want ErrUnsupported", name, err)
		}
	}
}
