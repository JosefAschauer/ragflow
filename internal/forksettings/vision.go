package forksettings

import (
	"errors"
	"strings"

	"ragflow/internal/pyvalue"
)

// SPLADEModel is the one sparse model the lab's vision runs admit with
// sparse mode sentence_transformers (vision_sidecar/canonical_index.py
// SPLADE_MODEL, read by canonical_plan.py vision_admission).
const SPLADEModel = "naver/splade-v3-distilbert"

// VisionAdmission ports the dataset-config part of the sidecar's
// vision_admission (vision_sidecar/canonical_plan.py) on a dataset config:
// whether vision is enabled (vision_rag.is_vision_enabled), the run's
// settings-level refusals in its order (vision:model_ref or
// vision:legacy_model; vision:sparse_mode or vision:sparse_model), and, when vision is enabled and nothing is refused,
// the four settings the gateway records for the dataset's vision collection
// (rebase invariant L26: vision_quantization, vision_sparse_mode,
// vision_sparse_model_id, "" while sparse is off, vision_retrieval_id). Whether
// a document runs the vision step at all (its type, or vision_adaptive_scope
// for a non-PDF: the fork's _supports_vision_sidecar_indexing) is the run's
// decision alone. A run computes
// the same values from the document's effective config, in which every
// dataset vision key that is not null wins (effective_vision_config).
func VisionAdmission(config map[string]any) (enabled bool, refused []string, settings map[string]string) {
	if !truthy(config["enable_vision_rag"]) {
		return false, nil, nil
	}
	ref := config["vision_retrieval_id"]
	refText, refIsString := ref.(string)
	switch {
	case !truthy(ref) && truthy(config["tenant_vision_retrieval_id"]):
		refused = append(refused, "vision:legacy_model")
	case !truthy(ref):
		refused = append(refused, "vision:model_ref")
	case !refIsString || strings.Count(refText, "@") < 2:
		refused = append(refused, "vision:legacy_model")
	}
	mode, modeOK := visionSparseMode(config)
	model, modelOK := visionSparseModelID(config)
	switch {
	case !modeOK || (mode != "off" && mode != "sentence_transformers"):
		refused = append(refused, "vision:sparse_mode")
	case mode == "sentence_transformers" && (!modelOK || model != SPLADEModel):
		refused = append(refused, "vision:sparse_model")
	}
	if len(refused) > 0 {
		return true, refused, nil
	}
	if mode == "off" {
		model = ""
	}
	return true, nil, map[string]string{"vision_quantization": visionQuantization(config), "vision_sparse_mode": mode,
		"vision_sparse_model_id": model, "vision_retrieval_id": refText}
}

// visionSparseMode ports vision_rag.vision_sparse_mode: str(value or "off")
// stripped and lower-cased. ok is false for a value whose str() the port
// does not reproduce (a container), which is never an admitted mode.
func visionSparseMode(config map[string]any) (string, bool) {
	raw := get(config, "vision_sparse_mode", "off")
	if !truthy(raw) {
		raw = "off"
	}
	text, ok := pyStr(raw)
	if !ok {
		return "", false
	}
	return pyvalue.Lower(pyvalue.Strip(text)), true
}

// visionSparseModelID ports vision_rag.vision_sparse_model_id: None stays
// None (""), anything else is str(value).strip(), "" read as None. ok is
// false for a value whose str() the port does not reproduce (a container),
// which is never the admitted model.
func visionSparseModelID(config map[string]any) (string, bool) {
	raw := config["vision_sparse_model_id"]
	if raw == nil {
		return "", true
	}
	text, ok := pyStr(raw)
	if !ok {
		return "", false
	}
	return pyvalue.Strip(text), true
}

// VisionSearchStages ports vision_rag.vision_search_stages:
// int(value or 2), 2 when int() refuses it (TypeError, ValueError), and 2
// for any result but 2 or 3. Python's int() of an infinite float raises
// OverflowError, which the fork does not catch: that is ErrOverflow here.
func VisionSearchStages(config map[string]any) (int, error) {
	raw := config["vision_search_stages"]
	if !truthy(raw) {
		return 2, nil
	}
	n, err := pyInt(raw)
	switch {
	case errors.Is(err, ErrOverflow):
		return 0, err
	case err != nil:
		return 2, nil
	case n.IsInt64() && (n.Int64() == 2 || n.Int64() == 3):
		return int(n.Int64()), nil
	}
	return 2, nil
}

// EffectiveVisionStages ports _effective_vision_stages
// (dataset_api_service.py, RC-247): the stages a dataset ingests with, its
// setting while vision is on, else 2 (no global vector is written).
func EffectiveVisionStages(config map[string]any) (int, error) {
	if !truthy(config["enable_vision_rag"]) {
		return 2, nil
	}
	return VisionSearchStages(config)
}

// VisionStagesRaised is the condition of _apply_vision_store_changes's stage
// step (RC-247 D-1, invariant 262), in its evaluation order: vision on in
// next, and the effective stages going from below 3 to 3. Turning vision on
// at 3 stages counts as a raise.
func VisionStagesRaised(stored, next map[string]any) (bool, error) {
	if !truthy(next["enable_vision_rag"]) {
		return false, nil
	}
	before, err := EffectiveVisionStages(stored)
	if err != nil || before >= 3 {
		return false, err
	}
	after, err := EffectiveVisionStages(next)
	if err != nil {
		return false, err
	}
	return after >= 3, nil
}

// CopyConfig deep-copies a decoded config (objects and lists; scalars are
// immutable), for a caller that runs the ports twice on one request.
func CopyConfig(m map[string]any) map[string]any { return copyObject(m) }
