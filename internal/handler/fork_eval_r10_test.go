package handler

import (
	"context"
	"encoding/json"
	"fmt"
	"testing"

	"ragflow/internal/forkeval/symbols"
	"ragflow/internal/forkquery/route"
)

// r10Maps serves one symbol_maps answer from Await and Cached.
type r10Maps struct{ maps *route.SymbolMaps }

func (m r10Maps) Await(context.Context) (*route.SymbolMaps, error) { return m.maps, nil }
func (m r10Maps) Cached() *route.SymbolMaps                        { return m.maps }
func (r10Maps) RefreshAsync()                                      {}

const r10Repr = "PermissionError(13, 'Permission denied')"

// r10Answer is evalSymbolMaps with the R-10 fields: availableErr sets
// AvailableError (Available is then empty, as the worker answers it),
// listing sets one lexicon listing error.
func r10Answer(availableErr, listing bool) *route.SymbolMaps {
	maps := evalSymbolMaps()
	maps.ListingErrors = []string{}
	if availableErr {
		repr := r10Repr
		maps.AvailableError, maps.Available = &repr, []string{}
	}
	if listing {
		maps.ListingErrors = []string{"/config/symbol_maps: [Errno 13] Permission denied: '/config/symbol_maps'"}
	}
	return maps
}

// R-10 Auto cells (fork _resolve_auto/_classify_auto): R2 and R3 on each
// field alone and both, each with a healthy and an unreadable dataset config.
// A failed map-name listing answers ReadFailure before Detect; the lexicon's
// listing errors after it, so ConfigUnreadable wins over them alone.
func TestCoverageAutoListingFailures(t *testing.T) {
	unreadable := fmt.Errorf("%w: refused", symbols.ErrConfigUnreadable)
	cells := []struct {
		name                  string
		availableErr, listing bool
		detectErr             error
		want                  string
	}{
		{"available_error", true, false, nil, symbols.ReadFailure},
		{"listing_errors", false, true, nil, symbols.ReadFailure},
		{"both", true, true, nil, symbols.ReadFailure},
		{"available_error, config unreadable", true, false, unreadable, symbols.ReadFailure},
		{"listing_errors, config unreadable", false, true, unreadable, symbols.ConfigUnreadable},
		{"both, config unreadable", true, true, unreadable, symbols.ReadFailure},
	}
	for _, cell := range cells {
		env := newEvalEnv(t)
		env.h.Maps = r10Maps{r10Answer(cell.availableErr, cell.listing)}
		env.h.Detect = detectFailing(cell.detectErr, "tcm")
		if code, msg, _, raw := env.call(t, "POST", "/datasets/kb-1/coverage", "user-1", `{}`); code != 102 ||
			msg != cell.want || len(env.jobs.coverage) != 0 {
			t.Errorf("%s: R2 %s (jobs %v)", cell.name, raw, env.jobs.coverage)
		}
		_, _, data, raw := env.call(t, "GET", "/datasets/kb-1/coverage", "user-1", "")
		ready, hasReady := data["auto_ready"]
		transient := cell.want == symbols.ReadFailure
		if data["status"] != "none" || data["auto_error"] != cell.want || hasReady != transient ||
			(transient && ready != false) {
			t.Errorf("%s: R3 %s", cell.name, raw)
		}
	}
	// The control: without either field the same world resolves tcm.
	env := newEvalEnv(t)
	env.h.Maps = r10Maps{r10Answer(false, false)}
	if code, _, data, raw := env.call(t, "POST", "/datasets/kb-1/coverage", "user-1", `{}`); code != 0 ||
		data["symbol_map"] != "tcm" {
		t.Errorf("control R2: %s", raw)
	}
}

// R-10 explicit R2 (fork start_coverage): a failed map-name listing is the
// route's _read_error, {code 100, message repr, data null}; the lexicon's
// listing errors alone do not reach an explicit map.
func TestStartCoverageExplicitListingFailures(t *testing.T) {
	env := newEvalEnv(t)
	env.h.Maps = r10Maps{r10Answer(true, true)}
	code, msg, _, raw := env.call(t, "POST", "/datasets/kb-1/coverage", "user-1", `{"symbol_map": "tcm"}`)
	var body map[string]any
	_ = json.Unmarshal([]byte(raw), &body)
	data, hasData := body["data"]
	if code != 100 || msg != r10Repr || len(body) != 3 || !hasData || data != nil || len(env.jobs.coverage) != 0 {
		t.Errorf("available_error: %s, jobs %v", raw, env.jobs.coverage)
	}
	env = newEvalEnv(t)
	env.h.Maps = r10Maps{r10Answer(false, true)}
	if code, _, data, raw := env.call(t, "POST", "/datasets/kb-1/coverage", "user-1", `{"symbol_map": "tcm"}`); code != 0 ||
		data["status"] != "running" || data["symbol_map"] != "tcm" || len(env.jobs.coverage) != 1 {
		t.Errorf("listing_errors alone: %s, jobs %v", raw, env.jobs.coverage)
	}
}
