package forkindex

import (
	"context"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

func sqlFixture(t *testing.T) *gorm.DB {
	t.Helper()
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{Logger: logger.Default.LogMode(logger.Silent)})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.SystemSettings{}, &entity.Task{}); err != nil {
		t.Fatal(err)
	}
	return db
}

func TestSQLStateStoreMatchesForkSemantics(t *testing.T) {
	db := sqlFixture(t)
	store := SQLStateStore{DB: db, DAO: dao.NewSystemSettingsDAO()}
	ctx := context.Background()
	row := StateRow{Name: StatePrefix + "ragflow_t", Value: `{"phase":"creating"}`, Source: stateSource, DataType: stateDataType}
	if err := store.Insert(ctx, row); err != nil {
		t.Fatal(err)
	}
	if err := store.Insert(ctx, row); err == nil {
		t.Fatal("duplicate insert must fail")
	}
	row.Value = `{"phase":"complete"}`
	if err := store.Update(ctx, row); err != nil {
		t.Fatal(err)
	}
	var stored entity.SystemSettings
	if err := db.First(&stored, "name = ?", row.Name).Error; err != nil || stored.Value != row.Value || stored.UpdateTime == nil {
		t.Fatalf("stored = %+v, %v; want updated value with update_time", stored, err)
	}
	if err := store.Update(ctx, StateRow{Name: StatePrefix + "missing", Value: "{}"}); err != nil {
		t.Fatal(err)
	}
	if rows, _ := store.Get(ctx, StatePrefix+"missing"); len(rows) != 0 {
		t.Fatal("update of a missing row must not insert")
	}
}

func TestSQLTaskCheckpointRestoresNull(t *testing.T) {
	db := sqlFixture(t)
	if err := db.Create(&entity.Task{ID: "task1", DocID: "doc1"}).Error; err != nil {
		t.Fatal(err)
	}
	cp := SQLTaskCheckpoint{DB: db, DAO: dao.NewTaskDAO()}
	ctx := context.Background()
	ids := "a b"
	for i := 0; i < 2; i++ { // an unchanged value is not "missing"
		if err := cp.SetChunkIDs(ctx, "task1", &ids); err != nil {
			t.Fatal(err)
		}
	}
	if got, _ := cp.ChunkIDs(ctx, "task1"); got == nil || *got != ids {
		t.Fatalf("chunk_ids = %v", got)
	}
	if err := cp.SetChunkIDs(ctx, "task1", nil); err != nil {
		t.Fatal(err)
	}
	if got, _ := cp.ChunkIDs(ctx, "task1"); got != nil {
		t.Fatalf("chunk_ids = %q, want NULL", *got)
	}
	if err := cp.SetChunkIDs(ctx, "missing", &ids); err == nil {
		t.Fatal("missing task must fail")
	}
}

// TestSQLDecisionStoreKeepsTheForksShape pins the decisions table the gateway's
// W9 route writes: abstain and split keep null ids, merge its list; a Put
// overwrites the field (the fork's hset); fields are scoped by dataset and
// document.
func TestSQLDecisionStoreKeepsTheForksShape(t *testing.T) {
	db := sqlFixture(t)
	if err := db.AutoMigrate(&entity.ForkEnrichmentDecision{}); err != nil {
		t.Fatal(err)
	}
	store := SQLDecisionStore{DB: db}
	ctx := context.Background()
	if _, found, err := store.Get(ctx, "kb1", "doc1", "0123456789abcdef"); err != nil || found {
		t.Fatalf("miss = %v, %v; want not found", found, err)
	}
	if err := store.Put(ctx, "kb1", "doc1", "0123456789abcdef", Decision{Decision: "abstain", Model: "vlm"}); err != nil {
		t.Fatal(err)
	}
	got, found, err := store.Get(ctx, "kb1", "doc1", "0123456789abcdef")
	if err != nil || !found || got.Decision != "abstain" || got.IDs != nil || got.Model != "vlm" {
		t.Fatalf("abstain = %+v, %v, %v; want null ids", got, found, err)
	}
	if err := store.Put(ctx, "kb1", "doc1", "0123456789abcdef", Decision{Decision: "merge", IDs: []string{"a", "b"}, Model: "vlm2"}); err != nil {
		t.Fatal(err)
	}
	got, found, err = store.Get(ctx, "kb1", "doc1", "0123456789abcdef")
	if err != nil || !found || got.Decision != "merge" || len(got.IDs) != 2 || got.IDs[1] != "b" || got.Model != "vlm2" {
		t.Fatalf("overwritten = %+v, %v, %v; want merge [a b] by vlm2", got, found, err)
	}
	if _, found, err := store.Get(ctx, "kb1", "doc2", "0123456789abcdef"); err != nil || found {
		t.Fatalf("another document's field = %v, %v; want not found", found, err)
	}
	var rows int64
	db.Model(&entity.ForkEnrichmentDecision{}).Count(&rows)
	if rows != 1 {
		t.Fatalf("rows = %d; want one row per field", rows)
	}
}
