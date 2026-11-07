package dao

import (
	"fmt"
	"testing"
)

// TestAutoMigrateModelsHoldsTheForkTablesAndUpstreams pins the one model list
// the migrate mode converges: the lab's fork tables (rebase invariant L18) and
// the tables upstream added since rc3 (SkillSpace, #21921).
func TestAutoMigrateModelsHoldsTheForkTablesAndUpstreams(t *testing.T) {
	have := map[string]bool{}
	for _, m := range autoMigrateModels() {
		have[fmt.Sprintf("%T", m)] = true
	}
	for _, want := range []string{"*entity.ForkDatasetProfile", "*entity.ForkDocumentConfig", "*entity.ForkObjectInventory",
		"*entity.ForkEnrichmentDecision", "*entity.SkillSpace", "*entity.KnowledgeCompileBacklog", "*entity.Document"} {
		if !have[want] {
			t.Errorf("autoMigrateModels lacks %s", want)
		}
	}
}
