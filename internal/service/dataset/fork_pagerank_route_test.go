package dataset

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/forksettings/validate"

	"go.uber.org/zap/zapcore"
	"gorm.io/gorm"
)

// The fork route's own PageRank step (RC-377; P-RC267 U8 R9, A8, A10, §3 d1-
// d10): after the commit the store call is strict (a missing text index
// fails too); a failure writes the locked row's old value back where the row
// still holds the saved one, on its own detached 5 s bound, and answers 102
// with the PageRank text, followed by the converge's text after the join.

// forkPagerankEngine is a page-rank capable qdrant engine whose chunk update
// records the value it is asked to set (0 for the remove form) and answers
// answer.
type forkPagerankEngine struct {
	qdrantTypedDocEngine
	mu     sync.Mutex
	values []int64
	answer func(ctx context.Context) error
}

func (*forkPagerankEngine) SupportsPageRank() bool { return true }

func (e *forkPagerankEngine) UpdateChunks(ctx context.Context, _ map[string]interface{}, newValue map[string]interface{}, _ string, _ string) error {
	value, _ := newValue[common.PAGERANK_FLD].(int64)
	e.mu.Lock()
	e.values = append(e.values, value)
	e.mu.Unlock()
	if e.answer == nil {
		return nil
	}
	return e.answer(ctx)
}

func (e *forkPagerankEngine) calls() []int64 {
	e.mu.Lock()
	defer e.mu.Unlock()
	return append([]int64(nil), e.values...)
}

func pagerankText(value int64, reason string) string {
	return fmt.Sprintf("PageRank %d was not applied to the dataset's chunks (%s); the other settings were saved. Retry.", value, reason)
}

// pagerankFixture is kb-f with PageRank old on the page-rank engine; no
// vision store, so no converge.
func pagerankFixture(t *testing.T, old int64) (*DatasetService, *gorm.DB, *forkPagerankEngine) {
	t.Helper()
	svc, db := forkUpdateFixture(t, fullForkConfig(t, nil), 0)
	setPagerank(t, db, old)
	engine := &forkPagerankEngine{}
	svc.docEngine = engine
	return svc, db, engine
}

func setPagerank(t *testing.T, db *gorm.DB, value int64) {
	t.Helper()
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-f").UpdateColumn("pagerank", value).Error; err != nil {
		t.Fatal(err)
	}
}

func pagerankPut(t *testing.T, ctx context.Context, svc *DatasetService, value int64) (map[string]any, error) {
	t.Helper()
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(fmt.Sprintf(`{"pagerank":%d,"description":"d"}`, value), `{}`)}})
	return svc.UpdateForkDataset(withDatasetTestContext(ctx, "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`))
}

func rowPagerank(t *testing.T, db *gorm.DB) int64 {
	t.Helper()
	return kbRow(t, db, "kb-f").Pagerank
}

// d1, d2, d3: a failed store call (a positive value, 0, a missing text
// index) answers 102 with the PageRank text and the store's reason; the row
// is back at the old value and the other columns of the save are kept; the
// same request again reaches the store and succeeds.
func TestForkPagerankFailureWritesBack(t *testing.T) {
	for name, c := range map[string]struct {
		old, value int64
		storeErr   error
	}{
		"d1 a positive value":      {old: 3, value: 5, storeErr: errors.New("store unavailable")},
		"d1 zero":                  {old: 3, value: 0, storeErr: errors.New("store unavailable")},
		"d3 a missing text index":  {old: 3, value: 5, storeErr: types.ErrIndexNotFound},
		"d3 a missing index for 0": {old: 4, value: 0, storeErr: fmt.Errorf("wrapped: %w", types.ErrIndexNotFound)},
	} {
		t.Run(name, func(t *testing.T) {
			svc, db, engine := pagerankFixture(t, c.old)
			engine.answer = func(context.Context) error { return c.storeErr }
			_, err := pagerankPut(t, t.Context(), svc, c.value)
			refusedWith(t, err, common.CodeDataError, pagerankText(c.value, c.storeErr.Error()))
			kb := kbRow(t, db, "kb-f")
			if kb.Pagerank != c.old || kb.Description == nil || *kb.Description != "d" {
				t.Fatalf("row pagerank %d description %v; want the old %d and the saved description", kb.Pagerank, kb.Description, c.old)
			}
			engine.answer = nil
			if _, err := pagerankPut(t, t.Context(), svc, c.value); err != nil {
				t.Fatalf("d2 the same request again = %v", err)
			}
			if got := engine.calls(); len(got) != 2 || got[0] != c.value || got[1] != c.value {
				t.Fatalf("store calls %v; want %d twice", got, c.value)
			}
			if got := rowPagerank(t, db); got != c.value {
				t.Fatalf("d2 row pagerank %d, want %d", got, c.value)
			}
		})
	}
}

// d6: the request is cancelled during the store call: the write-back still
// lands (it runs detached), and the same request again repairs.
func TestForkPagerankWriteBackSurvivesACancelledRequest(t *testing.T) {
	svc, db, engine := pagerankFixture(t, 3)
	ctx, cancel := context.WithCancel(t.Context())
	engine.answer = func(storeCtx context.Context) error {
		cancel()
		<-storeCtx.Done()
		return storeCtx.Err()
	}
	_, err := pagerankPut(t, ctx, svc, 5)
	refusedWith(t, err, common.CodeDataError, pagerankText(5, "context canceled"))
	if got := rowPagerank(t, db); got != 3 {
		t.Fatalf("row pagerank %d; want the old 3 written back", got)
	}
	engine.answer = nil
	if _, err := pagerankPut(t, t.Context(), svc, 5); err != nil {
		t.Fatalf("the same request again = %v", err)
	}
	if got := rowPagerank(t, db); got != 5 {
		t.Fatalf("row pagerank %d, want 5", got)
	}
}

// failPagerankWriteBack fails the next knowledgebase update once armed (the
// write-back), then disarms.
func failPagerankWriteBack(t *testing.T, db *gorm.DB) (arm func()) {
	t.Helper()
	const name = "test:u8-d8-write-back"
	var mu sync.Mutex
	armed := false
	if err := db.Callback().Update().Before("gorm:update").Register(name, func(tx *gorm.DB) {
		mu.Lock()
		defer mu.Unlock()
		if armed && tx.Statement.Table == "knowledgebase" {
			armed = false
			_ = tx.AddError(errors.New("the write-back failed"))
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Update().Remove(name) })
	return func() {
		mu.Lock()
		armed = true
		mu.Unlock()
	}
}

// d8: the write-back fails: 102 "Database operation failed"; one ERROR log
// with the value left in the row and the old one; the row keeps the saved
// value (the state the route cannot repair on its own, §6 Q6).
func TestForkPagerankWriteBackFails(t *testing.T) {
	svc, db, engine := pagerankFixture(t, 3)
	logs := observeLogs(t)
	arm := failPagerankWriteBack(t, db)
	engine.answer = func(context.Context) error {
		arm()
		return errors.New("store unavailable")
	}
	_, err := pagerankPut(t, t.Context(), svc, 5)
	refusedWith(t, err, common.CodeDataError, "Database operation failed")
	if got := rowPagerank(t, db); got != 5 {
		t.Fatalf("row pagerank %d; want the saved 5 left", got)
	}
	e := logs.FilterLevelExact(zapcore.ErrorLevel).All()
	if len(e) != 1 || e[0].ContextMap()["pagerank"] != int64(5) || e[0].ContextMap()["old"] != int64(3) || e[0].ContextMap()["dataset"] != "kb-f" {
		t.Fatalf("ERROR logs %v; want one with the dataset, pagerank 5 and old 3", e)
	}
	// The recorded gap (§6 Q6): the same request again finds the row at 5,
	// builds no PageRank update and never calls the store.
	engine.answer = nil
	if _, err := pagerankPut(t, t.Context(), svc, 5); err != nil {
		t.Fatalf("the same request again = %v", err)
	}
	if got := engine.calls(); len(got) != 1 {
		t.Fatalf("store calls %v; want only the failed one (the retry does not repair)", got)
	}
}

// The write-back runs on forkPagerankWriteBackTimeout: with the bound spent
// before the statement, the write-back fails (d8's answer) and the row keeps
// the saved value.
func TestForkPagerankWriteBackUsesItsBound(t *testing.T) {
	svc, db, engine := pagerankFixture(t, 3)
	observeLogs(t)
	prev := forkPagerankWriteBackTimeout
	forkPagerankWriteBackTimeout = time.Nanosecond
	t.Cleanup(func() { forkPagerankWriteBackTimeout = prev })
	engine.answer = func(context.Context) error { return errors.New("store unavailable") }
	_, err := pagerankPut(t, t.Context(), svc, 5)
	refusedWith(t, err, common.CodeDataError, "Database operation failed")
	if got := rowPagerank(t, db); got != 5 {
		t.Fatalf("row pagerank %d; want the saved 5 (the write-back ran out of its bound)", got)
	}
}

// d9 (A8): a save commits another value between the failed store call and
// the write-back: the compare-and-set finds it and leaves it, with a WARN;
// the request answers the PageRank text.
func TestForkPagerankWriteBackKeepsAConcurrentSave(t *testing.T) {
	svc, db, engine := pagerankFixture(t, 0)
	logs := observeLogs(t)
	engine.answer = func(context.Context) error {
		setPagerank(t, db, 7)
		return errors.New("store unavailable")
	}
	_, err := pagerankPut(t, t.Context(), svc, 5)
	refusedWith(t, err, common.CodeDataError, pagerankText(5, "store unavailable"))
	if got := rowPagerank(t, db); got != 7 {
		t.Fatalf("row pagerank %d; want the concurrent save's 7", got)
	}
	w := logs.FilterLevelExact(zapcore.WarnLevel).FilterMessageSnippet("PageRank changed before the write-back").All()
	if len(w) != 1 || w[0].ContextMap()["dataset"] != "kb-f" || w[0].ContextMap()["pagerank"] != int64(5) || w[0].ContextMap()["old"] != int64(0) {
		t.Fatalf("WARN logs %v; want one for the lost compare-and-set with the dataset, pagerank 5 and old 0", logs.All())
	}
}

// TestForkPagerankWriteBackStatement checks the write-back's query form with
// a DryRun session: every value bound, the compare-and-set in the WHERE; and
// its own bound is §6's 5 s.
func TestForkPagerankWriteBackStatement(t *testing.T) {
	if forkPagerankWriteBackTimeout != 5*time.Second {
		t.Fatalf("write-back bound = %v, want 5 s", forkPagerankWriteBackTimeout)
	}
	db := setupDatasetUpdateTestDB(t)
	stmt := writeBackForkPagerank(db.Session(&gorm.Session{DryRun: true}), datasetPagerankUpdate{value: 5, datasetID: "kb-f"}, 3).Statement
	sql := stmt.SQL.String()
	if !strings.HasPrefix(sql, "UPDATE `knowledgebase` SET `pagerank`=? WHERE id = ? AND pagerank = ?") ||
		fmt.Sprint(stmt.Vars) != "[3 kb-f 5]" {
		t.Fatalf("write-back = %q %v", sql, stmt.Vars)
	}
}

// d7, d10: the PageRank answer is followed by the converge's text after the
// join: UNCONVERGED, still running ("continues"), CONVERGED (the PageRank
// text alone); and d10, a failed write-back with an UNCONVERGED converge.
// The store call waits until the converge's last row read is done, so the
// write-back never meets a read of the shared-cache SQLite.
func TestForkPagerankAnswerCarriesTheConvergeText(t *testing.T) {
	stalledReads := 5
	for name, c := range map[string]struct {
		collection string
		stuck      bool
		block      bool
		writeBack  bool // the write-back fails
		reads      int  // the converge journal length to wait for
		want       string
	}{
		"d7 UNCONVERGED":   {collection: "none", stuck: true, reads: stalledReads, want: pagerankText(5, "store unavailable") + " " + textStalled},
		"d7 still running": {collection: "int8", block: true, want: pagerankText(5, "store unavailable") + " " + textContinues},
		"d7 CONVERGED":     {collection: "int8", reads: 1, want: pagerankText(5, "store unavailable")},
		"d10 the write-back fails, UNCONVERGED": {collection: "none", stuck: true, reads: stalledReads, writeBack: true,
			want: "Database operation failed " + textStalled},
	} {
		t.Run(name, func(t *testing.T) {
			svc, db, fakes := visionFixture(t, visionStored(t, map[string]any{"vision_quantization": "int8"}), 5, nil)
			observeLogs(t)
			setPagerank(t, db, 3)
			engine := &forkPagerankEngine{}
			svc.docEngine = engine
			fakes.collections[convergeG0] = c.collection
			fakes.writes = []string{convergeG0 + " int8"}
			fakes.stuck = c.stuck
			entered := make(chan struct{})
			var once sync.Once
			if c.block {
				gate(t, fakes, nil)
				blocked := fakes.beforeRead
				fakes.beforeRead = func(ctx context.Context) error {
					once.Do(func() { close(entered) })
					return blocked(ctx)
				}
				shortenConvergeDeadline(t, 100*time.Millisecond)
			}
			arm := func() {}
			if c.writeBack {
				arm = failPagerankWriteBack(t, db)
			}
			engine.answer = func(context.Context) error {
				if c.block {
					<-entered
				} else {
					deadline := time.Now().Add(5 * time.Second)
					for len(fakes.convergeJournal()) < c.reads && time.Now().Before(deadline) {
						time.Sleep(time.Millisecond)
					}
				}
				arm()
				return errors.New("store unavailable")
			}
			_, err := convergePutWithin(t, 5*time.Second, svc, `{"pagerank":5}`)
			refusedWith(t, err, common.CodeDataError, c.want)
			want := int64(3)
			if c.writeBack {
				want = 5
			}
			if got := rowPagerank(t, db); got != want {
				t.Fatalf("row pagerank %d, want %d", got, want)
			}
		})
	}
}
