package forkrun

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"math/big"
	"regexp"
	"sort"
	"strconv"
	"strings"

	"ragflow/internal/pyvalue"
	"ragflow/internal/utility"
)

// The fork's document-metadata writers of a parse (P-PARSERS T2 design D4), in
// the order each range calls them: the PDF outline (chunk_builder), the
// model-extracted metadata (chunk_post_processor.generate_metadata, through
// DocMetadataService.merge_extracted_metadata) and the built-in fields
// (chunk_post_processor.apply_built_in_metadata).
const (
	WriterOutline   = "outline"
	WriterExtracted = "extracted"
	WriterBuiltIn   = "built_in"
)

// MetadataWrite is one fork metadata write of a range, as the replay reads it:
// Meta is the writer's fresh input and Schema the JSON schema of an extracted
// write. Below the top level a dict is an ordered *pyvalue.Dict and a number a
// json.Number, so key order (Python's str() of a dict) and number spelling
// (rebase invariant L2) survive.
type MetadataWrite struct {
	Writer string
	Meta   map[string]any
	Schema map[string]any
}

// decodeMetadataWrites decodes a parse result's document_metadata_writes (the
// reader has checked their shape) for the replay.
func decodeMetadataWrites(raw []json.RawMessage) ([]MetadataWrite, error) {
	writes := make([]MetadataWrite, 0, len(raw))
	for _, item := range raw {
		var fields struct {
			Writer string          `json:"writer"`
			Meta   json.RawMessage `json:"meta"`
			Schema json.RawMessage `json:"schema"`
		}
		if err := json.Unmarshal(item, &fields); err != nil {
			return nil, err
		}
		write := MetadataWrite{Writer: fields.Writer}
		var err error
		if write.Meta, err = decodeOrderedObject(fields.Meta); err != nil {
			return nil, fmt.Errorf("%s meta: %w", fields.Writer, err)
		}
		if fields.Schema != nil {
			if write.Schema, err = decodeOrderedObject(fields.Schema); err != nil {
				return nil, fmt.Errorf("%s schema: %w", fields.Writer, err)
			}
		}
		writes = append(writes, write)
	}
	return writes, nil
}

// decodeOrderedObject decodes a JSON object into a map whose values keep their
// order and spelling: objects as *pyvalue.Dict in key order, numbers as
// json.Number, arrays as []any.
func decodeOrderedObject(raw json.RawMessage) (map[string]any, error) {
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	value, err := decodeOrdered(decoder)
	if err != nil {
		return nil, err
	}
	if _, err := decoder.Token(); err != io.EOF {
		return nil, errors.New("trailing data after the JSON object")
	}
	object, ok := value.(*pyvalue.Dict)
	if !ok {
		return nil, errors.New("not a JSON object")
	}
	out := make(map[string]any, object.Len())
	for _, key := range object.Keys() {
		out[key], _ = object.Get(key)
	}
	return out, nil
}

func decodeOrdered(decoder *json.Decoder) (any, error) {
	token, err := decoder.Token()
	if err != nil {
		return nil, err
	}
	switch t := token.(type) {
	case json.Delim:
		switch t {
		case '{':
			object := pyvalue.NewDict()
			for decoder.More() {
				key, err := decoder.Token()
				if err != nil {
					return nil, err
				}
				value, err := decodeOrdered(decoder)
				if err != nil {
					return nil, err
				}
				object.Set(key.(string), value)
			}
			_, err := decoder.Token()
			return object, err
		case '[':
			list := []any{}
			for decoder.More() {
				value, err := decodeOrdered(decoder)
				if err != nil {
					return nil, err
				}
				list = append(list, value)
			}
			_, err := decoder.Token()
			return list, err
		}
		return nil, fmt.Errorf("unexpected %v", t)
	default:
		return token, nil
	}
}

// ReplayMetadata applies a run's metadata writes, in range order and within a
// range in call order, to the stored record with the fork's rule per writer
// (P-PARSERS T2 design D4): the outline as update_metadata_to(meta, stored)
// (chunk_builder.py:152-154), the extracted metadata as
// enforce_declared_keys(stored, meta, schema) (doc_metadata_service.py:552-566),
// the built-in fields as update_metadata_to(stored, meta)
// (chunk_post_processor.py:303-307), each followed by the fork's split of
// combined values (doc_metadata_service._split_combined_values, called on every
// write). The stored record has the forms the store returns (float64, or int64
// past 2^53; map[string]any); it is not modified. The result holds only types
// SetDocumentMetadata handles: every ordered dict becomes a map[string]any.
// An error is a schema the fork's functions would raise on.
func ReplayMetadata(stored map[string]any, writes []MetadataWrite) (map[string]any, error) {
	record := make(map[string]any, len(stored))
	for key, value := range stored {
		record[key] = value
	}
	for _, write := range writes {
		switch write.Writer {
		case WriterOutline:
			record = utility.UpdateMetadataTo(copyTop(write.Meta), record)
		case WriterExtracted:
			var err error
			if record, err = enforceDeclaredKeys(record, write.Meta, write.Schema); err != nil {
				return nil, err
			}
		case WriterBuiltIn:
			record = utility.UpdateMetadataTo(record, copyTop(write.Meta))
		default:
			return nil, fmt.Errorf("unknown metadata writer %q", write.Writer)
		}
		record = splitCombinedValues(record)
	}
	return nativeRecord(record), nil
}

func copyTop(m map[string]any) map[string]any {
	out := make(map[string]any, len(m))
	for key, value := range m {
		out[key] = value
	}
	return out
}

// enforceDeclaredKeys is common.metadata_utils.enforce_declared_keys: stored
// values under the schema's declared keys survive only while they satisfy it
// (enforce_metadata_schema), undeclared stored keys are carried over, and the
// fresh extraction is merged in with update_metadata_to.
func enforceDeclaredKeys(stored, fresh, schema map[string]any) (map[string]any, error) {
	properties, _ := schemaProperties(schema)
	declared := map[string]any{}
	merged := map[string]any{}
	for key, value := range stored {
		if properties != nil && properties.Has(key) {
			declared[key] = value
		} else {
			merged[key] = value
		}
	}
	kept, err := enforceMetadataSchema(declared, schema)
	if err != nil {
		return nil, err
	}
	for key, value := range kept {
		merged[key] = value
	}
	if fresh == nil {
		fresh = map[string]any{}
	}
	return utility.UpdateMetadataTo(merged, copyTop(fresh)), nil
}

// schemaProperties is `(schema or {}).get("properties") or {}` as a dict; nil
// when it is empty or absent.
func schemaProperties(schema map[string]any) (*pyvalue.Dict, error) {
	raw, present := schema["properties"]
	if !present || raw == nil {
		return nil, nil
	}
	properties, ok := raw.(*pyvalue.Dict)
	if !ok {
		if !pyTruthy(raw) {
			return nil, nil
		}
		return nil, errors.New("metadata schema properties is not an object")
	}
	if properties.Len() == 0 {
		return nil, nil
	}
	return properties, nil
}

// enforceMetadataSchema is the dict path of
// common.metadata_utils.enforce_metadata_schema (metadata_utils.py:572-616):
// declared keys whose property has an enum (or items.enum) keep only values in
// it (Python's `in`, so 1, 1.0 and True are equal and "1" is not); a list keeps
// its permitted items; undeclared keys are kept unless additionalProperties is
// false.
func enforceMetadataSchema(meta, schema map[string]any) (map[string]any, error) {
	properties, err := schemaProperties(schema)
	if err != nil {
		return nil, err
	}
	if properties == nil {
		return meta, nil
	}
	additional, present := schema["additionalProperties"]
	allowUndeclared := !present
	if present {
		_, isDict := additional.(*pyvalue.Dict)
		isFalse := additional == false
		allowUndeclared = isDict || !isFalse
	}
	kept := map[string]any{}
	for key, value := range meta {
		prop, _ := properties.Get(key)
		if prop == nil {
			if allowUndeclared {
				kept[key] = value
			}
			continue
		}
		propDict, ok := prop.(*pyvalue.Dict)
		if !ok {
			return nil, fmt.Errorf("metadata schema property %q is not an object", key)
		}
		allowed, _ := propDict.Get("enum")
		if !pyTruthy(allowed) {
			allowed = nil
			if items, ok := itemsOf(propDict); ok {
				allowed, _ = items.Get("enum")
			}
		}
		if !pyTruthy(allowed) {
			kept[key] = value
			continue
		}
		if items, isList := listOf(value); isList {
			permitted := []any{}
			for _, item := range items {
				in, err := pyIn(item, allowed)
				if err != nil {
					return nil, fmt.Errorf("metadata schema enum of %q: %w", key, err)
				}
				if in {
					permitted = append(permitted, item)
				}
			}
			if len(permitted) > 0 {
				kept[key] = permitted
			}
			continue
		}
		in, err := pyIn(value, allowed)
		if err != nil {
			return nil, fmt.Errorf("metadata schema enum of %q: %w", key, err)
		}
		if in {
			kept[key] = value
		}
	}
	return kept, nil
}

func itemsOf(prop *pyvalue.Dict) (*pyvalue.Dict, bool) {
	items, _ := prop.Get("items")
	dict, ok := items.(*pyvalue.Dict)
	return dict, ok
}

func listOf(v any) ([]any, bool) {
	switch list := v.(type) {
	case []any:
		return list, true
	case []string:
		out := make([]any, len(list))
		for i, s := range list {
			out[i] = s
		}
		return out, true
	}
	return nil, false
}

// pyTruthy is Python's bool() over the replay's values.
func pyTruthy(v any) bool {
	return pyvalue.Truthy(pyValue(v, false))
}

// errNotIn is Python's TypeError of `item in allowed` (review F1): a non-str
// item tested against a str, an unhashable item (a list or a dict) against a
// dict, or any item against a number or a bool. The fork's write raises there.
var errNotIn = errors.New("`in` raises TypeError for this enum and value")

// pyIn is Python's `item in allowed` for an enum of any truthy JSON type: a
// list by ==, a str by substring (a str item only), a dict by key (JSON keys
// are str, so only an equal str item is in; a list or dict item is
// unhashable); any other enum raises.
func pyIn(item any, allowed any) (bool, error) {
	switch enum := allowed.(type) {
	case []any:
		for _, candidate := range enum {
			if pyEqual(item, candidate) {
				return true, nil
			}
		}
		return false, nil
	case string:
		text, ok := item.(string)
		if !ok {
			return false, errNotIn
		}
		return strings.Contains(enum, text), nil
	case *pyvalue.Dict:
		switch key := item.(type) {
		case string:
			return enum.Has(key), nil
		case []any, []string, *pyvalue.Dict, map[string]any:
			return false, errNotIn
		}
		return false, nil
	}
	return false, errNotIn
}

// pyEqual is Python's == over the replay's two value forms (a write's
// json.Number and ordered dicts; the store's float64, int64 and maps), mapped
// on the fly to the model pyvalue.Equal takes; neither value is converted.
func pyEqual(a, b any) bool {
	return pyvalue.Equal(pyValue(a, false), pyValue(b, false))
}

// pyValue maps a replay value to pyvalue's model: an integer literal or an
// int64 is a *big.Int; any other number a float64 (with integral, a stored
// float64 that is integral is an int, the rule of pyStr); a list item by
// item; an ordered dict or a map a *pyvalue.Dict (a map's keys sorted, since
// it has no order).
func pyValue(v any, integral bool) any {
	switch x := v.(type) {
	case json.Number:
		text := string(x)
		if !strings.ContainsAny(text, ".eE") {
			if n, ok := new(big.Int).SetString(text, 10); ok {
				return n
			}
		}
		f, _ := strconv.ParseFloat(text, 64)
		return f
	case int64:
		return big.NewInt(x)
	case int:
		return big.NewInt(int64(x))
	case float64:
		if integral && x == math.Trunc(x) && math.Abs(x) < 1e16 {
			return big.NewInt(int64(x))
		}
		return x
	case []string:
		out := make([]any, len(x))
		for i, s := range x {
			out[i] = s
		}
		return out
	case []any:
		out := make([]any, len(x))
		for i, item := range x {
			out[i] = pyValue(item, integral)
		}
		return out
	case *pyvalue.Dict:
		out := pyvalue.NewDict()
		for _, key := range x.Keys() {
			value, _ := x.Get(key)
			out.Set(key, pyValue(value, integral))
		}
		return out
	case map[string]any:
		keys := make([]string, 0, len(x))
		for key := range x {
			keys = append(keys, key)
		}
		sort.Strings(keys)
		out := pyvalue.NewDict()
		for _, key := range keys {
			out.Set(key, pyValue(x[key], integral))
		}
		return out
	}
	return v
}

// pyStr is str(item), the dedupe key of common.metadata_utils.dedupe_list: a
// string itself, anything else Python's repr; an integer at any size by its
// digits, a stored integral float64 as an integer (it cannot be told from a
// stored int), a dict in its own key order (a map's sorted).
func pyStr(item any) string {
	return pyvalue.Str(pyValue(item, true))
}

// combinedValueDelimiters is _split_combined_values' delimiter class.
var combinedValueDelimiters = regexp.MustCompile(`[、,，;；|]+`)

// splitCombinedValues is DocMetadataService._split_combined_values: every
// string item of a list is split on the delimiters and stripped (kept as it is
// when nothing remains), then the list is deduplicated by str(item), first
// occurrence first. Non-list values are kept.
func splitCombinedValues(record map[string]any) map[string]any {
	if len(record) == 0 {
		return record
	}
	out := make(map[string]any, len(record))
	for key, value := range record {
		items, isList := listOf(value)
		if !isList {
			out[key] = value
			continue
		}
		values := []any{}
		for _, item := range items {
			text, isText := item.(string)
			if !isText {
				values = append(values, item)
				continue
			}
			var parts []any
			for _, part := range combinedValueDelimiters.Split(pyvalue.Strip(text), -1) {
				if stripped := pyvalue.Strip(part); stripped != "" {
					parts = append(parts, stripped)
				}
			}
			if len(parts) == 0 {
				values = append(values, item)
			} else {
				values = append(values, parts...)
			}
		}
		seen := make(map[string]bool, len(values))
		deduped := []any{}
		for _, item := range values {
			if k := pyStr(item); !seen[k] {
				seen[k] = true
				deduped = append(deduped, item)
			}
		}
		out[key] = deduped
	}
	return out
}

// nativeRecord turns every ordered dict of the record into a map[string]any,
// recursively; nothing else changes (json.Number stays).
func nativeRecord(record map[string]any) map[string]any {
	out := make(map[string]any, len(record))
	for key, value := range record {
		out[key] = nativeValue(value)
	}
	return out
}

func nativeValue(v any) any {
	switch x := v.(type) {
	case *pyvalue.Dict:
		out := make(map[string]any, x.Len())
		for _, key := range x.Keys() {
			value, _ := x.Get(key)
			out[key] = nativeValue(value)
		}
		return out
	case []any:
		out := make([]any, len(x))
		for i, item := range x {
			out[i] = nativeValue(item)
		}
		return out
	}
	return v
}
