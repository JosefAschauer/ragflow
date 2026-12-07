package dao

import (
	"context"
	"database/sql"
	"errors"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/dao/locktest"
	"ragflow/internal/entity"

	"gorm.io/driver/mysql"
	"gorm.io/gorm"
)

// The run's vision settings record checks the run's settings generation
// (P-RC267 U9 §4, RC-544; design §8 P23, P24).

var recordAtFirst = map[string]string{"vision_quantization": "int8", "vision_sparse_mode": "off", "vision_sparse_model_id": "",
	"vision_retrieval_id": "m@i@p"}

func setupRecordAtDB(t *testing.T) *gorm.DB {
	t.Helper()
	db := setupTaskTestDB(t)
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	return db
}

// checkRecordAtSameValue seeds kb-1 at settings generation 6 with recorded
// settings and records the same settings again at 6: nil, the record kept.
// MySQL reports 0 affected rows for an unchanged value (P23b).
func checkRecordAtSameValue(t *testing.T, db *gorm.DB) {
	t.Helper()
	ctx := t.Context()
	profiles := NewForkProfileDAO()
	if err := profiles.Create(ctx, db, &entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1, SettingsGeneration: 6}); err != nil {
		t.Fatal(err)
	}
	for i := range 2 {
		if err := profiles.RecordVisionSettingsAt(ctx, db, "kb-1", 6, recordAtFirst); err != nil {
			t.Fatalf("record %d: %v; want nil", i+1, err)
		}
	}
	if got, err := profiles.GetVisionSettings(ctx, db, "kb-1"); err != nil || !reflect.DeepEqual(got, recordAtFirst) {
		t.Fatalf("recorded = %v, %v; want %v", got, err, recordAtFirst)
	}
}

// P23: equal generation → written; stale → ErrSettingsGenerationChanged and
// the row unchanged; no profile → today's text.
func TestRecordVisionSettingsAt(t *testing.T) {
	db := setupRecordAtDB(t)
	ctx := t.Context()
	profiles := NewForkProfileDAO()
	if err := profiles.Create(ctx, db, &entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1, SettingsGeneration: 6}); err != nil {
		t.Fatal(err)
	}
	if err := profiles.RecordVisionSettingsAt(ctx, db, "kb-1", 6, recordAtFirst); err != nil {
		t.Fatal(err)
	}
	if got, _ := profiles.GetVisionSettings(ctx, db, "kb-1"); !reflect.DeepEqual(got, recordAtFirst) {
		t.Fatalf("recorded = %v; want %v", got, recordAtFirst)
	}
	stale := map[string]string{"vision_quantization": "binary", "vision_sparse_mode": "off", "vision_sparse_model_id": "",
		"vision_retrieval_id": "m@i@p"}
	for _, at := range []int64{5, 7} {
		err := profiles.RecordVisionSettingsAt(ctx, db, "kb-1", at, stale)
		if !errors.Is(err, ErrSettingsGenerationChanged) {
			t.Fatalf("record at %d over 6 = %v; want ErrSettingsGenerationChanged", at, err)
		}
		if got, _ := profiles.GetVisionSettings(ctx, db, "kb-1"); !reflect.DeepEqual(got, recordAtFirst) {
			t.Fatalf("record at %d changed the row to %v", at, got)
		}
	}
	if err := profiles.RecordVisionSettingsAt(ctx, db, "missing", 6, recordAtFirst); err == nil ||
		err.Error() != "dataset missing has no fork profile" || errors.Is(err, ErrSettingsGenerationChanged) {
		t.Fatalf("record without a profile = %v; want \"dataset missing has no fork profile\"", err)
	}
}

// The same value recorded twice (the SQLite half of P23b).
func TestRecordVisionSettingsAtSameValue(t *testing.T) {
	checkRecordAtSameValue(t, setupRecordAtDB(t))
}

// P24: the record touches the profile row only, first and locking; on the
// MySQL dialect the read is FOR UPDATE by primary key.
func TestRecordVisionSettingsAtLockOrder(t *testing.T) {
	db := setupRecordAtDB(t)
	if err := NewForkProfileDAO().Create(t.Context(), db, &entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1, SettingsGeneration: 6}); err != nil {
		t.Fatal(err)
	}
	rec := locktest.Record(t, db)
	if err := NewForkProfileDAO().RecordVisionSettingsAt(t.Context(), db, "kb-1", 6, recordAtFirst); err != nil {
		t.Fatal(err)
	}
	rec.AssertFirstTouches(t, []string{"fork_dataset_profile"})
	rec.AssertSequence(t, "fork_dataset_profile")

	// The record is its own transaction: a pool that begins one without a
	// server lets the dry run reach the statements.
	dry, err := gorm.Open(mysql.New(mysql.Config{Conn: dryPool{}, SkipInitializeWithVersion: true}),
		&gorm.Config{DryRun: true, DisableAutomaticPing: true})
	if err != nil {
		t.Fatal(err)
	}
	var statements []string
	if err := dry.Callback().Query().After("gorm:query").Register("test:sql", func(tx *gorm.DB) {
		statements = append(statements, tx.Statement.SQL.String())
	}); err != nil {
		t.Fatal(err)
	}
	_ = NewForkProfileDAO().RecordVisionSettingsAt(t.Context(), dry, "kb-1", 6, recordAtFirst)
	want := "SELECT `settings_generation` FROM `fork_dataset_profile` WHERE kb_id = ? LIMIT ? FOR UPDATE"
	if len(statements) == 0 || statements[0] != want {
		t.Fatalf("statements\n%s\nwant first\n%s", strings.Join(statements, "\n"), want)
	}
}

// dryPool is a connection pool for a DryRun session: it begins a transaction
// (itself) and is never asked to run a statement.
type dryPool struct{}

func (dryPool) PrepareContext(context.Context, string) (*sql.Stmt, error) {
	return nil, errors.New("dry run")
}
func (dryPool) ExecContext(context.Context, string, ...any) (sql.Result, error) {
	return nil, errors.New("dry run")
}
func (dryPool) QueryContext(context.Context, string, ...any) (*sql.Rows, error) {
	return nil, errors.New("dry run")
}
func (dryPool) QueryRowContext(context.Context, string, ...any) *sql.Row { return nil }
func (p dryPool) BeginTx(context.Context, *sql.TxOptions) (gorm.ConnPool, error) {
	return p, nil
}
func (dryPool) Commit() error   { return nil }
func (dryPool) Rollback() error { return nil }
