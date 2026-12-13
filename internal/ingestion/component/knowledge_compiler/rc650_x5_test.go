package knowledge_compiler

import (
	"testing"

	"ragflow/internal/ingestion/component/knowledge_compiler/common"
)

// TestRC650X5P512_ModeOverlay pins K8: a template config's wiki `mode` string
// sets the plan switch, with the exact strings prod compares, and only when no
// earlier source (the DSL, `no_plan`, `plan`) has set it.
func TestRC650X5P512_ModeOverlay(t *testing.T) {
	yes, no := true, false
	cases := []struct {
		name    string
		initial *bool
		cfg     map[string]any
		want    *bool // nil = the plan switch stays unset
	}{
		{"topic", nil, map[string]any{"mode": "topic"}, &yes},
		{"entity", nil, map[string]any{"mode": "entity"}, &no},
		{"absent", nil, map[string]any{}, nil},
		{"capitalised_is_no_match", nil, map[string]any{"mode": "Topic"}, nil},
		{"upper_entity_is_no_match", nil, map[string]any{"mode": "ENTITY"}, nil},
		{"other_value", nil, map[string]any{"mode": "graph"}, nil},
		{"non_string", nil, map[string]any{"mode": true}, nil},
		{"no_plan_beats_topic", nil, map[string]any{"mode": "topic", "no_plan": true}, &no},
		{"plan_true_beats_entity", nil, map[string]any{"mode": "entity", "plan": true}, &yes},
		{"plan_false_beats_topic", nil, map[string]any{"mode": "topic", "plan": false}, &no},
		{"dsl_true_beats_entity", &yes, map[string]any{"mode": "entity"}, &yes},
		{"dsl_false_beats_topic", &no, map[string]any{"mode": "topic"}, &no},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			param := common.Param{Plan: tc.initial}
			overlayTemplateConfig(&param, tc.cfg)
			switch {
			case tc.want == nil && param.Plan != nil:
				t.Fatalf("Plan = %t, want unset", *param.Plan)
			case tc.want != nil && param.Plan == nil:
				t.Fatalf("Plan unset, want %t", *tc.want)
			case tc.want != nil && *param.Plan != *tc.want:
				t.Fatalf("Plan = %t, want %t", *param.Plan, *tc.want)
			}
		})
	}
}
