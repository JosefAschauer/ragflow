package knowledge_compile

import (
	"errors"
	"fmt"
	"slices"
	"strings"
	"testing"
	"time"

	"go.uber.org/zap"
	"go.uber.org/zap/zapcore"
	"go.uber.org/zap/zaptest/observer"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/entity"
)

// U2 (RC-649 a1, rc649_fix_design_20261211.md §2.2): a dataset's unacked
// entries are retried first, in order. Leftover inflight rows are folded to
// the head of the backlog under the row lock before every claim, and by cancel
// and restore; an Ack that would leave inflight rows changes nothing.

const orderKB = "kb"

var (
	del1  = "d1/" + string(EventTypeDeleted)
	comp1 = "d1/" + string(EventTypeCompleted)
)

type orderLease struct {
	state, owner, token string
	expires             *time.Time
}

// orderImpl is one Claimer+Publisher implementation with the accessors the
// pins read: the queues as doc/event pairs in queue order, the lease, and an
// expiry of the dataset's lease.
type orderImpl struct {
	name  string
	sched interface {
		Publisher
		Claimer
	}
	expire func(t *testing.T)
	queues func(t *testing.T) (backlog, inflight []string)
	lease  func(t *testing.T) orderLease
	// status reads the U3 columns: the attempt count and error_msg.
	status func(t *testing.T) (attempts int, errorMsg string)
	sql    bool
}

func pairs(entries []BacklogEntry) []string {
	out := make([]string, len(entries))
	for i, e := range entries {
		out[i] = e.DocID + "/" + e.EventType
	}
	return out
}

func sqlOrderImpl(t *testing.T) orderImpl {
	return sqlOrderImplOn(newSQLTestScheduler(t))
}

func sqlOrderImplOn(s *mysqlScheduler) orderImpl {
	return orderImpl{
		name:  "mysqlScheduler(sqlite)",
		sched: s,
		sql:   true,
		expire: func(t *testing.T) {
			t.Helper()
			if err := s.db.Model(&entity.KnowledgeCompileDataset{}).Where("dataset_id = ?", orderKB).
				Update("claim_expires_at", time.Now().Add(-time.Minute)).Error; err != nil {
				t.Fatal(err)
			}
		},
		queues: func(t *testing.T) ([]string, []string) {
			t.Helper()
			return sqlQueue(t, s.db, (entity.KnowledgeCompileBacklog{}).TableName()), sqlQueue(t, s.db, (entity.KnowledgeCompileInflight{}).TableName())
		},
		lease: func(t *testing.T) orderLease {
			t.Helper()
			row, err := s.loadRow(t.Context(), orderKB)
			if err != nil || row == nil {
				t.Fatalf("load row: %+v %v", row, err)
			}
			return orderLease{row.State, row.ClaimOwner, row.ClaimToken, row.ClaimExpiresAt}
		},
		status: func(t *testing.T) (int, string) {
			t.Helper()
			row, err := s.loadRow(t.Context(), orderKB)
			if err != nil || row == nil {
				t.Fatalf("load row: %+v %v", row, err)
			}
			return row.ClaimAttempts, row.ErrorMsg
		},
	}
}

func sqlQueue(t *testing.T, db *gorm.DB, table string) []string {
	t.Helper()
	var rows []entity.KnowledgeCompileEntry
	if err := db.Table(table).Where("dataset_id = ?", orderKB).Order("queue_position ASC").Find(&rows).Error; err != nil {
		t.Fatal(err)
	}
	out := make([]string, len(rows))
	for i, r := range rows {
		out[i] = r.DocID + "/" + r.EventType
	}
	return out
}

func fakeOrderImpl(t *testing.T) orderImpl {
	f := NewFakeScheduler()
	row := func(t *testing.T) *fakeRow {
		t.Helper()
		r := f.rows[orderKB]
		if r == nil {
			t.Fatal("fake: no dataset row")
		}
		return r
	}
	return orderImpl{
		name:  "FakeScheduler",
		sched: f,
		expire: func(t *testing.T) {
			f.mu.Lock()
			defer f.mu.Unlock()
			past := time.Now().Add(-time.Minute)
			row(t).expires = &past
		},
		queues: func(t *testing.T) ([]string, []string) {
			f.mu.Lock()
			defer f.mu.Unlock()
			r := row(t)
			return pairs(r.backlog), pairs(r.inflight)
		},
		lease: func(t *testing.T) orderLease {
			f.mu.Lock()
			defer f.mu.Unlock()
			r := row(t)
			return orderLease{r.state, r.owner, r.token, r.expires}
		},
		status: func(t *testing.T) (int, string) {
			f.mu.Lock()
			defer f.mu.Unlock()
			r := row(t)
			return r.attempts, r.errorMsg
		},
	}
}

func (o orderImpl) publish(t *testing.T, docID string, event EventType) {
	t.Helper()
	if err := o.sched.Publish(t.Context(), "tenant", orderKB, docID, string(event), []string{"wiki"}, nil); err != nil {
		t.Fatalf("fixture: publish %s/%s: %v", docID, event, err)
	}
}

func (o orderImpl) claim(t *testing.T) ClaimResult {
	t.Helper()
	cr, ok, err := o.sched.Claim(t.Context(), orderKB)
	if err != nil || !ok {
		t.Fatalf("fixture: Claim = %+v, ok %v, err %v", cr, ok, err)
	}
	return cr
}

// leftoverDelete leaves [(d1,doc_deleted)] in inflight under an expired lease:
// claimed, never acked.
func (o orderImpl) leftoverDelete(t *testing.T) ClaimResult {
	t.Helper()
	o.publish(t, "d1", EventTypeDeleted)
	cr := o.claim(t)
	o.expire(t)
	return cr
}

func orderImpls(t *testing.T) []orderImpl {
	return []orderImpl{sqlOrderImpl(t), fakeOrderImpl(t)}
}

// O14 runs O1, O2, O5, O8 and O13 on both implementations.

// O1: an expired leftover is claimed before the newer backlog entry.
func TestRC649O1ClaimFoldsLeftoverToHead(t *testing.T) {
	for _, o := range orderImpls(t) {
		t.Run(o.name, func(t *testing.T) {
			o.leftoverDelete(t)
			o.publish(t, "d1", EventTypeCompleted)
			cr, ok, err := o.sched.Claim(t.Context(), orderKB)
			want := []string{del1, comp1}
			if err != nil || !ok || !slices.Equal(pairs(cr.Entries), want) {
				t.Fatalf("Claim = %v (ok %v, err %v), want %v", pairs(cr.Entries), ok, err, want)
			}
			backlog, inflight := o.queues(t)
			if len(backlog) != 0 || !slices.Equal(inflight, want) {
				t.Errorf("after the claim backlog %v, inflight %v; want empty and %v", backlog, inflight, want)
			}
		})
	}
}

// O2: a dataset with only an expired leftover is claimable; a later publish
// lands after it.
func TestRC649O2TryClaimTakesLeftoverOnlyDataset(t *testing.T) {
	for _, o := range orderImpls(t) {
		t.Run(o.name, func(t *testing.T) {
			first := o.leftoverDelete(t)
			cr, ok, err := o.sched.TryClaim(t.Context())
			if err != nil || !ok || cr.Token == first.Token || !slices.Equal(pairs(cr.Entries), []string{del1}) {
				t.Fatalf("TryClaim = %+v (ok %v, err %v), want a new claim of [%s]", cr, ok, err, del1)
			}
			o.publish(t, "d1", EventTypeCompleted)
			if _, err := o.sched.Ack(t.Context(), orderKB, cr.Token, cr.Entries); err != nil {
				t.Fatalf("Ack: %v", err)
			}
			next, ok, err := o.sched.Claim(t.Context(), orderKB)
			if err != nil || !ok || !slices.Equal(pairs(next.Entries), []string{comp1}) {
				t.Errorf("next Claim = %v (ok %v, err %v), want [%s]", pairs(next.Entries), ok, err, comp1)
			}
		})
	}
}

// O5: the same pair in inflight and backlog; the batch holds all three in
// order, and the Ack removes all of them.
func TestRC649O5DuplicatePairsAckedTogether(t *testing.T) {
	for _, o := range orderImpls(t) {
		t.Run(o.name, func(t *testing.T) {
			o.leftoverDelete(t)
			o.publish(t, "d1", EventTypeCompleted)
			o.publish(t, "d1", EventTypeDeleted)
			cr, ok, err := o.sched.Claim(t.Context(), orderKB)
			want := []string{del1, comp1, del1}
			if err != nil || !ok || !slices.Equal(pairs(cr.Entries), want) {
				t.Fatalf("Claim = %v (ok %v, err %v), want %v", pairs(cr.Entries), ok, err, want)
			}
			if _, err := o.sched.Ack(t.Context(), orderKB, cr.Token, cr.Entries); err != nil {
				t.Fatalf("Ack: %v", err)
			}
			backlog, inflight := o.queues(t)
			l := o.lease(t)
			if len(backlog) != 0 || len(inflight) != 0 || l.owner != "" || l.token != "" || l.expires != nil || l.state != DatasetStateCompleted {
				t.Errorf("after the Ack backlog %v, inflight %v, lease %+v; want empty queues, no claim, completed", backlog, inflight, l)
			}
		})
	}
}

// O8: a leftover under a live lease is not claimed and not moved.
func TestRC649O8LiveLeaseLeavesQueuesAlone(t *testing.T) {
	for _, o := range orderImpls(t) {
		t.Run(o.name, func(t *testing.T) {
			o.publish(t, "d1", EventTypeDeleted)
			o.claim(t)
			o.publish(t, "d1", EventTypeCompleted)
			if cr, ok, err := o.sched.Claim(t.Context(), orderKB); err != nil || ok {
				t.Fatalf("Claim under a live lease = %+v, ok %v, err %v; want not acquired", cr, ok, err)
			}
			backlog, inflight := o.queues(t)
			if !slices.Equal(backlog, []string{comp1}) || !slices.Equal(inflight, []string{del1}) {
				t.Errorf("queues backlog %v, inflight %v; want [%s] and [%s] untouched", backlog, inflight, comp1, del1)
			}
		})
	}
}

// O13: an Ack of a strict subset of the claimed batch fails and changes
// nothing; the MySQL scheduler logs it at Error.
func TestRC649O13AckOfSubsetRollsBack(t *testing.T) {
	previous := common.Logger
	// InitLogger initializes the level common.Error reads (stdout only, as
	// other package tests do); the observer then replaces the logger.
	common.InitLogger("error", common.FileOutput{}, "")
	core, logs := observer.New(zapcore.ErrorLevel)
	common.Logger = zap.New(core)
	t.Cleanup(func() { common.Logger = previous })
	for _, o := range orderImpls(t) {
		t.Run(o.name, func(t *testing.T) {
			for _, d := range []string{"a", "b", "c"} {
				o.publish(t, d, EventTypeCompleted)
			}
			cr := o.claim(t)
			before := o.lease(t)
			_, err := o.sched.Ack(t.Context(), orderKB, cr.Token, cr.Entries[:2])
			backlog, inflight := o.queues(t)
			after := o.lease(t)
			if err == nil || len(inflight) != 3 || len(backlog) != 0 || after.state != before.state || after.owner != before.owner ||
				after.token != before.token || (after.expires == nil) != (before.expires == nil) ||
				(after.expires != nil && !after.expires.Equal(*before.expires)) {
				t.Errorf("Ack of 2 of 3 = %v; inflight %v, backlog %v, lease %+v (before %+v); want an error and nothing changed",
					err, inflight, backlog, after, before)
			}
			if !errors.Is(err, ErrAckIncomplete) {
				t.Errorf("Ack of 2 of 3 = %v, want ErrAckIncomplete", err)
			}
			if o.sql {
				if n := logs.FilterMessageSnippet("inflight not empty after ack").Len(); n != 1 {
					t.Errorf("Error log lines %q = %d, want 1 (%v)", "inflight not empty after ack", n, logs.All())
				}
			}
		})
	}
}

// --- sqlite-only cells: queue rows seeded at explicit positions ---

func seedQueue(t *testing.T, db *gorm.DB, model any, rows map[int64]string) {
	t.Helper()
	for pos, pair := range rows {
		doc, event, _ := strings.Cut(pair, "/")
		entry := entity.KnowledgeCompileEntry{DatasetID: orderKB, DocID: doc, EventType: event, QueuePosition: pos,
			Variants: []string{"wiki"}, TaskTypes: []string{}}
		var err error
		switch model.(type) {
		case *entity.KnowledgeCompileInflight:
			err = db.Create(&entity.KnowledgeCompileInflight{KnowledgeCompileEntry: entry}).Error
		default:
			err = db.Create(&entity.KnowledgeCompileBacklog{KnowledgeCompileEntry: entry}).Error
		}
		if err != nil {
			t.Fatalf("seed %T at %d: %v", model, pos, err)
		}
	}
	// A seeded backlog keeps the dataset's position counter at or above its
	// largest position, as the migration does for a real one. Every user seeds
	// the scheduling row first (seedExpiredLease); inflight rows do not move
	// the counter.
	if _, backlog := model.(*entity.KnowledgeCompileInflight); !backlog {
		var top int64
		for pos := range rows {
			top = max(top, pos)
		}
		if err := db.Model(&entity.KnowledgeCompileDataset{}).Where("dataset_id = ? AND last_queue_position < ?", orderKB, top).
			Update("last_queue_position", top).Error; err != nil {
			t.Fatalf("seed the position counter: %v", err)
		}
	}
}

func seedExpiredLease(t *testing.T, db *gorm.DB) {
	t.Helper()
	past := time.Now().Add(-time.Minute)
	if err := db.Create(&entity.KnowledgeCompileDataset{DatasetID: orderKB, TenantID: "tenant", ClaimOwner: "crashed",
		ClaimToken: "crashed-token", ClaimExpiresAt: &past, State: DatasetStateRunning}).Error; err != nil {
		t.Fatal(err)
	}
}

func docs(prefix string, n int) []string {
	out := make([]string, n)
	for i := range out {
		out[i] = fmt.Sprintf("%s%02d/%s", prefix, i+1, EventTypeCompleted)
	}
	return out
}

func seedOrdered(t *testing.T, db *gorm.DB, model any, first int64, entries []string) {
	t.Helper()
	rows := make(map[int64]string, len(entries))
	for i, e := range entries {
		rows[first+int64(i)] = e
	}
	seedQueue(t, db, model, rows)
}

func positions(t *testing.T, db *gorm.DB, table string) []int64 {
	t.Helper()
	var out []int64
	if err := db.Table(table).Where("dataset_id = ?", orderKB).Order("queue_position ASC").Pluck("queue_position", &out).Error; err != nil {
		t.Fatal(err)
	}
	return out
}

// O3: inflight at 5, 9, 10 (a repeated pair among them) and backlog at 3, 4;
// the fold through Claim keeps the three first in order, then the two, then a
// later publish.
func TestRC649O3FoldKeepsOrderAgainstLowerBacklog(t *testing.T) {
	s := newSQLTestScheduler(t)
	seedExpiredLease(t, s.db)
	seedQueue(t, s.db, &entity.KnowledgeCompileInflight{}, map[int64]string{5: del1, 9: "d2/" + string(EventTypeCompleted), 10: del1})
	seedQueue(t, s.db, &entity.KnowledgeCompileBacklog{}, map[int64]string{3: "b1/doc_completed", 4: "b2/doc_completed"})
	first, ok, err := s.Claim(t.Context(), orderKB)
	want := []string{del1, "d2/doc_completed", del1, "b1/doc_completed", "b2/doc_completed"}
	if err != nil || !ok || !slices.Equal(pairs(first.Entries), want) {
		t.Fatalf("Claim = %v (ok %v, err %v), want %v", pairs(first.Entries), ok, err, want)
	}
	if err := s.db.Model(&entity.KnowledgeCompileDataset{}).Where("dataset_id = ?", orderKB).
		Update("claim_expires_at", time.Now().Add(-time.Minute)).Error; err != nil {
		t.Fatal(err)
	}
	if err := s.Publish(t.Context(), "tenant", orderKB, "n1", "doc_completed", []string{"wiki"}, nil); err != nil {
		t.Fatal(err)
	}
	second, ok, err := s.Claim(t.Context(), orderKB)
	want = append(want, "n1/doc_completed")
	if err != nil || !ok || !slices.Equal(pairs(second.Entries), want) {
		t.Fatalf("second Claim = %v (ok %v, err %v), want %v", pairs(second.Entries), ok, err, want)
	}
	pos := positions(t, s.db, (entity.KnowledgeCompileInflight{}).TableName())
	for i := 1; i < len(pos); i++ {
		if pos[i] <= pos[i-1] {
			t.Errorf("inflight positions %v are not strictly increasing", pos)
		}
	}
}

// O6: 20 leftover rows (the first a delete) and 20 backlog rows (the last the
// same delete pair); the batch is 32, and the Ack leaves the other 8 with the
// trailing delete.
func TestRC649O6AckLeavesTrailingSamePairInBacklog(t *testing.T) {
	s := newSQLTestScheduler(t)
	seedExpiredLease(t, s.db)
	inflight := append([]string{del1}, docs("i", 19)...)
	backlog := append(docs("b", 19), del1)
	seedOrdered(t, s.db, &entity.KnowledgeCompileInflight{}, 1, inflight)
	seedOrdered(t, s.db, &entity.KnowledgeCompileBacklog{}, 21, backlog)
	cr, ok, err := s.Claim(t.Context(), orderKB)
	want := append(append([]string{}, inflight...), backlog[:12]...)
	if err != nil || !ok || !slices.Equal(pairs(cr.Entries), want) {
		t.Fatalf("Claim = %d entries %v (ok %v, err %v), want 32: %v", len(cr.Entries), pairs(cr.Entries), ok, err, want)
	}
	if _, err := s.Ack(t.Context(), orderKB, cr.Token, cr.Entries); err != nil {
		t.Fatalf("Ack: %v", err)
	}
	left := sqlQueue(t, s.db, (entity.KnowledgeCompileBacklog{}).TableName())
	if got := sqlQueue(t, s.db, (entity.KnowledgeCompileInflight{}).TableName()); len(got) != 0 || !slices.Equal(left, backlog[12:]) {
		t.Errorf("after the Ack inflight %v, backlog %v; want empty and %v", got, left, backlog[12:])
	}
}

// O7: 40 leftover rows and no backlog are claimed 32, then 8, in order.
func TestRC649O7LeftoverLongerThanABatch(t *testing.T) {
	s := newSQLTestScheduler(t)
	seedExpiredLease(t, s.db)
	all := docs("i", 40)
	seedOrdered(t, s.db, &entity.KnowledgeCompileInflight{}, 1, all)
	first, ok, err := s.Claim(t.Context(), orderKB)
	if err != nil || !ok || !slices.Equal(pairs(first.Entries), all[:32]) {
		t.Fatalf("first Claim = %v (ok %v, err %v), want the first 32", pairs(first.Entries), ok, err)
	}
	if _, err := s.Ack(t.Context(), orderKB, first.Token, first.Entries); err != nil {
		t.Fatalf("Ack: %v", err)
	}
	second, ok, err := s.Claim(t.Context(), orderKB)
	if err != nil || !ok || !slices.Equal(pairs(second.Entries), all[32:]) {
		t.Errorf("second Claim = %v (ok %v, err %v), want the last 8 %v", pairs(second.Entries), ok, err, all[32:])
	}
}

// O12: the inflight batch a restore takes over is retried before a newer entry.
func TestRC649O12RestoreLeaseFoldsToHead(t *testing.T) {
	db := openLeaseTestDB(t)
	s := newScheduler(db, nil, "worker", time.Minute)
	if err := s.Publish(t.Context(), "tenant", orderKB, "d1", string(EventTypeDeleted), []string{"wiki"}, nil); err != nil {
		t.Fatal(err)
	}
	if _, ok, err := s.Claim(t.Context(), orderKB); err != nil || !ok {
		t.Fatalf("fixture: Claim ok %v err %v", ok, err)
	}
	if err := s.Publish(t.Context(), "tenant", orderKB, "d1", string(EventTypeCompleted), []string{"wiki"}, nil); err != nil {
		t.Fatal(err)
	}
	token, err := BeginRestoreLease(t.Context(), orderKB, time.Minute)
	if err != nil {
		t.Fatalf("BeginRestoreLease: %v", err)
	}
	if err := EndRestoreLease(t.Context(), orderKB, token); err != nil {
		t.Fatalf("EndRestoreLease: %v", err)
	}
	cr, ok, err := s.Claim(t.Context(), orderKB)
	if want := []string{del1, comp1}; err != nil || !ok || !slices.Equal(pairs(cr.Entries), want) {
		t.Errorf("Claim after the restore = %v (ok %v, err %v), want %v", pairs(cr.Entries), ok, err, want)
	}
}

// FOLD-ABORT (§1 U2 failure state): the fold fails inside the claim
// transaction; nothing moves and the lease is not taken.
func TestRC649FoldAbortRollsBackTheClaim(t *testing.T) {
	s := newSQLTestScheduler(t)
	seedExpiredLease(t, s.db)
	seedQueue(t, s.db, &entity.KnowledgeCompileInflight{}, map[int64]string{1: del1})
	seedQueue(t, s.db, &entity.KnowledgeCompileBacklog{}, map[int64]string{2: comp1})
	failure := errors.New("inflight delete failed")
	if err := s.db.Callback().Delete().Before("gorm:delete").Register("rc649_fail_inflight_delete", func(tx *gorm.DB) {
		if tx.Statement.Table == (entity.KnowledgeCompileInflight{}).TableName() {
			tx.AddError(failure)
		}
	}); err != nil {
		t.Fatal(err)
	}
	if _, _, err := s.Claim(t.Context(), orderKB); !errors.Is(err, failure) {
		t.Errorf("Claim with a failing fold = %v, want %v", err, failure)
	}
	backlog := sqlQueue(t, s.db, (entity.KnowledgeCompileBacklog{}).TableName())
	inflight := sqlQueue(t, s.db, (entity.KnowledgeCompileInflight{}).TableName())
	row, err := s.loadRow(t.Context(), orderKB)
	if err != nil || !slices.Equal(backlog, []string{comp1}) || !slices.Equal(inflight, []string{del1}) || row.ClaimToken != "crashed-token" {
		t.Errorf("after the failed claim backlog %v, inflight %v, row %+v (err %v); want both untouched and the old token", backlog, inflight, row, err)
	}
}

// observeLogs replaces common.Logger with an observer at Info level for the
// test; the previous logger is restored in cleanup.
func observeLogs(t *testing.T) *observer.ObservedLogs {
	t.Helper()
	previous := common.Logger
	core, logs := observer.New(zapcore.InfoLevel)
	common.Logger = zap.New(core)
	t.Cleanup(func() { common.Logger = previous })
	return logs
}

// foldLog asserts exactly one line with msg at level, carrying the dataset and
// the folded count in countKey, and returns its fields.
func foldLog(t *testing.T, logs *observer.ObservedLogs, msg string, level zapcore.Level, countKey string, count int64) map[string]any {
	t.Helper()
	lines := logs.FilterMessage(msg).All()
	if len(lines) != 1 {
		t.Fatalf("log lines %q = %d, want 1 (%v)", msg, len(lines), logs.All())
	}
	fields := lines[0].ContextMap()
	if lines[0].Level != level || fields["dataset_id"] != orderKB || fields[countKey] != count {
		t.Errorf("log %q = level %v, fields %v; want level %v, dataset_id %q, %s %d", msg, lines[0].Level, fields, level, orderKB, countKey, count)
	}
	return fields
}

// F1 (U2 diff review r1): each path that folds leftover inflight entries logs
// the folded count once, and a fold that moved nothing logs nothing.
func TestRC649FoldLogsTheFoldedCount(t *testing.T) {
	const (
		claimMsg   = "knowledge_compile: claim folded unacked inflight entries to the backlog head"
		cancelMsg  = "knowledge_compile: cancel folded inflight entries to the backlog head"
		restoreMsg = "knowledge_compile: restore lease folded inflight entries to the backlog head"
	)
	t.Run("claim takes over an expired lease", func(t *testing.T) {
		o := sqlOrderImpl(t)
		logs := observeLogs(t)
		o.leftoverDelete(t)
		o.publish(t, "d1", EventTypeCompleted)
		o.claim(t)
		fields := foldLog(t, logs, claimMsg, zapcore.WarnLevel, "folded_entries", 1)
		if fields["tenant_id"] != "tenant" || fields["claim_attempts"] != int64(1) {
			t.Errorf("tenant_id = %v, claim_attempts = %v; want %q, 1", fields["tenant_id"], fields["claim_attempts"], "tenant")
		}
	})
	t.Run("cancel folds the live batch", func(t *testing.T) {
		s := newSQLTestScheduler(t)
		logs := observeLogs(t)
		for _, d := range []string{"a", "b"} {
			if err := s.Publish(t.Context(), "tenant", orderKB, d, string(EventTypeCompleted), []string{"wiki"}, nil); err != nil {
				t.Fatal(err)
			}
		}
		cr, ok, err := s.Claim(t.Context(), orderKB)
		if err != nil || !ok {
			t.Fatalf("fixture: Claim ok %v err %v", ok, err)
		}
		if err := s.CancelInflight(t.Context(), orderKB, cr.Token); err != nil {
			t.Fatalf("CancelInflight: %v", err)
		}
		foldLog(t, logs, cancelMsg, zapcore.InfoLevel, "folded_entries", 2)
		// A second cancel finds no live lease and folds nothing.
		if err := s.CancelInflight(t.Context(), orderKB, cr.Token); err != nil {
			t.Fatalf("second CancelInflight: %v", err)
		}
		if n := logs.FilterMessage(cancelMsg).Len(); n != 1 {
			t.Errorf("log lines %q after a cancel without a lease = %d, want still 1", cancelMsg, n)
		}
	})
	t.Run("restore takes over the inflight batch", func(t *testing.T) {
		db := openLeaseTestDB(t)
		s := newScheduler(db, nil, "worker", time.Minute)
		logs := observeLogs(t)
		if err := s.Publish(t.Context(), "tenant", orderKB, "d1", string(EventTypeDeleted), []string{"wiki"}, nil); err != nil {
			t.Fatal(err)
		}
		if _, ok, err := s.Claim(t.Context(), orderKB); err != nil || !ok {
			t.Fatalf("fixture: Claim ok %v err %v", ok, err)
		}
		token, err := BeginRestoreLease(t.Context(), orderKB, time.Minute)
		if err != nil {
			t.Fatalf("BeginRestoreLease: %v", err)
		}
		foldLog(t, logs, restoreMsg, zapcore.InfoLevel, "folded_entries", 1)
		if err := EndRestoreLease(t.Context(), orderKB, token); err != nil {
			t.Fatalf("EndRestoreLease: %v", err)
		}
		// A second restore finds no inflight entries and logs nothing more.
		token, err = BeginRestoreLease(t.Context(), orderKB, time.Minute)
		if err != nil {
			t.Fatalf("second BeginRestoreLease: %v", err)
		}
		if err := EndRestoreLease(t.Context(), orderKB, token); err != nil {
			t.Fatalf("second EndRestoreLease: %v", err)
		}
		if n := logs.FilterMessage(restoreMsg).Len(); n != 1 {
			t.Errorf("log lines %q after a restore with nothing in flight = %d, want still 1", restoreMsg, n)
		}
		// The claim of the folded batch is not a takeover of an expired lease.
		if _, ok, err := s.Claim(t.Context(), orderKB); err != nil || !ok {
			t.Fatalf("Claim after the restore ok %v err %v", ok, err)
		}
		if n := logs.FilterMessage(claimMsg).Len(); n != 0 {
			t.Errorf("log lines %q for a claim without leftover inflight = %d, want 0", claimMsg, n)
		}
	})
}
