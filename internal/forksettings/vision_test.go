package forksettings

import (
	"encoding/json"
	"errors"
	"maps"
	"slices"
	"testing"
)

// TestVisionAdmission pins the port of the sidecar's vision_admission
// (canonical_plan.py) on a dataset config: the enable predicate, the
// refusals in the fork's order, and the recorded snapshot, which must equal
// the run's byte for byte (the gateway compares it with the record). The
// admitted snapshot is the lab-data fixture's (labdata columns_test.go).
func TestVisionAdmission(t *testing.T) {
	ref := "jinaai/jina-embeddings-v4@default@HuggingFace"
	for name, c := range map[string]struct {
		config   string
		enabled  bool
		refused  []string
		settings map[string]string
	}{
		"off":           {config: `{"enable_vision_rag":false,"vision_sparse_mode":"bm25"}`},
		"absent is off": {config: `{}`},
		"production defaults": {config: `{"enable_vision_rag":true,"vision_retrieval_id":"` + ref + `","vision_sparse_mode":"sentence_transformers","vision_sparse_model_id":"naver/splade-v3-distilbert","vision_quantization":"none"}`,
			enabled: true, settings: map[string]string{"vision_quantization": "none", "vision_sparse_mode": "sentence_transformers",
				"vision_sparse_model_id": "naver/splade-v3-distilbert", "vision_retrieval_id": ref}},
		"sparse off drops the model, mode normalised": {config: `{"enable_vision_rag":1,"vision_retrieval_id":"` + ref + `","vision_sparse_mode":" OFF ","vision_sparse_model_id":"x","vision_quantization":" INT8 "}`,
			enabled: true, settings: map[string]string{"vision_quantization": "int8", "vision_sparse_mode": "off",
				"vision_sparse_model_id": "", "vision_retrieval_id": ref}},
		"falsy mode is off": {config: `{"enable_vision_rag":true,"vision_retrieval_id":"` + ref + `","vision_sparse_mode":null}`,
			enabled: true, settings: map[string]string{"vision_quantization": "none", "vision_sparse_mode": "off",
				"vision_sparse_model_id": "", "vision_retrieval_id": ref}},
		"model stripped": {config: `{"enable_vision_rag":true,"vision_retrieval_id":"` + ref + `","vision_sparse_mode":"Sentence_Transformers","vision_sparse_model_id":" naver/splade-v3-distilbert "}`,
			enabled: true, settings: map[string]string{"vision_quantization": "none", "vision_sparse_mode": "sentence_transformers",
				"vision_sparse_model_id": "naver/splade-v3-distilbert", "vision_retrieval_id": ref}},
		"every refusal in order": {config: `{"enable_vision_rag":true,"vision_adaptive_scope":true,"vision_sparse_mode":"bm25"}`,
			enabled: true, refused: []string{"vision:model_ref", "vision:sparse_mode"}},
		// Adaptive scope is admitted: on a PDF it changes no vision unit (the
		// fork's page skip intersects with the native pages either way).
		"adaptive scope admitted": {config: `{"enable_vision_rag":true,"vision_adaptive_scope":true,"vision_retrieval_id":"` + ref + `","vision_sparse_mode":"off"}`,
			enabled: true, settings: map[string]string{"vision_quantization": "none", "vision_sparse_mode": "off",
				"vision_sparse_model_id": "", "vision_retrieval_id": ref}},
		"tenant id only is legacy": {config: `{"enable_vision_rag":true,"tenant_vision_retrieval_id":"tm-1","vision_sparse_mode":"off"}`,
			enabled: true, refused: []string{"vision:legacy_model"}},
		"legacy name": {config: `{"enable_vision_rag":true,"vision_retrieval_id":"jina@HuggingFace","vision_sparse_mode":"off"}`,
			enabled: true, refused: []string{"vision:legacy_model"}},
		"non-string reference": {config: `{"enable_vision_rag":true,"vision_retrieval_id":5,"vision_sparse_mode":"off"}`,
			enabled: true, refused: []string{"vision:legacy_model"}},
		"other sparse model": {config: `{"enable_vision_rag":true,"vision_retrieval_id":"` + ref + `","vision_sparse_mode":"sentence_transformers","vision_sparse_model_id":"other"}`,
			enabled: true, refused: []string{"vision:sparse_model"}},
		"sparse model missing": {config: `{"enable_vision_rag":true,"vision_retrieval_id":"` + ref + `","vision_sparse_mode":"sentence_transformers"}`,
			enabled: true, refused: []string{"vision:sparse_model"}},
		"container mode": {config: `{"enable_vision_rag":true,"vision_retrieval_id":"` + ref + `","vision_sparse_mode":["off"]}`,
			enabled: true, refused: []string{"vision:sparse_mode"}},
	} {
		t.Run(name, func(t *testing.T) {
			config, err := DecodeConfig([]byte(c.config))
			if err != nil {
				t.Fatal(err)
			}
			enabled, refused, settings := VisionAdmission(config)
			if enabled != c.enabled || !slices.Equal(refused, c.refused) || !maps.Equal(settings, c.settings) || (settings == nil) != (c.settings == nil) {
				t.Fatalf("VisionAdmission = %v %v %v; want %v %v %v", enabled, refused, settings, c.enabled, c.refused, c.settings)
			}
		})
	}
}

// TestCopyConfigIsDeep pins that a second pass over a copied request cannot
// see the first pass's in-place edits.
func TestCopyConfigIsDeep(t *testing.T) {
	original := map[string]any{"parser_config": map[string]any{"a": []any{json.Number("1")}}}
	copied := CopyConfig(original)
	copied["parser_config"].(map[string]any)["a"].([]any)[0] = "x"
	if original["parser_config"].(map[string]any)["a"].([]any)[0] != json.Number("1") {
		t.Fatal("CopyConfig shares nested values")
	}
}

// TestVisionStagesRaised pins the stage step's condition (RC-247 D-1): vision
// on in the new config and the effective stages going from below 3 to 3; an
// infinite float (Python's int() raises OverflowError, uncaught by the fork)
// is an error, never read as 2. The value ports are the golden's.
func TestVisionStagesRaised(t *testing.T) {
	for name, c := range map[string]struct {
		stored, next string
		raised       bool
		overflow     bool
	}{
		"2 to 3":                          {stored: `{"enable_vision_rag":true,"vision_search_stages":2}`, next: `{"enable_vision_rag":true,"vision_search_stages":3}`, raised: true},
		"absent to 3":                     {stored: `{"enable_vision_rag":true}`, next: `{"enable_vision_rag":true,"vision_search_stages":3}`, raised: true},
		"vision off to on at 3":           {stored: `{"enable_vision_rag":false,"vision_search_stages":3}`, next: `{"enable_vision_rag":true,"vision_search_stages":3}`, raised: true},
		"3 to 3":                          {stored: `{"enable_vision_rag":true,"vision_search_stages":3}`, next: `{"enable_vision_rag":true,"vision_search_stages":3}`},
		"3 to 2":                          {stored: `{"enable_vision_rag":true,"vision_search_stages":3}`, next: `{"enable_vision_rag":true,"vision_search_stages":2}`},
		"2 to 2":                          {stored: `{"enable_vision_rag":true,"vision_search_stages":2}`, next: `{"enable_vision_rag":true,"vision_search_stages":2}`},
		"vision off at 3":                 {stored: `{"enable_vision_rag":true,"vision_search_stages":2}`, next: `{"enable_vision_rag":false,"vision_search_stages":3}`},
		"2 to an invalid 4":               {stored: `{"enable_vision_rag":true,"vision_search_stages":2}`, next: `{"enable_vision_rag":true,"vision_search_stages":4}`},
		"stored overflow":                 {stored: `{"enable_vision_rag":true,"vision_search_stages":1e400}`, next: `{"enable_vision_rag":true,"vision_search_stages":3}`, overflow: true},
		"next overflow":                   {stored: `{"enable_vision_rag":true,"vision_search_stages":2}`, next: `{"enable_vision_rag":true,"vision_search_stages":1e400}`, overflow: true},
		"next overflow after a stored 3":  {stored: `{"enable_vision_rag":true,"vision_search_stages":3}`, next: `{"enable_vision_rag":true,"vision_search_stages":-1e400}`},
		"overflow while vision stays off": {stored: `{"vision_search_stages":1e400}`, next: `{"enable_vision_rag":false,"vision_search_stages":1e400}`},
	} {
		t.Run(name, func(t *testing.T) {
			stored, err := DecodeConfig([]byte(c.stored))
			if err != nil {
				t.Fatal(err)
			}
			next, err := DecodeConfig([]byte(c.next))
			if err != nil {
				t.Fatal(err)
			}
			raised, err := VisionStagesRaised(stored, next)
			if c.overflow != errors.Is(err, ErrOverflow) || (!c.overflow && err != nil) || raised != c.raised {
				t.Fatalf("VisionStagesRaised = %v, %v; want %v (overflow %v)", raised, err, c.raised, c.overflow)
			}
		})
	}
}
