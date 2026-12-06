package dao

import (
	"context"
	"reflect"
	"strings"
	"testing"
	"time"

	"ragflow/internal/entity"

	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

// statementLog records every statement a session runs (or, in a DryRun
// session, builds).
type statementLog struct {
	logger.Interface
	statements []string
}

func (l *statementLog) Trace(_ context.Context, _ time.Time, query func() (string, int64), _ error) {
	sql, _ := query()
	l.statements = append(l.statements, sql)
}

// logged runs fn on a session of db that records its statements.
func logged(db *gorm.DB, dryRun bool, fn func(db *gorm.DB)) []string {
	log := &statementLog{Interface: logger.Default.LogMode(logger.Silent)}
	fn(db.Session(&gorm.Session{DryRun: dryRun, Logger: log}))
	return log.statements
}

// requireOneJoinedStatement fails unless statements is one SELECT that joins
// knowledgebase and reads its vision_generation.
func requireOneJoinedStatement(t *testing.T, what string, statements []string) {
	t.Helper()
	if len(statements) != 1 {
		t.Fatalf("%s ran %d statements %q; want one", what, len(statements), statements)
	}
	sql := statements[0]
	if !strings.HasPrefix(sql, "SELECT") || !strings.Contains(sql, "INNER JOIN knowledgebase ON knowledgebase.id = fork_dataset_profile.kb_id") ||
		!strings.Contains(sql, "knowledgebase.vision_generation") {
		t.Fatalf("%s statement %q; want one SELECT of knowledgebase.vision_generation over the INNER JOIN", what, sql)
	}
}

// seedVisionGenerationRows creates kb-1 (profile and knowledgebase row, vision
// generation 7, settings generation 4, both JSON columns set) and kb-orphan
// (a profile without a knowledgebase row). db has both tables.
func seedVisionGenerationRows(t *testing.T, db *gorm.DB) *entity.ForkDatasetProfile {
	t.Helper()
	profile := &entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1, SettingsGeneration: 4,
		ParserConfig:   entity.JSONMap{"vision_retrieval_id": "m@i@p", "layout_recognize": "DeepDOC"},
		VisionSettings: entity.JSONMap{"vision_quantization": "int8", "vision_sparse_mode": "off"}}
	rows := []any{profile, &entity.ForkDatasetProfile{KbID: "kb-orphan", Profile: entity.ForkProfileV1, SettingsGeneration: 2},
		&entity.Knowledgebase{ID: "kb-1", TenantID: "t", Name: "n", EmbdID: "e", Permission: "me", CreatedBy: "u", ParserID: "general",
			VisionGeneration: 7}}
	for _, row := range rows {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	return profile
}

// checkGetWithVisionGeneration is P1 on db: the profile Get reads and the
// knowledgebase's vision generation, from one joined SELECT; no profile and a
// profile without a knowledgebase row are nil.
func checkGetWithVisionGeneration(t *testing.T, db *gorm.DB) {
	t.Helper()
	ctx := t.Context()
	profiles := NewForkProfileDAO()
	seedVisionGenerationRows(t, db)
	want, err := profiles.Get(ctx, db, "kb-1")
	if err != nil || want == nil {
		t.Fatalf("Get = %+v, %v", want, err)
	}
	var got *entity.ForkDatasetProfile
	var generation int32
	statements := logged(db, false, func(db *gorm.DB) { got, generation, err = profiles.GetWithVisionGeneration(ctx, db, "kb-1") })
	if err != nil || got == nil || generation != 7 || !reflect.DeepEqual(got, want) {
		t.Fatalf("GetWithVisionGeneration = %+v, %d, %v; want %+v and 7", got, generation, err, want)
	}
	requireOneJoinedStatement(t, "GetWithVisionGeneration", statements)
	requireOneJoinedStatement(t, "GetWithVisionGeneration (DryRun)", logged(db, true, func(db *gorm.DB) {
		_, _, _ = profiles.GetWithVisionGeneration(ctx, db, "kb-1")
	}))
	for _, kb := range []string{"missing", "kb-orphan"} {
		if got, generation, err := profiles.GetWithVisionGeneration(ctx, db, kb); err != nil || got != nil || generation != 0 {
			t.Fatalf("%s: GetWithVisionGeneration = %+v, %d, %v; want nil, 0, nil", kb, got, generation, err)
		}
	}
}

// checkGenerations is P2 on db: both generations from one joined SELECT; no
// profile and a profile without a knowledgebase row are the no-profile error.
func checkGenerations(t *testing.T, db *gorm.DB) {
	t.Helper()
	ctx := t.Context()
	profiles := NewForkProfileDAO()
	seedVisionGenerationRows(t, db)
	var settings int64
	var vision int32
	var err error
	statements := logged(db, false, func(db *gorm.DB) { settings, vision, err = profiles.Generations(ctx, db, "kb-1") })
	if err != nil || settings != 4 || vision != 7 {
		t.Fatalf("Generations = %d, %d, %v; want 4, 7", settings, vision, err)
	}
	requireOneJoinedStatement(t, "Generations", statements)
	requireOneJoinedStatement(t, "Generations (DryRun)", logged(db, true, func(db *gorm.DB) {
		_, _, _ = profiles.Generations(ctx, db, "kb-1")
	}))
	for _, kb := range []string{"missing", "kb-orphan"} {
		if _, _, err := profiles.Generations(ctx, db, kb); err == nil || err.Error() != "dataset "+kb+" has no fork profile" {
			t.Fatalf("%s: Generations err = %v; want the no-profile error", kb, err)
		}
	}
}

// TestForkProfileGetWithVisionGeneration pins P1 (P-RC267 U3) on SQLite.
func TestForkProfileGetWithVisionGeneration(t *testing.T) {
	checkGetWithVisionGeneration(t, setupForkSettingsDB(t))
}

// TestForkProfileGenerations pins P2 (P-RC267 U3) on SQLite.
func TestForkProfileGenerations(t *testing.T) {
	checkGenerations(t, setupForkSettingsDB(t))
}
