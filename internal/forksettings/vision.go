package forksettings

import (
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
// settings-level refusals in its order (vision:adaptive_scope;
// vision:model_ref or vision:legacy_model; vision:sparse_mode or
// vision:sparse_model), and, when vision is enabled and nothing is refused,
// the four settings the gateway records for the dataset's vision collection
// (rebase invariant L26: vision_quantization, vision_sparse_mode,
// vision_sparse_model_id, "" while sparse is off, vision_retrieval_id). The
// document-level vision:non_pdf refusal is the run's alone. A run computes
// the same values from the document's effective config, in which every
// dataset vision key that is not null wins (effective_vision_config).
func VisionAdmission(config map[string]any) (enabled bool, refused []string, settings map[string]string) {
	if !truthy(config["enable_vision_rag"]) {
		return false, nil, nil
	}
	if truthy(get(config, "vision_adaptive_scope", false)) {
		refused = append(refused, "vision:adaptive_scope")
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

// CopyConfig deep-copies a decoded config (objects and lists; scalars are
// immutable), for a caller that runs the ports twice on one request.
func CopyConfig(m map[string]any) map[string]any { return copyObject(m) }
