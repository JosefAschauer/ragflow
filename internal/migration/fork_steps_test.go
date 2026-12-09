package migration

import (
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
