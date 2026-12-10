package knowledge_compile

import (
	"reflect"
	"testing"

	kccommon "ragflow/internal/ingestion/component/knowledge_compiler/common"
)

func TestLabNormalizeTaskTypeTimeline(t *testing.T) {
	for _, in := range []string{"timeline", "TIMELINE"} {
		if got := normalizeTaskType(in); got != "Timeline" {
			t.Errorf("normalizeTaskType(%q) = %q, want Timeline", in, got)
		}
	}
}

func TestLabAllDatasetTaskTypesOrder(t *testing.T) {
	want := []string{"Wiki", "Tree", "Graph", "Mindmap", "Timeline", "PageIndex"}
	if !reflect.DeepEqual(allDatasetTaskTypes, want) {
		t.Errorf("allDatasetTaskTypes = %v, want %v", allDatasetTaskTypes, want)
	}
}

func TestLabStructureTaskTypesOrder(t *testing.T) {
	want := []string{"Graph", "Timeline", "PageIndex"}
	if !reflect.DeepEqual(structureTaskTypes, want) {
		t.Errorf("structureTaskTypes = %v, want %v", structureTaskTypes, want)
	}
}

func TestLabKwdToVariantTimeline(t *testing.T) {
	got, err := KwdToVariant("timeline")
	if err != nil || got != kccommon.VariantStructure {
		t.Errorf("KwdToVariant(timeline) = %q, %v; want structure", got, err)
	}
}
