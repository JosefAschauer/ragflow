package visioncanonical

import (
	"encoding/json"
	"os"
	"slices"
	"testing"
)

// TestEnrichResourceWireGolden pins this package's half of the enrichment
// resource wire (vision_sidecar/testdata/enrich_resource_wire.json, read by
// test_canonical_enrich.ResourceWireGoldenTests too): stats.vlm's exact key
// set, and every resource code passes the boundary grammar as a code.
func TestEnrichResourceWireGolden(t *testing.T) {
	raw, err := os.ReadFile("../../vision_sidecar/testdata/enrich_resource_wire.json")
	if err != nil {
		t.Fatal(err)
	}
	var golden struct {
		VLMStatKeys []string `json:"vlm_stat_keys"`
		Codes       []string `json:"codes"`
	}
	if err := json.Unmarshal(raw, &golden); err != nil {
		t.Fatal(err)
	}
	if !slices.Equal(golden.VLMStatKeys, enrichVLMStatKeys) {
		t.Fatalf("stats.vlm keys %v; golden %v", enrichVLMStatKeys, golden.VLMStatKeys)
	}
	for _, code := range golden.Codes {
		if got := lastLine([]byte("noise\ncanonical: " + code + "\n")); got != code {
			t.Errorf("code %q read as %q", code, got)
		}
	}
}
