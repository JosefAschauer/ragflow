package knowledge_compile

import (
	"testing"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"

	"ragflow/internal/entity"
)

// seedKnowledgebases migrates the knowledgebase table and inserts a row per id.
// The scheduler creates a scheduling row only for a dataset whose knowledgebase
// row exists (RC-787), so a fixture that publishes to a dataset seeds it first.
func seedKnowledgebases(t *testing.T, db *gorm.DB, ids ...string) {
	t.Helper()
	if err := db.AutoMigrate(&entity.Knowledgebase{}); err != nil {
		t.Fatalf("migrate the knowledgebase table: %v", err)
	}
	for _, id := range ids {
		kb := entity.Knowledgebase{ID: id, TenantID: "tenant", Name: id, EmbdID: "embd", CreatedBy: "tenant"}
		if err := db.Clauses(clause.OnConflict{DoNothing: true}).Create(&kb).Error; err != nil {
			t.Fatalf("seed knowledgebase %s: %v", id, err)
		}
	}
}
