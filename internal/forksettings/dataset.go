package forksettings

import (
	"errors"
	"fmt"
	"sort"
	"strings"

	"ragflow/internal/pyvalue"
)

// The dataset update path (update_dataset, dataset_api_service.py), in the
// fork's order: ApplyDatasetExt, DatasetParserConfigBlock, PlanVisionGuard,
// DatasetChunkMethodBlock; after the config is stored,
// PropagateVisionSettings. req is the validator's partial dump (by alias:
// parser_id, embd_id).

// ApplyDatasetExt ports update_dataset's ext and auto_metadata_config block
// on req, in place: auto_metadata_config is removed and mapped into
// parser_config (metadata from its `fields`, enable_metadata from its
// `enabled`), then the ext keys are set over req, so an ext key wins over the
// body and the mapping. ext is the validator's validated ext values (plan
// v2.2: the lab never merges the raw ext dict, F-SET-8); req carries no ext.
func ApplyDatasetExt(req, ext map[string]any) error {
	if err := mapAutoMetadataConfig(req); err != nil {
		return err
	}
	for k, v := range ext {
		req[k] = deepCopy(v)
	}
	return nil
}

// CreateDatasetBlock ports create_dataset's request block
// (dataset_api_service.py:320-348) on the validator's create dump, in place:
// a null or absent language is removed, auto_metadata_config is mapped into
// parser_config as on update, a truthy parser_config has its `ext` flattened,
// and then the validated ext values are set over req. The order differs from
// update's (ApplyDatasetExt, then the merge flattens): an admitted ext
// parser_config is set after the flattening and keeps its own `ext` key, as in
// the fork. Not in the F-a golden (no create helper there); pinned by
// create_test.go.
func CreateDatasetBlock(req, ext map[string]any) error {
	if req["language"] == nil {
		delete(req, "language")
	}
	if err := mapAutoMetadataConfig(req); err != nil {
		return err
	}
	if v := req["parser_config"]; truthy(v) {
		parserConfig, ok := v.(map[string]any)
		if !ok {
			return fmt.Errorf("%w: parser_config", ErrNotObject)
		}
		flattenParserConfigExt(parserConfig)
	}
	for k, v := range ext {
		req[k] = deepCopy(v)
	}
	return nil
}

// mapAutoMetadataConfig ports the auto_metadata_config block both dataset
// paths share (dataset_api_service.py:329-345, 588-603), in place.
func mapAutoMetadataConfig(req map[string]any) error {
	autoMeta := get(req, "auto_metadata_config", map[string]any{})
	delete(req, "auto_metadata_config")
	if truthy(autoMeta) {
		meta, ok := autoMeta.(map[string]any)
		if !ok {
			return fmt.Errorf("%w: auto_metadata_config", ErrNotObject)
		}
		parserCfg, ok := map[string]any{}, true
		if v := req["parser_config"]; truthy(v) {
			parserCfg, ok = v.(map[string]any)
			if !ok {
				return fmt.Errorf("%w: parser_config", ErrType)
			}
		}
		fieldsRaw := get(meta, "fields", []any{})
		list, ok := fieldsRaw.([]any)
		if !ok {
			return fmt.Errorf("%w: auto_metadata_config.fields", ErrType)
		}
		fields := make([]any, 0, len(list))
		for _, raw := range list {
			f, ok := raw.(map[string]any)
			if !ok {
				return fmt.Errorf("%w: auto_metadata_config.fields item", ErrNotObject)
			}
			fields = append(fields, map[string]any{
				"name":            deepCopy(get(f, "name", "")),
				"type":            deepCopy(get(f, "type", "")),
				"description":     deepCopy(f["description"]),
				"examples":        deepCopy(f["examples"]),
				"restrict_values": deepCopy(get(f, "restrict_values", false)),
			})
		}
		parserCfg["metadata"] = fields
		parserCfg["enable_metadata"] = deepCopy(get(meta, "enabled", true))
		req["parser_config"] = parserCfg
	}
	return nil
}

// VisionKeysChanged returns the VISION_PARSER_CONFIG_KEYS whose value differs
// (Python ==; an absent key is None) between the stored dataset config and
// next, sorted. The lab refuses such a change on update until Gate F-f serves
// the vision write-time rules (store steps, settings fence, propagation).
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

// DatasetParserConfigBlock ports update_dataset's `if req.get("parser_config")`
// block on req, in place: the parent_child flattening (children_delimiter,
// enable_children; parent_child off is stored as {}, F-SET-5 mirrored), then
// mergeParserConfig(stored, incoming). A parser_config or parent_child that is
// not an object is ErrNotObject.
func DatasetParserConfigBlock(req, stored map[string]any) error {
	if !truthy(req["parser_config"]) {
		return nil
	}
	incoming, ok := req["parser_config"].(map[string]any)
	if !ok {
		return fmt.Errorf("%w: parser_config", ErrNotObject)
	}
	pcValue := get(incoming, "parent_child", map[string]any{})
	pc, ok := pcValue.(map[string]any)
	if !ok {
		return fmt.Errorf("%w: parser_config.parent_child", ErrNotObject)
	}
	if truthy(pc["use_parent_child"]) {
		incoming["children_delimiter"] = deepCopy(get(pc, "children_delimiter", "\n"))
		incoming["enable_children"] = deepCopy(get(pc, "use_parent_child", true))
	} else {
		incoming["children_delimiter"] = ""
		incoming["enable_children"] = false
		incoming["parent_child"] = map[string]any{}
	}
	req["parser_config"] = mergeParserConfig(stored, incoming)
	return nil
}

// VisionGuardPlan is update_dataset's vision guard block decided on the
// merged request: a refusal, or the store steps in the fork's order.
type VisionGuardPlan struct {
	// Refusal is the fork's message when the change is refused (chunks
	// exist and vision is flipped or its model changes); nothing else runs.
	Refusal string
	// WipeSparse: the sparse mode or model changed on a vision dataset; the
	// dataset's sparse vectors are cleared in its per-dataset collection, then
	// in the legacy tenant-wide one (qdrant.VisionCollectionNames, the port of
	// vision_index_name).
	WipeSparse bool
	// Quantization is the per-dataset collection's new quantization mode,
	// applied in place; empty when unchanged or vision is off. A token-pool
	// change has no store step (the fork only logs it: it applies to new
	// ingests).
	Quantization string
}

// PlanVisionGuard ports update_dataset's vision guard block (`if
// "parser_config" in req and isinstance(...)`) with vision_quantization: req
// is the request after DatasetParserConfigBlock, stored and chunkNum the
// dataset before the update.
func PlanVisionGuard(req, stored map[string]any, chunkNum int64) (*VisionGuardPlan, error) {
	plan := &VisionGuardPlan{}
	newCfg, ok := req["parser_config"].(map[string]any)
	if !ok {
		return plan, nil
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
		plan.Refusal = fmt.Sprintf("Cannot %s vision RAG when the dataset already contains %d chunk(s). Delete all documents first or create a new dataset.", verb, chunkNum)
		return plan, nil
	}
	if chunkNum != 0 && oldVision {
		newVID, oldVID := get(newCfg, "vision_retrieval_id", ""), get(stored, "vision_retrieval_id", "")
		if truthy(newVID) && truthy(oldVID) {
			newS, okNew := newVID.(string)
			oldS, okOld := oldVID.(string)
			if !okNew || !okOld {
				return nil, fmt.Errorf("%w: vision_retrieval_id", ErrType)
			}
			if stripProvider(newS) != stripProvider(oldS) {
				plan.Refusal = fmt.Sprintf("Cannot change vision retrieval model from '%s' to '%s' when the dataset already contains %d chunk(s). Delete all documents first or create a new dataset.", oldS, newS, chunkNum)
				return plan, nil
			}
		}
	}
	if !oldVision {
		return plan, nil
	}
	oldMode, oldModel := get(stored, "vision_sparse_mode", "off"), get(stored, "vision_sparse_model_id", "")
	newMode, newModel := get(newCfg, "vision_sparse_mode", oldMode), get(newCfg, "vision_sparse_model_id", oldModel)
	plan.WipeSparse = !pyEqual(newMode, oldMode) || !pyEqual(newModel, oldModel)
	if oldQuant, newQuant := visionQuantization(stored), visionQuantization(newCfg); newQuant != oldQuant {
		plan.Quantization = newQuant
	}
	return plan, nil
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
// method's defaults with the stored VISION_PARSER_CONFIG_KEYS carried over;
// otherwise an empty parser_config is removed. `audio` without parser_config
// is ErrAudioDefaults (lab F-SET-11).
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
			return errAudioDefaultsHint(err)
		}
		for k, v := range stored {
			if visionParserConfigKeys[k] {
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
