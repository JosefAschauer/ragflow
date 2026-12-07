package dataset

import (
	"context"
	"errors"
	"slices"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/storage"

	"gorm.io/gorm"
)

// vgKeys records the visual-graph Kvrocks keys a dataset delete touches.
type vgKeys struct {
	raised, lowered int
	fences          []string
	// dueAtRelease is whether the dataset's visual_graph_due row was committed
	// when the fence was released.
	dueAtRelease []bool
	// held is whether the fence is held now; refuseFrom, when set, refuses
	// the fence from that acquisition (1-based) on.
	held                 bool
	acquires, refuseFrom int
}

type vgFenceLock struct {
	keys    *vgKeys
	kbID    string
	db      *gorm.DB
	acquire bool
}

func (l vgFenceLock) AcquireWithin(context.Context) (bool, error) {
	l.keys.acquires++
	if !l.acquire || (l.keys.refuseFrom > 0 && l.keys.acquires >= l.keys.refuseFrom) {
		return false, nil
	}
	l.keys.held = true
	return true, nil
}
func (l vgFenceLock) Renew(context.Context) bool { return l.acquire }
func (l vgFenceLock) Release(context.Context) bool {
	l.keys.held = false
	var n int64
	l.db.Model(&entity.Task{}).Where("doc_id = ? AND task_type = ?", l.kbID, dao.VisualGraphDueTaskType).Count(&n)
	l.keys.dueAtRelease = append(l.keys.dueAtRelease, n == 1)
	return true
}

// useDatasetVGKeys replaces the visual-graph keys with in-memory ones; the
// fence is acquired when acquire is set and held elsewhere past the wait
// otherwise.
func useDatasetVGKeys(t *testing.T, db *gorm.DB, acquire bool) *vgKeys {
	t.Helper()
	raise, lower, fence := forkrun.RaiseBumpPending, forkrun.LowerBumpPending, forkrun.VGFenceLocks
	t.Cleanup(func() { forkrun.RaiseBumpPending, forkrun.LowerBumpPending, forkrun.VGFenceLocks = raise, lower, fence })
	keys := &vgKeys{}
	forkrun.RaiseBumpPending = func(context.Context, string) error { keys.raised++; return nil }
	forkrun.LowerBumpPending = func(context.Context, string) error { keys.lowered++; return nil }
	forkrun.VGFenceLocks = func(kbID, _ string) (forkrun.Lock, error) {
		keys.fences = append(keys.fences, kbID)
		return vgFenceLock{keys: keys, kbID: kbID, db: db, acquire: acquire}, nil
	}
	return keys
}

// vgRow is one text-collection row of the fake engine.
type vgRow struct {
	index, kbID, docID string
	vg1                bool
}

// vgDeleteEngine holds text rows: DeleteChunks removes a dataset's rows of
// the given documents, WipeVisualGraph its vg1 rows whatever their owner.
type vgDeleteEngine struct {
	fakeChatDocEngine
	rows    []vgRow
	wipes   [][2]string
	wipeErr error
	// afterWipe, when set, runs after each wipe with its 1-based number.
	afterWipe func(n int)
}

func (e *vgDeleteEngine) DeleteChunks(_ context.Context, filter map[string]interface{}, index, kbID string) (int64, error) {
	docs := map[string]bool{}
	if ids, ok := filter["doc_id"].([]string); ok {
		for _, id := range ids {
			docs[id] = true
		}
	}
	e.keep(func(r vgRow) bool { return !(r.index == index && r.kbID == kbID && docs[r.docID]) })
	return 0, nil
}

func (e *vgDeleteEngine) WipeVisualGraph(_ context.Context, index, kbID string) error {
	e.wipes = append(e.wipes, [2]string{index, kbID})
	if e.wipeErr != nil {
		return e.wipeErr
	}
	e.keep(func(r vgRow) bool { return !(r.index == index && r.kbID == kbID && r.vg1) })
	if e.afterWipe != nil {
		e.afterWipe(len(e.wipes))
	}
	return nil
}

func (e *vgDeleteEngine) keep(pred func(vgRow) bool) {
	kept := e.rows[:0]
	for _, r := range e.rows {
		if pred(r) {
			kept = append(kept, r)
		}
	}
	e.rows = kept
}

func (e *vgDeleteEngine) vg1Rows(kbID string) int {
	n := 0
	for _, r := range e.rows {
		if r.kbID == kbID && r.vg1 {
			n++
		}
	}
	return n
}

type vgDeleteFixture struct {
	db     *gorm.DB
	engine *vgDeleteEngine
	store  storage.Storage
	keys   *vgKeys
	kb     *entity.Knowledgebase
}

// newVGDeleteFixture seeds fork-profile dataset kb-1 (with doc-1 when
// withDocument), its build row, a vg1 row whose owner is no document, and
// dataset kb-2's marker and vg1 row, which the delete must leave alone.
func newVGDeleteFixture(t *testing.T, withDocument, forkProfile, fenceFree bool) *vgDeleteFixture {
	t.Helper()
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, "kb-1", "tenant-1", "Dataset")
	insertDatasetUpdateKB(t, "kb-2", "tenant-1", "Other")
	ctx := t.Context()
	if forkProfile {
		if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
			t.Fatal(err)
		}
	}
	engine := &vgDeleteEngine{rows: []vgRow{
		{index: "ragflow_tenant-1", kbID: "kb-1", docID: "gone-doc", vg1: true},
		{index: "ragflow_tenant-1", kbID: "kb-2", docID: "doc-2", vg1: true},
	}}
	store := storage.NewMemoryStorage()
	if withDocument {
		if err := db.Create(&entity.Document{ID: "doc-1", KbID: "kb-1", ParserID: "naive", ParserConfig: entity.JSONMap{},
			Type: "pdf", CreatedBy: "tenant-1", Suffix: "pdf", Location: sptr("tracked")}).Error; err != nil {
			t.Fatal(err)
		}
		if err := store.Put(ctx, "kb-1", "tracked", []byte("content")); err != nil {
			t.Fatal(err)
		}
		engine.rows = append(engine.rows,
			vgRow{index: "ragflow_tenant-1", kbID: "kb-1", docID: "doc-1"},
			vgRow{index: "ragflow_tenant-1", kbID: "kb-1", docID: "doc-1", vg1: true})
		// An earlier failed purge of doc-1 left its purge-open row.
		if err := dao.BumpPurgeToken(ctx, db, "kb-1", "doc-1"); err != nil {
			t.Fatal(err)
		}
	}
	if err := db.Create(&entity.Task{ID: "vg-build-kb-1", DocID: "kb-1", TaskType: dao.VisualGraphTaskType}).Error; err != nil {
		t.Fatal(err)
	}
	if err := dao.BumpPurgeToken(ctx, db, "kb-2", ""); err != nil {
		t.Fatal(err)
	}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(store)
	t.Cleanup(func() { factory.SetStorage(previous) })
	previousLocks, previousPurgers := forkrun.RunLocks, forkrun.Purgers
	forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return freeRunLock{}, nil }
	forkrun.Purgers = func() (forkrun.Purger, error) { return noopForkPurger{}, nil }
	t.Cleanup(func() { forkrun.RunLocks, forkrun.Purgers = previousLocks, previousPurgers })
	kb, err := dao.NewKnowledgebaseDAO().GetByID(ctx, db, "kb-1")
	if err != nil {
		t.Fatal(err)
	}
	return &vgDeleteFixture{db: db, engine: engine, store: store, keys: useDatasetVGKeys(t, db, fenceFree), kb: kb}
}

func (f *vgDeleteFixture) delete(t *testing.T) error {
	t.Helper()
	service := testDatasetUpdateService(t)
	service.docEngine = f.engine
	messages, err := service.deleteDataset(t.Context(), f.kb)
	if len(messages) != 0 {
		t.Errorf("post-commit cleanup messages %v", messages)
	}
	return err
}

func (f *vgDeleteFixture) count(t *testing.T, where string, args ...interface{}) int64 {
	t.Helper()
	var n int64
	if err := f.db.Model(&entity.Task{}).Where(where, args...).Count(&n).Error; err != nil {
		t.Fatal(err)
	}
	return n
}

func (f *vgDeleteFixture) kbRows(t *testing.T) int64 {
	t.Helper()
	var n int64
	if err := f.db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-1").Count(&n).Error; err != nil {
		t.Fatal(err)
	}
	return n
}

// TestDeleteDatasetRetiresTheVisualGraph pins P4 (VG design §2 "Dataset
// delete", R2-5, r1 M4): with documents and with none, the token is bumped
// under the fence (committed before its release, bump-pending taken back), the
// dataset's vg1 rows go by dataset scope, also the one whose owner is no
// document, and its marker, build row and purge-open rows are gone. Another
// dataset's rows stay.
func TestDeleteDatasetRetiresTheVisualGraph(t *testing.T) {
	for _, tc := range []struct {
		name         string
		withDocument bool
	}{{"with documents", true}, {"with no documents", false}} {
		t.Run(tc.name, func(t *testing.T) {
			f := newVGDeleteFixture(t, tc.withDocument, true, true)
			if err := f.delete(t); err != nil {
				t.Fatal(err)
			}
			// The fenced bump (marker committed at its release), then the
			// fenced wipe after the commit (marker gone with the dataset).
			if !slices.Equal(f.keys.fences, []string{"kb-1", "kb-1"}) || !slices.Equal(f.keys.dueAtRelease, []bool{true, false}) {
				t.Fatalf("fence %v, marker committed at release %v; want the bump and the post-commit wipe of kb-1",
					f.keys.fences, f.keys.dueAtRelease)
			}
			if f.keys.raised != 1 || f.keys.lowered != 1 {
				t.Fatalf("bump-pending raised %d, lowered %d; want 1, 1", f.keys.raised, f.keys.lowered)
			}
			want := [2]string{"ragflow_tenant-1", "kb-1"}
			if !slices.Equal(f.engine.wipes, [][2]string{want, want}) {
				t.Fatalf("wipes %v; want two of ragflow_tenant-1/kb-1", f.engine.wipes)
			}
			if n := f.engine.vg1Rows("kb-1"); n != 0 {
				t.Fatalf("%d vg1 rows of the deleted dataset left", n)
			}
			if n := f.engine.vg1Rows("kb-2"); n != 1 {
				t.Fatalf("another dataset's vg1 rows = %d; want 1", n)
			}
			if n := f.count(t, "doc_id = ? AND task_type IN ?", "kb-1",
				[]string{dao.VisualGraphDueTaskType, dao.VisualGraphTaskType}); n != 0 {
				t.Fatalf("%d visual-graph ledger rows of the deleted dataset left", n)
			}
			if n := f.count(t, "task_type = ?", dao.VisualGraphPurgingTaskType); n != 0 {
				t.Fatalf("%d purge-open rows left", n)
			}
			if n := f.count(t, "doc_id = ? AND task_type = ?", "kb-2", dao.VisualGraphDueTaskType); n != 1 {
				t.Fatalf("another dataset's marker = %d; want 1", n)
			}
			if n := f.kbRows(t); n != 0 {
				t.Fatalf("dataset row = %d; want deleted", n)
			}
		})
	}
}

// TestDeleteDatasetFenceRefusalChangesNothing pins R2-5's failure state: the
// fence held elsewhere past the wait fails the delete before any object, row
// or engine change, with bump-pending taken back.
func TestDeleteDatasetFenceRefusalChangesNothing(t *testing.T) {
	f := newVGDeleteFixture(t, true, true, false)
	if err := f.delete(t); !errors.Is(err, forkrun.ErrLeaseUnavailable) {
		t.Fatalf("error = %v; want ErrLeaseUnavailable", err)
	}
	if f.keys.raised != 1 || f.keys.lowered != 1 {
		t.Fatalf("bump-pending raised %d, lowered %d; want 1, 1", f.keys.raised, f.keys.lowered)
	}
	if !objectPresent(t, f.store, "kb-1", "tracked") {
		t.Fatal("a source object was removed after the fence refusal")
	}
	if len(f.engine.wipes) != 0 || f.engine.vg1Rows("kb-1") != 2 {
		t.Fatalf("wipes %v, vg1 rows %d; want none, 2", f.engine.wipes, f.engine.vg1Rows("kb-1"))
	}
	if n := f.kbRows(t); n != 1 {
		t.Fatalf("dataset row = %d; want kept", n)
	}
	if n := f.count(t, "doc_id = ? AND task_type = ?", "kb-1", dao.VisualGraphTaskType); n != 1 {
		t.Fatalf("build row = %d; want kept", n)
	}
}

// TestDeleteDatasetWipeErrorKeepsTheDataset pins R2-5's failure state: a
// failed wipe returns before the transaction; the dataset and its ledger rows
// survive for the retry.
func TestDeleteDatasetWipeErrorKeepsTheDataset(t *testing.T) {
	f := newVGDeleteFixture(t, false, true, true)
	f.engine.wipeErr = errors.New("wipe failed")
	if err := f.delete(t); !errors.Is(err, f.engine.wipeErr) {
		t.Fatalf("error = %v; want the wipe error", err)
	}
	if n := f.kbRows(t); n != 1 {
		t.Fatalf("dataset row = %d; want kept", n)
	}
	if n := f.count(t, "doc_id = ? AND task_type IN ?", "kb-1",
		[]string{dao.VisualGraphDueTaskType, dao.VisualGraphTaskType}); n != 2 {
		t.Fatalf("ledger rows = %d; want the marker and the build row kept", n)
	}
}

// TestDeleteDatasetWithoutForkProfileSkipsTheVisualGraph pins the profile
// gate: a plain dataset takes no fence and reaches no wipe.
func TestDeleteDatasetWithoutForkProfileSkipsTheVisualGraph(t *testing.T) {
	f := newVGDeleteFixture(t, true, false, true)
	if err := f.delete(t); err != nil {
		t.Fatal(err)
	}
	if f.keys.raised != 0 || len(f.keys.fences) != 0 || len(f.engine.wipes) != 0 {
		t.Fatalf("raised %d, fences %v, wipes %v; want none", f.keys.raised, f.keys.fences, f.engine.wipes)
	}
	if n := f.kbRows(t); n != 0 {
		t.Fatalf("dataset row = %d; want deleted", n)
	}
}

// TestDeleteDatasetWipesABuildPublishedBeforeTheCommit pins review r1 A-F4: a
// build that writes vg1 rows after the pre-transaction wipe and before the
// commit (it armed on the dataset's new token) leaves none: the delete wipes
// again after the commit, under the fence, with the dataset row gone.
func TestDeleteDatasetWipesABuildPublishedBeforeTheCommit(t *testing.T) {
	f := newVGDeleteFixture(t, true, true, true)
	var kbAtWipe []int64
	var fenceAtWipe []bool
	f.engine.afterWipe = func(n int) {
		kbAtWipe, fenceAtWipe = append(kbAtWipe, f.kbRows(t)), append(fenceAtWipe, f.keys.held)
		if n == 1 {
			f.engine.rows = append(f.engine.rows, vgRow{index: "ragflow_tenant-1", kbID: "kb-1", docID: "doc-1", vg1: true})
		}
	}
	if err := f.delete(t); err != nil {
		t.Fatal(err)
	}
	if n := f.engine.vg1Rows("kb-1"); n != 0 {
		t.Fatalf("%d vg1 rows of the deleted dataset left", n)
	}
	if !slices.Equal(kbAtWipe, []int64{1, 0}) || !slices.Equal(fenceAtWipe, []bool{false, true}) {
		t.Fatalf("dataset rows at the wipes %v, fence held %v; want the second wipe after the commit, under the fence",
			kbAtWipe, fenceAtWipe)
	}
	if n := f.engine.vg1Rows("kb-2"); n != 1 {
		t.Fatalf("another dataset's vg1 rows = %d; want 1", n)
	}
}

// TestDeleteDatasetPostCommitWipeFailureIsLogged pins A-F4's failure state:
// the dataset is already deleted, so a fence refusal or a wipe error after the
// commit is logged and the delete succeeds.
func TestDeleteDatasetPostCommitWipeFailureIsLogged(t *testing.T) {
	for _, tc := range []struct {
		name      string
		setup     func(f *vgDeleteFixture)
		wantWipes int
	}{
		{"fence refused", func(f *vgDeleteFixture) { f.keys.refuseFrom = 2 }, 1},
		{"wipe fails", func(f *vgDeleteFixture) {
			f.engine.afterWipe = func(int) { f.engine.wipeErr = errors.New("wipe failed") }
		}, 2},
	} {
		t.Run(tc.name, func(t *testing.T) {
			f := newVGDeleteFixture(t, false, true, true)
			tc.setup(f)
			if err := f.delete(t); err != nil {
				t.Fatalf("delete: %v; want success with the failure logged", err)
			}
			if n := f.kbRows(t); n != 0 {
				t.Fatalf("dataset row = %d; want deleted", n)
			}
			if len(f.engine.wipes) != tc.wantWipes || f.keys.held {
				t.Fatalf("wipes %v, fence held %v; want %d wipes and the fence released", f.engine.wipes, f.keys.held, tc.wantWipes)
			}
		})
	}
}
