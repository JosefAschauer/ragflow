package knowledge_compile

import (
	"errors"
	"testing"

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

// N1c: the backlog insert itself fails; Publish returns the error, the
// transaction rolls back (no backlog row, no dataset row) and no wake-up is
// sent, also not from inside the transaction after the failed append.
func TestRC649N1cPublishReturnsAppendFailure(t *testing.T) {
	s := newSQLTestScheduler(t)
	queue := &failingNotifyQueue{}
	s.mq = queue
	failure := errors.New("injected backlog insert failure")
	attempts := 0
	if err := s.db.Callback().Create().Before("gorm:create").Register("rc649_fail_backlog_insert", func(tx *gorm.DB) {
		if tx.Statement.Table == (entity.KnowledgeCompileBacklog{}).TableName() {
			attempts++
			tx.AddError(failure)
		}
	}); err != nil {
		t.Fatal(err)
	}
	err := s.Publish(t.Context(), "tenant", "kb", "d1", string(EventTypeCompleted), []string{"wiki"}, nil)
	if attempts != 1 {
		t.Fatalf("fixture: backlog insert attempts = %d, want 1 (the append was not reached)", attempts)
	}
	if !errors.Is(err, failure) {
		t.Errorf("Publish with a failing append = %v, want %v", err, failure)
	}
	if queue.calls != 0 {
		t.Errorf("notify calls after a failed append = %d, want 0", queue.calls)
	}
	assertSQLQueueCounts(t, s, "kb", 0, 0)
	if row, rerr := s.loadRow(t.Context(), "kb"); rerr != nil || row != nil {
		t.Errorf("dataset row after the rolled-back publish = %+v (err %v), want none", row, rerr)
	}
}
