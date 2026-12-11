package qdrant

import (
	"errors"
	"fmt"
	"testing"

	"ragflow/internal/engine/types"
)

// The fields_cover_rows claim (types.MatchTextFieldsCoverRows, RC-644 C3): a
// strict subset of the indexed field set is served only with the claim; the
// claim does not admit a field outside the set, and a non-bool claim is refused.
func coverRowsPlan(fields []string, options map[string]any) error {
	_, err := planSearch(&types.SearchRequest{MatchExprs: []any{&types.MatchTextExpr{
		Fields: fields, MatchingText: "alpha beta", TopN: 16, ExtraOptions: options,
	}}})
	return err
}

var structureFallbackFields = []string{"content_ltks^10", "content_sm_ltks"}

// P11a: without the claim a subset is still refused.
func TestCoverRowsSubsetWithoutClaimRefused(t *testing.T) {
	if err := coverRowsPlan(structureFallbackFields, map[string]any{"original_query": "alpha beta"}); !errors.Is(err, ErrUnsupported) {
		t.Fatalf("subset without the claim: err = %v, want ErrUnsupported", err)
	}
}

// C3: with the claim the subset is served.
func TestCoverRowsSubsetWithClaimServed(t *testing.T) {
	err := coverRowsPlan(structureFallbackFields, map[string]any{"original_query": "alpha beta", types.MatchTextFieldsCoverRows: true})
	if err != nil {
		t.Fatalf("subset with the claim: err = %v, want served", err)
	}
}

// C3: the claim does not admit a field the index does not hold.
func TestCoverRowsUnknownFieldRefused(t *testing.T) {
	err := coverRowsPlan([]string{"content_ltks", "content_with_weight"}, map[string]any{types.MatchTextFieldsCoverRows: true})
	if !errors.Is(err, ErrUnsupported) {
		t.Fatalf("unindexed field with the claim: err = %v, want ErrUnsupported", err)
	}
}

// C3: a claim that is not a bool is refused, even over the full field set.
func TestCoverRowsNonBoolClaimRefused(t *testing.T) {
	if err := coverRowsPlan(nil, map[string]any{types.MatchTextFieldsCoverRows: "yes"}); !errors.Is(err, ErrUnsupported) {
		t.Fatalf("non-bool claim: err = %v, want ErrUnsupported", err)
	}
}

// C3: a false claim is no claim.
func TestCoverRowsFalseClaimRefused(t *testing.T) {
	if err := coverRowsPlan(structureFallbackFields, map[string]any{types.MatchTextFieldsCoverRows: false}); !errors.Is(err, ErrUnsupported) {
		t.Fatalf("subset with a false claim: err = %v, want ErrUnsupported", err)
	}
}

// indexedFieldList names every indexed field with its index boost; boost
// overrides one field's.
func indexedFieldList(override map[string]float64) []string {
	fields := make([]string, 0, len(lexicalFields))
	for _, f := range lexicalFields {
		boost := f.boost
		if b, ok := override[f.name]; ok {
			boost = b
		}
		fields = append(fields, fmt.Sprintf("%s^%g", f.name, boost))
	}
	return fields
}

// F4 (RC-644 review): the claim admits a strict subset only. The full field set
// with a boost other than the index's is refused with the claim as without it.
func TestCoverRowsFullSetForeignBoostRefused(t *testing.T) {
	fields := indexedFieldList(map[string]float64{"title_tks": 99})
	if err := coverRowsPlan(fields, map[string]any{types.MatchTextFieldsCoverRows: true}); !errors.Is(err, ErrUnsupported) {
		t.Fatalf("full set with a foreign boost and the claim: err = %v, want ErrUnsupported", err)
	}
}

// F4 control: the full set at the index's boosts is the indexed set and is
// served, with the claim or without it.
func TestCoverRowsFullSetIndexBoostsServed(t *testing.T) {
	for _, options := range []map[string]any{nil, {types.MatchTextFieldsCoverRows: true}} {
		if err := coverRowsPlan(indexedFieldList(nil), options); err != nil {
			t.Fatalf("full set at the index boosts, options %v: err = %v, want served", options, err)
		}
	}
}
