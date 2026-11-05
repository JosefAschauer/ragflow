package dao

import (
	"encoding/json"
	"strings"
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/entity"
)

// TestKnowledgebaseStructurePublishedColumn pins the inv-230 column (r36,
// decision O2 option A): AutoMigrate creates knowledgebase.structure_published
// as a nullable column without an index, a new row leaves it NULL, and it
// never appears in the entity's JSON.
func TestKnowledgebaseStructurePublishedColumn(t *testing.T) {
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{TranslateError: true})
	if err != nil {
		t.Fatalf("open sqlite: %v", err)
	}
	if err := db.AutoMigrate(&entity.Knowledgebase{}); err != nil {
		t.Fatalf("migrate knowledgebase: %v", err)
	}
	migrator := db.Migrator()
	if !migrator.HasColumn(&entity.Knowledgebase{}, "structure_published") {
		t.Fatal("knowledgebase.structure_published was not created")
	}
	columns, err := migrator.ColumnTypes(&entity.Knowledgebase{})
	if err != nil {
		t.Fatal(err)
	}
	for _, column := range columns {
		if column.Name() != "structure_published" {
			continue
		}
		if nullable, ok := column.Nullable(); !ok || !nullable {
			t.Fatalf("structure_published nullable = %v (known %v)", nullable, ok)
		}
	}
	indexes, err := migrator.GetIndexes(&entity.Knowledgebase{})
	if err != nil {
		t.Fatal(err)
	}
	for _, index := range indexes {
		for _, column := range index.Columns() {
			if column == "structure_published" {
				t.Fatalf("index %s covers structure_published", index.Name())
			}
		}
	}
	kb := entity.Knowledgebase{ID: "kb-1", TenantID: "t", Name: "n", EmbdID: "e", Permission: "me", CreatedBy: "t", ParserID: "naive"}
	if err := db.Create(&kb).Error; err != nil {
		t.Fatal(err)
	}
	var stored *string
	if err := db.Raw("SELECT structure_published FROM knowledgebase WHERE id = ?", "kb-1").Scan(&stored).Error; err != nil {
		t.Fatal(err)
	}
	if stored != nil {
		t.Fatalf("a new row's structure_published = %q, want NULL", *stored)
	}
	published := `[{"template_id":"t1"}]`
	kb.StructurePublished = &published
	out, err := json.Marshal(kb)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(out), "structure_published") || strings.Contains(string(out), "template_id") {
		t.Fatalf("structure_published leaks into JSON: %s", out)
	}
}
