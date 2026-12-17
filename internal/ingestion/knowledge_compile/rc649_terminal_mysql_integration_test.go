//go:build integration

package knowledge_compile

import (
	"fmt"
	"testing"
	"time"

	"gorm.io/gorm/clause"

	"ragflow/internal/entity"
)

// U3a pins on real MySQL (rc649_fix_design_20261211.md §2.3: T4, T10), on the
// throwaway database of docker/go-lab-mysql-it.sh through mysqltest.Open.

// T4: two workers race for one ready dataset. A holder transaction keeps the
// dataset row locked until both workers wait for it (read from
// performance_schema.data_lock_waits, as O9 does), so both have passed the
// candidate read. One acquires; the count is 1.
func TestRC649T4ConcurrentTryClaimCountsOnceOnMySQL(t *testing.T) {
	db := openOrderMySQL(t)
	s := newScheduler(db, nil, "worker", time.Minute)
	if err := s.Publish(t.Context(), "tenant", orderKB, "d1", string(EventTypeCompleted), []string{"wiki"}, nil); err != nil {
		t.Fatal(err)
	}
	holder := db.Begin()
	t.Cleanup(func() { holder.Rollback() })
	var row entity.KnowledgeCompileDataset
	if err := holder.Clauses(clause.Locking{Strength: "UPDATE"}).Where("dataset_id = ?", orderKB).First(&row).Error; err != nil {
		t.Fatal(err)
	}
	type outcome struct {
		ok  bool
		err error
	}
	done := make(chan outcome, 2)
	for range 2 {
		go func() {
			_, ok, err := s.TryClaim(t.Context())
			done <- outcome{ok, err}
		}()
	}
	deadline := time.After(20 * time.Second)
	for waiting := false; !waiting; {
		var waits int64
		if err := db.Raw(orderRowWaitQuery, "'"+orderKB+"'").Scan(&waits).Error; err != nil {
			t.Fatal(err)
		}
		waiting = waits >= 2
		select {
		case o := <-done:
			t.Fatalf("fixture: a TryClaim returned before both waited for the row lock: %+v", o)
		case <-deadline:
			t.Fatal("fixture: the two workers never both waited for the dataset row lock")
		case <-time.After(20 * time.Millisecond):
		}
	}
	if err := holder.Commit().Error; err != nil {
		t.Fatal(err)
	}
	acquired := 0
	for range 2 {
		select {
		case o := <-done:
			if o.err != nil {
				t.Fatalf("TryClaim: %v", o.err)
			}
			if o.ok {
				acquired++
			}
		case <-time.After(20 * time.Second):
			t.Fatal("a TryClaim did not return after the holder committed")
		}
	}
	got, err := s.loadRow(t.Context(), orderKB)
	if err != nil || got == nil {
		t.Fatalf("load row: %+v %v", got, err)
	}
	if acquired != 1 || got.ClaimAttempts != 1 {
		t.Errorf("acquired %d, claim_attempts %d; want 1 and 1", acquired, got.ClaimAttempts)
	}
}

// T10: dataset A is failed with backlog, higher priority and older; B is
// ready. TryClaim returns B's batch: a candidate query that kept returning A
// would starve B.
func TestRC649T10FailedDatasetDoesNotStarveOnMySQL(t *testing.T) {
	db := openOrderMySQL(t)
	s := newScheduler(db, nil, "worker", time.Minute)
	o := sqlOrderImplOn(s)
	o.failDataset(t)
	if err := db.Model(&entity.KnowledgeCompileDataset{}).Where("dataset_id = ?", orderKB).
		Updates(map[string]any{"priority": 10, "updated_at": time.Now().Add(-time.Hour)}).Error; err != nil {
		t.Fatal(err)
	}
	seedKnowledgebases(t, db, "kb-b")
	if err := s.Publish(t.Context(), "tenant", "kb-b", "b1", string(EventTypeCompleted), []string{"wiki"}, nil); err != nil {
		t.Fatal(err)
	}
	cr, ok, err := s.TryClaim(t.Context())
	if err != nil || !ok || cr.DatasetID != "kb-b" {
		t.Errorf("TryClaim = %s ok %v err %v, want kb-b's batch", fmt.Sprint(cr.DatasetID, pairs(cr.Entries)), ok, err)
	}
}
