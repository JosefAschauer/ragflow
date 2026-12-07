//go:build integration

package dataset

import (
	"context"
	"errors"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"

	"go.uber.org/zap/zapcore"
)

// TestForkPagerankWriteBackKeepsAConcurrentSaveOnMySQL is d9 (P-RC267 U8 A8)
// on MySQL: save A (0 → 5) commits; its store call fails; meanwhile save B
// commits 7 on another connection; A's compare-and-set write-back
// (UPDATE knowledgebase SET pagerank = 0 WHERE id = ? AND pagerank = 5)
// affects no row, logs a WARN and leaves 7; A answers the PageRank text. The
// lab DSN has no clientFoundRows, so zero affected rows is the lost race
// here. It runs on the MySQL server of FORKQUERY_TEST_MYSQL_DSN
// (mysqltest.Open), never the lab's database.
func TestForkPagerankWriteBackKeepsAConcurrentSaveOnMySQL(t *testing.T) {
	db := mysqltest.Open(t, "rc267_u8_d9", "")
	if err := db.AutoMigrate(serviceTestModels()...); err != nil {
		t.Fatal(err)
	}
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, "kb-f", "tenant-1", "Fork")
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-f").Updates(map[string]any{"parser_id": "general", "pagerank": 0}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-f", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", fullForkConfig(t, nil), "kb-f").Error; err != nil {
		t.Fatal(err)
	}
	svc := testDatasetUpdateService(t)
	engine := &forkPagerankEngine{}
	svc.docEngine = engine
	forkmodetest.On(t)
	logs := observeLogs(t)
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	engine.answer = func(ctx context.Context) error {
		conn, err := sqlDB.Conn(context.WithoutCancel(ctx))
		if err != nil {
			return err
		}
		defer conn.Close()
		if _, err := conn.ExecContext(context.WithoutCancel(ctx), "UPDATE knowledgebase SET pagerank = 7 WHERE id = ?", "kb-f"); err != nil {
			return err
		}
		return errors.New("store unavailable")
	}
	_, err = pagerankPut(t, t.Context(), svc, 5)
	refusedWith(t, err, common.CodeDataError, pagerankText(5, "store unavailable"))
	if got := rowPagerank(t, db); got != 7 {
		t.Fatalf("row pagerank %d; want the concurrent save's 7", got)
	}
	if w := logs.FilterLevelExact(zapcore.WarnLevel).FilterMessageSnippet("PageRank changed before the write-back").All(); len(w) != 1 {
		t.Fatalf("WARN logs %v; want one for the lost compare-and-set", logs.All())
	}
	// The control: without a concurrent save the same failure writes 0 back.
	engine.answer = func(context.Context) error { return errors.New("store unavailable") }
	setPagerank(t, db, 0)
	_, err = pagerankPut(t, t.Context(), svc, 5)
	refusedWith(t, err, common.CodeDataError, pagerankText(5, "store unavailable"))
	if got := rowPagerank(t, db); got != 0 {
		t.Fatalf("control: row pagerank %d; want the old 0 written back", got)
	}
}
