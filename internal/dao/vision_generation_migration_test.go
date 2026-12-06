package dao

import (
	"database/sql"
	"errors"
	"slices"
	"strings"
	"testing"

	"ragflow/internal/entity"
)

// TestServerStartRefusesWithoutVisionGeneration pins the start gate: a
// database without vision_generation on either table refuses by the table's
// name, and one with both columns starts.
func TestServerStartRefusesWithoutVisionGeneration(t *testing.T) {
	for _, missing := range []string{"knowledgebase", "task"} {
		t.Run(missing, func(t *testing.T) {
			db := setupTaskTestDB(t)
			if err := db.AutoMigrate(&entity.Knowledgebase{}); err != nil {
				t.Fatal(err)
			}
			if err := requireVisionGeneration(t.Context(), db); err != nil {
				t.Fatalf("both columns present: %v", err)
			}
			if err := db.Exec("ALTER TABLE " + missing + " DROP COLUMN vision_generation").Error; err != nil {
				t.Fatal(err)
			}
			err := requireVisionGeneration(t.Context(), db)
			if !errors.Is(err, errVisionGenerationMissing) || !strings.HasPrefix(err.Error(), missing+" has no vision_generation column") ||
				!strings.Contains(err.Error(), "ragflow_server --migrate") {
				t.Fatalf("start without %s.vision_generation: err = %v", missing, err)
			}
		})
	}
}

// TestMigrateAddsVisionGeneration pins --migrate on a database without the
// columns: it adds both, an existing row reads 0, a second run issues no
// statement, and the server then starts.
func TestMigrateAddsVisionGeneration(t *testing.T) {
	db := setupTaskTestDB(t)
	ctx := t.Context()
	if err := db.AutoMigrate(&entity.Knowledgebase{}); err != nil {
		t.Fatal(err)
	}
	for _, table := range []string{"knowledgebase", "task"} {
		if err := db.Exec("ALTER TABLE " + table + " DROP COLUMN vision_generation").Error; err != nil {
			t.Fatal(err)
		}
	}
	if err := db.Exec("INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES ('kb-old', 't', 'n', 'e', 'me', 'u', 'general')").Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("INSERT INTO task (id, doc_id) VALUES ('task-old', 'doc')").Error; err != nil {
		t.Fatal(err)
	}
	ran, err := migrateVisionGeneration(ctx, db)
	if err != nil {
		t.Fatal(err)
	}
	if want := []string{
		"ALTER TABLE knowledgebase ADD COLUMN vision_generation INTEGER NOT NULL DEFAULT 0",
		"ALTER TABLE task ADD COLUMN vision_generation INTEGER NOT NULL DEFAULT 0",
	}; !slices.Equal(ran, want) {
		t.Fatalf("first migrate ran %q, want %q", ran, want)
	}
	if ran, err := migrateVisionGeneration(ctx, db); err != nil || len(ran) != 0 {
		t.Fatalf("second migrate ran %q, %v; want nothing", ran, err)
	}
	if err := requireVisionGeneration(ctx, db); err != nil {
		t.Fatalf("start after --migrate: %v", err)
	}
	var kb entity.Knowledgebase
	if err := db.Take(&kb, "id = ?", "kb-old").Error; err != nil || kb.VisionGeneration != 0 {
		t.Fatalf("existing dataset vision_generation = %d, %v; want 0", kb.VisionGeneration, err)
	}
	var task entity.Task
	if err := db.Take(&task, "id = ?", "task-old").Error; err != nil || task.VisionGeneration != 0 {
		t.Fatalf("existing task vision_generation = %d, %v; want 0", task.VisionGeneration, err)
	}
}

// TestIntColumnNotNullDefaultZeroStatements pins the DDL per reported shape
// and dialect (prod int_column_not_null_default_zero_statements).
func TestIntColumnNotNullDefaultZeroStatements(t *testing.T) {
	zero := sql.NullString{String: "0", Valid: true}
	cases := []struct {
		name  string
		shape *intColumnShape
		mysql bool
		want  []string
	}{
		{"missing", nil, true, []string{"ALTER TABLE t ADD COLUMN c INTEGER NOT NULL DEFAULT 0"}},
		{"converged mysql", &intColumnShape{Default: zero}, true, nil},
		{"nullable mysql", &intColumnShape{Nullable: true}, true, []string{
			"UPDATE t SET c = 0 WHERE c IS NULL", "ALTER TABLE t MODIFY COLUMN c INT NOT NULL DEFAULT 0"}},
		{"nullable default 0 postgres", &intColumnShape{Nullable: true, Default: zero}, false, []string{
			"UPDATE t SET c = 0 WHERE c IS NULL", "ALTER TABLE t ALTER COLUMN c SET NOT NULL"}},
		{"nullable no default postgres", &intColumnShape{Nullable: true}, false, []string{
			"UPDATE t SET c = 0 WHERE c IS NULL", "ALTER TABLE t ALTER COLUMN c SET NOT NULL", "ALTER TABLE t ALTER COLUMN c SET DEFAULT 0"}},
		{"wrong default", &intColumnShape{Default: sql.NullString{String: "5", Valid: true}}, true, []string{
			"ALTER TABLE t ALTER COLUMN c SET DEFAULT 0"}},
		{"no default", &intColumnShape{}, true, []string{"ALTER TABLE t ALTER COLUMN c SET DEFAULT 0"}},
		{"postgres cast default", &intColumnShape{Default: sql.NullString{String: "'0'::integer", Valid: true}}, false, nil},
		{"postgres parenthesised default", &intColumnShape{Default: sql.NullString{String: "(0)", Valid: true}}, false, nil},
		{"default 10", &intColumnShape{Default: sql.NullString{String: "10", Valid: true}}, false, []string{
			"ALTER TABLE t ALTER COLUMN c SET DEFAULT 0"}},
	}
	for _, c := range cases {
		if got := intColumnNotNullDefaultZeroStatements("t", "c", c.shape, c.mysql); !slices.Equal(got, c.want) {
			t.Errorf("%s: %q, want %q", c.name, got, c.want)
		}
	}
}
