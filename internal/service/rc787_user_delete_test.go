package service

import (
	"context"
	"errors"
	"strings"
	"testing"
	"time"

	mysqldriver "github.com/go-sql-driver/mysql"
	"gorm.io/gorm"

	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
)

// RC-787 U3: the user delete takes a delete lease on every dataset it removes,
// keeps it while the external steps run, confirms it once before the row
// transaction, and checks it again inside every attempt of that transaction.
// Input shapes (kc row state when the delete starts, and the lease's fate before
// the commit) against the code paths:
//
//	shape                          take  keeper  Finish  attempt checks  release
//	no row, idle, pending, failed  U1-U3,U7  U10k  U10    U10a, UR        U11a/b, U12
//	live worker, expired worker    U4, U6    -     -      -               -
//	live restore / delete lease    U8, U9    -     -      -               U8
//	lapse after Finish (3 claims)  -         -     -      U10cF/P/R       -
//	live running dirty row         -         -     -      W8, W8b         -

func rc787uLater() *time.Time   { at := time.Now().Add(time.Hour); return &at }
func rc787uEarlier() *time.Time { at := time.Now().Add(-time.Hour); return &at }

// U1: a dataset without a scheduling row gets a delete lease on a created row,
// and the row is deleted with the dataset.
func TestRC787U1_NoSchedulingRowIsLeasedThenDeleted(t *testing.T) {
	env := rc787uNew(t, "kb-1")
	var leased entity.KnowledgeCompileDataset
	userDeleteLeasedSeam = func() error {
		leased = env.row("kb-1")
		return nil
	}
	if err := env.run(); err != nil {
		t.Fatalf("DeleteTx: %v", err)
	}
	if !strings.HasPrefix(leased.ClaimOwner, knowledge_compile.DeleteLeaseOwnerPrefix) || leased.ClaimToken == "" {
		t.Fatalf("scheduling row in the seam: owner %q token %q, want a delete lease", leased.ClaimOwner, leased.ClaimToken)
	}
	env.assertGone()
}

// U2: an idle or completed row is leased and deleted.
func TestRC787U2_IdleAndCompletedRowsAreLeasedThenDeleted(t *testing.T) {
	env := rc787uNew(t, "kb-1", "kb-2")
	env.kcRow("kb-1", nil)
	env.kcRow("kb-2", func(r *entity.KnowledgeCompileDataset) { r.State = entity.DatasetStateCompleted })
	owners := map[string]string{}
	userDeleteLeasedSeam = func() error {
		for _, kb := range env.kbs {
			owners[kb] = env.row(kb).ClaimOwner
		}
		return nil
	}
	if err := env.run(); err != nil {
		t.Fatalf("DeleteTx: %v", err)
	}
	for kb, owner := range owners {
		if !strings.HasPrefix(owner, knowledge_compile.DeleteLeaseOwnerPrefix) {
			t.Fatalf("%s owner in the seam = %q, want a delete lease", kb, owner)
		}
	}
	env.assertGone()
}

// U3: a pending row with a backlog cannot be claimed while the delete holds it,
// and its queue is deleted with it.
func TestRC787U3_PendingRowWithBacklogIsNotClaimableDuringTheDelete(t *testing.T) {
	env := rc787uNew(t, "kb-1")
	env.pendingWithBacklog("kb-1")
	var tryClaimed, claimed bool
	userDeleteLeasedSeam = func() error {
		_, tryClaimed, _ = env.claimer.TryClaim(t.Context())
		_, claimed, _ = env.claimer.Claim(t.Context(), "kb-1")
		return nil
	}
	if err := env.run(); err != nil {
		t.Fatalf("DeleteTx: %v", err)
	}
	if tryClaimed || claimed {
		t.Fatalf("a worker acquired the dataset under the delete lease: TryClaim %v, Claim %v", tryClaimed, claimed)
	}
	env.assertGone()
}

// U4: a live worker lease is taken over: the worker's in-flight batch is folded
// back, and its next write fence sees another token.
func TestRC787U4_LiveWorkerLeaseIsTakenOver(t *testing.T) {
	env := rc787uNew(t, "kb-1")
	env.kcRow("kb-1", func(r *entity.KnowledgeCompileDataset) {
		r.State, r.ClaimOwner, r.ClaimToken, r.ClaimExpiresAt = entity.DatasetStateRunning, "worker-a", "tok-a", rc787uLater()
	})
	env.inflight("kb-1", "doc-in-flight", 1)
	var seen string
	var inflight, backlog int64
	userDeleteLeasedSeam = func() error {
		if err := env.claimer.WithDatasetLock(t.Context(), "kb-1", func(token string) error { seen = token; return nil }); err != nil {
			return err
		}
		inflight = env.count(&entity.KnowledgeCompileInflight{}, "dataset_id = ?", "kb-1")
		backlog = env.count(&entity.KnowledgeCompileBacklog{}, "dataset_id = ?", "kb-1")
		return nil
	}
	if err := env.run(); err != nil {
		t.Fatalf("DeleteTx: %v", err)
	}
	if seen == "" || seen == "tok-a" {
		t.Fatalf("the worker's write fence read token %q, want another holder's than tok-a", seen)
	}
	if inflight != 0 || backlog != 1 {
		t.Fatalf("queues in the seam: inflight %d, backlog %d, want the batch folded back (0, 1)", inflight, backlog)
	}
	env.assertGone()
}

// U6: an expired worker lease with its token still set is taken over.
func TestRC787U6_ExpiredWorkerLeaseIsTakenOver(t *testing.T) {
	env := rc787uNew(t, "kb-1")
	env.kcRow("kb-1", func(r *entity.KnowledgeCompileDataset) {
		r.State, r.ClaimOwner, r.ClaimToken, r.ClaimExpiresAt = entity.DatasetStateRunning, "worker-a", "tok-old", rc787uEarlier()
	})
	var leased entity.KnowledgeCompileDataset
	userDeleteLeasedSeam = func() error { leased = env.row("kb-1"); return nil }
	if err := env.run(); err != nil {
		t.Fatalf("DeleteTx: %v", err)
	}
	if leased.ClaimToken == "tok-old" || !strings.HasPrefix(leased.ClaimOwner, knowledge_compile.DeleteLeaseOwnerPrefix) {
		t.Fatalf("row in the seam: owner %q token %q, want the delete's lease over tok-old", leased.ClaimOwner, leased.ClaimToken)
	}
	env.assertGone()
}

// U7: a failed row stays failed while leased, and is deleted.
func TestRC787U7_FailedRowStaysFailedUnderTheLease(t *testing.T) {
	env := rc787uNew(t, "kb-1")
	env.kcRow("kb-1", func(r *entity.KnowledgeCompileDataset) { r.State = entity.DatasetStateFailed })
	var leased entity.KnowledgeCompileDataset
	userDeleteLeasedSeam = func() error { leased = env.row("kb-1"); return nil }
	if err := env.run(); err != nil {
		t.Fatalf("DeleteTx: %v", err)
	}
	if leased.State != entity.DatasetStateFailed || !strings.HasPrefix(leased.ClaimOwner, knowledge_compile.DeleteLeaseOwnerPrefix) {
		t.Fatalf("row in the seam: state %q owner %q, want failed under a delete lease", leased.State, leased.ClaimOwner)
	}
	env.assertGone()
}

// rc787uBusy is the shared body of U8 and U9: kb-2 is under a live lease of
// another holder; the delete refuses busy, keeps every row, removes nothing
// external, and gives back the lease it took on kb-1.
func rc787uBusy(t *testing.T, owner string) {
	env := rc787uNew(t, "kb-1", "kb-2")
	env.kcRow("kb-1", nil)
	env.kcRow("kb-2", func(r *entity.KnowledgeCompileDataset) {
		r.ClaimOwner, r.ClaimToken, r.ClaimExpiresAt = owner, "tok-other", rc787uLater()
	})
	err := env.run()
	if !errors.Is(err, knowledge_compile.ErrDatasetLeaseBusy) {
		t.Fatalf("DeleteTx = %v, want an error wrapping ErrDatasetLeaseBusy", err)
	}
	env.assertKept()
	if len(env.engine.dropped) != 0 {
		t.Fatalf("external drops before the refusal: %v", env.engine.dropped)
	}
	if row := env.row("kb-2"); row.ClaimOwner != owner || row.ClaimToken != "tok-other" {
		t.Fatalf("the other holder's lease changed: owner %q token %q", row.ClaimOwner, row.ClaimToken)
	}
	env.assertReleased("kb-1")
}

// U8: a live restore lease on one dataset refuses the delete.
func TestRC787U8_LiveRestoreLeaseRefusesTheDeleteBusy(t *testing.T) { rc787uBusy(t, "restore:other") }

// U9: a live delete lease (a concurrent delete) refuses the delete.
func TestRC787U9_LiveDeleteLeaseRefusesTheDeleteBusy(t *testing.T) { rc787uBusy(t, "delete:other") }

// U10: a token changed before Finish refuses the delete before any attempt of
// the row transaction runs.
func TestRC787U10_LostLeaseIsRefusedByFinishBeforeTheRowTransaction(t *testing.T) {
	env := rc787uNew(t, "kb-1")
	env.kcRow("kb-1", nil)
	userDeleteLeasedSeam = func() error { env.stealLease("kb-1"); return nil }
	reached := false
	userDeleteAttemptSeam = func(int) error { reached = true; return nil }
	err := env.run()
	if !errors.Is(err, knowledge_compile.ErrDatasetLeaseLost) {
		t.Fatalf("DeleteTx = %v, want an error wrapping ErrDatasetLeaseLost", err)
	}
	if reached {
		t.Fatal("the row transaction started although Finish found the lease lost")
	}
	env.assertKept()
}

// U10x: the cause rule. A lease context cancelled with ErrDatasetLeaseLost
// returns that cause wrapped with the step; a plain cancel or a live context
// returns the step's own error.
func TestRC787U10x_CauseRuleReturnsOnlyALostLeaseCause(t *testing.T) {
	stepErr := errors.New("engine: context canceled")

	lost, cancelLost := context.WithCancelCause(t.Context())
	cancelLost(knowledge_compile.ErrDatasetLeaseLost)
	got := leaseStepError(lost, "external pre-stage", stepErr)
	if !errors.Is(got, knowledge_compile.ErrDatasetLeaseLost) || !strings.Contains(got.Error(), "external pre-stage") {
		t.Fatalf("lost cause: got %v, want ErrDatasetLeaseLost wrapped with the step", got)
	}

	plain, cancelPlain := context.WithCancel(t.Context())
	cancelPlain()
	if got := leaseStepError(plain, "external pre-stage", stepErr); got != stepErr {
		t.Fatalf("plain cancel (cause %v): got %v, want the step's error unchanged", context.Cause(plain), got)
	}
	if got := leaseStepError(t.Context(), "external pre-stage", stepErr); got != stepErr {
		t.Fatalf("live context: got %v, want the step's error unchanged", got)
	}
}

// U10k: the keeper cancels the lease context with ErrDatasetLeaseLost when the
// parent is cancelled with that cause (the real keeper does it when a lease is
// lost or lapses): the first external step sees the done context, nothing
// external is removed, and the delete returns the lost-lease cause.
func TestRC787U10k_KeeperCancelStopsTheExternalStepsOnTheLeaseContext(t *testing.T) {
	env := rc787uNew(t, "kb-1")
	env.kcRow("kb-1", nil)
	var cancelParent context.CancelCauseFunc
	newDeleteLeaseKeeper = func(parent context.Context) (*knowledge_compile.DeleteLeaseKeeper, context.Context) {
		wrapped, cancel := context.WithCancelCause(parent)
		cancelParent = cancel
		return knowledge_compile.NewDeleteLeaseKeeper(wrapped)
	}
	userDeleteLeasedSeam = func() error {
		cancelParent(knowledge_compile.ErrDatasetLeaseLost)
		return nil
	}
	err := env.run()
	if !errors.Is(err, knowledge_compile.ErrDatasetLeaseLost) {
		t.Fatalf("DeleteTx = %v, want an error wrapping ErrDatasetLeaseLost", err)
	}
	if len(env.engine.dropped) != 0 {
		t.Fatalf("external drops after the lease context was cancelled: %v", env.engine.dropped)
	}
	env.assertKept()
	env.assertReleased("kb-1")
}

// U10a: a token changed after Finish, in the first attempt, is refused by the
// kc check.
func TestRC787U10a_TokenChangedAfterFinishIsRefusedByTheKcCheck(t *testing.T) {
	env := rc787uNew(t, "kb-1")
	env.kcRow("kb-1", nil)
	userDeleteAttemptSeam = func(attempt int) error {
		if attempt == 1 {
			env.stealLease("kb-1")
		}
		return nil
	}
	if err := env.run(); !errors.Is(err, knowledge_compile.ErrDatasetLeaseLost) {
		t.Fatalf("DeleteTx = %v, want an error wrapping ErrDatasetLeaseLost", err)
	}
	env.assertKept()
	if n := env.count(&entity.KnowledgeCompileDataset{}, "dataset_id = ?", "kb-1"); n != 1 {
		t.Fatalf("scheduling rows of kb-1 = %d, want it kept", n)
	}
}

// rc787uLapse is the shared body of U10cF, U10cP and U10cR: the lease lapses
// after Finish, in the attempt seam, a wiki dirty claim may follow (the token is
// unchanged), and the commit-time checks refuse. A lapse is created by moving
// the expiry into the past after Finish: no touch runs after Finish, so nothing
// re-arms it.
func rc787uLapse(t *testing.T, claim func(env *rc787uEnv)) {
	env := rc787uNew(t, "kb-1")
	env.kcRow("kb-1", nil)
	userDeleteAttemptSeam = func(attempt int) error {
		if attempt == 1 {
			env.setLeaseExpiry("kb-1", time.Now().Add(-time.Minute))
			claim(env)
		}
		return nil
	}
	if err := env.run(); !errors.Is(err, knowledge_compile.ErrDatasetLeaseLost) {
		t.Fatalf("DeleteTx = %v, want an error wrapping ErrDatasetLeaseLost", err)
	}
	env.assertKept()
	if n := env.count(&entity.KnowledgeCompileDataset{}, "dataset_id = ?", "kb-1"); n != 1 {
		t.Fatalf("scheduling rows of kb-1 = %d, want it kept", n)
	}
}

// U10cF: a lapse, then a dirty claim that finished (its row is deleted).
func TestRC787U10cF_LapseAfterAFinishedDirtyClaimIsRefused(t *testing.T) {
	rc787uLapse(t, func(*rc787uEnv) {})
}

// U10cP: a lapse, then a dirty claim that failed (its row is pending).
func TestRC787U10cP_LapseAfterAFailedDirtyClaimIsRefused(t *testing.T) {
	rc787uLapse(t, func(env *rc787uEnv) { env.dirty("doc-kb-1", "kb-1", entity.WikiDirtyStatePending, "", nil) })
}

// U10cR: a lapse, then a dirty claim still running under a live claim.
func TestRC787U10cR_LapseWithARunningDirtyClaimIsRefused(t *testing.T) {
	rc787uLapse(t, func(env *rc787uEnv) {
		env.dirty("doc-kb-1", "kb-1", entity.WikiDirtyStateRunning, "wiki-worker", rc787uLater())
	})
}

// W8: under a live lease, a running dirty row of a leased dataset reached
// through the user's documents (inserted after the revoke) is refused by the
// dirty check; the delete itself would have deleted the row by document id.
func TestRC787W8_RunningDirtyRowOfALeasedDatasetIsRefused(t *testing.T) {
	env := rc787uNew(t, "kb-1")
	env.kcRow("kb-1", nil)
	userDeleteAttemptSeam = func(attempt int) error {
		if attempt == 1 {
			env.dirty("doc-kb-1", "kb-1", entity.WikiDirtyStateRunning, "wiki-worker", rc787uLater())
		}
		return nil
	}
	if err := env.run(); !errors.Is(err, knowledge_compile.ErrDatasetLeaseLost) {
		t.Fatalf("DeleteTx = %v, want an error wrapping ErrDatasetLeaseLost", err)
	}
	env.assertKept()
}

// W8b: a running dirty row of a surviving team dataset the delete holds no lease
// on, reached through a joined document, does not stop the delete.
func TestRC787W8b_RunningDirtyRowOfAnUnleasedDatasetDoesNotRefuse(t *testing.T) {
	env := rc787uNew(t, "kb-1")
	env.kcRow("kb-1", nil)
	env.create(&entity.Knowledgebase{ID: "team-kb", TenantID: "team", Name: "team-kb", ParserID: "general", CreatedBy: "user-2", Permission: "team", EmbdID: "e"},
		&entity.Document{ID: "joined-doc", KbID: "team-kb", ParserID: "general", ParserConfig: entity.JSONMap{}, Type: "pdf", CreatedBy: rc787uUserID, Suffix: "pdf"})
	userDeleteAttemptSeam = func(attempt int) error {
		if attempt == 1 {
			env.dirty("joined-doc", "team-kb", entity.WikiDirtyStateRunning, "wiki-worker", rc787uLater())
		}
		return nil
	}
	if err := env.run(); err != nil {
		t.Fatalf("DeleteTx: %v", err)
	}
	env.assertGone()
	if n := env.count(&entity.Knowledgebase{}, "id = ?", "team-kb"); n != 1 {
		t.Fatalf("surviving team dataset rows = %d, want it kept", n)
	}
	if n := env.count(&entity.Document{}, "id = ?", "joined-doc"); n != 0 {
		t.Fatalf("joined document rows = %d, want it deleted", n)
	}
}

// U11a: two datasets taken, then a later step fails: both leases are given back
// and a worker can claim each.
func TestRC787U11a_FailureAfterTheTakesReleasesEveryLease(t *testing.T) {
	env := rc787uNew(t, "kb-1", "kb-2")
	env.pendingWithBacklog("kb-1")
	env.pendingWithBacklog("kb-2")
	boom := errors.New("seam failure")
	userDeleteLeasedSeam = func() error { return boom }
	if err := env.run(); !errors.Is(err, boom) {
		t.Fatalf("DeleteTx = %v, want the seam's error", err)
	}
	env.assertKept()
	env.assertReleased("kb-1")
	env.assertReleased("kb-2")
	if got := env.claimAll(); len(got) != 2 || got[0] != "kb-1" || got[1] != "kb-2" {
		t.Fatalf("datasets a worker claims after the failure = %v, want kb-1 and kb-2", got)
	}
}

// U11b: the same with one row failed: the lease is given back, the row stays
// failed and is not claimable.
func TestRC787U11b_FailureAfterTheTakesKeepsAFailedRowFailed(t *testing.T) {
	env := rc787uNew(t, "kb-1", "kb-2")
	env.pendingWithBacklog("kb-1")
	env.kcRow("kb-2", func(r *entity.KnowledgeCompileDataset) { r.State = entity.DatasetStateFailed })
	env.backlog("kb-2", "queued-kb-2", 1)
	userDeleteLeasedSeam = func() error { return errors.New("seam failure") }
	if err := env.run(); err == nil {
		t.Fatal("DeleteTx succeeded, want the seam's failure")
	}
	env.assertReleased("kb-1")
	env.assertReleased("kb-2")
	if state := env.row("kb-2").State; state != entity.DatasetStateFailed {
		t.Fatalf("kb-2 state = %q, want failed kept", state)
	}
	if got := env.claimAll(); len(got) != 1 || got[0] != "kb-1" {
		t.Fatalf("datasets a worker claims after the failure = %v, want only kb-1", got)
	}
}

// U11c: the revoke of the second dataset fails after its lease was taken: that
// lease is given back as well as the first. The hook fails the second query on
// wiki_document_dirty, which is the second dataset's revoke. Whether the fork
// guard was released is not observable here (the fixture holds none).
func TestRC787U11c_FailedRevokeReleasesTheLeaseJustTaken(t *testing.T) {
	env := rc787uNew(t, "kb-1", "kb-2")
	env.pendingWithBacklog("kb-1")
	env.pendingWithBacklog("kb-2")
	queries := 0
	const hook = "test:rc787-u11c"
	if err := env.db.Callback().Query().After("gorm:query").Register(hook, func(tx *gorm.DB) {
		if tx.Statement.Table != "wiki_document_dirty" {
			return
		}
		if queries++; queries == 2 {
			_ = tx.AddError(errors.New("dirty table unavailable"))
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = env.db.Callback().Query().Remove(hook) })
	err := env.run()
	if err == nil || !strings.Contains(err.Error(), "dirty table unavailable") {
		t.Fatalf("DeleteTx = %v, want the revoke's failure", err)
	}
	if queries != 2 {
		t.Fatalf("dirty table queries = %d, want the second revoke to fail the delete", queries)
	}
	env.assertKept()
	env.assertReleased("kb-1")
	env.assertReleased("kb-2")
}

// U12: a non-lock error in the first attempt of the row transaction fails the
// delete and gives back both leases.
func TestRC787U12_RowTransactionFailureReleasesTheLeases(t *testing.T) {
	env := rc787uNew(t, "kb-1", "kb-2")
	env.pendingWithBacklog("kb-1")
	env.pendingWithBacklog("kb-2")
	boom := errors.New("attempt failure")
	userDeleteAttemptSeam = func(attempt int) error {
		if attempt == 1 {
			return boom
		}
		return nil
	}
	if err := env.run(); !errors.Is(err, boom) {
		t.Fatalf("DeleteTx = %v, want the attempt's error", err)
	}
	env.assertKept()
	env.assertReleased("kb-1")
	env.assertReleased("kb-2")
	if got := env.claimAll(); len(got) != 2 {
		t.Fatalf("datasets a worker claims after the failure = %v, want kb-1 and kb-2", got)
	}
}

// UR: the checks repeat on every attempt: a deadlock (1213) in the first
// attempt, then a token changed before the second, is refused.
func TestRC787UR_EveryRetryRepeatsTheLeaseChecks(t *testing.T) {
	env := rc787uNew(t, "kb-1")
	env.kcRow("kb-1", nil)
	attempts := 0
	userDeleteAttemptSeam = func(attempt int) error {
		attempts = attempt
		switch attempt {
		case 1:
			return &mysqldriver.MySQLError{Number: 1213, Message: "deadlock"}
		case 2:
			env.stealLease("kb-1")
		}
		return nil
	}
	if err := env.run(); !errors.Is(err, knowledge_compile.ErrDatasetLeaseLost) {
		t.Fatalf("DeleteTx = %v, want an error wrapping ErrDatasetLeaseLost", err)
	}
	if attempts != 2 {
		t.Fatalf("attempts = %d, want the retry to run a second attempt", attempts)
	}
	env.assertKept()
}
