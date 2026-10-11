package dao

import (
	"database/sql"
	"errors"
	"maps"
	"testing"

	"ragflow/internal/entity"
)

// TestForkSettingsGenerationSchemaGate pins Gate F F-f's schema rule: a
// server mode refuses a fork_dataset_profile without settings_generation by
// name even when the backfill marker is there; --migrate adds the column
// (twice is a no-op) with 0 for an existing profile, and the server starts.
func TestForkSettingsGenerationSchemaGate(t *testing.T) {
	db := setupTaskTestDB(t)
	ctx := t.Context()
	if err := db.AutoMigrate(&entity.SystemSettings{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("CREATE TABLE fork_dataset_profile (kb_id varchar(32) PRIMARY KEY, profile varchar(32) NOT NULL, parser_config longtext, vision_settings longtext, create_time integer, create_date datetime, update_time integer, update_date datetime)").Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("INSERT INTO fork_dataset_profile (kb_id, profile) VALUES ('kb-old', ?)", entity.ForkProfileV1).Error; err != nil {
		t.Fatal(err)
	}
	if err := markForkSettingsBackfilled(ctx, db); err != nil {
		t.Fatal(err)
	}
	if err := requireForkSettingsBackfill(ctx, db); !errors.Is(err, errForkSettingsGenerationMissing) {
		t.Fatalf("start without the column: err = %v, want errForkSettingsGenerationMissing", err)
	}
	for i := 0; i < 2; i++ {
		if err := migrateForkSettingsGeneration(ctx, db); err != nil {
			t.Fatalf("migrate %d: %v", i, err)
		}
	}
	if err := requireForkSettingsBackfill(ctx, db); err != nil {
		t.Fatalf("start after --migrate: %v", err)
	}
	if g, err := NewForkProfileDAO().SettingsGeneration(ctx, db, "kb-old"); err != nil || g != 0 {
		t.Fatalf("existing profile generation = %d, %v; want 0", g, err)
	}
}

// TestForkProfileVisionState pins the settings route's record and generation
// writes: a record and generation round-trip, a nil record clears the column
// (the dataset then has no vision collection), and a dataset without a
// profile is an error on read.
func TestForkProfileVisionState(t *testing.T) {
	db := setupForkSettingsDB(t)
	ctx := t.Context()
	profiles := NewForkProfileDAO()
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	record := map[string]string{"vision_quantization": "int8", "vision_sparse_mode": "off", "vision_sparse_model_id": "", "vision_retrieval_id": "m@i@p"}
	if err := profiles.WriteVisionState(ctx, db, "kb-1", VisionState{Record: record, Generation: 2}); err != nil {
		t.Fatal(err)
	}
	state, err := profiles.ReadVisionState(ctx, db, "kb-1")
	if err != nil || state.Generation != 2 || !maps.Equal(state.Record, record) {
		t.Fatalf("state = %+v, %v", state, err)
	}
	if err := profiles.WriteVisionState(ctx, db, "kb-1", VisionState{Generation: 3}); err != nil {
		t.Fatal(err)
	}
	var texts []sql.NullString
	if err := db.Table("fork_dataset_profile").Where("kb_id = ?", "kb-1").Pluck("vision_settings", &texts).Error; err != nil || len(texts) != 1 || texts[0].Valid {
		t.Fatalf("cleared record column = %v, %v; want NULL", texts, err)
	}
	if state, err := profiles.ReadVisionState(ctx, db, "kb-1"); err != nil || state.Record != nil || state.Generation != 3 {
		t.Fatalf("state after clearing = %+v, %v", state, err)
	}
	if _, err := profiles.ReadVisionState(ctx, db, "kb-none"); err == nil {
		t.Fatal("a dataset without a profile read a state")
	}
}
