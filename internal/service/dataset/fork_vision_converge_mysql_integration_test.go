//go:build integration

package dataset

import (
	"context"
	"strings"
	"testing"

	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/forksettings"
)

// TestForkVisionConvergeReadsTheRowOnEveryPassOnMySQL is b17's worker half
// on MySQL (P-RC267 U8 §3 b17; lead ruling, step 7): between pass 1 and
// pass 2 a save commits a new mode and vision generation in its own
// transaction on another connection; pass 2's row read (one statement on
// dao.DB, never a transaction) reads the new row, names the new
// generation's collection and converges on the new mode. It runs on the
// MySQL server of FORKQUERY_TEST_MYSQL_DSN (mysqltest.Open), never the
// lab's database.
func TestForkVisionConvergeReadsTheRowOnEveryPassOnMySQL(t *testing.T) {
	db := mysqltest.Open(t, "rc267_u8_b17", "")
	if err := db.AutoMigrate(serviceTestModels()...); err != nil {
		t.Fatal(err)
	}
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, "kb-f", "tenant-1", "Fork")
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-f", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", convergeInt8, "kb-f").Error; err != nil {
		t.Fatal(err)
	}
	observeLogs(t)
	drainForkVisionConverges(t)
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	committed := false
	store := &scriptedConvergeStore{
		read: func(context.Context, int) (string, bool, error) {
			if !committed {
				return "none", true, nil
			}
			return "binary", true, nil
		},
		write: func(ctx context.Context) error {
			if committed {
				return nil
			}
			committed = true
			conn, err := sqlDB.Conn(ctx)
			if err != nil {
				return err
			}
			defer conn.Close()
			tx, err := conn.BeginTx(ctx, nil)
			if err != nil {
				return err
			}
			if _, err := tx.ExecContext(ctx, "UPDATE knowledgebase SET vision_generation = 1 WHERE id = ?", "kb-f"); err != nil {
				_ = tx.Rollback()
				return err
			}
			if _, err := tx.ExecContext(ctx, "UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?",
				`{"enable_vision_rag":true,"vision_quantization":"binary"}`, "kb-f"); err != nil {
				_ = tx.Rollback()
				return err
			}
			return tx.Commit()
		},
	}
	got := finished(t, submitForkVisionConverge(t.Context(), store, "kb-f"))
	if got != (forksettings.ConvergeOutcome{State: "CONVERGED", Mode: "binary", Read: "binary", Reason: "collection matches the row"}) {
		t.Fatalf("outcome %+v", got)
	}
	want := []string{"read ragflow_tenant-1_kb-f_vision", "write ragflow_tenant-1_kb-f_vision int8", "read ragflow_tenant-1_kb-f_g1_vision"}
	if j := store.journal(); strings.Join(j, "|") != strings.Join(want, "|") {
		t.Fatalf("store calls %q, want %q", j, want)
	}
}
