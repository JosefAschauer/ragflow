package forksettings

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"reflect"
	"sort"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
)

// The F-a golden (vision_sidecar/testdata/fork_settings_golden.json): the
// fork's own functions run by harness/gen_fork_settings_golden.py over the
// corpus, each case also under the lab rules (lab_output / lab_exception).
const goldenPath = "../../vision_sidecar/testdata/fork_settings_golden.json"

// portedPieces is header.extracted as these ports were written against it:
// each vendored piece's sha256 and the Go code that ports it. A regenerated
// golden whose piece hash moved names the ports to re-check.
var portedPieces = map[string]struct{ sha, ports string }{
	"Base (validation, F-b)":                                       {"b72a223a6bf3f43e62b80a084bf27088322e319689be8d33c145fe7f662ae2ed", "validator worker (F-b): decides which inputs reach the ports (`validated`)"},
	"CreateDatasetReq (validation, F-b)":                           {"345c301f319e545e180086602f9f552dfee86f6f2f5ba15bc93adbb97f1fca73", "validator worker (F-b)"},
	"DocumentService._ENRICHMENT_CONFIG_KEYS":                      {"9b9b4dd630416ea7a4596ae73cabc7b1cb1d0fb2bd5fe72f53a3d4d688051929", "enrichmentConfigKeys"},
	"DocumentService.apply_enrichment_override_reset":              {"7074cc8cff4e3b7bc95cf566f3facd94a110c51cf294354c6e46a66e4c85361b", "applyEnrichmentOverrideReset"},
	"DocumentService.trigger_enrichment_backfill_on_config_change": {"d1fa5e8548757290c74cc88f48ba354ccdd5f09912c1eb0a964d7d7cdc7c8ba3", "EnrichmentBackfill"},
	"DocumentService.update_parser_config (pure part)":             {"9844961f4e959f48533141732bdf2b6203aab116296b5b282bd36d1f983bba45", "ApplyConfigWrite (the early return, the merge_parser_config write)"},
	"FILE_NAME_LEN_LIMIT":                                          {"f9412cd5db3b0d62379c9e63bb07cce405dc5abe529bd69fe10060d5c9b0c87f", "FileNameLenLimit"},
	"FileType":                                                     {"bbf5f620ede876dc0c5e872c8a43638b6aac3870d06eefda0e74c9aeda10661d", "FileTypeVisual, FileTypeAural"},
	"OcrLanguage (validation, F-b)":                                {"07fa291f8e8cc9f641807da7cabaaa4a724eb3a09d3cbeaad21385e19b6f7c67", "validator worker (F-b): the typed parser_config.ext check (`validated`)"},
	"ParserConfig (validation, F-b)":                               {"4950c2fba2e33f9e2cd13b62096c974e3a63478a2f12e2aa40b066516bdb3244", "validator worker (F-b)"},
	"RetCode":                                                      {"c577b2b9caec63f284ddfb0eb57bf03d5c3b9bcae749fd424f0edd90c7093fa1", "common.CodeExceptionError, CodeArgumentError, CodeDataError (internal/common)"},
	"TaskStatus":                                                   {"a504360867f2387b9f7a79b1c5334593d17e28cb8d562d282f3cf42e10e687e5", "entity.TaskStatusUnstart..TaskStatusSchedule (internal/entity)"},
	"UpdateDatasetReq (validation, F-b)":                           {"ed2e94d279ab55f2898192c5a20530217b2bb3e0bb7e797557e036d58ea0354b", "validator worker (F-b)"},
	"UpdateDocumentReq (validation, F-b)":                          {"8200ddb36b8792f9e3834e1e5d5359ada8df2cd259b72e3a0c883fda47d4493e", "validator worker (F-b); PlanDocumentPatch's model of update_doc_req"},
	"VISION_COLLECTION_SUFFIX":                                     {"8f24a4c6779361bad507d780a5e59ea5bc84128c777cdf4a6aaf84231f47a6a0", "qdrant.VisionCollectionNames (internal/engine/qdrant)"},
	"METHOD_INDEPENDENT_FORK_KEYS":                                 {"bbd43b88c49c500561273b3bde4efac295bb48d7b3ab9564f9d05451eca053e3", "methodIndependentForkKeys"},
	"VISION_PARSER_CONFIG_KEYS":                                    {"b18f6e6405315d3136829b5bc79b71886b8278b34d621bf00e771051324fe500", "visionParserConfigKeys"},
	"_DATASET_EXT_FIELDS":                                          {"165a8bd2d293a76de53457b70c3eb5651da48ce96e23312aefa0ba017cd9247d", "datasetExtFields"},
	"_effective_vision_stages":                                     {"b08ce63056f85ef0078edd73c7f12c3708de6cf5ba8d3a87b793c555b8627ab6", "EffectiveVisionStages"},
	"_auto_metadata_parser_fields":                                 {"2e5a05632e613df6b56e10371fa2007cb6e46cf22c8e10f6c93c64cbe56b0265", "mapAutoMetadataConfig"},
	"_compilation_template_group_id_changed":                       {"cf8fdb1eb285741daffbf6bfbc24a0718028e2503087bc8c9919a9a94bcaa05b", "templateGroupIDsChanged"},
	"_dataset_ext_fields":                                          {"808bedfad674349f18a948b328fdaa5d38c0adbf47e1717519a7b65a900fa68f", "DatasetExtFields, extFloat (pyvalue.FloatRepr)"},
	"_deployment_limit":                                            {"d78041472498d7cdaa51b4669bd9faa513c8360b783c7fb05965c02a4bb5b556", "deploymentLimit, pyvalue.ParseInt"},
	"_flatten_parser_config_ext":                                   {"9d0eb9774d66b0a7dd52a1a8e74a87f1aac19a83c96559a6815a38b198bc0a3c", "flattenParserConfigExt"},
	"_graphrag_effective_limits":                                   {"358136fa588e25033b0e45c9624cd36bf85c182079f5a96eac902e35d1f0e3cc", "GraphragEffectiveLimits, registeredContext"},
	"_is_json_schema":                                              {"15e356b9c355c0bacf3386a19bdd013c0e44a0d8dc0b43922f4b6f714c0bda25", "isJSONSchema"},
	"_is_metadata_list":                                            {"f402bdaaba24b5610a69a4fd63e829157766e6626078ec66a6c9dc0410fc08d6", "isMetadataList"},
	"_merge_parser_config":                                         {"bcd647d3ae5b53a2f1decf274aa1b876eedc93fe570936f18ed09aa59bf2a495", "mergeParserConfig"},
	"_normalize_legacy_raptor_config":                              {"c13a59c2b086ae4095f1f7f8d536c30ee2a317fc6f9c9759fcbe810fe396215f", "NormalizeLegacyRaptorConfig"},
	"_normalize_parser_config_compilation_template_group_ids":      {"b3aeaa432afc36ccbb690ac21068d89264b985246256ed820b8f37f64695b929", "normalizeTemplateGroupIDs"},
	"_parser_config_compilation_template_group_ids":                {"58b4eedfbef7dbd2dc029173a273b98f15677f9d5116af73c19906ed0aa74a22", "templateGroupIDs, normalizeGroupIDList"},
	"_propagate_vision_settings_to_unparsed_documents":             {"b3daa8fb7c9246bec7a8efc8ae2c549a15ce0f80a874072c625d6c2d24170125", "visionSettingsWanted, PropagateVisionSettings"},
	"_run_sync apply_kb block":                                     {"3a95b9f5ca1945410dae3d8b5f8bad00570e4d28caca9f8dc33a186d239dde1f", "ApplyKB"},
	"_vision_change_decision":                                      {"abad41b8aaf83016cbf1946073faca2437945375faf095cb74abd40d3a29c90b", "VisionChangeDecision (the lab's stage rule RC-333)"},
	"_vision_off_change_is_inert":                                  {"60092457a3d27aefb13627255e0b188091e373c4eb80e793e3e5088fd2fe9bc9", "VisionChangeInert"},
	"_vision_schema_inputs":                                        {"bfedc43c40a50c97f7105da77e1e4f93416757d5db03d26aef296419b9a13f4f", "VisionSchemaInputsOf, VisionSchemaInputs.Equal"},
	"_write_reset_fields config write":                             {"350a3ab8b2eae1744adb8126b37c5becdbde6cd67189372129e86cfeabbd6d02", "DocumentPlan.Execute (the config write after the last reset and BeforeWrites)"},
	"deep_merge":                                                   {"48d1401f74d3c006fb27dd3e33289caa93f6907532427565df42535e1bfb5be8", "deepMerge"},
	"document_ocr_override_changed":                                {"6d2cd79d34c2e8eee87ae5c579b04d1bc9d8287479aa4123967deee8e2f90fa1", "documentOCROverrideChanged"},
	"flatten_document_parser_config_ext":                           {"c0df116174691fa17ea5e0d6a556ccc4b787bc8d0e82b62fa8ee6aaa6c6bebc9", "flattenDocumentParserConfigExt"},
	"get_parser_config":                                            {"b86c283832f1448c27c1c74e7b6bce18312fd2b9958aeed0727effb170980c19", "GetParserConfig, baseParserDefaults, methodDefaults"},
	"merge_document_parser_config":                                 {"130f71fd657d8c0a6dd8fef87388e61f238bd82ae36788d5fe193b72ade078e9", "mergeDocumentParserConfig"},
	"merge_parser_config":                                          {"87a77b75f7420e490a3b634138a8e4a3705ecf99cc22cf691e6d367fc5dbf5fc", "ApplyConfigWrite (explicit raptor clear F-SET-13, RemoveKeys)"},
	"metadata_schema":                                              {"c3371545726a9015c1fdbaf82a88162668e2f1ac406ba1d927703c32d59e9d62", "metadataSchema"},
	"normalize_ocr_config":                                         {"92d8971dc26ac2a8a79891164977e57cd0b23aadeab84189d77140494b145bb9", "normalizeOCRConfig, ocrWord (pyvalue.Lower)"},
	"rag/graphrag/config.py (module)":                              {"7621c799cecd81f4798c7890eb56b68c5bd314d35cdea7101e190d71f5ff0791", "resolveGraphragLimits and its constants"},
	"remap_dictionary_keys":                                        {"b597a37c8af3d40843b68fd183879d78584d59a862190b9746a65bc6c296595d", "RemapDictionaryKeys"},
	"turn2jsonschema":                                              {"e02d38bd4df3337298949cb530b251ec8e5d47d0959b31ec9292dcd470898436", "Turn2JSONSchema"},
	"update_chunk_method":                                          {"b1250fb09855fb2f29677cd541a3c6698b204642f3346b0378ac6789028484b1", "planChunkMethodUpdate, chunkMethodSteps, ApplyConfigWrite (DefaultsFor); the carried write is PlanDocumentPatch's StepWriteConfig"},
	"update_dataset chunk-method block":                            {"7e95b96b601aa2489191fe9e20d2b1ce4c5854ac29e267cb5c1e29eb444e1969", "DatasetChunkMethodBlock"},
	"update_dataset ext + auto_metadata_config block":              {"8ff12d3259a69c9b12839b5737d00c398dca5206ccea5fd320de746a0696ef64", "ApplyDatasetExt"},
	"update_dataset parent_child + merge block":                    {"b56185d5f695722eb0dd293d8b6493c1bed28f743644e14de6f2b62cfe1d09ca", "DatasetParserConfigBlock"},
	"update_dataset embedding guard + pagerank refusal":            {"40e5ccf3e507eb6d866756bde59d85f4956236ce41d6c73bfb12e817df99e5ef", "service/dataset updateForkDatasetPass (the embedding guard), forkEmbeddingGuard"},
	"update_dataset vision guard block":                            {"964b617baf5e98934cffacbb6513d3dc5e1a4cec5c534aead5679d1609c6a8e5", "PlanVisionGuard (full id, RC-332)"},
	"update_document parser_config block":                          {"f622249bc1cb668947cc60e7890b312576d2d16782ef409f2c1d2306367b80c3", "PlanDocumentPatch (parser_config block, remove_keys)"},
	"update_document parser_config write":                          {"3a068cc9b14787e96953ef46e7f5279a3f7c6842fe47d8c7d9dbae98d1a26045", "PlanDocumentPatch (the StepWriteConfig and StepEnrichmentTrigger steps; no trigger on a reset, inv-224), DocumentPlan.Execute (the defaults write after BeforeWrites)"},
	"update_document reparse block":                                {"85b3ff7babd1d8b06778da87cb72df5cbbb9ada971ae082c133d3eabd5eb80bc", "PlanDocumentPatch (reparse block), DocumentPlan.Precheck, DocumentPlan.Execute (every reset before the config write)"},
	"update_document reparse precondition":                         {"c8de92a87618cca5975aa753bca911bfa093d1108c11b369ae8efdb3de7d00a9", "DocumentPlan.Precheck (DocumentEffects.CheckReset)"},
	"update_metadata_config write":                                 {"f2037442d4bf0cc5ab72e77e147311ad5f26906405475833f8962f4af066df0b", "metadataConfigWrite"},
	"validate_chunk_method":                                        {"361eb3d74242ec4281fb998cdf383e379e667994fb334c119c325678eabf8ee3", "validateChunkMethod"},
	"validate_document_name":                                       {"27752a911967fe8100c1014762d200204103f052f796311f829886dbd6fe2e75", "validateDocumentName, pathSuffix, pyvalue.Lower"},
	"validate_document_update_fields":                              {"fa1ba6dc137d52662fa128676f7449fd31c99fa0d5ecb0c5037331580a45f767", "validateDocumentUpdateFields"},
	"validate_immutable_fields":                                    {"f37466b60623d85faa81a1de609c78d961d5c9136efaf2c25683ef19f3984556", "validateImmutableFields, isClose"},
	"vision_index_name":                                            {"6fae01f50355f8448e3baca33f6b7c200198d16dd9e706e189866a7315f4f619", "qdrant.VisionName, LegacyVisionName (internal/engine/qdrant)"},
	"vision_quantization":                                          {"680dba78bda2ce127cd550c1758453763b982bdcaef203a73de59f2c6a39550d", "VisionQuantization, pyvalue.Lower"},
	"vision_search_stages":                                         {"5a90b8abb20baac4c43b1d592e6b4800a6c0ca16c04dbde6eae1c6ef294ea95e", "VisionSearchStages, pyInt"},
	// RC-357 / RC-377 (P-RC267 U8-G): the converge rule and the route's texts.
	"VISION_GENERATION_MAX":                {"693766ccf0a729d50c5318f10eb9e1395a958b4fd03b18e0728c2448984983ec", "qdrant.MaxVisionGeneration (internal/engine/qdrant)"},
	"_checked_generation":                  {"4313c3f4a1b71300623f4ffd762d05b8c46c67a7b22b0e33dcd4fffcbedf5435", "qdrant.VisionName's generation bound (internal/engine/qdrant)"},
	"CONVERGED":                            {"ae44680eeb7e44fdb4f56c3e0cfac4aae1cc169f8d4c185a6965a7760860ee5d", "ConvergeConverged"},
	"UNCONVERGED":                          {"ea23f2b38baa5f5a068a8b962b4e3062543dbd60a53a1634582b94898ee859e8", "ConvergeUnconverged"},
	"UNKNOWN":                              {"ea018c48ccd92169de5efdbc8dafc3059837b6c2813807ffa1781a255d3f3803", "ConvergeUnknown"},
	"COLLECTION_LEVEL":                     {"4ae03e95546caff2359bf9dd28e9f8426354abb6631b952775e082203137cc71", "VisionStateUnknownCollectionLevel"},
	"ConvergeOutcome":                      {"02490a79c1e7b389949ef0ff45d2d360b4fe8abe26ccb272bcaa6c555dadd139", "ConvergeOutcome (None is \"\")"},
	"_converge":                            {"9b9c39a7a2946c585b57cddd62af87794111e2bbfdc296fee827f079ebfc2d1f", "ConvergeVisionQuantization (its recover is converge_vision_quantization's unexpected-error branch)"},
	"_VISION_CONVERGE_DEADLINE_S":          {"6761a337888e089f0585c7bfd21503d03eb70631da57c540de85f1a6169691e5", "ConvergeDeadline"},
	"_VISION_COLLECTION_LEVEL":             {"252f3b958c9df89f5d6952120d82e753fe12b49d1ed40924379070b1730b5351", "VisionStateUnknownCollectionLevel"},
	"_ConvergeHandle":                      {"7a3e54ea06a74f1f26da06f80028f42e95f182d651b1d792d096eb4dca9797c9", "ConvergeResponseText's submitted and outcome (the route's handle; a submit cannot fail in Go)"},
	"_converge_failure_text":               {"ad5e25b93f94c5705ea44ca0f309da6690d85058ee43eaeb1c30119f45f9468d", "ConvergeFailureText"},
	"_converge_response_text":              {"54dbbb226dc8ac88bc975b2d378e48425c6082aa8de9bb574b607af29cb2409c", "ConvergeResponseText (the text after the route's one look at the outcome)"},
	"_post_commit_result":                  {"aa2bf4143bb8fe6a7739bafad6f4284dbc89c2f28eb0e7e129609a80e5a5ddc6", "PostCommitMessage"},
	"update_dataset PageRank failure text": {"aeb9c72214d545c50bd652cc8852f9705e5e2b3f3b5acc3b49156c82e682485f", "PageRankNotAppliedText"},
	"vision_token_pool":                    {"d1a182bd9bb5e173cd011235a4e408787ab14ec228a2bd178d397724b9e083cb", "none: the fork only logs a token-pool change (no store step, no decision)"},
}

type goldenCase struct {
	Name      string                 `json:"name"`
	Input     map[string]any         `json:"input"`
	Output    json.RawMessage        `json:"output"`
	Exception *struct{ Type string } `json:"exception"`
	LabOutput json.RawMessage        `json:"lab_output"`
	Deviation string                 `json:"deviation"`
}

type golden struct {
	Header struct {
		Extracted map[string]struct {
			SHA256 string `json:"sha256"`
		} `json:"extracted"`
		Env struct {
			Values map[string]string `json:"values"`
		} `json:"env"`
		DocumentFixtureDefaults map[string]any `json:"document_fixture_defaults"`
		ResetRefusalFixture     struct {
			Code    int    `json:"code"`
			Message string `json:"message"`
		} `json:"reset_refusal_fixture"`
	} `json:"header"`
	Helpers map[string]struct {
		Cases []goldenCase `json:"cases"`
	} `json:"helpers"`
}

func loadGolden(t *testing.T) *golden {
	t.Helper()
	raw, err := os.ReadFile(goldenPath)
	if err != nil {
		t.Fatalf("read golden: %v", err)
	}
	var g golden
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	if err := dec.Decode(&g); err != nil {
		t.Fatalf("decode golden: %v", err)
	}
	return &g
}

func decodeNumbers(t *testing.T, raw []byte) any {
	t.Helper()
	var v any
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	if err := dec.Decode(&v); err != nil {
		t.Fatalf("decode: %v", err)
	}
	return v
}

// canonical round-trips a Go value through JSON so it compares with the
// golden's decoded values (numbers as tokens).
func canonical(t *testing.T, v any) any {
	t.Helper()
	raw, err := json.Marshal(v)
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	return decodeNumbers(t, raw)
}

// sortedKeys records a key set as the golden does a frozenset: sorted.
func sortedKeys(set map[string]bool) []string {
	keys := make([]string, 0, len(set))
	for k := range set {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	return keys
}

func TestGoldenPiecesMatchThePorts(t *testing.T) {
	g := loadGolden(t)
	for piece, entry := range g.Header.Extracted {
		port, ok := portedPieces[piece]
		switch {
		case !ok:
			t.Errorf("golden piece %q has no port entry: port it and record its hash", piece)
		case port.sha != entry.SHA256:
			t.Errorf("golden piece %q moved (golden %s, ported against %s): re-check %s", piece, entry.SHA256, port.sha, port.ports)
		}
	}
	for piece := range portedPieces {
		if _, ok := g.Header.Extracted[piece]; !ok {
			t.Errorf("port entry %q is not in the golden", piece)
		}
	}
}

func TestGoldenEnvIsProductionEnv(t *testing.T) {
	g := loadGolden(t)
	if !reflect.DeepEqual(map[string]string(ProductionEnv()), g.Header.Env.Values) {
		t.Fatalf("ProductionEnv() = %v, golden header.env = %v", ProductionEnv(), g.Header.Env.Values)
	}
}

// result is a runner's answer: the output the golden records, or an error.
type result struct {
	out any
	err error
}

type runner func(t *testing.T, g *golden, in map[string]any) result

var exceptionClass = map[string]error{
	"ValueError":     ErrUnknownChunkMethod,
	"AttributeError": ErrNotObject,
	"LookupError":    ErrDatasetNotFound,
}

// portedElsewhere are golden helpers whose port is outside this package; their
// own package runs the cases.
var portedElsewhere = map[string]string{
	"update_dataset embedding guard block": "internal/service/dataset TestForkGuardSettingsGolden",
}

func TestGoldenCases(t *testing.T) {
	g := loadGolden(t)
	runners := goldenRunners()
	for name := range g.Helpers {
		if _, ok := runners[name]; !ok && portedElsewhere[name] == "" {
			t.Errorf("golden helper %q has no runner", name)
		}
	}
	for name := range runners {
		if _, ok := g.Helpers[name]; !ok {
			t.Errorf("runner %q has no golden helper", name)
		}
	}
	for name, helper := range g.Helpers {
		run := runners[name]
		if run == nil {
			continue
		}
		for _, c := range helper.Cases {
			t.Run(name+"/"+c.Name, func(t *testing.T) { checkCase(t, g, run, c) })
		}
	}
}

func checkCase(t *testing.T, g *golden, run runner, c goldenCase) {
	in := canonical(t, c.Input).(map[string]any)
	res := run(t, g, in)
	switch {
	case c.LabOutput != nil:
		compare(t, res, decodeNumbers(t, c.LabOutput))
	case c.Exception != nil:
		class, ok := exceptionClass[c.Exception.Type]
		if !ok {
			t.Fatalf("no Go error for the fork's %s", c.Exception.Type)
		}
		if !errors.Is(res.err, class) {
			t.Fatalf("want %s (%v), got out=%s err=%v", c.Exception.Type, class, js(res.out), res.err)
		}
	default:
		compare(t, res, decodeNumbers(t, c.Output))
	}
}

func compare(t *testing.T, res result, want any) {
	t.Helper()
	if res.err != nil {
		t.Fatalf("unexpected error: %v", res.err)
	}
	got := canonical(t, res.out)
	if !outputsEqual(got, want) {
		t.Fatalf("mismatch\n got: %s\nwant: %s", js(got), js(want))
	}
}

// outputsEqual compares a runner's output with the golden's. In an output
// with a `calls` journal the effectful calls compare in strict order and the
// get_parser_config records as a multiset (the same records, any position):
// get_parser_config (api_utils.py) is pure, its arguments and two
// environment reads, and Go computes the method defaults at plan time where
// the fork computes them right before its reset or write. Nothing else is
// relaxed.
func outputsEqual(got, want any) bool {
	g, okG := got.(map[string]any)
	w, okW := want.(map[string]any)
	if !okG || !okW {
		return reflect.DeepEqual(got, want)
	}
	gCalls, gHas := g["calls"].([]any)
	wCalls, wHas := w["calls"].([]any)
	if !gHas || !wHas {
		return reflect.DeepEqual(got, want)
	}
	if len(g) != len(w) {
		return false
	}
	for k, v := range w {
		if k == "calls" {
			continue
		}
		if gv, ok := g[k]; !ok || !reflect.DeepEqual(gv, v) {
			return false
		}
	}
	gEffects, gDefaults := splitDefaultsCalls(gCalls)
	wEffects, wDefaults := splitDefaultsCalls(wCalls)
	return reflect.DeepEqual(gEffects, wEffects) && reflect.DeepEqual(gDefaults, wDefaults)
}

func TestGoldenCallsComparator(t *testing.T) {
	gpc := func(method string) map[string]any {
		return map[string]any{"call": "get_parser_config", "chunk_method": method}
	}
	reset := map[string]any{"call": "reset_document_for_reparse", "parser_id": "book", "pipeline_id": ""}
	write := map[string]any{"call": "DocumentService.update_parser_config"}
	out := func(calls ...any) map[string]any {
		return map[string]any{"return": nil, "calls": calls, "stored_after": map[string]any{"a": json.Number("1")}}
	}
	want := out(reset, gpc("book"), write)
	for _, c := range []struct {
		name  string
		got   any
		equal bool
	}{
		{"the same journal", out(reset, gpc("book"), write), true},
		{"a moved get_parser_config", out(gpc("book"), reset, write), true},
		{"a swapped reset and write", out(gpc("book"), write, reset), false},
		{"a missing get_parser_config", out(reset, write), false},
		{"a duplicate get_parser_config", out(gpc("book"), reset, gpc("book"), write), false},
		{"a changed get_parser_config argument", out(reset, gpc("naive"), write), false},
		{"another key differs", map[string]any{"return": nil, "calls": []any{reset, gpc("book"), write}, "stored_after": map[string]any{}}, false},
		{"an extra key", map[string]any{"return": nil, "calls": []any{reset, gpc("book"), write}, "stored_after": map[string]any{"a": json.Number("1")}, "x": nil}, false},
	} {
		if got := outputsEqual(c.got, want); got != c.equal {
			t.Errorf("%s: outputsEqual = %v, want %v", c.name, got, c.equal)
		}
	}
}

// splitDefaultsCalls separates a journal into its effectful calls (in
// order) and its get_parser_config records (as sorted JSON, a multiset).
func splitDefaultsCalls(calls []any) (effects []any, defaults []string) {
	effects = []any{}
	defaults = []string{}
	for _, c := range calls {
		if m, ok := c.(map[string]any); ok && m["call"] == "get_parser_config" {
			defaults = append(defaults, js(m))
			continue
		}
		effects = append(effects, c)
	}
	sort.Strings(defaults)
	return effects, defaults
}

func js(v any) string {
	raw, err := json.Marshal(v)
	if err != nil {
		return fmt.Sprintf("%#v", v)
	}
	return string(raw)
}

// ----- input helpers ---------------------------------------------------------

func obj(v any) map[string]any {
	m, _ := v.(map[string]any)
	return m
}

func str(v any) string {
	s, _ := v.(string)
	return s
}

func sliceOf(v any) []any {
	l, _ := v.([]any)
	return l
}

func envOf(g *golden, in map[string]any) Env {
	if raw, ok := in["env"]; ok {
		env := Env{}
		for k, v := range obj(raw) {
			env[k] = str(v)
		}
		return env
	}
	return Env(g.Header.Env.Values)
}

var taskStatusByName = map[string]entity.TaskStatus{
	"UNSTART": entity.TaskStatusUnstart, "RUNNING": entity.TaskStatusRunning, "CANCEL": entity.TaskStatusCancel,
	"DONE": entity.TaskStatusDone, "FAIL": entity.TaskStatusFail, "SCHEDULE": entity.TaskStatusSchedule,
}

// fixtureInt is int() of a fixture number that fits in int64.
func fixtureInt(t *testing.T, v any) int64 {
	t.Helper()
	i, err := pyInt(v)
	if err != nil || !i.IsInt64() {
		t.Fatalf("fixture number %v: %v", v, err)
	}
	return i.Int64()
}

// documentFixture is header.document_fixture_defaults with the case's doc
// over it, as the generator's Row builds it.
func documentFixture(t *testing.T, g *golden, doc map[string]any) (DocumentRow, []string) {
	t.Helper()
	fields := canonical(t, g.Header.DocumentFixtureDefaults).(map[string]any)
	for k, v := range doc {
		fields[k] = v
	}
	run, ok := taskStatusByName[str(fields["run"])]
	if !ok {
		t.Fatalf("doc fixture run %v is not a TaskStatus member", fields["run"])
	}
	chunkNum, tokenNum := fixtureInt(t, fields["chunk_num"]), fixtureInt(t, fields["token_num"])
	progress, _ := pyFloat(fields["progress"])
	var names []string
	for _, n := range fields["docs_from_name"].([]any) {
		names = append(names, str(n))
	}
	return DocumentRow{
		ParserID: str(fields["parser_id"]), PipelineID: str(fields["pipeline_id"]), Run: run,
		Type: str(fields["type"]), Name: str(fields["name"]),
		ChunkNum: chunkNum, TokenNum: tokenNum, Progress: progress,
	}, names
}

// ----- the document row store the fork's services stand for -----------------

// docRecorder is the generator's Row + DocumentService + reset stubs: it
// records the calls in the generator's vocabulary and holds the stored
// parser_config.
type docRecorder struct {
	calls   []any
	stored  any
	row     DocumentRow
	refuses bool
	refusal Refusal
	// checked are the configurations CheckReset was given.
	checked []map[string]any
	// blocked: CheckReset is the PATCH route's reparse_blocked (recorded
	// itself); otherwise it is update_chunk_method's reset refusing.
	blocked bool
}

func (r *docRecorder) resetCall(rs Reset, refused bool) map[string]any {
	call := map[string]any{"call": "reset_document_for_reparse"}
	if rs.ParserID != nil {
		call["parser_id"] = *rs.ParserID
	}
	if rs.PipelineID != nil {
		call["pipeline_id"] = *rs.PipelineID
	}
	if refused {
		call["refused"] = true
	}
	return call
}

func (r *docRecorder) CheckReset(rs Reset, config map[string]any) (*Refusal, error) {
	r.checked = append(r.checked, config)
	if r.blocked {
		call := map[string]any{"call": "reparse_blocked"}
		if r.refuses {
			call["refused"] = true
		}
		r.calls = append(r.calls, call)
	}
	if !r.refuses {
		return nil, nil
	}
	if !r.blocked {
		r.calls = append(r.calls, r.resetCall(rs, true))
	}
	refusal := r.refusal
	return &refusal, nil
}

func (r *docRecorder) Reset(rs Reset) (*Refusal, error) {
	r.calls = append(r.calls, r.resetCall(rs, r.refuses))
	if r.refuses {
		refusal := r.refusal
		return &refusal, nil
	}
	return nil, nil
}

// recordPlannedDefaults records the get_parser_config call a plan made: the
// method defaults are computed at plan time (chunkMethodSteps), a
// StepWriteConfig with DefaultsFor, whether or not the write runs.
func (r *docRecorder) recordPlannedDefaults(p *DocumentPlan) {
	for _, s := range p.Steps {
		if s.Kind == StepWriteConfig && s.Write.DefaultsFor != "" {
			r.calls = append(r.calls, map[string]any{"call": "get_parser_config", "chunk_method": s.Write.DefaultsFor})
		}
	}
}

func (r *docRecorder) WriteParserConfig(w ConfigWrite) error {
	r.calls = append(r.calls, map[string]any{"call": "DocumentService.update_parser_config"})
	after, written, err := ApplyConfigWrite(r.stored, w)
	if err != nil {
		return err
	}
	if written {
		r.stored = after
	}
	return nil
}

// BeforeWrites records nothing: the generator's route runs meta_fields and the
// rename outside the recorded config path.
func (r *docRecorder) BeforeWrites() error { return nil }

func (r *docRecorder) TriggerEnrichmentBackfill(old, new map[string]any) {
	r.calls = append(r.calls, map[string]any{"call": "DocumentService.trigger_enrichment_backfill_on_config_change"})
	q := EnrichmentBackfill(old, new, func() (DocumentState, bool) {
		r.calls = append(r.calls, map[string]any{"call": "DocumentService.get_by_id"})
		return DocumentState{ID: "<doc>", Run: r.row.Run, Priority: int64(0), ParserConfig: deepCopy(r.stored)}, true
	})
	r.recordQueue(q)
}

func (r *docRecorder) recordQueue(q *EnrichmentQueue) {
	if q == nil {
		return
	}
	r.calls = append(r.calls, map[string]any{
		"call":              "DocumentService._maybe_queue_artifact_enrichment",
		"doc_row":           map[string]any{"id": q.DocumentID, "priority": q.Priority},
		"enrichment_config": enrichmentKeysOf(q.Row.ParserConfig),
	})
}

// docsNamed is the duplicate-name lookup over the fixture's names.
func (r *docRecorder) docsNamed(names []string) DocsNamed {
	return func(name string) ([]string, error) {
		r.calls = append(r.calls, map[string]any{"call": "DocumentService.query", "name": name, "kb_id": "<kb>"})
		return names, nil
	}
}

func newDocRecorder(t *testing.T, g *golden, in map[string]any) (*docRecorder, []string) {
	row, names := documentFixture(t, g, obj(in["doc"]))
	return &docRecorder{
		calls: []any{}, stored: deepCopy(in["stored"]), row: row, refuses: truthy(in["reset_refuses"]),
		refusal: Refusal{Code: common.ErrorCode(g.Header.ResetRefusalFixture.Code), Message: g.Header.ResetRefusalFixture.Message},
	}, names
}

func refusalOut(r *Refusal) any {
	if r == nil {
		return nil
	}
	return map[string]any{"code": r.Code, "message": r.Message}
}

// ----- runners, one per golden helper ----------------------------------------

func goldenRunners() map[string]runner {
	return map[string]runner{
		"deep_merge": func(t *testing.T, g *golden, in map[string]any) result {
			return result{out: deepMerge(obj(in["default"]), obj(in["custom"]))}
		},
		"get_parser_config": func(t *testing.T, g *golden, in map[string]any) result {
			out, err := GetParserConfig(str(in["chunk_method"]), obj(in["parser_config"]), envOf(g, in))
			return result{out: out, err: err}
		},
		"remap_dictionary_keys": func(t *testing.T, g *golden, in map[string]any) result {
			var aliases map[string]string
			if raw, ok := in["key_aliases"].(map[string]any); ok {
				aliases = map[string]string{}
				for k, v := range raw {
					aliases[k] = str(v)
				}
			}
			return result{out: RemapDictionaryKeys(obj(in["source_data"]), aliases)}
		},
		"_flatten_parser_config_ext": func(t *testing.T, g *golden, in map[string]any) result {
			config, ok := in["parser_config"].(map[string]any)
			if !ok {
				// A Go caller holds an object; the fork returns anything else as it is.
				return result{out: in["parser_config"]}
			}
			flattenParserConfigExt(config)
			return result{out: config}
		},
		"_merge_parser_config": func(t *testing.T, g *golden, in map[string]any) result {
			return result{out: mergeParserConfig(obj(in["stored"]), obj(in["incoming"]))}
		},
		"_converge_failure_text": func(t *testing.T, g *golden, in map[string]any) result {
			return result{out: ConvergeFailureText(str(in["mode"]), str(in["reason"]), str(in["read"]))}
		},
		"_converge_response_text, _post_commit_result": runConvergeResponse,
		"_converge": runConverge,
		"update_dataset PageRank failure text": func(t *testing.T, g *golden, in map[string]any) result {
			return result{out: PageRankNotAppliedText(fixtureInt(t, in["pagerank"]), str(in["error"]))}
		},
		"update_dataset ext + auto_metadata_config block": func(t *testing.T, g *golden, in map[string]any) result {
			req := obj(in["req"])
			ext := get(req, "ext", map[string]any{})
			delete(req, "ext")
			refusal, err := ApplyDatasetExt(req, ext)
			if refusal != "" {
				return result{out: []any{false, refusal}, err: err}
			}
			return result{out: req, err: err}
		},
		"update_dataset parser_config block": func(t *testing.T, g *golden, in map[string]any) result {
			req := obj(in["req"])
			err := DatasetParserConfigBlock(req, obj(obj(in["kb"])["parser_config"]))
			return result{out: req, err: err}
		},
		"update_dataset vision guard block": runVisionGuard,
		"_vision_change_decision":           runVisionDecision,
		"update_dataset chunk-method block": func(t *testing.T, g *golden, in map[string]any) result {
			req, kb := obj(in["req"]), obj(in["kb"])
			err := DatasetChunkMethodBlock(req, str(kb["parser_id"]), obj(kb["parser_config"]), envOf(g, in))
			return result{out: req, err: err}
		},
		"VISION_PARSER_CONFIG_KEYS": func(t *testing.T, g *golden, in map[string]any) result {
			return result{out: sortedKeys(visionParserConfigKeys)}
		},
		"METHOD_INDEPENDENT_FORK_KEYS": func(t *testing.T, g *golden, in map[string]any) result {
			return result{out: sortedKeys(methodIndependentForkKeys)}
		},
		"vision_search_stages": func(t *testing.T, g *golden, in map[string]any) result {
			stages, err := VisionSearchStages(obj(in["parser_config"]))
			return result{out: stages, err: err}
		},
		"_effective_vision_stages": func(t *testing.T, g *golden, in map[string]any) result {
			stages, err := EffectiveVisionStages(obj(in["cfg"]))
			return result{out: stages, err: err}
		},
		"_propagate_vision_settings_to_unparsed_documents": runPropagation,
		"merge_document_parser_config": func(t *testing.T, g *golden, in map[string]any) result {
			return result{out: mergeDocumentParserConfig(obj(in["existing"]), obj(in["submitted"]), obj(in["validated_ext"]))}
		},
		"DocumentService.update_parser_config (pure part)": func(t *testing.T, g *golden, in map[string]any) result {
			var remove []string
			for _, k := range sliceOf(in["remove_keys"]) {
				remove = append(remove, str(k))
			}
			after, written, err := ApplyConfigWrite(in["stored"], ConfigWrite{Config: obj(in["config"]), RemoveKeys: remove})
			var config any = after
			if !written {
				config = in["stored"]
			}
			return result{out: map[string]any{"written": written, "parser_config": config}, err: err}
		},
		"update_metadata_config write": func(t *testing.T, g *golden, in map[string]any) result {
			r, _ := newDocRecorder(t, g, in)
			write, refusal := metadataConfigWrite(obj(in["req"]))
			if write != nil {
				if err := r.WriteParserConfig(*write); err != nil {
					return result{err: err}
				}
			}
			return result{out: map[string]any{"return": refusalOut(refusal), "calls": r.calls, "stored_after": r.stored}}
		},
		"_run_sync apply_kb block": runApplyKB,
		"_normalize_legacy_raptor_config": func(t *testing.T, g *golden, in map[string]any) result {
			req := obj(in["req"])
			NormalizeLegacyRaptorConfig(req)
			return result{out: req}
		},
		"_parser_config_compilation_template_group_ids": func(t *testing.T, g *golden, in map[string]any) result {
			return result{out: templateGroupIDs(obj(in["parser_config"]))}
		},
		"_normalize_parser_config_compilation_template_group_ids": func(t *testing.T, g *golden, in map[string]any) result {
			config := in["parser_config"]
			touched := normalizeTemplateGroupIDs(obj(config))
			return result{out: map[string]any{"return": touched, "parser_config": config}}
		},
		"_compilation_template_group_id_changed": func(t *testing.T, g *golden, in map[string]any) result {
			return result{out: templateGroupIDsChanged(obj(in["old_config"]), obj(in["new_config"]))}
		},
		"normalize_ocr_config": func(t *testing.T, g *golden, in map[string]any) result {
			return result{out: normalizeOCRConfig(in["config"])}
		},
		"document_ocr_override_changed": func(t *testing.T, g *golden, in map[string]any) result {
			return result{out: documentOCROverrideChanged(in["old_parser_config"], in["submitted_parser_config"])}
		},
		"turn2jsonschema": func(t *testing.T, g *golden, in map[string]any) result {
			return result{out: Turn2JSONSchema(in["obj"])}
		},
		"graphrag_effective_limits":                                    runGraphrag,
		"validate_document_update_fields":                              runValidateFields,
		"DocumentService.trigger_enrichment_backfill_on_config_change": runTrigger,
		"update_chunk_method":                                          runUpdateChunkMethod,
		"document PATCH config path":                                   runDocumentPatch,
	}
}

func runVisionGuard(t *testing.T, g *golden, in map[string]any) result {
	kb := obj(in["kb"])
	refusal, err := PlanVisionGuard(obj(in["req"]), obj(kb["parser_config"]), fixtureInt(t, kb["chunk_num"]))
	if err != nil {
		return result{err: err}
	}
	if refusal != "" {
		return result{out: map[string]any{"return": []any{false, refusal}}}
	}
	return result{out: map[string]any{"return": nil}}
}

var visionDecisionNames = map[VisionDecision]string{
	VisionDecisionNone: "none", VisionDecisionBump: "bump", VisionDecisionInPlace: "in_place", VisionDecisionRefuse: "refuse",
}

// runVisionDecision runs VisionChangeDecision on the case's configs and
// counts. has_global is no input of the lab's decision: its stage rule
// refuses a raise with points whatever the schema (RC-333, the golden's
// lab_output).
func runVisionDecision(t *testing.T, g *golden, in map[string]any) result {
	old, err := VisionSchemaInputsOf(obj(in["old_cfg"]))
	if err != nil {
		return result{err: err}
	}
	next, err := VisionSchemaInputsOf(obj(in["new_cfg"]))
	if err != nil {
		return result{err: err}
	}
	decision, message := VisionChangeDecision(old, next, int(fixtureInt(t, in["current_points"])), int(fixtureInt(t, in["legacy_points"])))
	var text any
	if message != "" {
		text = message
	}
	return result{out: []any{visionDecisionNames[decision], text}}
}

func runPropagation(t *testing.T, g *golden, in map[string]any) result {
	calls := []any{}
	rows := map[string]any{}
	var documents []ListedDocument
	for _, raw := range in["documents"].([]any) {
		d := obj(raw)
		id := str(d["id"])
		rows[id] = deepCopy(d["parser_config"])
		documents = append(documents, ListedDocument{ID: id, ChunkNum: d["chunk_num"], Progress: d["progress"], ParserConfig: deepCopy(d["parser_config"])})
	}
	listFails, writeFailed := truthy(in["listing_fails"]), false
	previous, hasPrevious := in["previous_parser_config"].(map[string]any)
	err := PropagateVisionSettings(obj(in["parser_config"]), previous, hasPrevious,
		func() ([]ListedDocument, error) {
			calls = append(calls, map[string]any{"call": "DocumentService.get_by_kb_id"})
			if listFails {
				return nil, errors.New("document listing failed (fixture)")
			}
			return documents, nil
		},
		func(id string, changed map[string]any) error {
			calls = append(calls, map[string]any{"call": "DocumentService.update_parser_config", "id": id, "config": deepCopy(changed)})
			after, written, err := ApplyConfigWrite(rows[id], ConfigWrite{Config: changed})
			if err != nil {
				writeFailed = true
				return err
			}
			if written {
				rows[id] = after
			}
			return nil
		})
	if (err != nil) != (listFails || writeFailed) {
		t.Fatalf("PropagateVisionSettings error %v; listing failed %v, a write failed %v", err, listFails, writeFailed)
	}
	return result{out: map[string]any{"calls": calls, "stored_after": rows}}
}

func runApplyKB(t *testing.T, g *golden, in map[string]any) result {
	r, _ := newDocRecorder(t, g, in)
	kb := obj(in["kb"])
	docConfig := obj(deepCopy(in["stored"]))
	write, err := ApplyKB(obj(in["req"]), docConfig, func() (any, bool, error) {
		r.calls = append(r.calls, map[string]any{"call": "KnowledgebaseService.get_by_id"})
		return deepCopy(kb["parser_config"]), truthy(kb["found"]), nil
	})
	if err != nil {
		return result{err: err}
	}
	if write != nil {
		if err := r.WriteParserConfig(*write); err != nil {
			return result{err: err}
		}
	}
	return result{out: map[string]any{"doc_parser_config": docConfig, "calls": r.calls, "stored_after": r.stored}}
}

func runGraphrag(t *testing.T, g *golden, in map[string]any) result {
	calls := []any{}
	tenant, model := obj(in["tenant"]), obj(in["model"])
	out, err := GraphragEffectiveLimits(in["parser_config"], GraphragLookups{
		TenantLLMID: func() (string, bool) {
			calls = append(calls, map[string]any{"call": "TenantService.get_by_id"})
			return str(tenant["llm_id"]), truthy(tenant["found"])
		},
		ModelConfig: func(llmID string) (map[string]any, error) {
			calls = append(calls, map[string]any{"call": "get_model_config_from_provider_instance", "model_type": "chat", "llm_id": llmID})
			if msg, ok := model["raise"]; ok {
				return nil, errors.New(str(msg))
			}
			return obj(deepCopy(model)), nil
		},
	}, envOf(g, in))
	return result{out: map[string]any{"result": out, "calls": calls}, err: err}
}

func runValidateFields(t *testing.T, g *golden, in map[string]any) result {
	r, names := newDocRecorder(t, g, in)
	refusal, err := validateDocumentUpdateFields(obj(in["req"]), r.row, r.docsNamed(names))
	if err != nil {
		return result{err: err}
	}
	out := map[string]any{"message": nil, "code": nil, "calls": r.calls}
	if refusal != nil {
		out["message"], out["code"] = refusal.Message, refusal.Code
	}
	return result{out: out}
}

func runTrigger(t *testing.T, g *golden, in map[string]any) result {
	r := &docRecorder{calls: []any{}}
	refetched := obj(in["refetched"])
	q := EnrichmentBackfill(in["old_parser_config"], in["new_parser_config"], func() (DocumentState, bool) {
		r.calls = append(r.calls, map[string]any{"call": "DocumentService.get_by_id"})
		if !truthy(refetched["found"]) {
			return DocumentState{}, false
		}
		return DocumentState{ID: "<doc>", Run: refetched["run"], Priority: get(refetched, "priority", int64(0)),
			ParserConfig: deepCopy(refetched["parser_config"])}, true
	})
	r.recordQueue(q)
	return result{out: map[string]any{"calls": r.calls}}
}

// runUpdateChunkMethod runs planChunkMethodUpdate on the case the fork's
// helper ran with the PATCH route's arguments. The port takes neither
// remove_keys nor carry_config: the PATCH's config write, which the fork's
// reset carries, is PlanDocumentPatch's StepWriteConfig, so a case where the
// fork's helper carries a write is a declared port-boundary case.
func runUpdateChunkMethod(t *testing.T, g *golden, in map[string]any) result {
	if _, ok := in["remove_keys"].([]any); !ok {
		t.Fatalf("remove_keys %v: the route passes a list", in["remove_keys"])
	}
	if _, ok := in["carry_config"].(bool); !ok {
		t.Fatalf("carry_config %v: the route passes a bool", in["carry_config"])
	}
	r, _ := newDocRecorder(t, g, in)
	stored := deepCopy(r.stored)
	plan, err := planChunkMethodUpdate(obj(in["req"]), r.row, Env(g.Header.Env.Values))
	if err != nil {
		return result{out: map[string]any{"calls": r.calls, "stored_after": stored}, err: err}
	}
	r.recordPlannedDefaults(plan)
	refusal, err := plan.Execute(r)
	if err != nil {
		return result{err: err}
	}
	return result{out: map[string]any{"return": refusalOut(refusal), "calls": r.calls, "stored_after": r.stored}}
}

func runDocumentPatch(t *testing.T, g *golden, in map[string]any) result {
	r, names := newDocRecorder(t, g, in)
	r.blocked = true
	stored := deepCopy(r.stored)
	body := obj(in["req"])
	plan, err := PlanDocumentPatch(body, r.row, obj(deepCopy(in["stored"])), Env(g.Header.Env.Values), r.docsNamed(names))
	if err != nil {
		return result{out: map[string]any{"calls": r.calls, "stored_after": stored}, err: err}
	}
	r.recordPlannedDefaults(plan)
	refusal, err := plan.Execute(r)
	if err != nil {
		return result{err: err}
	}
	return result{out: map[string]any{
		"return": refusalOut(refusal), "ocr_override_changed": plan.OCROverrideChanged,
		"template_group_changed": plan.TemplateGroupChanged, "calls": r.calls, "stored_after": r.stored,
	}}
}

// ----- the converge (RC-357, P-RC267 U8-G) -----------------------------------

// pyNone is the golden's null for an outcome field the port holds as "".
func pyNone(s string) any {
	if s == "" {
		return nil
	}
	return s
}

// runConvergeResponse is the generator's call_converge_response: the route's
// text for one handle shape, then the result rule over one route result. A
// handle is null (none submitted), {finished: false} or {finished: true,
// outcome: [state, mode, read, reason]}.
func runConvergeResponse(t *testing.T, g *golden, in map[string]any) result {
	var outcome *ConvergeOutcome
	handle, submitted := in["handle"].(map[string]any)
	if submitted && handle["finished"] == true {
		o := sliceOf(handle["outcome"])
		outcome = &ConvergeOutcome{State: str(o[0]), Mode: str(o[1]), Read: str(o[2]), Reason: str(o[3])}
	}
	text := ConvergeResponseText(submitted, outcome, obj(in["saved_parser_config"]), ConvergeDeadline)
	routeResult := sliceOf(in["result"])
	ok := routeResult[0] == true
	message := ""
	if !ok {
		message = str(routeResult[1])
	}
	after := []any{true, routeResult[1]}
	if okAfter, messageAfter := PostCommitMessage(ok, message, text); !okAfter {
		after = []any{false, messageAfter}
	}
	return result{out: map[string]any{"text": pyNone(text), "result": after}}
}

// runConverge is the generator's call_converge: the rule on scripted row
// reads, reader and writer answers, the collection named by qdrant.VisionName
// as the service names it. The output is the outcome and the calls in order.
func runConverge(t *testing.T, g *golden, in map[string]any) result {
	datasetID := str(in["dataset_id"])
	scripts := map[string][]any{"rows": sliceOf(in["rows"]), "reads": sliceOf(in["reads"]), "writes": sliceOf(in["writes"])}
	next := func(kind string) map[string]any {
		if len(scripts[kind]) == 0 {
			t.Fatalf("the case's %s script ran out", kind)
		}
		step := obj(scripts[kind][0])
		scripts[kind] = scripts[kind][1:]
		return step
	}
	calls := []any{}
	out := ConvergeVisionQuantization(
		func() (ConvergeRow, bool, error) {
			calls = append(calls, []any{"read_row", datasetID})
			step := next("rows")
			if raised, ok := step["raises"]; ok {
				return ConvergeRow{}, false, errors.New(str(raised))
			}
			if step["gone"] == true {
				return ConvergeRow{}, false, nil
			}
			return ConvergeRow{TenantID: str(step["tenant_id"]), Generation: fixtureInt(t, step["generation"]),
				Config: obj(step["parser_config"])}, true, nil
		},
		func(row ConvergeRow) (string, error) {
			return qdrant.VisionName(row.TenantID, datasetID, row.Generation)
		},
		func(collection string) (string, bool, error) {
			calls = append(calls, []any{"read", collection})
			step := next("reads")
			if raised, ok := step["raises"]; ok {
				return "", false, errors.New(str(raised))
			}
			if step["state"] == nil {
				return "", false, nil
			}
			return str(step["state"]), true, nil
		},
		func(collection, mode string) error {
			calls = append(calls, []any{"write", collection, mode})
			if raised, ok := next("writes")["raises"]; ok {
				return errors.New(str(raised))
			}
			return nil
		},
	)
	for kind, left := range scripts {
		if len(left) > 0 {
			t.Fatalf("converge case: %s script left over: %v", kind, left)
		}
	}
	return result{out: map[string]any{
		"outcome": []any{out.State, pyNone(out.Mode), pyNone(out.Read), out.Reason}, "calls": calls,
	}}
}
