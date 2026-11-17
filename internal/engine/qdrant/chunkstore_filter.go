package qdrant

import (
	"fmt"
	"math"
	"reflect"
	"sort"

	"ragflow/internal/engine/types"
)

// matchNothing is a condition no dataset point satisfies: InsertChunks stamps
// kb_id on every point, so kb_id is never empty. It encodes an empty value
// list, which in Elasticsearch's terms query matches no document.
var matchNothing = map[string]any{"is_empty": map[string]any{"key": "kb_id"}}

// datasetFilter translates an engine condition into a Qdrant filter over one
// dataset collection, following buildBoolQueryFromConditionRaw
// (elasticsearch/chunk.go) after types.CompilationFilter, as Elasticsearch and
// Infinity do. Every filter carries kb_id = datasetID. A value shape the
// translation does not know is refused by name; it is never dropped, since a
// dropped clause widens a delete or an update.
func datasetFilter(condition map[string]any, datasetID string) (map[string]any, error) {
	inner, err := translateCondition(types.CompilationFilter(condition))
	if err != nil {
		return nil, err
	}
	must := []any{map[string]any{"key": "kb_id", "match": map[string]any{"value": datasetID}}}
	if len(inner) > 0 {
		must = append(must, inner)
	}
	return map[string]any{"must": must}, nil
}

// translateCondition returns one nested filter, or nil for an empty condition.
func translateCondition(condition map[string]any) (map[string]any, error) {
	var must, mustNot []any
	keys := make([]string, 0, len(condition))
	for k := range condition {
		keys = append(keys, k)
	}
	sort.Strings(keys) // deterministic request bodies
	for _, k := range keys {
		v := condition[k]
		switch k {
		case "and", "or":
			children := types.FilterClauses(v)
			if items, isList := conditionList(v); v != nil && !isList || len(children) != len(items) {
				return nil, unsupported(fmt.Sprintf("condition %s=%T", k, v))
			}
			var parts []any
			for _, child := range children {
				f, err := translateCondition(child)
				if err != nil {
					return nil, err
				}
				if f == nil {
					f = map[string]any{} // an empty child matches every point
				}
				parts = append(parts, f)
			}
			if len(parts) == 0 {
				continue
			}
			if k == "and" {
				must = append(must, map[string]any{"must": parts})
			} else {
				must = append(must, map[string]any{"should": parts})
			}
		case "available_int":
			n, ok := conditionNumber(v)
			if !ok {
				return nil, unsupported(fmt.Sprintf("condition available_int=%v", v))
			}
			below := map[string]any{"key": "available_int", "range": map[string]any{"lt": 1}}
			if n == 0 {
				must = append(must, below)
			} else {
				mustNot = append(mustNot, below)
			}
		case "must_not":
			m, ok := v.(map[string]any)
			if !ok {
				return nil, unsupported(fmt.Sprintf("condition must_not=%T", v))
			}
			if field, ok := m["exists"].(string); ok && len(m) == 1 {
				must = append(must, map[string]any{"is_empty": map[string]any{"key": field}})
				continue
			}
			f, err := translateCondition(m)
			if err != nil {
				return nil, err
			}
			if f != nil {
				mustNot = append(mustNot, f)
			}
		case "exists":
			field, ok := v.(string)
			if !ok || field == "" {
				return nil, unsupported(fmt.Sprintf("condition exists=%v", v))
			}
			mustNot = append(mustNot, map[string]any{"is_empty": map[string]any{"key": field}})
		case "knowledge_graph_kwd":
			var should []any
			for _, field := range []string{"type_kwd", "knowledge_graph_kwd"} {
				c, skip, err := fieldMatch(field, v)
				if err != nil {
					return nil, err
				}
				if !skip {
					should = append(should, c)
				}
			}
			if len(should) > 0 {
				must = append(must, map[string]any{"should": should})
			}
		case "id":
			c, skip, err := idMatch(v)
			if err != nil {
				return nil, err
			}
			if !skip {
				must = append(must, c)
			}
		default:
			c, skip, err := fieldMatch(k, v)
			if err != nil {
				return nil, err
			}
			if !skip {
				must = append(must, c)
			}
		}
	}
	if len(must) == 0 && len(mustNot) == 0 {
		return nil, nil
	}
	f := map[string]any{}
	if len(must) > 0 {
		f["must"] = must
	}
	if len(mustNot) > 0 {
		f["must_not"] = mustNot
	}
	return f, nil
}

// conditionList returns a slice value's elements; ok is false for a scalar.
func conditionList(v any) ([]any, bool) {
	if items, ok := v.([]any); ok {
		return items, true
	}
	rv := reflect.ValueOf(v)
	if !rv.IsValid() || (rv.Kind() != reflect.Slice && rv.Kind() != reflect.Array) || rv.Type().Elem().Kind() == reflect.Uint8 {
		return nil, false
	}
	out := make([]any, rv.Len())
	for i := range out {
		out[i] = rv.Index(i).Interface()
	}
	return out, true
}

func conditionNumber(v any) (float64, bool) {
	switch n := v.(type) {
	case int:
		return float64(n), true
	case int32:
		return float64(n), true
	case int64:
		return float64(n), true
	case float64:
		return n, !math.IsNaN(n) && !math.IsInf(n, 0)
	}
	return 0, false
}

// matchValue is the Qdrant match value of one scalar: a keyword, an integer
// (an integral float reads as one) or nothing.
func matchValue(v any) (any, bool) {
	switch x := v.(type) {
	case string:
		return x, true
	case int, int32, int64:
		return x, true
	case float64:
		if x == math.Trunc(x) && !math.IsInf(x, 0) {
			return int64(x), true
		}
	}
	return nil, false
}

// fieldMatch renders field = value (term) or field in values (terms). nil and
// "" are skipped, as in Elasticsearch; an empty list matches nothing.
func fieldMatch(field string, v any) (map[string]any, bool, error) {
	if v == nil || v == "" {
		return nil, true, nil
	}
	if items, ok := conditionList(v); ok {
		if len(items) == 0 {
			return matchNothing, false, nil
		}
		values := make([]any, 0, len(items))
		for _, item := range items {
			mv, ok := matchValue(item)
			if !ok {
				return nil, false, unsupported(fmt.Sprintf("condition %s holds %T", field, item))
			}
			values = append(values, mv)
		}
		return map[string]any{"key": field, "match": map[string]any{"any": values}}, false, nil
	}
	if x, ok := v.(float64); ok && x != math.Trunc(x) && !math.IsNaN(x) && !math.IsInf(x, 0) {
		return map[string]any{"key": field, "range": map[string]any{"gte": x, "lte": x}}, false, nil
	}
	mv, ok := matchValue(v)
	if !ok {
		return nil, false, unsupported(fmt.Sprintf("condition %s=%T", field, v))
	}
	return map[string]any{"key": field, "match": map[string]any{"value": mv}}, false, nil
}

// idMatch maps chunk ids to the point ids InsertChunks wrote (StorageID).
func idMatch(v any) (map[string]any, bool, error) {
	if v == nil || v == "" {
		return nil, true, nil
	}
	items, isList := conditionList(v)
	if !isList {
		items = []any{v}
	}
	if len(items) == 0 {
		return matchNothing, false, nil
	}
	ids := make([]any, 0, len(items))
	for _, item := range items {
		s, ok := item.(string)
		if !ok || s == "" {
			return nil, false, unsupported(fmt.Sprintf("condition id holds %T", item))
		}
		id, err := StorageID(s)
		if err != nil {
			return nil, false, err
		}
		ids = append(ids, id)
	}
	return map[string]any{"has_id": ids}, false, nil
}

// payloadValues flattens a stored value to its elements.
func payloadValues(v any) []any {
	if l, ok := v.([]any); ok {
		return l
	}
	if v == nil {
		return nil
	}
	return []any{v}
}
