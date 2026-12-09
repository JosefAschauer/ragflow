package service

import (
	"context"
	"errors"
	"fmt"
	"reflect"
	"sort"
	"strings"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	taskpkg "ragflow/internal/ingestion/task"
	"ragflow/internal/ingestion/testutil"
	"ragflow/internal/visioncanonical"
)

// lockingDocStateSvc is a document-state service that serialises like the real
// one and keeps the metadata the finalizer writes.
type lockingDocStateSvc struct {
	stubDocStateSvc
	locked bool
}

func (s *lockingDocStateSvc) WithDocumentMetadataLock(ctx context.Context, docID string, fn func(context.Context) error) error {
	s.locked = true
	defer func() { s.locked = false }()
	return fn(ctx)
}

func (s *lockingDocStateSvc) SetDocumentMetadata(ctx context.Context, docID string, meta map[string]any) error {
	if !s.locked {
		panic("metadata written outside the document metadata lock")
	}
	s.metaData = meta
	return nil
}

// TestForkRunOutlineReachesDocumentMetadata pins L7/L19 and P-PARSERS T2 D4:
// a fork run's outline writes reach the document through the run's own replay,
// under the metadata lock, next to the stored system fields; the pipeline
// result carries no metadata, so upstream's merge and built-in step never run
// for it (M9); the counts are the run's absolute counts.
func TestForkRunOutlineReachesDocumentMetadata(t *testing.T) {
	outline := []any{
		map[string]any{"title": "Introduction", "level": 1},
		map[string]any{"title": "Method", "level": 1},
		map[string]any{"title": "Results", "level": 1},
	}
	name := "outline-fixture.pdf"
	begin := time.Now().Add(-3 * time.Second)
	taskCtx := &taskpkg.TaskContext{Doc: entity.Document{ID: "docling_outline", KbID: "trial-kb", Name: &name, ProcessBeginAt: &begin}}
	writes := []forkrun.MetadataWrite{{Writer: forkrun.WriterOutline, Meta: map[string]any{"outline": outline}},
		{Writer: forkrun.WriterOutline, Meta: map[string]any{"outline": outline}}}
	result := forkPipelineResult(taskCtx, &forkrun.Output{ChunkCount: 6, TokenCount: 24, MetadataWrites: writes}, time.Now())
	if result.ChunkCount != 6 || result.TokenConsumption != 24 || result.Duration < 3 || result.DocName != name || result.CompiledVariants != nil ||
		result.Metadata != nil || result.AutoMetadataEnabled || result.BuiltInMetadataConfig != nil {
		t.Fatalf("pipeline result = %+v", result)
	}

	svc := &lockingDocStateSvc{stubDocStateSvc: stubDocStateSvc{metaData: map[string]any{"_version": float64(3), "author": "stored"}}}
	if err := replayForkMetadata(t.Context(), svc, "docling_outline", writes); err != nil {
		t.Fatal(err)
	}
	(&docStateUpdater{docSvc: svc}).apply(t.Context(), result)
	got, ok := svc.metaData["outline"].([]any)
	if !ok || len(got) != 3 {
		t.Fatalf("outline = %#v", svc.metaData["outline"])
	}
	titles := make([]any, 0, 3)
	for _, entry := range got {
		titles = append(titles, entry.(map[string]any)["title"])
	}
	if !reflect.DeepEqual(titles, []any{"Introduction", "Method", "Results"}) {
		t.Fatalf("titles = %v", titles)
	}
	if svc.metaData["_version"] != float64(3) || svc.metaData["author"] != "stored" {
		t.Fatalf("stored fields lost: %#v", svc.metaData)
	}
}

// readFailingDocStateSvc fails the stored record's read.
type readFailingDocStateSvc struct{ stubDocStateSvc }

func (s *readFailingDocStateSvc) GetDocumentMetadataByID(context.Context, string) (map[string]any, error) {
	return nil, errors.New("metadata store unavailable")
}

// TestReplayForkMetadataWritesOnlyWhatItRead pins P-PARSERS T2 M8 and M9: no
// writes read and write nothing; a failed read writes nothing and is returned
// (the run logs it); a built-in write's update_time is the stored value, as
// the sidecar's fork code wrote it, and nothing else sets it.
func TestReplayForkMetadataWritesOnlyWhatItRead(t *testing.T) {
	svc := &stubDocStateSvc{}
	if err := replayForkMetadata(t.Context(), svc, "doc", nil); err != nil || svc.setCalled || len(svc.lockedDocs) != 0 {
		t.Fatalf("no writes: err %v, set %v, locked %v", err, svc.setCalled, svc.lockedDocs)
	}
	failing := &readFailingDocStateSvc{}
	writes := []forkrun.MetadataWrite{{Writer: forkrun.WriterBuiltIn, Meta: map[string]any{"update_time": "2026-12-03 10:00:00"}}}
	if err := replayForkMetadata(t.Context(), failing, "doc", writes); err == nil || failing.setCalled {
		t.Fatalf("read error: err %v, set %v", err, failing.setCalled)
	}
	stored := &lockingDocStateSvc{stubDocStateSvc: stubDocStateSvc{metaData: map[string]any{"update_time": "2020-01-01 00:00:00"}}}
	if err := replayForkMetadata(t.Context(), stored, "doc", writes); err != nil || stored.metaData["update_time"] != "2026-12-03 10:00:00" {
		t.Fatalf("built-in write: err %v, record %#v", err, stored.metaData)
	}
}

// refusingSidecar stands in for the sidecar's plan mode: it reports a stage the
// Go lifecycle does not admit, which only the fork runner turns into an error.
type refusingSidecar struct{ planned int }

func (s *refusingSidecar) ChildAdmission() *forkrun.ChildAdmission { return testAdmission() }
func (s *refusingSidecar) Plan(context.Context, visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
	s.planned++
	return &visioncanonical.PlanResult{Ranges: []visioncanonical.PlanRange{}, Refused: []string{"vision"}, QueueSuffix: "common"}, nil
}
func (s *refusingSidecar) Canonical(context.Context, []byte, visioncanonical.Expected, string) (*visioncanonical.Result, error) {
	return nil, errors.New("not reached")
}
func (s *refusingSidecar) Index(context.Context, visioncanonical.IndexRequest, forkrun.IndexAttempt) (*visioncanonical.IndexResult, error) {
	return nil, errors.New("not reached")
}

type sourceStore struct{ forkrun.SQLStore }

func (sourceStore) SourceBytes(context.Context, *entity.Document) ([]byte, error) {
	return []byte("%PDF"), nil
}

// TestDefaultRunDocumentTaskRoutesForkProfileDatasets pins L19: a dataset with
// the fork profile runs the fork runner (never the canvas pipeline), and a
// custom pipeline in such a dataset is refused.
func TestDefaultRunDocumentTaskRoutesForkProfileDatasets(t *testing.T) {
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	_, kbID, docID, taskID := testutil.SeedTestData(t, db, testutil.WithTenantID("tenant-1"), testutil.WithKBID("kb-1"),
		testutil.WithDocID("doc-1"), testutil.WithTaskID("task-1"))
	if err := db.Create(&entity.ForkDatasetProfile{KbID: kbID, Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Model(&entity.Document{}).Where("id = ?", docID).Update("size", len("%PDF")).Error; err != nil {
		t.Fatal(err)
	}
	sidecar := &refusingSidecar{}
	ingestor := newUnitIngestor("test", 1)
	ingestor.fork = &forkrun.Runner{Sidecar: sidecar, Store: sourceStore{forkrun.SQLStore{DB: db}}}
	logID := "log-1"
	task := &entity.IngestionTask{ID: taskID, DocumentID: docID, DatasetID: kbID, Status: common.RUNNING, PipelineLogID: &logID}

	err := ingestor.defaultRunDocumentTask(context.Background(), task)
	if !errors.Is(err, forkrun.ErrNotAdmitted) || sidecar.planned != 1 {
		t.Fatalf("err = %v, plans = %d; want the fork runner's refusal", err, sidecar.planned)
	}

	if err := db.Model(&entity.Document{}).Where("id = ?", docID).Update("pipeline_id", "canvas-1").Error; err != nil {
		t.Fatal(err)
	}
	err = ingestor.defaultRunDocumentTask(context.Background(), task)
	if err == nil || !strings.Contains(err.Error(), "custom pipelines are refused") || sidecar.planned != 1 {
		t.Fatalf("canvas pipeline in a fork dataset: err = %v, plans = %d", err, sidecar.planned)
	}
}

// fakeForkLock is a fork lease lock: acquirable or not, renewing or not.
type fakeForkLock struct {
	acquire, renew bool
	err            error
	released       *int
	onAcquire      func()
}

func (l fakeForkLock) AcquireWithin(context.Context) (bool, error) {
	if l.onAcquire != nil {
		l.onAcquire()
	}
	return l.acquire, l.err
}
func (l fakeForkLock) Renew(context.Context) bool { return l.renew }
func (l fakeForkLock) Release(context.Context) bool {
	if l.released != nil {
		*l.released++
	}
	return true
}

// useRunLocks replaces the run-lease lock factory for one test.
func useRunLocks(t *testing.T, locks func(docID, owner string) (forkrun.Lock, error)) {
	previous := forkrun.RunLocks
	forkrun.RunLocks = locks
	t.Cleanup(func() { forkrun.RunLocks = previous })
}

// useFreeVGKeys gives a real forkrun.EnginePurger free visual-graph keys: the
// fence and the detach mutex are always acquired, bump-pending is not kept.
func useFreeVGKeys(t *testing.T) {
	raise, lower, fence, detach := forkrun.RaiseBumpPending, forkrun.LowerBumpPending, forkrun.VGFenceLocks, forkrun.VGDetachLocks
	t.Cleanup(func() {
		forkrun.RaiseBumpPending, forkrun.LowerBumpPending, forkrun.VGFenceLocks, forkrun.VGDetachLocks = raise, lower, fence, detach
	})
	free := func(string, string) (forkrun.Lock, error) { return fakeForkLock{acquire: true, renew: true}, nil }
	forkrun.RaiseBumpPending = func(context.Context, string) error { return nil }
	forkrun.LowerBumpPending = func(context.Context, string) error { return nil }
	forkrun.VGFenceLocks, forkrun.VGDetachLocks = free, free
}

// TestForkRunLeaseGuardsOnlyForkDocuments pins L24: a fork-profile document is
// run only under its lease, and a delivery that cannot take it does not run;
// other datasets are not leased.
func TestForkRunLeaseGuardsOnlyForkDocuments(t *testing.T) {
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	_, kbID, docID, taskID := testutil.SeedTestData(t, db, testutil.WithTenantID("tenant-1"), testutil.WithKBID("kb-1"),
		testutil.WithDocID("doc-1"), testutil.WithTaskID("task-1"))
	task := &entity.IngestionTask{ID: taskID, DocumentID: docID, DatasetID: kbID}
	ingestor := newUnitIngestor("test", 1)
	docs := []string{}
	useRunLocks(t, func(doc, _ string) (forkrun.Lock, error) {
		docs = append(docs, doc)
		return fakeForkLock{acquire: false}, nil
	})
	if _, _, err := ingestor.leaseForkRun(t.Context(), task); err != nil || len(docs) != 0 {
		t.Fatalf("a non-fork dataset must run unleased: err=%v locks=%v", err, docs)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: kbID, Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	if _, _, err := ingestor.leaseForkRun(t.Context(), task); !errors.Is(err, forkrun.ErrLeaseUnavailable) || len(docs) != 1 || docs[0] != docID {
		t.Fatalf("a held lease must keep this delivery from running: err=%v locks=%v", err, docs)
	}
	released := 0
	useRunLocks(t, func(string, string) (forkrun.Lock, error) {
		return fakeForkLock{acquire: true, renew: true, released: &released}, nil
	})
	ctx, release, err := ingestor.leaseForkRun(t.Context(), task)
	if err != nil || ctx.Err() != nil {
		t.Fatalf("an acquirable lease: err=%v ctx=%v", err, ctx.Err())
	}
	release()
	if released != 1 {
		t.Fatalf("lease released %d times, want 1", released)
	}
}

// TestForkRunLeaseDispositions pins the delivery path of L24: a busy lease
// renews the broker lease (redelivered later), a lease that cannot be checked
// nacks; neither runs the document nor settles the task.
func TestForkRunLeaseDispositions(t *testing.T) {
	cases := []struct {
		name               string
		lock               fakeForkLock
		nacks, inProgressN int64
	}{
		{"busy", fakeForkLock{acquire: false}, 0, 1},
		{"unreachable", fakeForkLock{err: errors.New("kvrocks down")}, 1, 0},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			db := testutil.SetupTestDB(t)
			t.Cleanup(testutil.ReplaceDBForTest(t, db))
			_, kbID, _, taskID := testutil.SeedTestData(t, db)
			if err := db.Model(&entity.IngestionTask{}).Where("id = ?", taskID).Update("status", common.SCHEDULED).Error; err != nil {
				t.Fatal(err)
			}
			if err := db.Create(&entity.ForkDatasetProfile{KbID: kbID, Profile: entity.ForkProfileV1}).Error; err != nil {
				t.Fatal(err)
			}
			useRunLocks(t, func(string, string) (forkrun.Lock, error) { return tc.lock, nil })
			ingestor := newUnitIngestor("test-fork-lease", 1)
			ingestor.runDocumentTask = func(context.Context, *entity.IngestionTask) error {
				t.Fatal("the document ran without its lease")
				return nil
			}
			handle := &fakeTaskHandle{msg: common.TaskMessage{TaskID: taskID, TaskType: common.TaskTypeIngestionTask}}
			ingestor.handleAndExecute(nil, handle)
			if handle.acks.Load() != 0 || handle.nacks.Load() != tc.nacks || handle.inProgress.Load() != tc.inProgressN {
				t.Fatalf("acks=%d nacks=%d inProgress=%d; want 0/%d/%d", handle.acks.Load(), handle.nacks.Load(),
					handle.inProgress.Load(), tc.nacks, tc.inProgressN)
			}
			if !ingestor.claimTask(taskID) {
				t.Fatal("the task claim was not released")
			}
		})
	}
}

// TestLostForkLeaseLeavesTheTaskForRedelivery pins that a run whose lease was
// lost ends without a terminal status and is never recorded as a user stop
// (C20: the tag took the Redis cancel flag away), on both of runTask's cancel
// branches: the context already ended before the run, and the run returning
// the cancel. A plain cancel on the same fixture is a user stop. Each cell
// fixes its branch: the pre-run cells end the context before runTask, the
// post-run cells end it inside the run, with the lease renewing until then.
func TestLostForkLeaseLeavesTheTaskForRedelivery(t *testing.T) {
	lostLease := func(t *testing.T) (ctx context.Context, end func()) {
		lock := &renewableLock{}
		lock.renew.Store(true)
		held, release, err := forkrun.HoldLease(context.Background(), lock, 30*time.Millisecond, 10*time.Millisecond)
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(release)
		return held, func() {
			lock.renew.Store(false)
			select {
			case <-held.Done():
			case <-time.After(2 * time.Second):
				t.Fatal("the lease did not lapse")
			}
		}
	}
	userStop := func(t *testing.T) (context.Context, func()) {
		ctx, cancel := context.WithCancel(context.Background())
		t.Cleanup(cancel)
		return ctx, cancel
	}
	for _, tc := range []struct {
		name    string
		cancel  func(t *testing.T) (context.Context, func())
		preRun  bool
		stopped bool
	}{
		{"lost lease before the run", lostLease, true, false},
		{"lost lease during the run", lostLease, false, false},
		{"user stop before the run", userStop, true, true},
		{"user stop during the run", userStop, false, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			f := newDoneGateFixture(t)
			ctx, end := tc.cancel(t)
			ran := false
			f.ingestor.runDocumentTask = func(runCtx context.Context, _ *entity.IngestionTask) error {
				ran = true
				if tc.preRun {
					t.Error("the run started; want runTask's pre-run branch")
					return nil
				}
				if runCtx.Err() != nil {
					t.Error("the context ended before the run; want runTask's post-run branch")
				}
				end()
				return runCtx.Err()
			}
			if tc.preRun {
				end()
			}
			settled := f.runTask(t, ctx)
			status, messages := f.terminal(t)
			if tc.stopped {
				if !settled || f.status(t) != common.STOPPED || len(messages) != 1 || messages[0] != "Task stopped by user." {
					t.Fatalf("settled %v, task %s, run log %s %v; want STOPPED and the user-stop log", settled, f.status(t), status, messages)
				}
			} else if settled || f.status(t) != common.RUNNING || len(messages) != 0 || status == string(entity.TaskStatusCancel) {
				t.Fatalf("settled %v, task %s, run log %s %v; want it left RUNNING for redelivery, never a user stop", settled, f.status(t), status, messages)
			}
			if ran == tc.preRun {
				t.Fatalf("run started %v; want %v", ran, !tc.preRun)
			}
		})
	}
}

type recordingPurger struct {
	docs []string
	err  error
}

func (p *recordingPurger) PurgeDocument(_ context.Context, _, _, docID string) error {
	p.docs = append(p.docs, docID)
	return p.err
}

// TestForkPurgeSweepPurgesFailedAndStoppedRuns pins L23/L24: the sweep purges
// fork-profile documents whose run ended FAILED or STOPPED and left ledger
// rows, zeroes their document counts, and leaves completed runs and other
// datasets alone. The knowledge-base delta is ApplyDocCounts' own (L16).
func TestForkPurgeSweepPurgesFailedAndStoppedRuns(t *testing.T) {
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	seed := func(kb, doc, task, status string, fork bool) {
		testutil.SeedTestData(t, db, testutil.WithTenantID("tenant-"+kb), testutil.WithKBID(kb), testutil.WithDocID(doc), testutil.WithTaskID(task))
		if err := db.Model(&entity.IngestionTask{}).Where("id = ?", task).Update("status", status).Error; err != nil {
			t.Fatal(err)
		}
		if err := db.Create(&entity.Task{ID: "range-" + doc, DocID: doc}).Error; err != nil {
			t.Fatal(err)
		}
		if err := db.Model(&entity.Document{}).Where("id = ?", doc).Updates(map[string]any{"chunk_num": 3, "token_num": 30}).Error; err != nil {
			t.Fatal(err)
		}
		if fork {
			if err := db.Create(&entity.ForkDatasetProfile{KbID: kb, Profile: entity.ForkProfileV1}).Error; err != nil && !strings.Contains(err.Error(), "UNIQUE") {
				t.Fatal(err)
			}
		}
	}
	seed("kb-fork", "doc-failed", "task-failed", common.FAILED, true)
	seed("kb-fork2", "doc-stopped", "task-stopped", common.STOPPED, true)
	seed("kb-fork3", "doc-done", "task-done", common.COMPLETED, true)
	seed("kb-plain", "doc-plain", "task-plain", common.FAILED, false)
	purger := &recordingPurger{}
	ingestor := newUnitIngestor("test", 1)
	ingestor.fork = &forkrun.Runner{Purger: purger}
	useRunLocks(t, func(string, string) (forkrun.Lock, error) { return fakeForkLock{acquire: true, renew: true}, nil })
	ingestor.sweepForkPurges(db)
	sort.Strings(purger.docs)
	if fmt.Sprint(purger.docs) != "[doc-failed doc-stopped]" {
		t.Fatalf("purged %v, want the failed and stopped fork documents only", purger.docs)
	}
	var doc entity.Document
	if err := db.First(&doc, "id = ?", "doc-failed").Error; err != nil || doc.ChunkNum != 0 || doc.TokenNum != 0 {
		t.Fatalf("failed document counts = %d/%d, %v; want zeroed", doc.ChunkNum, doc.TokenNum, err)
	}
	var done entity.Document
	if err := db.First(&done, "id = ?", "doc-done").Error; err != nil || done.ChunkNum != 3 {
		t.Fatalf("a completed document was touched: %d, %v", done.ChunkNum, err)
	}
}

// TestForkPurgeSweepRechecksUnderTheLease pins L24: a rerun that completed
// between the sweep's read and its lease is not purged.
func TestForkPurgeSweepRechecksUnderTheLease(t *testing.T) {
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	_, kbID, docID, taskID := testutil.SeedTestData(t, db, testutil.WithTenantID("tenant-1"), testutil.WithKBID("kb-1"),
		testutil.WithDocID("doc-1"), testutil.WithTaskID("task-1"))
	for _, row := range []any{&entity.ForkDatasetProfile{KbID: kbID, Profile: entity.ForkProfileV1}, &entity.Task{ID: "range-1", DocID: docID}} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	if err := db.Model(&entity.IngestionTask{}).Where("id = ?", taskID).Update("status", common.FAILED).Error; err != nil {
		t.Fatal(err)
	}
	rerunCompletes := func() {
		if err := db.Model(&entity.IngestionTask{}).Where("id = ?", taskID).Update("status", common.COMPLETED).Error; err != nil {
			t.Error(err)
		}
	}
	useRunLocks(t, func(string, string) (forkrun.Lock, error) {
		return fakeForkLock{acquire: true, renew: true, onAcquire: rerunCompletes}, nil
	})
	purger := &recordingPurger{}
	ingestor := newUnitIngestor("test", 1)
	ingestor.fork = &forkrun.Runner{Purger: purger}
	ingestor.sweepForkPurges(db)
	if len(purger.docs) != 0 {
		t.Fatalf("purged %v after the rerun completed", purger.docs)
	}
}

// TestForkPurgeZeroesCountsBeforeTheLedgerGoes pins the sweep's order: counts
// are zeroed before the purge removes the ledger, so a failed purge leaves
// the document a candidate with consistent counts.
func TestForkPurgeZeroesCountsBeforeTheLedgerGoes(t *testing.T) {
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	_, kbID, docID, taskID := testutil.SeedTestData(t, db, testutil.WithTenantID("tenant-1"), testutil.WithKBID("kb-1"),
		testutil.WithDocID("doc-1"), testutil.WithTaskID("task-1"))
	for _, row := range []any{&entity.ForkDatasetProfile{KbID: kbID, Profile: entity.ForkProfileV1}, &entity.Task{ID: "range-1", DocID: docID}} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	if err := db.Model(&entity.IngestionTask{}).Where("id = ?", taskID).Update("status", common.STOPPED).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Model(&entity.Document{}).Where("id = ?", docID).Updates(map[string]any{"chunk_num": 3, "token_num": 30}).Error; err != nil {
		t.Fatal(err)
	}
	useRunLocks(t, func(string, string) (forkrun.Lock, error) { return fakeForkLock{acquire: true, renew: true}, nil })
	purger := &recordingPurger{err: errors.New("object store down")}
	ingestor := newUnitIngestor("test", 1)
	ingestor.fork = &forkrun.Runner{Purger: purger}
	ingestor.sweepForkPurges(db)
	var doc entity.Document
	if err := db.First(&doc, "id = ?", docID).Error; err != nil || doc.ChunkNum != 0 || doc.TokenNum != 0 || len(purger.docs) != 1 {
		t.Fatalf("counts %d/%d (%v), purges %v; want zeroed before the failed purge", doc.ChunkNum, doc.TokenNum, err, purger.docs)
	}
	candidates, err := forkPurgeCandidates(t.Context(), db, docID)
	if err != nil || len(candidates) != 1 {
		t.Fatalf("candidates %v, %v; want the document kept for the next sweep", candidates, err)
	}
}

// TestForkRunLeaseHeldForTheRunAndReleased pins the RUNNING case of L24: the
// lease is taken before the document state is reset (the run sees it held)
// and released once the delivery has settled.
func TestForkRunLeaseHeldForTheRunAndReleased(t *testing.T) {
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	_, kbID, _, taskID := testutil.SeedTestData(t, db)
	if err := db.Model(&entity.IngestionTask{}).Where("id = ?", taskID).Update("status", common.SCHEDULED).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: kbID, Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	acquired, released := 0, 0
	useRunLocks(t, func(string, string) (forkrun.Lock, error) {
		return fakeForkLock{acquire: true, renew: true, released: &released, onAcquire: func() { acquired++ }}, nil
	})
	ingestor := newUnitIngestor("test-fork-lease", 1)
	ran := false
	ingestor.runDocumentTask = func(context.Context, *entity.IngestionTask) error {
		ran = true
		if acquired != 1 || released != 0 {
			t.Errorf("run without its lease held: acquired=%d released=%d", acquired, released)
		}
		return nil
	}
	handle := &fakeTaskHandle{msg: common.TaskMessage{TaskID: taskID, TaskType: common.TaskTypeIngestionTask}}
	ingestor.handleAndExecute(nil, handle)
	if !ran || acquired != 1 || released != 1 || handle.acks.Load() != 1 {
		t.Fatalf("ran=%v acquired=%d released=%d acks=%d; want one leased run, released and acked", ran, acquired, released, handle.acks.Load())
	}
}
