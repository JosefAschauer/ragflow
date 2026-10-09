package qdrant

import (
	"errors"
	"strings"
	"testing"

	"ragflow/internal/engine/types"
)

// Every Search refusal names the route that retrieves the fork's datasets
// (plan q1d3 v3 B3, the backstop behind the entries' guards) and stays an
// ErrUnsupported.
func TestSearchRefusalsNameTheForkRoute(t *testing.T) {
	e := NewDocEngine(nil, nil)
	for name, req := range map[string]*types.SearchRequest{
		"ranked":            {MatchExprs: []interface{}{"x"}, IndexNames: []string{"ragflow_t"}, KbIDs: []string{"kb"}},
		"several datasets":  {IndexNames: []string{"ragflow_t"}, KbIDs: []string{"kb1", "kb2"}},
		"filter without id": {IndexNames: []string{"ragflow_t"}, KbIDs: []string{"kb"}, Filter: map[string]interface{}{"available_int": 1}},
	} {
		_, err := e.Search(t.Context(), req)
		if !errors.Is(err, ErrUnsupported) || !strings.Contains(err.Error(), "fork datasets are retrieved through POST /api/v1/retrieval") {
			t.Errorf("%s: %v", name, err)
		}
	}
}
