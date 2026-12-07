package forksettings

import (
	"encoding/json"
	"errors"
	"maps"
	"reflect"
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
		// P-RC267 U8 e5: a null quantization records none.
		"null quantization records none": {config: `{"enable_vision_rag":true,"vision_retrieval_id":"` + ref + `","vision_sparse_mode":"off","vision_quantization":null}`,
			enabled: true, settings: map[string]string{"vision_quantization": "none", "vision_sparse_mode": "off",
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

// TestVisionSchemaInputsOf pins the port of _vision_schema_inputs: Python
// truthiness, the full model id, the normalised quantization, the raw sparse
// pair, the effective stages (2 while vision is off), and Python's
// OverflowError of an infinite stages value while vision is on.
func TestVisionSchemaInputsOf(t *testing.T) {
	for name, c := range map[string]struct {
		config   string
		want     VisionSchemaInputs
		overflow bool
	}{
		"absent keys": {config: `{}`, want: VisionSchemaInputs{Quantization: "none", SparseMode: "off", SparseModel: "", Stages: 2}},
		// P-RC267 U8 e5: a null quantization is the V7 input none.
		"null quantization": {config: `{"enable_vision_rag":true,"vision_quantization":null}`,
			want: VisionSchemaInputs{Enable: true, Quantization: "none", SparseMode: "off", SparseModel: "", Stages: 2}},
		"vision on, full id, raw sparse pair": {config: `{"enable_vision_rag":1,"vision_retrieval_id":"m@a@P","vision_quantization":" INT8 ","vision_sparse_mode":"Sentence_Transformers","vision_sparse_model_id":"x","vision_search_stages":3}`,
			want: VisionSchemaInputs{Enable: true, Model: "m@a@P", Quantization: "int8", SparseMode: "Sentence_Transformers", SparseModel: "x", Stages: 3}},
		"falsy sparse values": {config: `{"enable_vision_rag":true,"vision_sparse_mode":"","vision_sparse_model_id":null}`,
			want: VisionSchemaInputs{Enable: true, Quantization: "none", SparseMode: "off", SparseModel: "", Stages: 2}},
		"vision off keeps 2 stages": {config: `{"enable_vision_rag":false,"vision_search_stages":3}`,
			want: VisionSchemaInputs{Quantization: "none", SparseMode: "off", SparseModel: "", Stages: 2}},
		"str of a number model": {config: `{"vision_retrieval_id":5}`,
			want: VisionSchemaInputs{Model: "5", Quantization: "none", SparseMode: "off", SparseModel: "", Stages: 2}},
		"overflow while vision is on": {config: `{"enable_vision_rag":true,"vision_search_stages":1e400}`, overflow: true},
		"overflow while vision is off": {config: `{"vision_search_stages":1e400}`,
			want: VisionSchemaInputs{Quantization: "none", SparseMode: "off", SparseModel: "", Stages: 2}},
	} {
		t.Run(name, func(t *testing.T) {
			config, err := DecodeConfig([]byte(c.config))
			if err != nil {
				t.Fatal(err)
			}
			got, err := VisionSchemaInputsOf(config)
			if c.overflow {
				if !errors.Is(err, ErrOverflow) {
					t.Fatalf("err = %v; want ErrOverflow", err)
				}
				return
			}
			if err != nil || !got.Equal(c.want) || !reflect.DeepEqual(got, c.want) {
				t.Fatalf("VisionSchemaInputsOf = %+v, %v; want %+v", got, err, c.want)
			}
		})
	}
}

// B22 (P-RC267 U7, second half): the --migrate backfill completes a dataset
// config with get_parser_config's defaults (dao backfillForkDataset through
// DatasetParserConfig); for absent keys the completed config reads the same
// enable flag, model, quantization and stages as the stored one. The sparse
// pair is not kept: the ProductionEnv defaults complete an absent pair to
// ('sentence_transformers', 'naver/splade-v3-distilbert') where the stored
// config reads the mode 'off' and an empty model, outside the route's bump
// and S2 check. That is RC-537, a registered pre-existing difference of the
// backfill, pinned here as it is.
func TestBackfillDefaultsKeepTheVisionSchemaInputs(t *testing.T) {
	for name, stored := range map[string]string{
		"empty":                    `{}`,
		"vision on, no other keys": `{"enable_vision_rag":true,"vision_retrieval_id":"m@a@P"}`,
		"vision on, sparse absent": `{"enable_vision_rag":true,"vision_retrieval_id":"m@a@P","vision_quantization":"int8","vision_search_stages":3}`,
	} {
		t.Run(name, func(t *testing.T) {
			config, err := DecodeConfig([]byte(stored))
			if err != nil {
				t.Fatal(err)
			}
			before, err := VisionSchemaInputsOf(config)
			if err != nil {
				t.Fatal(err)
			}
			completed, err := DatasetParserConfig("naive", CopyConfig(config), "llm-1", ProductionEnv())
			if err != nil {
				t.Fatal(err)
			}
			after, err := VisionSchemaInputsOf(completed)
			if err != nil || after.Enable != before.Enable || after.Model != before.Model ||
				after.Quantization != before.Quantization || after.Stages != before.Stages {
				t.Fatalf("inputs after the backfill = %+v, %v; before %+v", after, err, before)
			}
			// RC-537: the absent pair reads ('off', '') before and the
			// ProductionEnv defaults after.
			if !pyEqual(before.SparseMode, "off") || !pyEqual(before.SparseModel, "") ||
				!pyEqual(after.SparseMode, "sentence_transformers") || !pyEqual(after.SparseModel, SPLADEModel) {
				t.Fatalf("sparse pair before %s, after %s", before.sparseRepr(), after.sparseRepr())
			}
		})
	}
}

// B23 (P-RC267 U7): VisionChangeDecision against the vendored
// _vision_change_decision (dataset_api_service.py:423-452), rule by rule in
// prod's order, with the inert cells and the lab's stage rule (a raise to 3
// with points is refused whatever the schema, RC-333).
func TestVisionChangeDecision(t *testing.T) {
	const base = `"enable_vision_rag":true,"vision_retrieval_id":"m@a@P","vision_quantization":"none","vision_sparse_mode":"sentence_transformers","vision_sparse_model_id":"s"`
	cfg := func(over string) string {
		if over == "" {
			return `{` + base + `}`
		}
		return `{` + base + `,` + over + `}`
	}
	modelText := func(points string) string {
		return "Cannot change vision retrieval model from 'm@a@P' to 'm@b@P2' while the dataset holds " + points +
			" vision point(s). Delete all documents first or create a new dataset."
	}
	stageText := func(points string) string {
		return "Vision search stages cannot change to 3 while the dataset's vision collection holds " + points + " point(s): " +
			"points indexed with 2 stages carry no global vector, and Qdrant cannot add it to them. Delete the dataset's documents " +
			"first (points left without a document need an operator cleanup), or create a new dataset with 3 stages. " +
			"(lab refusal fork_vision_settings_stages_points)"
	}
	for name, c := range map[string]struct {
		old, next       string
		current, legacy int
		decision        VisionDecision
		message         string
	}{
		"equal":                                  {old: cfg(""), next: cfg(""), current: 5, decision: VisionDecisionNone},
		"equal under a non-V7 key":               {old: cfg(""), next: cfg(`"vision_topk":7`), current: 5, decision: VisionDecisionNone},
		"inert: off/off quantization":            {old: cfg(`"enable_vision_rag":false`), next: cfg(`"enable_vision_rag":false,"vision_quantization":"int8"`), current: 5, decision: VisionDecisionNone},
		"inert: off/off stages":                  {old: cfg(`"enable_vision_rag":false,"vision_search_stages":2`), next: cfg(`"enable_vision_rag":false,"vision_search_stages":3`), current: 5, decision: VisionDecisionNone},
		"off/off model change, empty":            {old: cfg(`"enable_vision_rag":false`), next: cfg(`"enable_vision_rag":false,"vision_retrieval_id":"m@b@P2"`), decision: VisionDecisionBump},
		"off/off model change, points":           {old: cfg(`"enable_vision_rag":false`), next: cfg(`"enable_vision_rag":false,"vision_retrieval_id":"m@b@P2"`), current: 1, decision: VisionDecisionRefuse, message: modelText("1")},
		"off/off sparse change, points":          {old: cfg(`"enable_vision_rag":false`), next: cfg(`"enable_vision_rag":false,"vision_sparse_mode":"off"`), legacy: 1, decision: VisionDecisionRefuse},
		"model change, legacy points only":       {old: cfg(""), next: cfg(`"vision_retrieval_id":"m@b@P2"`), legacy: 2, decision: VisionDecisionRefuse, message: modelText("2")},
		"model change, both counted":             {old: cfg(""), next: cfg(`"vision_retrieval_id":"m@b@P2"`), current: 3, legacy: 2, decision: VisionDecisionRefuse, message: modelText("5")},
		"model change, empty":                    {old: cfg(""), next: cfg(`"vision_retrieval_id":"m@b@P2"`), decision: VisionDecisionBump},
		"provider part change is a model change": {old: cfg(""), next: cfg(`"vision_retrieval_id":"m@a@Q"`), current: 1, decision: VisionDecisionRefuse},
		"model rule before the sparse rule":      {old: cfg(""), next: cfg(`"vision_retrieval_id":"m@b@P2","vision_sparse_mode":"off"`), current: 1, decision: VisionDecisionRefuse, message: modelText("1")},
		"model rule before the stage rule":       {old: cfg(""), next: cfg(`"vision_retrieval_id":"m@b@P2","vision_search_stages":3`), current: 1, decision: VisionDecisionRefuse, message: modelText("1")},
		"S2: sparse off with points": {old: cfg(""), next: cfg(`"vision_sparse_mode":"off"`), current: 4, decision: VisionDecisionRefuse,
			message: "Vision sparse settings cannot change from ('sentence_transformers', 's') to ('off', 's') while the dataset holds 4 vision " +
				"point(s): the stored sparse vectors use the old vocabulary. Delete all documents first or create a new dataset."},
		"S2: sparse model change, legacy only": {old: cfg(""), next: cfg(`"vision_sparse_model_id":"t"`), legacy: 1, decision: VisionDecisionRefuse,
			message: "Vision sparse settings cannot change from ('sentence_transformers', 's') to ('sentence_transformers', 't') while the dataset " +
				"holds 1 vision point(s): the stored sparse vectors use the old vocabulary. Delete all documents first or create a new dataset."},
		"S2: off to on with points is in place":      {old: cfg(`"vision_sparse_mode":"off","vision_sparse_model_id":null`), next: cfg(""), current: 5, decision: VisionDecisionInPlace},
		"S2: off to on, legacy points only":          {old: cfg(`"vision_sparse_mode":"off","vision_sparse_model_id":null`), next: cfg(""), legacy: 5, decision: VisionDecisionBump},
		"sparse change, empty":                       {old: cfg(""), next: cfg(`"vision_sparse_mode":"off"`), decision: VisionDecisionBump},
		"quantization, legacy points only":           {old: cfg(""), next: cfg(`"vision_quantization":"int8"`), legacy: 3, decision: VisionDecisionBump},
		"quantization, points":                       {old: cfg(""), next: cfg(`"vision_quantization":"int8"`), current: 3, decision: VisionDecisionInPlace},
		"enable off with points":                     {old: cfg(""), next: cfg(`"enable_vision_rag":false`), current: 3, decision: VisionDecisionInPlace},
		"enable on, empty":                           {old: cfg(`"enable_vision_rag":false`), next: cfg(""), decision: VisionDecisionBump},
		"stage raise with points":                    {old: cfg(`"vision_search_stages":2`), next: cfg(`"vision_search_stages":3`), current: 4, decision: VisionDecisionRefuse, message: stageText("4")},
		"stage raise counts the current points only": {old: cfg(`"vision_search_stages":2`), next: cfg(`"vision_search_stages":3`), current: 4, legacy: 9, decision: VisionDecisionRefuse, message: stageText("4")},
		"stage raise, current empty bumps":           {old: cfg(`"vision_search_stages":2`), next: cfg(`"vision_search_stages":3`), legacy: 4, decision: VisionDecisionBump},
		"vision on at 3 with points":                 {old: cfg(`"enable_vision_rag":false,"vision_search_stages":3`), next: cfg(`"vision_search_stages":3`), current: 2, decision: VisionDecisionRefuse, message: stageText("2")},
		"stages 3 to 2 with points":                  {old: cfg(`"vision_search_stages":3`), next: cfg(`"vision_search_stages":2`), current: 4, decision: VisionDecisionInPlace},
	} {
		t.Run(name, func(t *testing.T) {
			decode := func(text string) VisionSchemaInputs {
				config, err := DecodeConfig([]byte(text))
				if err != nil {
					t.Fatal(err)
				}
				in, err := VisionSchemaInputsOf(config)
				if err != nil {
					t.Fatal(err)
				}
				return in
			}
			decision, message := VisionChangeDecision(decode(c.old), decode(c.next), c.current, c.legacy)
			if decision != c.decision || (c.message != "" && message != c.message) || (decision == VisionDecisionRefuse) != (message != "") {
				t.Fatalf("decision = %d %q; want %d %q", decision, message, c.decision, c.message)
			}
		})
	}
}
