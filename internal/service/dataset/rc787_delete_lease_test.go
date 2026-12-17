package dataset

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/knowledge_compile"
)

// requireDeleteOwner fails unless the scheduling row is held by a delete lease.
func (f *rc787Fixture) requireDeleteOwner(when string) {
	f.t.Helper()
	row, found := f.kc()
	if !found {
		f.t.Errorf("%s: no scheduling row, want a %s lease", when, knowledge_compile.DeleteLeaseOwnerPrefix)
		return
	}
	if !strings.HasPrefix(row.ClaimOwner, knowledge_compile.DeleteLeaseOwnerPrefix) || row.ClaimToken == "" {
		f.t.Errorf("%s: claim owner %q token %q, want a %s lease", when, row.ClaimOwner, row.ClaimToken, knowledge_compile.DeleteLeaseOwnerPrefix)
	}
}

// onCleanup runs fn once, in the bucket removal of the delete (after the take,
// before the commit).
func (f *rc787Fixture) onCleanup(fn func(ctx context.Context)) {
	fired := false
	f.store.beforeRemoveBucket = func(ctx context.Context, _ string) {
		if fired {
			return
		}
		fired = true
		fn(ctx)
	}
}

func (f *rc787Fixture) requireNoClaim(when string) {
	f.t.Helper()
	if _, ok, err := f.claimer.TryClaim(context.Background()); err != nil || ok {
		f.t.Errorf("%s: TryClaim acquired=%v err=%v, want not acquired", when, ok, err)
	}
	if _, ok, err := f.claimer.Claim(context.Background(), rc787KB); err != nil || ok {
		f.t.Errorf("%s: Claim acquired=%v err=%v, want not acquired", when, ok, err)
	}
}

// D1: no scheduling row. The lease creates it: during the delete it exists with
// a delete owner; after the commit it is gone.
func TestRC787D1_NoSchedulingRowIsCreatedAndDeleted(t *testing.T) {
	f := newRC787SQLFixture(t, 1)
	f.onCleanup(func(context.Context) { f.requireDeleteOwner("during the delete") })
	if _, err := f.del(); err != nil {
		t.Fatalf("delete = %v", err)
	}
	f.requireRowsGone()
}

// D2: an idle or completed row with empty queues is taken; the rows go.
func TestRC787D2_IdleAndCompletedRowsAreTakenAndDeleted(t *testing.T) {
	for _, state := range []string{"idle", "completed"} {
		t.Run(state, func(t *testing.T) {
			f := newRC787SQLFixture(t, 1)
			f.seedKC(state, "", "", nil, 0, 0)
			f.onCleanup(func(context.Context) { f.requireDeleteOwner("during the delete") })
			if _, err := f.del(); err != nil {
				t.Fatalf("delete = %v", err)
			}
			f.requireRowsGone()
		})
	}
}

// D3: a pending row with a backlog and no lease. During the delete neither
// TryClaim nor Claim acquires it; after the commit the rows are gone.
func TestRC787D3_PendingBacklogIsNotClaimableDuringTheDelete(t *testing.T) {
	f := newRC787SQLFixture(t, 1)
	f.seedKC("pending", "", "", nil, 2, 0)
	f.onCleanup(func(context.Context) {
		f.requireDeleteOwner("during the delete")
		f.requireNoClaim("during the delete")
	})
	if _, err := f.del(); err != nil {
		t.Fatalf("delete = %v", err)
	}
	f.requireRowsGone()
}

// D4: a live worker lease. The take folds inflight back; the worker's next
// WithDatasetLock sees another token and writes nothing.
func TestRC787D4_LiveWorkerLeaseIsTakenOver(t *testing.T) {
	f := newRC787SQLFixture(t, 1)
	f.seedKC("running", "worker-1", "old-token", future(), 0, 2)
	f.onCleanup(func(ctx context.Context) {
		var seen string
		if err := f.claimer.WithDatasetLock(ctx, rc787KB, func(token string) error { seen = token; return nil }); err != nil {
			t.Errorf("WithDatasetLock during the delete = %v", err)
		}
		if seen == "old-token" || seen == "" {
			t.Errorf("the worker's lock saw token %q, want the delete's token (not the worker's)", seen)
		}
		f.requireDeleteOwner("during the delete")
		if b, i := f.queues(); i != 0 || b != 2 {
			t.Errorf("queues during the delete: backlog %d, inflight %d, want 2 and 0 (folded)", b, i)
		}
	})
	if _, err := f.del(); err != nil {
		t.Fatalf("delete = %v", err)
	}
	f.requireRowsGone()
}

// D6: an expired worker lease with its token still set is taken.
func TestRC787D6_ExpiredWorkerLeaseIsTaken(t *testing.T) {
	f := newRC787SQLFixture(t, 1)
	f.seedKC("running", "worker-1", "old-token", past(), 0, 1)
	f.onCleanup(func(context.Context) { f.requireDeleteOwner("during the delete") })
	if _, err := f.del(); err != nil {
		t.Fatalf("delete = %v", err)
	}
	f.requireRowsGone()
}

// D7: a failed row keeps its state during the delete; the rows go after.
func TestRC787D7_FailedRowKeepsItsStateDuringTheDelete(t *testing.T) {
	f := newRC787SQLFixture(t, 1)
	f.seedKC("failed", "", "", nil, 1, 0)
	f.onCleanup(func(context.Context) {
		f.requireDeleteOwner("during the delete")
		if row, _ := f.kc(); row.State != "failed" {
			t.Errorf("state during the delete = %q, want failed", row.State)
		}
	})
	if _, err := f.del(); err != nil {
		t.Fatalf("delete = %v", err)
	}
	f.requireRowsGone()
}

// busyFixture seeds a fork dataset with a live lease of another operation. The
// take must refuse before the fork purge and any removal.
func busyFixture(t *testing.T, owner string) (*rc787Fixture, *recordingDeletePurger) {
	t.Helper()
	f := newRC787SQLFixture(t, 1)
	if err := f.db.Create(&entity.ForkDatasetProfile{KbID: rc787KB, Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	purger := &recordingDeletePurger{db: f.db}
	previousLocks, previousPurgers := forkrun.RunLocks, forkrun.Purgers
	forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return freeRunLock{}, nil }
	forkrun.Purgers = func() (forkrun.Purger, error) { return purger, nil }
	t.Cleanup(func() { forkrun.RunLocks, forkrun.Purgers = previousLocks, previousPurgers })
	useDatasetVGKeys(t, f.db, true)
	f.seedKC("running", owner, "other-token", future(), 0, 0)
	return f, purger
}

func requireBusyRefusal(t *testing.T, f *rc787Fixture, purger *recordingDeletePurger, owner string, err error) {
	t.Helper()
	if !errors.Is(err, knowledge_compile.ErrDatasetLeaseBusy) {
		t.Fatalf("delete over a live lease = %v, want ErrDatasetLeaseBusy", err)
	}
	if code := deleteDatasetErrorCode(err); code != common.CodeConflict {
		t.Fatalf("code %d, want CodeConflict", code)
	}
	f.requireRowsKept()
	if row := f.requireKCKept(); row.ClaimOwner != owner || row.ClaimToken != "other-token" {
		t.Fatalf("the other lease changed: owner %q token %q", row.ClaimOwner, row.ClaimToken)
	}
	if len(f.store.removed) != 0 {
		t.Fatalf("objects removed under a refused delete: %v", f.store.removed)
	}
	if ok, _ := f.store.Storage.ObjectExists(t.Context(), rc787KB, "obj-1"); !ok {
		t.Fatal("the object of the document is gone")
	}
	if len(purger.calls) != 0 {
		t.Fatalf("the fork purge ran %d times under a refused delete", len(purger.calls))
	}
}

// D8: a live restore lease refuses the delete with a conflict, nothing removed.
func TestRC787D8_LiveRestoreLeaseRefusesTheDelete(t *testing.T) {
	f, purger := busyFixture(t, "restore:other")
	_, err := f.del()
	requireBusyRefusal(t, f, purger, "restore:other", err)
}

// D9: a live delete lease (a concurrent delete) refuses the second delete.
func TestRC787D9_LiveDeleteLeaseRefusesTheDelete(t *testing.T) {
	f, purger := busyFixture(t, "delete:other")
	_, err := f.del()
	requireBusyRefusal(t, f, purger, "delete:other", err)
}

// foreignLease hands the scheduling row to another holder.
func (f *rc787Fixture) foreignLease() {
	f.t.Helper()
	if err := f.db.Model(&entity.KnowledgeCompileDataset{}).Where("dataset_id = ?", rc787KB).
		Updates(map[string]any{"claim_owner": "restore:foreign", "claim_token": "foreign-token"}).Error; err != nil {
		f.t.Fatal(err)
	}
}

func (f *rc787Fixture) lapse() {
	f.t.Helper()
	if err := f.db.Model(&entity.KnowledgeCompileDataset{}).Where("dataset_id = ?", rc787KB).
		UpdateColumn("claim_expires_at", past()).Error; err != nil {
		f.t.Fatal(err)
	}
}

func requireLeaseLost(t *testing.T, err error) {
	t.Helper()
	if !errors.Is(err, knowledge_compile.ErrDatasetLeaseLost) {
		t.Fatalf("delete = %v, want ErrDatasetLeaseLost", err)
	}
	if code := deleteDatasetErrorCode(err); code != common.CodeConflict {
		t.Fatalf("code %d, want CodeConflict", code)
	}
}

// D10: the token changes during the cleanup. Finish refuses: the seam before
// the row transaction is not reached, the rows stay, and a repeat after the
// foreign lease is released succeeds.
func TestRC787D10_TokenChangedDuringTheCleanupRefusesBeforeTheRows(t *testing.T) {
	f := newRC787SQLFixture(t, 1)
	f.onCleanup(func(context.Context) { f.foreignLease() })
	_, err := f.del()
	requireLeaseLost(t, err)
	if f.seamReached != 0 {
		t.Fatalf("the row transaction seam was reached %d times, want 0", f.seamReached)
	}
	f.requireRowsKept()
	f.requireKCKept()

	if err := f.db.Model(&entity.KnowledgeCompileDataset{}).Where("dataset_id = ?", rc787KB).
		Updates(map[string]any{"claim_owner": "", "claim_token": "", "claim_expires_at": nil}).Error; err != nil {
		t.Fatal(err)
	}
	if _, err := f.del(); err != nil {
		t.Fatalf("repeated delete = %v", err)
	}
	f.requireRowsGone()
}

// D10x: the cause rule of a failed step.
func TestRC787D10x_CauseRule(t *testing.T) {
	step := errors.New("step failed: context canceled")
	t.Run("lease lost cause is returned wrapped with the step", func(t *testing.T) {
		ctx, cancel := context.WithCancelCause(t.Context())
		cancel(fmt.Errorf("%w: kb-1", knowledge_compile.ErrDatasetLeaseLost))
		got := leaseStepError(ctx, "remove an object", step)
		if !errors.Is(got, knowledge_compile.ErrDatasetLeaseLost) || !strings.Contains(got.Error(), "remove an object") {
			t.Fatalf("got %v, want the lease cause wrapped with the step", got)
		}
		if errors.Is(got, step) {
			t.Fatalf("got %v, which still carries the step's context error", got)
		}
	})
	t.Run("parent cancel leaves the step error", func(t *testing.T) {
		ctx, cancel := context.WithCancel(t.Context())
		cancel()
		if got := leaseStepError(ctx, "remove an object", step); got != step {
			t.Fatalf("got %v, want the step error unchanged", got)
		}
	})
	t.Run("no cause leaves the step error", func(t *testing.T) {
		if got := leaseStepError(t.Context(), "remove an object", step); got != step {
			t.Fatalf("got %v, want the step error unchanged", got)
		}
	})
	t.Run("another cause leaves the step error", func(t *testing.T) {
		ctx, cancel := context.WithCancelCause(t.Context())
		cancel(errors.New("some other cause"))
		if got := leaseStepError(ctx, "remove an object", step); got != step {
			t.Fatalf("got %v, want the step error unchanged", got)
		}
	})
}

// D10k: the keeper cancels the lease context (here through a parent cancelled
// with ErrDatasetLeaseLost) during the cleanup: the next object is not removed,
// the error wraps ErrDatasetLeaseLost, and the rows stay.
func TestRC787D10k_KeeperCancelStopsTheCleanup(t *testing.T) {
	f := newRC787SQLFixture(t, 2)
	var cancelParent context.CancelCauseFunc
	previous := newDeleteLeaseKeeper
	newDeleteLeaseKeeper = func(parent context.Context) (*knowledge_compile.DeleteLeaseKeeper, context.Context) {
		wrapped, cancel := context.WithCancelCause(parent)
		cancelParent = cancel
		return previous(wrapped)
	}
	t.Cleanup(func() { newDeleteLeaseKeeper = previous })
	f.store.afterRemove = func(context.Context, string, string) {
		cancelParent(fmt.Errorf("%w: %s", knowledge_compile.ErrDatasetLeaseLost, rc787KB))
	}
	_, err := f.del()
	requireLeaseLost(t, err)
	if got := strings.Join(f.store.removed, ","); got != "obj-1" {
		t.Fatalf("objects removed = %q, want only obj-1 (the next object must not be removed after the cancel)", got)
	}
	f.requireRowsKept()
}

// D10a: the token changes after Finish, in the seam before the row transaction:
// the commit-time check refuses and the rows stay.
func TestRC787D10a_TokenChangedAfterFinishRefusesTheCommit(t *testing.T) {
	f := newRC787SQLFixture(t, 1)
	f.onSeam(f.foreignLease)
	_, err := f.del()
	requireLeaseLost(t, err)
	f.requireRowsKept()
	if row := f.requireKCKept(); row.ClaimToken != "foreign-token" {
		t.Fatalf("scheduling row token %q, want the foreign one kept", row.ClaimToken)
	}
}

// D10cF: a lapse after Finish, the dirty claim already finished (its row
// deleted): the kc expiry check refuses.
func TestRC787D10cF_LapseWithAFinishedDirtyClaimRefuses(t *testing.T) {
	f := newRC787SQLFixture(t, 1)
	f.onSeam(f.lapse)
	_, err := f.del()
	requireLeaseLost(t, err)
	f.requireRowsKept()
	f.requireKCKept()
}

// D10cP: a lapse after Finish, the dirty claim failed (its row back to pending).
func TestRC787D10cP_LapseWithAFailedDirtyClaimRefuses(t *testing.T) {
	f := newRC787SQLFixture(t, 1)
	f.seedDirty("doc-1", rc787KB, entity.WikiDirtyStatePending, nil)
	f.onSeam(f.lapse)
	_, err := f.del()
	requireLeaseLost(t, err)
	f.requireRowsKept()
	f.requireKCKept()
	if f.count(&entity.WikiDocumentDirty{}, "dataset_id = ?", rc787KB) != 1 {
		t.Fatal("the refused delete removed the pending dirty row")
	}
}

// D10cR: a lapse after Finish, a dirty claim running with a live claim: both
// commit-time checks refuse.
func TestRC787D10cR_LapseWithARunningDirtyClaimRefuses(t *testing.T) {
	f := newRC787SQLFixture(t, 1)
	f.onSeam(func() {
		f.lapse()
		f.seedDirty("doc-1", rc787KB, entity.WikiDirtyStateRunning, future())
	})
	_, err := f.del()
	requireLeaseLost(t, err)
	f.requireRowsKept()
	f.requireKCKept()
	if f.count(&entity.WikiDocumentDirty{}, "dataset_id = ?", rc787KB) != 1 {
		t.Fatal("the refused delete removed the running dirty row")
	}
}

// DC: under a live lease a running dirty row with a live claim (a claim whose
// snapshot predates the lease) refuses the commit.
func TestRC787DC_RunningDirtyClaimUnderALiveLeaseRefuses(t *testing.T) {
	f := newRC787SQLFixture(t, 1)
	f.onSeam(func() { f.seedDirty("doc-1", rc787KB, entity.WikiDirtyStateRunning, future()) })
	_, err := f.del()
	requireLeaseLost(t, err)
	f.requireRowsKept()
	f.requireKCKept()
}

// D11a: a failure after the take with a row that is not failed: the lease is
// released and the dataset is claimable again.
func TestRC787D11a_FailureAfterTheTakeReleasesTheLease(t *testing.T) {
	f := newRC787SQLFixture(t, 1)
	f.seedKC("pending", "", "", nil, 1, 0)
	f.store.removeErr = errors.New("storage down")
	_, err := f.del()
	if err == nil || !strings.Contains(err.Error(), "storage down") {
		t.Fatalf("delete = %v, want the storage error", err)
	}
	if code := deleteDatasetErrorCode(err); code != common.CodeServerError {
		t.Fatalf("code %d, want CodeServerError", code)
	}
	row := f.requireKCKept()
	if row.ClaimOwner != "" || row.ClaimToken != "" || row.ClaimExpiresAt != nil {
		t.Fatalf("the lease stays: owner %q token %q expires %v", row.ClaimOwner, row.ClaimToken, row.ClaimExpiresAt)
	}
	if _, ok, err := f.claimer.TryClaim(t.Context()); err != nil || !ok {
		t.Fatalf("TryClaim after the release acquired=%v err=%v, want acquired", ok, err)
	}
	f.requireRowsKept()
}

// D11b: the same failure with a failed row: released, still failed, not
// claimable.
func TestRC787D11b_FailureAfterTheTakeKeepsAFailedRowFailed(t *testing.T) {
	f := newRC787SQLFixture(t, 1)
	f.seedKC("failed", "", "", nil, 1, 0)
	f.store.removeErr = errors.New("storage down")
	if _, err := f.del(); err == nil {
		t.Fatal("delete succeeded despite the storage error")
	}
	row := f.requireKCKept()
	if row.ClaimOwner != "" || row.ClaimToken != "" || row.ClaimExpiresAt != nil || row.State != "failed" {
		t.Fatalf("row after the failure: owner %q token %q expires %v state %q, want released and failed",
			row.ClaimOwner, row.ClaimToken, row.ClaimExpiresAt, row.State)
	}
	if _, ok, err := f.claimer.TryClaim(t.Context()); err != nil || ok {
		t.Fatalf("TryClaim of a failed row acquired=%v err=%v, want not acquired", ok, err)
	}
}

// D11c: the revoke fails after a successful take (no wiki_document_dirty table):
// the lease is released too.
func TestRC787D11c_RevokeFailureReleasesTheLease(t *testing.T) {
	f := newRC787SQLFixture(t, 1)
	f.seedKC("pending", "", "", nil, 1, 0)
	if err := f.db.Migrator().DropTable(&entity.WikiDocumentDirty{}); err != nil {
		t.Fatal(err)
	}
	if _, err := f.del(); err == nil {
		t.Fatal("delete succeeded without the wiki dirty table")
	}
	row := f.requireKCKept()
	if row.ClaimOwner != "" || row.ClaimToken != "" {
		t.Fatalf("the lease stays after a failed revoke: owner %q token %q", row.ClaimOwner, row.ClaimToken)
	}
	if _, ok, err := f.claimer.TryClaim(t.Context()); err != nil || !ok {
		t.Fatalf("TryClaim after the release acquired=%v err=%v, want acquired", ok, err)
	}
}

// W3: the dataset's dirty rows go with it; another dataset's stay.
func TestRC787W3_DirtyRowsOfTheDatasetAreDeleted(t *testing.T) {
	f := newRC787SQLFixture(t, 1)
	f.seedDirty("doc-1", rc787KB, entity.WikiDirtyStatePending, nil)
	f.seedDirty("doc-2", rc787KB, entity.WikiDirtyStatePending, nil)
	f.seedDirty("other-doc", "kb-other", entity.WikiDirtyStatePending, nil)
	if _, err := f.del(); err != nil {
		t.Fatalf("delete = %v", err)
	}
	f.requireRowsGone()
	if n := f.count(&entity.WikiDocumentDirty{}, "dataset_id = ?", rc787KB); n != 0 {
		t.Fatalf("dirty rows of the deleted dataset = %d, want 0", n)
	}
	if n := f.count(&entity.WikiDocumentDirty{}, "dataset_id = ?", "kb-other"); n != 1 {
		t.Fatalf("dirty rows of another dataset = %d, want 1 kept", n)
	}
}

// D12: the page history of the dataset (RC-792) goes; another folder's stays.
func TestRC787D12_PageCommitsOfTheDatasetAreDeleted(t *testing.T) {
	f := newRC787SQLFixture(t, 1)
	for _, c := range []struct{ commit, folder, item string }{
		{"commit-1", rc787KB, "item-1"}, {"commit-1b", rc787KB, "item-1b"}, {"commit-2", "other-folder", "item-2"},
	} {
		if err := f.db.Create(&entity.FileCommit{ID: c.commit, FolderID: c.folder, AuthorID: "tenant-1"}).Error; err != nil {
			t.Fatal(err)
		}
		if err := f.db.Create(&entity.FileCommitItem{ID: c.item, CommitID: c.commit, FileID: "page-" + c.item, Operation: "add"}).Error; err != nil {
			t.Fatal(err)
		}
	}
	if _, err := f.del(); err != nil {
		t.Fatalf("delete = %v", err)
	}
	f.requireRowsGone()
	if n := f.count(&entity.FileCommit{}, "folder_id = ?", rc787KB); n != 0 {
		t.Fatalf("commits of the deleted dataset = %d, want 0", n)
	}
	if n := f.count(&entity.FileCommitItem{}, "commit_id IN ?", []string{"commit-1", "commit-1b"}); n != 0 {
		t.Fatalf("commit items of the deleted dataset = %d, want 0", n)
	}
	if f.count(&entity.FileCommit{}, "id = ?", "commit-2") != 1 || f.count(&entity.FileCommitItem{}, "id = ?", "item-2") != 1 {
		t.Fatal("another folder's commit or item was deleted")
	}
}
