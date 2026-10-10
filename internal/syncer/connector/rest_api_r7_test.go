package connector

import (
	"encoding/json"
	"math/big"
	"sort"
	"strings"
	"testing"

	"ragflow/internal/pyvalue"
)

// restAPIMetadataRepr prints a document's metadata as the fork's repr(metadata
// or None) does, keys sorted.
func restAPIMetadataRepr(meta map[string]any) string {
	if len(meta) == 0 {
		return "None"
	}
	keys := make([]string, 0, len(meta))
	for k := range meta {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	dict := pyvalue.NewDict()
	for _, k := range keys {
		value := meta[k]
		if n, ok := value.(int64); ok {
			value = big.NewInt(n)
		}
		dict.Set(k, value)
	}
	return pyvalue.Repr(dict)
}

// The fork's RestAPIConnector._item_to_document on the same json.loads items
// (production's ragflow_test, 2026-10-10: id, semantic_identifier, blob and
// repr(metadata)): the date and number type hints, the semantic identifier
// (str.strip(), _strip_html's Unicode \s, the first 100 code points) and the
// fallback id (repr(item); these items list their keys sorted). One lab rule
// (L34, review_round7 N1): a non-finite metadata float, which the fork's dict
// holds as inf or nan, is the null production's Qdrant write stores (fix round
// 8 probe), so those rows read None where the fork's repr(metadata) reads inf
// or nan; a list holding one stays json.dumps text, as the fork's.
func TestRestAPIItemToDocumentIsTheForks(t *testing.T) {
	withRestAPITestHooks(t)
	type want struct{ id, sem, blob, meta string }
	date := map[string]any{"url": "https://example.com", "id_field": "d", "content_fields": "t", "field_type_hints": map[string]any{"d": "date"}}
	number := map[string]any{"url": "https://example.com", "id_field": "n", "content_fields": "n", "metadata_fields": "n", "field_type_hints": map[string]any{"n": "number"}}
	byID := map[string]any{"url": "https://example.com", "id_field": "id", "content_fields": "c"}
	inf := want{"45dd199d83c095715310abacb031720a", "", "inf", "{'n': None}"}
	for _, tc := range []struct {
		config map[string]any
		item   string
		want   want
	}{
		{map[string]any{"url": "https://example.com", "id_field": "dates[0]", "content_fields": "t", "field_type_hints": map[string]any{"dates[0]": "date"}},
			`{"dates": [null], "t": "x"}`, want{"f4794595e66a798ab77e0db4801740b8", "x", "x", "None"}},
		{date, `{"d": {"k": "v"}, "t": "x"}`, want{"232541f610ae8faf2a040cfa607923aa", "x", "x", "None"}},
		{date, `{"d": "2026-08-14T10:00:00Z", "t": "x"}`, want{"4c0bd77660a62900616018ed69c13961", "x", "x", "None"}},
		{date, `{"d": 1786701600, "t": "x"}`, want{"4c0bd77660a62900616018ed69c13961", "x", "x", "None"}},
		{date, `{"d": "  2026-08-14 ", "t": "x"}`, want{"0e6acfb7f2c861436ac284f21bf2b0a2", "x", "x", "None"}},
		{date, `{"d": "\u001c2026-08-14\u001f", "t": "x"}`, want{"0e6acfb7f2c861436ac284f21bf2b0a2", "x", "x", "None"}},
		{date, `{"d": true, "t": "x"}`, want{"75e0a44d6104acc0b7f637bf03ed3022", "x", "x", "None"}},
		{number, `{"n": 1e15}`, want{"f187278e7b825d508c9395940f220c68", "1000000000000000.0", "1000000000000000", "{'n': 1000000000000000}"}},
		{number, `{"n": 12345678901234567890}`, want{"7b33fb1b8faaa8b7d8fd92a5443af2ce", "12345678901234567890", "12345678901234567168", "{'n': 12345678901234567168}"}},
		{number, `{"n": true}`, want{"141181c8c769e348df0d17cfaaf55244", "True", "1", "{'n': 1}"}},
		{number, `{"n": " 2.5 "}`, want{"697449656a165851bad65266b8e76457", "2.5", "2.5", "{'n': 2.5}"}},
		{number, `{"n": 2.5}`, want{"697449656a165851bad65266b8e76457", "2.5", "2.5", "{'n': 2.5}"}},
		{number, `{"n": "1_000"}`, want{"aa5feb29c17b191ec9d471d404ac335c", "1_000", "1000", "{'n': 1000}"}},
		{number, `{"n": "inf"}`, want{inf.id, "inf", inf.blob, inf.meta}},
		{number, `{"n": "1e400"}`, want{inf.id, "1e400", inf.blob, inf.meta}},
		{number, `{"n": 1e400}`, want{inf.id, "inf", inf.blob, inf.meta}},
		{number, `{"n": "0x10"}`, want{"4b72daa19be90501b2c5ee7929c4b109", "0x10", "", "None"}},
		{number, `{"n": "٣"}`, want{"6308cdc3d912d09218833b35007cd4da", "٣", "3", "{'n': 3}"}},
		{number, `{"n": -0.0}`, want{"0cacbd9f2fd5c276bf79fba8cb8fbd4e", "-0.0", "0", "{'n': 0}"}},
		{number, `{"n": "nan"}`, want{"c631fafeb607809cb9474a6296000df7", "nan", "nan", "{'n': None}"}},
		{number, `{"n": " 7 "}`, want{"3c13e982df0a32e1910ad142019ec458", "7", "7", "{'n': 7}"}},
		{number, `{"n": "1__0"}`, want{"be406a19c9043830e714e89d5cc2795b", "1__0", "", "None"}},
		{number, `{"n": "\u001c5"}`, want{"35a40c32506a5f88a2e50db82e694bbb", "5", "", "None"}},
		{number, `{"n": [1]}`, want{"988c88b449db793f58573906d2ab1672", "[1]", "", "None"}},
		{byID, `{"id": "a", "c": "` + strings.Repeat(`é`, 150) + `"}`, want{"8790d2997268470f1063361cab450b2e", strings.Repeat("é", 100), strings.Repeat("é", 150), "None"}},
		{byID, `{"id": "a", "c": " hi "}`, want{"8790d2997268470f1063361cab450b2e", "hi", " hi ", "None"}},
		{byID, `{"id": "a", "c": "<b>a</b>  b "}`, want{"8790d2997268470f1063361cab450b2e", "a b", "a b", "None"}},
		{byID, `{"id": "a", "c": "<i>x</i>\u000by"}`, want{"8790d2997268470f1063361cab450b2e", "x y", "x y", "None"}},
		{map[string]any{"url": "https://example.com", "content_fields": "b"},
			`{"a": 1234567.5, "b": "it's ", "c": [true, null, 2.0, {"k": -0}]}`, want{"f13f2fd6213f6c3657cf20d267141448", "it's", "it's ", "None"}},
		{map[string]any{"url": "https://example.com", "id_field": "id", "content_fields": "b"},
			`{"a": 1e16, "b": "x\"y", "id": null}`, want{"7e01af69861c7a3c6c010ab8a563418e", `x"y`, `x"y`, "None"}},
		{map[string]any{"url": "https://example.com", "id_field": "id", "content_fields": "id", "metadata_fields": "m,n,o"},
			`{"id": "a", "m": 2.0, "n": 10000000000000000, "o": -0}`, want{"8790d2997268470f1063361cab450b2e", "a", "a", "{'m': 2.0, 'n': 10000000000000000, 'o': 0}"}},
		{map[string]any{"url": "https://example.com", "id_field": "id", "content_fields": "id", "metadata_fields": "m,n,o"},
			`{"id": "a", "m": 1e400, "n": -1e400, "o": [1e400, "x"]}`, want{"8790d2997268470f1063361cab450b2e", "a", "a", `{'m': None, 'n': None, 'o': '[Infinity, "x"]'}`}},
	} {
		decoder := json.NewDecoder(strings.NewReader(tc.item))
		decoder.UseNumber()
		var item map[string]any
		if err := decoder.Decode(&item); err != nil {
			t.Fatalf("%s: %v", tc.item, err)
		}
		doc, err := mustRestAPIConnector(t, tc.config).itemToDocument(item)
		if err != nil {
			t.Fatalf("itemToDocument(%s): %v", tc.item, err)
		}
		if _, err := json.Marshal(doc.Metadata); err != nil {
			t.Errorf("itemToDocument(%.60s): metadata no writer can store: %v", tc.item, err)
		}
		got := want{doc.SourceID, doc.SemanticIdentifier, string(doc.Blob), restAPIMetadataRepr(doc.Metadata)}
		if got != tc.want {
			t.Errorf("itemToDocument(%.60s)\n got  %+q\n want %+q", tc.item, got, tc.want)
		}
	}
}
