package forksettings

import (
	"encoding/json"
	"errors"
	"math/big"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
)

// Port branches the golden corpus does not reach (mutation-test survivors).

func TestEmptyParentChildSetsNoChildrenDelimiter(t *testing.T) {
	// get_parser_config: `elif pc:` — an empty parent_child (here on a method
	// without defaults, so nothing fills it) leaves children_delimiter unset.
	got, err := GetParserConfig("tag", map[string]any{"parent_child": map[string]any{}}, ProductionEnv())
	if err != nil {
		t.Fatal(err)
	}
	if v, ok := got["children_delimiter"]; ok {
		t.Fatalf("children_delimiter = %#v, want unset", v)
	}
}

func TestPropagationWithoutPreviousWritesNullValues(t *testing.T) {
	// previous_parser_config None: every present vision key is wanted, also a
	// null one, which then overwrites a document's value. With a previous {}
	// a null key compares equal ({}.get(k) is None) and is not wanted.
	config := map[string]any{"vision_retrieval_id": nil}
	docs := []ListedDocument{{ID: "d1", ParserConfig: map[string]any{"vision_retrieval_id": "m@i@P"}}}
	run := func(previous map[string]any, hasPrevious bool) (written map[string]map[string]any) {
		written = map[string]map[string]any{}
		err := PropagateVisionSettings(config, previous, hasPrevious,
			func() ([]ListedDocument, error) { return docs, nil },
			func(id string, changed map[string]any) error { written[id] = changed; return nil })
		if err != nil {
			t.Fatal(err)
		}
		return written
	}
	if got := run(nil, false); len(got) != 1 || !pyEqual(got["d1"], map[string]any{"vision_retrieval_id": nil}) {
		t.Fatalf("previous None: wrote %v, want d1 {vision_retrieval_id: null}", got)
	}
	if got := run(map[string]any{}, true); len(got) != 0 {
		t.Fatalf("previous {}: wrote %v, want nothing", got)
	}
}

// Review F-c fixes (review_f_c.md); Python behaviour probed on production's
// interpreter (CPython 3.13.11) or read from the vendored source.

func TestDuplicateNameLookupFailureIsReturned(t *testing.T) {
	// R1: the fork's DocumentService.query raising aborts the PATCH before
	// any write; a failed lookup must not read as "no duplicate".
	errLookup := errors.New("query failed")
	failing := func(string) ([]string, error) { return nil, errLookup }
	doc := DocumentRow{ParserID: "naive", Name: "a.pdf"}
	if r, err := validateDocumentUpdateFields(map[string]any{"name": "b.pdf"}, doc, failing); r != nil || !errors.Is(err, errLookup) {
		t.Fatalf("validateDocumentUpdateFields = %v, %v; want the lookup error", r, err)
	}
	body := map[string]any{"name": "b.pdf", "parser_config": map[string]any{"chunk_token_num": json.Number("256")}}
	if plan, err := PlanDocumentPatch(body, doc, map[string]any{}, ProductionEnv(), failing); plan != nil || !errors.Is(err, errLookup) {
		t.Fatalf("PlanDocumentPatch = %v, %v; want no plan and the lookup error", plan, err)
	}
}

func TestPropagationKeepsEarlierWriteErrors(t *testing.T) {
	// C4: the fork's loop raises on a bad row after earlier writes failed;
	// the returned error carries both causes.
	errWrite := errors.New("write failed")
	for name, bad := range map[string]ListedDocument{
		"parser_config not an object": {ID: "d2", ParserConfig: "x"},
		"progress not a number":       {ID: "d2", Progress: "x", ParserConfig: map[string]any{}},
	} {
		docs := []ListedDocument{{ID: "d1", ParserConfig: map[string]any{}}, bad}
		err := PropagateVisionSettings(map[string]any{"enable_vision_rag": true}, nil, false,
			func() ([]ListedDocument, error) { return docs, nil },
			func(id string, _ map[string]any) error { return errWrite })
		if !errors.Is(err, errWrite) || !(errors.Is(err, ErrNotObject) || errors.Is(err, ErrType)) {
			t.Errorf("%s: error %v; want the d1 write error and the d2 cause", name, err)
		}
	}
}

func TestDefaultsWriteOverANonObjectRowIsErrType(t *testing.T) {
	// R3: dfs_update on a stored config that is not a dict is the fork's
	// TypeError on the F-SET-1 path as on the merge path.
	w := ConfigWrite{Config: map[string]any{"chunk_token_num": json.Number("512")}, DefaultsFor: "naive"}
	for _, stored := range []any{nil, "x", []any{}} {
		if after, written, err := ApplyConfigWrite(stored, w); written || !errors.Is(err, ErrType) {
			t.Errorf("ApplyConfigWrite(%#v, defaults) = %v, %v, %v; want ErrType", stored, after, written, err)
		}
	}
	if _, written, err := ApplyConfigWrite(map[string]any{}, w); !written || err != nil {
		t.Errorf("ApplyConfigWrite({}, defaults) = %v, %v; want written", written, err)
	}
}

func TestAudioHintOnlyWhereAParserConfigAvoidsTheLookup(t *testing.T) {
	// R4: get_parser_config refuses `audio` with a parser_config too, so the
	// sentinel carries no hint; the chunk-method switches add it.
	const hint = "send a parser_config"
	_, err := GetParserConfig("audio", map[string]any{"chunk_token_num": json.Number("1")}, ProductionEnv())
	if !errors.Is(err, ErrAudioDefaults) || strings.Contains(err.Error(), hint) {
		t.Errorf("GetParserConfig(audio, config) = %v; want ErrAudioDefaults without the hint", err)
	}
	_, err = planChunkMethodUpdate(map[string]any{"chunk_method": "audio"}, DocumentRow{ParserID: "naive"}, ProductionEnv())
	if !errors.Is(err, ErrAudioDefaults) || !strings.Contains(err.Error(), hint) {
		t.Errorf("update_chunk_method(audio) = %v; want ErrAudioDefaults with the hint", err)
	}
	err = DatasetChunkMethodBlock(map[string]any{"parser_id": "audio"}, "naive", map[string]any{}, ProductionEnv())
	if !errors.Is(err, ErrAudioDefaults) || !strings.Contains(err.Error(), hint) {
		t.Errorf("dataset chunk-method block(audio) = %v; want ErrAudioDefaults with the hint", err)
	}
}

func TestPrecheckRefusesBeforeAnyWrite(t *testing.T) {
	// R5: the route runs Precheck before its meta_fields and rename writes;
	// it answers the reset refusal with no write and no reset.
	doc := DocumentRow{ParserID: "naive", Name: "a.pdf"}
	refusal := Refusal{Code: common.CodeDataError, Message: "parse in progress"}
	r := &docRecorder{calls: []any{}, stored: map[string]any{"chunk_token_num": json.Number("128")}, row: doc, refuses: true, refusal: refusal}
	plan, err := PlanDocumentPatch(map[string]any{"chunk_method": "book"}, doc, map[string]any{}, ProductionEnv(), r.docsNamed(nil))
	if err != nil {
		t.Fatal(err)
	}
	got, err := plan.Precheck(r)
	if err != nil || got == nil || *got != refusal {
		t.Fatalf("Precheck = %v, %v; want the reset refusal", got, err)
	}
	if len(r.calls) != 1 || !pyEqual(r.calls[0], map[string]any{"call": "reset_document_for_reparse", "parser_id": "book", "pipeline_id": "", "refused": true}) {
		t.Fatalf("Precheck calls %v; want only the refused reset check", r.calls)
	}
	if !pyEqual(r.stored, map[string]any{"chunk_token_num": json.Number("128")}) {
		t.Fatalf("Precheck wrote %v", r.stored)
	}
	validation := &DocumentPlan{Refusal: &Refusal{Code: common.CodeArgumentError, Message: "x"}, Steps: plan.Steps}
	if got, _ := validation.Precheck(r); got != validation.Refusal || len(r.calls) != 1 {
		t.Fatalf("Precheck with a validation refusal = %v (calls %v); want it, without a reset check", got, r.calls)
	}
	r.refuses = false
	if got, err := plan.Precheck(r); got != nil || err != nil {
		t.Fatalf("Precheck without a refusal = %v, %v", got, err)
	}
}

func TestRemapCollisionIsDeterministic(t *testing.T) {
	// C5: a source key carrying the target name wins; among renamed keys the
	// first in sorted order. Go's map order is random: repeat.
	for range 64 {
		got := RemapDictionaryKeys(map[string]any{"chunk_num": 1, "chunk_count": 2, "doc_num": 3}, nil)
		if !pyEqual(got, map[string]any{"chunk_count": json.Number("2"), "document_count": json.Number("3")}) {
			t.Fatalf("default map collision = %v", got)
		}
		got = RemapDictionaryKeys(map[string]any{"b": 2, "a": 1}, map[string]string{"a": "x", "b": "x"})
		if !pyEqual(got, map[string]any{"x": json.Number("1")}) {
			t.Fatalf("aliases collision = %v", got)
		}
	}
}

func TestEnrichmentBackfillReadsATypedTaskStatus(t *testing.T) {
	// R6 follow-up: DocumentRow.Run is an entity.TaskStatus, and a re-read
	// that carries it must count as DONE like the fork's "3".
	q := EnrichmentBackfill(map[string]any{}, map[string]any{"artifact_enrichment_enabled": true}, func() (DocumentState, bool) {
		return DocumentState{ID: "d1", Run: entity.TaskStatusDone}, true
	})
	if q == nil || q.DocumentID != "d1" {
		t.Fatalf("EnrichmentBackfill with Run entity.TaskStatusDone = %v; want queued", q)
	}
}

func TestApplyKBDatasetReadErrorIsReturned(t *testing.T) {
	// R2: the fork surfaces the database exception, not "Can't find this
	// dataset!".
	errRead := errors.New("db down")
	_, err := ApplyKB(map[string]any{"apply_kb": true}, map[string]any{}, func() (any, bool, error) { return nil, false, errRead })
	if !errors.Is(err, errRead) || errors.Is(err, ErrDatasetNotFound) {
		t.Fatalf("ApplyKB = %v; want the read error", err)
	}
}

func TestUsableContextOverflowsLikePythonFloat(t *testing.T) {
	// C1: math.floor(effective * 0.92) converts the int to a float first:
	// float(2**1024 - 2**970) is OverflowError, one less rounds to DBL_MAX.
	boundary := new(big.Int).Sub(new(big.Int).Lsh(big.NewInt(1), 1024), new(big.Int).Lsh(big.NewInt(1), 970))
	if _, err := usableContext(boundary); !errors.Is(err, ErrOverflow) {
		t.Fatalf("usableContext(2**1024 - 2**970) error %v; want ErrOverflow", err)
	}
	below := new(big.Int).Sub(boundary, big.NewInt(1))
	if u, err := usableContext(below); err != nil || u.Sign() <= 0 {
		t.Fatalf("usableContext(2**1024 - 2**970 - 1) = %v, %v; want a positive value", u, err)
	}
}

func TestGraphragOverflowInTheFallbackIsReturned(t *testing.T) {
	// C1: _nonnegative_int catches TypeError and ValueError only; int(inf)
	// (a 1e400 token: Python's json reads inf) raises out of both resolver
	// calls, so the fork's GET fails.
	config := map[string]any{"llm_id": "chat@inst@Provider", "graphrag": map[string]any{"entity_extract_max_completion_tokens": json.Number("1e400")}}
	_, err := GraphragEffectiveLimits(config, GraphragLookups{
		TenantLLMID: func() (string, bool) { return "", false },
		ModelConfig: func(string) (map[string]any, error) { return map[string]any{"max_tokens": json.Number("8192")}, nil },
	}, ProductionEnv())
	if !errors.Is(err, ErrOverflow) {
		t.Fatalf("GraphragEffectiveLimits error %v; want ErrOverflow", err)
	}
}

// TestConfigWriteReplansFromTheLockedRow pins the PATCH's write against a
// concurrent one (review_f_e finding 4): two PATCHes planned from one stale
// read each keep the other's key, because the write re-derives the fork's
// merge from the row the writer locks (UpdateDocumentConfig) instead of
// writing the stale read's full snapshot back.
func TestConfigWriteReplansFromTheLockedRow(t *testing.T) {
	stale := map[string]any{"chunk_token_num": json.Number("128"), "layout_recognize": "DeepDOC", "keep": map[string]any{"x": json.Number("1")}}
	doc := DocumentRow{ParserID: "naive", Name: "a.pdf"}
	write := func(body string) ConfigWrite {
		t.Helper()
		req, err := DecodeConfig([]byte(body))
		if err != nil {
			t.Fatal(err)
		}
		r := &docRecorder{calls: []any{}, row: doc}
		plan, err := PlanDocumentPatch(req, doc, copyObject(stale), ProductionEnv(), r.docsNamed(nil))
		if err != nil || plan.Refusal != nil || len(plan.Steps) == 0 || plan.Steps[0].Kind != StepWriteConfig {
			t.Fatalf("plan %s = %+v, %v", body, plan, err)
		}
		return plan.Steps[0].Write
	}
	a := write(`{"parser_config":{"chunk_token_num":256,"keep":{"y":2}}}`)
	b := write(`{"parser_config":{"layout_recognize":"Docling","keep":{"z":3}}}`)
	rowB, written, err := ApplyConfigWrite(copyObject(stale), b)
	if err != nil || !written {
		t.Fatalf("B = %v, %v", written, err)
	}
	rowAB, written, err := ApplyConfigWrite(rowB, a)
	if err != nil || !written {
		t.Fatalf("A over B = %v, %v", written, err)
	}
	want := map[string]any{"chunk_token_num": json.Number("256"), "layout_recognize": "Docling",
		"keep": map[string]any{"x": json.Number("1"), "y": json.Number("2"), "z": json.Number("3")}}
	if !pyEqual(rowAB, want) {
		t.Fatalf("row after B then A (both planned from one read) = %v; want %v", rowAB, want)
	}
}
