package knowledge_compile

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"ragflow/internal/engine"
	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// U7a (RC-649 design B1; audits/rc649_u7a_implementer_brief.md): the
// transactional enqueue seam (EnqueueTx, EnsureScheduled) and the backlog
// position counter. Unit cells run on the sqlite scheduler of
// newSQLTestScheduler. The pooled :memory: handle gives a second connection a
// fresh, empty database, so a cell reads through the handle only after its
// transaction has ended.

const u7aKB = "kb-u7a"

// installU7aScheduler installs p as the package publisher for the cell and
// restores the previous one afterwards.
func installU7aScheduler(t *testing.T, p Publisher) {
	t.Helper()
	previous := DefaultPublisher()
	SetScheduler(p)
	t.Cleanup(func() { SetScheduler(previous) })
}

func u7aEntries(docs ...string) []BacklogEntry {
	out := make([]BacklogEntry, len(docs))
	for i, d := range docs {
		out[i] = BacklogEntry{DocID: d, EventType: string(EventTypeCompleted), Variants: []string{"wiki"}}
	}
	return out
}

// u7aTx runs fn in a transaction on db and commits when fn returns nil.
func u7aTx(t *testing.T, db *gorm.DB, fn func(tx *gorm.DB) error) error {
	t.Helper()
	return db.Transaction(fn)
}

func u7aBacklog(t *testing.T, db *gorm.DB, datasetID string) []entity.KnowledgeCompileEntry {
	t.Helper()
	var rows []entity.KnowledgeCompileEntry
	if err := db.Table((entity.KnowledgeCompileBacklog{}).TableName()).Where("dataset_id = ?", datasetID).
		Order("queue_position ASC").Find(&rows).Error; err != nil {
		t.Fatal(err)
	}
	return rows
}

func u7aRow(t *testing.T, db *gorm.DB, datasetID string) (entity.KnowledgeCompileDataset, bool) {
	t.Helper()
	var rows []entity.KnowledgeCompileDataset
	if err := db.Where("dataset_id = ?", datasetID).Find(&rows).Error; err != nil {
		t.Fatal(err)
	}
	if len(rows) == 0 {
		return entity.KnowledgeCompileDataset{}, false
	}
	return rows[0], true
}

func u7aPositions(rows []entity.KnowledgeCompileEntry) []int64 {
	out := make([]int64, len(rows))
	for i, r := range rows {
		out[i] = r.QueuePosition
	}
	return out
}

func u7aDocs(rows []entity.KnowledgeCompileEntry) []string {
	out := make([]string, len(rows))
	for i, r := range rows {
		out[i] = r.DocID
	}
	return out
}

// A1: with no publisher installed both helpers do nothing, return a callable
// after and no error.
func TestRC649U7aA1_NoPublisherIsANoOp(t *testing.T) {
	s := newSQLTestScheduler(t)
	installU7aScheduler(t, nil)
	var after func()
	err := u7aTx(t, s.db, func(tx *gorm.DB) error {
		var err error
		after, err = EnqueueTx(tx, "tenant", u7aKB, u7aEntries("d1"), EnqueueOptions{})
		return err
	})
	if err != nil || after == nil {
		t.Fatalf("EnqueueTx = after nil %v, err %v; want a non-nil after and no error", after == nil, err)
	}
	after()
	if err := EnsureScheduled(t.Context(), "tenant", u7aKB); err != nil {
		t.Fatalf("EnsureScheduled with no publisher: %v", err)
	}
	if rows := u7aBacklog(t, s.db, u7aKB); len(rows) != 0 {
		t.Errorf("backlog rows %+v, want none", rows)
	}
	if _, ok := u7aRow(t, s.db, u7aKB); ok {
		t.Error("a scheduling row exists, want none")
	}
}

// u7aPublishOnly implements Publish and nothing else.
type u7aPublishOnly struct{}

func (u7aPublishOnly) Publish(context.Context, string, string, string, string, []string, []string) error {
	return nil
}

type u7aCause struct {
	ID string `gorm:"primaryKey"`
}

// P10: a publisher without the enqueue role is an error that names its type,
// and the error rolls the caller's own write back.
func TestRC649U7aP10_PublisherWithoutTheRole(t *testing.T) {
	s := newSQLTestScheduler(t)
	if err := s.db.AutoMigrate(&u7aCause{}); err != nil {
		t.Fatal(err)
	}
	installU7aScheduler(t, u7aPublishOnly{})
	var after func()
	err := u7aTx(t, s.db, func(tx *gorm.DB) error {
		if err := tx.Create(&u7aCause{ID: "c1"}).Error; err != nil {
			return err
		}
		var err error
		after, err = EnqueueTx(tx, "tenant", u7aKB, u7aEntries("d1"), EnqueueOptions{})
		return err
	})
	if err == nil || !strings.Contains(err.Error(), "u7aPublishOnly") {
		t.Fatalf("EnqueueTx error = %v, want one naming u7aPublishOnly", err)
	}
	if after == nil {
		t.Error("after is nil on the error path")
	}
	var causes int64
	if err := s.db.Model(&u7aCause{}).Count(&causes).Error; err != nil || causes != 0 {
		t.Errorf("cause rows = %d (err %v), want 0: the error must roll the transaction back", causes, err)
	}
	if err := EnsureScheduled(t.Context(), "tenant", u7aKB); err == nil || !strings.Contains(err.Error(), "u7aPublishOnly") {
		t.Errorf("EnsureScheduled error = %v, want one naming u7aPublishOnly", err)
	}
}

// A2: OnlyIfScheduled on a dataset without a row is a no-op.
func TestRC649U7aA2_OnlyIfScheduledMissingRow(t *testing.T) {
	s := newSQLTestScheduler(t)
	installU7aScheduler(t, s)
	var after func()
	err := u7aTx(t, s.db, func(tx *gorm.DB) error {
		var err error
		after, err = EnqueueTx(tx, "tenant", u7aKB, u7aEntries("d1"), EnqueueOptions{OnlyIfScheduled: true})
		return err
	})
	if err != nil || after == nil {
		t.Fatalf("EnqueueTx = after nil %v, err %v; want a non-nil after and no error", after == nil, err)
	}
	if _, ok := u7aRow(t, s.db, u7aKB); ok {
		t.Error("OnlyIfScheduled created a scheduling row")
	}
	if rows := u7aBacklog(t, s.db, u7aKB); len(rows) != 0 {
		t.Errorf("backlog rows %+v, want none", rows)
	}
}

// A3: without OnlyIfScheduled a missing row is an error, and no row appears.
func TestRC649U7aA3_MissingRowIsAnError(t *testing.T) {
	s := newSQLTestScheduler(t)
	installU7aScheduler(t, s)
	var after func()
	err := u7aTx(t, s.db, func(tx *gorm.DB) error {
		var err error
		after, err = EnqueueTx(tx, "tenant", u7aKB, u7aEntries("d1"), EnqueueOptions{})
		return err
	})
	if !errors.Is(err, errDatasetNotScheduled) {
		t.Fatalf("EnqueueTx error = %v, want errDatasetNotScheduled", err)
	}
	if after == nil {
		t.Error("after is nil on the error path")
	}
	if _, ok := u7aRow(t, s.db, u7aKB); ok {
		t.Error("EnqueueTx created a scheduling row")
	}
	if rows := u7aBacklog(t, s.db, u7aKB); len(rows) != 0 {
		t.Errorf("backlog rows %+v, want none", rows)
	}
}

// A4: positions come from the row's counter, in entry order, across EnqueueTx
// and Publish; the stored rows keep each entry's payload.
func TestRC649U7aA4_PositionsFollowTheCounter(t *testing.T) {
	s := newSQLTestScheduler(t)
	installU7aScheduler(t, s)
	if err := s.db.Create(&entity.KnowledgeCompileDataset{DatasetID: u7aKB, TenantID: "tenant", LastQueuePosition: 5}).Error; err != nil {
		t.Fatal(err)
	}
	entries := []BacklogEntry{
		{DocID: "d1", EventType: string(EventTypeCompleted), Variants: []string{"wiki"}, TaskTypes: []string{"Wiki"}},
		{DocID: "d2", EventType: string(EventTypeDeleted), Variants: []string{"tree", "structure"}, TaskTypes: []string{"Tree", "Graph"}},
		{DocID: "d3", EventType: string(EventTypeEnabled), Variants: []string{"mindmap"}, TaskTypes: []string{"Mindmap"}},
	}
	if err := u7aTx(t, s.db, func(tx *gorm.DB) error {
		_, err := EnqueueTx(tx, "tenant", u7aKB, entries, EnqueueOptions{})
		return err
	}); err != nil {
		t.Fatal(err)
	}
	rows := u7aBacklog(t, s.db, u7aKB)
	if got, want := u7aPositions(rows), []int64{6, 7, 8}; !slices.Equal(got, want) {
		t.Fatalf("positions after EnqueueTx = %v, want %v", got, want)
	}
	for i, e := range entries {
		r := rows[i]
		if r.DocID != e.DocID || r.EventType != e.EventType || !slices.Equal(r.Variants, e.Variants) || !slices.Equal(r.TaskTypes, e.TaskTypes) {
			t.Errorf("stored row %d = %+v, want %+v", i, r, e)
		}
	}
	if row, _ := u7aRow(t, s.db, u7aKB); row.LastQueuePosition != 8 {
		t.Errorf("counter = %d, want 8", row.LastQueuePosition)
	}
	if err := s.Publish(t.Context(), "tenant", u7aKB, "d4", string(EventTypeCompleted), nil, nil); err != nil {
		t.Fatal(err)
	}
	rows = u7aBacklog(t, s.db, u7aKB)
	if got, want := u7aPositions(rows), []int64{6, 7, 8, 9}; !slices.Equal(got, want) || rows[3].DocID != "d4" {
		t.Errorf("positions after Publish = %v (last %s), want %v ending in d4", got, rows[3].DocID, want)
	}
	if row, _ := u7aRow(t, s.db, u7aKB); row.LastQueuePosition != 9 {
		t.Errorf("counter = %d, want 9", row.LastQueuePosition)
	}

	// A fresh row: Publish, EnqueueTx, Publish number 1, 2, 3 in call order.
	const fresh = "kb-u7a-fresh"
	seedKnowledgebases(t, s.db, fresh)
	ctx := t.Context()
	if err := s.Publish(ctx, "tenant", fresh, "p1", string(EventTypeCompleted), nil, nil); err != nil {
		t.Fatal(err)
	}
	if err := u7aTx(t, s.db, func(tx *gorm.DB) error {
		_, err := EnqueueTx(tx, "tenant", fresh, u7aEntries("e1"), EnqueueOptions{})
		return err
	}); err != nil {
		t.Fatal(err)
	}
	if err := s.Publish(ctx, "tenant", fresh, "p2", string(EventTypeCompleted), nil, nil); err != nil {
		t.Fatal(err)
	}
	rows = u7aBacklog(t, s.db, fresh)
	if got, want := u7aPositions(rows), []int64{1, 2, 3}; !slices.Equal(got, want) || !slices.Equal(u7aDocs(rows), []string{"p1", "e1", "p2"}) {
		t.Errorf("fresh row: positions %v docs %v, want %v and p1 e1 p2", got, u7aDocs(rows), want)
	}
}

// A5: the state switch of a failed row. doc_deleted re-arms unless NoRearm;
// doc_completed never re-arms.
func TestRC649U7aA5_FailedRowRearm(t *testing.T) {
	s := newSQLTestScheduler(t)
	installU7aScheduler(t, s)
	for _, c := range []struct {
		name      string
		event     EventType
		opts      EnqueueOptions
		wantState string
		wantTries int
	}{
		{"deleted with NoRearm", EventTypeDeleted, EnqueueOptions{NoRearm: true}, DatasetStateFailed, 3},
		{"deleted without", EventTypeDeleted, EnqueueOptions{}, DatasetStatePending, 0},
		{"completed without", EventTypeCompleted, EnqueueOptions{}, DatasetStateFailed, 3},
	} {
		t.Run(c.name, func(t *testing.T) {
			id := "kb-u7a-" + strings.ReplaceAll(c.name, " ", "-")
			if err := s.db.Create(&entity.KnowledgeCompileDataset{DatasetID: id, TenantID: "tenant", State: DatasetStateFailed, ClaimAttempts: 3}).Error; err != nil {
				t.Fatal(err)
			}
			if err := u7aTx(t, s.db, func(tx *gorm.DB) error {
				_, err := EnqueueTx(tx, "tenant", id, []BacklogEntry{{DocID: "d1", EventType: string(c.event), Variants: []string{"wiki"}}}, c.opts)
				return err
			}); err != nil {
				t.Fatal(err)
			}
			row, _ := u7aRow(t, s.db, id)
			if row.State != c.wantState || row.ClaimAttempts != c.wantTries {
				t.Errorf("state %q attempts %d, want %q and %d", row.State, row.ClaimAttempts, c.wantState, c.wantTries)
			}
			if rows := u7aBacklog(t, s.db, id); len(rows) != 1 {
				t.Errorf("backlog rows %d, want 1 (a failed row still takes the entry)", len(rows))
			}
		})
	}
}

// u7aRecordingMQ records the notify subjects; the other methods panic.
type u7aRecordingMQ struct {
	engine.MessageQueue
	mu       sync.Mutex
	payloads []string
}

func (m *u7aRecordingMQ) PublishKnowledgeCompile(_ string, payload []byte) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.payloads = append(m.payloads, string(payload))
	return nil
}

func (m *u7aRecordingMQ) count() int {
	m.mu.Lock()
	defer m.mu.Unlock()
	return len(m.payloads)
}

// A6: nothing is sent before after(); a rolled back transaction leaves no
// row and an unchanged counter.
func TestRC649U7aA6_NotifyAfterCommitOnly(t *testing.T) {
	s := newSQLTestScheduler(t)
	mq := &u7aRecordingMQ{}
	s.mq = mq
	installU7aScheduler(t, s)
	if err := s.db.Create(&entity.KnowledgeCompileDataset{DatasetID: u7aKB, TenantID: "tenant", LastQueuePosition: 2}).Error; err != nil {
		t.Fatal(err)
	}
	var after func()
	if err := u7aTx(t, s.db, func(tx *gorm.DB) error {
		var err error
		after, err = EnqueueTx(tx, "tenant", u7aKB, u7aEntries("d1", "d2"), EnqueueOptions{})
		return err
	}); err != nil {
		t.Fatal(err)
	}
	if n := mq.count(); n != 0 {
		t.Fatalf("%d notifies before after(), want 0", n)
	}
	after()
	if n := mq.count(); n != 1 {
		t.Fatalf("%d notifies after after(), want exactly 1", n)
	}

	errRollback := errors.New("rollback")
	err := u7aTx(t, s.db, func(tx *gorm.DB) error {
		if _, err := EnqueueTx(tx, "tenant", u7aKB, u7aEntries("d3"), EnqueueOptions{}); err != nil {
			return err
		}
		return errRollback
	})
	if !errors.Is(err, errRollback) {
		t.Fatalf("transaction error = %v, want the rollback error", err)
	}
	if got, want := u7aPositions(u7aBacklog(t, s.db, u7aKB)), []int64{3, 4}; !slices.Equal(got, want) {
		t.Errorf("positions after the rollback = %v, want %v", got, want)
	}
	if row, _ := u7aRow(t, s.db, u7aKB); row.LastQueuePosition != 4 {
		t.Errorf("counter after the rollback = %d, want 4", row.LastQueuePosition)
	}
	if n := mq.count(); n != 1 {
		t.Errorf("%d notifies after the rollback, want still 1", n)
	}
}

// A7: the in-memory scheduler mirrors the contract.
func TestRC649U7aA7_FakeSchedulerMirrorsTheSeam(t *testing.T) {
	f := NewFakeScheduler()
	installU7aScheduler(t, f)
	entries := u7aEntries("d1", "d2")
	after, err := EnqueueTx(nil, "tenant", u7aKB, entries, EnqueueOptions{OnlyIfScheduled: true})
	if err != nil || after == nil || f.PublishedCount() != 0 {
		t.Fatalf("before EnsureScheduled: after nil %v, err %v, published %d; want a no-op", after == nil, err, f.PublishedCount())
	}
	if err := EnsureScheduled(t.Context(), "tenant", u7aKB); err != nil {
		t.Fatal(err)
	}
	after, err = EnqueueTx(nil, "tenant", u7aKB, entries, EnqueueOptions{OnlyIfScheduled: true})
	if err != nil || after == nil {
		t.Fatalf("after EnsureScheduled: after nil %v, err %v", after == nil, err)
	}
	if f.PublishedCount() != 2 {
		t.Fatalf("published %d, want 2", f.PublishedCount())
	}
	select {
	case id := <-f.notifyCh:
		t.Fatalf("notify %q before after()", id)
	default:
	}
	after()
	select {
	case id := <-f.notifyCh:
		if id != u7aKB {
			t.Errorf("notify for %q, want %q", id, u7aKB)
		}
	case <-time.After(time.Second):
		t.Fatal("after() pushed no notify")
	}
	if got := pairs(f.rows[u7aKB].backlog); !slices.Equal(got, pairs(entries)) {
		t.Errorf("recorded %v, want %v in order", got, pairs(entries))
	}
	if _, err := EnqueueTx(nil, "tenant", "kb-missing", entries, EnqueueOptions{}); !errors.Is(err, errDatasetNotScheduled) {
		t.Errorf("missing dataset error = %v, want errDatasetNotScheduled", err)
	}
	if _, ok := f.rows["kb-missing"]; ok {
		t.Error("EnqueueTx created a fake row")
	}

	// A failed fake row: NoRearm keeps it failed, the default re-arms it.
	for _, c := range []struct {
		opts      EnqueueOptions
		wantState string
	}{{EnqueueOptions{NoRearm: true}, DatasetStateFailed}, {EnqueueOptions{}, DatasetStatePending}} {
		id := fmt.Sprintf("kb-failed-%v", c.opts.NoRearm)
		if err := f.EnsureScheduled(t.Context(), "tenant", id); err != nil {
			t.Fatal(err)
		}
		f.rows[id].state = DatasetStateFailed
		f.rows[id].attempts = 3
		del := []BacklogEntry{{DocID: "d1", EventType: string(EventTypeDeleted), Variants: []string{"wiki"}}}
		if _, err := EnqueueTx(nil, "tenant", id, del, c.opts); err != nil {
			t.Fatal(err)
		}
		if got := f.rows[id].state; got != c.wantState {
			t.Errorf("NoRearm=%v: state %q, want %q", c.opts.NoRearm, got, c.wantState)
		}
	}
}

// A8: EnsureScheduled creates a missing row and never changes an existing one.
func TestRC649U7aA8_EnsureScheduledIsInsertOnly(t *testing.T) {
	s := newSQLTestScheduler(t)
	installU7aScheduler(t, s)
	seedKnowledgebases(t, s.db, u7aKB)
	if err := EnsureScheduled(t.Context(), "t1", u7aKB); err != nil {
		t.Fatal(err)
	}
	row, ok := u7aRow(t, s.db, u7aKB)
	if !ok || row.TenantID != "t1" || row.LastQueuePosition != 0 || row.State != DatasetStateIdle {
		t.Fatalf("created row = %+v (found %v), want tenant t1, counter 0, state idle", row, ok)
	}

	const existing = "kb-u7a-existing"
	past := time.Now().Add(-time.Minute).Truncate(time.Second)
	seed := entity.KnowledgeCompileDataset{DatasetID: existing, TenantID: "t1", State: DatasetStateFailed, ClaimAttempts: 2,
		LastQueuePosition: 7, ClaimOwner: "w", ClaimToken: "tok", ClaimExpiresAt: &past, Priority: 4, ErrorMsg: "boom", ProgressMsg: "pm"}
	if err := s.db.Create(&seed).Error; err != nil {
		t.Fatal(err)
	}
	before, _ := u7aRow(t, s.db, existing)
	for range 2 {
		if err := EnsureScheduled(t.Context(), "t2", existing); err != nil {
			t.Fatal(err)
		}
	}
	after, _ := u7aRow(t, s.db, existing)
	if fmt.Sprintf("%+v", before) != fmt.Sprintf("%+v", after) {
		t.Errorf("existing row changed:\n before %+v\n after  %+v", before, after)
	}
	if after.TenantID != "t1" || after.State != DatasetStateFailed || after.LastQueuePosition != 7 || after.ClaimAttempts != 2 {
		t.Errorf("existing row = %+v, want tenant t1, failed, counter 7, attempts 2", after)
	}
}
