package forksettings

import (
	"errors"
	"fmt"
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

// VisionSchemaInputs are the settings a vision writer builds the dataset's
// collection and points from (_vision_schema_inputs, dataset_api_service.py,
// RC-267 V7). The sparse pair keeps the raw values (`value or "off"`,
// `value or ""`) and compares them with Python's ==.
type VisionSchemaInputs struct {
	Enable       bool
	Model        string
	Quantization string
	SparseMode   any
	SparseModel  any
	Stages       int
}

// VisionSchemaInputsOf ports _vision_schema_inputs: the enable flag's
// truthiness, str() of the full vision_retrieval_id, the normalised
// quantization, the raw sparse pair and the effective search stages. The
// stages' ErrOverflow is Python's uncaught OverflowError.
func VisionSchemaInputsOf(config map[string]any) (VisionSchemaInputs, error) {
	stages, err := EffectiveVisionStages(config)
	if err != nil {
		return VisionSchemaInputs{}, err
	}
	model := ""
	if v := config["vision_retrieval_id"]; truthy(v) {
		model = pyvalue.Str(v)
	}
	mode, sparseModel := config["vision_sparse_mode"], config["vision_sparse_model_id"]
	if !truthy(mode) {
		mode = "off"
	}
	if !truthy(sparseModel) {
		sparseModel = ""
	}
	return VisionSchemaInputs{Enable: truthy(config["enable_vision_rag"]), Model: model, Quantization: visionQuantization(config),
		SparseMode: mode, SparseModel: sparseModel, Stages: stages}, nil
}

// Equal is the dict equality of two _vision_schema_inputs results.
func (s VisionSchemaInputs) Equal(o VisionSchemaInputs) bool {
	return s.Enable == o.Enable && s.Model == o.Model && s.Quantization == o.Quantization && s.sparseEqual(o) && s.Stages == o.Stages
}

func (s VisionSchemaInputs) sparseEqual(o VisionSchemaInputs) bool {
	return pyEqual(s.SparseMode, o.SparseMode) && pyEqual(s.SparseModel, o.SparseModel)
}

// sparseRepr is repr() of the (mode, model) tuple.
func (s VisionSchemaInputs) sparseRepr() string {
	return "(" + pyvalue.Repr(s.SparseMode) + ", " + pyvalue.Repr(s.SparseModel) + ")"
}

// VisionChangeInert ports _vision_off_change_is_inert: with vision off
// before and after, a change of neither the model nor the sparse pair needs
// no decision.
func VisionChangeInert(old, next VisionSchemaInputs) bool {
	if old.Enable || next.Enable {
		return false
	}
	return old.Model == next.Model && old.sparseEqual(next)
}

// VisionDecision is what a settings save does to the dataset's vision store.
type VisionDecision int

const (
	// VisionDecisionNone: no V7 input changed, or the change is inert.
	VisionDecisionNone VisionDecision = iota
	// VisionDecisionBump: the current generation holds no point; the save
	// moves the dataset to the next generation.
	VisionDecisionBump
	// VisionDecisionInPlace: the collection keeps its points.
	VisionDecisionInPlace
	// VisionDecisionRefuse: the save is refused with the decision's message.
	VisionDecisionRefuse
)

// VisionChangeDecision ports _vision_change_decision (RC-267 invariant 291)
// on the counts read under the tenant lock, in the fork's order: no change;
// a model change while the dataset holds points (its current generation and
// its legacy points); a sparse change from a mode other than off while it
// holds points; a bump when the current generation is empty; a raise of the
// effective stages to 3 with points; otherwise in place. Lab deviation
// (RC-333): the stage raise with points is refused whatever the collection's
// schema, because a collection with the global vector can still hold points
// indexed with 2 stages, which carry none.
func VisionChangeDecision(old, next VisionSchemaInputs, currentPoints, legacyPoints int) (VisionDecision, string) {
	if old.Equal(next) || VisionChangeInert(old, next) {
		return VisionDecisionNone, ""
	}
	points := currentPoints + legacyPoints
	if old.Model != next.Model && points != 0 {
		return VisionDecisionRefuse, fmt.Sprintf("Cannot change vision retrieval model from '%s' to '%s' while the dataset holds "+
			"%d vision point(s). Delete all documents first or create a new dataset.", old.Model, next.Model, points)
	}
	if !old.sparseEqual(next) && !pyEqual(old.SparseMode, "off") && points != 0 {
		return VisionDecisionRefuse, fmt.Sprintf("Vision sparse settings cannot change from %s to %s while the dataset holds "+
			"%d vision point(s): the stored sparse vectors use the old vocabulary. Delete all documents first or create a new dataset.",
			old.sparseRepr(), next.sparseRepr(), points)
	}
	if currentPoints == 0 {
		return VisionDecisionBump, ""
	}
	if old.Stages < 3 && next.Stages >= 3 {
		return VisionDecisionRefuse, fmt.Sprintf("Vision search stages cannot change to 3 while the dataset's vision collection holds "+
			"%d point(s): points indexed with 2 stages carry no global vector, and Qdrant cannot add it to them. Delete the "+
			"dataset's documents first (points left without a document need an operator cleanup), or create a new dataset with "+
			"3 stages. (lab refusal fork_vision_settings_stages_points)", currentPoints)
	}
	return VisionDecisionInPlace, ""
}

// CopyConfig deep-copies a decoded config (objects and lists; scalars are
// immutable), for a caller that runs the ports twice on one request.
func CopyConfig(m map[string]any) map[string]any { return copyObject(m) }
