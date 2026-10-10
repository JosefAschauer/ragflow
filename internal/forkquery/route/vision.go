package route

import (
	"strings"

	"ragflow/internal/pyvalue"
)

// visionPlan is the fork's vision decision for the request (Dealer.
// _resolve_vision_context, search.py:424-460) as Go makes it for the worker,
// which checks it against the same decision over the same rows
// (canonical_query.check_vision_models).
type visionPlan struct {
	// vision is the frame's models.vision: nil, *VisionConfig or VisionLookupError.
	vision any
	sparse *SparseConfig
	// on: the vision branch runs, so the delegation admits vision collections.
	on bool
}

// visionSparseMode is vision_rag.vision_sparse_mode.
func visionSparseMode(pc *pyvalue.Dict) string {
	value := getOr(pc, "vision_sparse_mode", "off")
	if !pyvalue.Truthy(value) {
		value = "off"
	}
	return pyvalue.Lower(pyvalue.Strip(pyvalue.Str(value)))
}

// visionSparseModelID is vision_rag.vision_sparse_model_id (nil for None).
func visionSparseModelID(pc *pyvalue.Dict) *string {
	value, _ := pc.Get("vision_sparse_model_id")
	if value == nil {
		return nil
	}
	text := pyvalue.Strip(pyvalue.Str(value))
	if text == "" {
		return nil
	}
	return &text
}

// decideVision takes the rows in get_by_ids order (primary key) with their
// parsed parser_config. It answers a refusal where the lab cannot serve what the
// fork would run, or a read failure.
func (r *resolver) decideVision(rows []Knowledgebase, configs map[string]*pyvalue.Dict) (visionPlan, error) {
	var enabled []int
	for i := range rows {
		if value, _ := configs[rows[i].ID].Get("enable_vision_rag"); pyvalue.Truthy(value) {
			enabled = append(enabled, i)
		}
	}
	if len(enabled) == 0 {
		return visionPlan{}, nil
	}
	ids := map[string]bool{}
	modes := map[string]bool{}
	sparseIDs := map[string]bool{}
	nonString := false
	for _, i := range enabled {
		pc := configs[rows[i].ID]
		if value, _ := pc.Get("vision_retrieval_id"); pyvalue.Truthy(value) {
			switch v := value.(type) {
			case []any, *pyvalue.Dict:
				// The fork's set() raises TypeError (unhashable) inside the route's try;
				// the worker's check_vision_models raises the same, before any work.
				return visionPlan{}, nil
			case string:
				ids[v] = true
			default:
				nonString = true
			}
		}
		modes[visionSparseMode(pc)] = true
		id := ""
		if p := visionSparseModelID(pc); p != nil {
			id = *p
		}
		sparseIDs[id] = true
	}
	if nonString {
		return visionPlan{}, refused(RefuseVisionModel)
	}
	if len(ids) != 1 || len(modes) > 1 || len(sparseIDs) > 1 {
		// F-Q-4, mirrored: inconsistent vision settings answer text-only.
		return visionPlan{}, nil
	}
	first := configs[rows[enabled[0]].ID]
	tenantID := rows[enabled[0]].TenantID
	plan := visionPlan{}
	if mode := visionSparseMode(first); mode != "off" {
		plan.sparse = &SparseConfig{Mode: mode, ModelID: visionSparseModelID(first)}
	}
	ref, _ := first.Get("vision_retrieval_id")
	refText, _ := ref.(string)
	if !pyvalue.Truthy(ref) {
		// _resolve_vision_model_config falls back to tenant_vision_retrieval_id, a
		// legacy id; the frame's vision config must carry the first row's ref.
		if tvr, _ := first.Get("tenant_vision_retrieval_id"); pyvalue.Truthy(tvr) {
			return visionPlan{}, refused(RefuseVisionModel)
		}
		plan.vision = VisionLookupError{LookupError: "Vision retrieval model is missing from parser_config"}
		return plan, nil
	}
	var model *resolved
	var err error
	if strings.Count(refText, "@") >= 2 {
		model, err = r.providerInstance(tenantID, typeVisionRetrieval, refText)
	} else {
		err = r.byTypeAndName(tenantID, typeVisionRetrieval, refText)
	}
	switch e := err.(type) {
	case nil:
	case *pyExc:
		// Every exception of the lookup is swallowed into a text-only answer
		// (search.py:445-454); the worker raises it as LookupError.
		plan.vision = VisionLookupError{LookupError: e.Str}
		return plan, nil
	case *labError:
		if e.code == RefuseModelExtra {
			// The fork raises reading the stored extra inside the same swallow. A
			// config the lab cannot serve (RefuseModelConfig) is not swallowed: the
			// fork runs the vision branch with it.
			plan.vision = VisionLookupError{LookupError: "the vision model's stored configuration is not decodable"}
			return plan, nil
		}
		return visionPlan{}, refused(RefuseVisionModel)
	default:
		return visionPlan{}, err
	}
	if model.keyed {
		// As index mode (forkrun.VisionModelResolver): the vision runtime takes the
		// mounted key only, never a stored credential.
		return visionPlan{}, refused(RefuseVisionModel)
	}
	plan.vision = &VisionConfig{Ref: refText, LLMFactory: model.cfg.LLMFactory, LLMName: model.cfg.LLMName,
		ModelType: typeVisionRetrieval, APIBase: model.cfg.APIBase, MaxTokens: model.cfg.MaxTokens,
		Profile: model.cfg.Profile, RuntimeModelName: model.cfg.RuntimeModelName}
	plan.on = true
	return plan, nil
}
