// Package symbols is the fork's symbol-scope decision for coverage and
// evaluation (wp9_design.md §3.1, U7): vision_pipeline._detect_symbol_domains
// (the dataset's parser_config.symbol_domain, else the documents' "domain"
// meta field, else none) and corpus_coverage.select_symbol_map with the
// fork's messages. The known domains and the available map names are the
// probe worker's (its symbol_maps answer), never Go's own file listing.
package symbols

import (
	"context"
	"errors"
	"sort"

	"ragflow/internal/common"
	"ragflow/internal/pyvalue"

	"go.uber.org/zap"
)

// KBReader reads a dataset's fork parser_config (KnowledgebaseService.get_by_id
// then kb.parser_config). found false is the fork's (False, None); an error is
// a failed read, which the fork's get_by_id also answers as (False, None).
type KBReader interface {
	ParserConfig(ctx context.Context, kbID string) (config *pyvalue.Dict, found bool, err error)
}

// DomainFunc is Detect bound to its readers: the domains of kbIDs given the
// probe worker's known domains (nil is None) and Detect's read error.
type DomainFunc func(ctx context.Context, kbIDs []string, known []string) ([]string, error)

// ErrConfigUnreadable marks a KBReader error that no retry clears: the
// dataset's stored parser_config cannot be parsed as a JSON object (not UTF-8,
// malformed, nested too deep, or another JSON value) (RC-237 (b)).
var ErrConfigUnreadable = errors.New("dataset parser_config cannot be parsed as a JSON object")

// The Auto answers on a Detect error (RC-237 (b)): ReadFailure for a read
// that may succeed on retry, ConfigUnreadable for ErrConfigUnreadable.
const (
	ReadFailure      = "Symbol-domain detection could not read the dataset's settings or documents. Try again."
	ConfigUnreadable = "Symbol-domain detection cannot read this dataset's parser_config: it cannot be parsed as a JSON object."
)

// ReprSorted is repr(sorted(names)) of a list of str.
func ReprSorted(names []string) string {
	sorted := append([]string(nil), names...)
	sort.Strings(sorted)
	return reprList(sorted)
}

// DocMetaReader answers the keys of the flattened "domain" meta field of the
// datasets' documents (DocMetadataService.get_flatted_meta_by_kbs(kb_ids)
// ["domain"]): str() of every non-None value of every document.
type DocMetaReader interface {
	DomainValues(ctx context.Context, kbIDs []string) ([]string, error)
}

// Detect is _detect_symbol_domains(kb_ids): the sorted known domains the
// datasets resolve to, or nil for None (the symbol contract is off). A failed
// dataset read is skipped and a failed doc-meta read yields none, as in the
// fork (both logged); the error joins every read that failed (RC-237 (b)),
// so a caller can tell a database error from a dataset that resolves nothing.
func Detect(ctx context.Context, kbIDs []string, known []string, kbs KBReader, meta DocMetaReader) ([]string, error) {
	if len(kbIDs) == 0 {
		return nil, nil
	}
	var failures []error
	knownSet := map[string]bool{}
	for _, d := range known {
		knownSet[d] = true
	}
	configured := map[string]bool{}
	for _, id := range kbIDs {
		cfg, found, err := kbs.ParserConfig(ctx, id)
		if err != nil {
			common.Warn("symbol domains: dataset read failed, skipped", zap.String("kb_id", id), zap.Error(err))
			failures = append(failures, err)
			continue
		}
		if !found || cfg == nil {
			continue
		}
		value, _ := cfg.Get("symbol_domain")
		addKnown(configured, value, knownSet)
	}
	if len(configured) > 0 {
		return sortedKeys(configured), errors.Join(failures...)
	}
	values, err := meta.DomainValues(ctx, kbIDs)
	if err != nil {
		common.Warn("symbol-domain meta_fields fallback failed", zap.Strings("kb_ids", kbIDs), zap.Error(err))
		return nil, errors.Join(append(failures, err)...)
	}
	detected := map[string]bool{}
	list := make([]any, len(values))
	for i, v := range values {
		list[i] = v
	}
	addKnown(detected, list, knownSet)
	if len(detected) > 0 {
		return sortedKeys(detected), errors.Join(failures...)
	}
	return nil, errors.Join(failures...)
}

// addKnown is _known: a str or a list, each str item whose
// strip().lower() is a known domain.
func addKnown(out map[string]bool, values any, known map[string]bool) {
	var items []any
	switch v := values.(type) {
	case string:
		items = []any{v}
	case []any:
		items = v
	default:
		return
	}
	for _, item := range items {
		s, isText := item.(string)
		if !isText {
			continue
		}
		if d := pyvalue.Lower(pyvalue.Strip(s)); known[d] {
			out[d] = true
		}
	}
}

func sortedKeys(m map[string]bool) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	sort.Strings(out) // byte order on valid UTF-8 is code-point order (Python's sorted)
	return out
}

// Select is select_symbol_map(domains, available): the one candidate (the
// resolved domains that are available map names), or "" and the fork's
// reason. domains nil is None.
func Select(domains []string, available []string) (string, string) {
	names := map[string]bool{}
	for _, a := range available {
		names[a] = true
	}
	var candidates []string
	for _, d := range domains {
		if names[d] {
			candidates = append(candidates, d)
		}
	}
	sort.Strings(candidates)
	switch len(candidates) {
	case 1:
		return candidates[0], ""
	case 0:
		sortedAvailable := append([]string(nil), available...)
		sort.Strings(sortedAvailable)
		return "", "No symbol map resolves for this dataset. Set the dataset's parser_config.symbol_domain, name the " +
			"dataset after a map, or apply a 'domain' meta field. Available maps: " + reprList(sortedAvailable)
	}
	return "", "Dataset resolves multiple symbol domains " + reprList(candidates) + "; pass an explicit symbol_map."
}

// reprList is repr() of a list of str.
func reprList(items []string) string {
	list := make([]any, len(items))
	for i, s := range items {
		list[i] = s
	}
	return pyvalue.Repr(list)
}
