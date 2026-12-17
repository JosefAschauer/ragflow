//go:build integration

package knowledge_compile

import (
	"slices"
	"testing"
	"time"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"

	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
)

// U2 pins on real MySQL (rc649_fix_design_20261211.md §2.2: O4, O9, O10), on
// the throwaway database of docker/go-lab-mysql-it.sh through mysqltest.Open.
//
// Deviation from §2.2 (O9): the design holds the worker with a delay overlay.
// Here a second transaction holds the dataset row FOR UPDATE, the worker's wait
// on that row lock is read from performance_schema.data_lock_waits, and the
// holder appends the newer event and commits. That hits the same window
// (candidate read done, row lock not yet taken) deterministically, on base
// (inside reclaimOne) and on the fixed code (between findClaimableID and
// claimRow), without an overlay.

func openOrderMySQL(t *testing.T) *gorm.DB {
	t.Helper()
	db := mysqltest.Open(t, "rc649_order_it", "")
	if err := db.AutoMigrate(&entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{}, &entity.KnowledgeCompileInflight{}); err != nil {
		t.Fatal(err)
	}
	seedKnowledgebases(t, db, orderKB)
	return db
}

func backlogRows(t *testing.T, db *gorm.DB) []entity.KnowledgeCompileEntry {
	t.Helper()
	var rows []entity.KnowledgeCompileEntry
	if err := db.Table((entity.KnowledgeCompileBacklog{}).TableName()).Where("dataset_id = ?", orderKB).
		Order("queue_position ASC").Find(&rows).Error; err != nil {
		t.Fatal(err)
	}
	return rows
}

// O4: O3's shape on MySQL, then folds that drive positions to zero and below;
// ORDER BY queue_position keeps publish order and a new publish is last.
func TestRC649O4FoldPositionsBelowZeroOnMySQL(t *testing.T) {
	db := openOrderMySQL(t)
	s := newScheduler(db, nil, "worker", time.Minute)
	s.claimBatchSize = 3
	seedExpiredLease(t, db)
	seedQueue(t, db, &entity.KnowledgeCompileInflight{}, map[int64]string{5: del1, 9: "d2/doc_completed", 10: del1})
	seedQueue(t, db, &entity.KnowledgeCompileBacklog{}, map[int64]string{1: "b1/doc_completed", 2: "b2/doc_completed"})
	want := []string{del1, "d2/doc_completed", del1, "b1/doc_completed", "b2/doc_completed"}
	publish := func(doc string) {
		t.Helper()
		if err := s.Publish(t.Context(), "tenant", orderKB, doc, "doc_completed", []string{"wiki"}, nil); err != nil {
			t.Fatal(err)
		}
		want = append(want, doc+"/doc_completed")
	}
	claim := func(wantBatch []string) ClaimResult {
		t.Helper()
		cr, ok, err := s.Claim(t.Context(), orderKB)
		if err != nil || !ok || !slices.Equal(pairs(cr.Entries), wantBatch) {
			t.Fatalf("Claim = %v (ok %v, err %v), want %v", pairs(cr.Entries), ok, err, wantBatch)
		}
		return cr
	}
	cancel := func(cr ClaimResult) {
		t.Helper()
		if err := s.CancelInflight(t.Context(), orderKB, cr.Token); err != nil {
			t.Fatalf("CancelInflight: %v", err)
		}
	}
	first := claim(want[:3])
	publish("n1")
	cancel(first)
	s.claimBatchSize = defaultClaimBatch
	second := claim(want)
	publish("n2")
	cancel(second)
	publish("n3")
	rows := backlogRows(t, db)
	got := make([]string, len(rows))
	for i, r := range rows {
		got[i] = r.DocID + "/" + r.EventType
	}
	if !slices.Equal(got, want) {
		t.Errorf("backlog ORDER BY queue_position = %v, want %v", got, want)
	}
	for i := 1; i < len(rows); i++ {
		if rows[i].QueuePosition <= rows[i-1].QueuePosition {
			t.Errorf("positions are not strictly increasing at %d: %+v", i, rows)
		}
	}
	if len(rows) == 0 || rows[0].QueuePosition >= 0 || rows[len(rows)-1].DocID != "n3" {
		t.Errorf("fixture: positions %+v; want the fold below zero and n3 last", rows)
	}
}

// orderRowWaitQuery counts lock waits for an exclusive lock on the PRIMARY
// record of the dataset's scheduling row.
const orderRowWaitQuery = `SELECT COUNT(*) FROM performance_schema.data_lock_waits w
	JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID = w.REQUESTING_ENGINE_LOCK_ID
	WHERE l.OBJECT_SCHEMA = DATABASE() AND l.OBJECT_NAME = 'knowledge_compile_docs' AND l.INDEX_NAME = 'PRIMARY'
	AND l.LOCK_MODE LIKE 'X%' AND l.LOCK_DATA = ?`

// O9: the worker has read its candidate and waits for the row lock while
// (d1, doc_completed) commits; the claimed batch is the leftover delete first.
func TestRC649O9PublishDuringTheClaimWindowOnMySQL(t *testing.T) {
	db := openOrderMySQL(t)
	s := newScheduler(db, nil, "worker", time.Minute)
	if err := s.Publish(t.Context(), "tenant", orderKB, "d1", string(EventTypeDeleted), []string{"wiki"}, nil); err != nil {
		t.Fatal(err)
	}
	if _, ok, err := s.Claim(t.Context(), orderKB); err != nil || !ok {
		t.Fatalf("fixture: Claim ok %v err %v", ok, err)
	}
	if err := db.Model(&entity.KnowledgeCompileDataset{}).Where("dataset_id = ?", orderKB).
		Update("claim_expires_at", time.Now().Add(-time.Minute)).Error; err != nil {
		t.Fatal(err)
	}
	holder := db.Begin()
	t.Cleanup(func() { holder.Rollback() })
	var row entity.KnowledgeCompileDataset
	if err := holder.Clauses(clause.Locking{Strength: "UPDATE"}).Where("dataset_id = ?", orderKB).First(&row).Error; err != nil {
		t.Fatal(err)
	}
	type outcome struct {
		cr  ClaimResult
		ok  bool
		err error
	}
	done := make(chan outcome, 1)
	go func() {
		cr, ok, err := s.TryClaim(t.Context())
		done <- outcome{cr, ok, err}
	}()
	deadline := time.After(20 * time.Second)
	for waiting := false; !waiting; {
		var waits int64
		if err := db.Raw(orderRowWaitQuery, "'"+orderKB+"'").Scan(&waits).Error; err != nil {
			t.Fatal(err)
		}
		waiting = waits > 0
		select {
		case o := <-done:
			t.Fatalf("fixture: TryClaim returned before waiting for the row lock: %+v", o)
		case <-deadline:
			t.Fatal("fixture: the worker never waited for the dataset row lock")
		case <-time.After(20 * time.Millisecond):
		}
	}
	if err := appendLocked(holder, &row, []BacklogEntry{{DocID: "d1", EventType: string(EventTypeCompleted), Variants: []string{"wiki"}}}, false); err != nil {
		t.Fatal(err)
	}
	if err := holder.Commit().Error; err != nil {
		t.Fatal(err)
	}
	var o outcome
	select {
	case o = <-done:
	case <-time.After(20 * time.Second):
		t.Fatal("TryClaim did not return after the holder committed")
	}
	if want := []string{del1, comp1}; o.err != nil || !o.ok || !slices.Equal(pairs(o.cr.Entries), want) {
		t.Errorf("TryClaim = %v (ok %v, err %v), want %v", pairs(o.cr.Entries), o.ok, o.err, want)
	}
}

// O10: dataset A holds only an expired leftover while dataset B always has
// backlog; A is claimed within a bounded number of TryClaim calls.
func TestRC649O10LeftoverDatasetNotStarvedOnMySQL(t *testing.T) {
	db := openOrderMySQL(t)
	s := newScheduler(db, nil, "worker", time.Minute)
	const a, b = "kb-a", "kb-b"
	seedKnowledgebases(t, db, a, b)
	if err := s.Publish(t.Context(), "tenant", a, "a1", string(EventTypeDeleted), []string{"wiki"}, nil); err != nil {
		t.Fatal(err)
	}
	if _, ok, err := s.Claim(t.Context(), a); err != nil || !ok {
		t.Fatalf("fixture: Claim A ok %v err %v", ok, err)
	}
	if err := db.Model(&entity.KnowledgeCompileDataset{}).Where("dataset_id = ?", a).
		Update("claim_expires_at", time.Now().Add(-time.Minute)).Error; err != nil {
		t.Fatal(err)
	}
	publishB := func(i int) {
		t.Helper()
		if err := s.Publish(t.Context(), "tenant", b, "b"+string(rune('a'+i)), string(EventTypeCompleted), []string{"wiki"}, nil); err != nil {
			t.Fatal(err)
		}
	}
	publishB(0)
	const bound = 5
	for i := 1; i <= bound; i++ {
		cr, ok, err := s.TryClaim(t.Context())
		if err != nil || !ok {
			t.Fatalf("TryClaim %d = ok %v err %v", i, ok, err)
		}
		if cr.DatasetID == a {
			if !slices.Equal(pairs(cr.Entries), []string{"a1/" + string(EventTypeDeleted)}) {
				t.Errorf("A's batch = %v, want its leftover", pairs(cr.Entries))
			}
			return
		}
		// B stays claimable: its batch is acked and a new event arrives.
		publishB(i)
		if _, err := s.Ack(t.Context(), b, cr.Token, cr.Entries); err != nil {
			t.Fatalf("Ack B: %v", err)
		}
	}
	t.Errorf("dataset A was not claimed within %d TryClaim calls while B had backlog", bound)
}
