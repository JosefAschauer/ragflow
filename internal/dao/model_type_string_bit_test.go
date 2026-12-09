package dao

import (
	"testing"

	"ragflow/internal/entity"
)

// TestModelTypeStringToBitFollowsTheEntityLayout pins WP17 D2: the legacy
// migration's name-to-bit map gives every name the bit of entity.ModelType, so
// decision is 1<<9 and scoring 1<<10 (the lab layout: vision_retrieval 1<<7
// and vision_rerank 1<<8 keep their bits), never upstream's 128 and 256.
func TestModelTypeStringToBitFollowsTheEntityLayout(t *testing.T) {
	for name, bit := range modelTypeStringToBit {
		if want := int(entity.ModelTypeFromString(name)); want == 0 || bit != want {
			t.Errorf("modelTypeStringToBit[%q] = %d, want entity bit %d", name, bit, want)
		}
	}
	if modelTypeStringToBit["decision"] != 1<<9 || modelTypeStringToBit["scoring"] != 1<<10 {
		t.Errorf("decision %d, scoring %d; want 512 and 1024", modelTypeStringToBit["decision"], modelTypeStringToBit["scoring"])
	}
}
