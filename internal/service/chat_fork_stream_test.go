package service

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/forkanswer"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/forkquery/worker"
)

// Slice C pins (w2d_design.md §5.3): the stream loop, persistence, keepalive,
// disconnect and the lab marker, on the scripted fake answerer.

const forkBodyMsg1 = `{"chat_id":"dialog-fork","session_id":"session-1","messages":[{"id":"msg-1","role":"user","content":"hi"}]}`

var forkRows = []route.Knowledgebase{forkRow("kb-fork", "tenant-1", true, "{}")}

const (
	event1 = `{"answer":"<think>step</think>","big":9007199254740993}`
	event2 = `{"answer":"Tom & Jerry — ünïcode","reference":{}}`
	event3 = `{"answer":"done","reference":{"chunks":[{"id":"c1","vision_scope":"page"}],"doc_aggs":[]},"id":"msg-1"}`
	frame1 = "data:{\"code\": 0, \"message\": \"\", \"data\": {\"answer\": \"<think>step</think>\", \"big\": 9007199254740993}}\n\n"
	frame2 = "data:{\"code\": 0, \"message\": \"\", \"data\": {\"answer\": \"Tom & Jerry — ünïcode\", \"reference\": {}}}\n\n"
	frame3 = "data:{\"code\": 0, \"message\": \"\", \"data\": {\"answer\": \"done\", \"reference\": {\"chunks\": [{\"id\": \"c1\", \"vision_scope\": \"page\"}], \"doc_aggs\": []}, \"id\": \"msg-1\"}}\n\n"
)

func persistOf(message, reference string) *forkanswer.Persist {
	return &forkanswer.Persist{Message: json.RawMessage(message), Reference: json.RawMessage(reference)}
}

const (
	persistMessage   = `{"role":"assistant","content":"done","id":"msg-1","big":9007199254740993}`
	persistReference = `{"chunks":[{"id":"c1","vision_scope":"page","n":9007199254740993}],"doc_aggs":[]}`
)

func finalTerminal(persist *forkanswer.Persist) *forkanswer.Terminal {
	return &forkanswer.Terminal{Type: "final", Data: json.RawMessage("null"), Persist: persist, RerankFallback: []route.RerankFallback{}}
}

// run with a guard: a turn that does not return within the bound fails the
// test instead of hanging the package.
func (f *forkFixture) runGuarded(t *testing.T, body string, stream bool) (chan string, error) {
	t.Helper()
	type result struct {
		ch  chan string
		err error
	}
	done := make(chan result, 1)
	go func() {
		ch, err := f.run(t, body, true, stream)
		done <- result{ch, err}
	}()
	select {
	case r := <-done:
		return r.ch, r.err
	case <-time.After(10 * time.Second):
		t.Fatal("the turn did not return within 10 s")
		return nil, nil
	}
}

func (f *forkFixture) assertPersistWritten(t *testing.T) {
	t.Helper()
	if len(f.store.updateCalled) != 2 {
		t.Fatalf("%d session updates, want the question and the persist", len(f.store.updateCalled))
	}
	write := f.store.updateCalled[1]
	message, _ := write.updates["message"].([]byte)
	if !bytes.Contains(message, []byte(`"big":9007199254740993`)) || !bytes.Contains(message, []byte(`"role":"assistant"`)) || !bytes.Contains(message, []byte(`"id":"msg-1"`)) {
		t.Errorf("persist message row %s", message)
	}
	// The turn's reference is stored on its assistant message (rc3).
	if !bytes.Contains(message, []byte(`"vision_scope":"page"`)) || !bytes.Contains(message, []byte(`"n":9007199254740993`)) || bytes.Contains(message, []byte("rerank_fallback")) {
		t.Errorf("persist reference %s", message)
	}
	messages := parseMessages(f.store.sessions["session-1"].Message)
	if len(messages) != 3 || stringValue(messages[2]["role"]) != "assistant" || stringValue(messages[1]["id"]) != "msg-1" {
		t.Errorf("stored messages after the turn: %s", f.store.sessions["session-1"].Message)
	}
}

func (f *forkFixture) assertNoPersist(t *testing.T) {
	t.Helper()
	if len(f.store.updateCalled) != 1 {
		t.Errorf("%d session updates, want only the question", len(f.store.updateCalled))
	}
}

// C-P1, C-P2, C-P13: every event is forwarded as the worker wrote it, inside
// the envelope assembled by concatenation (digits, <think>, & and raw
// non-ASCII intact), then the end frame; one write holds persist.message
// (its id the question's) and persist.reference; legacy and retire change
// nothing.
func TestForkStreamRelaysEventsAndSavesPersist(t *testing.T) {
	for name, c := range map[string]struct {
		body   string
		retire bool
	}{
		"plain":  {forkBodyMsg1, false},
		"legacy": {strings.Replace(forkBodyMsg1, `"session_id"`, `"legacy":true,"session_id"`, 1), false},
		"retire": {forkBodyMsg1, true},
	} {
		t.Run(name, func(t *testing.T) {
			f := newForkFixture(t, forkDialog(), forkRows, true)
			f.ans.script = []forkStep{{event: event1}, {event: event2}, {event: event3}}
			terminal := finalTerminal(persistOf(persistMessage, persistReference))
			terminal.Retire = c.retire
			f.ans.terminal = terminal
			streamChan, err := f.runGuarded(t, c.body, true)
			if err != nil {
				t.Fatal(err)
			}
			frames := drain(streamChan)
			want := []string{frame1, frame2, frame3, forkEndFrame}
			if strings.Join(frames, "|") != strings.Join(want, "|") {
				t.Fatalf("frames\n got %q\nwant %q", frames, want)
			}
			f.assertPersistWritten(t)
			if len(f.reg.released) != 1 {
				t.Errorf("released %v", f.reg.released)
			}
		})
	}
}

// C-P3: a non-stream final answers the route's envelope with the worker's
// data bytes (spaced, never re-marshalled) and writes persist.
func TestForkNonStreamFinal(t *testing.T) {
	f := newForkFixture(t, forkDialog(), forkRows, true)
	terminal := finalTerminal(persistOf(persistMessage, persistReference))
	terminal.Data = json.RawMessage(`{"answer":"<think>t</think> ü & 9007199254740993","reference":{"chunks":[]},"id":"msg-1"}`)
	f.ans.terminal = terminal
	_, err := f.runGuarded(t, forkBodyMsg1, false)
	var success *forkanswer.RouteSuccess
	if !errors.As(err, &success) {
		t.Fatalf("error %v, want RouteSuccess", err)
	}
	want := `{"code": 0, "message": "success", "data": {"answer": "<think>t</think> ü & 9007199254740993", "reference": {"chunks": []}, "id": "msg-1"}}`
	if string(success.Body) != want {
		t.Errorf("body\n got %s\nwant %s", success.Body, want)
	}
	f.assertPersistWritten(t)
}

// C-P4, C-P5: a generate-phase error in stream mode writes persist when
// present (nothing when null), then the frame's 500 payload, then the end frame.
func TestForkStreamErrorGenerate(t *testing.T) {
	errorData := `{"code":500,"message":"boom","data":{"answer":"**ERROR**: boom","reference":[]}}`
	for name, persist := range map[string]*forkanswer.Persist{"persist": persistOf(persistMessage, persistReference), "null": nil} {
		t.Run(name, func(t *testing.T) {
			f := newForkFixture(t, forkDialog(), forkRows, true)
			f.ans.script = []forkStep{{event: event1}, {event: event2}}
			f.ans.terminal = &forkanswer.Terminal{Type: "error", Phase: "generate", Data: json.RawMessage(errorData), Persist: persist,
				RerankFallback: []route.RerankFallback{}}
			streamChan, err := f.runGuarded(t, forkBodyMsg1, true)
			if err != nil {
				t.Fatal(err)
			}
			frames := drain(streamChan)
			want := []string{frame1, frame2, "data:{\"code\": 500, \"message\": \"boom\", \"data\": {\"answer\": \"**ERROR**: boom\", \"reference\": []}}\n\n", forkEndFrame}
			if strings.Join(frames, "|") != strings.Join(want, "|") {
				t.Fatalf("frames\n got %q\nwant %q", frames, want)
			}
			if persist != nil {
				f.assertPersistWritten(t)
			} else {
				f.assertNoPersist(t)
			}
		})
	}
}

// C-P6: a non-stream generate-phase error answers the frame's body verbatim
// with its HTTP status (null → 200); nothing is written.
func TestForkNonStreamError(t *testing.T) {
	status401 := 401
	status200 := 200
	for name, c := range map[string]struct {
		body   string
		status *int
		want   int
	}{
		"generic":         {`{"code":100,"message":"RuntimeError('x')","data":null}`, &status200, 200},
		"401":             {`{"code":401,"message":"Unauthorized","data":null}`, &status401, 401},
		"index_not_found": {`{"code":100,"message":"No chunk found, please upload file and parse it.","data":null}`, &status200, 200},
		"not_found":       {`{"code":102,"message":"No chunk found! Check the chunk status please!"}`, nil, 200},
	} {
		t.Run(name, func(t *testing.T) {
			f := newForkFixture(t, forkDialog(), forkRows, true)
			f.ans.terminal = &forkanswer.Terminal{Type: "error", Phase: "generate", Data: json.RawMessage(c.body), HTTPStatus: c.status,
				RerankFallback: []route.RerankFallback{}}
			_, err := f.runGuarded(t, forkBodyMsg1, false)
			var routeErr *forkanswer.RouteError
			if !errors.As(err, &routeErr) || routeErr.Status != c.want || string(routeErr.Body) != c.body {
				t.Fatalf("error %v (%+v), want status %d body %s", err, routeErr, c.want, c.body)
			}
			f.assertNoPersist(t)
		})
	}
}

// C-P7: a setup-phase error is the fork's plain body: one data: frame and no
// end frame in stream mode, the body with its status in non-stream; no write.
func TestForkSetupError(t *testing.T) {
	status401 := 401
	status200 := 200
	body := `{"code":102,"message":"Chat not found!"}`
	f := newForkFixture(t, forkDialog(), forkRows, true)
	f.ans.terminal = &forkanswer.Terminal{Type: "error", Phase: "setup", Data: json.RawMessage(body), HTTPStatus: &status200,
		Persist: persistOf(persistMessage, persistReference), RerankFallback: []route.RerankFallback{}}
	streamChan, err := f.runGuarded(t, forkBodyMsg1, true)
	if err != nil {
		t.Fatal(err)
	}
	if frames := drain(streamChan); len(frames) != 1 || frames[0] != "data:{\"code\": 102, \"message\": \"Chat not found!\"}\n\n" {
		t.Errorf("stream frames %q", frames)
	}
	f.assertNoPersist(t)

	f = newForkFixture(t, forkDialog(), forkRows, true)
	f.ans.terminal = &forkanswer.Terminal{Type: "error", Phase: "setup", Data: json.RawMessage(`{"code":401,"message":"Unauthorized","data":null}`),
		HTTPStatus: &status401, RerankFallback: []route.RerankFallback{}}
	_, err = f.runGuarded(t, forkBodyMsg1, false)
	var routeErr *forkanswer.RouteError
	if !errors.As(err, &routeErr) || routeErr.Status != 401 || !strings.Contains(string(routeErr.Body), "Unauthorized") {
		t.Errorf("non-stream setup error %v %+v", err, routeErr)
	}
	f.assertNoPersist(t)
}

func assertFailure(t *testing.T, f *forkFixture, err error, streamChan chan string, stream bool, code string, afterEvents int) {
	t.Helper()
	var lab *forkanswer.LabError
	if !errors.As(err, &lab) || lab.Refusal || lab.Code != code {
		t.Fatalf("error %v, want lab failure %s", err, code)
	}
	if lab.Sent != stream {
		t.Errorf("Sent %v in %s mode", lab.Sent, modeName(stream))
	}
	var coded *common.CodedError
	if !errors.As(err, &coded) || coded.Code != common.CodeDataError || !strings.HasPrefix(coded.Message, "lab failure "+code+": ") {
		t.Errorf("coded form %#v", coded)
	}
	if stream {
		frames := drain(streamChan)
		if len(frames) != afterEvents+1 || frames[len(frames)-1] != codedSSEFrame(lab.Coded()) {
			t.Errorf("frames %q, want %d events then the coded frame", frames, afterEvents)
		}
	}
	f.assertNoPersist(t)
	if len(f.reg.released) != 1 {
		t.Errorf("released %v", f.reg.released)
	}
}

// C-P8: refused, boundary, a non-empty ledger beside a final, and a persist
// that is not an assistant message: the lab failure by name through the
// context-aware send, Sent set, no write, no end frame, the delegation released.
func TestForkNamedFailures(t *testing.T) {
	for name, c := range map[string]struct {
		terminal *forkanswer.Terminal
		ledger   []string
		code     string
	}{
		"refused":                          {&forkanswer.Terminal{Type: "refused"}, nil, forkanswer.FailGateway},
		"boundary":                         {&forkanswer.Terminal{Type: "boundary", Code: "schema_divergent", Detail: "dialog.foo"}, nil, forkanswer.FailBoundary},
		"ledger":                           {finalTerminal(persistOf(persistMessage, persistReference)), []string{"doc_scope"}, forkanswer.FailGateway},
		"persist not an assistant message": {finalTerminal(persistOf(`{"role":"user","content":"x"}`, persistReference)), nil, forkanswer.FailResult},
		"persist not an object":            {finalTerminal(persistOf(`[1]`, persistReference)), nil, forkanswer.FailResult},
	} {
		for _, stream := range []bool{true, false} {
			t.Run(name+" "+modeName(stream), func(t *testing.T) {
				f := newForkFixture(t, forkDialog(), forkRows, true)
				f.ans.script = []forkStep{{event: event1}}
				f.ans.terminal = c.terminal
				f.reg.refused = c.ledger
				streamChan, err := f.runGuarded(t, forkBodyMsg1, stream)
				assertFailure(t, f, err, streamChan, stream, c.code, 1)
			})
		}
	}
}

// C-P9: every pool error is its own failure code; nothing is written.
func TestForkPoolErrors(t *testing.T) {
	for _, c := range []struct {
		err  error
		code string
	}{
		{worker.ErrBusy, forkanswer.FailBusy}, {worker.ErrNotStarted, forkanswer.FailStart}, {worker.ErrDeadline, forkanswer.FailDeadline},
		{worker.ErrQueueTimeout, forkanswer.FailDeadline},
		{worker.ErrMemory, forkanswer.FailMemory}, {worker.ErrProtocol, forkanswer.FailResult}, {worker.ErrCrashed, forkanswer.FailWorker},
		{forkanswer.ErrMalformedFrame, forkanswer.FailResult},
	} {
		for _, stream := range []bool{true, false} {
			t.Run(c.code+" "+modeName(stream), func(t *testing.T) {
				f := newForkFixture(t, forkDialog(), forkRows, true)
				f.ans.err = c.err
				streamChan, err := f.runGuarded(t, forkBodyMsg1, stream)
				assertFailure(t, f, err, streamChan, stream, c.code, 0)
			})
		}
	}
}

// C-P10: a client gone after the first event: the next send fails, onEvent
// returns the error the pool kills on, nothing is sent after the cancel,
// nothing is written, the delegation is released.
func TestForkDisconnectWritesNothing(t *testing.T) {
	f := newForkFixture(t, forkDialog(), forkRows, true)
	ctx, cancel := context.WithCancel(t.Context())
	f.ctx = ctx
	f.ans.script = []forkStep{{event: event1, hook: cancel}, {event: event2}, {event: event3}}
	f.ans.terminal = finalTerminal(persistOf(persistMessage, persistReference))
	streamChan, err := f.runGuarded(t, forkBodyMsg1, true)
	var lab *forkanswer.LabError
	if !errors.As(err, &lab) || lab.Code != forkanswer.FailDisconnect || !lab.Sent {
		t.Fatalf("error %v, want the disconnect failure with Sent", err)
	}
	if frames := drain(streamChan); len(frames) != 1 || frames[0] != frame1 {
		t.Errorf("frames after the cancel: %q", frames)
	}
	if len(f.ans.eventErrs) != 2 || f.ans.eventErrs[0] != nil || f.ans.eventErrs[1] == nil {
		t.Errorf("onEvent returns %v, want nil then the kill", f.ans.eventErrs)
	}
	f.assertNoPersist(t)
	if len(f.reg.released) != 1 {
		t.Errorf("released %v", f.reg.released)
	}
}

// fakeForkTimer is the keepalive's clock under the test's control: a tick
// is the test writing to c; Reset only counts.
type fakeForkTimer struct {
	c      chan time.Time
	resets atomic.Int32
}

func (t *fakeForkTimer) C() <-chan time.Time { return t.c }
func (t *fakeForkTimer) Reset(time.Duration) { t.resets.Add(1) }
func (t *fakeForkTimer) Stop()               {}

// idleClock is a silence clock that is never armed (a turn without a bound).
func idleClock() *forkSilence { return &forkSilence{now: time.Now} }

// C-P11: keepalive comments go out on every tick of the silence clock during
// the lease wait and the silences, the clock is reset by every event, and no
// keepalive follows the end frame — on an injected clock, so the pin does not
// depend on timing.
func TestForkKeepalive(t *testing.T) {
	timer := &fakeForkTimer{c: make(chan time.Time)}
	f := newForkFixture(t, forkDialog(), forkRows, true)
	f.svc.forkTimer = func(time.Duration) forkTimer { return timer }
	f.streamChan = make(chan string, 64)
	tick := func(n int) {
		for i := 0; i < n; i++ {
			before := len(f.streamChan)
			select {
			case timer.c <- time.Now():
			case <-time.After(2 * time.Second):
				t.Errorf("no keepalive goroutine took the tick")
				return
			}
			deadline := time.Now().Add(2 * time.Second)
			for len(f.streamChan) == before && time.Now().Before(deadline) {
				time.Sleep(time.Millisecond)
			}
		}
	}
	f.ans.leaseHook = func() { tick(2) }
	script := []forkStep{{event: event1}}
	for i := 0; i < 10; i++ {
		script = append(script, forkStep{event: event2})
	}
	script[len(script)-1].hook = func() { tick(2) }
	f.ans.script = append(script, forkStep{event: event3})
	f.ans.terminal = finalTerminal(nil)
	streamChan, err := f.runGuarded(t, forkBodyMsg1, true)
	if err != nil {
		t.Fatal(err)
	}
	frames := drain(streamChan)
	want := []string{forkKeepaliveFrame, forkKeepaliveFrame, frame1}
	for i := 0; i < 10; i++ {
		want = append(want, frame2)
	}
	want = append(want, forkKeepaliveFrame, forkKeepaliveFrame, frame3, forkEndFrame)
	if strings.Join(frames, "|") != strings.Join(want, "|") {
		t.Fatalf("frames\n got %q\nwant %q", frames, want)
	}
	// The four ticks reset the clock; the events' non-blocking signals
	// coalesce in the buffered(1) reset channel, but the ticks after the
	// train prove the goroutine looped and took at least one of them.
	if resets := timer.resets.Load(); resets < 4+1 {
		t.Errorf("%d clock resets, want the ticks' and at least one event's", resets)
	}
}

// C-P11b (direct) and review r1 #1(b): stop ends a send in flight through
// the keepalive's own context and returns only after the goroutine has left;
// a send that ignores the context keeps stop waiting (the join).
func TestForkKeepaliveStopJoins(t *testing.T) {
	t.Run("send in flight ends on stop", func(t *testing.T) {
		timer := &fakeForkTimer{c: make(chan time.Time)}
		sending := make(chan struct{}, 1)
		var returned atomic.Bool
		send := func(ctx context.Context, _ string) bool {
			sending <- struct{}{}
			<-ctx.Done()
			returned.Store(true)
			return false
		}
		k := startForkKeepalive(t.Context(), time.Hour, send, func(time.Duration) forkTimer { return timer }, idleClock())
		timer.c <- time.Now()
		<-sending
		stopped := make(chan struct{})
		go func() { k.stop(); k.stop(); close(stopped) }()
		select {
		case <-stopped:
		case <-time.After(time.Second):
			t.Fatal("stop did not end the send in flight")
		}
		if !returned.Load() {
			t.Error("stop returned before the goroutine left its send")
		}
	})
	t.Run("stop joins", func(t *testing.T) {
		timer := &fakeForkTimer{c: make(chan time.Time)}
		release := make(chan struct{})
		sending := make(chan struct{}, 1)
		send := func(context.Context, string) bool {
			sending <- struct{}{}
			<-release
			return true
		}
		k := startForkKeepalive(t.Context(), time.Hour, send, func(time.Duration) forkTimer { return timer }, idleClock())
		timer.c <- time.Now()
		<-sending
		stopped := make(chan struct{})
		go func() { k.stop(); close(stopped) }()
		select {
		case <-stopped:
			t.Fatal("stop returned while the goroutine was still sending")
		case <-time.After(50 * time.Millisecond):
		}
		close(release)
		select {
		case <-stopped:
		case <-time.After(time.Second):
			t.Fatal("stop did not return after the send ended")
		}
	})
}

// C-P11c: a keepalive stuck in a send on a full channel with a cancelled
// request context never blocks onEvent's reset; the goroutine leaves on stop.
func TestForkKeepaliveResetNeverBlocks(t *testing.T) {
	ctx, cancel := context.WithCancel(t.Context())
	full := make(chan string, 1)
	full <- "fill"
	blocked := make(chan struct{}, 1)
	send := func(bound context.Context, data string) bool {
		blocked <- struct{}{}
		select {
		case full <- data:
			return true
		case <-ctx.Done():
			return false
		case <-bound.Done():
			return false
		}
	}
	timer := &fakeForkTimer{c: make(chan time.Time)}
	k := startForkKeepalive(t.Context(), time.Hour, send, func(time.Duration) forkTimer { return timer }, idleClock())
	timer.c <- time.Now()
	<-blocked // the goroutine is in the blocked send
	done := make(chan struct{})
	go func() {
		for i := 0; i < 100; i++ {
			k.signal()
		}
		close(done)
	}()
	select {
	case <-done:
	case <-time.After(time.Second):
		t.Fatal("signal blocked")
	}
	cancel()
	stopped := make(chan struct{})
	go func() { k.stop(); k.stop(); close(stopped) }()
	select {
	case <-stopped:
	case <-time.After(time.Second):
		t.Fatal("stop did not join the goroutine")
	}
}

// Review r1 #1(a): a connected client that stops reading (full channel, live
// request context) cannot hold the turn: the event send ends at the stream
// deadline, the turn fails worker_deadline, the coded frame's send ends at
// the delegation deadline, the delegation is released and the next turn runs.
func TestForkTurnDeadlineEndsBlockedSends(t *testing.T) {
	f := newForkFixture(t, forkDialog(), forkRows, true)
	f.svc.forkAnswer.Timeout = 50 * time.Millisecond
	f.svc.forkAnswer.WriteMargin = 50 * time.Millisecond
	f.chanCap = 1
	f.ans.script = []forkStep{{event: event1}, {event: event2}, {event: event3}}
	f.ans.terminal = finalTerminal(persistOf(persistMessage, persistReference))
	streamChan, err := f.runGuarded(t, forkBodyMsg1, true)
	var lab *forkanswer.LabError
	if !errors.As(err, &lab) || lab.Code != forkanswer.FailDeadline || !lab.Sent {
		t.Fatalf("error %v, want worker_deadline with Sent", err)
	}
	if frames := drain(streamChan); len(frames) != 1 || frames[0] != frame1 {
		t.Errorf("frames %q, want only the filling event", frames)
	}
	if len(f.ans.eventErrs) != 2 || f.ans.eventErrs[1] == nil {
		t.Errorf("onEvent returns %v, want the second send to fail", f.ans.eventErrs)
	}
	f.assertNoPersist(t)
	if len(f.reg.released) != 1 {
		t.Fatalf("released %v", f.reg.released)
	}
	// The next turn runs on the same service.
	f.chanCap = 32
	f.ans.script = nil
	f.ans.terminal = finalTerminal(nil)
	f.svc.forkAnswer.Timeout = 900 * time.Second
	f.svc.forkAnswer.WriteMargin = 0
	streamChan, err = f.runGuarded(t, forkBodyMsg1, true)
	if err != nil {
		t.Fatal(err)
	}
	if frames := drain(streamChan); len(frames) != 1 || frames[0] != forkEndFrame || len(f.ans.frames) != 2 {
		t.Errorf("second turn: frames %q, %d answer frames", frames, len(f.ans.frames))
	}
}

// Review r2 #1: a recorded gateway refusal outranks the way the stream ended:
// with a send blocked past the stream deadline the turn ends gateway_refusal.
func TestForkRefusalOutranksTheDeadline(t *testing.T) {
	f := newForkFixture(t, forkDialog(), forkRows, true)
	f.svc.forkAnswer.Timeout = 50 * time.Millisecond
	f.svc.forkAnswer.WriteMargin = 50 * time.Millisecond
	f.chanCap = 1
	f.reg.refused = []string{"doc_scope"}
	f.ans.script = []forkStep{{event: event1}, {event: event2}}
	f.ans.terminal = finalTerminal(persistOf(persistMessage, persistReference))
	streamChan, err := f.runGuarded(t, forkBodyMsg1, true)
	var lab *forkanswer.LabError
	if !errors.As(err, &lab) || lab.Code != forkanswer.FailGateway || !lab.Sent {
		t.Fatalf("error %v, want gateway_refusal", err)
	}
	if frames := drain(streamChan); len(frames) != 1 || frames[0] != frame1 {
		t.Errorf("frames %q", frames)
	}
	f.assertNoPersist(t)
}

// Review r2 #2: a final that arrives with a nil error just as the stream
// deadline passes is an answer, not a deadline failure: every event before
// it reached the channel, so it is saved and the end frame goes out (within
// the write margin).
func TestForkFinalAtTheDeadlineIsServed(t *testing.T) {
	f := newForkFixture(t, forkDialog(), forkRows, true)
	f.svc.forkAnswer.Timeout = 5 * time.Millisecond
	f.svc.forkAnswer.WriteMargin = 10 * time.Second
	f.ans.script = []forkStep{{event: event1, hook: func() { time.Sleep(30 * time.Millisecond) }}}
	f.ans.terminal = finalTerminal(persistOf(persistMessage, persistReference))
	streamChan, err := f.runGuarded(t, forkBodyMsg1, true)
	if err != nil {
		t.Fatalf("error %v, want the final served", err)
	}
	if frames := drain(streamChan); len(frames) != 2 || frames[0] != frame1 || frames[1] != forkEndFrame {
		t.Errorf("frames %q", frames)
	}
	f.assertPersistWritten(t)
}

// Review r1 #3: a failed persist write ends the turn worker_result (the fork's
// finally save would raise), never a served end frame or RouteSuccess.
func TestForkFailedSaveFailsTheTurn(t *testing.T) {
	for _, stream := range []bool{true, false} {
		f := newForkFixture(t, forkDialog(), forkRows, true)
		f.store.failUpdate = 2
		f.ans.script = []forkStep{{event: event1}}
		f.ans.terminal = finalTerminal(persistOf(persistMessage, persistReference))
		streamChan, err := f.runGuarded(t, forkBodyMsg1, stream)
		assertFailure(t, f, err, streamChan, stream, forkanswer.FailResult, 1)
	}
}

// C-P12: a non-empty rerank_fallback marks the stream end frame and the
// non-stream envelope, and is never stored.
func TestForkRerankFallbackMarker(t *testing.T) {
	fallback := []route.RerankFallback{{Kind: "multimodal", Error: "egress down"}}
	f := newForkFixture(t, forkDialog(), forkRows, true)
	terminal := finalTerminal(persistOf(persistMessage, persistReference))
	terminal.RerankFallback = fallback
	f.ans.terminal = terminal
	f.ans.script = []forkStep{{event: event3}}
	streamChan, err := f.runGuarded(t, forkBodyMsg1, true)
	if err != nil {
		t.Fatal(err)
	}
	if frames := drain(streamChan); len(frames) != 2 || frames[1] != forkEndFrameRerankFallback {
		t.Errorf("frames %q", frames)
	}
	f.assertPersistWritten(t)

	// Review r1 #2: the generate-phase error's end frame carries it too.
	f = newForkFixture(t, forkDialog(), forkRows, true)
	f.ans.terminal = &forkanswer.Terminal{Type: "error", Phase: "generate", Data: json.RawMessage(`{"code":500,"message":"x","data":{"answer":"**ERROR**: x","reference":[]}}`),
		Persist: persistOf(persistMessage, persistReference), RerankFallback: fallback}
	streamChan, err = f.runGuarded(t, forkBodyMsg1, true)
	if err != nil {
		t.Fatal(err)
	}
	if frames := drain(streamChan); len(frames) != 2 || frames[1] != forkEndFrameRerankFallback {
		t.Errorf("error end frame: %q", frames)
	}

	f = newForkFixture(t, forkDialog(), forkRows, true)
	terminal = finalTerminal(persistOf(persistMessage, persistReference))
	terminal.Data = json.RawMessage(`{"answer":"a"}`)
	terminal.RerankFallback = fallback
	f.ans.terminal = terminal
	_, err = f.runGuarded(t, forkBodyMsg1, false)
	var success *forkanswer.RouteSuccess
	if !errors.As(err, &success) || string(success.Body) != `{"code": 0, "message": "success", "data": {"answer": "a"}, "rerank_fallback": true}` {
		t.Errorf("non-stream body %v %s", err, success)
	}
	f.assertPersistWritten(t)
}

// C-P15: a full, undrained channel with a cancelled context: no send blocks
// the turn (event, failure frame, end frame), nothing is written, the
// delegation is released.
func TestForkCancelledSendsNeverBlock(t *testing.T) {
	for name, c := range map[string]struct {
		script   []forkStep
		terminal *forkanswer.Terminal
		err      error
	}{
		"event":      {[]forkStep{{event: event1}, {event: event2}}, finalTerminal(nil), nil},
		"refused":    {[]forkStep{{event: event1}}, &forkanswer.Terminal{Type: "refused"}, nil},
		"pool error": {[]forkStep{{event: event1}}, nil, worker.ErrCrashed},
		"end frame":  {[]forkStep{{event: event1}}, finalTerminal(persistOf(persistMessage, persistReference)), nil},
	} {
		t.Run(name, func(t *testing.T) {
			f := newForkFixture(t, forkDialog(), forkRows, true)
			f.chanCap = 1
			ctx, cancel := context.WithCancel(t.Context())
			f.ctx = ctx
			// The first event fills the channel; the client is then gone.
			c.script[0].hook = cancel
			f.ans.script = c.script
			f.ans.terminal = c.terminal
			f.ans.err = c.err
			streamChan, err := f.runGuarded(t, forkBodyMsg1, true)
			var lab *forkanswer.LabError
			if !errors.As(err, &lab) || !lab.Sent || lab.Code != forkanswer.FailDisconnect {
				t.Fatalf("error %v", err)
			}
			if frames := drain(streamChan); len(frames) != 1 || frames[0] != frame1 {
				t.Errorf("frames %q, want only the filling event", frames)
			}
			f.assertNoPersist(t)
			if len(f.reg.released) != 1 {
				t.Errorf("released %v", f.reg.released)
			}
		})
	}
}

// C-P15b (review r2 N2): a post-stream failure travels back through
// ChatCompletions' fail without a second or a bare send: with a full
// channel and a gone client the call returns at once and the channel holds
// exactly the two event frames.
func TestForkPostStreamFailureIsNotResent(t *testing.T) {
	f := newForkFixture(t, forkDialog(), forkRows, true)
	f.chanCap = 2
	ctx, cancel := context.WithCancel(t.Context())
	f.ctx = ctx
	f.ans.script = []forkStep{{event: event1}, {event: event2, hook: cancel}}
	f.ans.terminal = &forkanswer.Terminal{Type: "refused"}
	streamChan, err := f.runGuarded(t, forkBodyMsg1, true)
	var lab *forkanswer.LabError
	if !errors.As(err, &lab) || !lab.Sent {
		t.Fatalf("error %v, want a sent LabError", err)
	}
	if frames := drain(streamChan); len(frames) != 2 || frames[0] != frame1 || frames[1] != frame2 {
		t.Errorf("frames %q, want exactly the two events", frames)
	}
	if len(f.reg.released) != 1 {
		t.Errorf("released %v", f.reg.released)
	}
	// With the client still there, the failure frame goes out once.
	f = newForkFixture(t, forkDialog(), forkRows, true)
	f.ans.script = []forkStep{{event: event1}}
	f.ans.terminal = &forkanswer.Terminal{Type: "refused"}
	streamChan, err = f.runGuarded(t, forkBodyMsg1, true)
	errors.As(err, &lab)
	if frames := drain(streamChan); len(frames) != 2 || frames[1] != codedSSEFrame(lab.Coded()) {
		t.Errorf("frames %q, want the event then one coded frame", frames)
	}
}

// The turn's persist write goes through the one upstream writer: the fake
// store applies history_update as the DAO does, appending the assistant
// message and its reference to the stored row.
func TestForkPersistAppendsToTheStoredRow(t *testing.T) {
	f := newForkFixture(t, forkDialog(), forkRows, true)
	f.ans.terminal = finalTerminal(persistOf(persistMessage, persistReference))
	if _, err := f.runGuarded(t, forkBodyMsg1, false); err == nil {
		t.Fatal("no RouteSuccess")
	}
	session := f.store.sessions["session-1"]
	messages := parseMessages(session.Message)
	answer := messages[len(messages)-1]
	reference, _ := answer["reference"].(map[string]interface{})
	chunks, _ := reference["chunks"].([]interface{})
	if stringValue(answer["role"]) != "assistant" || len(chunks) != 1 {
		t.Errorf("stored answer %s; want the assistant message carrying the turn's reference", session.Message)
	}
}
