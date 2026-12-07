package dataset

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/forksettings"

	"go.uber.org/zap"
	"go.uber.org/zap/zapcore"
	"go.uber.org/zap/zaptest/observer"
	"gorm.io/gorm"
)

// drainForkVisionConverges registers, as a cleanup, the wait for every
// converge the test started. Register it after the fixtures the converge
// reads (dao.DB, the store), so it runs before they are restored.
func drainForkVisionConverges(t *testing.T) {
	t.Helper()
	t.Cleanup(forkVisionConverges.Wait)
}

// scriptedConvergeStore is a converge store whose answers are functions; a
// nil write records nothing and succeeds.
type scriptedConvergeStore struct {
	mu    sync.Mutex
	calls []string
	read  func(ctx context.Context, n int) (string, bool, error)
	write func(ctx context.Context) error
}

func (s *scriptedConvergeStore) note(call string) int {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.calls = append(s.calls, call)
	n := 0
	for _, c := range s.calls {
		if c == call {
			n++
		}
	}
	return n
}

func (s *scriptedConvergeStore) journal() []string {
	s.mu.Lock()
	defer s.mu.Unlock()
	return append([]string(nil), s.calls...)
}

func (s *scriptedConvergeStore) VisionQuantizationState(ctx context.Context, collection string) (string, bool, error) {
	return s.read(ctx, s.note("read "+collection))
}

func (s *scriptedConvergeStore) SetVisionQuantization(ctx context.Context, collection, mode string) error {
	s.note("write " + collection + " " + mode)
	if s.write == nil {
		return nil
	}
	return s.write(ctx)
}

var initTestLogger sync.Once

// observeLogs routes common.Logger to an observer for the test. common.Error
// reads the level InitLogger sets, so the logger is initialised once first.
func observeLogs(t *testing.T) *observer.ObservedLogs {
	t.Helper()
	previous := common.Logger
	initTestLogger.Do(func() {
		if err := common.InitLogger("info", common.FileOutput{}, ""); err != nil {
			t.Fatal(err)
		}
	})
	core, logs := observer.New(zap.DebugLevel)
	common.Logger = zap.New(core)
	t.Cleanup(func() { common.Logger = previous })
	return logs
}

// convergeFixture is kb-f (tenant-1) with the stored config on dao.DB, the
// log observed and the converges drained before the database is restored.
func convergeFixture(t *testing.T, stored string) *observer.ObservedLogs {
	t.Helper()
	forkUpdateFixture(t, stored, 0)
	logs := observeLogs(t)
	drainForkVisionConverges(t)
	return logs
}

func finished(t *testing.T, h *forkVisionConvergeHandle) forksettings.ConvergeOutcome {
	t.Helper()
	select {
	case <-h.done:
		return h.outcome
	case <-time.After(10 * time.Second):
		t.Fatal("the converge did not end within 10 s")
		return forksettings.ConvergeOutcome{}
	}
}

func errorLogs(logs *observer.ObservedLogs) []observer.LoggedEntry {
	return logs.FilterLevelExact(zapcore.ErrorLevel).All()
}

const convergeInt8 = `{"enable_vision_rag":true,"vision_quantization":"int8"}`

// TestForkVisionConvergeWorker pins U8-b's worker (P-RC267 U8 §3 b18-b22) on
// the real row read (dao.DB) and the real rule with a scripted store.
func TestForkVisionConvergeWorker(t *testing.T) {
	t.Run("b18 CONVERGED logs nothing; the collection is the row's generation", func(t *testing.T) {
		logs := convergeFixture(t, convergeInt8)
		if err := dao.DB.Exec("UPDATE knowledgebase SET vision_generation = 3 WHERE id = ?", "kb-f").Error; err != nil {
			t.Fatal(err)
		}
		store := &scriptedConvergeStore{read: func(context.Context, int) (string, bool, error) { return "int8", true, nil }}
		got := finished(t, submitForkVisionConverge(t.Context(), store, "kb-f"))
		if got != (forksettings.ConvergeOutcome{State: "CONVERGED", Mode: "int8", Read: "int8", Reason: "collection matches the row"}) {
			t.Fatalf("outcome %+v", got)
		}
		if j := store.journal(); len(j) != 1 || j[0] != "read ragflow_tenant-1_kb-f_g3_vision" {
			t.Fatalf("store calls %q", j)
		}
		if e := errorLogs(logs); len(e) != 0 {
			t.Fatalf("ERROR logs %v; want none", e)
		}
	})

	t.Run("b18 UNCONVERGED logs once with the dataset, state, mode, read and reason", func(t *testing.T) {
		logs := convergeFixture(t, convergeInt8)
		store := &scriptedConvergeStore{read: func(context.Context, int) (string, bool, error) { return "none", true, nil }}
		got := finished(t, submitForkVisionConverge(t.Context(), store, "kb-f"))
		if got.State != "UNCONVERGED" || got.Mode != "int8" || got.Read != "none" {
			t.Fatalf("outcome %+v", got)
		}
		e := errorLogs(logs)
		if len(e) != 1 {
			t.Fatalf("ERROR logs %v; want one", e)
		}
		fields := e[0].ContextMap()
		for key, want := range map[string]string{"dataset": "kb-f", "state": "UNCONVERGED", "mode": "int8", "read": "none", "reason": got.Reason} {
			if fields[key] != want {
				t.Fatalf("ERROR log field %s = %v, want %q (all: %v)", key, fields[key], want, fields)
			}
		}
	})

	t.Run("b19 a store that panics ends UNKNOWN on the handle and is logged", func(t *testing.T) {
		logs := convergeFixture(t, convergeInt8)
		store := &scriptedConvergeStore{read: func(context.Context, int) (string, bool, error) { panic("boom") }}
		got := finished(t, submitForkVisionConverge(t.Context(), store, "kb-f"))
		if got != (forksettings.ConvergeOutcome{State: "UNKNOWN", Mode: "int8", Reason: "unexpected error: boom"}) {
			t.Fatalf("outcome %+v", got)
		}
		if e := errorLogs(logs); len(e) != 1 {
			t.Fatalf("ERROR logs %v; want one", e)
		}
	})

	t.Run("b20 four run at once; the fifth runs after a slot frees; none is cancelled", func(t *testing.T) {
		convergeFixture(t, convergeInt8)
		entered, release := make(chan struct{}, 5), make(chan struct{})
		store := &scriptedConvergeStore{read: func(ctx context.Context, _ int) (string, bool, error) {
			entered <- struct{}{}
			select {
			case <-release:
				return "int8", true, nil
			case <-ctx.Done():
				return "", false, ctx.Err()
			}
		}}
		var handles []*forkVisionConvergeHandle
		for range 5 {
			handles = append(handles, submitForkVisionConverge(t.Context(), store, "kb-f"))
		}
		for i := range 4 {
			select {
			case <-entered:
			case <-time.After(5 * time.Second):
				t.Fatalf("only %d converges entered the reader", i)
			}
		}
		select {
		case <-entered:
			t.Fatal("a fifth converge ran while four held the slots")
		case <-time.After(200 * time.Millisecond):
		}
		release <- struct{}{}
		select {
		case <-entered:
		case <-time.After(5 * time.Second):
			t.Fatal("the fifth converge did not start after a slot freed")
		}
		close(release)
		for _, h := range handles {
			if got := finished(t, h); got.State != "CONVERGED" {
				t.Fatalf("outcome %+v", got)
			}
		}
	})

	t.Run("b21 a read past the call timeout ends UNKNOWN", func(t *testing.T) {
		convergeFixture(t, convergeInt8)
		shortenCallTimeout(t, 50*time.Millisecond)
		store := &scriptedConvergeStore{read: func(ctx context.Context, _ int) (string, bool, error) {
			return "", false, blockUntilDone(ctx)
		}}
		got := finished(t, submitForkVisionConverge(t.Context(), store, "kb-f"))
		want := "the vision collection ragflow_tenant-1_kb-f_vision could not be read (context deadline exceeded)"
		if got.State != "UNKNOWN" || got.Reason != want {
			t.Fatalf("outcome %+v; want UNKNOWN, %q", got, want)
		}
	})

	t.Run("b21 a row read past the call timeout ends UNKNOWN", func(t *testing.T) {
		convergeFixture(t, convergeInt8)
		shortenCallTimeout(t, 50*time.Millisecond)
		hangConvergeRowRead(t)
		store := &scriptedConvergeStore{read: func(context.Context, int) (string, bool, error) { return "int8", true, nil }}
		got := finished(t, submitForkVisionConverge(t.Context(), store, "kb-f"))
		want := "the dataset row could not be read (context deadline exceeded)"
		if got.State != "UNKNOWN" || got.Reason != want {
			t.Fatalf("outcome %+v; want UNKNOWN, %q", got, want)
		}
		if j := store.journal(); len(j) != 0 {
			t.Fatalf("store calls %q; want none after the row read failed", j)
		}
	})

	t.Run("b21 a write past the call timeout is logged and read again", func(t *testing.T) {
		logs := convergeFixture(t, convergeInt8)
		shortenCallTimeout(t, 50*time.Millisecond)
		store := &scriptedConvergeStore{
			read: func(_ context.Context, n int) (string, bool, error) {
				if n == 1 {
					return "none", true, nil
				}
				return "int8", true, nil
			},
			write: blockUntilDone,
		}
		got := finished(t, submitForkVisionConverge(t.Context(), store, "kb-f"))
		if got.State != "CONVERGED" {
			t.Fatalf("outcome %+v", got)
		}
		want := []string{"read ragflow_tenant-1_kb-f_vision", "write ragflow_tenant-1_kb-f_vision int8", "read ragflow_tenant-1_kb-f_vision"}
		if j := store.journal(); strings.Join(j, "|") != strings.Join(want, "|") {
			t.Fatalf("store calls %q, want %q", j, want)
		}
		warns := logs.FilterLevelExact(zapcore.WarnLevel).All()
		if len(warns) != 1 || !strings.Contains(fmt.Sprint(warns[0].ContextMap()["error"]), "context deadline exceeded") {
			t.Fatalf("WARN logs %v; want one with the write's deadline error", warns)
		}
	})

	t.Run("R10 the drain waits for a running converge", func(t *testing.T) {
		convergeFixture(t, convergeInt8)
		gate := make(chan struct{})
		store := &scriptedConvergeStore{read: func(context.Context, int) (string, bool, error) {
			<-gate
			return "int8", true, nil
		}}
		h := submitForkVisionConverge(t.Context(), store, "kb-f")
		drained := make(chan struct{})
		go func() {
			forkVisionConverges.Wait()
			close(drained)
		}()
		select {
		case <-drained:
			t.Fatal("the drain returned while a converge ran")
		case <-time.After(100 * time.Millisecond):
		}
		close(gate)
		finished(t, h)
		select {
		case <-drained:
		case <-time.After(5 * time.Second):
			t.Fatal("the drain did not return after the converge ended")
		}
	})

	t.Run("b22 a cancelled request does not stop the converge", func(t *testing.T) {
		convergeFixture(t, convergeInt8)
		ctx, cancel := context.WithCancel(t.Context())
		gate := make(chan struct{})
		var live []bool
		store := &scriptedConvergeStore{
			read: func(ctx context.Context, n int) (string, bool, error) {
				<-gate
				live = append(live, ctx.Err() == nil)
				if n == 1 {
					return "none", true, nil
				}
				return "int8", true, nil
			},
			write: func(ctx context.Context) error {
				live = append(live, ctx.Err() == nil)
				return nil
			},
		}
		h := submitForkVisionConverge(ctx, store, "kb-f")
		cancel()
		close(gate)
		if got := finished(t, h); got.State != "CONVERGED" {
			t.Fatalf("outcome %+v", got)
		}
		if len(live) != 3 || !live[0] || !live[1] || !live[2] {
			t.Fatalf("store calls saw a live context %v; want three true", live)
		}
	})
}

// TestForkVisionConvergeWorkerReadsTheRowOnEveryPass pins b17's worker half
// (lead ruling, step 7): a save commits a new mode and vision generation
// between pass 1 and pass 2 (here inside the scripted write, on dao.DB, in
// its own transaction); pass 2 reads the new row, names the new
// generation's collection and converges on the new mode.
func TestForkVisionConvergeWorkerReadsTheRowOnEveryPass(t *testing.T) {
	convergeFixture(t, convergeInt8)
	committed := false
	store := &scriptedConvergeStore{
		read: func(context.Context, int) (string, bool, error) {
			if !committed {
				return "none", true, nil
			}
			return "binary", true, nil
		},
		write: func(context.Context) error {
			if committed {
				return nil
			}
			committed = true
			return dao.DB.Transaction(func(tx *gorm.DB) error {
				if err := tx.Exec("UPDATE knowledgebase SET vision_generation = 1 WHERE id = ?", "kb-f").Error; err != nil {
					return err
				}
				return tx.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?",
					`{"enable_vision_rag":true,"vision_quantization":"binary"}`, "kb-f").Error
			})
		},
	}
	got := finished(t, submitForkVisionConverge(t.Context(), store, "kb-f"))
	if got != (forksettings.ConvergeOutcome{State: "CONVERGED", Mode: "binary", Read: "binary", Reason: "collection matches the row"}) {
		t.Fatalf("outcome %+v", got)
	}
	want := []string{"read ragflow_tenant-1_kb-f_vision", "write ragflow_tenant-1_kb-f_vision int8", "read ragflow_tenant-1_kb-f_g1_vision"}
	if j := store.journal(); strings.Join(j, "|") != strings.Join(want, "|") {
		t.Fatalf("store calls %q, want %q", j, want)
	}
}

// panickingLogs routes common.Logger to an observer whose ERROR entries
// panic the first times times (a negative times: always), as a broken logger
// would (RC-548).
func panickingLogs(t *testing.T, times int32) *observer.ObservedLogs {
	t.Helper()
	logs := observeLogs(t)
	remaining := &atomic.Int32{}
	remaining.Store(times)
	common.Logger = zap.New(panicOnErrorCore{Core: common.Logger.Core(), remaining: remaining})
	return logs
}

type panicOnErrorCore struct {
	zapcore.Core
	remaining *atomic.Int32
}

func (c panicOnErrorCore) With(fields []zapcore.Field) zapcore.Core {
	return panicOnErrorCore{Core: c.Core.With(fields), remaining: c.remaining}
}

func (c panicOnErrorCore) Check(entry zapcore.Entry, checked *zapcore.CheckedEntry) *zapcore.CheckedEntry {
	if c.Enabled(entry.Level) {
		return checked.AddCore(entry, c)
	}
	return checked
}

func (c panicOnErrorCore) Write(entry zapcore.Entry, fields []zapcore.Field) error {
	if entry.Level == zapcore.ErrorLevel && (c.remaining.Load() < 0 || c.remaining.Add(-1) >= 0) {
		panic("the logger broke")
	}
	return c.Core.Write(entry, fields)
}

// TestForkVisionConvergeRecoversAPanicAfterTheRule pins lead ruling L2 (R1):
// a panic after the rule (here the end-state ERROR log) ends UNKNOWN with
// "unexpected error: <value>" and the rule's mode and read; done closes, the
// slot is freed and the drain returns. When the logger panics once, the
// recovered end is logged; when it always panics, the second panic is
// dropped and the process lives.
func TestForkVisionConvergeRecoversAPanicAfterTheRule(t *testing.T) {
	for name, times := range map[string]int32{"the logger panics once": 1, "the logger always panics": -1} {
		t.Run(name, func(t *testing.T) {
			forkUpdateFixture(t, convergeInt8, 0)
			logs := panickingLogs(t, times)
			drainForkVisionConverges(t)
			store := &scriptedConvergeStore{read: func(context.Context, int) (string, bool, error) { return "none", true, nil }}
			got := finished(t, submitForkVisionConverge(t.Context(), store, "kb-f"))
			want := forksettings.ConvergeOutcome{State: "UNKNOWN", Mode: "int8", Read: "none", Reason: "unexpected error: the logger broke"}
			if got != want {
				t.Fatalf("outcome %+v, want %+v", got, want)
			}
			drained := make(chan struct{})
			go func() {
				forkVisionConverges.Wait()
				close(drained)
			}()
			select {
			case <-drained:
			case <-time.After(5 * time.Second):
				t.Fatal("the drain did not return after the converge panicked")
			}
			if n := len(forkVisionConvergeSlots); n != 0 {
				t.Fatalf("%d slots held after the converge ended; want 0", n)
			}
			e := errorLogs(logs)
			if times > 0 {
				if len(e) != 1 || e[0].ContextMap()["reason"] != want.Reason || e[0].ContextMap()["state"] != "UNKNOWN" {
					t.Fatalf("ERROR logs %v; want the recovered UNKNOWN once", e)
				}
			} else if len(e) != 0 {
				t.Fatalf("ERROR logs %v; want none from a logger that always panics", e)
			}
		})
	}
}

// TestForkVisionConvergeHandleWait pins the route's one look at a handle:
// the deadline counts from the submit, the outcome comes when finished, and
// nil when not.
func TestForkVisionConvergeHandleWait(t *testing.T) {
	outcome := forksettings.ConvergeOutcome{State: "UNCONVERGED", Mode: "int8", Read: "none", Reason: "r"}
	done := make(chan struct{})
	close(done)
	if got := (&forkVisionConvergeHandle{submittedAt: time.Now(), done: done, outcome: outcome}).wait(time.Hour); got == nil || *got != outcome {
		t.Fatalf("finished handle: wait = %v, want %+v", got, outcome)
	}
	running := &forkVisionConvergeHandle{submittedAt: time.Now().Add(-time.Minute), done: make(chan struct{})}
	start := time.Now()
	if got := running.wait(10 * time.Second); got != nil {
		t.Fatalf("running handle: wait = %+v, want nil", got)
	}
	if waited := time.Since(start); waited > time.Second {
		t.Fatalf("a handle submitted a minute ago waited %v for a 10 s deadline; the deadline counts from the submit", waited)
	}
	late := &forkVisionConvergeHandle{submittedAt: time.Now(), done: make(chan struct{})}
	go func() {
		time.Sleep(20 * time.Millisecond)
		late.outcome = outcome
		close(late.done)
	}()
	if got := late.wait(10 * time.Second); got == nil || *got != outcome {
		t.Fatalf("a handle that finishes inside the deadline: wait = %v, want %+v", got, outcome)
	}
}

// blockUntilDone is a store call that hangs until its context ends; a call
// with no deadline gives up after 5 s with an error of its own, so a missing
// call timeout fails the test instead of hanging the drain.
func blockUntilDone(ctx context.Context) error {
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-time.After(5 * time.Second):
		return errors.New("the call had no timeout")
	}
}

// hangConvergeRowRead makes the converge's row read on dao.DB (the one
// query that selects knowledgebase.tenant_id with the vision generation)
// hang until its statement context ends, and fail with that context's
// error.
func hangConvergeRowRead(t *testing.T) {
	t.Helper()
	const name = "test:u8-b21-row-read"
	if err := dao.DB.Callback().Query().Before("gorm:query").Register(name, func(tx *gorm.DB) {
		if strings.Contains(fmt.Sprintf("%v %+v", tx.Statement.Selects, tx.Statement.Clauses["SELECT"]), "knowledgebase.tenant_id, knowledgebase.vision_generation") {
			_ = tx.AddError(blockUntilDone(tx.Statement.Context))
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = dao.DB.Callback().Query().Remove(name) })
}

// TestForkVisionConvergeCallTimeoutIsProds pins the bound of each converge
// call at prod's Qdrant client timeout.
func TestForkVisionConvergeCallTimeoutIsProds(t *testing.T) {
	if forkVisionConvergeCallTimeout != 10*time.Second {
		t.Fatalf("converge call timeout = %v, want prod's 10 s", forkVisionConvergeCallTimeout)
	}
}

func shortenCallTimeout(t *testing.T, d time.Duration) {
	t.Helper()
	previous := forkVisionConvergeCallTimeout
	forkVisionConvergeCallTimeout = d
	t.Cleanup(func() { forkVisionConvergeCallTimeout = previous })
}
