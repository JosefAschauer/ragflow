package common

import "testing"

func TestLabTimelineKindToVariant(t *testing.T) {
	for _, kind := range []string{"timeline", " Timeline "} {
		got, err := KindToVariant(kind)
		if err != nil || got != VariantStructure {
			t.Errorf("KindToVariant(%q) = %q, %v; want %q", kind, got, err, VariantStructure)
		}
	}
}

func TestLabTimelineKindToTaskType(t *testing.T) {
	got, err := KindToTaskType("timeline")
	if err != nil || got != "Timeline" {
		t.Errorf("KindToTaskType(timeline) = %q, %v; want Timeline", got, err)
	}
}
