package migration

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"sort"
	"strings"
	"testing"

	"gorm.io/gorm"

	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
)

// TestSecondMigrateAppliesAPendingLabStep pins G1-a: the lab's migrate hook is
// versionless, so on a database that is already at the application's version
// a pending lab step still makes NeedsMigration answer "needed", and the next
// Migrate applies it without replaying the baseline or a numbered step. The
// pending step here is the fork settings backfill (its marker removed).
func TestSecondMigrateAppliesAPendingLabStep(t *testing.T) {
	ctx := t.Context()
	db := openMigrationTestDB(t)
	if err := Migrate(ctx, db); err != nil {
		t.Fatal(err)
	}
	var before int64
	if err := db.Model(&entity.DatabaseVersion{}).Count(&before).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Where("name = ?", "fork_settings.backfill").Delete(&entity.SystemSettings{}).Error; err != nil {
		t.Fatal(err)
	}
	if needed, err := NeedsMigration(ctx, db, false); err != nil || !needed {
		t.Fatalf("versioned database with a pending lab step needs migration = %v, err = %v; want needed", needed, err)
	}
	if err := Migrate(ctx, db); err != nil {
		t.Fatal(err)
	}
	if needed, err := NeedsMigration(ctx, db, false); err != nil || needed {
		t.Fatalf("after the second Migrate needs migration = %v, err = %v; want the lab step applied", needed, err)
	}
	var markers, after int64
	if err := db.Model(&entity.SystemSettings{}).Where("name = ?", "fork_settings.backfill").Count(&markers).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Model(&entity.DatabaseVersion{}).Count(&after).Error; err != nil {
		t.Fatal(err)
	}
	if markers != 1 || after != before {
		t.Fatalf("backfill markers %d, version rows %d -> %d; want the marker back and no version row added", markers, before, after)
	}
}

// TestPendingLabStepNeedsMigration pins the start gate of each lab step on a
// versioned database (Q-C5): one pending step makes NeedsMigration answer
// "needed", so every server mode refuses until --migrate, and the next Migrate
// clears it. The backfill marker is TestSecondMigrateAppliesAPendingLabStep.
func TestPendingLabStepNeedsMigration(t *testing.T) {
	legacyVerdict := `{"generation":"g","settings_generation":0,"expected_version":"7","vlm_model":"","vision_for_doc":false,"published":true,"cause":"exhausted"}`
	for _, c := range []struct {
		name    string
		pending func(*gorm.DB) error
	}{
		{"a legacy enrichment verdict", func(db *gorm.DB) error {
			return db.Create(&entity.Task{ID: "legacy-row", DocID: "doc", TaskType: forkrun.EnrichmentTaskType, Progress: -1, ChunkIDs: &legacyVerdict}).Error
		}},
		{"knowledgebase without vision_generation", func(db *gorm.DB) error {
			return db.Exec("ALTER TABLE knowledgebase DROP COLUMN vision_generation").Error
		}},
		{"fork_dataset_profile without settings_generation", func(db *gorm.DB) error {
			return db.Exec("ALTER TABLE fork_dataset_profile DROP COLUMN settings_generation").Error
		}},
	} {
		t.Run(c.name, func(t *testing.T) {
			ctx := t.Context()
			db := openMigrationTestDB(t)
			if err := Migrate(ctx, db); err != nil {
				t.Fatal(err)
			}
			if err := c.pending(db); err != nil {
				t.Fatal(err)
			}
			if needed, err := NeedsMigration(ctx, db, false); err != nil || !needed {
				t.Fatalf("%s: needs migration = %v, err = %v; want needed", c.name, needed, err)
			}
			if err := Migrate(ctx, db); err != nil {
				t.Fatal(err)
			}
			if needed, err := NeedsMigration(ctx, db, false); err != nil || needed {
				t.Fatalf("%s after Migrate: needs migration = %v, err = %v; want the step applied", c.name, needed, err)
			}
		})
	}
}

// TestSecondMigrateReseedsAgentTemplates pins RC-579's fork seed step: on a
// versioned database every Migrate re-seeds canvas_template from
// internal/agent/templates, so a deleted row comes back, an edited row gets its
// file value again, and the table holds exactly the catalogue templates (the
// files whose "dsl" is an object).
func TestSecondMigrateReseedsAgentTemplates(t *testing.T) {
	ctx := t.Context()
	db := openMigrationTestDB(t)
	if err := Migrate(ctx, db); err != nil {
		t.Fatal(err)
	}

	dir := filepath.Join("..", "agent", "templates")
	entries, err := os.ReadDir(dir)
	if err != nil {
		t.Fatal(err)
	}
	wantTitles := map[string]string{}
	for _, entry := range entries {
		if entry.IsDir() || !strings.HasSuffix(entry.Name(), ".json") {
			continue
		}
		raw, err := os.ReadFile(filepath.Join(dir, entry.Name()))
		if err != nil {
			t.Fatal(err)
		}
		decoder := json.NewDecoder(bytes.NewReader(raw))
		decoder.UseNumber()
		var payload map[string]any
		if err := decoder.Decode(&payload); err != nil {
			t.Fatalf("%s: %v", entry.Name(), err)
		}
		if _, ok := payload["dsl"].(map[string]any); !ok {
			continue
		}
		title, err := json.Marshal(payload["title"])
		if err != nil {
			t.Fatal(err)
		}
		wantTitles[fmt.Sprint(payload["id"])] = string(title)
	}
	if len(wantTitles) < 2 {
		t.Fatalf("found %d catalogue templates in %s; the pin needs two", len(wantTitles), dir)
	}
	ids := make([]string, 0, len(wantTitles))
	for id := range wantTitles {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	deleted, edited := ids[0], ids[1]

	if res := db.Where("id = ?", deleted).Delete(&entity.CanvasTemplate{}); res.Error != nil || res.RowsAffected != 1 {
		t.Fatalf("delete template %s: rows %d, err %v; want the first Migrate's row", deleted, res.RowsAffected, res.Error)
	}
	if res := db.Model(&entity.CanvasTemplate{}).Where("id = ?", edited).
		Update("title", entity.JSONMap{"en": "edited by hand"}); res.Error != nil || res.RowsAffected != 1 {
		t.Fatalf("edit template %s: rows %d, err %v; want the first Migrate's row", edited, res.RowsAffected, res.Error)
	}
	if err := Migrate(ctx, db); err != nil {
		t.Fatal(err)
	}

	var rows []entity.CanvasTemplate
	if err := db.Find(&rows).Error; err != nil {
		t.Fatal(err)
	}
	got := make([]string, 0, len(rows))
	for _, row := range rows {
		got = append(got, row.ID)
		if row.ID == edited {
			title, err := json.Marshal(row.Title)
			if err != nil {
				t.Fatal(err)
			}
			if string(title) != wantTitles[edited] {
				t.Errorf("template %s title = %s after the second Migrate; want the file value %s", edited, title, wantTitles[edited])
			}
		}
	}
	sort.Strings(got)
	if !slices.Equal(got, ids) {
		t.Fatalf("canvas_template ids after the second Migrate = %q; want the catalogue ids %q", got, ids)
	}
}
