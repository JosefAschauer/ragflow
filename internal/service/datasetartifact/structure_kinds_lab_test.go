package datasetartifact

import "testing"

func TestLabResolveDatasetStructureKindTimeline(t *testing.T) {
	for in, want := range map[string]string{"timeline": "timeline", "Timeline": "timeline", "bogus": ""} {
		if got := resolveDatasetStructureKind(in); got != want {
			t.Errorf("resolveDatasetStructureKind(%q) = %q, want %q", in, got, want)
		}
	}
}
