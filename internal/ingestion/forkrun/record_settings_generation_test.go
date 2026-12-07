package forkrun

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"os"
	"reflect"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/visioncanonical"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// The run's vision settings record checks the run's settings generation
// (P-RC267 U9 §4, RC-544; design §8 P25-P27b).

var recordGenerationDBs atomic.Int64

// recordGenerationDB is a database whose dataset kb1 has a profile at
// settings generation 6 with a recorded snapshot.
func recordGenerationDB(t *testing.T, recorded map[string]string) *gorm.DB {
	t.Helper()
	name := fmt.Sprintf("%s_%d", strings.ReplaceAll(t.Name(), "/", "_"), recordGenerationDBs.Add(1))
	db, err := gorm.Open(sqlite.Open("file:"+name+"?mode=memory&cache=shared"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if sqlDB, err := db.DB(); err == nil {
		t.Cleanup(func() { _ = sqlDB.Close() })
	}
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	if err := dao.NewForkProfileDAO().Create(t.Context(), db, &entity.ForkDatasetProfile{KbID: "kb1", Profile: entity.ForkProfileV1, SettingsGeneration: 6}); err != nil {
		t.Fatal(err)
	}
	if err := dao.NewForkProfileDAO().SetVisionSettings(t.Context(), db, "kb1", recorded); err != nil {
		t.Fatal(err)
	}
	return db
}

// staleRecordIndex runs one index call of a run that read settings
// generation 5 (its fences pass: CurrentGeneration answers 5) against a
// profile already at 6, the vision collection absent, so the gateway's
// settings check calls Record, which goes to the real SQLStore. record wraps
// that store call; the call's error and the recorded settings are returned.
func staleRecordIndex(t *testing.T, sidecar *ProcessSidecar, record func(ctx context.Context, store func() error) error) (error, map[string]string, map[string]string) {
	t.Helper()
	recorded := visionSettings().Map()
	recorded["vision_quantization"] = "binary"
	db := recordGenerationDB(t, recorded)
	request, attempt := visionIndexInputs("t1")
	quantNone := visionSettings().Map()
	quantNone["vision_quantization"] = "none"
	attempt.Vision.Settings = quantNone
	attempt.SettingsGeneration = 5
	attempt.CurrentGeneration = func(context.Context) (int64, error) { return 5, nil }
	attempt.Vision.Recorded = func(ctx context.Context) (map[string]string, error) {
		return SQLStore{DB: db}.VisionSettings(ctx, "kb1")
	}
	attempt.Vision.Record = func(ctx context.Context, snapshot map[string]string) error {
		return record(ctx, func() error {
			return SQLStore{DB: db}.RecordVisionSettings(ctx, "kb1", attempt.SettingsGeneration, snapshot)
		})
	}
	sidecar.Command = visioncanonical.Command{Executable: sidecar.Command.Executable, Args: []string{"-test.run=^TestForkIndexSettingsHelperProcess$"},
		Env: []string{"FORKRUN_INDEX_HELPER=settings"}}
	_, err := sidecar.Index(context.Background(), request, attempt)
	after, readErr := SQLStore{DB: db}.VisionSettings(context.Background(), "kb1")
	if readErr != nil {
		t.Fatal(readErr)
	}
	return err, recorded, after
}

// P25: the guard is the firing site: the index call fails with
// ErrSettingsChanged through the gateway's refusal, and the record is unchanged.
func TestIndexRecordAtAStaleSettingsGenerationIsASettingsChange(t *testing.T) {
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	upstream := existsServer(t, func() (int, bool) { return http.StatusOK, false })
	sidecar := leaseSidecar(t, newMemLocks(), upstream.URL, executable, time.Second)
	sidecar.LockTTL, sidecar.LockRenewEvery = time.Minute, 20*time.Second
	callErr, before, after := staleRecordIndex(t, sidecar, func(_ context.Context, store func() error) error { return store() })
	var refusal *forkindex.Refusal
	if !errors.Is(callErr, ErrSettingsChanged) || !errors.As(callErr, &refusal) || refusal.Status != http.StatusForbidden {
		t.Fatalf("Index error = %v; want the gateway's 403 refusal carrying ErrSettingsChanged", callErr)
	}
	if LeaseLost(context.Background(), callErr) {
		t.Fatalf("Index error = %v; not a lost lease", callErr)
	}
	if !reflect.DeepEqual(after, before) {
		t.Fatalf("record after the refused write = %v; want %v unchanged", after, before)
	}
}

// P26: the same, with the tenant lease lapsing after the store's guarded write
// yielded the verdict and before Record returns it: the lease error wins, and
// ErrSettingsChanged is not folded in.
func TestIndexRecordVerdictUnderALostLeaseIsTheLeaseError(t *testing.T) {
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	upstream := existsServer(t, func() (int, bool) { return http.StatusOK, false })
	reg := newMemLocks()
	sidecar := leaseSidecar(t, reg, upstream.URL, executable, time.Second)
	renew := &atomic.Bool{}
	renew.Store(true)
	sidecar.CollectionLock = func(key string, _ time.Duration) Lock {
		return lapsingLock{Lock: reg.lock(key, time.Second), renew: renew}
	}
	sidecar.LockTTL, sidecar.LockRenewEvery = 90*time.Millisecond, 30*time.Millisecond
	var verdict error
	callErr, before, after := staleRecordIndex(t, sidecar, func(ctx context.Context, store func() error) error {
		verdict = store()
		// The lapse kills the child, which ends this request: its context is
		// the observed cancellation.
		renew.Store(false)
		select {
		case <-ctx.Done():
		case <-time.After(5 * time.Second):
			t.Error("the lease did not lapse")
		}
		return verdict
	})
	if !errors.Is(verdict, ErrSettingsChanged) {
		t.Fatalf("store verdict = %v; want ErrSettingsChanged", verdict)
	}
	if !errors.Is(callErr, errLeaseLost) || errors.Is(callErr, ErrSettingsChanged) || errors.Is(callErr, context.Canceled) {
		t.Fatalf("Index error = %v; want the lost lease alone", callErr)
	}
	if !reflect.DeepEqual(after, before) {
		t.Fatalf("record after the refused write = %v; want %v unchanged", after, before)
	}
}

// P27: the Record closure PrepareEnrich builds passes the verdict's settings
// generation, not 0 and not a live read.
func TestPrepareEnrichRecordsAtTheVerdictsSettingsGeneration(t *testing.T) {
	store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1, SettingsGeneration: 4,
		ParserConfig: entity.JSONMap{"vision_retrieval_id": "jina-v4@default@HuggingFace"}}, docConfig: &entity.ForkDocumentConfig{}}
	r, _ := enrichRunner(t, &enrichSidecar{call: doneCall("7")}, store)
	plan, err := r.PrepareEnrich(context.Background(), enrichInput(EnrichmentVerdict{Generation: "log-1", ExpectedVersion: "7",
		VisionForDoc: true, SettingsGeneration: 4}))
	if err != nil {
		t.Fatal(err)
	}
	store.generations = []int64{9}
	if err := plan.attempt.Record(context.Background(), map[string]string{"vision_quantization": "int8"}); err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(store.recordedAt, []int64{4}) {
		t.Fatalf("recorded at %v; want [4], the verdict's", store.recordedAt)
	}
}
