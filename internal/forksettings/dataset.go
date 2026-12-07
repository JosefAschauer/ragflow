package forksettings

import (
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"math/big"
	"slices"
	"sort"
	"strconv"
	"strings"

	"ragflow/internal/pyvalue"
)

// The dataset update path (update_dataset, dataset_api_service.py), in the
// fork's order: ApplyDatasetExt, DatasetParserConfigBlock, PlanVisionGuard,
// DatasetChunkMethodBlock, PlanVisionStoreSteps on the resulting config;
// after the config is stored, PropagateVisionSettings. req is the
// validator's partial dump (by alias: parser_id, embd_id).

// datasetExtFields is _DATASET_EXT_FIELDS (dataset_api_service.py): the
// columns a top-level `ext` envelope may set.
var datasetExtFields = []string{"similarity_threshold", "vector_similarity_weight"}

// DatasetExtFields ports _dataset_ext_fields (dataset_api_service.py,
// inv-176): the accepted columns of a top-level `ext` envelope (each value
// float() of a number in [0, 1], a JSON float token), or the fork's refusal
// message. nil is no envelope. Where several values are wrong the fork names
// the first in the request's order; a decoded object has no order, so the
// refusal names the first in datasetExtFields order. An integer too large
// for a float is ErrOverflow (the fork's float() raises).
func DatasetExtFields(ext any) (map[string]any, string, error) {
	if ext == nil {
		return map[string]any{}, "", nil
	}
	envelope, ok := ext.(map[string]any)
	if !ok {
		return nil, "'ext' must be an object", nil
	}
	var unknown []string
	for key := range envelope {
		if !slices.Contains(datasetExtFields, key) {
			unknown = append(unknown, key)
		}
	}
	if len(unknown) > 0 {
		sort.Strings(unknown)
		return nil, fmt.Sprintf("'ext' may only set %s; refused: %s", strings.Join(datasetExtFields, ", "),
			strings.Join(unknown, ", ")), nil
	}
	accepted := map[string]any{}
	for _, key := range datasetExtFields {
		value, present := envelope[key]
		if !present {
			continue
		}
		number, isNumber := value.(json.Number)
		if !isNumber {
			return nil, fmt.Sprintf("'ext.%s' must be a number between 0 and 1", key), nil
		}
		f, err := extFloat(number)
		if err != nil {
			return nil, "", fmt.Errorf("ext.%s: %w", key, err)
		}
		if !(0 <= f && f <= 1) {
			return nil, fmt.Sprintf("'ext.%s' must be a number between 0 and 1", key), nil
		}
		accepted[key] = json.Number(pyvalue.FloatRepr(f))
	}
	return accepted, "", nil
}

// extFloat is Python's float() of a JSON number: a float token is the
// double json.loads reads (out of range: an infinity), an integer token is
// converted (out of range: ErrOverflow).
func extFloat(n json.Number) (float64, error) {
	s := string(n)
	if strings.ContainsAny(s, ".eE") {
		f, err := strconv.ParseFloat(s, 64)
		if err != nil && !errors.Is(err, strconv.ErrRange) {
			return 0, fmt.Errorf("%w: %s", ErrType, s)
		}
		return f, nil
	}
	i, ok := new(big.Int).SetString(s, 10)
	if !ok {
		return 0, fmt.Errorf("%w: %s", ErrType, s)
	}
	f, _ := new(big.Float).SetInt(i).Float64()
	if math.IsInf(f, 0) {
		return 0, fmt.Errorf("%w: int too large to convert to float", ErrOverflow)
	}
	return f, nil
}

// ApplyDatasetExt ports update_dataset's ext and auto_metadata_config block
// on req, in place: the `ext` envelope (the validator's dump of the
// request's `ext`) is checked by DatasetExtFields (a refusal is returned as
// the message, req unchanged), auto_metadata_config is removed and mapped
// into parser_config (autoMetadataParserFields), then the accepted ext
// values are set over req.
func ApplyDatasetExt(req map[string]any, ext any) (string, error) {
	accepted, refusal, err := DatasetExtFields(ext)
	if refusal != "" || err != nil {
		return refusal, err
	}
	if err := mapAutoMetadataConfig(req, false); err != nil {
		return "", err
	}
	for k, v := range accepted {
		req[k] = v
	}
	return "", nil
}

// CreateDatasetBlock ports create_dataset's request block
// (dataset_api_service.py:440-461) on the validator's create dump, in place:
// a null or absent language is removed, the `ext` envelope checked
// (DatasetExtFields; a refusal is returned as the message),
// auto_metadata_config mapped into parser_config when it sets a field, a
// truthy parser_config has its `ext` flattened, and then the accepted ext
// values are set over req. Not in the F-a golden (no create helper there);
// pinned by create_test.go.
func CreateDatasetBlock(req map[string]any, ext any) (string, error) {
	if req["language"] == nil {
		delete(req, "language")
	}
	accepted, refusal, err := DatasetExtFields(ext)
	if refusal != "" || err != nil {
		return refusal, err
	}
	if err := mapAutoMetadataConfig(req, true); err != nil {
		return "", err
	}
	if v := req["parser_config"]; truthy(v) {
		parserConfig, ok := v.(map[string]any)
		if !ok {
			return "", fmt.Errorf("%w: parser_config", ErrNotObject)
		}
		flattenParserConfigExt(parserConfig)
	}
	for k, v := range accepted {
		req[k] = v
	}
	return "", nil
}

// mapAutoMetadataConfig ports the auto_metadata_config block both dataset
// paths share (dataset_api_service.py:454-458, 710-712), in place: the
// validated config's metadata and built_in_metadata that are not null
// (_auto_metadata_parser_fields, F-SET-14) are set over a copy of
// parser_config. On create (onlyFields) an config that sets none of them
// leaves parser_config as it is.
func mapAutoMetadataConfig(req map[string]any, onlyFields bool) error {
	autoMeta := get(req, "auto_metadata_config", map[string]any{})
	delete(req, "auto_metadata_config")
	if !truthy(autoMeta) {
		return nil
	}
	meta, ok := autoMeta.(map[string]any)
	if !ok {
		return fmt.Errorf("%w: auto_metadata_config", ErrNotObject)
	}
	fields := map[string]any{}
	for _, key := range []string{"metadata", "built_in_metadata"} {
		if v := meta[key]; v != nil {
			fields[key] = deepCopy(v)
		}
	}
	if onlyFields && len(fields) == 0 {
		return nil
	}
	parserCfg := map[string]any{}
	if v := req["parser_config"]; truthy(v) {
		current, ok := v.(map[string]any)
		if !ok {
			return fmt.Errorf("%w: parser_config", ErrType)
		}
		parserCfg = copyObject(current)
	}
	for k, v := range fields {
		parserCfg[k] = v
	}
	req["parser_config"] = parserCfg
	return nil
}

// VisionKeysChanged returns the VISION_PARSER_CONFIG_KEYS whose value differs
// (Python ==; an absent key is None) between the stored dataset config and
// next, sorted. A dataset update with such a change takes the vision
// write-time rules (Gate F F-f: the vision plan, settings fence, propagation).
func VisionKeysChanged(stored, next map[string]any) []string {
	var changed []string
	for k := range visionParserConfigKeys {
		if !pyEqual(stored[k], next[k]) {
			changed = append(changed, k)
		}
	}
	sort.Strings(changed)
	return changed
}

// visualGraphParserConfigKeys are the visual_graph_* fields of the fork's
// ParserConfig (validation_utils.py), the dataset settings the visual graph
// is built and read with.
var visualGraphParserConfigKeys = []string{
	"visual_graph_adjacency_radius",
	"visual_graph_align_k",
	"visual_graph_cluster_size",
	"visual_graph_clusters",
	"visual_graph_enabled",
	"visual_graph_harvest",
	"visual_graph_knn_k",
	"visual_graph_neighbor_k",
	"visual_graph_scope",
	"visual_graph_text_k",
	"visual_graph_text_vision_budget",
}

// visualGraphRetrievalOnlyKeys are the visual_graph_* fields only retrieval
// reads (rag/nlp/search.py); the build never does, so changing one leaves the
// built graph valid.
var visualGraphRetrievalOnlyKeys = map[string]bool{"visual_graph_neighbor_k": true}

// VisualGraphKeysChanged returns the visual_graph_* keys the build depends on
// whose value differs (Python ==; an absent key is None) between the stored
// dataset config and next, sorted. A dataset update with such a change marks
// the dataset's visual graph due (VG design §1 marker writer (c)).
func VisualGraphKeysChanged(stored, next map[string]any) []string {
	var changed []string
	for _, k := range visualGraphParserConfigKeys {
		if visualGraphRetrievalOnlyKeys[k] {
			continue
		}
		if !pyEqual(stored[k], next[k]) {
			changed = append(changed, k)
		}
	}
	return changed
}

// childChunkingKeys are the parser_config keys update_dataset flattens.
var childChunkingKeys = [...]string{"parent_child", "enable_children", "children_delimiter"}

// DatasetParserConfigBlock ports update_dataset's `if req.get("parser_config")`
// block on req, in place: when the request is about child chunking (its
// parser_config carries parent_child or enable_children, F-SET-5) and is not
// an echo of the stored chunking keys (RC-119: every one of them it carries
// equals the stored value), the parent_child flattening (children_delimiter,
// enable_children; parent_child off is stored as {use_parent_child: false,
// children_delimiter: D}, D the request's, else the stored object's
// non-empty delimiter, else "\n"), then mergeParserConfig(stored, incoming).
// A parser_config or a truthy parent_child that is not an object is
// ErrNotObject.
func DatasetParserConfigBlock(req, stored map[string]any) error {
	if !truthy(req["parser_config"]) {
		return nil
	}
	incoming, ok := req["parser_config"].(map[string]any)
	if !ok {
		return fmt.Errorf("%w: parser_config", ErrNotObject)
	}
	_, hasParentChild := incoming["parent_child"]
	_, hasEnableChildren := incoming["enable_children"]
	if (hasParentChild || hasEnableChildren) && !childChunkingEcho(incoming, stored) {
		pc := map[string]any{}
		if v := incoming["parent_child"]; truthy(v) {
			if pc, ok = v.(map[string]any); !ok {
				return fmt.Errorf("%w: parser_config.parent_child", ErrNotObject)
			}
		}
		if truthy(pc["use_parent_child"]) {
			incoming["children_delimiter"] = deepCopy(get(pc, "children_delimiter", "\n"))
			incoming["enable_children"] = deepCopy(get(pc, "use_parent_child", true))
		} else {
			storedPC, _ := stored["parent_child"].(map[string]any)
			delim := pc["children_delimiter"]
			if !truthy(delim) {
				delim = storedPC["children_delimiter"]
			}
			if !truthy(delim) {
				delim = "\n"
			}
			incoming["children_delimiter"] = ""
			incoming["enable_children"] = false
			incoming["parent_child"] = map[string]any{"use_parent_child": false, "children_delimiter": deepCopy(delim)}
		}
	}
	req["parser_config"] = mergeParserConfig(stored, incoming)
	return nil
}

// childChunkingEcho reports whether every child-chunking key incoming
// carries equals the stored value (Python ==; an absent stored key is None).
func childChunkingEcho(incoming, stored map[string]any) bool {
	for _, k := range childChunkingKeys {
		if v, ok := incoming[k]; ok && !pyEqual(v, stored[k]) {
			return false
		}
	}
	return true
}

// PlanVisionGuard ports update_dataset's vision guard block (`if
// "parser_config" in req and isinstance(...)`): the refusal message when the
// dataset has chunks and vision is flipped or its model changes, "" when the
// change may go on. req is the request after DatasetParserConfigBlock,
// stored and chunkNum the dataset before the update. The store steps run
// after every refusal (PlanVisionStoreSteps, F-SET-9).
func PlanVisionGuard(req, stored map[string]any, chunkNum int64) (string, error) {
	newCfg, ok := req["parser_config"].(map[string]any)
	if !ok {
		return "", nil
	}
	if stored == nil {
		stored = map[string]any{}
	}
	newVision := truthy(get(newCfg, "enable_vision_rag", false))
	oldVision := truthy(get(stored, "enable_vision_rag", false))
	if chunkNum != 0 && newVision != oldVision {
		verb := "disable"
		if newVision {
			verb = "enable"
		}
		return fmt.Sprintf("Cannot %s vision RAG when the dataset already contains %d chunk(s). Delete all documents first or create a new dataset.", verb, chunkNum), nil
	}
	if chunkNum != 0 && oldVision {
		newVID, oldVID := get(newCfg, "vision_retrieval_id", ""), get(stored, "vision_retrieval_id", "")
		if truthy(newVID) && truthy(oldVID) {
			newS, okNew := newVID.(string)
			oldS, okOld := oldVID.(string)
			if !okNew || !okOld {
				return "", fmt.Errorf("%w: vision_retrieval_id", ErrType)
			}
			if stripProvider(newS) != stripProvider(oldS) {
				return fmt.Sprintf("Cannot change vision retrieval model from '%s' to '%s' when the dataset already contains %d chunk(s). Delete all documents first or create a new dataset.", oldS, newS, chunkNum), nil
			}
		}
	}
	return "", nil
}

// VisionStorePlan is the part of _apply_vision_store_changes
// (dataset_api_service.py) the fork decides from the configs alone: the
// store steps on a dataset whose vision was on, in the fork's order
// (quantization in place, then the sparse wipes, the irreversible step last,
// F-SET-16). The empty-dataset collection reset (F-SET-17) is the lab's own
// rule over the recorded collection settings (internal/service/dataset).
type VisionStorePlan struct {
	// Quantization is the per-dataset collection's new quantization mode,
	// applied in place; empty when unchanged. A token-pool change has no
	// store step (the fork only logs it: it applies to new ingests).
	Quantization string
	// WipeSparse: the sparse mode or model changed; the dataset's sparse
	// vectors are cleared in its per-dataset collection, then in the legacy
	// tenant-wide one (qdrant.VisionCollectionNames, the port of
	// vision_index_name).
	WipeSparse bool
}

// PlanVisionStoreSteps ports the config decisions of
// _apply_vision_store_changes: stored is the dataset's config before the
// update, next the config the update stores. No step unless vision was on.
func PlanVisionStoreSteps(stored, next map[string]any) VisionStorePlan {
	var plan VisionStorePlan
	if !truthy(get(stored, "enable_vision_rag", false)) {
		return plan
	}
	if oldQuant, newQuant := visionQuantization(stored), visionQuantization(next); newQuant != oldQuant {
		plan.Quantization = newQuant
	}
	oldMode, oldModel := get(stored, "vision_sparse_mode", "off"), get(stored, "vision_sparse_model_id", "")
	newMode, newModel := get(next, "vision_sparse_mode", oldMode), get(next, "vision_sparse_model_id", oldModel)
	plan.WipeSparse = !pyEqual(newMode, oldMode) || !pyEqual(newModel, oldModel)
	return plan
}

func stripProvider(value string) string {
	head, _, _ := strings.Cut(value, "@")
	return head
}

// visionQuantization ports vision_quantization (vision_rag.py): none, int8
// or binary; anything else is none.
func visionQuantization(parserConfig map[string]any) string {
	raw := get(parserConfig, "vision_quantization", "none")
	s, ok := raw.(string)
	if !truthy(raw) || !ok {
		// str() of a non-string never equals a lower-case mode name.
		return "none"
	}
	switch s = pyvalue.Lower(pyvalue.Strip(s)); s {
	case "int8", "binary":
		return s
	}
	return "none"
}

// DatasetChunkMethodBlock ports update_dataset's chunk-method block on req,
// in place: a method change (req parser_id differs from storedParserID, both
// the fork's ids) without parser_config sets parser_config to the new
// method's defaults with the stored VISION_PARSER_CONFIG_KEYS and
// METHOD_INDEPENDENT_FORK_KEYS carried over as stored (RC-239: an absent key
// stays absent, false and null are kept); otherwise an empty parser_config is
// removed.
func DatasetChunkMethodBlock(req map[string]any, storedParserID string, stored map[string]any, env Env) error {
	chunkMethod := req["parser_id"]
	if truthy(chunkMethod) && !pyEqual(chunkMethod, storedParserID) {
		if truthy(req["parser_config"]) {
			return nil
		}
		method, ok := chunkMethod.(string)
		if !ok {
			return fmt.Errorf("%w: parser_id", ErrType)
		}
		defaults, err := GetParserConfig(method, nil, env)
		if err != nil {
			return err
		}
		for k, v := range stored {
			if visionParserConfigKeys[k] || methodIndependentForkKeys[k] {
				defaults[k] = deepCopy(v)
			}
		}
		req["parser_config"] = defaults
		return nil
	}
	if v, ok := req["parser_config"]; ok && !truthy(v) {
		delete(req, "parser_config")
	}
	return nil
}

// ListedDocument is one row of the dataset's document listing the
// propagation reads.
type ListedDocument struct {
	ID           string
	ChunkNum     any
	Progress     any
	ParserConfig any
}

// visionSettingsWanted ports the first half of
// _propagate_vision_settings_to_unparsed_documents: the
// VISION_PARSER_CONFIG_KEYS the dataset config holds, and with a previous
// config (hasPrevious) only those whose value changed. Empty: nothing to
// propagate and no listing.
func visionSettingsWanted(parserConfig, previous map[string]any, hasPrevious bool) map[string]any {
	wanted := map[string]any{}
	for k, v := range parserConfig {
		if !visionParserConfigKeys[k] {
			continue
		}
		if hasPrevious && pyEqual(previous[k], v) {
			continue
		}
		wanted[k] = v
	}
	return wanted
}

// PropagateVisionSettings ports _propagate_vision_settings_to_unparsed_documents
// (dataset_api_service.py): the wanted vision keys are written to every
// listed document with no chunks and progress <= 0 (not started or failed),
// only the keys whose value differs from the document's. list is the
// dataset's document listing; write stores one document's changed keys
// (DocumentService.update_parser_config: ApplyConfigWrite, F-SET-13). The
// fork logs a failed listing or write and goes on; the port goes on too and
// returns those errors joined, for the caller to decide (plan v2 F5: one
// config transaction).
func PropagateVisionSettings(parserConfig, previous map[string]any, hasPrevious bool,
	list func() ([]ListedDocument, error), write func(id string, changed map[string]any) error) error {
	wanted := visionSettingsWanted(parserConfig, previous, hasPrevious)
	if len(wanted) == 0 {
		return nil
	}
	documents, err := list()
	if err != nil {
		return fmt.Errorf("list documents to propagate vision settings: %w", err)
	}
	var failed []error
	for _, doc := range documents {
		if truthy(doc.ChunkNum) {
			continue
		}
		progress := doc.Progress
		if !truthy(progress) {
			progress = int64(0)
		}
		p, ok := pyNumber(progress)
		if !ok {
			// The fork's loop raises here; the writes before it stay failed.
			return errors.Join(append(failed, fmt.Errorf("%w: document %s progress", ErrType, doc.ID))...)
		}
		if p.Sign() > 0 {
			continue
		}
		current, err := object(doc.ParserConfig)
		if err != nil {
			return errors.Join(append(failed, fmt.Errorf("%w: document %s parser_config", err, doc.ID))...)
		}
		changed := map[string]any{}
		for k, v := range wanted {
			if !pyEqual(current[k], v) {
				changed[k] = deepCopy(v)
			}
		}
		if len(changed) == 0 {
			continue
		}
		if err := write(doc.ID, changed); err != nil {
			failed = append(failed, fmt.Errorf("propagate vision settings to document %s: %w", doc.ID, err))
		}
	}
	return errors.Join(failed...)
}
