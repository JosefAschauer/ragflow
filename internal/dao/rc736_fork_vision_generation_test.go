package dao

import (
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// RC-736 U2: the vision generation reads that the image routes and the fork
// purge share.

func generationDB(t *testing.T) *gorm.DB {
	t.Helper()
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	sqlDB.SetMaxOpenConns(1)
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.Document{}, &entity.Task{}); err != nil {
		t.Fatal(err)
	}
	return db
}

func seedGenerationDataset(t *testing.T, db *gorm.DB, id string, generation int32) {
	t.Helper()
	if err := db.Create(&entity.Knowledgebase{ID: id, TenantID: "t1", Name: id, EmbdID: "e", VisionGeneration: generation,
		Status: ptr(string(entity.StatusValid))}).Error; err != nil {
		t.Fatal(err)
	}
}

func seedGenerationDoc(t *testing.T, db *gorm.DB, id, kbID, status string) {
	t.Helper()
	if err := db.Create(&entity.Document{ID: id, KbID: kbID, ParserConfig: entity.JSONMap{}, Status: ptr(status)}).Error; err != nil {
		t.Fatal(err)
	}
}

func seedGenerationTask(t *testing.T, db *gorm.DB, id, docID, taskType string, generation int32) {
	t.Helper()
	if err := db.Create(&entity.Task{ID: id, DocID: docID, TaskType: taskType, VisionGeneration: generation}).Error; err != nil {
		t.Fatal(err)
	}
}

func ptr(s string) *string { return &s }

// I10: the moved dataset generation read: a dataset without its knowledgebase
// row is an error, not generation 0.
func TestRC736I10_MissingKnowledgebaseRowIsAnError(t *testing.T) {
	db := generationDB(t)
	seedGenerationDataset(t, db, "kb1", 4)
	if got, err := DatasetVisionGeneration(t.Context(), db, "kb1"); err != nil || got != 4 {
		t.Fatalf("DatasetVisionGeneration(kb1) = %d, %v; want 4", got, err)
	}
	got, err := DatasetVisionGeneration(t.Context(), db, "kb-missing")
	if err == nil || !strings.Contains(err.Error(), "no knowledgebase row") {
		t.Fatalf("DatasetVisionGeneration(kb-missing) = %d, %v; want the missing-row error", got, err)
	}
}

// I11p, I11k, I11d: the legacy route's generation set is the current
// generation and every generation that a ledger or enrichment row of one of the
// dataset's documents names; a purge task's, another dataset's and none of the
// document status filter.
func seedLegacyGenerations(t *testing.T) *gorm.DB {
	t.Helper()
	db := generationDB(t)
	seedGenerationDataset(t, db, "kb1", 1)
	seedGenerationDataset(t, db, "kb2", 1)
	seedGenerationDoc(t, db, "doc-on", "kb1", string(entity.StatusValid))
	seedGenerationDoc(t, db, "doc-off", "kb1", "0")
	seedGenerationDoc(t, db, "doc-other", "kb2", string(entity.StatusValid))
	return db
}

func TestRC736I11p_PurgeTaskGenerationIsNotRead(t *testing.T) {
	db := seedLegacyGenerations(t)
	seedGenerationTask(t, db, "ledger", "doc-on", "", 3)
	seedGenerationTask(t, db, "enrich", "doc-on", common.TaskTypeArtifactEnrichment, 4)
	seedGenerationTask(t, db, "purge", "doc-on", "purge", 7)
	got, err := DatasetVisionGenerations(t.Context(), db, "kb1", 1)
	if want := []int64{1, 3, 4}; err != nil || !reflect.DeepEqual(got, want) {
		t.Fatalf("DatasetVisionGenerations = %v, %v; want %v", got, err, want)
	}
}

func TestRC736I11k_AnotherDatasetsGenerationIsNotRead(t *testing.T) {
	db := seedLegacyGenerations(t)
	seedGenerationTask(t, db, "ledger", "doc-on", "", 3)
	seedGenerationTask(t, db, "other", "doc-other", "", 5)
	got, err := DatasetVisionGenerations(t.Context(), db, "kb1", 1)
	if want := []int64{1, 3}; err != nil || !reflect.DeepEqual(got, want) {
		t.Fatalf("DatasetVisionGenerations = %v, %v; want %v", got, err, want)
	}
}

func TestRC736I11d_DisabledDocumentsGenerationIsRead(t *testing.T) {
	db := seedLegacyGenerations(t)
	seedGenerationTask(t, db, "off", "doc-off", "", 2)
	got, err := DatasetVisionGenerations(t.Context(), db, "kb1", 1)
	if want := []int64{1, 2}; err != nil || !reflect.DeepEqual(got, want) {
		t.Fatalf("DatasetVisionGenerations = %v, %v; want %v", got, err, want)
	}
}
