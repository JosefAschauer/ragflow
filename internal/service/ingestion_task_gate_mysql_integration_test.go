//go:build integration

package service

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// The DONE gate on MySQL (P-RC267 U9 design §8 P12, §9): the waits and the
// lock order SQLite cannot show. It runs on the server of
// FORKQUERY_TEST_MYSQL_DSN (never the lab's database), in
// FORKQUERY_TEST_MYSQL_DB or its own database (mysqltest.Open).

const gateKB = "0123456789abcdef0123456789abcdef"

// gatePause marks the context of the gate run the pause callback holds.
type gatePause struct{}

func gateMySQL(t *testing.T) *gorm.DB {
	t.Helper()
	db := mysqltest.Open(t, "u9_gate_it", "")
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.Document{}, &entity.IngestionTask{}); err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	if err := db.Create(&entity.Knowledgebase{ID: gateKB, TenantID: "tenant-1", Name: "gate", ParserID: "general",
		CreatedBy: "tenant-1", Permission: "me", EmbdID: "e", VisionGeneration: 4}).Error; err != nil {
		t.Fatal(err)
	}
	for _, id := range []string{"task-1", "task-2"} {
		if err := db.Create(&entity.IngestionTask{ID: id, UserID: "tenant-1", DocumentID: "doc-" + id, DatasetID: gateKB,
			Status: common.RUNNING}).Error; err != nil {
			t.Fatal(err)
		}
	}
	return db
}

func gateStatus(t *testing.T, db *gorm.DB, taskID string) string {
	t.Helper()
	var statuses []string
	if err := db.Model(&entity.IngestionTask{}).Where("id = ?", taskID).Pluck("status", &statuses).Error; err != nil || len(statuses) != 1 {
		t.Fatalf("status of %s: %v %v", taskID, statuses, err)
	}
	return statuses[0]
}

// gateResult is one gate call's two results: the persisted status and the error.
type gateResult struct {
	status string
	err    error
}

// runGate runs the gate in a goroutine; the channel yields its result. The
// test's cleanup waits for the goroutine (bounded) before gateMySQL's restores
// dao.DB, so a gate a failed test left waiting never outlives its database.
func runGate(t *testing.T, ctx context.Context, taskID string, stamp int32) <-chan gateResult {
	t.Helper()
	done := make(chan gateResult, 1)
	finished := make(chan struct{})
	go func() {
		defer close(finished)
		status, _, err := NewIngestionTaskService().MarkCompletedIfGeneration(ctx, taskID, stamp, nil)
		done <- gateResult{status: status, err: err}
	}()
	t.Cleanup(func() {
		select {
		case <-finished:
		case <-time.After(60 * time.Second):
			t.Errorf("the gate of %s did not return within 60 s of the test's end", taskID)
		}
	})
	return done
}

// awaitGate waits for the gate's result, at most within.
func awaitGate(t *testing.T, done <-chan gateResult, within time.Duration) (gateResult, bool) {
	t.Helper()
	select {
	case result := <-done:
		return result, true
	case <-time.After(within):
		return gateResult{}, false
	}
}

// closed returns a channel closed when done yields, keeping the value.
func closedOn(done <-chan gateResult) (<-chan struct{}, <-chan gateResult) {
	signal := make(chan struct{})
	value := make(chan gateResult, 1)
	go func() {
		result := <-done
		value <- result
		close(signal)
	}()
	return signal, value
}

// P12(a): a route-shaped transaction holds the knowledgebase row X; the gate
// (holding its task row X) waits for it; the route bumps the generation and
// commits; the gate then reads the new generation and refuses. Nothing written.
func TestGateWaitsForARouteAndSeesItsBumpOnMySQL(t *testing.T) {
	db := gateMySQL(t)
	route := db.Begin()
	defer route.Rollback()
	var ids []string
	if err := route.Model(&entity.Knowledgebase{}).Clauses(clause.Locking{Strength: "UPDATE"}).Where("id = ?", gateKB).
		Pluck("id", &ids).Error; err != nil || len(ids) != 1 {
		t.Fatalf("route lock: %v %v", ids, err)
	}
	signal, value := closedOn(runGate(t, context.Background(), "task-1", 4))
	waiting := mysqltest.AwaitLockWait(t, db, signal)
	if err := route.Model(&entity.Knowledgebase{}).Where("id = ?", gateKB).
		UpdateColumn("vision_generation", gorm.Expr("vision_generation + 1")).Error; err != nil {
		t.Fatal(err)
	}
	if err := route.Commit().Error; err != nil {
		t.Fatal(err)
	}
	gate, ok := awaitGate(t, value, 30*time.Second)
	if !ok {
		t.Fatal("the gate did not return after the route committed")
	}
	if !waiting {
		t.Fatalf("the gate never waited on the route's lock (gate = %q, %v)", gate.status, gate.err)
	}
	if !errors.Is(gate.err, ErrVisionGenerationChanged) || gate.status != "" {
		t.Fatalf("gate = %q, %v; want \"\" and ErrVisionGenerationChanged after the route's bump", gate.status, gate.err)
	}
	if got := gateStatus(t, db, "task-1"); got != common.RUNNING {
		t.Fatalf("task status %s; want RUNNING (nothing written)", got)
	}
}

// P12(b): a transaction in the user-delete order holds the task row X and
// then takes the knowledgebase row X while the gate waits for the task row:
// no cycle, no 1213; the gate completes after the commit.
func TestGateQueuesBehindTheTaskRowWithoutADeadlockOnMySQL(t *testing.T) {
	db := gateMySQL(t)
	deleter := db.Begin()
	defer deleter.Rollback()
	var task entity.IngestionTask
	if err := deleter.Clauses(clause.Locking{Strength: "UPDATE"}).Where("id = ?", "task-1").Take(&task).Error; err != nil {
		t.Fatal(err)
	}
	signal, value := closedOn(runGate(t, context.Background(), "task-1", 4))
	waiting := mysqltest.AwaitLockWait(t, db, signal)
	var ids []string
	if err := deleter.Model(&entity.Knowledgebase{}).Clauses(clause.Locking{Strength: "UPDATE"}).Where("id = ?", gateKB).
		Pluck("id", &ids).Error; err != nil || len(ids) != 1 {
		t.Fatalf("the user-delete-order transaction's knowledgebase lock: %v %v (a deadlock victim?)", ids, err)
	}
	if err := deleter.Commit().Error; err != nil {
		t.Fatal(err)
	}
	gate, ok := awaitGate(t, value, 30*time.Second)
	if !ok {
		t.Fatal("the gate did not return after the task row was released")
	}
	if !waiting || gate.err != nil || gate.status != common.COMPLETED {
		t.Fatalf("waited = %v, gate = %q, %v; want the gate queued on the task row and then COMPLETED, nil", waiting, gate.status, gate.err)
	}
	if got := gateStatus(t, db, "task-1"); got != common.COMPLETED {
		t.Fatalf("task status %s; want COMPLETED", got)
	}
}

// P12(c): gate 1 is held open right after its knowledgebase read; gate 2, on
// another task of the same dataset, takes its own FOR SHARE and commits
// meanwhile. A FOR UPDATE read would make gate 2 wait for gate 1. The pause is
// this test's GORM callback on the knowledgebase table and gate 1's context.
func TestGatesOfOneDatasetShareTheKnowledgebaseRowOnMySQL(t *testing.T) {
	db := gateMySQL(t)
	held, release := make(chan struct{}), make(chan struct{})
	var heldOnce, releaseOnce sync.Once
	releaseGate := func() { releaseOnce.Do(func() { close(release) }) }
	defer releaseGate()
	name := "it:gate-pause-after-kb-read"
	if err := db.Callback().Query().After("gorm:query").Register(name, func(tx *gorm.DB) {
		if tx.Statement.Table != "knowledgebase" || tx.Statement.Context.Value(gatePause{}) == nil {
			return
		}
		heldOnce.Do(func() {
			close(held)
			select {
			case <-release:
			case <-time.After(45 * time.Second):
			}
		})
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Query().Remove(name) })

	first := runGate(t, context.WithValue(context.Background(), gatePause{}, true), "task-1", 4)
	select {
	case <-held:
	case <-time.After(30 * time.Second):
		t.Fatal("gate 1 never reached its knowledgebase read")
	}
	second, secondDone := awaitGate(t, runGate(t, context.Background(), "task-2", 4), 10*time.Second)
	secondStatus := gateStatus(t, db, "task-2")
	releaseGate()
	firstGate, firstDone := awaitGate(t, first, 30*time.Second)
	if !secondDone {
		t.Fatal("gate 2 did not complete while gate 1 held its knowledgebase lock; want a shared lock")
	}
	if second.err != nil || second.status != common.COMPLETED || secondStatus != common.COMPLETED {
		t.Fatalf("gate 2 = %q, %v, status %s while gate 1 was held; want COMPLETED, nil, COMPLETED", second.status, second.err, secondStatus)
	}
	if !firstDone || firstGate.err != nil || firstGate.status != common.COMPLETED || gateStatus(t, db, "task-1") != common.COMPLETED {
		t.Fatalf("gate 1 = %q, %v (returned %v); want COMPLETED, nil and COMPLETED", firstGate.status, firstGate.err, firstDone)
	}
}

// §9 binding: the EXPLAIN of the gate's two locking reads on the migrated
// database, for an existing and an absent row, logged for the implementation
// record; both are const reads on PRIMARY.
func TestGateReadsExplainOnMySQL(t *testing.T) {
	db := gateMySQL(t)
	for _, c := range []struct{ sql, id string }{
		{"SELECT * FROM `ingestion_task` WHERE id = ? LIMIT ? FOR UPDATE", "task-1"},
		{"SELECT * FROM `ingestion_task` WHERE id = ? LIMIT ? FOR UPDATE", "task-absent"},
		{"SELECT `vision_generation` FROM `knowledgebase` WHERE id = ? LIMIT ? FOR SHARE", gateKB},
		{"SELECT `vision_generation` FROM `knowledgebase` WHERE id = ? LIMIT ? FOR SHARE", "fedcba9876543210fedcba9876543210"},
	} {
		row := explainRow(t, db, c.sql, c.id, 1)
		t.Logf("EXPLAIN %s [%s]: %s", c.sql, c.id, row)
		if strings.HasSuffix(c.id, "absent") || strings.HasPrefix(c.id, "fedcba") {
			continue
		}
		if !strings.Contains(row, "type=const") || !strings.Contains(row, "key=PRIMARY") {
			t.Fatalf("EXPLAIN %s: %s; want a const read on PRIMARY", c.sql, row)
		}
	}
}

// explainRow runs EXPLAIN of sql and returns its one row as "column=value".
func explainRow(t *testing.T, db *gorm.DB, sql string, args ...any) string {
	t.Helper()
	rows, err := db.Raw("EXPLAIN "+sql, args...).Rows()
	if err != nil {
		t.Fatal(err)
	}
	defer rows.Close()
	columns, _ := rows.Columns()
	var out []string
	for rows.Next() {
		values := make([]any, len(columns))
		pointers := make([]any, len(columns))
		for i := range values {
			pointers[i] = &values[i]
		}
		if err := rows.Scan(pointers...); err != nil {
			t.Fatal(err)
		}
		for i, column := range columns {
			value := values[i]
			if b, ok := value.([]byte); ok {
				value = string(b)
			}
			out = append(out, fmt.Sprintf("%s=%v", column, value))
		}
	}
	return strings.Join(out, " ")
}
