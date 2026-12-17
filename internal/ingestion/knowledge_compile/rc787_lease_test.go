package knowledge_compile

import (
	"context"
	"errors"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/entity"
)

// RC-787 U1: the delete lease, its takeover matrix, the commit-time checks, the
// lease keeper, the wiki-dirty skip and the kc-row creation guard. The SQLite
// fixtures ignore FOR UPDATE and FOR SHARE: lock behaviour is pinned in the
// integration tier (rc787_*_mysql_integration_test.go).

func rc787Row(t *testing.T, db *gorm.DB, datasetID string) entity.KnowledgeCompileDataset {
	t.Helper()
	var row entity.KnowledgeCompileDataset
	if err := db.Where("dataset_id = ?", datasetID).First(&row).Error; err != nil {
		t.Fatalf("load the scheduling row of %s: %v", datasetID, err)
	}
	return row
}

func rc787Count(t *testing.T, db *gorm.DB, model any, datasetID string) int64 {
	t.Helper()
	var n int64
	if err := db.Model(model).Where("dataset_id = ?", datasetID).Count(&n).Error; err != nil {
		t.Fatalf("count %T of %s: %v", model, datasetID, err)
	}
	return n
}

// rc787Lapsed runs fn with the lease clock an hour in the past, so a lease taken
// inside it is already expired when the real clock is back: the lapse goes
// through the real begin path and no column is edited.
func rc787Lapsed(t *testing.T, fn func()) {
	t.Helper()
	previous := leaseNow
	leaseNow = func() time.Time { return time.Now().Add(-time.Hour) }
	defer func() { leaseNow = previous }()
	fn()
}

func rc787Inflight(t *testing.T, db *gorm.DB, datasetID string) {
	t.Helper()
	if err := db.Create(&entity.KnowledgeCompileInflight{KnowledgeCompileEntry: entity.KnowledgeCompileEntry{
		DatasetID: datasetID, DocID: "doc-inflight", QueuePosition: 1, EventType: "chunk",
		Variants: []string{}, TaskTypes: []string{},
	}}).Error; err != nil {
		t.Fatalf("seed an inflight entry: %v", err)
	}
}

// L1: a restore asks for a dataset under a live delete lease: busy, and the
// delete's token, owner and expiry are unchanged.
func TestRC787L1_RestoreOverALiveDeleteLeaseIsBusy(t *testing.T) {
	db := openLeaseTestDB(t)
	token, err := BeginDeleteLease(t.Context(), orderKB)
	if err != nil || token == "" {
		t.Fatalf("BeginDeleteLease = %q, %v", token, err)
	}
	before := rc787Row(t, db, orderKB)
	_, err = BeginRestoreLease(t.Context(), orderKB, time.Minute)
	if !errors.Is(err, ErrDatasetLeaseBusy) {
		t.Fatalf("BeginRestoreLease over a live delete lease = %v, want ErrDatasetLeaseBusy", err)
	}
	after := rc787Row(t, db, orderKB)
	if after.ClaimToken != token || after.ClaimOwner != before.ClaimOwner ||
		after.ClaimExpiresAt == nil || !after.ClaimExpiresAt.Equal(*before.ClaimExpiresAt) {
		t.Fatalf("the delete lease changed: before %q/%q/%v, after %q/%q/%v",
			before.ClaimToken, before.ClaimOwner, before.ClaimExpiresAt, after.ClaimToken, after.ClaimOwner, after.ClaimExpiresAt)
	}
}

// L2: a restore over a live restore takes it over, as before.
func TestRC787L2_RestoreOverALiveRestoreLeaseTakesIt(t *testing.T) {
	db := openLeaseTestDB(t)
	first, err := BeginRestoreLease(t.Context(), orderKB, time.Minute)
	if err != nil || first == "" {
		t.Fatalf("first BeginRestoreLease = %q, %v", first, err)
	}
	second, err := BeginRestoreLease(t.Context(), orderKB, time.Minute)
	if err != nil || second == "" || second == first {
		t.Fatalf("second BeginRestoreLease = %q (first %q), %v; want a new token", second, first, err)
	}
	row := rc787Row(t, db, orderKB)
	if row.ClaimToken != second || row.ClaimOwner != RestoreLeaseOwnerPrefix+second {
		t.Fatalf("row after the takeover: %q/%q, want the second restore's", row.ClaimToken, row.ClaimOwner)
	}
}

// L3: the busy answer matches errors.Is(err, ErrRestoreLeaseBusy), and the two
// names are one error.
func TestRC787L3_RestoreLeaseBusyIsTheDatasetLeaseBusy(t *testing.T) {
	if ErrRestoreLeaseBusy != ErrDatasetLeaseBusy {
		t.Fatal("ErrRestoreLeaseBusy is not ErrDatasetLeaseBusy")
	}
	openLeaseTestDB(t)
	if _, err := BeginDeleteLease(t.Context(), orderKB); err != nil {
		t.Fatal(err)
	}
	_, err := BeginRestoreLease(t.Context(), orderKB, time.Minute)
	if !errors.Is(err, ErrRestoreLeaseBusy) {
		t.Fatalf("busy restore = %v, want errors.Is ErrRestoreLeaseBusy", err)
	}
}

// L4: WithDatasetLock and Consumer.withWriteLock on a missing row with a refusing
// fn leave no row: the insert rolls back with the refusal.
func TestRC787L4_WithDatasetLockOnAMissingRowLeavesNoRow(t *testing.T) {
	s := newSQLTestScheduler(t)
	const missing = "kb-missing"
	err := s.WithDatasetLock(t.Context(), missing, func(string) error { return errClaimSuperseded })
	if !errors.Is(err, errClaimSuperseded) {
		t.Fatalf("WithDatasetLock = %v, want the refusal of fn", err)
	}
	if n := rc787Count(t, s.db, &entity.KnowledgeCompileDataset{}, missing); n != 0 {
		t.Fatalf("scheduling rows after a refused WithDatasetLock = %d, want 0", n)
	}
	c := &Consumer{scheduler: s}
	err = c.withWriteLock(t.Context(), missing, "token", func() error {
		t.Error("fn ran under a token the missing row cannot hold")
		return nil
	})
	if !errors.Is(err, errClaimSuperseded) {
		t.Fatalf("withWriteLock = %v, want errClaimSuperseded", err)
	}
	if n := rc787Count(t, s.db, &entity.KnowledgeCompileDataset{}, missing); n != 0 {
		t.Fatalf("scheduling rows after a refused withWriteLock = %d, want 0", n)
	}
}

// L5: the delete takeover matrix. None, expired and compile-worker leases are
// taken (the worker's inflight folded); a live restore or delete lease is busy
// with nothing changed.
func TestRC787L5_DeleteLeaseTakeoverMatrix(t *testing.T) {
	type setup func(t *testing.T, db *gorm.DB)
	cases := []struct {
		name    string
		setup   setup
		busy    bool
		inflght int64
		backlog int64
	}{
		{name: "no row", setup: func(*testing.T, *gorm.DB) {}},
		{name: "expired restore", setup: func(t *testing.T, _ *gorm.DB) {
			rc787Lapsed(t, func() {
				if _, err := BeginRestoreLease(t.Context(), orderKB, time.Minute); err != nil {
					t.Fatal(err)
				}
			})
		}},
		{name: "expired delete", setup: func(t *testing.T, _ *gorm.DB) {
			rc787Lapsed(t, func() {
				if _, err := BeginDeleteLease(t.Context(), orderKB); err != nil {
					t.Fatal(err)
				}
			})
		}},
		{name: "live compile worker", backlog: 1, setup: func(t *testing.T, db *gorm.DB) {
			s := newScheduler(db, nil, "worker", time.Minute)
			if err := s.Publish(t.Context(), "tenant", orderKB, "d1", string(EventTypeCompleted), []string{"wiki"}, nil); err != nil {
				t.Fatal(err)
			}
			if _, ok, err := s.Claim(t.Context(), orderKB); err != nil || !ok {
				t.Fatalf("fixture: Claim ok %v err %v", ok, err)
			}
			if n := rc787Count(t, db, &entity.KnowledgeCompileInflight{}, orderKB); n != 1 {
				t.Fatalf("fixture: inflight = %d, want 1", n)
			}
		}},
		{name: "live restore", busy: true, inflght: 1, setup: func(t *testing.T, db *gorm.DB) {
			if _, err := BeginRestoreLease(t.Context(), orderKB, time.Minute); err != nil {
				t.Fatal(err)
			}
			rc787Inflight(t, db, orderKB)
		}},
		{name: "live delete", busy: true, inflght: 1, setup: func(t *testing.T, db *gorm.DB) {
			if _, err := BeginDeleteLease(t.Context(), orderKB); err != nil {
				t.Fatal(err)
			}
			rc787Inflight(t, db, orderKB)
		}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			db := openLeaseTestDB(t)
			tc.setup(t, db)
			var before entity.KnowledgeCompileDataset
			_ = db.Where("dataset_id = ?", orderKB).First(&before).Error
			token, err := BeginDeleteLease(t.Context(), orderKB)
			row := rc787Row(t, db, orderKB)
			if tc.busy {
				if !errors.Is(err, ErrDatasetLeaseBusy) || token != "" {
					t.Fatalf("BeginDeleteLease = %q, %v; want busy", token, err)
				}
				if row.ClaimToken != before.ClaimToken || row.ClaimOwner != before.ClaimOwner ||
					row.ClaimExpiresAt == nil || !row.ClaimExpiresAt.Equal(*before.ClaimExpiresAt) {
					t.Fatalf("a busy delete changed the row: before %+v, after %+v", before, row)
				}
			} else {
				if err != nil || token == "" {
					t.Fatalf("BeginDeleteLease = %q, %v; want a lease", token, err)
				}
				if row.ClaimToken != token || row.ClaimOwner != DeleteLeaseOwnerPrefix+token ||
					row.ClaimExpiresAt == nil || !row.ClaimExpiresAt.After(time.Now()) {
					t.Fatalf("row after the take: %q/%q/%v", row.ClaimToken, row.ClaimOwner, row.ClaimExpiresAt)
				}
			}
			if n := rc787Count(t, db, &entity.KnowledgeCompileInflight{}, orderKB); n != tc.inflght {
				t.Errorf("inflight after the call = %d, want %d", n, tc.inflght)
			}
			if n := rc787Count(t, db, &entity.KnowledgeCompileBacklog{}, orderKB); n != tc.backlog {
				t.Errorf("backlog after the call = %d, want %d", n, tc.backlog)
			}
		})
	}
}

// C1: CheckDatasetLeaseTx passes a matching live lease and refuses a changed
// token, a NULL or lapsed expiry and a missing row with ErrDatasetLeaseLost.
func TestRC787C1_CheckDatasetLeaseTx(t *testing.T) {
	db := openLeaseTestDB(t)
	check := func(datasetID, token string) error {
		return db.Transaction(func(tx *gorm.DB) error { return CheckDatasetLeaseTx(tx, datasetID, token) })
	}
	token, err := BeginDeleteLease(t.Context(), orderKB)
	if err != nil {
		t.Fatal(err)
	}
	if err := check(orderKB, token); err != nil {
		t.Fatalf("a matching live lease = %v, want nil", err)
	}
	if err := check(orderKB, "other-token"); !errors.Is(err, ErrDatasetLeaseLost) {
		t.Errorf("a different token = %v, want ErrDatasetLeaseLost", err)
	}
	if err := check("kb-missing", token); !errors.Is(err, ErrDatasetLeaseLost) {
		t.Errorf("a missing row = %v, want ErrDatasetLeaseLost", err)
	}
	if err := db.Model(&entity.KnowledgeCompileDataset{}).Where("dataset_id = ?", orderKB).
		UpdateColumn("claim_expires_at", gorm.Expr("NULL")).Error; err != nil {
		t.Fatal(err)
	}
	if err := check(orderKB, token); !errors.Is(err, ErrDatasetLeaseLost) {
		t.Errorf("a NULL expiry = %v, want ErrDatasetLeaseLost", err)
	}
	var lapsed string
	rc787Lapsed(t, func() {
		var err error
		if lapsed, err = BeginDeleteLease(t.Context(), orderKB); err != nil {
			t.Fatal(err)
		}
	})
	if err := check(orderKB, lapsed); !errors.Is(err, ErrDatasetLeaseLost) {
		t.Errorf("an expired lease = %v, want ErrDatasetLeaseLost", err)
	}
}

// C2: LockWikiDirtyForDeleteTx refuses a running row under a live claim, returns
// the keys of pending and expired-running rows of the set only, and an empty set
// returns nothing.
func TestRC787C2_LockWikiDirtyForDeleteTx(t *testing.T) {
	db := openLeaseTestDB(t)
	if err := db.AutoMigrate(&entity.WikiDocumentDirty{}); err != nil {
		t.Fatal(err)
	}
	now := time.Now()
	live, past := now.Add(time.Hour), now.Add(-time.Hour)
	add := func(doc, dataset, state string, expires *time.Time) {
		t.Helper()
		if err := db.Create(&entity.WikiDocumentDirty{DocumentID: doc, DatasetID: dataset, TenantID: "tenant",
			AffectedChunkIDs: "[]", RunAfter: past, State: state, ClaimExpiresAt: expires}).Error; err != nil {
			t.Fatal(err)
		}
	}
	add("a-pending", "ds-a", entity.WikiDirtyStatePending, nil)
	add("a-expired", "ds-a", entity.WikiDirtyStateRunning, &past)
	add("b-running-live", "ds-b", entity.WikiDirtyStateRunning, &live)
	lock := func(ids ...string) ([]string, error) {
		var keys []string
		err := db.Transaction(func(tx *gorm.DB) error {
			var err error
			keys, err = LockWikiDirtyForDeleteTx(tx, ids)
			return err
		})
		return keys, err
	}
	keys, err := lock("ds-a")
	if err != nil || strings.Join(keys, ",") != "a-expired,a-pending" {
		t.Fatalf("pending and expired rows of ds-a: keys %v, err %v; want a-expired,a-pending (ds-b's row not returned)", keys, err)
	}
	if keys, err := lock(); err != nil || keys != nil {
		t.Fatalf("an empty set: keys %v, err %v; want nil, nil", keys, err)
	}
	add("a-running-live", "ds-a", entity.WikiDirtyStateRunning, &live)
	if _, err := lock("ds-a"); !errors.Is(err, ErrDatasetLeaseLost) {
		t.Fatalf("a running row under a live claim = %v, want ErrDatasetLeaseLost", err)
	}
	if _, err := lock("ds-a", "ds-b"); !errors.Is(err, ErrDatasetLeaseLost) {
		t.Fatalf("both datasets = %v, want ErrDatasetLeaseLost", err)
	}
}

// keeperRig is a keeper whose touch and end functions are seams, so the tests
// bound time without a sub-second TTL against the database.
func keeperRig(t *testing.T, ttl, interval time.Duration) (*DeleteLeaseKeeper, context.Context) {
	t.Helper()
	k, leaseCtx := NewDeleteLeaseKeeper(t.Context())
	k.ttl, k.interval, k.backoff = ttl, interval, 10*time.Millisecond
	k.end = func(context.Context, string, string) error { return nil }
	t.Cleanup(func() { _ = k.Release(context.Background()) })
	return k, leaseCtx
}

func rc787WaitDone(t *testing.T, ctx context.Context, within time.Duration, what string) {
	t.Helper()
	select {
	case <-ctx.Done():
	case <-time.After(within):
		t.Fatalf("%s: the lease context was not cancelled within %v", what, within)
	}
}

// K2: a lease lapsed through the real begin path (clock seam, not a column
// edit), then Finish: ErrDatasetLeaseLost, and the expiry is not re-armed.
func TestRC787K2_FinishRefusesALapsedLeaseAndDoesNotRearmIt(t *testing.T) {
	db := openLeaseTestDB(t)
	var token string
	rc787Lapsed(t, func() {
		var err error
		if token, err = beginDatasetLease(t.Context(), orderKB, DeleteLeaseOwnerPrefix, 10*time.Second); err != nil {
			t.Fatal(err)
		}
	})
	before := rc787Row(t, db, orderKB)
	if before.ClaimExpiresAt == nil || before.ClaimExpiresAt.After(time.Now()) {
		t.Fatalf("fixture: the lease is not lapsed: %v", before.ClaimExpiresAt)
	}
	k, _ := NewDeleteLeaseKeeper(t.Context())
	k.Add(orderKB, token)
	err := k.Finish(t.Context())
	if !errors.Is(err, ErrDatasetLeaseLost) {
		t.Fatalf("Finish over a lapsed lease = %v, want ErrDatasetLeaseLost", err)
	}
	after := rc787Row(t, db, orderKB)
	if after.ClaimExpiresAt == nil || !after.ClaimExpiresAt.Equal(*before.ClaimExpiresAt) {
		t.Fatalf("the lapsed expiry was re-armed: %v -> %v", before.ClaimExpiresAt, after.ClaimExpiresAt)
	}
	_ = k.Release(t.Context())
}

// K3: the tick goroutine finds a lapsed lease: leaseCtx is cancelled with the
// cause ErrDatasetLeaseLost, and the lease is not re-armed.
func TestRC787K3_TickCancelsOnALapsedLease(t *testing.T) {
	db := openLeaseTestDB(t)
	var token string
	rc787Lapsed(t, func() {
		var err error
		if token, err = beginDatasetLease(t.Context(), orderKB, DeleteLeaseOwnerPrefix, 10*time.Second); err != nil {
			t.Fatal(err)
		}
	})
	before := rc787Row(t, db, orderKB)
	k, leaseCtx := NewDeleteLeaseKeeper(t.Context())
	k.interval = time.Second
	k.end = func(context.Context, string, string) error { return nil }
	t.Cleanup(func() { _ = k.Release(context.Background()) })
	k.Add(orderKB, token)
	rc787WaitDone(t, leaseCtx, 10*time.Second, "a lapsed lease")
	if cause := context.Cause(leaseCtx); !errors.Is(cause, ErrDatasetLeaseLost) {
		t.Fatalf("cause = %v, want ErrDatasetLeaseLost", cause)
	}
	after := rc787Row(t, db, orderKB)
	if after.ClaimExpiresAt == nil || !after.ClaimExpiresAt.Equal(*before.ClaimExpiresAt) {
		t.Fatalf("the lapsed expiry was re-armed: %v -> %v", before.ClaimExpiresAt, after.ClaimExpiresAt)
	}
}

// K4: a touch that hangs cannot let the lease lapse uncancelled: the independent
// timer cancels leaseCtx with ErrDatasetLeaseLost before the expiry.
func TestRC787K4_HungTouchIsCancelledByTheExpiryTimer(t *testing.T) {
	const ttl = 1200 * time.Millisecond
	k, leaseCtx := keeperRig(t, ttl, 20*time.Millisecond)
	release := make(chan struct{})
	t.Cleanup(func() { close(release) })
	k.touch = func(context.Context, string, string, time.Duration) (time.Time, bool, error) {
		<-release
		return time.Time{}, false, errors.New("released")
	}
	started := time.Now()
	k.Add("ds-hung", "token")
	rc787WaitDone(t, leaseCtx, 5*time.Second, "a hung touch")
	if elapsed := time.Since(started); elapsed >= ttl {
		t.Errorf("cancelled after %v, want before the expiry %v", elapsed, ttl)
	}
	if cause := context.Cause(leaseCtx); !errors.Is(cause, ErrDatasetLeaseLost) {
		t.Fatalf("cause = %v, want ErrDatasetLeaseLost", cause)
	}
}

// K5: after Finish no touch runs and the goroutine has exited.
func TestRC787K5_FinishStopsTheTicks(t *testing.T) {
	k, _ := keeperRig(t, RestoreLeaseTTL, 20*time.Millisecond)
	var calls atomic.Int64
	var finished atomic.Bool
	k.touch = func(context.Context, string, string, time.Duration) (time.Time, bool, error) {
		if finished.Load() {
			t.Error("a touch ran after Finish returned")
		}
		calls.Add(1)
		return time.Now().Add(RestoreLeaseTTL), true, nil
	}
	k.Add("ds-5", "token")
	deadline := time.Now().Add(5 * time.Second)
	for calls.Load() < 2 {
		if time.Now().After(deadline) {
			t.Fatal("the keeper did not tick")
		}
		time.Sleep(5 * time.Millisecond)
	}
	if err := k.Finish(t.Context()); err != nil {
		t.Fatalf("Finish = %v", err)
	}
	finished.Store(true)
	settled := calls.Load()
	time.Sleep(250 * time.Millisecond)
	if n := calls.Load(); n != settled {
		t.Fatalf("touches after Finish: %d -> %d", settled, n)
	}
	select {
	case <-k.done:
	default:
		t.Fatal("the tick goroutine is still running after Finish")
	}
}

// K7: an expiry callback already running when halt stops the timers must not
// cancel leaseCtx after Finish returned nil. Control: before halt it cancels.
func TestRC787K7_ExpiryAfterHaltDoesNotCancelTheLeaseContext(t *testing.T) {
	newKeeper := func() (*DeleteLeaseKeeper, context.Context) {
		k, ctx := keeperRig(t, RestoreLeaseTTL, time.Hour)
		k.touch = func(context.Context, string, string, time.Duration) (time.Time, bool, error) {
			return time.Now().Add(RestoreLeaseTTL), true, nil
		}
		k.Add("ds-7", "token")
		return k, ctx
	}

	ctl, ctlCtx := newKeeper()
	ctl.expire("ds-7")
	if cause := context.Cause(ctlCtx); !errors.Is(cause, ErrDatasetLeaseLost) {
		t.Fatalf("control: expire before halt: cause = %v, want ErrDatasetLeaseLost", cause)
	}

	k, leaseCtx := newKeeper()
	if err := k.Finish(t.Context()); err != nil {
		t.Fatalf("Finish = %v", err)
	}
	k.expire("ds-7")
	if cause := context.Cause(leaseCtx); cause != nil {
		t.Fatalf("expire after halt cancelled the lease context: %v", cause)
	}
}

// K6: Release with a cancelled parent still ends every registered lease.
func TestRC787K6_ReleaseEndsLeasesAfterTheParentIsCancelled(t *testing.T) {
	db := openLeaseTestDB(t)
	if err := db.Create(&entity.Knowledgebase{ID: "kb-2", TenantID: "tenant", Name: "kb-2", EmbdID: "embd", CreatedBy: "tenant"}).Error; err != nil {
		t.Fatal(err)
	}
	parent, cancel := context.WithCancel(t.Context())
	k, _ := NewDeleteLeaseKeeper(parent)
	for _, ds := range []string{orderKB, "kb-2"} {
		token, err := BeginDeleteLease(t.Context(), ds)
		if err != nil || token == "" {
			t.Fatalf("BeginDeleteLease(%s) = %q, %v", ds, token, err)
		}
		k.Add(ds, token)
	}
	cancel()
	_ = k.Release(parent)
	for _, ds := range []string{orderKB, "kb-2"} {
		if row := rc787Row(t, db, ds); row.ClaimToken != "" || row.ClaimOwner != "" || row.ClaimExpiresAt != nil {
			t.Errorf("the lease of %s is still held after Release: %q/%q/%v", ds, row.ClaimToken, row.ClaimOwner, row.ClaimExpiresAt)
		}
	}
}

// D10b: a touch that fails with a database error is retried and one error does
// not cancel; a run of errors cancels only past the last confirmed expiry minus
// a sixth of the TTL.
func TestRC787D10b_TouchErrorsAreRetriedAndCancelPastTheMargin(t *testing.T) {
	const ttl = 1200 * time.Millisecond
	t.Run("one error then success", func(t *testing.T) {
		k, leaseCtx := keeperRig(t, ttl, 30*time.Millisecond)
		var calls atomic.Int64
		k.touch = func(context.Context, string, string, time.Duration) (time.Time, bool, error) {
			if calls.Add(1) == 1 {
				return time.Time{}, false, errors.New("database is down")
			}
			return time.Now().Add(ttl), true, nil
		}
		k.Add("ds-d", "token")
		time.Sleep(400 * time.Millisecond)
		if cause := context.Cause(leaseCtx); cause != nil {
			t.Fatalf("one touch error cancelled the lease context: %v", cause)
		}
		if n := calls.Load(); n < 2 {
			t.Fatalf("touch calls = %d, want the failed one retried", n)
		}
	})
	t.Run("errors until the margin", func(t *testing.T) {
		k, leaseCtx := keeperRig(t, ttl, 30*time.Millisecond)
		k.touch = func(context.Context, string, string, time.Duration) (time.Time, bool, error) {
			return time.Time{}, false, errors.New("database is down")
		}
		started := time.Now()
		k.Add("ds-d", "token")
		time.Sleep(400 * time.Millisecond)
		if cause := context.Cause(leaseCtx); cause != nil {
			t.Fatalf("cancelled after 400ms of errors, before the margin: %v", cause)
		}
		rc787WaitDone(t, leaseCtx, 5*time.Second, "touch errors past the margin")
		if elapsed := time.Since(started); elapsed < 700*time.Millisecond || elapsed >= ttl {
			t.Errorf("cancelled after %v, want in [700ms, %v)", elapsed, ttl)
		}
		if cause := context.Cause(leaseCtx); !errors.Is(cause, ErrDatasetLeaseLost) {
			t.Fatalf("cause = %v, want ErrDatasetLeaseLost", cause)
		}
	})
}

// W1: the dirty claim skips a pending row of a dataset under a live delete lease,
// and still under a live restore lease.
func TestRC787W1_ClaimWikiDirtySkipsADatasetUnderADeleteOrRestoreLease(t *testing.T) {
	for _, tc := range []struct {
		name  string
		begin func(t *testing.T) string
	}{
		{"delete", func(t *testing.T) string {
			token, err := BeginDeleteLease(t.Context(), orderKB)
			if err != nil {
				t.Fatal(err)
			}
			return token
		}},
		{"restore", func(t *testing.T) string {
			token, err := BeginRestoreLease(t.Context(), orderKB, time.Minute)
			if err != nil {
				t.Fatal(err)
			}
			return token
		}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			db := openLeaseTestDB(t)
			if err := db.AutoMigrate(&entity.WikiDocumentDirty{}); err != nil {
				t.Fatal(err)
			}
			if err := db.Create(&entity.WikiDocumentDirty{DocumentID: "doc-a", DatasetID: orderKB, TenantID: "tenant",
				AffectedChunkIDs: "[]", State: entity.WikiDirtyStatePending, RunAfter: time.Now().Add(-time.Minute)}).Error; err != nil {
				t.Fatal(err)
			}
			tc.begin(t)
			if _, claimed, err := claimWikiDirty(t.Context(), db, "worker"); err != nil || claimed {
				t.Fatalf("claimWikiDirty under a %s lease: claimed %v, err %v; want skipped", tc.name, claimed, err)
			}
		})
	}
}

// G1: a publish to a dataset without a knowledgebase row creates no scheduling
// row, no backlog entry and sends no notify, and returns nil. A dataset with the
// row publishes as before.
func TestRC787G1_PublishWithoutAKnowledgebaseRowCreatesNothing(t *testing.T) {
	s := newSQLTestScheduler(t)
	queue := &recordingQueue{}
	s.mq = queue
	const gone = "kb-gone"
	if err := s.Publish(t.Context(), "tenant", gone, "d1", string(EventTypeCompleted), []string{"wiki"}, nil); err != nil {
		t.Fatalf("Publish without a knowledgebase row = %v, want nil", err)
	}
	if n := rc787Count(t, s.db, &entity.KnowledgeCompileDataset{}, gone); n != 0 {
		t.Errorf("scheduling rows = %d, want 0", n)
	}
	if n := rc787Count(t, s.db, &entity.KnowledgeCompileBacklog{}, gone); n != 0 {
		t.Errorf("backlog entries = %d, want 0", n)
	}
	if n := queue.count(); n != 0 {
		t.Errorf("notifies = %d, want 0", n)
	}
	if err := s.Publish(t.Context(), "tenant", "kb", "d1", string(EventTypeCompleted), []string{"wiki"}, nil); err != nil {
		t.Fatal(err)
	}
	assertSQLQueueCounts(t, s, "kb", 1, 0)
	if n := queue.count(); n != 1 {
		t.Errorf("notifies after a publish with the row = %d, want 1", n)
	}
}

// G2: EnsureScheduled without a knowledgebase row creates no scheduling row.
func TestRC787G2_EnsureScheduledWithoutAKnowledgebaseRowCreatesNothing(t *testing.T) {
	s := newSQLTestScheduler(t)
	if err := s.EnsureScheduled(t.Context(), "tenant", "kb-gone"); err != nil {
		t.Fatalf("EnsureScheduled without a knowledgebase row = %v, want nil", err)
	}
	if n := rc787Count(t, s.db, &entity.KnowledgeCompileDataset{}, "kb-gone"); n != 0 {
		t.Errorf("scheduling rows = %d, want 0", n)
	}
	if err := s.EnsureScheduled(t.Context(), "tenant", "kb"); err != nil {
		t.Fatal(err)
	}
	if n := rc787Count(t, s.db, &entity.KnowledgeCompileDataset{}, "kb"); n != 1 {
		t.Errorf("scheduling rows with the knowledgebase row = %d, want 1", n)
	}
}

// recordingQueue counts the worker wake-ups the scheduler sends.
type recordingQueue struct {
	failingNotifyQueue
	mu sync.Mutex
	n  int
}

func (q *recordingQueue) PublishKnowledgeCompile(string, []byte) error {
	q.mu.Lock()
	defer q.mu.Unlock()
	q.n++
	return nil
}

func (q *recordingQueue) count() int {
	q.mu.Lock()
	defer q.mu.Unlock()
	return q.n
}

// L6: a take for a dataset with no scheduling row and no knowledgebase row
// answers ErrDatasetGone with no token and creates no scheduling row, for both
// operations.
func TestRC787L6_TakeForAGoneDatasetCreatesNoSchedulingRow(t *testing.T) {
	db := openLeaseTestDB(t)
	const gone = "kb-gone"
	takes := map[string]func() (string, error){
		"delete":  func() (string, error) { return BeginDeleteLease(t.Context(), gone) },
		"restore": func() (string, error) { return BeginRestoreLease(t.Context(), gone, time.Minute) },
	}
	for name, take := range takes {
		token, err := take()
		if !errors.Is(err, ErrDatasetGone) || token != "" {
			t.Fatalf("%s take for a gone dataset = %q, %v; want an empty token and ErrDatasetGone", name, token, err)
		}
		if n := rc787Count(t, db, &entity.KnowledgeCompileDataset{}, gone); n != 0 {
			t.Fatalf("scheduling rows after the %s take = %d, want 0", name, n)
		}
	}
}
