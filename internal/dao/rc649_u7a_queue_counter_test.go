package dao

import (
	"context"
	"fmt"
	"testing"

	"ragflow/internal/entity"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// U7a (RC-649 design B1): the position counter migration. The cells run the
// same SQL as the lab (one dialect-neutral correlated subquery) on sqlite.
// Placement choice: P9a-c and P9e call migrateQueueCounter and
// requireQueueCounter directly, because MigrateForkSteps also needs the tables
// of the other steps; P9d goes through ForkStepsReady with the tables its
// other checks read, and P9m (MySQL) goes through MigrateForkSteps.

func newQueueCounterDB(t *testing.T) *gorm.DB {
	t.Helper()
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	pool, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	// One connection: a second connection to :memory: is another, empty database.
	pool.SetMaxOpenConns(1)
	t.Cleanup(func() { pool.Close() })
	if err := db.AutoMigrate(&entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{}); err != nil {
		t.Fatal(err)
	}
	return db
}

func dropCounterColumn(t *testing.T, db *gorm.DB) {
	t.Helper()
	if err := db.Migrator().DropColumn(&entity.KnowledgeCompileDataset{}, "last_queue_position"); err != nil {
		t.Fatal(err)
	}
}

func seedCounterRow(t *testing.T, db *gorm.DB, dataset string, counter *int64) {
	t.Helper()
	if err := db.Exec("INSERT INTO knowledge_compile_docs (dataset_id, error_msg, progress_msg) VALUES (?, '', '')", dataset).Error; err != nil {
		t.Fatal(err)
	}
	if counter != nil {
		if err := db.Exec("UPDATE knowledge_compile_docs SET last_queue_position = ? WHERE dataset_id = ?", *counter, dataset).Error; err != nil {
			t.Fatal(err)
		}
	}
}

func seedBacklogPositions(t *testing.T, db *gorm.DB, dataset string, positions ...int64) {
	t.Helper()
	for _, p := range positions {
		if err := db.Exec("INSERT INTO knowledge_compile_docs_backlog (dataset_id, doc_id, queue_position, event_type) VALUES (?, ?, ?, 'doc_completed')",
			dataset, fmt.Sprintf("doc-%d", p), p).Error; err != nil {
			t.Fatal(err)
		}
	}
}

func i64(v int64) *int64 { return &v }

func readCounters(t *testing.T, db *gorm.DB) map[string]int64 {
	t.Helper()
	var rows []struct {
		DatasetID         string
		LastQueuePosition int64
	}
	if err := db.Table("knowledge_compile_docs").Select("dataset_id, last_queue_position").Scan(&rows).Error; err != nil {
		t.Fatal(err)
	}
	out := map[string]int64{}
	for _, r := range rows {
		out[r.DatasetID] = r.LastQueuePosition
	}
	return out
}

func assertCounters(t *testing.T, db *gorm.DB, when string, want map[string]int64) {
	t.Helper()
	got := readCounters(t, db)
	for k, w := range want {
		if g, ok := got[k]; !ok || g != w {
			t.Errorf("%s: counter of %s = %d (present %v), want %d; all %v", when, k, g, ok, w, got)
		}
	}
}

// P9a: a table without the column gets it, and the counters equal each
// dataset's largest backlog position.
func TestRC649U7aP9a_ColumnAddedAndBackfilled(t *testing.T) {
	db := newQueueCounterDB(t)
	dropCounterColumn(t, db)
	seedCounterRow(t, db, "ds1", nil)
	seedCounterRow(t, db, "ds2", nil)
	seedBacklogPositions(t, db, "ds1", 1, 2, 4)
	seedBacklogPositions(t, db, "ds2", 3, 9)
	if err := requireQueueCounter(context.Background(), db); err == nil || err.Error() != errQueueCounterMissing.Error() {
		t.Fatalf("requireQueueCounter before the step = %v, want errQueueCounterMissing", err)
	}
	if err := migrateQueueCounter(context.Background(), db); err != nil {
		t.Fatal(err)
	}
	assertCounters(t, db, "after the step", map[string]int64{"ds1": 4, "ds2": 9})
}

// P9b: the column present at 0 over a backlog (AutoMigrate went first, or an
// earlier backfill stopped half way) is backfilled on every run.
func TestRC649U7aP9b_BackfillRunsWithTheColumnPresent(t *testing.T) {
	db := newQueueCounterDB(t)
	seedCounterRow(t, db, "ds1", nil)
	seedCounterRow(t, db, "ds2", nil)
	seedBacklogPositions(t, db, "ds1", 2, 4)
	seedBacklogPositions(t, db, "ds2", 9)
	for run := 1; run <= 2; run++ {
		if err := migrateQueueCounter(context.Background(), db); err != nil {
			t.Fatal(err)
		}
		assertCounters(t, db, fmt.Sprintf("run %d", run), map[string]int64{"ds1": 4, "ds2": 9})
	}
}

// P9c: negative counters and negative backlog positions end at 0, with the
// backlog present and with it absent; the start check refuses them first.
func TestRC649U7aP9c_NegativeValuesClampToZero(t *testing.T) {
	ctx := context.Background()
	db := newQueueCounterDB(t)
	seedCounterRow(t, db, "ds3", i64(0))
	seedBacklogPositions(t, db, "ds3", -3, -1)
	seedCounterRow(t, db, "ds4", i64(-2))
	seedCounterRow(t, db, "ds6", i64(-5))
	seedBacklogPositions(t, db, "ds6", -1)
	if err := requireQueueCounter(ctx, db); err != errQueueCounterBehind {
		t.Fatalf("requireQueueCounter over negative counters = %v, want errQueueCounterBehind", err)
	}
	if err := migrateQueueCounter(ctx, db); err != nil {
		t.Fatal(err)
	}
	assertCounters(t, db, "after the step", map[string]int64{"ds3": 0, "ds4": 0, "ds6": 0})
	if err := requireQueueCounter(ctx, db); err != nil {
		t.Fatalf("requireQueueCounter after the step = %v", err)
	}

	// ds7: no backlog table at all.
	if err := db.Migrator().DropTable(&entity.KnowledgeCompileBacklog{}); err != nil {
		t.Fatal(err)
	}
	seedCounterRow(t, db, "ds7", i64(-3))
	if err := requireQueueCounter(ctx, db); err != errQueueCounterBehind {
		t.Fatalf("requireQueueCounter over a negative counter without a backlog table = %v, want errQueueCounterBehind", err)
	}
	if err := migrateQueueCounter(ctx, db); err != nil {
		t.Fatal(err)
	}
	assertCounters(t, db, "without a backlog table", map[string]int64{"ds7": 0})
	if err := requireQueueCounter(ctx, db); err != nil {
		t.Fatalf("requireQueueCounter after the step without a backlog table = %v", err)
	}
}

// prepareForkStepsReadyDB gives db the tables the other ForkStepsReady checks
// read, so that only the queue counter decides.
func prepareForkStepsReadyDB(t *testing.T, db *gorm.DB) {
	t.Helper()
	if err := db.AutoMigrate(&entity.SystemSettings{}, &entity.Knowledgebase{}, &entity.Task{}); err != nil {
		t.Fatal(err)
	}
	if err := markForkSettingsBackfilled(context.Background(), db); err != nil {
		t.Fatal(err)
	}
	if err := requireForkSettingsBackfill(context.Background(), db); err != nil {
		t.Fatalf("fixture: %v", err)
	}
	if err := requireVisionGeneration(context.Background(), db); err != nil {
		t.Fatalf("fixture: %v", err)
	}
	if err := requireClaimAttempts(context.Background(), db); err != nil {
		t.Fatalf("fixture: %v", err)
	}
}

// P9d: a missing column and a counter behind the backlog both leave the lab
// steps pending ((false, nil), not an error) until the step has run.
func TestRC649U7aP9d_ForkStepsReadyWaitsForTheCounter(t *testing.T) {
	ctx := context.Background()
	ready := func(db *gorm.DB, when string, want bool) {
		t.Helper()
		got, err := ForkStepsReady(ctx, db)
		if err != nil || got != want {
			t.Fatalf("%s: ForkStepsReady = %v, %v; want %v, nil", when, got, err, want)
		}
	}

	db := newQueueCounterDB(t)
	prepareForkStepsReadyDB(t, db)
	seedCounterRow(t, db, "ds1", nil)
	seedBacklogPositions(t, db, "ds1", 1, 4)
	dropCounterColumn(t, db)
	ready(db, "column absent", false)
	if err := migrateQueueCounter(ctx, db); err != nil {
		t.Fatal(err)
	}
	ready(db, "after the step (column was absent)", true)

	db = newQueueCounterDB(t)
	prepareForkStepsReadyDB(t, db)
	seedCounterRow(t, db, "ds1", nil)
	seedBacklogPositions(t, db, "ds1", 1, 4)
	ready(db, "counter 0 under a backlog max of 4", false)
	if err := migrateQueueCounter(ctx, db); err != nil {
		t.Fatal(err)
	}
	ready(db, "after the step (counter behind)", true)
}

// P9e: a counter above the backlog maximum (a claim removed the rows) is never
// lowered.
func TestRC649U7aP9e_CounterAboveTheBacklogStays(t *testing.T) {
	ctx := context.Background()
	db := newQueueCounterDB(t)
	seedCounterRow(t, db, "ds5", i64(12))
	seedBacklogPositions(t, db, "ds5", 3, 7)
	if err := requireQueueCounter(ctx, db); err != nil {
		t.Fatalf("requireQueueCounter over a counter above the backlog = %v", err)
	}
	if err := migrateQueueCounter(ctx, db); err != nil {
		t.Fatal(err)
	}
	assertCounters(t, db, "after the step", map[string]int64{"ds5": 12})
}
