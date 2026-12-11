package knowledge_compile

import (
	"errors"
	"path/filepath"
	"testing"
	"time"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/engine"
	"ragflow/internal/entity"
)

// U8 (RC-655, rc649_fix_design_20261211.md §2.8): a Publish whose append has
// committed returns nil even when the worker wake-up fails; an append that
// fails still returns its error.

// failingNotifyQueue is the message queue with a failing wake-up publish (a
// dependency of the scheduler, not the code under test). It records the calls.
type failingNotifyQueue struct {
	engine.MessageQueue
	calls int
}

func (q *failingNotifyQueue) PublishKnowledgeCompile(string, []byte) error {
	q.calls++
	return errors.New("injected notify failure")
}

// N1a: the notify fails after the append committed; Publish returns nil, the
// backlog holds the event and the dataset is pending.
func TestRC649N1aPublishIgnoresNotifyFailureAfterAppend(t *testing.T) {
	s := newSQLTestScheduler(t)
	queue := &failingNotifyQueue{}
	s.mq = queue
	err := s.Publish(t.Context(), "tenant", "kb", "d1", string(EventTypeCompleted), []string{"wiki"}, []string{"Wiki"})
	if queue.calls != 1 {
		t.Fatalf("fixture: notify calls = %d, want 1 (the failing wake-up was not reached)", queue.calls)
	}
	if err != nil {
		t.Errorf("Publish with a failing notify = %v, want nil (the append committed)", err)
	}
	assertSQLQueueCounts(t, s, "kb", 1, 0)
	if row, rerr := s.loadRow(t.Context(), "kb"); rerr != nil || row == nil || row.State != DatasetStatePending {
		t.Errorf("dataset row = %+v (err %v), want state %q", row, rerr, DatasetStatePending)
	}
}

// N1c: the append fails (closed database); Publish returns the error and no
// backlog row exists.
func TestRC649N1cPublishReturnsAppendFailure(t *testing.T) {
	path := filepath.Join(t.TempDir(), "sched.db")
	open := func() *gorm.DB {
		db, err := gorm.Open(sqlite.Open(path), &gorm.Config{})
		if err != nil {
			t.Fatal(err)
		}
		return db
	}
	db := open()
	if err := db.AutoMigrate(&entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{}, &entity.KnowledgeCompileInflight{}); err != nil {
		t.Fatal(err)
	}
	pool, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	queue := &failingNotifyQueue{}
	s := newScheduler(db, queue, "worker", time.Minute)
	if err := pool.Close(); err != nil {
		t.Fatal(err)
	}
	if err := s.Publish(t.Context(), "tenant", "kb", "d1", string(EventTypeCompleted), []string{"wiki"}, nil); err == nil {
		t.Errorf("Publish on a closed database = nil, want the append error")
	}
	if queue.calls != 0 {
		t.Errorf("notify calls after a failed append = %d, want 0", queue.calls)
	}
	check := open()
	checkPool, err := check.DB()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { checkPool.Close() })
	var backlog int64
	if err := check.Model(&entity.KnowledgeCompileBacklog{}).Count(&backlog).Error; err != nil || backlog != 0 {
		t.Errorf("backlog rows = %d (err %v), want 0", backlog, err)
	}
}
