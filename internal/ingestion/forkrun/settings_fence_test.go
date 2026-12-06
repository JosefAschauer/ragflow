package forkrun

import (
	"context"
	"errors"
	"net/http"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/visioncanonical"
)

// TestIndexLockKeyIsTheTenantCollectionLock pins the lock identity the
// settings route shares with every index call (Gate F F-f, plan v2.1):
// forkindex_ragflow_<tenant_id>, for text-only and vision ranges alike.
func TestIndexLockKeyIsTheTenantCollectionLock(t *testing.T) {
	if got := IndexLockKey(TenantCollection("t1")); got != "forkindex_ragflow_t1" {
		t.Fatalf("lock key = %q", got)
	}
}

// TestIndexFencesASettingsChange pins the run fence (plan v2.2 "Fence"): a
// text-only index call reads the dataset's settings generation after it took
// the tenant lock, and a generation other than the run's fails the call by
// name before the gateway or the sidecar process exists; the lock is
// released. An attempt without a reader fails closed; a failed read fails
// the call.
func TestIndexFencesASettingsChange(t *testing.T) {
	for name, c := range map[string]struct {
		current func() (int64, error)
		nilRead bool
		want    func(error) bool
	}{
		"changed":    {current: func() (int64, error) { return 4, nil }, want: func(err error) bool { return errors.Is(err, ErrSettingsChanged) }},
		"read fails": {current: func() (int64, error) { return 0, errors.New("db down") }, want: func(err error) bool { return strings.Contains(err.Error(), "settings fence: db down") }},
		"no reader":  {nilRead: true, want: func(err error) bool { return strings.Contains(err.Error(), "carries no settings fence") }},
		"unchanged": {current: func() (int64, error) { return 3, nil }, want: func(err error) bool {
			return !errors.Is(err, ErrSettingsChanged) && !strings.Contains(err.Error(), "fence")
		}},
	} {
		t.Run(name, func(t *testing.T) {
			reg := newMemLocks()
			sidecar := earlyCheckSidecar(t, "http://127.0.0.1:1", reg)
			sidecar.HTTPClient = http.DefaultClient
			heldAtRead := false
			attempt := IndexAttempt{TenantID: "t1", Collection: "ragflow_t1", KBID: "kb1", DocID: "doc1", TaskID: "task1", SettingsGeneration: 3}
			if !c.nilRead {
				attempt.CurrentGeneration = func(context.Context) (int64, error) {
					reg.mu.Lock()
					heldAtRead = reg.held["forkindex_ragflow_t1"]
					reg.mu.Unlock()
					return c.current()
				}
			}
			_, err := sidecar.Index(context.Background(), visioncanonical.IndexRequest{}, attempt)
			if err == nil || !c.want(err) {
				t.Fatalf("Index error = %v", err)
			}
			if !c.nilRead && !heldAtRead {
				t.Fatal("the generation was read without the tenant lock")
			}
			if want := []string{"acquire forkindex_ragflow_t1", "release forkindex_ragflow_t1"}; !reflect.DeepEqual(reg.snapshot(), want) {
				t.Fatalf("lock events = %v", reg.snapshot())
			}
		})
	}
}

// TestRunCarriesTheSettingsGeneration pins that every index attempt carries
// the generation of the profile the run read its configuration from, and a
// reader of the dataset's current one.
func TestRunCarriesTheSettingsGeneration(t *testing.T) {
	sidecar := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
	store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1, SettingsGeneration: 7},
		generations: []int64{9}}
	if _, err := testRunner(sidecar, store, &fakePurger{}).Run(context.Background(), testInput(), nil); err != nil {
		t.Fatal(err)
	}
	if len(sidecar.indexed) != 2 {
		t.Fatalf("index attempts = %d", len(sidecar.indexed))
	}
	for i, attempt := range sidecar.indexed {
		if attempt.SettingsGeneration != 7 || attempt.CurrentGeneration == nil {
			t.Fatalf("attempt %d generation = %d, reader %v", i, attempt.SettingsGeneration, attempt.CurrentGeneration != nil)
		}
	}
	if got, err := sidecar.indexed[0].CurrentGeneration(context.Background()); err != nil || got != 9 || store.generationReads != 1 {
		t.Fatalf("reader = %d, %v (reads %d); want the store's current generation", got, err, store.generationReads)
	}
}

// TestIndexFencesAStaleVisionRange pins the fence's first check (review_f_f
// finding 6): a vision range of a run whose settings changed fails with
// ErrSettingsChanged under the vision lease, before the early settings check
// (whose mismatch the stale settings would meet) and before the tenant lock.
func TestIndexFencesAStaleVisionRange(t *testing.T) {
	server := existsServer(t, func() (int, bool) { return http.StatusOK, true })
	requested := visionSettings().Map()
	requested["vision_quantization"] = "binary"
	rec := &settingsRecord{record: visionSettings().Map()}
	vision := rec.attempt()
	vision.Settings = requested
	reg := newMemLocks()
	sidecar := earlyCheckSidecar(t, server.URL, reg)
	_, err := sidecar.Index(context.Background(), visioncanonical.IndexRequest{VisionModelConfig: &visioncanonical.VisionModelConfig{}},
		IndexAttempt{TenantID: "t1", Collection: "ragflow_t1", Vision: vision, SettingsGeneration: 1,
			CurrentGeneration: func(context.Context) (int64, error) { return 2, nil }})
	if !errors.Is(err, ErrSettingsChanged) {
		t.Fatalf("Index error = %v; want ErrSettingsChanged", err)
	}
	if want := []string{"acquire " + VisionRuntimeLease, "release " + VisionRuntimeLease}; !reflect.DeepEqual(reg.snapshot(), want) {
		t.Fatalf("lock events = %v; want the vision lease only", reg.snapshot())
	}
}

// TestIndexReportsAMismatchAfterAGenerationChangeAsSuch pins review_f_f_fix
// N5: a settings change committed between the fence's first check and the
// early settings check surfaces as ErrSettingsChanged, not as the mismatch
// the stale settings meet; with an unchanged generation the mismatch stays.
func TestIndexReportsAMismatchAfterAGenerationChangeAsSuch(t *testing.T) {
	for name, second := range map[string]int64{"moved": 2, "unchanged": 1} {
		t.Run(name, func(t *testing.T) {
			server := existsServer(t, func() (int, bool) { return http.StatusOK, true })
			requested := visionSettings().Map()
			requested["vision_quantization"] = "binary"
			rec := &settingsRecord{record: visionSettings().Map()}
			vision := rec.attempt()
			vision.Settings = requested
			reads := 0
			sidecar := earlyCheckSidecar(t, server.URL, newMemLocks())
			_, err := sidecar.Index(context.Background(), visioncanonical.IndexRequest{VisionModelConfig: &visioncanonical.VisionModelConfig{}},
				IndexAttempt{TenantID: "t1", Collection: "ragflow_t1", Vision: vision, SettingsGeneration: 1,
					CurrentGeneration: func(context.Context) (int64, error) {
						reads++
						if reads == 1 {
							return 1, nil
						}
						return second, nil
					}})
			var mismatch *VisionSettingsMismatch
			if second == 2 && !errors.Is(err, ErrSettingsChanged) {
				t.Fatalf("Index error = %v; want ErrSettingsChanged", err)
			}
			if second == 1 && !errors.As(err, &mismatch) {
				t.Fatalf("Index error = %v; want the mismatch", err)
			}
		})
	}
}
