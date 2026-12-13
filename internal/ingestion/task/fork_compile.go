package task

// The fork document's compile sources: prod's _load_chunks_for_doc rule
// (task_handler.py, qdrant_conn.py) read through the engine handle the caller
// passes, which is the router for a fork dataset (it sends the read to the
// bounded engine).

import (
	"context"
	"encoding/json"
	"fmt"
	"reflect"
	"sort"
	"strconv"
	"strings"

	"ragflow/internal/engine"
	enginetypes "ragflow/internal/engine/types"
)

// forkSourcePageSize is the page of the source read; a variable so that the
// pins cross a page boundary with a few rows.
var forkSourcePageSize = 1000

// forkSourceOrder is prod's sort of a document's chunks, applied to the whole
// filtered set.
var forkSourceOrder = []string{"chunk_order_int", "page_num_int", "top_int"}

// forkSourceAttempts bounds the restarts of a read whose source rows changed.
const forkSourceAttempts = 3

// loadForkSourceChunks reads every chunk of one fork document and keeps what
// prod keeps: available_int missing, null or a number of at least 1, and no
// compile_kwd or artifact_group_kind that is present with a value other than
// null or an empty list. The rows are ordered by chunk_order_int,
// page_num_int, top_int ascending (a missing key after every present one, a
// list element by element, a scalar as a one-element list, equal keys in store
// order) and each row gets text from content_with_weight. A sort value that is
// not a number, or a list holding a non-number (a string, a bool), counts as
// absent and sorts last; prod would sort homogeneous strings, but the *_int
// keys of real rows never hold them. A scalar compares as a one-element list,
// where prod fails with a TypeError.
//
// Every page re-scrolls the whole selection, so a writer that adds or removes
// a row of the document between two pages shifts the window. The read
// therefore remembers the first page's Total and restarts the whole read when
// a later page reports another one, in at most forkSourceAttempts attempts
// (then an error "source rows changed during the read"); a row id seen twice
// in one read is kept once, the first (a balanced insert and delete keeps the
// Total). The handle is the source store, the router for a fork dataset. A
// read error returns no rows.
func loadForkSourceChunks(ctx context.Context, source engine.DocEngine, tenantID, datasetID, docID string) ([]map[string]any, error) {
	if source == nil {
		return nil, fmt.Errorf("fork compile sources of document %s: document engine is unavailable", docID)
	}
	var kept []map[string]any
	for attempt := 0; ; attempt++ {
		rows, stable, err := readForkSourcePages(ctx, source, tenantID, datasetID, docID)
		if err != nil {
			return nil, fmt.Errorf("fork compile sources of document %s: %w", docID, err)
		}
		if stable {
			kept = rows
			break
		}
		if attempt+1 >= forkSourceAttempts {
			return nil, fmt.Errorf("fork compile sources of document %s: source rows changed during the read (%d attempts)", docID, forkSourceAttempts)
		}
	}
	sort.SliceStable(kept, func(i, j int) bool {
		for _, key := range forkSourceOrder {
			if c := compareForkSortKey(kept[i][key], kept[j][key]); c != 0 {
				return c < 0
			}
		}
		return false
	})
	for _, row := range kept {
		row["text"] = row["content_with_weight"]
	}
	return kept, nil
}

// forkSourceAvailable is prod's availability rule: missing or null, or a
// number of at least 1; a value that is not a number is excluded.
func forkSourceAvailable(v any) bool {
	if v == nil {
		return true
	}
	switch x := v.(type) {
	case bool:
		return x
	case string:
		f, err := strconv.ParseFloat(strings.TrimSpace(x), 64)
		return err == nil && f >= 1
	}
	f, ok := forkSortNumber(v)
	return ok && f >= 1
}

// forkSourcePresent is prod's must_not exists rule: the field is present with
// a value other than null or an empty list.
func forkSourcePresent(v any) bool {
	if v == nil {
		return false
	}
	if rv := reflect.ValueOf(v); (rv.Kind() == reflect.Slice || rv.Kind() == reflect.Array) && rv.Len() == 0 {
		return false
	}
	return true
}

func forkSortNumber(v any) (float64, bool) {
	switch x := v.(type) {
	case float64:
		return x, true
	case float32:
		return float64(x), true
	case int:
		return float64(x), true
	case int8:
		return float64(x), true
	case int16:
		return float64(x), true
	case int32:
		return float64(x), true
	case int64:
		return float64(x), true
	case uint:
		return float64(x), true
	case uint8:
		return float64(x), true
	case uint16:
		return float64(x), true
	case uint32:
		return float64(x), true
	case uint64:
		return float64(x), true
	case json.Number:
		f, err := x.Float64()
		return f, err == nil
	}
	return 0, false
}

// forkSortKey reads a sort value as a list of numbers: a scalar is a
// one-element list (prod fails comparing a scalar with a list), null or
// anything unreadable is absent.
func forkSortKey(v any) ([]float64, bool) {
	if v == nil {
		return nil, false
	}
	if f, ok := forkSortNumber(v); ok {
		return []float64{f}, true
	}
	rv := reflect.ValueOf(v)
	if rv.Kind() != reflect.Slice && rv.Kind() != reflect.Array {
		return nil, false
	}
	out := make([]float64, 0, rv.Len())
	for i := 0; i < rv.Len(); i++ {
		f, ok := forkSortNumber(rv.Index(i).Interface())
		if !ok {
			return nil, false
		}
		out = append(out, f)
	}
	return out, true
}

// compareForkSortKey is prod's _sortable_value order: absent after every
// present value; lists element by element, a shorter prefix first.
func compareForkSortKey(a, b any) int {
	la, okA := forkSortKey(a)
	lb, okB := forkSortKey(b)
	switch {
	case !okA && !okB:
		return 0
	case !okA:
		return 1
	case !okB:
		return -1
	}
	for i := 0; i < len(la) && i < len(lb); i++ {
		if la[i] < lb[i] {
			return -1
		}
		if la[i] > lb[i] {
			return 1
		}
	}
	switch {
	case len(la) < len(lb):
		return -1
	case len(la) > len(lb):
		return 1
	}
	return 0
}

// readForkSourcePages reads the pages of one attempt and returns the rows that
// pass prod's filter, each id once. stable is false when a page's Total
// differs from the first page's.
func readForkSourcePages(ctx context.Context, source engine.DocEngine, tenantID, datasetID, docID string) (rows []map[string]any, stable bool, err error) {
	rows = make([]map[string]any, 0)
	seen := map[string]bool{}
	var firstTotal int64
	for offset := 0; ; offset += forkSourcePageSize {
		result, err := source.Search(ctx, &enginetypes.SearchRequest{
			IndexNames: []string{"ragflow_" + tenantID},
			KbIDs:      []string{datasetID},
			Offset:     offset,
			Limit:      forkSourcePageSize,
			SelectFields: []string{
				"id", "doc_id", "docnm_kwd", "content_with_weight", "available_int", "compile_kwd",
				"artifact_group_kind", "chunk_order_int", "page_num_int", "top_int",
			},
			Filter: map[string]any{"doc_id": docID},
		})
		if err != nil {
			return nil, false, err
		}
		if result == nil {
			break
		}
		if offset == 0 {
			firstTotal = result.Total
		} else if result.Total != firstTotal {
			return nil, false, nil
		}
		for _, row := range result.Chunks {
			if id, ok := row["id"].(string); ok {
				if seen[id] {
					continue
				}
				seen[id] = true
			}
			if forkSourceAvailable(row["available_int"]) && !forkSourcePresent(row["compile_kwd"]) &&
				!forkSourcePresent(row["artifact_group_kind"]) {
				rows = append(rows, row)
			}
		}
		if len(result.Chunks) == 0 || int64(offset+len(result.Chunks)) >= result.Total {
			break
		}
	}
	return rows, true, nil
}
