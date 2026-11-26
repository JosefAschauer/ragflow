package forksettings

import (
	"encoding/json"
	"fmt"
	"sort"
)

// num is a JSON number token; float tokens keep their ".0" (Python writes
// 2.0, not 2), so a default round-trips as the fork stores it.
func num(token string) json.Number { return json.Number(token) }

// raptorDefaultPrompt is get_parser_config's naive raptor prompt.
const raptorDefaultPrompt = "Summarize the paragraphs below without inventing facts or changing numbers.\n" +
	"Output exactly two parts in the same language as the source:\n" +
	"1. First line: a concise title only.\n" +
	"2. Following lines: a concise summary of the content.\n" +
	"Do not output labels, Markdown headings, bullet points, or any other commentary.\n\n" +
	"Paragraphs:\n{cluster_content}"

// baseParserDefaults is get_parser_config's base_defaults under env.
func baseParserDefaults(env Env) map[string]any {
	sparseMode, ok := env["VISION_SPARSE_MODE"]
	if !ok {
		sparseMode = "off"
	}
	var sparseModel any
	if v, ok := env["VISION_SPARSE_MODEL"]; ok {
		sparseModel = v
	}
	return map[string]any{
		"table_context_size":         num("0"),
		"image_context_size":         num("0"),
		"enable_vision_rag":          false,
		"vision_retrieval_id":        nil,
		"tenant_vision_retrieval_id": nil,
		"vision_sparse_mode":         sparseMode,
		"vision_sparse_model_id":     sparseModel,
		"vision_batch_size":          num("8"),
		"vision_page_dpi":            num("144"),
		"vision_candidate_k":         num("128"),
		"vision_topk":                num("20"),
		"vision_sparse_topk":         num("24"),
		"vision_rrf_k":               num("60"),
		"vision_rrf_weights":         "0.25,0.10,0.65",
		"vision_answer_expansion":    false,
	}
}

func raptorGraphragOff() map[string]any {
	return map[string]any{
		"raptor":   map[string]any{"use_raptor": false},
		"graphrag": map[string]any{"use_graphrag": false},
	}
}

// methodDefaults is get_parser_config's key_mapping entry: (defaults, true),
// (nil, true) for a method without defaults, (nil, false) for a method the
// table lacks.
func methodDefaults(method string) (map[string]any, bool) {
	switch method {
	case "naive":
		return map[string]any{
			"layout_recognize": "DeepDOC",
			"chunk_token_num":  num("512"),
			"delimiter":        "\n",
			"auto_keywords":    num("0"),
			"auto_questions":   num("0"),
			"html4excel":       false,
			"topn_tags":        num("3"),
			"raptor": map[string]any{
				"use_raptor":           true,
				"prompt":               raptorDefaultPrompt,
				"max_token":            num("256"),
				"clustering_threshold": num("0.1"),
				"clustering_ratio":     num("0.5"),
				"max_cluster":          num("64"),
				"random_seed":          num("0"),
			},
			"graphrag": map[string]any{
				"use_graphrag":              true,
				"entity_types":              []any{"organization", "person", "geo", "event", "category"},
				"method":                    "light",
				"batch_chunk_token_size":    num("4096"),
				"retry_attempts":            num("2"),
				"retry_backoff_seconds":     num("2.0"),
				"retry_backoff_max_seconds": num("60.0"),
				"build_subgraph_timeout_per_chunk_seconds": num("300"),
				"build_subgraph_min_timeout_seconds":       num("600"),
				"merge_timeout_seconds":                    num("180"),
				"resolution_timeout_seconds":               num("1800"),
				"community_timeout_seconds":                num("1800"),
				"lock_acquire_timeout_seconds":             num("600"),
			},
			"parent_child": map[string]any{
				"use_parent_child":   false,
				"children_delimiter": "\n",
			},
		}, true
	case "qa", "manual", "paper", "book", "laws", "presentation":
		return raptorGraphragOff(), true
	case "knowledge_graph":
		return map[string]any{
			"chunk_token_num": num("8192"),
			"delimiter":       "\n",
			"entity_types":    []any{"organization", "person", "location", "event", "time"},
			"raptor":          map[string]any{"use_raptor": false},
			"graphrag":        map[string]any{"use_graphrag": false},
		}, true
	case "tag", "resume", "table", "one", "email", "picture", "audio":
		return nil, true
	}
	return nil, false
}

// GetParserConfig ports get_parser_config (api_utils.py): the method's
// defaults over the base defaults, the given config over them, then the
// parent_child flattening into children_delimiter. An empty method is naive;
// `audio` has no method defaults (F-SET-11). A method the table lacks is
// ErrUnknownChunkMethod (the fork's ValueError; Go's `general` must be
// translated first). A parent_child that is not an object is ErrNotObject.
func GetParserConfig(chunkMethod string, parserConfig map[string]any, env Env) (map[string]any, error) {
	if chunkMethod == "" {
		chunkMethod = "naive"
	}
	defaults, known := methodDefaults(chunkMethod)
	if !known {
		return nil, fmt.Errorf("%w: Unknown chunk method '%s'.", ErrUnknownChunkMethod, chunkMethod)
	}
	base := baseParserDefaults(env)
	var merged map[string]any
	switch {
	case len(parserConfig) == 0 && defaults == nil:
		merged = deepMerge(base, map[string]any{})
	case len(parserConfig) == 0:
		merged = deepMerge(base, defaults)
	case defaults == nil:
		merged = deepMerge(base, parserConfig)
	default:
		merged = deepMerge(deepMerge(base, defaults), parserConfig)
	}
	pcValue, present := merged["parent_child"]
	if !present {
		return merged, nil
	}
	pc, ok := pcValue.(map[string]any)
	if !ok {
		return nil, fmt.Errorf("%w: parent_child", ErrNotObject)
	}
	if truthy(pc["use_parent_child"]) {
		merged["children_delimiter"] = deepCopy(get(pc, "children_delimiter", "\n"))
	} else if len(pc) > 0 {
		merged["children_delimiter"] = ""
	}
	return merged, nil
}

// deepMerge ports deep_merge (api_utils.py): a copy of base with custom
// merged over it; a key both hold as objects is merged recursively, every
// other custom value replaces the base value. Neither argument is changed.
func deepMerge(base, custom map[string]any) map[string]any {
	merged := copyObject(base)
	if merged == nil {
		merged = map[string]any{}
	}
	mergeInto(merged, custom)
	return merged
}

func mergeInto(base, custom map[string]any) {
	for k, v := range custom {
		if bv, ok := base[k].(map[string]any); ok {
			if cv, ok := v.(map[string]any); ok {
				mergeInto(bv, cv)
				continue
			}
		}
		base[k] = deepCopy(v)
	}
}

// visionParserConfigKeys is VISION_PARSER_CONFIG_KEYS (vision_rag.py).
var visionParserConfigKeys = map[string]bool{
	"enable_vision_rag":               true,
	"vision_retrieval_id":             true,
	"tenant_vision_retrieval_id":      true,
	"vision_sparse_mode":              true,
	"vision_sparse_model_id":          true,
	"vision_batch_size":               true,
	"vision_page_dpi":                 true,
	"vision_candidate_k":              true,
	"vision_topk":                     true,
	"vision_sparse_topk":              true,
	"vision_rrf_k":                    true,
	"vision_rrf_weights":              true,
	"vision_answer_expansion":         true,
	"vision_quantization":             true,
	"vision_token_pool":               true,
	"vision_adaptive_scope":           true,
	"artifact_enrichment_enabled":     true,
	"artifact_enrichment_vlm_model":   true,
	"artifact_heading_prefix_enabled": true,
	// RC-247 (invariant 262): the vision ingestion keys follow the dataset
	// like every other vision setting, because the query reads them from the
	// dataset.
	"vision_use_toolkit":        true,
	"vision_pool_strategy":      true,
	"vision_pool_max_rows":      true,
	"vision_autocrop":           true,
	"vision_autocrop_threshold": true,
	"vision_search_stages":      true,
}

// methodIndependentForkKeys is METHOD_INDEPENDENT_FORK_KEYS
// (dataset_api_service.py, RC-239): fork settings that mean the same under
// every chunk method. A method switch carries them with
// visionParserConfigKeys; unlike that set they drive no document
// propagation and take no vision write-time rule.
var methodIndependentForkKeys = map[string]bool{
	"symbol_domain":                   true,
	"visual_graph_enabled":            true,
	"visual_graph_adjacency_radius":   true,
	"visual_graph_align_k":            true,
	"visual_graph_cluster_size":       true,
	"visual_graph_clusters":           true,
	"visual_graph_harvest":            true,
	"visual_graph_knn_k":              true,
	"visual_graph_neighbor_k":         true,
	"visual_graph_scope":              true,
	"visual_graph_text_k":             true,
	"visual_graph_text_vision_budget": true,
	"vision_score_threshold":          true,
	"vision_global_prefetch_k":        true,
	"vision_iou_threshold":            true,
	"vision_patch_percentile":         true,
	"vision_patch_snap":               true,
	"ocr":                             true,
	"ocr_override":                    true,
}

var defaultKeyMap = map[string]string{
	"chunk_num": "chunk_count",
	"doc_num":   "document_count",
	"parser_id": "chunk_method",
	"embd_id":   "embedding_model",
}

// RemapDictionaryKeys ports remap_dictionary_keys (api_utils.py): the
// response renaming of dataset columns; an empty aliases map uses the
// default map. Where two source keys land on one key, Python keeps the later
// one in the dict's order, which a Go map does not have; here a source key
// that already carries the name wins over a renamed one, and among renamed
// keys the first in sorted order wins. The fork's callers never collide (a
// dataset row has no column named like a mapping target).
func RemapDictionaryKeys(source map[string]any, aliases map[string]string) map[string]any {
	mapping := aliases
	if len(mapping) == 0 {
		mapping = defaultKeyMap
	}
	out := make(map[string]any, len(source))
	var renamed []string
	for k, v := range source {
		if _, ok := mapping[k]; ok {
			renamed = append(renamed, k)
			continue
		}
		out[k] = v
	}
	sort.Strings(renamed)
	for _, k := range renamed {
		if _, taken := out[mapping[k]]; !taken {
			out[mapping[k]] = source[k]
		}
	}
	return out
}

var raptorExtAliases = []string{"clustering_threshold", "clustering_method", "tree_builder", "scope"}

// flattenParserConfigExt ports _flatten_parser_config_ext
// (dataset_api_service.py) on an object, in place: `ext` is removed and, when
// it is an object, merged over the top level (shallow); in raptor.ext the
// aliases raptor itself holds are removed.
func flattenParserConfigExt(parserConfig map[string]any) {
	if parserConfig == nil {
		return
	}
	ext, present := parserConfig["ext"]
	delete(parserConfig, "ext")
	if extObj, ok := ext.(map[string]any); ok && present {
		for k, v := range extObj {
			parserConfig[k] = v
		}
	}
	raptor, ok := parserConfig["raptor"].(map[string]any)
	if !ok {
		return
	}
	raptorExt, ok := raptor["ext"].(map[string]any)
	if !ok {
		return
	}
	for _, field := range raptorExtAliases {
		if _, ok := raptor[field]; ok {
			delete(raptorExt, field)
		}
	}
}

// mergeParserConfig ports _merge_parser_config (dataset_api_service.py): the
// stored dataset config (ext flattened) with incoming (ext flattened) merged
// over it, flattened again. Keys are never removed. incoming is flattened in
// place, as the fork does.
func mergeParserConfig(stored, incoming map[string]any) map[string]any {
	normalizedStored := deepMerge(map[string]any{}, stored)
	flattenParserConfigExt(normalizedStored)
	flattenParserConfigExt(incoming)
	merged := deepMerge(normalizedStored, incoming)
	flattenParserConfigExt(merged)
	return merged
}

// mergeDocumentParserConfig ports merge_document_parser_config
// (document_api_service.py): submitted without its `ext`, the validated ext
// keys over it (the submitted ext object when there are none: validatedExt
// nil), merged over the existing document config with its legacy `ext`
// folded in (flattenDocumentParserConfigExt). The result holds no `ext` of
// either (F-SET-6).
func mergeDocumentParserConfig(existing, submitted, validatedExt map[string]any) map[string]any {
	incoming := make(map[string]any, len(submitted)+len(validatedExt))
	for k, v := range submitted {
		if k != "ext" {
			incoming[k] = v
		}
	}
	envelope := validatedExt
	if envelope == nil {
		envelope, _ = submitted["ext"].(map[string]any)
	}
	for k, v := range envelope {
		incoming[k] = v
	}
	return deepMerge(flattenDocumentParserConfigExt(existing), incoming)
}

// flattenDocumentParserConfigExt ports flatten_document_parser_config_ext
// (document_api_service.py): a shallow copy of a document config with a
// literal `ext` object folded under its top level (top-level values win)
// and the `ext` key removed (F-SET-6). config is not changed.
func flattenDocumentParserConfigExt(config map[string]any) map[string]any {
	flat := make(map[string]any, len(config))
	ext, _ := config["ext"].(map[string]any)
	for k, v := range ext {
		flat[k] = v
	}
	for k, v := range config {
		if k != "ext" {
			flat[k] = v
		}
	}
	return flat
}

// ConfigWrite is one DocumentService.update_parser_config call: Config is
// merged into the stored document config.
type ConfigWrite struct {
	Config map[string]any
	// RemoveKeys are the call's remove_keys: top-level keys deleted after the
	// merge (the PATCH's enrichment-override reset keys, F-SET-12, and a
	// stored legacy `ext`, F-SET-6).
	RemoveKeys []string
	// DefaultsFor is set when Config is the method defaults of a chunk-method
	// switch without parser_config (update_chunk_method, F-SET-1): the write
	// stores deep_merge(defaults, flattenDocumentParserConfigExt(stored)), so
	// the stored keys win, nested defaults are added and a stored `ext` is
	// folded in and removed.
	DefaultsFor string
	// replan is the PATCH's submitted delta. When set, ApplyConfigWrite
	// re-derives Config and RemoveKeys from the stored config it is given
	// (the row locked by the writer), so a write planned from an earlier
	// read cannot restore that read's values over a concurrent write.
	replan *configDelta
}

// configDelta is the document PATCH's parser_config input:
// merge_document_parser_config's submitted config and validated ext, and
// the enrichment-override reset keys as the body sent them.
type configDelta struct {
	submitted, ext map[string]any
	resetKeys      any
}

// merge is the PATCH's parser_config block on stored: the fork's merge, the
// enrichment-override reset and the template-group normalisation; removed
// are the keys the write deletes (the reset keys, and `ext` when stored has
// one).
func (d *configDelta) merge(stored map[string]any) (merged map[string]any, removed []string) {
	merged = mergeDocumentParserConfig(stored, d.submitted, d.ext)
	removed = applyEnrichmentOverrideReset(merged, d.resetKeys)
	if _, ok := stored["ext"]; ok {
		removed = append(removed, "ext")
	}
	normalizeTemplateGroupIDs(merged)
	return merged, removed
}

// ApplyConfigWrite ports DocumentService.update_parser_config on a copy of
// the stored config: (the config after, whether it is written). The merge
// adds new keys, merges objects recursively and replaces every other value;
// a falsy `raptor` in Config deletes the stored one (F-SET-13: only an
// explicit clear does); then RemoveKeys are deleted. An empty Config without
// RemoveKeys writes nothing (nil, false): the stored config stays as it is.
// A stored config that is not an object cannot be merged into (ErrType, the
// fork's TypeError).
func ApplyConfigWrite(stored any, w ConfigWrite) (map[string]any, bool, error) {
	storedObj, isObj := stored.(map[string]any)
	if w.DefaultsFor != "" {
		if !isObj {
			return nil, false, fmt.Errorf("%w: stored parser_config is not an object", ErrType)
		}
		w.Config = deepMerge(w.Config, flattenDocumentParserConfigExt(storedObj))
		if _, ok := storedObj["ext"]; ok {
			w.RemoveKeys = []string{"ext"}
		}
	}
	if w.replan != nil && isObj {
		w.Config, w.RemoveKeys = w.replan.merge(storedObj)
	}
	if !truthy(w.Config) && (len(w.RemoveKeys) == 0 || !isObj) {
		return nil, false, nil
	}
	if !isObj {
		return nil, false, fmt.Errorf("%w: stored parser_config is not an object", ErrType)
	}
	after := copyObject(storedObj)
	if after == nil {
		after = map[string]any{}
	}
	dfsUpdate(after, w.Config)
	if raptor, sent := w.Config["raptor"]; sent && !truthy(raptor) && truthy(after["raptor"]) {
		delete(after, "raptor")
	}
	for _, k := range w.RemoveKeys {
		delete(after, k)
	}
	return after, true, nil
}

func dfsUpdate(old, updates map[string]any) {
	for k, v := range updates {
		ov, present := old[k]
		if !present {
			old[k] = deepCopy(v)
			continue
		}
		vm, vIsObj := v.(map[string]any)
		om, oIsObj := ov.(map[string]any)
		if vIsObj && oIsObj {
			dfsUpdate(om, vm)
			continue
		}
		old[k] = deepCopy(v)
	}
}
