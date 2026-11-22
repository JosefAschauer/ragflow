package api

import (
	"context"
	"errors"
	"testing"

	"ragflow/internal/forkeval/symbols"
	"ragflow/internal/forkquery/route"
)

// oneKBStore answers KnowledgebaseByID with kb or err; every other Store
// method is unused here.
type oneKBStore struct {
	route.Store
	kb  *route.Knowledgebase
	err error
}

func (s oneKBStore) KnowledgebaseByID(context.Context, string) (*route.Knowledgebase, error) {
	return s.kb, s.err
}

// RC-237 S4: a fork profile whose stored parser_config cannot be parsed as a
// JSON object (another JSON value, malformed, not UTF-8) fails with
// symbols.ErrConfigUnreadable (permanent); a store error and a valid config
// do not.
func TestForkEvalKBsConfigUnreadable(t *testing.T) {
	for _, text := range []string{"[1]", "not json", "{\"symbol_domain\": \"\xff\"}"} {
		kb := &route.Knowledgebase{ID: "kb-1", Profile: true, ParserConfig: text}
		_, found, err := forkEvalKBs{rows: oneKBStore{kb: kb}}.ParserConfig(context.Background(), "kb-1")
		if found || !errors.Is(err, symbols.ErrConfigUnreadable) {
			t.Errorf("%q: found %v, %v", text, found, err)
		}
	}
	storeErr := errors.New("db down")
	if _, _, err := (forkEvalKBs{rows: oneKBStore{err: storeErr}}).ParserConfig(context.Background(), "kb-1"); !errors.Is(err, storeErr) ||
		errors.Is(err, symbols.ErrConfigUnreadable) {
		t.Errorf("store error: %v", err)
	}
	kb := &route.Knowledgebase{ID: "kb-1", Profile: true, ParserConfig: `{"symbol_domain": "tcm"}`}
	cfg, found, err := forkEvalKBs{rows: oneKBStore{kb: kb}}.ParserConfig(context.Background(), "kb-1")
	if v, _ := cfg.Get("symbol_domain"); err != nil || !found || v != "tcm" {
		t.Errorf("valid config: %v %v %v", v, found, err)
	}
}
