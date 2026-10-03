package utility

import (
	"reflect"
	"testing"
)

// The cases below transcribe the fork's
// test/unit_test/common/test_update_metadata_to.py, then pin the remaining
// branches of common.metadata_utils.update_metadata_to (rebase invariant L7).

func assertMeta(t *testing.T, got, want map[string]any) {
	t.Helper()
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("metadata = %#v, want %#v", got, want)
	}
}

func outline(title string, depth float64) []any {
	return []any{map[string]any{"title": title, "depth": depth}}
}

func TestUpdateMetadataTo_MergesStringLists(t *testing.T) {
	base := map[string]any{"tags": []string{"a"}}
	UpdateMetadataTo(base, map[string]any{"tags": []any{"a", "b"}})
	assertMeta(t, base, map[string]any{"tags": []string{"a", "b"}})
}

func TestUpdateMetadataTo_PreservesBoolIntWhenMergingExisting(t *testing.T) {
	// Outline persist call shape: new fields first, existing document metadata second.
	merged := UpdateMetadataTo(
		map[string]any{"outline": outline("Ch1", 0)},
		map[string]any{"_isCurrent": true, "_version": float64(1), "_processStatus": float64(4), "category_code": "02"},
	)
	assertMeta(t, merged, map[string]any{"outline": outline("Ch1", 0), "_isCurrent": true,
		"_version": float64(1), "_processStatus": float64(4), "category_code": "02"})
}

func TestUpdateMetadataTo_KeepsFirstOutlineWhenExistingAlsoHasOutline(t *testing.T) {
	merged := UpdateMetadataTo(
		map[string]any{"outline": outline("new", 0)},
		map[string]any{"outline": outline("old", 1), "_version": float64(2)},
	)
	assertMeta(t, merged, map[string]any{"outline": outline("new", 0), "_version": float64(2)})
}

func TestUpdateMetadataTo_SkipsEmptyStringList(t *testing.T) {
	base := map[string]any{"tags": []string{"a"}}
	UpdateMetadataTo(base, map[string]any{"tags": []any{}, "other": []string{}})
	assertMeta(t, base, map[string]any{"tags": []string{"a"}})
}

func TestUpdateMetadataTo_PreservesFloatAndNone(t *testing.T) {
	merged := UpdateMetadataTo(map[string]any{}, map[string]any{"score": 1.5, "note": nil})
	assertMeta(t, merged, map[string]any{"score": 1.5, "note": nil})
}

func TestUpdateMetadataTo_PreservesDictWhenAbsent(t *testing.T) {
	merged := UpdateMetadataTo(map[string]any{}, map[string]any{"extra": map[string]any{"a": float64(1)}})
	assertMeta(t, merged, map[string]any{"extra": map[string]any{"a": float64(1)}})
}

func TestUpdateMetadataTo_SkipsDictWhenPresent(t *testing.T) {
	base := map[string]any{"extra": map[string]any{"a": float64(1)}}
	UpdateMetadataTo(base, map[string]any{"extra": map[string]any{"b": float64(2)}})
	assertMeta(t, base, map[string]any{"extra": map[string]any{"a": float64(1)}})
}

func TestUpdateMetadataTo_InsertsStructuredListWhenAbsent(t *testing.T) {
	merged := UpdateMetadataTo(map[string]any{}, map[string]any{"outline": outline("Ch1", 0)})
	assertMeta(t, merged, map[string]any{"outline": outline("Ch1", 0)})
}

func TestUpdateMetadataTo_DoesNotAppendStringToStructuredList(t *testing.T) {
	base := map[string]any{"outline": outline("Ch1", 0)}
	UpdateMetadataTo(base, map[string]any{"outline": "chapter"})
	assertMeta(t, base, map[string]any{"outline": outline("Ch1", 0)})
}

func TestUpdateMetadataTo_DoesNotExtendStructuredListWithStrings(t *testing.T) {
	base := map[string]any{"outline": outline("Ch1", 0)}
	UpdateMetadataTo(base, map[string]any{"outline": []string{"a", "b"}})
	assertMeta(t, base, map[string]any{"outline": outline("Ch1", 0)})
}

// Remaining fork branches.

func TestUpdateMetadataTo_ScalarReplacesScalarTarget(t *testing.T) {
	// mergeDocMetadata calls UpdateMetadataTo(fresh, stored): the stored
	// (second-argument) scalar wins for a shared key.
	merged := UpdateMetadataTo(map[string]any{"author": "NEWLY_EXTRACTED"}, map[string]any{"author": "STORED"})
	assertMeta(t, merged, map[string]any{"author": "STORED"})
}

func TestUpdateMetadataTo_StringListReplacesScalarTarget(t *testing.T) {
	merged := UpdateMetadataTo(map[string]any{"tags": "a"}, map[string]any{"tags": []string{"b", "b"}})
	assertMeta(t, merged, map[string]any{"tags": []string{"b"}})
}

func TestUpdateMetadataTo_StringAppendsToStringListTarget(t *testing.T) {
	// Engine reads return []any targets; they merge like the fork's lists.
	merged := UpdateMetadataTo(map[string]any{"tags": []any{"a", "b"}}, map[string]any{"tags": "b"})
	assertMeta(t, merged, map[string]any{"tags": []string{"a", "b"}})
	merged = UpdateMetadataTo(map[string]any{"tags": []any{"a"}}, map[string]any{"tags": []any{"c", "a"}})
	assertMeta(t, merged, map[string]any{"tags": []string{"a", "c"}})
}

func TestUpdateMetadataTo_EmptyStringsAreValues(t *testing.T) {
	merged := UpdateMetadataTo(map[string]any{}, map[string]any{"tags": []any{"a", "", "a"}, "only": []any{"", ""}, "s": ""})
	assertMeta(t, merged, map[string]any{"tags": []string{"a", ""}, "only": []string{""}, "s": ""})
}

func TestUpdateMetadataTo_MixedListIsStructured(t *testing.T) {
	merged := UpdateMetadataTo(map[string]any{}, map[string]any{"mixed": []any{"a", float64(1)}})
	assertMeta(t, merged, map[string]any{"mixed": []any{"a", float64(1)}})
	merged = UpdateMetadataTo(map[string]any{"mixed": []any{"x"}}, map[string]any{"mixed": []any{"a", float64(1)}})
	assertMeta(t, merged, map[string]any{"mixed": []any{"x"}})
}

func TestUpdateMetadataTo_ScalarsReplaceListTargetWhenNotString(t *testing.T) {
	merged := UpdateMetadataTo(map[string]any{"n": []string{"a"}}, map[string]any{"n": float64(3)})
	assertMeta(t, merged, map[string]any{"n": float64(3)})
}

func TestUpdateMetadataTo_NonObjectMeta(t *testing.T) {
	for _, meta := range []any{`{"b":"y"}`, []any{"a"}, nil, map[string]any{}} {
		merged := UpdateMetadataTo(map[string]any{"a": "x"}, meta)
		assertMeta(t, merged, map[string]any{"a": "x"})
	}
	if UpdateMetadataTo(nil, map[string]any{"k": "v"}) != nil {
		t.Fatal("nil target must stay nil")
	}
}

func TestUpdateMetadataTo_PresentBoolAndNoneReplace(t *testing.T) {
	// The fork treats bool/int/float/None as scalars: a present key is replaced.
	merged := UpdateMetadataTo(
		map[string]any{"_isCurrent": false, "note": "x", "_version": float64(1)},
		map[string]any{"_isCurrent": true, "note": nil, "_version": float64(2)},
	)
	assertMeta(t, merged, map[string]any{"_isCurrent": true, "note": nil, "_version": float64(2)})
}
