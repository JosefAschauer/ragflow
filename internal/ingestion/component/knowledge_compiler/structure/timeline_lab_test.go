package structure

import (
	"context"
	"testing"

	"ragflow/internal/ingestion/component/knowledge_compiler/common"
)

// TestDropIsolatedTimelineEntities and TestStructureRunTimelineKind are
// restored from the upstream parent of the timeline removal.

func TestDropIsolatedTimelineEntities(t *testing.T) {
	rows := []common.Product{
		entRow("e-a", "Alpha"), entRow("e-b", "Beta"), entRow("e-o", "Orphan"),
		relRow("r-ab", "Alpha", "Beta"),
	}
	out := dropIsolatedTimelineEntities(rows)
	if len(out) != 3 {
		t.Fatalf("expected 3 survivors (2 entities + 1 relation), got %d", len(out))
	}
	for _, row := range out {
		if row.ID == "e-o" {
			t.Fatalf("orphan timeline entity must be dropped")
		}
	}
}

// TestStructureRunTimelineKind exercises the full timeline pipeline end to
// end: extraction → LLM dedup → chain correction (fan-out dropped) →
// orphan-entity cleanup (the dropped relation's target becomes isolated).
func TestStructureRunTimelineKind(t *testing.T) {
	deps := common.Deps{Chat: &graphChat{}, Embed: hashEmbedder{dim: 16}, TenantID: "t1", DatasetID: "d1"}
	param := testParam()
	inputs := common.Inputs{
		DocID: "doc1",
		Chunks: []common.Chunk{
			{ID: "c1", Text: "Alpha is a Beta."},
			{ID: "c2", Text: "Alpha also links Gamma."},
		},
		VariantSpecific: map[string]any{"parser_config": map[string]any{
			"kind": "timeline",
			"entity": map[string]any{"fields": []any{
				map[string]any{"type": "letter", "description": "a single letter entity"},
			}},
			"relation": map[string]any{"fields": []any{
				map[string]any{"type": "linked", "description": "a link between letters"},
			}},
		}},
	}
	out, err := Run(context.Background(), deps, param, inputs)
	if err != nil {
		t.Fatalf("Run timeline: %v", err)
	}
	var entities, relations int
	for _, p := range out.Products {
		switch p.Meta["kind"] {
		case "entity":
			entities++
			if p.Meta["name"] == "Gamma" {
				t.Errorf("Gamma must be dropped: its only relation was corrected away, leaving it isolated")
			}
		case "relation":
			relations++
			if p.Meta["to"] == "Gamma" {
				t.Errorf("fan-out relation Alpha→Gamma must be dropped by chain correction")
			}
		}
	}
	if entities != 2 || relations != 1 {
		t.Fatalf("timeline survivors = %d entities + %d relations, want 2+1 (Alpha, Beta, Alpha→Beta)", entities, relations)
	}
}

func TestLabIsChainKind(t *testing.T) {
	for kind, want := range map[Type]bool{Type("timeline"): true, TypeList: true, TypeSet: false, TypeHypergraph: false} {
		if got := labIsChainKind(kind); got != want {
			t.Errorf("labIsChainKind(%q) = %v, want %v", kind, got, want)
		}
	}
}

func TestLabPostprocessKindTimelineDropsOrphan(t *testing.T) {
	rows := []common.Product{entRow("e-a", "Alpha"), entRow("e-b", "Beta"), entRow("e-o", "Orphan"), relRow("r-ab", "Alpha", "Beta")}
	out := labPostprocessKind(Type("timeline"), rows)
	if ids := rowIDs(out); len(ids) != 3 || containsID(out, "e-o") {
		t.Errorf("labPostprocessKind(timeline) = %v, want the orphan entity dropped", ids)
	}
}

func TestLabPostprocessKindListKeepsOrphan(t *testing.T) {
	rows := []common.Product{entRow("e-a", "Alpha"), entRow("e-b", "Beta"), entRow("e-o", "Orphan"), relRow("r-ab", "Alpha", "Beta")}
	out := labPostprocessKind(TypeList, rows)
	if len(out) != len(rows) || !containsID(out, "e-o") {
		t.Errorf("labPostprocessKind(list) = %v, want every row kept", rowIDs(out))
	}
}

// TestLabValidateAndCorrectChainTimelineFanOut is TestValidateAndCorrectChainFanOut
// with the timeline kind: the fan-out relation is corrected away.
func TestLabValidateAndCorrectChainTimelineFanOut(t *testing.T) {
	rows := []common.Product{
		entRow("e-a", "Alpha"), entRow("e-b", "Beta"), entRow("e-g", "Gamma"),
		relRow("r-ab", "Alpha", "Beta"),
		relRow("r-ag", "Alpha", "Gamma"),
	}
	chat := &keepFirstChainChat{}
	deps := common.Deps{Chat: chat, Embed: hashEmbedder{dim: 8}}
	out := validateAndCorrectChain(context.Background(), deps, "llm1", rows, map[string]string{"c1": "Alpha links Beta and Gamma"}, Type("timeline"))
	if !containsID(out, "r-ab") || containsID(out, "r-ag") {
		t.Errorf("timeline chain correction must keep Alpha→Beta and drop Alpha→Gamma: got %v", rowIDs(out))
	}
	if chat.calls != 1 {
		t.Errorf("expected exactly 1 correction call, got %d", chat.calls)
	}
}

func containsID(rows []common.Product, id string) bool {
	for _, row := range rows {
		if row.ID == id {
			return true
		}
	}
	return false
}
