package forkrun

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"sort"
	"strconv"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/pyvalue"
	"ragflow/internal/visioncanonical"
)

// metadataWritesCases is vision_sidecar/testdata/metadata_writes_cases.json
// (harness/gen_metadata_writes.py): per case a stored record, the ranges'
// writes, the fork's record and the record the store write may hold.
const metadataWritesCases = "../../../vision_sidecar/testdata/metadata_writes_cases.json"

type metadataWritesCase struct {
	Name   string              `json:"name"`
	Stored json.RawMessage     `json:"stored"`
	Ranges [][]json.RawMessage `json:"ranges"`
	Fork   json.RawMessage     `json:"fork"`
	Go     json.RawMessage     `json:"go"`
	Limits []string            `json:"limits"`
	// ForkError is the exception the fork's write raised (review F1); the
	// replay must refuse the case.
	ForkError string `json:"fork_error"`
}

func loadMetadataWritesCases(t *testing.T) []metadataWritesCase {
	t.Helper()
	raw, err := os.ReadFile(metadataWritesCases)
	if err != nil {
		t.Fatal(err)
	}
	var cases []metadataWritesCase
	if err := json.Unmarshal(raw, &cases); err != nil || len(cases) < 25 {
		t.Fatalf("metadata writes cases: %v, %d cases", err, len(cases))
	}
	return cases
}

// storeForm decodes a stored record into the forms GetDocumentMetadataByID
// returns (normalizeNumbers, internal/engine/qdrant/docengine.go): a number is
// a float64, or an int64 when it is an integer past 2^53; a dict a map.
func storeForm(t *testing.T, raw json.RawMessage) map[string]any {
	t.Helper()
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	var record map[string]any
	if err := decoder.Decode(&record); err != nil {
		t.Fatal(err)
	}
	var convert func(any) any
	convert = func(v any) any {
		switch x := v.(type) {
		case json.Number:
			if i, err := x.Int64(); err == nil && (i > 1<<53 || i < -(1<<53)) {
				return i
			}
			f, _ := x.Float64()
			return f
		case map[string]any:
			for k, item := range x {
				x[k] = convert(item)
			}
			return x
		case []any:
			for i, item := range x {
				x[i] = convert(item)
			}
			return x
		}
		return v
	}
	return convert(record).(map[string]any)
}

func caseWrites(t *testing.T, c metadataWritesCase) []MetadataWrite {
	t.Helper()
	var writes []MetadataWrite
	for _, rng := range c.Ranges {
		decoded, err := decodeMetadataWrites(rng)
		if err != nil {
			t.Fatalf("%s: %v", c.Name, err)
		}
		writes = append(writes, decoded...)
	}
	return writes
}

// pyLike compares a replay value with a value of the fork's record (decoded
// with pyvalue.JSONLoads) as Python's == does for the record's contents, and
// tells a bool from a number: numbers by value (1 == 1.0), lists in order,
// dicts by key set regardless of order. Key order is not compared (a Go map
// has none); number spelling is pinned apart (M10b, M11).
func pyLike(got, want any) bool {
	g := pyValue(got, false)
	_, gBool := g.(bool)
	_, wBool := want.(bool)
	if gBool != wBool {
		return false
	}
	switch w := want.(type) {
	case []any:
		gl, ok := g.([]any)
		if !ok || len(gl) != len(w) {
			return false
		}
		for i := range w {
			if !pyLike(gl[i], w[i]) {
				return false
			}
		}
		return true
	case *pyvalue.Dict:
		gd, ok := g.(*pyvalue.Dict)
		if !ok || gd.Len() != w.Len() {
			return false
		}
		for _, key := range w.Keys() {
			gv, present := gd.Get(key)
			wv, _ := w.Get(key)
			if !present || !pyLike(gv, wv) {
				return false
			}
		}
		return true
	}
	return pyvalue.Equal(g, want)
}

func loads(t *testing.T, raw json.RawMessage) any {
	t.Helper()
	value, err := pyvalue.JSONLoads(string(raw), 64, pyvalue.SurrogateRefuse)
	if err != nil {
		t.Fatal(err)
	}
	return value
}

// TestReplayMetadataMatchesTheFork pins P-PARSERS T2 M7, M10 and M13: for every
// case of the merge golden the replay of the ranges' writes onto the stored
// record (in the forms the store returns) equals the fork's record: the same
// keys, the same values, the same order inside every list.
func TestReplayMetadataMatchesTheFork(t *testing.T) {
	refusals := 0
	for _, c := range loadMetadataWritesCases(t) {
		got, err := ReplayMetadata(storeForm(t, c.Stored), caseWrites(t, c))
		if c.ForkError != "" {
			refusals++
			if err == nil {
				t.Errorf("%s: the fork raises %s, the replay wrote %v", c.Name, c.ForkError, got)
			}
			continue
		}
		if err != nil {
			t.Errorf("%s: %v", c.Name, err)
			continue
		}
		if !pyLike(got, loads(t, c.Fork)) {
			wire, _ := json.Marshal(got)
			t.Errorf("%s: replay %s, fork %s", c.Name, wire, c.Fork)
		}
	}
	if refusals != 3 {
		t.Errorf("%d cases where the fork raises, want 3", refusals)
	}
}

// TestReplayKeepsNumberSpelling pins M10b and M11: a write's numbers reach the
// record as written (1, 1.0, a 30-digit integer), not as float64.
func TestReplayKeepsNumberSpelling(t *testing.T) {
	for _, c := range loadMetadataWritesCases(t) {
		if !strings.HasPrefix(c.Name, "M10b") {
			continue
		}
		got, err := ReplayMetadata(storeForm(t, c.Stored), caseWrites(t, c))
		if err != nil {
			t.Fatal(err)
		}
		wire, _ := json.Marshal(got)
		for _, want := range []string{`"one":1`, `"float":1.0`, `"big":123456789012345678901234567890`} {
			if !strings.Contains(string(wire), want) {
				t.Errorf("record %s lacks %s", wire, want)
			}
		}
		return
	}
	t.Fatal("no M10b case")
}

// TestReplayThenTheSettersSplit pins M14: the replay's record, handed to the
// setter's split (SplitCombinedMetadataValues, document_metadata.go) and
// marshalled as the engine does, equals the case's second expected record:
// the fork's record with exactly the registered limits applied (RC-395,
// RC-397, a stored integral float). The record holds no ordered dict.
func TestReplayThenTheSettersSplit(t *testing.T) {
	limits := map[string]bool{}
	for _, c := range loadMetadataWritesCases(t) {
		if c.ForkError != "" {
			continue
		}
		got, err := ReplayMetadata(storeForm(t, c.Stored), caseWrites(t, c))
		if err != nil {
			t.Fatalf("%s: %v", c.Name, err)
		}
		if ordered := findOrdered(got); ordered != "" {
			t.Errorf("%s: the record holds an ordered dict at %s", c.Name, ordered)
		}
		wire, err := json.Marshal(common.SplitCombinedMetadataValues(got))
		if err != nil {
			t.Fatalf("%s: %v", c.Name, err)
		}
		if canonicalJSON(t, wire) != canonicalJSON(t, c.Go) {
			t.Errorf("%s: stored %s, want %s", c.Name, wire, c.Go)
		}
		for _, limit := range c.Limits {
			limits[limit] = true
		}
	}
	for _, limit := range []string{"RC-395", "RC-397", "stored-float"} {
		if !limits[limit] {
			t.Errorf("no case shows the limit %s", limit)
		}
	}
}

func findOrdered(v any) string {
	switch x := v.(type) {
	case *pyvalue.Dict:
		return "here"
	case map[string]any:
		for k, item := range x {
			if path := findOrdered(item); path != "" {
				return k + "." + path
			}
		}
	case []any:
		for i, item := range x {
			if path := findOrdered(item); path != "" {
				return strconv.Itoa(i) + "." + path
			}
		}
	}
	return ""
}

// canonicalJSON renders JSON with sorted keys and numbers as spelled.
func canonicalJSON(t *testing.T, raw []byte) string {
	t.Helper()
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	var v any
	if err := decoder.Decode(&v); err != nil {
		t.Fatal(err)
	}
	var render func(any) string
	render = func(v any) string {
		switch x := v.(type) {
		case map[string]any:
			keys := make([]string, 0, len(x))
			for k := range x {
				keys = append(keys, k)
			}
			sort.Strings(keys)
			parts := make([]string, len(keys))
			for i, k := range keys {
				parts[i] = strconv.Quote(k) + ":" + render(x[k])
			}
			return "{" + strings.Join(parts, ",") + "}"
		case []any:
			parts := make([]string, len(x))
			for i, item := range x {
				parts[i] = render(item)
			}
			return "[" + strings.Join(parts, ",") + "]"
		case json.Number:
			return string(x)
		}
		b, _ := json.Marshal(v)
		return string(b)
	}
	return render(v)
}

// TestPyEqualAndPyStrOverBothForms pins the value model's two functions on the
// cells of M10 and M13 directly: the store's float64 and int64 against a
// write's json.Number, and the dedupe key of dicts in their own key order.
func TestPyEqualAndPyStrOverBothForms(t *testing.T) {
	ordered := func(pairs ...any) *pyvalue.Dict {
		d := pyvalue.NewDict()
		for i := 0; i < len(pairs); i += 2 {
			d.Set(pairs[i].(string), pairs[i+1])
		}
		return d
	}
	for name, c := range map[string]struct {
		a, b any
		want bool
	}{
		"stored 1 and 1.0":                 {float64(1), json.Number("1.0"), true},
		"stored 1 and 1":                   {float64(1), json.Number("1"), true},
		"stored big integer and itself":    {int64(9007199254740993), json.Number("9007199254740993"), true},
		"stored big integer and neighbour": {int64(9007199254740993), json.Number("9007199254740992"), false},
		"stored true and 1":                {true, json.Number("1"), true},
		"stored '1' and 1":                 {"1", json.Number("1"), false},
		"stored map and ordered dict":      {map[string]any{"a": float64(1), "b": float64(2)}, ordered("b", json.Number("2"), "a", json.Number("1")), true},
	} {
		if got := pyEqual(c.a, c.b); got != c.want {
			t.Errorf("pyEqual %s = %v", name, got)
		}
	}
	for item, want := range map[any]string{
		"text": "text", true: "True", json.Number("1"): "1", json.Number("1.0"): "1.0",
		json.Number("123456789012345678901234567890"): "123456789012345678901234567890", int64(9007199254740993): "9007199254740993",
		float64(2.5): "2.5", float64(1): "1",
	} {
		if got := pyStr(item); got != want {
			t.Errorf("pyStr(%#v) = %q, want %q", item, got, want)
		}
	}
	if got := pyStr(ordered("b", json.Number("2"), "a", json.Number("1"))); got != "{'b': 2, 'a': 1}" {
		t.Errorf("pyStr of an ordered dict = %q", got)
	}
	if got := pyStr([]any{map[string]any{"b": float64(2), "a": float64(1)}}); got != "[{'a': 1, 'b': 2}]" {
		t.Errorf("pyStr of a stored dict = %q", got)
	}
}

// TestGoParseResultMetadataGolden pins M12's Go half: each parse result the
// sidecar's serialize_result wrote (vision_sidecar/testdata/
// go_parse_result_metadata.json) passes the real result reader, and its
// writes decode to the stored writers, metas and schemas, numbers as spelled.
func TestGoParseResultMetadataGolden(t *testing.T) {
	raw, err := os.ReadFile("../../../vision_sidecar/testdata/go_parse_result_metadata.json")
	if err != nil {
		t.Fatal(err)
	}
	var results map[string]json.RawMessage
	if err := json.Unmarshal(raw, &results); err != nil || len(results) != 3 {
		t.Fatalf("golden: %v, %d results", err, len(results))
	}
	source := sha256.Sum256([]byte("%PDF-unit-boundary-only"))
	expected := visioncanonical.Expected{RequestID: "unit-1", Scope: visioncanonical.Scope{TenantID: "tenant", KBID: "kb", DocID: "doc", Generation: "1"},
		SourceSHA256: hex.EncodeToString(source[:]), Provenance: visioncanonical.Provenance{ForkCommit: strings.Repeat("a", 40),
			ManifestSHA256: strings.Repeat("b", 64)}, FreshDocument: true}
	for name, data := range results {
		result, err := visioncanonical.ValidateResult(data, expected, testLimits())
		if err != nil {
			t.Fatalf("%s: %v", name, err)
		}
		var stored struct {
			Writes []json.RawMessage `json:"document_metadata_writes"`
		}
		if err := json.Unmarshal(data, &stored); err != nil || len(stored.Writes) == 0 {
			t.Fatalf("%s: %v", name, err)
		}
		writes, err := decodeMetadataWrites(result.DocumentMetadataWrites)
		if err != nil || len(writes) != len(stored.Writes) {
			t.Fatalf("%s: %v, %d writes", name, err, len(writes))
		}
		for i, write := range writes {
			var want struct {
				Writer string          `json:"writer"`
				Meta   json.RawMessage `json:"meta"`
				Schema json.RawMessage `json:"schema"`
			}
			if err := json.Unmarshal(stored.Writes[i], &want); err != nil {
				t.Fatal(err)
			}
			meta, _ := json.Marshal(nativeRecord(write.Meta))
			if write.Writer != want.Writer || canonicalJSON(t, meta) != canonicalJSON(t, want.Meta) {
				t.Errorf("%s write %d: %s %s, golden %s %s", name, i, write.Writer, meta, want.Writer, want.Meta)
			}
			if (write.Schema != nil) != (want.Schema != nil) {
				t.Errorf("%s write %d: schema %v, golden %s", name, i, write.Schema, want.Schema)
			}
		}
	}
}
