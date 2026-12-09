//go:build integration

package dao

import (
	"fmt"
	"strings"
	"testing"

	"ragflow/internal/entity"
)

// MySQL pins of migrateVisionGeneration (P-RC267 U1, PLAN §4): for each
// table and each degraded shape, the helper and a second run leave
// `vision_generation` int NOT NULL DEFAULT '0' and a NULL row reads 0. They
// run through docker/go-lab-mysql-it.sh.

const visionGenerationConverged = "`vision_generation` int NOT NULL DEFAULT '0'"

var visionGenerationShapes = []struct {
	name    string
	degrade []string
}{
	{"absent", []string{"ALTER TABLE %s DROP COLUMN vision_generation"}},
	{"nullable holding a NULL", []string{
		"ALTER TABLE %s MODIFY COLUMN vision_generation INT NULL DEFAULT NULL",
		"UPDATE %s SET vision_generation = NULL"}},
	{"wrong default", []string{"ALTER TABLE %s MODIFY COLUMN vision_generation INT NOT NULL DEFAULT 5"}},
	{"no default", []string{"ALTER TABLE %s MODIFY COLUMN vision_generation INT NOT NULL"}},
}

// visionGenerationFixture creates both tables from the entities with one row
// each, then degrades table's column with the shape's statements.
func visionGenerationFixture(m layoutMySQL, table string, degrade []string) {
	m.t.Helper()
	if err := m.plain.AutoMigrate(&entity.Knowledgebase{}, &entity.Task{}); err != nil {
		m.t.Fatal(err)
	}
	m.exec("INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES ('kb-1', 't', 'n', 'e', 'me', 'u', 'general')")
	m.exec("INSERT INTO task (id, doc_id) VALUES ('task-1', 'doc-1')")
	for _, statement := range degrade {
		m.exec(fmt.Sprintf(statement, table))
	}
}

// visionGenerationDDL returns the column's line of SHOW CREATE TABLE.
func visionGenerationDDL(m layoutMySQL, table string) string {
	m.t.Helper()
	var name, ddl string
	if err := m.plain.Raw("SHOW CREATE TABLE "+table).Row().Scan(&name, &ddl); err != nil {
		m.t.Fatal(err)
	}
	for _, line := range strings.Split(ddl, "\n") {
		if strings.Contains(line, "`vision_generation`") {
			return strings.TrimSuffix(strings.TrimSpace(line), ",")
		}
	}
	return "<absent>"
}

// wantVisionGenerationConverged checks both tables' DDL and that no row of
// either holds anything but 0.
func wantVisionGenerationConverged(m layoutMySQL, when string) {
	m.t.Helper()
	for _, table := range []string{"knowledgebase", "task"} {
		if got := visionGenerationDDL(m, table); got != visionGenerationConverged {
			m.t.Fatalf("%s: %s column = %s, want %s", when, table, got, visionGenerationConverged)
		}
		var values []*int64
		if err := m.plain.Table(table).Pluck("vision_generation", &values).Error; err != nil {
			m.t.Fatal(err)
		}
		if len(values) != 1 || values[0] == nil || *values[0] != 0 {
			m.t.Fatalf("%s: %s.vision_generation = %v, want one row reading 0", when, table, values)
		}
	}
}

// TestMigrateVisionGenerationConvergesOnMySQL runs the helper alone (no
// AutoMigrate before it, which would repair the absent and default shapes
// itself) on every table × shape, twice.
func TestMigrateVisionGenerationConvergesOnMySQL(t *testing.T) {
	for _, table := range []string{"knowledgebase", "task"} {
		for _, shape := range visionGenerationShapes {
			t.Run(table+"/"+shape.name, func(t *testing.T) {
				m := openLayoutMySQL(t, "rc267_vg_it")
				visionGenerationFixture(m, table, shape.degrade)
				db := m.migrateHandle(2)
				ran, err := migrateVisionGeneration(t.Context(), db)
				if err != nil {
					t.Fatal(err)
				}
				if len(ran) == 0 || !strings.Contains(ran[0], " "+table+" ") {
					t.Fatalf("first run ran %q, want statements on %s", ran, table)
				}
				wantVisionGenerationConverged(m, "after the first run")
				if ran, err := migrateVisionGeneration(t.Context(), db); err != nil || len(ran) != 0 {
					t.Fatalf("second run ran %q, %v; want nothing", ran, err)
				}
				wantVisionGenerationConverged(m, "after the second run")
			})
		}
	}
}

// TestMigrateSchemaConvergesNullableVisionGenerationOnMySQL runs the dao
// half of the real --migrate work on a NULL-able column holding a NULL: the
// first run as migration.Migrate runs a database without a version (the
// baseline, then the lab hook's steps), the second as it runs a versioned one
// (the hook's steps only). AutoMigrate's MODIFY fails there with Error 1138,
// which autoMigrateSafely swallows, so only migrateVisionGeneration converges
// it.
func TestMigrateSchemaConvergesNullableVisionGenerationOnMySQL(t *testing.T) {
	for _, table := range []string{"knowledgebase", "task"} {
		t.Run(table, func(t *testing.T) {
			m := openLayoutMySQL(t, "rc267_vg_schema_it")
			m.upstreamShaped(true)
			visionGenerationFixture(m, table, visionGenerationShapes[1].degrade)
			db := m.migrateHandle(2)
			for run := 1; run <= 2; run++ {
				step := func() error { return MigrateForkSteps(t.Context(), db) }
				if run == 1 {
					step = func() error { return migrateFreshDatabase(t.Context(), db) }
				}
				if err := layoutCall(step); err != nil {
					t.Fatalf("migrate %d: %v", run, err)
				}
				wantVisionGenerationConverged(m, fmt.Sprintf("after migrate %d", run))
			}
			if ran, err := migrateVisionGeneration(t.Context(), db); err != nil || len(ran) != 0 {
				t.Fatalf("helper after two migrates ran %q, %v; want nothing", ran, err)
			}
			if err := requireVisionGeneration(t.Context(), db); err != nil {
				t.Fatalf("server start after --migrate: %v", err)
			}
		})
	}
}
