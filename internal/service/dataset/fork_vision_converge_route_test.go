package dataset

import (
	"context"
	"errors"
	"fmt"
	"os"
	"slices"
	"strings"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/engine"
	"ragflow/internal/entity"
	"ragflow/internal/forksettings"
	"ragflow/internal/forksettings/validate"

	"go.uber.org/zap/zapcore"
	"gorm.io/gorm"
)

// TestMain is the backstop of the converge drain (P-RC267 U8 §7 F3): the
// fixtures drain their own converges; a converge that still runs after every
// test fails the package after 30 s instead of outliving it.
func TestMain(m *testing.M) {
	code := m.Run()
	drained := make(chan struct{})
	go func() {
		forkVisionConverges.Wait()
		close(drained)
	}()
	select {
	case <-drained:
	case <-time.After(30 * time.Second):
		fmt.Fprintln(os.Stderr, "a vision quantization converge still ran 30 s after the last test")
		if code == 0 {
			code = 1
		}
	}
	os.Exit(code)
}

// The route cells of the converge (P-RC267 U8-c, design §3 c1-c12, §6 c15,
// R10, §7 F2, F3; lead ruling L1; c16 from the Neon r1 pin round; c13 is in
// fork_vision_settings_test.go, c14 in the integration test): every
// committed save submits the converge at the commit, and UpdateForkDataset
// joins it once, outside the tenant lock,
// through forksettings.ConvergeResponseText and PostCommitMessage. The texts
// are compared whole, so a changed rule or text in either function fails a
// route cell as well as the golden.

const (
	convergeG0 = perDatasetVision
	convergeG1 = "ragflow_tenant-1_kb-f_g1_vision"
)

// The texts of the cells, written out (prod's _converge_failure_text,
// _converge_response_text, _post_commit_result).
const (
	textReaderFailed = "The settings were saved, but the vision collection's quantization could not be confirmed as 'int8' " +
		"(the vision collection ragflow_tenant-1_kb-f_vision could not be read (qdrant down)). Save again to apply it."
	textCollectionLevel = "The settings were saved, but the vision collection's quantization could not be confirmed as 'int8' " +
		"(the vision collection ragflow_tenant-1_kb-f_vision has a collection-level quantization config, which needs an operator fix)."
	textStalled = "The settings were saved, but the vision collection's quantization could not be confirmed as 'int8' " +
		"(the vision collection ragflow_tenant-1_kb-f_vision still reads 'none' after a repeated write). Save again to apply it."
	textCallTimeout = "The settings were saved, but the vision collection's quantization could not be confirmed as 'int8' " +
		"(the vision collection ragflow_tenant-1_kb-f_vision could not be read (context deadline exceeded)). Save again to apply it."
	textContinues = "The settings were saved; the vision collection's quantization change to 'int8' was not confirmed within 0.1 s " +
		"and continues in the background."
)

func shortenConvergeDeadline(t *testing.T, d time.Duration) {
	t.Helper()
	previous := forkVisionConvergeDeadline
	forkVisionConvergeDeadline = d
	t.Cleanup(func() { forkVisionConvergeDeadline = previous })
}

// convergePut runs the update route on kb-f with dump as the validator's
// update dump.
func convergePut(t *testing.T, svc *DatasetService, dump string) (map[string]any, error) {
	t.Helper()
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(dump, `{}`)}})
	return svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`))
}

// convergePutWithin is convergePut that fails the test when the route does
// not answer within bound (a join that waits past its deadline).
func convergePutWithin(t *testing.T, bound time.Duration, svc *DatasetService, dump string) (map[string]any, error) {
	t.Helper()
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(dump, `{}`)}})
	type answer struct {
		data map[string]any
		err  error
	}
	answered := make(chan answer, 1)
	go func() {
		data, err := svc.UpdateForkDataset(withDatasetTestContext(context.Background(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`))
		answered <- answer{data, err}
	}()
	select {
	case a := <-answered:
		return a.data, a.err
	case <-time.After(bound):
		t.Fatalf("the route did not answer within %v", bound)
		return nil, nil
	}
}

// refusedWith fails unless err is a route answer with code and exactly
// message.
func refusedWith(t *testing.T, err error, code common.ErrorCode, message string) {
	t.Helper()
	if err == nil {
		t.Fatalf("the route answered success; want code %d %q", code, message)
	}
	r := routeError(t, err)
	if r.Code != code || r.Message != message {
		t.Fatalf("answer = %d %q\nwant     %d %q", r.Code, r.Message, code, message)
	}
}

func journalIs(t *testing.T, what string, got, want []string) {
	t.Helper()
	if !slices.Equal(got, want) {
		t.Fatalf("%s =\n%s\nwant\n%s", what, strings.Join(got, "\n"), strings.Join(want, "\n"))
	}
}

// gate is a converge read that blocks until released; its release is
// registered as a cleanup after the fixture's drain, so it runs first.
func gate(t *testing.T, fakes *visionFakes, answer error) (release func()) {
	t.Helper()
	open := make(chan struct{})
	var once bool
	release = func() {
		if !once {
			once = true
			close(open)
		}
	}
	fakes.beforeRead = func(ctx context.Context) error {
		select {
		case <-open:
			return answer
		case <-ctx.Done():
			return ctx.Err()
		}
	}
	t.Cleanup(release)
	return release
}

func waitConverges(t *testing.T) {
	t.Helper()
	drained := make(chan struct{})
	go func() {
		forkVisionConverges.Wait()
		close(drained)
	}()
	select {
	case <-drained:
	case <-time.After(5 * time.Second):
		t.Fatal("the converge did not end within 5 s")
	}
}

func TestForkVisionConvergeDeadlineIsProds(t *testing.T) {
	if forkVisionConvergeDeadline != forksettings.ConvergeDeadline || forksettings.ConvergeDeadline != 10*time.Second {
		t.Fatalf("converge deadline = %v (forksettings %v), want prod's 10 s", forkVisionConvergeDeadline, forksettings.ConvergeDeadline)
	}
}

// c1, R10 (§7 F2): an in-place mode change with points. (a) The commit is
// before the first converge entry: every entry carries the committed
// settings generation 1. (b) The tenant lock is released before the join
// returns: the converge's first read waits for the unlock, and the route
// still answers success within its (shortened) wait.
func TestForkVisionConvergeC1AfterTheCommitAndTheUnlock(t *testing.T) {
	svc, _, fakes := visionFixture(t, visionStored(t, nil), 5, visionRecord(nil))
	observeLogs(t)
	fakes.points[convergeG0] = 2
	fakes.collections[convergeG0] = "none"
	fakes.writes = []string{convergeG0 + " int8"}
	unlocked := make(chan struct{})
	fakes.onRelease = func() { close(unlocked) }
	fakes.beforeRead = func(ctx context.Context) error {
		select {
		case <-unlocked:
			return nil
		case <-ctx.Done():
			return ctx.Err()
		}
	}
	shortenConvergeDeadline(t, 2*time.Second)
	if _, err := convergePut(t, svc, `{"parser_config":{"vision_quantization":"int8"}}`); err != nil {
		t.Fatalf("PUT = %v", err)
	}
	journalIs(t, "lock journal", fakes.journal, countJournal(convergeG0, "1"))
	journalIs(t, "converge journal", fakes.convergeJournal(), []string{"read " + convergeG0 + " gen=1 vg=0",
		"write " + convergeG0 + " int8 gen=1 vg=0", "read " + convergeG0 + " gen=1 vg=0"})
}

// c2: a refused save submits nothing: a first-pass refusal, a refusal under
// the lock (the plan's point rule) and a lost compare-and-set (a generation
// moved between the plan and the locked pass).
func TestForkVisionConvergeC2RefusalsSubmitNothing(t *testing.T) {
	for name, c := range map[string]struct {
		chunks  int64
		points  int
		body    string
		setup   func(t *testing.T, db *gorm.DB, f *visionFakes)
		message string
	}{
		"first-pass refusal": {body: `{"parser_config":{"enable_vision_rag":null}}`, message: "enable_vision_rag is null or unset"},
		"refusal under the lock": {points: 2, body: `{"parser_config":{"vision_retrieval_id":"other@runtime@HuggingFace"}}`,
			message: "Cannot change vision retrieval model"},
		"lost compare-and-set": {chunks: 5, body: `{"parser_config":{"vision_quantization":"int8"}}`,
			setup: func(t *testing.T, db *gorm.DB, f *visionFakes) {
				f.beforeCount = func() {
					if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-f").UpdateColumn("vision_generation", 1).Error; err != nil {
						t.Error(err)
					}
				}
			}, message: refusalVisionConcurrent},
	} {
		t.Run(name, func(t *testing.T) {
			svc, db, fakes := visionFixture(t, visionStored(t, nil), c.chunks, visionRecord(nil))
			observeLogs(t)
			fakes.points[convergeG0] = c.points
			if c.setup != nil {
				c.setup(t, db, fakes)
			}
			_, err := convergePut(t, svc, c.body)
			if err == nil || !strings.Contains(err.Error(), c.message) || strings.Contains(err.Error(), "The settings were saved") {
				t.Fatalf("answer = %v; want the refusal %q alone", err, c.message)
			}
			waitConverges(t)
			journalIs(t, "converge journal", fakes.convergeJournal(), nil)
		})
	}
}

// c3: an unchanged resend over an unconverged collection takes the direct
// path (no lock), and the converge writes; success. c5: stored vision off
// stops the converge before any store call; an engine without a vision
// store submits nothing (fork mode off is the same probe,
// TestForkVisionStoreProbeFollowsForkMode); both answer success.
func TestForkVisionConvergeC3C5DirectPath(t *testing.T) {
	t.Run("c3 an unchanged resend converges", func(t *testing.T) {
		svc, _, fakes := visionFixture(t, visionStored(t, map[string]any{"vision_quantization": "int8"}), 5,
			visionRecord(map[string]string{"vision_quantization": "int8"}))
		observeLogs(t)
		fakes.collections[convergeG0] = "none"
		fakes.writes = []string{convergeG0 + " int8"}
		if _, err := convergePut(t, svc, `{"parser_config":{"vision_quantization":"int8"}}`); err != nil {
			t.Fatalf("PUT = %v", err)
		}
		journalIs(t, "lock journal", fakes.journal, nil)
		journalIs(t, "converge journal", fakes.convergeJournal(), []string{"read " + convergeG0 + " gen=0 vg=0",
			"write " + convergeG0 + " int8 gen=0 vg=0", "read " + convergeG0 + " gen=0 vg=0"})
	})
	t.Run("c5 stored vision off", func(t *testing.T) {
		svc, _, fakes := visionFixture(t, visionStored(t, map[string]any{"enable_vision_rag": false, "vision_quantization": "int8"}), 5, nil)
		observeLogs(t)
		fakes.collections[convergeG0] = "none"
		if _, err := convergePut(t, svc, `{"description":"d"}`); err != nil {
			t.Fatalf("PUT = %v", err)
		}
		journalIs(t, "converge journal", fakes.convergeJournal(), nil)
	})
	t.Run("c5 an engine without a vision store", func(t *testing.T) {
		svc, _, fakes := visionFixture(t, visionStored(t, map[string]any{"vision_quantization": "int8"}), 5, nil)
		observeLogs(t)
		forkVisionStoreOf = func(engine.DocEngine) forkVisionStore { return nil }
		if _, err := convergePut(t, svc, `{"description":"d"}`); err != nil {
			t.Fatalf("PUT = %v", err)
		}
		waitConverges(t)
		journalIs(t, "converge journal", fakes.convergeJournal(), nil)
	})
}

// c4: a save without parser_config on a vision dataset still converges, and
// a text that reads the saved config (the "continues" text of a converge
// past the wait) names the locked row's mode.
func TestForkVisionConvergeC4SaveWithoutParserConfig(t *testing.T) {
	svc, db, fakes := visionFixture(t, visionStored(t, map[string]any{"vision_quantization": "int8"}), 5, nil)
	observeLogs(t)
	fakes.collections[convergeG0] = "int8"
	release := gate(t, fakes, nil)
	shortenConvergeDeadline(t, 100*time.Millisecond)
	_, err := convergePutWithin(t, 5*time.Second, svc, `{"description":"d"}`)
	refusedWith(t, err, common.CodeDataError, textContinues)
	release()
	waitConverges(t)
	if kb := kbRow(t, db, "kb-f"); kb.Description == nil || *kb.Description != "d" {
		t.Fatalf("description = %v; want the save committed", kb.Description)
	}
	journalIs(t, "converge journal", fakes.convergeJournal(), []string{"read " + convergeG0 + " gen=0 vg=0"})
}

// c6-c8: the converge's end states over a success: the reader fails (102,
// "Save again", the row committed, and the same request again converges);
// a collection-level config (no "Save again"); a write that never takes
// (UNCONVERGED after two writes and three reads).
func TestForkVisionConvergeC6C8EndStates(t *testing.T) {
	t.Run("c6 the reader fails; the same request again converges", func(t *testing.T) {
		svc, db, fakes := visionFixture(t, visionStored(t, map[string]any{"vision_quantization": "int8"}), 5, nil)
		observeLogs(t)
		fakes.readErr = errors.New("qdrant down")
		_, err := convergePut(t, svc, `{"description":"d"}`)
		refusedWith(t, err, common.CodeDataError, textReaderFailed)
		if kb := kbRow(t, db, "kb-f"); kb.Description == nil || *kb.Description != "d" {
			t.Fatalf("description = %v; want the save committed", kb.Description)
		}
		fakes.mu.Lock()
		fakes.readErr, fakes.collections[convergeG0], fakes.writes = nil, "none", []string{convergeG0 + " int8"}
		fakes.mu.Unlock()
		if _, err := convergePut(t, svc, `{"description":"d"}`); err != nil {
			t.Fatalf("the same request again = %v", err)
		}
		journalIs(t, "converge journal", fakes.convergeJournal(), []string{"read " + convergeG0 + " gen=0 vg=0",
			"read " + convergeG0 + " gen=0 vg=0", "write " + convergeG0 + " int8 gen=0 vg=0", "read " + convergeG0 + " gen=0 vg=0"})
	})
	t.Run("c7 a collection-level config", func(t *testing.T) {
		svc, _, fakes := visionFixture(t, visionStored(t, map[string]any{"vision_quantization": "int8"}), 5, nil)
		observeLogs(t)
		fakes.collections[convergeG0] = forksettings.VisionStateUnknownCollectionLevel
		_, err := convergePut(t, svc, `{"description":"d"}`)
		refusedWith(t, err, common.CodeDataError, textCollectionLevel)
	})
	t.Run("c8 the write never takes", func(t *testing.T) {
		svc, _, fakes := visionFixture(t, visionStored(t, map[string]any{"vision_quantization": "int8"}), 5, nil)
		observeLogs(t)
		fakes.collections[convergeG0] = "none"
		fakes.writes = []string{convergeG0 + " int8"}
		fakes.stuck = true
		_, err := convergePut(t, svc, `{"description":"d"}`)
		refusedWith(t, err, common.CodeDataError, textStalled)
		read, write := "read "+convergeG0+" gen=0 vg=0", "write "+convergeG0+" int8 gen=0 vg=0"
		journalIs(t, "converge journal", fakes.convergeJournal(), []string{read, write, read, write, read})
	})
}

// c9 (§6 Q1, both orders) on the vision path: (a) the wait is shorter than
// the call timeout: the route answers the "continues" text with the wait's
// value while the converge still blocks and the tenant lock is already
// free; the converge ends later and logs. (b) The call timeout is shorter
// than the wait: the read times out first, and the route answers its
// UNKNOWN text.
func TestForkVisionConvergeC9PastTheDeadline(t *testing.T) {
	t.Run("a the wait ends first", func(t *testing.T) {
		svc, _, fakes := visionFixture(t, visionStored(t, nil), 5, visionRecord(nil))
		logs := observeLogs(t)
		fakes.points[convergeG0] = 2
		release := gate(t, fakes, errors.New("released"))
		shortenConvergeDeadline(t, 100*time.Millisecond)
		_, err := convergePutWithin(t, 5*time.Second, svc, `{"parser_config":{"vision_quantization":"int8"}}`)
		refusedWith(t, err, common.CodeDataError, textContinues)
		journalIs(t, "lock journal", fakes.journal, countJournal(convergeG0, "1"))
		if n := len(forkVisionConvergeSlots); n != 1 {
			t.Fatalf("%d converges hold a slot after the answer; want the blocked one", n)
		}
		release()
		waitConverges(t)
		e := logs.FilterLevelExact(zapcore.ErrorLevel).All()
		if len(e) != 1 || e[0].ContextMap()["state"] != "UNKNOWN" {
			t.Fatalf("ERROR logs %v; want the converge's UNKNOWN end once", e)
		}
	})
	t.Run("b the call timeout ends first", func(t *testing.T) {
		svc, _, fakes := visionFixture(t, visionStored(t, nil), 5, visionRecord(nil))
		observeLogs(t)
		fakes.points[convergeG0] = 2
		shortenCallTimeout(t, 50*time.Millisecond)
		shortenConvergeDeadline(t, 3*time.Second)
		fakes.beforeRead = func(ctx context.Context) error { return blockUntilDone(ctx) }
		_, err := convergePutWithin(t, 5*time.Second, svc, `{"parser_config":{"vision_quantization":"int8"}}`)
		refusedWith(t, err, common.CodeDataError, textCallTimeout)
	})
}

// c10: an enable save over a collection with points and another mode: the
// converge writes the row's mode (no chunks: the vision guard refuses an
// enable over chunks before the plan). c11: a bump save: the converge reads
// the new generation's collection (absent) and nothing names the old one.
func TestForkVisionConvergeC10C11Generations(t *testing.T) {
	t.Run("c10 enable over a collection with another mode", func(t *testing.T) {
		svc, _, fakes := visionFixture(t, visionStored(t, map[string]any{"enable_vision_rag": false, "vision_quantization": "int8"}), 0,
			visionRecord(map[string]string{"vision_quantization": "int8"}))
		observeLogs(t)
		fakes.points[convergeG0] = 2
		fakes.collections[convergeG0] = "none"
		fakes.writes = []string{convergeG0 + " int8"}
		if _, err := convergePut(t, svc, `{"parser_config":{"enable_vision_rag":true}}`); err != nil {
			t.Fatalf("PUT = %v", err)
		}
		journalIs(t, "converge journal", fakes.convergeJournal(), []string{"read " + convergeG0 + " gen=1 vg=0",
			"write " + convergeG0 + " int8 gen=1 vg=0", "read " + convergeG0 + " gen=1 vg=0"})
	})
	t.Run("c11 a bump reads the new generation", func(t *testing.T) {
		svc, _, fakes := visionFixture(t, visionStored(t, nil), 5, visionRecord(nil))
		observeLogs(t)
		fakes.collections[convergeG0] = "none"
		if _, err := convergePut(t, svc, `{"parser_config":{"vision_quantization":"int8"}}`); err != nil {
			t.Fatalf("PUT = %v", err)
		}
		journalIs(t, "converge journal", fakes.convergeJournal(), []string{"read " + convergeG1 + " gen=1 vg=1"})
	})
}

// c16 (U8 Neon r1 pin round, P1): the vision change disappears between the
// lock-free first pass and the lock (here a concurrent save stores the sent
// mode when the lock is taken), so the first pass again under the lock is an
// ordinary update and commits without a plan. The route joins that pass's
// converge: a converge whose reader fails turns the success into 102 with
// its text, and the save (the description) is committed.
func TestForkVisionConvergeC16TheLockPassCommits(t *testing.T) {
	svc, db, fakes := visionFixture(t, visionStored(t, nil), 5, visionRecord(nil))
	observeLogs(t)
	fakes.points[convergeG0] = 2
	fakes.readErr = errors.New("qdrant down")
	concurrent := visionStored(t, map[string]any{"vision_quantization": "int8"})
	fakes.onAcquire = func() {
		fakes.onAcquire = nil
		if err := db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", concurrent, "kb-f").Error; err != nil {
			t.Error(err)
		}
	}
	_, err := convergePut(t, svc, `{"description":"d","parser_config":{"vision_quantization":"int8"}}`)
	refusedWith(t, err, common.CodeDataError, textReaderFailed)
	if kb := kbRow(t, db, "kb-f"); kb.Description == nil || *kb.Description != "d" {
		t.Fatalf("description = %v; want the save committed", kb.Description)
	}
	// No count: the pass under the lock found no vision change and planned
	// nothing (a save without one keeps the settings generation).
	journalIs(t, "lock journal", fakes.journal, []string{"lock gen=0", "unlock gen=0"})
	journalIs(t, "converge journal", fakes.convergeJournal(), []string{"read " + convergeG0 + " gen=0 vg=0"})
}

// failForkResponseRead fails forkDatasetResponse's profile read (the one
// non-locking read of the profile outside a transaction on the update path;
// the converge's row read joins the knowledgebase and is left alone).
func failForkResponseRead(t *testing.T, db *gorm.DB) {
	t.Helper()
	const name = "test:u8-c12-response-read"
	if err := db.Callback().Query().Before("gorm:query").Register(name, func(tx *gorm.DB) {
		if _, inTx := tx.Statement.ConnPool.(gorm.TxCommitter); inTx || tx.Statement.Table != "fork_dataset_profile" {
			return
		}
		if strings.Contains(fmt.Sprintf("%v %+v", tx.Statement.Selects, tx.Statement.Clauses["SELECT"]), "kb_id AS k") {
			_ = tx.AddError(errors.New("the profile read failed"))
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Query().Remove(name) })
}

// c12 (with A9): the response read fails after the commit: 102 "Database
// operation failed" (prod's handler answer), then with an UNCONVERGED
// converge one space and the text, the failure's code kept; with a
// CONVERGED one the failure alone.
func TestForkVisionConvergeC12ResponseReadFails(t *testing.T) {
	for name, c := range map[string]struct {
		collection string
		stuck      bool
		want       string
	}{
		"UNCONVERGED": {collection: "none", stuck: true, want: "Database operation failed " + textStalled},
		"CONVERGED":   {collection: "int8", want: "Database operation failed"},
	} {
		t.Run(name, func(t *testing.T) {
			svc, db, fakes := visionFixture(t, visionStored(t, map[string]any{"vision_quantization": "int8"}), 5, nil)
			observeLogs(t)
			fakes.collections[convergeG0] = c.collection
			fakes.writes = []string{convergeG0 + " int8"}
			fakes.stuck = c.stuck
			failForkResponseRead(t, db)
			_, err := convergePut(t, svc, `{"description":"d"}`)
			refusedWith(t, err, common.CodeDataError, c.want)
		})
	}
}

// c15 (prod astra A1): the route reads "finished" once, through the
// handle's wait (step 6 pins its one look), and answers from what it read,
// never from the clock: a handle that finished but was submitted long past
// the deadline answers its outcome's text, over a success and over a
// failure; a handle still running answers the "continues" text; no handle
// leaves the result as it is.
func TestForkVisionConvergeC15TheRouteAnswersWhatItRead(t *testing.T) {
	outcome := forksettings.ConvergeOutcome{State: "UNCONVERGED", Mode: "int8", Read: "none",
		Reason: "the vision collection ragflow_tenant-1_kb-f_vision still reads 'none' after a repeated write"}
	done := make(chan struct{})
	close(done)
	finishedLate := &forkVisionConvergeHandle{submittedAt: time.Now().Add(-time.Hour), done: done, outcome: outcome}
	config := map[string]any{"vision_quantization": "int8"}
	data := map[string]any{"id": "kb-f"}

	got, err := (&forkSave{converge: finishedLate, config: config}).answer(data, nil)
	if got != nil {
		t.Fatalf("data = %v; want none with a refusal", got)
	}
	refusedWith(t, err, common.CodeDataError, textStalled)
	_, err = (&forkSave{converge: finishedLate, config: config}).answer(nil, forkRefusal(common.CodeServerError, "database operation failed"))
	refusedWith(t, err, common.CodeServerError, "database operation failed "+textStalled)
	// The outcome's mode (the row the converge read) names the text, not the
	// saved config's.
	_, err = (&forkSave{converge: finishedLate, config: map[string]any{"vision_quantization": "none"}}).answer(data, nil)
	refusedWith(t, err, common.CodeDataError, textStalled)

	shortenConvergeDeadline(t, 100*time.Millisecond)
	running := &forkVisionConvergeHandle{submittedAt: time.Now(), done: make(chan struct{})}
	_, err = (&forkSave{converge: running, config: config}).answer(data, nil)
	refusedWith(t, err, common.CodeDataError, textContinues)

	if got, err := (&forkSave{}).answer(data, nil); err != nil || got["id"] != "kb-f" {
		t.Fatalf("no handle: %v, %v; want the success as it is", got, err)
	}
	failure := forkRefusal(common.CodeServerError, "database operation failed")
	if _, err := (&forkSave{}).answer(nil, failure); err == nil || routeError(t, err).Message != "database operation failed" {
		t.Fatalf("no handle over a failure: %v; want the failure as it is", err)
	}
}

// R10 (§7 F3): installVisionFakes drains the test's converges before the
// fixtures are restored. A converge that is released by the test's own
// cleanup and then needs 300 ms more has ended when the subtest returns.
func TestForkVisionConvergeFixturesDrain(t *testing.T) {
	t.Run("a converge outlives the answer", func(t *testing.T) {
		svc, _, fakes := visionFixture(t, visionStored(t, map[string]any{"vision_quantization": "int8"}), 5, nil)
		observeLogs(t)
		fakes.collections[convergeG0] = "int8"
		gate(t, fakes, nil)
		before := fakes.beforeRead
		fakes.beforeRead = func(ctx context.Context) error {
			err := before(ctx)
			time.Sleep(300 * time.Millisecond)
			return err
		}
		shortenConvergeDeadline(t, 50*time.Millisecond)
		_, err := convergePutWithin(t, 5*time.Second, svc, `{"description":"d"}`)
		if err == nil || !strings.Contains(err.Error(), "continues in the background") {
			t.Fatalf("answer = %v; want the continues text", err)
		}
	})
	if n := len(forkVisionConvergeSlots); n != 0 {
		t.Fatalf("%d converges still hold a slot after the subtest; the fixture did not drain", n)
	}
}
