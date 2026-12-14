package qdrant

import (
	"context"
	"fmt"
	"math"
	"math/big"
	"sort"
	"strconv"
	"strings"

	"ragflow/internal/common"
	"ragflow/internal/engine/types"
)

// The named management reads of a fork dataset's rows. They take typed
// requests, not a SearchRequest, so DocEngine.Search keeps refusing every
// non-lifecycle shape (Gate Q1) and no retrieval site can reach them by
// building a request shape. The bounded engine serves every fork dataset it is
// asked about, so served is always true: the router answers served=false for a
// dataset without a fork profile.

// listSortKeys is prod's chunk list order (rag/nlp/search.py:1717-1724):
// chunk_order_int, page_num_int and top_int ascending, create_timestamp_flt
// descending. It is applied as stable sorts from the last key to the first.
var listSortKeys = []struct {
	field string
	desc  bool
}{
	{"chunk_order_int", false},
	{"page_num_int", false},
	{"top_int", false},
	{"create_timestamp_flt", true},
}

// ListDocumentChunks is prod's plain chunk list of one document
// (chunk_api.py:796-890): the document's text rows without compile, GROUP and
// parent rows, in the list order, with an exact total. Navigation rows stay.
// A keyword search is not served yet: it answers a coded refusal (RC-739).
func (e *DocEngine) ListDocumentChunks(ctx context.Context, q types.DocumentChunkList) (*types.SearchResult, bool, error) {
	if err := chunkCollection(q.IndexName); err != nil {
		return nil, true, err
	}
	if strings.TrimSpace(q.DatasetID) == "" || strings.TrimSpace(q.DocID) == "" {
		return nil, true, ErrScope
	}
	if q.Limit <= 0 || q.Offset < 0 {
		return nil, true, fmt.Errorf("chunk list window offset=%d limit=%d", q.Offset, q.Limit)
	}
	if strings.TrimSpace(q.Keywords) != "" {
		return nil, true, &types.CodedRefusal{ErrCode: common.CodeDataError,
			Message: fmt.Sprintf("keyword search in the chunk list of fork dataset %s is not available yet", q.DatasetID)}
	}
	empty := &types.SearchResult{Chunks: []map[string]interface{}{}}
	exists, err := e.client.CollectionExists(ctx, q.IndexName)
	if err != nil {
		return nil, true, err
	}
	if !exists {
		return empty, true, nil
	}
	must := []any{
		matchKey("doc_id", q.DocID),
		map[string]any{"is_empty": map[string]any{"key": "compile_kwd"}},
		map[string]any{"is_empty": map[string]any{"key": "artifact_group_kind"}},
		map[string]any{"is_empty": map[string]any{"key": "mom_kwd"}},
	}
	if len(q.ChunkIDs) > 0 {
		must = append(must, map[string]any{"key": "id", "match": map[string]any{"any": q.ChunkIDs}})
	}
	if q.AvailableInt != nil {
		below := map[string]any{"key": "available_int", "range": map[string]any{"lt": 1}}
		if *q.AvailableInt == 0 {
			must = append(must, below)
		} else {
			must = append(must, map[string]any{"must_not": []any{below}})
		}
	}
	// ScrollPoints drops every payload key outside the projection, so the sort
	// keys and, for the availability re-check, available_int are fetched here
	// and stripped again at the answer.
	var fields []string
	if len(q.Fields) > 0 {
		fields = append(fields, "id", "doc_id", "chunk_order_int", "page_num_int", "top_int", "create_timestamp_flt")
		if q.AvailableInt != nil {
			fields = append(fields, "available_int")
		}
		for _, field := range q.Fields {
			if !containsString(fields, field) {
				fields = append(fields, field)
			}
		}
	}
	points, err := e.scrollChunks(ctx, q.IndexName, chunkSelection{scope: Scope{DatasetID: q.DatasetID}, additional: map[string]any{"must": must}}, fields)
	if err != nil {
		return nil, true, err
	}
	rows := make([]map[string]any, 0, len(points))
	for _, p := range points {
		row := normalizeNumbers(p.Payload).(map[string]any)
		id := externalPointID(p)
		row["id"] = id
		row["_id"] = id
		if q.AvailableInt != nil && !availableAsProd(row["available_int"], *q.AvailableInt) {
			continue
		}
		if q.IDPrefix != "" {
			if s, _ := id.(string); !strings.HasPrefix(s, q.IDPrefix) {
				continue
			}
		}
		rows = append(rows, row)
	}
	sortChunkRows(rows)
	result := &types.SearchResult{Chunks: []map[string]interface{}{}, Total: int64(len(rows))}
	end := min(q.Offset+q.Limit, len(rows))
	for i := q.Offset; i < end; i++ {
		row := rows[i]
		if len(q.Fields) > 0 {
			for key := range row {
				if key != "id" && key != "_id" && !containsString(q.Fields, key) {
					delete(row, key)
				}
			}
		}
		result.Chunks = append(result.Chunks, row)
	}
	return result, true, nil
}

// availableAsProd re-checks one row as prod's _match_field_condition does
// (qdrant_conn.py:470-485): a missing flag is 1, a value is read as float(v),
// and a value that is not a number never matches. A Qdrant range does not
// match a string such as "0", so the filter alone classifies it as available.
func availableAsProd(value any, want int) bool {
	number := 1.0
	switch v := value.(type) {
	case nil:
	case float64:
		number = v
	case int64:
		number = float64(v)
	case bool:
		if !v {
			number = 0
		}
	case string:
		parsed, err := strconv.ParseFloat(strings.TrimSpace(v), 64)
		if err != nil {
			return false
		}
		number = parsed
	default:
		return false
	}
	if want == 0 {
		return number < 1
	}
	return number >= 1
}

// sortChunkRows is prod's multi-pass list sort: one stable pass per key, from
// the last key to the first. A descending pass inverts the comparison, so ties
// keep the scroll order in both directions.
func sortChunkRows(rows []map[string]any) {
	for i := len(listSortKeys) - 1; i >= 0; i-- {
		key := listSortKeys[i]
		sort.SliceStable(rows, func(a, b int) bool {
			c := compareSortValues(rows[a][key.field], rows[b][key.field])
			if key.desc {
				return c > 0
			}
			return c < 0
		})
	}
}

// compareSortValues orders two payload values as prod's sort key does
// (qdrant_conn.py:526-545, _sortable_value and _sort_hits): a missing value is
// (1, None), above every present value; a list is (0, tuple(v)), compared
// element by element and then by length, so an empty list is a present value
// below every non-empty one; any other value is (0, v). Prod raises a
// TypeError when a number meets a list; here the number counts as a
// one-element list, so the answer is deterministic.
func compareSortValues(a, b any) int {
	if a == nil || b == nil {
		switch {
		case a == nil && b == nil:
			return 0
		case a == nil:
			return 1
		default:
			return -1
		}
	}
	left, right := sortList(a), sortList(b)
	for i := 0; i < len(left) && i < len(right); i++ {
		if c := compareScalars(left[i], right[i]); c != 0 {
			return c
		}
	}
	return len(left) - len(right)
}

func sortList(v any) []any {
	if list, ok := v.([]any); ok {
		return list
	}
	return []any{v}
}

func compareScalars(a, b any) int {
	x, aok := a.(float64)
	y, bok := b.(float64)
	if aok && bok {
		switch {
		case x < y || (math.IsNaN(y) && !math.IsNaN(x)):
			return -1
		case x > y || (math.IsNaN(x) && !math.IsNaN(y)):
			return 1
		}
		return 0
	}
	// An integer beyond float64's exact range stays an int64 (normalizeNumbers),
	// and Python counts a bool as 0 or 1; both compare numerically, with NaN
	// last as above.
	xn, aNum := exactNumber(a)
	yn, bNum := exactNumber(b)
	if aNum && bNum {
		switch {
		case aok && math.IsNaN(x):
			return 1
		case bok && math.IsNaN(y):
			return -1
		}
		return xn.Cmp(yn)
	}
	return strings.Compare(fmt.Sprint(a), fmt.Sprint(b))
}

// exactNumber holds an int64, a bool (0 or 1) or a non-NaN float64 exactly.
func exactNumber(v any) (*big.Float, bool) {
	switch n := v.(type) {
	case bool:
		if n {
			return big.NewFloat(1), true
		}
		return big.NewFloat(0), true
	case int64:
		return new(big.Float).SetInt64(n), true
	case float64:
		if math.IsNaN(n) {
			return nil, true
		}
		return big.NewFloat(n), true
	}
	return nil, false
}

// FindDocumentImageOwner proves which document owns an exact image id of a
// fork dataset: the text collection first, then the vision collections of the
// generations the router resolved and the tenant-wide legacy one. The image
// bytes are read from the image id's bucket, so an id whose bucket (the part
// before the first "-") is not the dataset is refused before any collection
// is read: a legacy-collection hit can name a document of another dataset
// (its points may carry no kb_id). An absent collection is skipped; every
// other failure is the call's error, never a miss.
func (e *DocEngine) FindDocumentImageOwner(ctx context.Context, q types.DocumentImageOwner) (string, bool, error) {
	if err := chunkCollection(q.IndexName); err != nil {
		return "", true, err
	}
	if strings.TrimSpace(q.DatasetID) == "" || strings.TrimSpace(q.ImageID) == "" {
		return "", true, ErrScope
	}
	if bucket, _, _ := strings.Cut(q.ImageID, "-"); bucket != q.DatasetID {
		return "", true, nil
	}
	tenant := strings.TrimPrefix(q.IndexName, "ragflow_")
	must := []any{matchKey("img_id", q.ImageID)}
	if q.DocID != "" {
		must = append(must, matchKey("doc_id", q.DocID))
	}
	type target struct {
		collection string
		scoped     bool // the points carry kb_id: the dataset is the scope
	}
	targets := []target{{q.IndexName, true}}
	seen := map[string]bool{q.IndexName: true}
	for _, generation := range q.Generations {
		perDataset, legacy, err := VisionCollectionNames(tenant, q.DatasetID, generation)
		if err != nil {
			return "", true, err
		}
		for _, t := range []target{{perDataset, true}, {legacy, false}} {
			if seen[t.collection] {
				continue
			}
			seen[t.collection] = true
			targets = append(targets, t)
		}
	}
	for _, t := range targets {
		exists, err := e.client.CollectionExists(ctx, t.collection)
		if err != nil {
			return "", true, err
		}
		if !exists {
			continue
		}
		var points []PointRecord
		if t.scoped {
			page, err := e.client.ScrollPoints(ctx, t.collection, Scope{DatasetID: q.DatasetID},
				ScrollOptions{Limit: 1, PayloadFields: []string{"doc_id", "img_id"}, AdditionalFilter: map[string]any{"must": must}})
			if err != nil {
				return "", true, err
			}
			points = page.Points
		} else {
			// The legacy collection's points may carry no kb_id, which
			// ScrollPoints' scope requires.
			if points, err = e.client.scrollMatching(ctx, t.collection, must, []string{"doc_id", "img_id"}); err != nil {
				return "", true, err
			}
		}
		for _, p := range points {
			docID, _ := p.Payload["doc_id"].(string)
			imageID, _ := p.Payload["img_id"].(string)
			if docID != "" && imageID == q.ImageID {
				return docID, true, nil
			}
		}
	}
	return "", true, nil
}

// DatasetGraph reads a fork dataset's first knowledge-graph row, as prod does
// (dataset_api_service.py:1224-1262: the first {kb_id, knowledge_graph_kwd:
// graph} row of an unsorted read): one point of the dataset in scroll order,
// with the caller's projection. A missing collection is an empty result.
func (e *DocEngine) DatasetGraph(ctx context.Context, q types.DatasetGraphRow) (*types.SearchResult, bool, error) {
	if err := chunkCollection(q.IndexName); err != nil {
		return nil, true, err
	}
	if strings.TrimSpace(q.DatasetID) == "" {
		return nil, true, ErrScope
	}
	empty := &types.SearchResult{Chunks: []map[string]interface{}{}}
	exists, err := e.client.CollectionExists(ctx, q.IndexName)
	if err != nil {
		return nil, true, err
	}
	if !exists {
		return empty, true, nil
	}
	page, err := e.client.ScrollPoints(ctx, q.IndexName, Scope{DatasetID: q.DatasetID}, ScrollOptions{
		Limit:            1,
		PayloadFields:    q.Fields,
		AdditionalFilter: map[string]any{"key": "knowledge_graph_kwd", "match": map[string]any{"any": []string{"graph"}}},
	})
	if err != nil {
		return nil, true, err
	}
	result := &types.SearchResult{Chunks: []map[string]interface{}{}, Total: int64(len(page.Points))}
	for _, p := range page.Points {
		row := normalizeNumbers(p.Payload).(map[string]any)
		id := externalPointID(p)
		row["id"] = id
		row["_id"] = id
		result.Chunks = append(result.Chunks, row)
	}
	return result, true, nil
}
