package service

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"slices"
	"sort"
	"sync"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/testutil"
	"ragflow/internal/server"
	"ragflow/internal/storage"

	"gorm.io/gorm"
)

// Pins of the visual-graph gate and sweep (VG unit plan U11; design §1, §6
// R2-1, §7 R3-5, §8 row 3, §10 (1), §10.1 row 4). The U10 coordinator is a
// fake (vgFakeBuilder); the real one is pinned in forkrun.
//
// Shape table (row shape x code path, one pin per cell):
//
//	gate     kb row gone + marker (lease held)      -> marker deleted          TestVGSweepMarkerOfAnOffOrGoneDataset/gone
//	         VG off + marker, lease free / held      -> deleted / kept          TestVGSweepMarkerOfAnOffOrGoneDataset/off*
//	         VG off, no marker                       -> nothing, no lease      TestVGGateEachConditionBlocks/visual graph off
//	         not due                                 -> no build               TestVGSweepBuildsACompletionAfterTheLastBuild
//	         due by completion, no marker            -> build, snapshot inputs TestVGSweepBuildsACompletionAfterTheLastBuild
//	         active parse / queued or running
//	         enrichment row / S6 marker / lease held -> blocked                TestVGGateEachConditionBlocks
//	         terminal enrichment rows                -> not blocked            TestVGGateEachConditionBlocks
//	         purge open, then purge succeeds         -> no snapshot, then one  TestVGSweepWaitsForAnOpenPurge
//	         purge commits during the fence wait     -> sees its row           TestVGSnapshotReadsAfterTheFence
//	         exhausted / new evidence                -> no build / build       TestVGSweepRetryAccountingEndToEnd
//	outcome  success, completion during the build    -> published, due, again  TestVGSweepParseDuringABuildPublishesAndStaysDue
//	         success, token moved during the build   -> superseded, due        TestVGSweepTokenMovedDuringTheBuildSupersedes
//	         success, purge after the last write     -> superseded, detached   TestVGSweepPurgeAfterTheLastWriteLeavesNoOrphanRow
//	         success / superseded, dataset gone      -> superseded, wiped      TestVGSweepSupersededWithTheDatasetGoneWipes
//	         shutdown on the real stop path x3       -> not exhausted          TestVGSweepShutdownOnTheRealStopPathIsNotCounted
//	         lease lost                              -> no end, counted later  TestVGSweepLeaseLostWritesNoEnd
//	         failed / contended / crash              -> +1 / 0 / +1            TestVGSweepRetryAccountingEndToEnd
//	wiring   flag off / on                           -> no goroutine / builds  TestVGSweepRunsOnlyBehindTheFlag
//	         config key                              -> the ingestor's flag    TestVGSweepFlagComesFromTheConfig
//	         a running build                         -> the purge sweep runs   TestVGBuildDoesNotBlockThePurgeSweep

const (
	vgKB     = "kb-vg"
	vgTenant = "tenant-vg"
)

// vgLockSet is an in-memory Kvrocks for the visual-graph keys: exclusive
// locks by key, an optional one-shot hook run before an acquire.
type vgLockSet struct {
	mu        sync.Mutex
	held      map[string]string
	onAcquire map[string]func()
}

type vgSetLock struct {
	set        *vgLockSet
	key, owner string
}

func (l vgSetLock) AcquireWithin(context.Context) (bool, error) {
	l.set.mu.Lock()
	hook := l.set.onAcquire[l.key]
	delete(l.set.onAcquire, l.key)
	l.set.mu.Unlock()
	if hook != nil {
		hook()
	}
	l.set.mu.Lock()
	defer l.set.mu.Unlock()
	if _, ok := l.set.held[l.key]; ok {
		return false, nil
	}
	l.set.held[l.key] = l.owner
	return true, nil
}

func (l vgSetLock) Renew(context.Context) bool {
	l.set.mu.Lock()
	defer l.set.mu.Unlock()
	return l.set.held[l.key] == l.owner
}

func (l vgSetLock) Release(context.Context) bool {
	l.set.mu.Lock()
	defer l.set.mu.Unlock()
	if l.set.held[l.key] != l.owner {
		return false
	}
	delete(l.set.held, l.key)
	return true
}

func (s *vgLockSet) hold(key string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.held[key] = "elsewhere"
}

func (s *vgLockSet) isHeld(key string) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	_, ok := s.held[key]
	return ok
}

func (s *vgLockSet) free(key string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.held, key)
}

func (s *vgLockSet) hook(key string, fn func()) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.onAcquire[key] = fn
}

// useVGSweepKeys replaces every visual-graph key with the in-memory set.
func useVGSweepKeys(t *testing.T) *vgLockSet {
	t.Helper()
	set := &vgLockSet{held: map[string]string{}, onAcquire: map[string]func(){}}
	build, fence, detach := forkrun.VGLocks, forkrun.VGFenceLocks, forkrun.VGDetachLocks
	raise, lower := forkrun.RaiseBumpPending, forkrun.LowerBumpPending
	t.Cleanup(func() {
		forkrun.VGLocks, forkrun.VGFenceLocks, forkrun.VGDetachLocks = build, fence, detach
		forkrun.RaiseBumpPending, forkrun.LowerBumpPending = raise, lower
	})
	factory := func(prefix string) func(string, string) (forkrun.Lock, error) {
		return func(kbID, owner string) (forkrun.Lock, error) {
			return vgSetLock{set: set, key: prefix + kbID, owner: owner}, nil
		}
	}
	forkrun.VGLocks, forkrun.VGFenceLocks, forkrun.VGDetachLocks = factory("forkvg_"), factory("forkvg_fence_"), factory("forkvg_detach_")
	forkrun.RaiseBumpPending = func(context.Context, string) error { return nil }
	forkrun.LowerBumpPending = func(context.Context, string) error { return nil }
	return set
}

// vgFakeBuilder stands in for the U10 coordinator: each call runs the next
// scripted step (success when the script is exhausted).
type vgFakeBuilder struct {
	mu     sync.Mutex
	inputs []forkrun.VisualGraphInput
	script []func(ctx context.Context, in forkrun.VisualGraphInput) forkrun.VisualGraphRun
}

func (b *vgFakeBuilder) VisualGraph(ctx context.Context, in forkrun.VisualGraphInput) (forkrun.VisualGraphRun, error) {
	b.mu.Lock()
	i := len(b.inputs)
	b.inputs = append(b.inputs, in)
	var step func(context.Context, forkrun.VisualGraphInput) forkrun.VisualGraphRun
	if i < len(b.script) {
		step = b.script[i]
	}
	b.mu.Unlock()
	run := forkrun.VisualGraphRun{Outcome: forkrun.VisualGraphSuccess, Mutated: true}
	if step != nil {
		run = step(ctx, in)
	}
	if run.Outcome != forkrun.VisualGraphSuccess {
		return run, errors.New(string(run.Outcome))
	}
	return run, nil
}

func (b *vgFakeBuilder) calls() int {
	b.mu.Lock()
	defer b.mu.Unlock()
	return len(b.inputs)
}

func outcome(o forkrun.VisualGraphOutcome) func(context.Context, forkrun.VisualGraphInput) forkrun.VisualGraphRun {
	return func(context.Context, forkrun.VisualGraphInput) forkrun.VisualGraphRun {
		return forkrun.VisualGraphRun{Outcome: o}
	}
}

// vgGraphEngine is a document engine for real purges plus the dataset's vg1
// rows: the detach removes a document from every row's owners and deletes a
// row left with none; the wipe deletes the dataset's rows.
type vgGraphEngine struct {
	openPurgeEngine
	graphMu sync.Mutex
	graph   map[string][]string // row id -> owners (source_id), all in vgKB
	wipes   int
}

func (e *vgGraphEngine) DetachDocumentOwner(_ context.Context, _, kbID, docID string) error {
	e.graphMu.Lock()
	defer e.graphMu.Unlock()
	if kbID != vgKB {
		return nil
	}
	for id, owners := range e.graph {
		kept := slices.DeleteFunc(slices.Clone(owners), func(o string) bool { return o == docID })
		if len(kept) == 0 {
			delete(e.graph, id)
		} else {
			e.graph[id] = kept
		}
	}
	return nil
}

func (e *vgGraphEngine) WipeVisualGraph(_ context.Context, index, kbID string) error {
	e.graphMu.Lock()
	defer e.graphMu.Unlock()
	if index != forkrun.TenantCollection(vgTenant) || kbID != vgKB {
		return errors.New("wipe of an unexpected dataset")
	}
	e.wipes++
	e.graph = map[string][]string{}
	return nil
}

func (e *vgGraphEngine) write(rows map[string][]string) {
	e.graphMu.Lock()
	defer e.graphMu.Unlock()
	for id, owners := range rows {
		e.graph[id] = owners
	}
}

func (e *vgGraphEngine) snapshot() (map[string][]string, int) {
	e.graphMu.Lock()
	defer e.graphMu.Unlock()
	out := map[string][]string{}
	for id, owners := range e.graph {
		out[id] = slices.Clone(owners)
	}
	return out, e.wipes
}

type vgFixture struct {
	t       *testing.T
	db      *gorm.DB
	locks   *vgLockSet
	builder *vgFakeBuilder
	engine  *vgGraphEngine
	sweep   *visualGraphSweep
}

// newVGFixture seeds dataset vgKB (fork profile with config, two documents,
// no ingestion task) and a sweep over it.
func newVGFixture(t *testing.T, config entity.JSONMap) *vgFixture {
	t.Helper()
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	one := "1"
	rows := []any{
		&entity.Knowledgebase{ID: vgKB, TenantID: vgTenant, EmbdID: "e", Status: &one, ParserConfig: entity.JSONMap{}},
		&entity.ForkDatasetProfile{KbID: vgKB, Profile: entity.ForkProfileV1, ParserConfig: config},
	}
	for _, doc := range []string{"doc-a", "doc-b"} {
		name := doc + ".pdf"
		rows = append(rows, &entity.Document{ID: doc, KbID: vgKB, Name: &name, ParserID: "naive", ParserConfig: entity.JSONMap{},
			Status: &one, Type: "pdf"})
	}
	for _, row := range rows {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	f := &vgFixture{t: t, db: db, locks: useVGSweepKeys(t), builder: &vgFakeBuilder{},
		engine: &vgGraphEngine{graph: map[string][]string{}}}
	f.sweep = &visualGraphSweep{db: db, engine: f.engine, owner: "ingestor-1", builder: f.builder,
		prepare: func(_ context.Context, kb *entity.Knowledgebase) (forkrun.VisualGraphInput, error) {
			return forkrun.VisualGraphInput{TenantID: kb.TenantID, KBID: kb.ID}, nil
		}}
	return f
}

func vgOn() entity.JSONMap { return entity.JSONMap{"visual_graph_enabled": true} }

// step runs the gate once for vgKB and returns what it did.
func (f *vgFixture) step() (string, string) {
	f.t.Helper()
	rows, err := visualGraphGateRows(f.t.Context(), f.db, "", vgKB)
	if err != nil || len(rows) != 1 {
		f.t.Fatalf("gate rows %v, %v", rows, err)
	}
	step, ended, err := f.sweep.dataset(f.t.Context(), rows[0])
	if err != nil {
		f.t.Fatalf("step %s: %v", step, err)
	}
	return step, ended
}

func (f *vgFixture) mark() {
	f.t.Helper()
	if err := dao.MarkVisualGraphDue(f.t.Context(), f.db, []string{vgKB}); err != nil {
		f.t.Fatal(err)
	}
}

func (f *vgFixture) bump(docID string) {
	f.t.Helper()
	if err := f.db.Transaction(func(tx *gorm.DB) error { return dao.BumpPurgeToken(f.t.Context(), tx, vgKB, docID) }); err != nil {
		f.t.Error(err)
	}
}

func (f *vgFixture) completed(id string, updateMs int64) {
	f.t.Helper()
	row := entity.IngestionTask{ID: id, UserID: "u", DocumentID: id, DatasetID: vgKB, Status: common.COMPLETED,
		BaseModel: entity.BaseModel{UpdateTime: &updateMs, CreateTime: &updateMs}}
	if err := f.db.Create(&row).Error; err != nil {
		f.t.Fatal(err)
	}
}

func (f *vgFixture) due() bool {
	f.t.Helper()
	due, err := dao.Due(f.t.Context(), f.db, vgKB)
	if err != nil {
		f.t.Fatal(err)
	}
	return due
}

func (f *vgFixture) hasMarker() bool {
	f.t.Helper()
	var n int64
	if err := f.db.Model(&entity.Task{}).Where("doc_id = ? AND task_type = ?", vgKB, dao.VisualGraphDueTaskType).Count(&n).Error; err != nil {
		f.t.Fatal(err)
	}
	return n > 0
}

// vgBuildState is the build row as the tests read it.
type vgBuildState struct {
	Exists         bool
	Ended          string `json:"ended"`
	Owner          string `json:"owner"`
	PurgeToken     string `json:"purge_token"`
	SnapshotMs     int64  `json:"snapshot_ms"`
	BuiltThroughMs int64  `json:"built_through_ms"`
	Retries        int64
	Progress       float64
}

func (f *vgFixture) build() vgBuildState {
	f.t.Helper()
	var rows []entity.Task
	if err := f.db.Where("id = ? AND task_type = ?", dao.VisualGraphBuildID(vgKB), dao.VisualGraphTaskType).Find(&rows).Error; err != nil {
		f.t.Fatal(err)
	}
	if len(rows) == 0 {
		return vgBuildState{}
	}
	state := vgBuildState{Exists: true, Retries: rows[0].RetryCount, Progress: rows[0].Progress}
	if rows[0].ChunkIDs != nil {
		if err := json.Unmarshal([]byte(*rows[0].ChunkIDs), &state); err != nil {
			f.t.Fatal(err)
		}
	}
	return state
}

// published arms and ends a successful build by another owner at snapshot ms.
func (f *vgFixture) published(snapshotMs int64) {
	f.t.Helper()
	ctx := f.t.Context()
	err := f.db.Transaction(func(tx *gorm.DB) error {
		token, _, err := dao.ReadFence(ctx, tx, vgKB)
		if err != nil {
			return err
		}
		if err := dao.ArmBuild(ctx, tx, vgKB, token, snapshotMs, "earlier", 0); err != nil {
			return err
		}
		_, err = dao.EndBuild(ctx, tx, vgKB, "earlier", dao.VisualGraphEndedSuccess, 1)
		return err
	})
	if err != nil {
		f.t.Fatal(err)
	}
}

// TestVGFencedTransactionsAreBounded pins review r1 A-F2 on the sweep: the
// snapshot's and the publication's transactions, held under the fence lock
// (TTL not renewed), are cancelled at forkrun.VGFencedTxTimeout although the
// caller's context has no deadline; the fence is released and nothing is
// written.
func TestVGFencedTransactionsAreBounded(t *testing.T) {
	for _, name := range []string{"snapshot", "publish"} {
		t.Run(name, func(t *testing.T) {
			f := newVGFixture(t, vgOn())
			f.mark()
			ctx := context.Background()
			if name == "publish" {
				var in forkrun.VisualGraphInput
				if step, err := f.sweep.snapshot(ctx, vgKB, "ingestor-1", &in); step != "" || err != nil {
					t.Fatalf("arm: %s %v", step, err)
				}
			}
			// database/sql discards the connection of a transaction whose
			// context ended; a second connection keeps the shared-cache
			// in-memory database alive.
			sqlDB, err := f.db.DB()
			if err != nil {
				t.Fatal(err)
			}
			sqlDB.SetMaxOpenConns(2)
			keep, err := sqlDB.Conn(ctx)
			if err != nil {
				t.Fatal(err)
			}
			t.Cleanup(func() { _ = keep.Close() })
			previous := forkrun.VGFencedTxTimeout
			t.Cleanup(func() { forkrun.VGFencedTxTimeout = previous })
			forkrun.VGFencedTxTimeout = 300 * time.Millisecond
			if err := f.db.Callback().Query().Before("gorm:query").Register("test:block", func(tx *gorm.DB) {
				select {
				case <-tx.Statement.Context.Done():
					_ = tx.AddError(tx.Statement.Context.Err())
				case <-time.After(3 * time.Second):
					_ = tx.AddError(errors.New("the fenced transaction was not cancelled"))
				}
			}); err != nil {
				t.Fatal(err)
			}
			blocked := true
			unblock := func() {
				if blocked {
					_ = f.db.Callback().Query().Remove("test:block")
					blocked = false
				}
			}
			t.Cleanup(unblock)
			if name == "snapshot" {
				var in forkrun.VisualGraphInput
				_, err = f.sweep.snapshot(ctx, vgKB, "ingestor-1", &in)
			} else {
				_, err = f.sweep.publish(ctx, vgKB, "ingestor-1")
			}
			unblock()
			if !errors.Is(err, context.DeadlineExceeded) {
				t.Fatalf("%s error %v, want the transaction's deadline", name, err)
			}
			if f.locks.isHeld("forkvg_fence_" + vgKB) {
				t.Fatal("the fence is still held")
			}
			b := f.build()
			if name == "snapshot" && b.Exists {
				t.Fatalf("build row %+v armed by a cancelled snapshot", b)
			}
			if name == "publish" && (b.Ended != "" || !f.hasMarker()) {
				t.Fatalf("build %+v marker %v; want the attempt still armed and the marker kept", b, f.hasMarker())
			}
		})
	}
}

// TestVGSweepBuildsACompletionAfterTheLastBuild pins P6's sweep half: with
// the last build published at S and no marker, the dataset is not due and no
// build starts; a parse completed after S makes it due and the pass starts a
// build armed on the token, the dataset's documents and the build row's id.
func TestVGSweepBuildsACompletionAfterTheLastBuild(t *testing.T) {
	f := newVGFixture(t, vgOn())
	f.published(1000)
	f.completed("it-old", 900)
	if f.hasMarker() {
		t.Fatal("seeded a marker")
	}
	if step, _ := f.step(); step != vgStepNotDue || f.builder.calls() != 0 {
		t.Fatalf("step %s, builds %d; want not due", step, f.builder.calls())
	}
	f.completed("it-new", 2000)
	f.sweep.pass(t.Context())
	if f.builder.calls() != 1 {
		t.Fatalf("builds %d, want one after a completion past built_through", f.builder.calls())
	}
	// The published build deleted the marker, so the build is armed on the
	// empty token (review r1 B-F1); the real gateway and fence accept it
	// (forkrun TestVisualGraphEmptyTokenBuilds).
	in := f.builder.inputs[0]
	if in.BuildID != dao.VisualGraphBuildID(vgKB) || in.Token != "" || !reflect.DeepEqual(in.Documents, []string{"doc-a", "doc-b"}) ||
		in.DB != f.db || in.Engine != f.engine || in.TenantID != vgTenant {
		t.Fatalf("input %+v", in)
	}
	if b := f.build(); b.Ended != dao.VisualGraphEndedSuccess || b.BuiltThroughMs < 2000 || f.due() {
		t.Fatalf("build %+v due %v; want published past the completion", b, f.due())
	}
}

// TestVGSweepParseDuringABuildPublishesAndStaysDue pins P8: a parse that
// completes during a build leaves the success published (its snapshot
// predates the completion), the dataset still due, and the next pass builds
// again; after that build the dataset is not due.
func TestVGSweepParseDuringABuildPublishesAndStaysDue(t *testing.T) {
	f := newVGFixture(t, vgOn())
	f.mark()
	f.builder.script = append(f.builder.script, func(context.Context, forkrun.VisualGraphInput) forkrun.VisualGraphRun {
		time.Sleep(5 * time.Millisecond)
		f.completed("it-during", time.Now().UnixMilli())
		return forkrun.VisualGraphRun{Outcome: forkrun.VisualGraphSuccess, Mutated: true}
	})
	step, ended := f.step()
	if step != vgStepBuilt || ended != dao.VisualGraphEndedSuccess || f.hasMarker() || !f.due() {
		t.Fatalf("step %s ended %s marker %v due %v; want published, the marker gone and still due", step, ended, f.hasMarker(), f.due())
	}
	if step, ended := f.step(); step != vgStepBuilt || ended != dao.VisualGraphEndedSuccess || f.builder.calls() != 2 || f.due() {
		t.Fatalf("second pass: step %s ended %s builds %d due %v", step, ended, f.builder.calls(), f.due())
	}
	if step, _ := f.step(); step != vgStepNotDue {
		t.Fatalf("third pass %s, want not due", step)
	}
}

// TestVGSweepRereadsTheGateUnderTheLease pins the re-read under the lease:
// another ingestor's build publishes between this pass's gate read and its
// lease, so the dataset is no longer due and nothing is built or armed.
func TestVGSweepRereadsTheGateUnderTheLease(t *testing.T) {
	f := newVGFixture(t, vgOn())
	f.mark()
	f.locks.hook("forkvg_"+vgKB, func() { f.published(time.Now().UnixMilli()) })
	if step, _ := f.step(); step != vgStepNotDue || f.builder.calls() != 0 || f.build().Owner != "earlier" {
		t.Fatalf("step %s builds %d build %+v; want the other build's publication seen", step, f.builder.calls(), f.build())
	}
}

// TestVGSweepWaitsForAnOpenPurge pins P11: with a purge of one of its
// documents open, the gate takes no snapshot and arms nothing; once the
// purge succeeds (the real purger removes its row) the next pass builds.
func TestVGSweepWaitsForAnOpenPurge(t *testing.T) {
	f := newVGFixture(t, vgOn())
	f.bump("doc-a")
	if step, _ := f.step(); step != vgStepOpenPurge || f.builder.calls() != 0 || f.build().Exists {
		t.Fatalf("step %s builds %d build %+v; want no snapshot", step, f.builder.calls(), f.build())
	}
	purger := forkrun.EnginePurger{DB: f.db, Engine: f.engine, Objects: storage.NewMemoryStorage()}
	if err := purger.PurgeDocument(t.Context(), vgTenant, vgKB, "doc-a"); err != nil {
		t.Fatal(err)
	}
	purgeToken := vgToken(t, f.db, vgKB)
	if step, ended := f.step(); step != vgStepBuilt || ended != dao.VisualGraphEndedSuccess || f.builder.calls() != 1 {
		t.Fatalf("after the purge: step %s ended %s builds %d", step, ended, f.builder.calls())
	}
	if token := f.builder.inputs[0].Token; token == "" || token != purgeToken {
		t.Fatalf("armed on token %q, want the purge's %q", token, purgeToken)
	}
}

// TestVGSnapshotReadsAfterTheFence pins §10.1 row 4's gate cell: a purge
// holds the fence while the gate waits for it and commits its bump and
// purge-open row before releasing it; the gate's reads run in a transaction
// opened after the fence is acquired, so they see the row and arm nothing.
func TestVGSnapshotReadsAfterTheFence(t *testing.T) {
	f := newVGFixture(t, vgOn())
	if sqlDB, err := f.db.DB(); err == nil {
		// A transaction opened before the fence must fail this pin, not hang it.
		sqlDB.SetMaxOpenConns(4)
	}
	committed := false
	f.locks.hook("forkvg_fence_"+vgKB, func() {
		f.bump("doc-a")
		committed = true
	})
	if step, _ := f.step(); !committed || step != vgStepOpenPurge || f.build().Exists || f.builder.calls() != 0 {
		t.Fatalf("purge committed %v, step %s, build %+v, builds %d; want the purge's row seen", committed, step, f.build(), f.builder.calls())
	}
}

// TestVGSweepTokenMovedDuringTheBuildSupersedes pins P25a's publication
// cell: a purge moves the token during the build; the success is written as
// superseded, built_through is unchanged, nothing is wiped (the dataset
// exists) and the dataset stays due, so the next pass builds again.
func TestVGSweepTokenMovedDuringTheBuildSupersedes(t *testing.T) {
	f := newVGFixture(t, vgOn())
	f.mark()
	f.builder.script = append(f.builder.script, func(context.Context, forkrun.VisualGraphInput) forkrun.VisualGraphRun {
		f.bump("")
		return forkrun.VisualGraphRun{Outcome: forkrun.VisualGraphSuccess, Mutated: true}
	})
	step, ended := f.step()
	b := f.build()
	if _, wipes := f.engine.snapshot(); step != vgStepBuilt || ended != dao.VisualGraphEndedSuperseded || b.BuiltThroughMs != 0 ||
		b.Retries != 0 || wipes != 0 || !f.due() {
		t.Fatalf("step %s ended %s build %+v wipes %d due %v", step, ended, b, wipes, f.due())
	}
	if step, ended := f.step(); step != vgStepBuilt || ended != dao.VisualGraphEndedSuccess || f.builder.calls() != 2 {
		t.Fatalf("next pass: step %s ended %s builds %d", step, ended, f.builder.calls())
	}
}

// TestVGSweepPurgeAfterTheLastWriteLeavesNoOrphanRow pins P25a's graph
// clause (r2 R2-1): the token moves after the build's last write, so the
// coordinator returns success with no wipe; the real purge of doc-a detaches
// it, EndBuild writes superseded, and no graph row is owned only by doc-a.
func TestVGSweepPurgeAfterTheLastWriteLeavesNoOrphanRow(t *testing.T) {
	f := newVGFixture(t, vgOn())
	f.mark()
	purger := forkrun.EnginePurger{DB: f.db, Engine: f.engine, Objects: storage.NewMemoryStorage()}
	f.builder.script = append(f.builder.script, func(ctx context.Context, _ forkrun.VisualGraphInput) forkrun.VisualGraphRun {
		f.engine.write(map[string][]string{"only-a": {"doc-a"}, "a-and-b": {"doc-a", "doc-b"}, "only-b": {"doc-b"}})
		if err := purger.PurgeDocument(context.WithoutCancel(ctx), vgTenant, vgKB, "doc-a"); err != nil {
			t.Error(err)
		}
		return forkrun.VisualGraphRun{Outcome: forkrun.VisualGraphSuccess, Mutated: true}
	})
	step, ended := f.step()
	graph, wipes := f.engine.snapshot()
	want := map[string][]string{"a-and-b": {"doc-b"}, "only-b": {"doc-b"}}
	if step != vgStepBuilt || ended != dao.VisualGraphEndedSuperseded || wipes != 0 || !reflect.DeepEqual(graph, want) || !f.due() {
		t.Fatalf("step %s ended %s wipes %d graph %v due %v; want superseded, detached, unwiped, due", step, ended, wipes, graph, f.due())
	}
}

// TestVGSweepSupersededWithTheDatasetGoneWipes pins U6's rule: the dataset
// row goes during the build (its delete wiped vg1 before it, the build wrote
// after); EndBuild writes superseded and the sweep wipes the dataset's vg1
// rows, verified 0. One cell per coordinator outcome that reaches it.
func TestVGSweepSupersededWithTheDatasetGoneWipes(t *testing.T) {
	for name, o := range map[string]forkrun.VisualGraphOutcome{"success": forkrun.VisualGraphSuccess,
		"superseded": forkrun.VisualGraphSuperseded} {
		t.Run(name, func(t *testing.T) {
			f := newVGFixture(t, vgOn())
			f.mark()
			f.builder.script = append(f.builder.script, func(context.Context, forkrun.VisualGraphInput) forkrun.VisualGraphRun {
				f.engine.write(map[string][]string{"late": {"doc-a"}})
				if err := f.db.Where("id = ?", vgKB).Delete(&entity.Knowledgebase{}).Error; err != nil {
					t.Error(err)
				}
				return forkrun.VisualGraphRun{Outcome: o, Mutated: true}
			})
			step, ended := f.step()
			graph, wipes := f.engine.snapshot()
			if step != vgStepBuilt || ended != dao.VisualGraphEndedSuperseded || wipes != 1 || len(graph) != 0 {
				t.Fatalf("step %s ended %s wipes %d graph %v; want superseded and 0 vg1 rows", step, ended, wipes, graph)
			}
		})
	}
}

// TestVGSweepShutdownOnTheRealStopPathIsNotCounted pins P21's shutdown cell
// on the real path: three times an ingestor starts the sweep, a build runs,
// and Stop cancels it; the coordinator returns shutdown and the sweep writes
// it past the cancellation, before the lease is released. Three restarts
// leave the dataset unexhausted: the fourth build runs with no retry counted.
func TestVGSweepShutdownOnTheRealStopPathIsNotCounted(t *testing.T) {
	f := newVGFixture(t, vgOn())
	f.mark()
	for i := range 3 {
		started := make(chan struct{})
		f.builder.script = append(f.builder.script, func(ctx context.Context, _ forkrun.VisualGraphInput) forkrun.VisualGraphRun {
			close(started)
			<-ctx.Done()
			return forkrun.VisualGraphRun{Outcome: forkrun.VisualGraphShutdown}
		})
		ingestor := newUnitIngestor("test", 1, []string{"pdf"})
		ingestor.visualGraphSweep, ingestor.vgSweep = true, f.sweep
		ingestor.startForkVisualGraphSweep()
		select {
		case <-started:
		case <-time.After(10 * time.Second):
			t.Fatalf("restart %d: no build started", i)
		}
		stopCtx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		ingestor.Stop(stopCtx)
		cancel()
		if b := f.build(); b.Ended != dao.VisualGraphEndedShutdown || b.Retries != 0 {
			t.Fatalf("restart %d: build %+v; want shutdown written, nothing counted", i, b)
		}
		if f.locks.isHeld("forkvg_" + vgKB) {
			t.Fatalf("restart %d: the build lease outlived the stop", i)
		}
	}
	if step, ended := f.step(); step != vgStepBuilt || ended != dao.VisualGraphEndedSuccess || f.builder.calls() != 4 {
		t.Fatalf("after 3 restarts: step %s ended %s builds %d; want a fourth build", step, ended, f.builder.calls())
	}
}

// TestVGSweepLeaseLostWritesNoEnd pins the lost-lease cell: nothing terminal
// is written (another holder may be writing); the next arm counts it.
func TestVGSweepLeaseLostWritesNoEnd(t *testing.T) {
	f := newVGFixture(t, vgOn())
	f.mark()
	f.builder.script = append(f.builder.script, outcome(forkrun.VisualGraphLeaseLost), outcome(forkrun.VisualGraphFailed))
	step, ended := f.step()
	if b := f.build(); step != vgStepBuilt || ended != "" || b.Ended != "" || b.Progress != 0 || b.Owner == "" {
		t.Fatalf("step %s ended %q build %+v; want the armed row untouched", step, ended, b)
	}
	if _, ended := f.step(); ended != dao.VisualGraphEndedFailed || f.build().Retries != 1 {
		t.Fatalf("next attempt ended %s retries %d; want the lost lease counted once", ended, f.build().Retries)
	}
}

// TestVGSweepRetryAccountingEndToEnd pins P21 end to end with the fake: a
// crash (an attempt armed by an ingestor that died) counts +1 at the next
// arm; contended counts nothing; failed counts +1 once; the third counted
// attempt makes the next arm exhausted, which builds nothing and counts
// nothing more; new evidence (a marker revision) resets the count and builds.
func TestVGSweepRetryAccountingEndToEnd(t *testing.T) {
	f := newVGFixture(t, vgOn())
	f.mark()
	ctx := t.Context()
	if err := f.db.Transaction(func(tx *gorm.DB) error {
		token, _, err := dao.ReadFence(ctx, tx, vgKB)
		if err != nil {
			return err
		}
		return dao.ArmBuild(ctx, tx, vgKB, token, time.Now().UnixMilli(), "dead-ingestor", 0)
	}); err != nil {
		t.Fatal(err)
	}
	f.builder.script = append(f.builder.script, outcome(forkrun.VisualGraphContended), outcome(forkrun.VisualGraphFailed),
		outcome(forkrun.VisualGraphLeaseLost))
	for i, want := range []struct {
		ended   string
		retries int64
	}{
		{dao.VisualGraphEndedContended, 1}, // the crash counted at this arm
		{dao.VisualGraphEndedFailed, 1},    // contended counted nothing
		{"", 2},                            // failed counted once; lease lost writes nothing
	} {
		step, ended := f.step()
		if b := f.build(); step != vgStepBuilt || ended != want.ended || b.Retries != want.retries {
			t.Fatalf("attempt %d: step %s ended %q retries %d; want %q, %d", i, step, ended, b.Retries, want.ended, want.retries)
		}
	}
	for i := range 2 {
		if step, _ := f.step(); step != vgStepExhausted || f.builder.calls() != 3 || f.build().Retries != 3 ||
			f.build().Ended != dao.VisualGraphEndedExhausted {
			t.Fatalf("exhausted pass %d: step %s builds %d build %+v", i, step, f.builder.calls(), f.build())
		}
	}
	f.mark()
	if step, ended := f.step(); step != vgStepBuilt || ended != dao.VisualGraphEndedSuccess || f.build().Retries != 0 {
		t.Fatalf("after new evidence: step %s ended %s build %+v", step, ended, f.build())
	}
}

// TestVGGateEachConditionBlocks pins P13, one cell per gate condition, each
// alone on a due dataset: an active parse, a queued and a running enrichment
// row, an unresolved S6 marker, the lease held elsewhere, the visual graph
// off. A finished enrichment row (1 and -1) holds nothing back.
func TestVGGateEachConditionBlocks(t *testing.T) {
	for name, c := range map[string]struct {
		config entity.JSONMap
		seed   func(f *vgFixture)
		want   string
	}{
		"active parse": {vgOn(), func(f *vgFixture) {
			f.seed(&entity.IngestionTask{ID: "it-run", UserID: "u", DocumentID: "doc-a", DatasetID: vgKB, Status: common.RUNNING})
		}, vgStepParsing},
		"queued enrichment row":  {vgOn(), func(f *vgFixture) { f.enrichment(0) }, vgStepEnriching},
		"running enrichment row": {vgOn(), func(f *vgFixture) { f.enrichment(0.5) }, vgStepEnriching},
		"unresolved S6 marker": {vgOn(), func(f *vgFixture) {
			f.seed(&entity.Task{ID: "s6", DocID: "doc-b", TaskType: forkrun.EnrichmentBackfillTaskType})
		}, vgStepBackfilling},
		"lease held":                {vgOn(), func(f *vgFixture) { f.locks.hold("forkvg_" + vgKB) }, vgStepLeaseHeld},
		"visual graph off":          {entity.JSONMap{"visual_graph_enabled": false}, func(*vgFixture) {}, vgStepOff},
		"finished enrichment rows":  {vgOn(), func(f *vgFixture) { f.enrichment(1); f.enrichment(-1) }, vgStepBuilt},
		"terminal parse of another": {vgOn(), func(f *vgFixture) { f.completed("it-done", 1) }, vgStepBuilt},
	} {
		t.Run(name, func(t *testing.T) {
			f := newVGFixture(t, c.config)
			c.seed(f)
			if !f.due() {
				t.Fatal("the dataset must be due (no build row)")
			}
			step, _ := f.step()
			if step != c.want {
				t.Fatalf("step %s, want %s", step, c.want)
			}
			if blocked := c.want != vgStepBuilt; blocked && (f.builder.calls() != 0 || f.build().Exists) {
				t.Fatalf("a blocked gate built %d times, build %+v", f.builder.calls(), f.build())
			}
		})
	}
}

func (f *vgFixture) seed(row any) {
	f.t.Helper()
	if err := f.db.Create(row).Error; err != nil {
		f.t.Fatal(err)
	}
}

func (f *vgFixture) enrichment(progress float64) {
	f.t.Helper()
	verdict := `{"generation":"g"}`
	f.seed(&entity.Task{ID: fmt.Sprintf("enrich-%v", progress), DocID: "doc-a", TaskType: forkrun.EnrichmentTaskType,
		Progress: progress, ChunkIDs: &verdict})
}

// TestVGSweepMarkerOfAnOffOrGoneDataset pins P14: a dataset with the visual
// graph off has its marker deleted while its lease is free and kept while a
// build holds it; a dataset whose knowledgebase row is gone has its marker
// deleted whatever the lease. Nothing builds.
func TestVGSweepMarkerOfAnOffOrGoneDataset(t *testing.T) {
	for name, c := range map[string]struct {
		config     entity.JSONMap
		gone, held bool
		want       string
		kept       bool
	}{
		"off, lease free": {entity.JSONMap{"visual_graph_enabled": false}, false, false, vgStepMarkerDeleted, false},
		"off, lease held": {entity.JSONMap{}, false, true, vgStepMarkerKept, true},
		"gone":            {vgOn(), true, true, vgStepMarkerDeleted, false},
	} {
		t.Run(name, func(t *testing.T) {
			f := newVGFixture(t, c.config)
			f.bump("")
			if c.held {
				f.locks.hold("forkvg_" + vgKB)
			}
			if c.gone {
				if err := f.db.Where("id = ?", vgKB).Delete(&entity.Knowledgebase{}).Error; err != nil {
					t.Fatal(err)
				}
			}
			if step, _ := f.step(); step != c.want || f.hasMarker() != c.kept || f.builder.calls() != 0 {
				t.Fatalf("step %s marker %v builds %d; want %s, marker kept %v", step, f.hasMarker(), f.builder.calls(), c.want, c.kept)
			}
			if c.held && !c.gone {
				f.locks.free("forkvg_" + vgKB)
				if step, _ := f.step(); step != vgStepMarkerDeleted || f.hasMarker() {
					t.Fatalf("lease freed: step %s marker %v", step, f.hasMarker())
				}
			}
		})
	}
}

// TestVGSweepRunsOnlyBehindTheFlag pins D-f: with the flag off no sweep
// goroutine starts (a due dataset is never built); with it on, the sweep
// builds it.
func TestVGSweepRunsOnlyBehindTheFlag(t *testing.T) {
	previous := visualGraphSweepInterval
	visualGraphSweepInterval = 5 * time.Millisecond
	t.Cleanup(func() { visualGraphSweepInterval = previous })
	for _, on := range []bool{false, true} {
		f := newVGFixture(t, vgOn())
		ingestor := newUnitIngestor("test", 1, []string{"pdf"})
		ingestor.visualGraphSweep, ingestor.vgSweep = on, f.sweep
		ingestor.startForkVisualGraphSweep()
		deadline := time.Now().Add(300 * time.Millisecond)
		for time.Now().Before(deadline) && f.builder.calls() == 0 {
			time.Sleep(5 * time.Millisecond)
		}
		stopCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		ingestor.Stop(stopCtx)
		cancel()
		if built := f.builder.calls() > 0; built != on {
			t.Fatalf("flag %v: built %v", on, built)
		}
	}
}

// TestVGSweepFlagComesFromTheConfig pins the flag's wiring:
// ingestor.visual_graph_sweep reaches the ingestor NewIngestor builds, and is
// off when the key is absent.
func TestVGSweepFlagComesFromTheConfig(t *testing.T) {
	t.Cleanup(server.SaveConfig())
	for body, want := range map[string]bool{"ingestor:\n  visual_graph_sweep: true\n": true, "ingestor:\n  concurrent_workers: 1\n": false} {
		path := filepath.Join(t.TempDir(), "service_conf.yaml")
		if err := os.WriteFile(path, []byte(body), 0o600); err != nil {
			t.Fatal(err)
		}
		if err := server.Init(path); err != nil {
			t.Fatalf("server.Init: %v", err)
		}
		if got := newUnitIngestor("test", 1, []string{"pdf"}).visualGraphSweep; got != want {
			t.Fatalf("config %q: flag %v, want %v", body, got, want)
		}
	}
}

// syncPurger records the purged documents; the purge sweep's goroutine
// writes while the test reads.
type syncPurger struct {
	mu   sync.Mutex
	docs []string
}

func (p *syncPurger) PurgeDocument(_ context.Context, _, _, docID string) error {
	p.mu.Lock()
	defer p.mu.Unlock()
	p.docs = append(p.docs, docID)
	return nil
}

func (p *syncPurger) purged() []string {
	p.mu.Lock()
	defer p.mu.Unlock()
	return slices.Clone(p.docs)
}

// TestVGBuildDoesNotBlockThePurgeSweep pins that builds run in their own
// goroutine: while a build blocks, the purge sweep still purges a FAILED
// document's leftover output.
func TestVGBuildDoesNotBlockThePurgeSweep(t *testing.T) {
	previousPurge, previousVG := forkSweepInterval, visualGraphSweepInterval
	forkSweepInterval, visualGraphSweepInterval = 10*time.Millisecond, 10*time.Millisecond
	t.Cleanup(func() { forkSweepInterval, visualGraphSweepInterval = previousPurge, previousVG })
	f := newVGFixture(t, vgOn())
	seedForkDoc(t, f.db, "kb-purge", "doc-purge", "task-purge", common.FAILED, true, true)
	started, release := make(chan struct{}), make(chan struct{})
	f.builder.script = append(f.builder.script, func(context.Context, forkrun.VisualGraphInput) forkrun.VisualGraphRun {
		close(started)
		<-release
		return forkrun.VisualGraphRun{Outcome: forkrun.VisualGraphSuccess}
	})
	purger := &syncPurger{}
	ingestor := sweepIngestor(t, purger)
	ingestor.visualGraphSweep, ingestor.vgSweep = true, f.sweep
	ingestor.startForkVisualGraphSweep()
	<-started
	ingestor.startForkPurgeSweep()
	deadline := time.Now().Add(5 * time.Second)
	for time.Now().Before(deadline) && len(purger.purged()) == 0 {
		time.Sleep(5 * time.Millisecond)
	}
	purged := purger.purged()
	close(release)
	stopCtx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	ingestor.Stop(stopCtx)
	sort.Strings(purged)
	if len(purged) == 0 || purged[0] != "doc-purge" {
		t.Fatalf("purged %v while a build ran; want doc-purge", purged)
	}
}
