package dataset

import (
	"context"
	"errors"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
)

// busyDatasetRunLock is a document run lease a parse run or purge holds.
type busyDatasetRunLock struct{}

func (busyDatasetRunLock) AcquireWithin(context.Context) (bool, error) { return false, nil }
func (busyDatasetRunLock) Renew(context.Context) bool                  { return true }
func (busyDatasetRunLock) Release(context.Context) bool                { return true }

// TestRC804_BusyRunLeaseAnswersConflict pins RC-804 on the dataset route: a
// fork document whose run lease another holder has refuses the delete before
// anything is removed, and the route answers a conflict (the message tells the
// caller to retry), not a server error. It drives DeleteDatasets, whose code
// DatasetsHandler.DeleteDatasets answers unchanged.
func TestRC804_BusyRunLeaseAnswersConflict(t *testing.T) {
	f := newRC787SQLFixture(t, 1)
	if err := f.db.Create(&entity.ForkDatasetProfile{KbID: rc787KB, Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	purger := &recordingDeletePurger{db: f.db}
	previousLocks, previousPurgers := forkrun.RunLocks, forkrun.Purgers
	forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return busyDatasetRunLock{}, nil }
	forkrun.Purgers = func() (forkrun.Purger, error) { return purger, nil }
	t.Cleanup(func() { forkrun.RunLocks, forkrun.Purgers = previousLocks, previousPurgers })
	useDatasetVGKeys(t, f.db, true)

	_, code, err := f.svc.DeleteDatasets(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), []string{rc787KB}, false)
	if !errors.Is(err, forkrun.ErrLeaseUnavailable) {
		t.Fatalf("delete over a busy run lease = %v, want ErrLeaseUnavailable", err)
	}
	if code != common.CodeConflict {
		t.Fatalf("code %d, want CodeConflict", code)
	}
	f.requireRowsKept()
	if len(f.store.removed) != 0 || len(purger.calls) != 0 {
		t.Fatalf("removed %v, purged %d times under a refused delete", f.store.removed, len(purger.calls))
	}
}
