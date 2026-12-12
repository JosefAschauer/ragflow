package knowledge_compile

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/entity"
	kccommon "ragflow/internal/ingestion/component/knowledge_compiler/common"
	"ragflow/internal/service/nav"
)

// U3b (RC-649 A4, rc649_fix_design_20261211.md §2.3 item 6): processClaim's
// exits are decided by classifyExit. A cancelled context is the shutdown exit
// whichever select arm fired and whatever the batch or the Ack returned, and it
// gives the attempt back through ReleaseClaim on a detached context; so does
// the rebuild pause. Every other exit is counted.

// exitScheduler wraps the fake with the faults the exit pins need and records
// ReleaseClaim (with its context's error at call time) and SetError.
type exitScheduler struct {
	*FakeScheduler
	mu        sync.Mutex
	releases  []error
	setErrors []string
	// touch, when set, replaces TouchClaim's outcome.
	touch func(ctx context.Context) (bool, error)
	// ack, when set, runs instead of the fake's Ack and returns its error.
	ack func(ctx context.Context) error
}

func (s *exitScheduler) ReleaseClaim(ctx context.Context, datasetID, token string) error {
	s.mu.Lock()
	s.releases = append(s.releases, ctx.Err())
	s.mu.Unlock()
	return s.FakeScheduler.ReleaseClaim(ctx, datasetID, token)
}

func (s *exitScheduler) SetError(ctx context.Context, datasetID, token, errMsg string) error {
	s.mu.Lock()
	s.setErrors = append(s.setErrors, errMsg)
	s.mu.Unlock()
	return s.FakeScheduler.SetError(ctx, datasetID, token, errMsg)
}

func (s *exitScheduler) TouchClaim(ctx context.Context, datasetID, token string, ttl time.Duration) (bool, error) {
	if s.touch != nil {
		return s.touch(ctx)
	}
	return s.FakeScheduler.TouchClaim(ctx, datasetID, token, ttl)
}

func (s *exitScheduler) Ack(ctx context.Context, datasetID, token string, batch []BacklogEntry) (int, error) {
	if s.ack != nil {
		return 0, s.ack(ctx)
	}
	return s.FakeScheduler.Ack(ctx, datasetID, token, batch)
}

func (s *exitScheduler) recorded() (releases []error, setErrors []string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return append([]error(nil), s.releases...), append([]string(nil), s.setErrors...)
}

// row reads the fake row's state, attempts, error and lease.
func (s *exitScheduler) row(t *testing.T, kb string) (state string, attempts int, errMsg string, expires *time.Time) {
	t.Helper()
	s.mu.Lock()
	defer s.mu.Unlock()
	s.FakeScheduler.mu.Lock()
	defer s.FakeScheduler.mu.Unlock()
	r := s.rows[kb]
	if r == nil {
		t.Fatalf("no row for %s", kb)
	}
	return r.state, r.attempts, r.errorMsg, r.expires
}

func (s *exitScheduler) expireLease(kb string) {
	s.FakeScheduler.mu.Lock()
	defer s.FakeScheduler.mu.Unlock()
	past := time.Now().Add(-time.Minute)
	s.rows[kb].expires = &past
}

// exitWriter is the fake writer with hooks on the two retraction writes a
// doc_deleted batch performs.
type exitWriter struct {
	*fakeWriter
	mu         sync.Mutex
	stripCalls int
	strip      func(ctx context.Context) error
	structErr  error
}

func (w *exitWriter) StripMergedSources(ctx context.Context, _, _ string, _ []string) error {
	w.mu.Lock()
	w.stripCalls++
	w.mu.Unlock()
	if w.strip != nil {
		return w.strip(ctx)
	}
	return nil
}

func (w *exitWriter) DeleteStructureForDocs(context.Context, string, string, []string) error {
	return w.structErr
}

func (w *exitWriter) strips() int {
	w.mu.Lock()
	defer w.mu.Unlock()
	return w.stripCalls
}

type exitHarness struct {
	sched    *exitScheduler
	writer   *exitWriter
	consumer *Consumer
	db       *gorm.DB
}

func newExitHarness(t *testing.T, heartbeat time.Duration) *exitHarness {
	t.Helper()
	previousNav := nav.GetNavService()
	nav.SetNavService(&recordingNavService{})
	t.Cleanup(func() { nav.SetNavService(previousNav) })
	db, err := gorm.Open(sqlite.Open("file:"+strings.NewReplacer("/", "_", " ", "_").Replace(t.Name())+"?mode=memory&cache=shared"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.PipelineOperationLog{}, &entity.IngestionTaskLog{}); err != nil {
		t.Fatal(err)
	}
	h := &exitHarness{sched: &exitScheduler{FakeScheduler: NewFakeScheduler()}, writer: &exitWriter{fakeWriter: &fakeWriter{}}, db: db}
	h.consumer = NewConsumer(h.sched,
		WithStorage(&fakeEngine{engineType: "infinity"}, db),
		WithReader(&fakeReader{}),
		WithWriter(h.writer),
		withWikiContributionStore(&memoryWikiContributionStore{items: map[string]wikiDocumentContribution{}}),
		WithHeartbeat(heartbeat),
	)
	return h
}

// publishDelete queues (d1, doc_deleted) for the tree product of kb.
func (h *exitHarness) publishDelete(t *testing.T, kb string) {
	t.Helper()
	if err := h.sched.Publish(t.Context(), "tenant", kb, "d1", string(EventTypeDeleted), []string{"tree"}, []string{kccommon.TaskTypeTree}); err != nil {
		t.Fatal(err)
	}
}

func (h *exitHarness) claim(t *testing.T, kb string) ClaimResult {
	t.Helper()
	cr, ok, err := h.sched.Claim(t.Context(), kb)
	if err != nil || !ok {
		t.Fatalf("fixture: Claim(%s) = %+v ok %v err %v", kb, cr, ok, err)
	}
	return cr
}

// logs counts the dataset logs of kb by operation status.
func (h *exitHarness) logs(t *testing.T, kb string) map[string]int {
	t.Helper()
	var rows []entity.PipelineOperationLog
	if err := h.db.Where("kb_id = ?", kb).Find(&rows).Error; err != nil {
		t.Fatal(err)
	}
	out := map[string]int{}
	for _, r := range rows {
		out[r.OperationStatus]++
	}
	return out
}

// runShutdown claims kb, runs processClaim until the batch is inside its
// first retraction write, runs beforeCancel when set, cancels the consumer
// context and waits for processClaim to return.
func (h *exitHarness) runShutdown(t *testing.T, kb string, entered chan struct{}, beforeCancel func()) {
	t.Helper()
	cr := h.claim(t, kb)
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()
	finished := make(chan struct{})
	go func() {
		defer close(finished)
		h.consumer.processClaim(ctx, cr)
	}()
	select {
	case <-entered:
	case <-time.After(10 * time.Second):
		t.Fatal("fixture: the batch never reached its first write")
	}
	if beforeCancel != nil {
		beforeCancel()
	}
	cancel()
	select {
	case <-finished:
	case <-time.After(10 * time.Second):
		t.Fatal("processClaim did not return after the cancel")
	}
}

// blockUntilCancelled makes the strip write wait for the context and return
// its error: a batch that fails at the moment of the shutdown.
func blockUntilCancelled(entered chan struct{}) func(ctx context.Context) error {
	return func(ctx context.Context) error {
		entered <- struct{}{}
		<-ctx.Done()
		return ctx.Err()
	}
}

// T15: a batch that always fails is claimed exactly maxClaimAttempts times;
// the dataset then goes failed and is never claimed again.
func TestRC649T15FailingBatchIsBounded(t *testing.T) {
	h := newExitHarness(t, time.Hour)
	h.writer.structErr = errors.New("structure cleanup down")
	const kb = "kb-t15"
	h.publishDelete(t, kb)
	tokens := map[string]bool{}
	for i := 0; i < 3*maxClaimAttempts; i++ {
		cr, ok, err := h.sched.Claim(t.Context(), kb)
		if err != nil {
			t.Fatal(err)
		}
		if !ok {
			break
		}
		tokens[cr.Token] = true
		h.consumer.processClaim(t.Context(), cr)
		h.sched.expireLease(kb)
	}
	state, _, msg, _ := h.sched.row(t, kb)
	if len(tokens) != maxClaimAttempts || h.writer.strips() != maxClaimAttempts {
		t.Errorf("claims %d, StripMergedSources calls %d; want %d each", len(tokens), h.writer.strips(), maxClaimAttempts)
	}
	var fails []entity.PipelineOperationLog
	if err := h.db.Where("kb_id = ? AND operation_status = ?", kb, "FAIL").Find(&fails).Error; err != nil {
		t.Fatal(err)
	}
	perType := map[string]int{}
	for _, f := range fails {
		perType[f.TaskType]++
	}
	if len(perType) != 1 || perType[kccommon.TaskTypeTree] != maxClaimAttempts {
		t.Errorf("FAIL logs per task type %v, want %s: %d", perType, kccommon.TaskTypeTree, maxClaimAttempts)
	}
	if state != DatasetStateFailed || !strings.Contains(msg, "structure cleanup down") {
		t.Errorf("state %q, error_msg %q; want failed with the batch error", state, msg)
	}
	if _, ok, err := h.sched.Claim(t.Context(), kb); err != nil || ok {
		t.Errorf("Claim after the terminal transition ok %v err %v, want not acquired", ok, err)
	}
}

// T16: three graceful shutdowns mid-batch each give the attempt back on a
// context that is not cancelled, and end the lease at once.
func TestRC649T16ShutdownGivesTheAttemptBack(t *testing.T) {
	h := newExitHarness(t, time.Hour)
	entered := make(chan struct{}, 1)
	h.writer.strip = blockUntilCancelled(entered)
	const kb = "kb-t16"
	h.publishDelete(t, kb)
	for i := 1; i <= maxClaimAttempts; i++ {
		h.runShutdown(t, kb, entered, nil)
		state, attempts, msg, expires := h.sched.row(t, kb)
		releases, setErrors := h.sched.recorded()
		if attempts != 0 || state == DatasetStateFailed || msg != "" || len(setErrors) != 0 {
			t.Errorf("shutdown %d: state %q attempts %d error_msg %q SetError %v; want attempts 0, not failed, no error", i, state, attempts, msg, setErrors)
		}
		if expires == nil || expires.After(time.Now()) {
			t.Errorf("shutdown %d: lease expires %v, want already expired", i, expires)
		}
		if len(releases) != i || releases[i-1] != nil {
			t.Errorf("shutdown %d: ReleaseClaim context errors %v, want %d calls on a live context", i, releases, i)
		}
	}
	if got := h.logs(t, kb); got["FAIL"] != 0 || got["CANCEL"] != maxClaimAttempts {
		t.Errorf("dataset logs %v, want %d CANCEL and no FAIL", got, maxClaimAttempts)
	}
	h.writer.strip = nil
	if _, ok, err := h.sched.Claim(t.Context(), kb); err != nil || !ok {
		t.Errorf("Claim after three shutdowns ok %v err %v, want acquired", ok, err)
	}
}

// T16b: classifyExit over every combination. A cancelled context is the
// shutdown exit in every row; otherwise lost heartbeat, superseded, batch
// error, failed Ack, then Ack, in that order.
func TestRC649T16bClassifyExit(t *testing.T) {
	plain := errors.New("batch failed")
	ackErr := errors.New("ack failed")
	for _, ctxErr := range []error{nil, context.Canceled} {
		for _, hb := range []bool{false, true} {
			for _, batchErr := range []error{nil, plain, fmt.Errorf("wrapped: %w", errClaimSuperseded)} {
				for _, aErr := range []error{nil, ackErr} {
					var want exitKind
					switch {
					case ctxErr != nil:
						want = exitShutdown
					case hb:
						want = exitLostHeartbeat
					case batchErr == plain:
						want = exitBatchError
					case batchErr != nil:
						want = exitSuperseded
					case aErr != nil:
						want = exitAckFailed
					default:
						want = exitAck
					}
					if got := classifyExit(ctxErr, hb, batchErr, aErr); got != want {
						t.Errorf("classifyExit(ctx %v, heartbeat lost %v, batch %v, ack %v) = %d, want %d", ctxErr, hb, batchErr, aErr, got, want)
					}
				}
			}
		}
	}
}

// T16c: the shutdown race through the real select, 200 runs per shape: (a) the
// batch returns its context's error at the cancel; (b) the same, with a
// heartbeat whose TouchClaim fails once the context is cancelled; (c) the
// heartbeat arm has already fired (TouchClaim failed, context alive) and the
// shutdown arrives while processClaim waits for the batch. After every run the
// attempt is back, no error is recorded and no FAIL log is written.
//
// With a parked select the first event wins, so (a) and (b) reach the
// ctx.Done() arm in practice; (c) is the shape that reaches the select through
// another arm with the context cancelled at the decision, deterministically
// up to the 20 ms wait after the heartbeat failed.
func TestRC649T16cShutdownRace(t *testing.T) {
	for _, shape := range []string{"batch error", "failing heartbeat", "heartbeat arm then shutdown"} {
		t.Run(shape, func(t *testing.T) {
			heartbeat := time.Hour
			if shape != "batch error" {
				heartbeat = time.Millisecond
			}
			h := newExitHarness(t, heartbeat)
			var beforeCancel func()
			switch shape {
			case "failing heartbeat":
				h.sched.touch = func(ctx context.Context) (bool, error) {
					if err := ctx.Err(); err != nil {
						return false, err
					}
					return true, nil
				}
			case "heartbeat arm then shutdown":
				touched := make(chan struct{}, 1)
				h.sched.touch = func(context.Context) (bool, error) {
					select {
					case touched <- struct{}{}:
					default:
					}
					return false, errors.New("touch failed")
				}
				beforeCancel = func() {
					select {
					case <-touched:
					case <-time.After(10 * time.Second):
						t.Fatal("fixture: the heartbeat never failed")
					}
					time.Sleep(20 * time.Millisecond)
				}
			}
			entered := make(chan struct{}, 1)
			h.writer.strip = blockUntilCancelled(entered)
			for i := 0; i < 200; i++ {
				kb := fmt.Sprintf("kb-t16c-%d", i)
				h.publishDelete(t, kb)
				h.runShutdown(t, kb, entered, beforeCancel)
				_, attempts, msg, _ := h.sched.row(t, kb)
				if logs := h.logs(t, kb); attempts != 0 || msg != "" || logs["FAIL"] != 0 {
					t.Fatalf("run %d: attempts %d, error_msg %q, logs %v; want 0, empty, no FAIL", i, attempts, msg, logs)
				}
			}
		})
	}
}

// T16d: the consumer's context is cancelled during a successful batch's Ack and
// the Ack fails on it: that is the shutdown exit, not a failed Ack.
func TestRC649T16dCancelDuringAck(t *testing.T) {
	h := newExitHarness(t, time.Hour)
	const kb = "kb-t16d"
	h.publishDelete(t, kb)
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()
	h.sched.ack = func(context.Context) error {
		cancel()
		return errors.New("ack interrupted by the shutdown")
	}
	h.consumer.processClaim(ctx, h.claim(t, kb))
	_, attempts, msg, _ := h.sched.row(t, kb)
	releases, setErrors := h.sched.recorded()
	if len(releases) != 1 || releases[0] != nil || attempts != 0 {
		t.Errorf("ReleaseClaim context errors %v, attempts %d; want one call on a live context and 0", releases, attempts)
	}
	if logs := h.logs(t, kb); len(setErrors) != 0 || msg != "" || logs["FAIL"] != 0 {
		t.Errorf("SetError %v, error_msg %q, logs %v; want none, empty, no FAIL", setErrors, msg, logs)
	}
}

// T17: a TouchClaim that errors with a valid token on every cycle, context
// alive, is a counted exit with no give-back: the dataset ends failed.
func TestRC649T17LostHeartbeatIsCounted(t *testing.T) {
	h := newExitHarness(t, time.Millisecond)
	h.sched.touch = func(context.Context) (bool, error) { return false, errors.New("touch failed") }
	h.writer.strip = func(context.Context) error {
		time.Sleep(40 * time.Millisecond)
		return nil
	}
	const kb = "kb-t17"
	h.publishDelete(t, kb)
	claims := 0
	for i := 0; i < 3*maxClaimAttempts; i++ {
		cr, ok, err := h.sched.Claim(t.Context(), kb)
		if err != nil {
			t.Fatal(err)
		}
		if !ok {
			break
		}
		claims++
		h.consumer.processClaim(t.Context(), cr)
		h.sched.expireLease(kb)
	}
	state, _, _, _ := h.sched.row(t, kb)
	if releases, _ := h.sched.recorded(); claims != maxClaimAttempts || state != DatasetStateFailed || len(releases) != 0 {
		t.Errorf("claims %d, state %q, releases %d; want %d claims, failed, no release", claims, state, len(releases), maxClaimAttempts)
	}
}

// T18: a failed Ack with the context alive records "ack failed" and counts.
func TestRC649T18FailedAckIsRecorded(t *testing.T) {
	h := newExitHarness(t, time.Hour)
	h.sched.ack = func(context.Context) error { return errors.New("database gone") }
	const kb = "kb-t18"
	h.publishDelete(t, kb)
	h.consumer.processClaim(t.Context(), h.claim(t, kb))
	_, attempts, msg, _ := h.sched.row(t, kb)
	if logs := h.logs(t, kb); !strings.HasPrefix(msg, "ack failed: database gone") || attempts != 1 || logs["FAIL"] == 0 {
		t.Errorf("error_msg %q, attempts %d, logs %v; want an ack failed message, 1, a FAIL log", msg, attempts, logs)
	}
	if releases, _ := h.sched.recorded(); len(releases) != 0 {
		t.Errorf("releases %v, want none", releases)
	}
}

// T19: a superseded claim is counted and not released; a claim found under the
// rebuild pause is given back.
func TestRC649T19SupersededCountsPauseGivesBack(t *testing.T) {
	t.Run("superseded", func(t *testing.T) {
		h := newExitHarness(t, time.Hour)
		const kb = "kb-t19s"
		h.publishDelete(t, kb)
		h.writer.strip = func(context.Context) error {
			// A rewrite cancels the claim between the two locked writes.
			return h.sched.CancelInflight(context.Background(), kb, "")
		}
		h.consumer.processClaim(t.Context(), h.claim(t, kb))
		_, attempts, msg, _ := h.sched.row(t, kb)
		releases, setErrors := h.sched.recorded()
		if attempts != 1 || len(releases) != 0 || len(setErrors) != 0 || msg != "" {
			t.Errorf("attempts %d, releases %v, SetError %v, error_msg %q; want 1, none, none, empty", attempts, releases, setErrors, msg)
		}
	})
	t.Run("rebuild pause", func(t *testing.T) {
		h := newExitHarness(t, time.Hour)
		const kb = "kb-t19p"
		h.publishDelete(t, kb)
		cr := h.claim(t, kb)
		h.consumer.mu.Lock()
		h.consumer.rebuildPause[kb] = true
		h.consumer.mu.Unlock()
		h.consumer.processClaim(t.Context(), cr)
		_, attempts, _, expires := h.sched.row(t, kb)
		releases, _ := h.sched.recorded()
		if attempts != 0 || len(releases) != 1 || expires == nil || expires.After(time.Now()) || h.writer.strips() != 0 {
			t.Errorf("attempts %d, releases %v, expires %v, strips %d; want 0, one, expired, no batch", attempts, releases, expires, h.writer.strips())
		}
	})
}

// W13: ReleaseClaim is token-checked, gives one attempt back and ends the
// lease now, on both implementations.
func TestRC649W13ReleaseClaimIsTokenChecked(t *testing.T) {
	for _, o := range orderImpls(t) {
		t.Run(o.name, func(t *testing.T) {
			o.publish(t, "d1", EventTypeDeleted)
			o.claimWithError(t, "")
			cr := o.claim(t)
			r := o.sched.(claimReleaser)
			if err := r.ReleaseClaim(t.Context(), orderKB, "stale-token"); err != nil {
				t.Fatal(err)
			}
			o.wantAttempts(t, "after a stale release", 2)
			if lease := o.lease(t); lease.expires == nil || !lease.expires.After(time.Now()) {
				t.Errorf("a stale release ended the lease: %+v", lease)
			}
			if err := r.ReleaseClaim(t.Context(), orderKB, cr.Token); err != nil {
				t.Fatal(err)
			}
			o.wantAttempts(t, "after the release", 1)
			if next, ok, err := o.sched.Claim(t.Context(), orderKB); err != nil || !ok || next.Token == cr.Token {
				t.Errorf("Claim right after the release = %+v ok %v err %v, want a new claim", next, ok, err)
			}
		})
	}
}

// Lead decision on U3a (terminal message): a dataset that fails again after a
// retry, with no new error recorded, carries exactly one prefix.
func TestRC649TerminalMessageDoesNotStack(t *testing.T) {
	for _, o := range orderImpls(t) {
		t.Run(o.name, func(t *testing.T) {
			o.failDataset(t)
			if !o.retry(t) {
				t.Fatal("fixture: retry did not re-arm")
			}
			for i := 1; i <= maxClaimAttempts; i++ {
				o.claimWithError(t, "")
			}
			if _, ok, err := o.sched.Claim(t.Context(), orderKB); err != nil || ok {
				t.Fatalf("terminal Claim ok %v err %v, want not acquired", ok, err)
			}
			want := fmt.Sprintf("failed after %d attempts: e%d", maxClaimAttempts, maxClaimAttempts)
			if _, msg := o.status(t); msg != want {
				t.Errorf("error_msg %q, want %q", msg, want)
			}
		})
	}
}
