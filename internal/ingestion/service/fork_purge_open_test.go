package service

import (
	"context"
	"errors"
	"fmt"
	"sort"
	"sync"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/testutil"
	"ragflow/internal/storage"

	"gorm.io/gorm"
)

// Pins of the purge-open re-run (VG unit plan U5; design §8 row 4, §9 row 7 as
// amended by §10, §10.1 row 5): the sweep selects a document with a
// purge-open row whatever its ingestion tasks, and a run finishes such a purge.

// openPurgeEngine is a document engine with a text store and an owner
// detach, whose text delete fails while failText is set; it has no metadata
// store and no image references.
type openPurgeEngine struct {
	engine.DocEngine
	mu          sync.Mutex
	failText    bool
	textDeletes int
	detaches    int
}

func (e *openPurgeEngine) ChunkStoreExists(context.Context, string, string) (bool, error) {
	return true, nil
}
func (e *openPurgeEngine) MetadataStoreExists(context.Context, string) (bool, error) {
	return false, nil
}
func (e *openPurgeEngine) Search(context.Context, *types.SearchRequest) (*types.SearchResult, error) {
	return &types.SearchResult{}, nil
}
func (e *openPurgeEngine) DeleteChunks(context.Context, map[string]any, string, string) (int64, error) {
	e.mu.Lock()
	defer e.mu.Unlock()
	if e.failText {
		return 0, errors.New("text store down")
	}
	e.textDeletes++
	return 1, nil
}
func (e *openPurgeEngine) DetachDocumentOwner(context.Context, string, string, string) error {
	e.mu.Lock()
	defer e.mu.Unlock()
	e.detaches++
	return nil
}
func (e *openPurgeEngine) steps() (int, int) {
	e.mu.Lock()
	defer e.mu.Unlock()
	return e.textDeletes, e.detaches
}

// openPurgeVision is a vision store whose point delete fails while fail is set.
type openPurgeVision struct {
	forkrun.VisionLifecycle
	fail    bool
	deletes int
}

func (v *openPurgeVision) VisionDocumentImageIDs(context.Context, string, string, int64, string) ([]string, error) {
	return nil, nil
}
func (v *openPurgeVision) DeleteVisionDocumentPoints(context.Context, string, string, int64, string) (int, error) {
	if v.fail {
		return 0, errors.New("vision store down")
	}
	v.deletes++
	return 1, nil
}

// seedForkDoc seeds a fork-profile document with counts 3/30 and its ingestion
// task in status; ledger adds one completed range row.
func seedForkDoc(t *testing.T, db *gorm.DB, kb, doc, task, status string, fork, ledger bool) {
	t.Helper()
	testutil.SeedTestData(t, db, testutil.WithTenantID("tenant-"+kb), testutil.WithKBID(kb), testutil.WithDocID(doc), testutil.WithTaskID(task))
	steps := []func() error{
		func() error {
			return db.Model(&entity.IngestionTask{}).Where("id = ?", task).Update("status", status).Error
		},
		func() error {
			return db.Model(&entity.Document{}).Where("id = ?", doc).Updates(map[string]any{"chunk_num": 3, "token_num": 30}).Error
		},
	}
	if fork {
		steps = append(steps, func() error {
			return db.Create(&entity.ForkDatasetProfile{KbID: kb, Profile: entity.ForkProfileV1}).Error
		})
	}
	if ledger {
		steps = append(steps, func() error { return db.Create(&entity.Task{ID: "range-" + doc, DocID: doc, Progress: 1}).Error })
	}
	for _, step := range steps {
		if err := step(); err != nil {
			t.Fatal(err)
		}
	}
}

// openPurge writes the document's purge-open row (and the dataset's token) as
// a purge's first change does.
func openPurge(t *testing.T, db *gorm.DB, kb, doc string) {
	t.Helper()
	if err := db.Transaction(func(tx *gorm.DB) error { return dao.BumpPurgeToken(t.Context(), tx, kb, doc) }); err != nil {
		t.Fatal(err)
	}
}

func hasPurgeOpen(t *testing.T, db *gorm.DB, doc string) bool {
	t.Helper()
	var n int64
	if err := db.Model(&entity.Task{}).Where("doc_id = ? AND task_type = ?", doc, dao.VisualGraphPurgingTaskType).Count(&n).Error; err != nil {
		t.Fatal(err)
	}
	return n > 0
}

func ledgerRows(t *testing.T, db *gorm.DB, doc string) int64 {
	t.Helper()
	var n int64
	if err := db.Model(&entity.Task{}).Where("doc_id = ? AND task_type = ''", doc).Count(&n).Error; err != nil {
		t.Fatal(err)
	}
	return n
}

func docCounts(t *testing.T, db *gorm.DB, doc string) (int64, int64) {
	t.Helper()
	var d entity.Document
	if err := db.First(&d, "id = ?", doc).Error; err != nil {
		t.Fatal(err)
	}
	return d.ChunkNum, d.TokenNum
}

func vgToken(t *testing.T, db *gorm.DB, kb string) string {
	t.Helper()
	var digests []*string
	if err := db.Model(&entity.Task{}).Where("doc_id = ? AND task_type = ?", kb, dao.VisualGraphDueTaskType).Pluck("digest", &digests).Error; err != nil {
		t.Fatal(err)
	}
	if len(digests) == 0 || digests[0] == nil {
		return ""
	}
	return *digests[0]
}

// sweepIngestor is an ingestor whose sweep purges with purger under free leases.
func sweepIngestor(t *testing.T, purger forkrun.Purger) *Ingestor {
	t.Helper()
	useRunLocks(t, func(string, string) (forkrun.Lock, error) { return fakeForkLock{acquire: true, renew: true}, nil })
	ingestor := newUnitIngestor("test", 1, []string{"pdf"})
	ingestor.fork = &forkrun.Runner{Purger: purger}
	return ingestor
}

// TestPurgeOpenCandidates pins the candidate set, one cell per shape: a
// COMPLETED document with a purge-open row is selected (the OR branch, not
// ANDed into the FAILED/STOPPED join); a FAILED one with ledger rows and a
// purge-open row is selected once; a purge-open row in a dataset without a
// fork profile, a COMPLETED document with only ledger rows, and the dataset's
// own visual-graph rows (doc_id = kb_id) select nothing. The recheck (docID
// set) returns exactly that document.
func TestPurgeOpenCandidates(t *testing.T) {
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	seedForkDoc(t, db, "kb-a", "doc-open", "task-open", common.COMPLETED, true, true)
	seedForkDoc(t, db, "kb-b", "doc-both", "task-both", common.FAILED, true, true)
	seedForkDoc(t, db, "kb-c", "doc-plain", "task-plain", common.COMPLETED, false, false)
	seedForkDoc(t, db, "kb-d", "doc-done", "task-done", common.COMPLETED, true, true)
	openPurge(t, db, "kb-a", "doc-open")
	openPurge(t, db, "kb-b", "doc-both")
	openPurge(t, db, "kb-c", "doc-plain")
	// Dataset-level rows of a fork dataset: the due marker (with its token),
	// the build row, and a purging-typed row keyed on the dataset.
	openPurge(t, db, "kb-d", "")
	for _, row := range []*entity.Task{{ID: "vg-build-d", DocID: "kb-d", TaskType: dao.VisualGraphTaskType},
		{ID: "vg-purging-d", DocID: "kb-d", TaskType: dao.VisualGraphPurgingTaskType}} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	ids := func(docID string) string {
		t.Helper()
		candidates, err := forkPurgeCandidates(t.Context(), db, docID)
		if err != nil {
			t.Fatal(err)
		}
		var out []string
		for _, c := range candidates {
			out = append(out, c.DocID+"@"+c.KbID+"@"+c.TenantID)
		}
		sort.Strings(out)
		return fmt.Sprint(out)
	}
	if got := ids(""); got != "[doc-both@kb-b@tenant-kb-b doc-open@kb-a@tenant-kb-a]" {
		t.Fatalf("candidates = %s; want doc-open and doc-both, once each", got)
	}
	for docID, want := range map[string]string{"doc-open": "[doc-open@kb-a@tenant-kb-a]", "doc-both": "[doc-both@kb-b@tenant-kb-b]",
		"doc-done": "[]", "doc-plain": "[]", "kb-d": "[]"} {
		if got := ids(docID); got != want {
			t.Fatalf("recheck of %s = %s; want %s", docID, got, want)
		}
	}
}

// TestSweepFinishesAFailedDeletePurgeOfACompletedDocument pins r6-8: a
// delete-purge (Guard.Purge) of a COMPLETED document fails after it opened;
// the document has no FAILED or STOPPED ingestion task, and the sweep still
// purges it: the text delete re-runs, the ledger and the purge-open row go.
func TestSweepFinishesAFailedDeletePurgeOfACompletedDocument(t *testing.T) {
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	useFreeVGKeys(t)
	seedForkDoc(t, db, "kb-1", "doc-1", "task-1", common.COMPLETED, true, true)
	eng := &openPurgeEngine{failText: true}
	purger := forkrun.EnginePurger{DB: db, Engine: eng, Objects: storage.NewMemoryStorage()}
	ingestor := sweepIngestor(t, purger)
	guard, err := forkrun.HoldGuard(t.Context(), purger, []forkrun.Target{{TenantID: "tenant-kb-1", KbID: "kb-1", DocID: "doc-1"}})
	if err != nil {
		t.Fatal(err)
	}
	if err := guard.Purge(); err == nil {
		t.Fatal("the delete-purge must fail while the text store is down")
	}
	guard.Release()
	if !hasPurgeOpen(t, db, "doc-1") || ledgerRows(t, db, "doc-1") != 1 {
		t.Fatalf("after the failed delete-purge: purge-open %v, ledger %d", hasPurgeOpen(t, db, "doc-1"), ledgerRows(t, db, "doc-1"))
	}
	eng.failText = false
	ingestor.sweepForkPurges(db)
	if texts, _ := eng.steps(); texts != 1 || hasPurgeOpen(t, db, "doc-1") || ledgerRows(t, db, "doc-1") != 0 {
		t.Fatalf("after the sweep: text deletes %d, purge-open %v, ledger %d; want purged and the row gone",
			texts, hasPurgeOpen(t, db, "doc-1"), ledgerRows(t, db, "doc-1"))
	}
	if chunks, tokens := docCounts(t, db, "doc-1"); chunks != 0 || tokens != 0 {
		t.Fatalf("counts %d/%d; the purged output is counted out", chunks, tokens)
	}
}

// TestSweepSkipsAPurgeOpenRowThatVanished pins the recheck (§9 row 7): a
// purge-open row deleted between the sweep's read and its lease (a purge
// finished) leaves the document unpurged and its counts unchanged.
func TestSweepSkipsAPurgeOpenRowThatVanished(t *testing.T) {
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	seedForkDoc(t, db, "kb-1", "doc-1", "task-1", common.COMPLETED, true, true)
	openPurge(t, db, "kb-1", "doc-1")
	purger := &recordingPurger{}
	ingestor := sweepIngestor(t, purger)
	useRunLocks(t, func(string, string) (forkrun.Lock, error) {
		return fakeForkLock{acquire: true, renew: true, onAcquire: func() {
			if err := db.Where("doc_id = ? AND task_type = ?", "doc-1", dao.VisualGraphPurgingTaskType).Delete(&entity.Task{}).Error; err != nil {
				t.Error(err)
			}
		}}, nil
	})
	ingestor.sweepForkPurges(db)
	if chunks, tokens := docCounts(t, db, "doc-1"); len(purger.docs) != 0 || chunks != 3 || tokens != 30 || ledgerRows(t, db, "doc-1") != 1 {
		t.Fatalf("purged %v, counts %d/%d, ledger %d; want nothing changed", purger.docs, chunks, tokens, ledgerRows(t, db, "doc-1"))
	}
}

// TestSweepFinishesAPurgeThatFailedAfterTheTextDelete pins P23's extension:
// a purge of a document with no fork output and no ingestion task row fails
// at the vision delete after the text delete; the sweep re-runs it and the
// purge-open row goes.
func TestSweepFinishesAPurgeThatFailedAfterTheTextDelete(t *testing.T) {
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	useFreeVGKeys(t)
	seedForkDoc(t, db, "kb-1", "doc-1", "task-1", common.COMPLETED, true, false)
	if err := db.Where("id = ?", "task-1").Delete(&entity.IngestionTask{}).Error; err != nil {
		t.Fatal(err)
	}
	eng, vision := &openPurgeEngine{}, &openPurgeVision{fail: true}
	purger := forkrun.EnginePurger{DB: db, Engine: eng, Objects: storage.NewMemoryStorage(), Vision: vision}
	if err := purger.PurgeDocument(t.Context(), "tenant-kb-1", "kb-1", "doc-1"); err == nil {
		t.Fatal("the purge must fail while the vision store is down")
	}
	if texts, _ := eng.steps(); texts != 1 || !hasPurgeOpen(t, db, "doc-1") {
		t.Fatalf("after the failed purge: text deletes %d, purge-open %v", texts, hasPurgeOpen(t, db, "doc-1"))
	}
	vision.fail = false
	sweepIngestor(t, purger).sweepForkPurges(db)
	if vision.deletes != 1 || hasPurgeOpen(t, db, "doc-1") {
		t.Fatalf("after the sweep: vision deletes %d, purge-open %v; want the purge finished", vision.deletes, hasPurgeOpen(t, db, "doc-1"))
	}
}

// TestSweepFinishesAPurgeAfterADetachMutexTimeout pins P25c's sweep half: a
// purge whose detach mutex is never acquired fails with its purge-open row
// kept (U4's half); the next sweep takes the mutex, detaches and removes the
// row.
func TestSweepFinishesAPurgeAfterADetachMutexTimeout(t *testing.T) {
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	useFreeVGKeys(t)
	seedForkDoc(t, db, "kb-1", "doc-1", "task-1", common.COMPLETED, true, true)
	free := forkrun.VGDetachLocks
	forkrun.VGDetachLocks = func(string, string) (forkrun.Lock, error) { return fakeForkLock{acquire: false}, nil }
	eng := &openPurgeEngine{}
	purger := forkrun.EnginePurger{DB: db, Engine: eng, Objects: storage.NewMemoryStorage()}
	if err := purger.PurgeDocument(t.Context(), "tenant-kb-1", "kb-1", "doc-1"); err == nil {
		t.Fatal("a detach-mutex timeout must fail the purge")
	}
	if _, detaches := eng.steps(); detaches != 0 || !hasPurgeOpen(t, db, "doc-1") || ledgerRows(t, db, "doc-1") != 1 {
		t.Fatalf("after the timeout: detaches %d, purge-open %v, ledger %d", detaches, hasPurgeOpen(t, db, "doc-1"), ledgerRows(t, db, "doc-1"))
	}
	forkrun.VGDetachLocks = free
	sweepIngestor(t, purger).sweepForkPurges(db)
	if _, detaches := eng.steps(); detaches != 1 || hasPurgeOpen(t, db, "doc-1") || ledgerRows(t, db, "doc-1") != 0 {
		t.Fatalf("after the sweep: detaches %d, purge-open %v, ledger %d; want the purge completed",
			detaches, hasPurgeOpen(t, db, "doc-1"), ledgerRows(t, db, "doc-1"))
	}
}

// TestSweepPurgeOfAFailedTailMovesTheToken pins P7: a run that failed at its
// tail (FAILED, ledger rows left) is purged by the sweep with the real purger:
// the due marker is written (none before) or its token moves (one before).
func TestSweepPurgeOfAFailedTailMovesTheToken(t *testing.T) {
	for name, marked := range map[string]bool{"no marker": false, "a marker": true} {
		t.Run(name, func(t *testing.T) {
			db := testutil.SetupTestDB(t)
			t.Cleanup(testutil.ReplaceDBForTest(t, db))
			useFreeVGKeys(t)
			seedForkDoc(t, db, "kb-1", "doc-1", "task-1", common.FAILED, true, true)
			if marked {
				openPurge(t, db, "kb-1", "")
			}
			before := vgToken(t, db, "kb-1")
			if (before != "") != marked {
				t.Fatalf("seeded token %q", before)
			}
			purger := forkrun.EnginePurger{DB: db, Engine: noStoreEngine{}, Objects: storage.NewMemoryStorage()}
			sweepIngestor(t, purger).sweepForkPurges(db)
			after := vgToken(t, db, "kb-1")
			if after == "" || after == before || ledgerRows(t, db, "doc-1") != 0 || hasPurgeOpen(t, db, "doc-1") {
				t.Fatalf("token %q (was %q), ledger %d, purge-open %v; want a marker with a new token and the purge done",
					after, before, ledgerRows(t, db, "doc-1"), hasPurgeOpen(t, db, "doc-1"))
			}
		})
	}
}

// TestParseAfterAFailedPurgeLeavesNothingToSweep pins §8 row 4: a purge of a
// document with no fork output fails after it opened; the next parse's run
// finishes that purge (no ledger rows, a purge-open row), so after the parse
// succeeds the row is gone and the sweep leaves the parse's counts, ledger and
// index alone.
func TestParseAfterAFailedPurgeLeavesNothingToSweep(t *testing.T) {
	sidecar := &redeliverySidecar{canonical: recordedForkResult(t)}
	f := newRedeliveryFixture(t, sidecar)
	useFreeVGKeys(t)
	eng := &openPurgeEngine{failText: true}
	f.ingestor.fork.Purger = forkrun.EnginePurger{DB: f.db, Engine: eng, Objects: storage.NewMemoryStorage()}
	if err := f.ingestor.fork.Purger.PurgeDocument(t.Context(), "trial-tenant", f.kbID, f.docID); err == nil {
		t.Fatal("the purge must fail while the text store is down")
	}
	if !hasPurgeOpen(t, f.db, f.docID) || ledgerRows(t, f.db, f.docID) != 0 {
		t.Fatalf("after the failed purge: purge-open %v, ledger %d", hasPurgeOpen(t, f.db, f.docID), ledgerRows(t, f.db, f.docID))
	}
	eng.failText = false
	handle := &fakeTaskHandle{msg: common.TaskMessage{TaskID: f.taskID, TaskType: common.TaskTypeIngestionTask}}
	f.ingestor.handleAndExecute(handle)
	chunks, tokens := docCounts(t, f.db, f.docID)
	ledger := ledgerRows(t, f.db, f.docID)
	texts, _ := eng.steps()
	if handle.acks.Load() != 1 || chunks == 0 || ledger == 0 || texts != 1 || hasPurgeOpen(t, f.db, f.docID) {
		t.Fatalf("after the parse: acks %d, counts %d/%d, ledger %d, text deletes %d, purge-open %v; want the run's purge to finish it",
			handle.acks.Load(), chunks, tokens, ledger, texts, hasPurgeOpen(t, f.db, f.docID))
	}
	f.ingestor.sweepForkPurges(f.db)
	afterChunks, afterTokens := docCounts(t, f.db, f.docID)
	afterTexts, _ := eng.steps()
	if afterChunks != chunks || afterTokens != tokens || ledgerRows(t, f.db, f.docID) != ledger || afterTexts != texts {
		t.Fatalf("after the sweep: counts %d/%d (were %d/%d), ledger %d (was %d), text deletes %d (were %d); want a good parse untouched",
			afterChunks, afterTokens, chunks, tokens, ledgerRows(t, f.db, f.docID), ledger, afterTexts, texts)
	}
}
