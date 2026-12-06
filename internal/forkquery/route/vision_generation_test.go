package route

import (
	"encoding/json"
	"testing"

	"ragflow/internal/pyvalue"
)

// TestFrameKBsCarryEachRowsVisionGeneration pins Q11 (P-RC267 U4): each
// frame dataset row carries its own row's vision generation, for a frame of
// two datasets at different generations, and the row's JSON names it as the
// core reads it (kb.vision_generation).
func TestFrameKBsCarryEachRowsVisionGeneration(t *testing.T) {
	rows := []Knowledgebase{
		{ID: "kb-a", TenantID: "t1", Status: "1", EmbdID: "e", Permission: "me", Name: "a", Language: "English", VisionGeneration: 17},
		{ID: "kb-b", TenantID: "t1", Status: "1", EmbdID: "e", Permission: "me", Name: "b", Language: "English", VisionGeneration: 3},
	}
	kbs, _, err := FrameKBs(rows, map[string]*pyvalue.Dict{"kb-a": pyvalue.NewDict(), "kb-b": pyvalue.NewDict()})
	if err != nil {
		t.Fatal(err)
	}
	for i, want := range []int64{17, 3} {
		raw, err := json.Marshal(kbs[i])
		if err != nil {
			t.Fatal(err)
		}
		var fields map[string]any
		if err := json.Unmarshal(raw, &fields); err != nil {
			t.Fatal(err)
		}
		if got, ok := fields["vision_generation"].(float64); !ok || int64(got) != want {
			t.Fatalf("row %s vision_generation %v; want %d", rows[i].ID, fields["vision_generation"], want)
		}
	}
}
