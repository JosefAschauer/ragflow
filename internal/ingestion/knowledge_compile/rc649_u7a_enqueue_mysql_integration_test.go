//go:build integration

package knowledge_compile

import (
	"slices"
	"testing"
	"time"

	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// U7a pins on real MySQL (REPEATABLE READ, throwaway database of
// docker/go-lab-mysql-it.sh): the position counter against a stale read view
// (P7c) and the absence of any locking read of the backlog (P7d).

func u7aMySQLBacklog(t *testing.T, db *gorm.DB, datasetID string) []entity.KnowledgeCompileEntry {
	t.Helper()
	return u7aBacklog(t, db, datasetID)
}

// P7c: a transaction whose read view predates a concurrent publish still
// numbers its entry after it, and a claim of one entry at a time loses none.
func TestRC649U7aP7c_StaleReadView(t *testing.T) {
	db := openOrderMySQL(t)
	s := newScheduler(db, nil, "worker", time.Minute)
	s.claimBatchSize = 1
	installU7aScheduler(t, s)
	seedKnowledgebases(t, db, u7aKB)
	ctx := t.Context()
	if err := s.Publish(ctx, "tenant", u7aKB, "d0", string(EventTypeCompleted), []string{"wiki"}, nil); err != nil {
		t.Fatal(err)
	}
	txT := db.Begin()
	t.Cleanup(func() { txT.Rollback() })
	var seen int64
	if err := txT.Model(&entity.KnowledgeCompileBacklog{}).Where("dataset_id = ?", u7aKB).Count(&seen).Error; err != nil || seen != 1 {
		t.Fatalf("fixture: T read view saw %d rows (err %v), want 1", seen, err)
	}
	if err := s.Publish(ctx, "tenant", u7aKB, "d1", string(EventTypeCompleted), []string{"wiki"}, nil); err != nil {
		t.Fatal(err)
	}
	after, err := EnqueueTx(txT, "tenant", u7aKB, u7aEntries("d2"), EnqueueOptions{})
	if err != nil {
		t.Fatal(err)
	}
	if err := txT.Commit().Error; err != nil {
		t.Fatal(err)
	}
	after()
	rows := u7aMySQLBacklog(t, db, u7aKB)
	if got, want := u7aPositions(rows), []int64{1, 2, 3}; !slices.Equal(got, want) {
		t.Fatalf("positions = %v, want %v", got, want)
	}
	var claimed []string
	for range 3 {
		cr, ok, err := s.Claim(ctx, u7aKB)
		if err != nil || !ok {
			t.Fatalf("Claim ok %v err %v after %v", ok, err, claimed)
		}
		for _, e := range cr.Entries {
			claimed = append(claimed, e.DocID)
		}
		if _, err := s.Ack(ctx, u7aKB, cr.Token, cr.Entries); err != nil {
			t.Fatal(err)
		}
	}
	if want := []string{"d0", "d1", "d2"}; !slices.Equal(claimed, want) {
		t.Errorf("claimed %v, want %v", claimed, want)
	}
}

// P7d: two datasets enqueue in two transactions at once. The second commits
// while the first is open: an allocator that reads the backlog with a locking
// read would wait on the first's gap lock and fail with a lock wait timeout.
func TestRC649U7aP7d_NoLockingReadOfTheBacklog(t *testing.T) {
	db := openOrderMySQL(t)
	s := newScheduler(db, nil, "worker", time.Minute)
	installU7aScheduler(t, s)
	seedKnowledgebases(t, db, "kb-a", "kb-b", "kb-c", "kb-d")
	ctx := t.Context()
	for _, ds := range []string{"kb-a", "kb-b", "kb-c", "kb-d"} {
		for range 2 {
			if err := EnsureScheduled(ctx, "tenant", ds); err != nil {
				t.Fatal(err)
			}
		}
	}
	var rows int64
	if err := db.Model(&entity.KnowledgeCompileDataset{}).Count(&rows).Error; err != nil || rows != 4 {
		t.Fatalf("fixture: %d scheduling rows (err %v), want 4", rows, err)
	}
	for _, order := range [][2]string{{"kb-a", "kb-b"}, {"kb-d", "kb-c"}} {
		first, second := order[0], order[1]
		txFirst := db.Begin()
		t.Cleanup(func() { txFirst.Rollback() })
		if _, err := EnqueueTx(txFirst, "tenant", first, u7aEntries("x1"), EnqueueOptions{}); err != nil {
			t.Fatalf("%s: %v", first, err)
		}
		txSecond := db.Begin()
		t.Cleanup(func() { txSecond.Rollback() })
		if err := txSecond.Exec("SET SESSION innodb_lock_wait_timeout = 3").Error; err != nil {
			t.Fatal(err)
		}
		if _, err := EnqueueTx(txSecond, "tenant", second, u7aEntries("y1"), EnqueueOptions{}); err != nil {
			t.Fatalf("%s enqueue while %s is open: %v", second, first, err)
		}
		if err := txSecond.Commit().Error; err != nil {
			t.Fatalf("%s commit while %s is open: %v", second, first, err)
		}
		if err := txFirst.Commit().Error; err != nil {
			t.Fatalf("%s commit: %v", first, err)
		}
		for _, ds := range []string{first, second} {
			got := u7aMySQLBacklog(t, db, ds)
			if len(got) != 1 || got[0].QueuePosition != 1 {
				t.Errorf("%s backlog = %+v, want one row at position 1", ds, got)
			}
		}
	}
}
