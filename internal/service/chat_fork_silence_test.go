package service

import (
	"context"
	"encoding/json"
	"errors"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"ragflow/internal/forkanswer"
	"ragflow/internal/forkquery/route"
)

// inv-199a pins (inv199a_design.md shape table): the fork's per-unit silence
// bound on stream turns, the outer cap, the drain bound and the cause
// dispatch, on the scripted fake answerer with an injected clock, keepalive
// timer and timers.

// forkClock is the turn's clock under the test's control (the relay's and the
// keepalive's goroutines read it).
type forkClock struct{ ns atomic.Int64 }

func (c *forkClock) now() time.Time { return time.Unix(0, c.ns.Load()).UTC() }

func (c *forkClock) advance(d time.Duration) { c.ns.Add(int64(d)) }

// fakeAfter is one scheduled outer cap or drain bound: fire runs it unless
// stopped.
type fakeAfter struct {
	d       time.Duration
	f       func()
	stopped atomic.Bool
	fired   atomic.Bool
}

func (a *fakeAfter) Stop() bool {
	if a.fired.Load() {
		return false
	}
	a.stopped.Store(true)
	return true
}

func (a *fakeAfter) fire() {
	if !a.stopped.Load() && a.fired.CompareAndSwap(false, true) {
		a.f()
	}
}

// silenceRig is a fork fixture with the clock, the keepalive timer and the
// timers injected.
type silenceRig struct {
	*forkFixture
	clock  *forkClock
	timer  *fakeForkTimer
	afters []*fakeAfter
}

func newSilenceRig(t *testing.T) *silenceRig {
	t.Helper()
	r := &silenceRig{forkFixture: newForkFixture(t, forkDialog(), forkRows, true), clock: &forkClock{},
		timer: &fakeForkTimer{c: make(chan time.Time)}}
	r.clock.ns.Store(forkNow.UnixNano())
	r.svc.forkAnswer.Now = r.clock.now
	r.svc.forkTimer = func(time.Duration) forkTimer { return r.timer }
	// The fixture's answerer calls back on the relay's goroutine: afters is
	// appended there and read by the script's hooks on the same goroutine.
	r.svc.forkAfterFunc = func(d time.Duration, f func()) forkStopper {
		a := &fakeAfter{d: d, f: f}
		r.afters = append(r.afters, a)
		return a
	}
	r.streamChan = make(chan string, 512)
	return r
}

// tick is one keepalive tick; with frame set it waits until the keepalive's
// frame is on the channel (a tick that cuts sends none).
func (r *silenceRig) tick(t *testing.T, frame bool) {
	t.Helper()
	before := len(r.streamChan)
	select {
	case r.timer.c <- time.Now():
	case <-time.After(2 * time.Second):
		t.Errorf("no keepalive goroutine took the tick")
		return
	}
	if !frame {
		return
	}
	deadline := time.Now().Add(2 * time.Second)
	for len(r.streamChan) == before && time.Now().Before(deadline) {
		time.Sleep(time.Millisecond)
	}
	if len(r.streamChan) == before {
		t.Errorf("no keepalive after the tick")
	}
}

func forkBound(idle time.Duration) *forkanswer.Activity {
	return &forkanswer.Activity{Type: "bound", IdleTimeout: idle, Keepalive: 15 * time.Second}
}

var forkAlive = &forkanswer.Activity{Type: "alive"}

// forkDraining is the draining activity DecodeDraining makes of terminal.
func forkDraining(terminal *forkanswer.Terminal) *forkanswer.Activity {
	t := *terminal
	t.Retire = true
	return &forkanswer.Activity{Type: "draining", Draining: &t}
}

func countFrames(frames []string, frame string) int {
	n := 0
	for _, f := range frames {
		if f == frame {
			n++
		}
	}
	return n
}

// L1: units each shorter than the bound keep a turn alive far past the
// former 900 s budget; with events suppressed only alive frames keep it.
// Mutant: no reset on alive -> cut at the second tick.
func TestForkSilenceL1AliveKeepsTheTurn(t *testing.T) {
	r := newSilenceRig(t)
	script := []forkStep{{activity: forkBound(20 * time.Second)}}
	for i := 0; i < 70; i++ { // 70 units of 15 s = 1050 s: a tick within each, then its report
		script = append(script, forkStep{hook: func() {
			r.clock.advance(15 * time.Second)
			r.tick(t, true)
		}}, forkStep{activity: forkAlive})
	}
	r.ans.script = append(script, forkStep{event: event3})
	r.ans.terminal = finalTerminal(persistOf(persistMessage, persistReference))
	streamChan, err := r.runGuarded(t, forkBodyMsg1, true)
	if err != nil {
		t.Fatal(err)
	}
	frames := drain(streamChan)
	if countFrames(frames, forkKeepaliveFrame) != 70 || frames[len(frames)-1] != forkEndFrame {
		t.Fatalf("frames %q", frames)
	}
	r.assertPersistWritten(t)
	if !r.afters[0].stopped.Load() {
		t.Error("the outer cap was not stopped by the bound frame")
	}
	// Every armed activity moved the delegation: the bound, 70 alive, the event.
	if len(r.reg.extended) != 72 {
		t.Errorf("%d extends", len(r.reg.extended))
	}
}

// L2 and L9: bound 20 s, keepalive ticks at 15/30/45 s, activity at 25 s:
// not cut at 30 s, cut at 45 s (the check rides the keepalive clock). The
// fork's comment ends the stream; no end frame, no persist, the delegation
// released. Mutant: reset on keepalive sends -> not cut at 45 s.
func TestForkSilenceL2L9CutOnTheKeepaliveClock(t *testing.T) {
	r := newSilenceRig(t)
	r.ans.script = []forkStep{
		{activity: forkBound(20 * time.Second), hook: func() {
			r.clock.advance(15 * time.Second)
			r.tick(t, true) // 15 s silent
			r.clock.advance(10 * time.Second)
		}},
		{activity: forkAlive, hook: func() { // 25 s
			r.clock.advance(5 * time.Second)
			r.tick(t, true) // 30 s: silent 5 s
			r.clock.advance(15 * time.Second)
			r.tick(t, false) // 45 s: silent 20 s -> cut
		}},
		{delay: 3 * time.Second, event: event1}, // the silent worker, killed on the cut
	}
	r.ans.terminal = finalTerminal(persistOf(persistMessage, persistReference))
	streamChan, err := r.runGuarded(t, forkBodyMsg1, true)
	if err != nil {
		t.Fatalf("error %v, want the fork's silent end", err)
	}
	frames := drain(streamChan)
	if want := []string{forkKeepaliveFrame, forkKeepaliveFrame, forkSilentFrame}; strings.Join(frames, "|") != strings.Join(want, "|") {
		t.Fatalf("frames %q, want %q", frames, want)
	}
	r.assertNoPersist(t)
	if len(r.reg.released) != 1 {
		t.Errorf("released %v", r.reg.released)
	}
	// The bound and the alive at 25 s moved the delegation: the turn was live
	// until the check at 45 s.
	if len(r.reg.extended) != 2 {
		t.Errorf("extends %v, want the bound's and the alive's", r.reg.extended)
	}
}

// Precedence: a client gone and a gateway refusal outrank the silent cut.
func TestForkSilencePrecedence(t *testing.T) {
	for name, c := range map[string]struct {
		refused []string
		gone    bool
		code    string
	}{
		"client gone": {gone: true, code: forkanswer.FailDisconnect},
		"refusal":     {refused: []string{"doc_scope"}, code: forkanswer.FailGateway},
	} {
		t.Run(name, func(t *testing.T) {
			r := newSilenceRig(t)
			ctx, cancel := context.WithCancel(t.Context())
			defer cancel()
			r.ctx = ctx
			r.reg.refused = c.refused
			r.ans.script = []forkStep{
				{activity: forkBound(20 * time.Second), hook: func() {
					r.clock.advance(20 * time.Second)
					r.tick(t, false)
				}},
				{delay: 3 * time.Second, hook: func() {}},
			}
			if c.gone {
				// The client leaves after the cut, before the worker's kill is seen.
				r.ans.script[1] = forkStep{hook: cancel}
				r.ans.err = errForkClientGone
			}
			_, err := r.runGuarded(t, forkBodyMsg1, true)
			var lab *forkanswer.LabError
			if !errors.As(err, &lab) || lab.Code != c.code {
				t.Fatalf("error %v, want %s", err, c.code)
			}
		})
	}
}

// L4: a bound of 0 (the dialog's grounding timeout unbounded) never cuts and
// moves the delegation out of reach; the outer cap is stopped.
func TestForkSilenceL4NoBound(t *testing.T) {
	r := newSilenceRig(t)
	r.ans.script = []forkStep{
		{activity: forkBound(0), hook: func() {
			if !r.afters[0].stopped.Load() {
				t.Error("the bound frame did not stop the outer cap")
			}
			for i := 0; i < 3; i++ {
				r.clock.advance(10000 * time.Second)
				r.tick(t, true)
			}
		}},
		{event: event3},
	}
	r.ans.terminal = finalTerminal(persistOf(persistMessage, persistReference))
	streamChan, err := r.runGuarded(t, forkBodyMsg1, true)
	if err != nil {
		t.Fatal(err)
	}
	if frames := drain(streamChan); countFrames(frames, forkKeepaliveFrame) != 3 || frames[len(frames)-1] != forkEndFrame {
		t.Fatalf("frames %q", frames)
	}
	if len(r.reg.extended) != 1 || r.reg.extended[0].Before(forkNow.Add(50*365*24*time.Hour)) {
		t.Errorf("extends %v, want one far deadline", r.reg.extended)
	}
}

// Extension: every armed activity moves the delegation to now + bound +
// keepalive interval + margin.
func TestForkSilenceExtendsTheDelegation(t *testing.T) {
	r := newSilenceRig(t)
	r.ans.script = []forkStep{
		{activity: forkBound(20 * time.Second), hook: func() { r.clock.advance(7 * time.Second) }},
		{event: event1},
	}
	if _, err := r.runGuarded(t, forkBodyMsg1, true); err != nil {
		t.Fatal(err)
	}
	margin := route.WriteMargin
	want := []time.Time{forkNow.Add(35*time.Second + margin), forkNow.Add(42*time.Second + margin)}
	if len(r.reg.extended) != 2 || !r.reg.extended[0].Equal(want[0]) || !r.reg.extended[1].Equal(want[1]) {
		t.Errorf("extends %v, want %v", r.reg.extended, want)
	}
	if !r.reg.registered[0].Deadline.Equal(forkNow.Add(900*time.Second + margin)) {
		t.Errorf("registered deadline %v", r.reg.registered[0].Deadline)
	}
}

// L10: a client that stops reading cannot hold the worker past the bound:
// the event send is blocked, a keepalive send gives up after one interval,
// the next tick cuts and the blocked send ends. Mutant: event sends bounded
// by the request context only -> the turn hangs.
func TestForkSilenceL10BlockedClient(t *testing.T) {
	r := newSilenceRig(t)
	r.streamChan = nil
	r.chanCap = 1
	r.svc.forkAnswer.WriteMargin = 50 * time.Millisecond
	quick := &forkanswer.Activity{Type: "bound", IdleTimeout: 20 * time.Second, Keepalive: 30 * time.Millisecond}
	r.ans.script = []forkStep{
		{activity: quick, hook: func() {
			go func() {
				time.Sleep(50 * time.Millisecond) // the second event's send is blocked
				for _, step := range []string{"a keepalive send that gives up after one interval", "silent 30 s: cut"} {
					r.clock.advance(15 * time.Second)
					select {
					case r.timer.c <- time.Now():
					case <-time.After(2 * time.Second):
						t.Errorf("tick not taken: %s", step)
						return
					}
					// The tick's check reads the clock before it moves again.
					time.Sleep(100 * time.Millisecond)
				}
			}()
		}},
		{event: event1},
		{event: event2},
		{event: event3},
	}
	type result struct {
		frames chan string
		err    error
	}
	done := make(chan result, 1)
	go func() {
		frames, err := r.runGuarded(t, forkBodyMsg1, true)
		done <- result{frames, err}
	}()
	select {
	case res := <-done:
		if res.err != nil {
			t.Fatalf("error %v, want the silent end", res.err)
		}
		if frames := drain(res.frames); len(frames) != 1 || frames[0] != frame1 {
			t.Errorf("frames %q, want only the filling event", frames)
		}
	case <-time.After(5 * time.Second):
		t.Fatal("a blocked client held the turn")
	}
	if len(r.ans.eventErrs) != 2 || r.ans.eventErrs[1] == nil {
		t.Errorf("onEvent returns %v, want the blocked send to fail", r.ans.eventErrs)
	}
	r.assertNoPersist(t)
	if len(r.reg.released) != 1 {
		t.Errorf("released %v", r.reg.released)
	}
}

// L12 and the outer cap: a turn without a bound frame is bounded by the
// fallback; once it fired, a bound frame arriving after it does not save
// the turn (deadline outcome).
func TestForkSilenceOuterCap(t *testing.T) {
	r := newSilenceRig(t)
	r.ans.script = []forkStep{
		{event: event1, hook: func() { r.afters[0].fire() }},
		{activity: forkBound(20 * time.Second)},
		{delay: 3 * time.Second},
	}
	streamChan, err := r.runGuarded(t, forkBodyMsg1, true)
	assertFailure(t, r.forkFixture, err, streamChan, true, forkanswer.FailDeadline, 1)
	if r.afters[0].d != 900*time.Second {
		t.Errorf("outer cap %v", r.afters[0].d)
	}
	// Without the cap firing, a turn without bound frames is today's turn.
	r = newSilenceRig(t)
	r.ans.script = []forkStep{{event: event1}}
	r.ans.terminal = finalTerminal(persistOf(persistMessage, persistReference))
	if _, err := r.runGuarded(t, forkBodyMsg1, true); err != nil {
		t.Fatal(err)
	}
	if len(r.reg.extended) != 0 {
		t.Errorf("extends %v without a bound", r.reg.extended)
	}
}

// A bound frame in a non-stream turn breaks the protocol (the worker reports
// liveness for stream turns only).
func TestForkSilenceBoundInANonStreamTurn(t *testing.T) {
	r := newSilenceRig(t)
	r.ans.script = []forkStep{{activity: forkBound(20 * time.Second)}}
	_, err := r.runGuarded(t, forkBodyMsg1, false)
	assertFailure(t, r.forkFixture, err, nil, false, forkanswer.FailResult, 0)
}

// Draining: the silence clock stops (no cut during the drain), the outer cap
// stops, the delegation moves to the drain bound, and a terminal that
// arrives in time is the turn's.
func TestForkDrainingStopsTheClock(t *testing.T) {
	r := newSilenceRig(t)
	final := finalTerminal(persistOf(persistMessage, persistReference))
	r.ans.script = []forkStep{
		{activity: forkBound(20 * time.Second)},
		{event: event3, activity: forkDraining(final), hook: func() {
			r.clock.advance(60 * time.Second)
			r.tick(t, true)
		}},
	}
	terminal := finalTerminal(persistOf(persistMessage, persistReference))
	terminal.RerankFallback = []route.RerankFallback{{Kind: "multimodal", Error: "in the drain"}}
	r.ans.terminal = terminal
	streamChan, err := r.runGuarded(t, forkBodyMsg1, true)
	if err != nil {
		t.Fatal(err)
	}
	frames := drain(streamChan)
	if want := []string{frame3, forkKeepaliveFrame, forkEndFrameRerankFallback}; strings.Join(frames, "|") != strings.Join(want, "|") {
		t.Fatalf("frames %q, want %q", frames, want)
	}
	if len(r.afters) != 2 || !r.afters[0].stopped.Load() || r.afters[1].d != forkanswer.DefaultDrainTimeout || !r.afters[1].stopped.Load() {
		t.Errorf("timers %+v", r.afters)
	}
	last := r.reg.extended[len(r.reg.extended)-1]
	if want := forkNow.Add(forkanswer.DefaultDrainTimeout + route.WriteMargin); !last.Equal(want) {
		t.Errorf("drain extend %v, want %v", last, want)
	}
}

// Drain timeout: Go answers from the draining frame through the path of its
// kind, phase and mode (r3 F3), the worker killed.
func TestForkDrainTimeoutAnswersFromDraining(t *testing.T) {
	setupBody := json.RawMessage(`{"code":102,"message":"Chat not found!"}`)
	for name, c := range map[string]struct {
		stream   bool
		terminal *forkanswer.Terminal
		check    func(t *testing.T, r *silenceRig, streamChan chan string, err error)
	}{
		"stream final": {true, finalTerminal(persistOf(persistMessage, persistReference)),
			func(t *testing.T, r *silenceRig, streamChan chan string, err error) {
				if err != nil {
					t.Fatal(err)
				}
				if frames := drain(streamChan); strings.Join(frames, "|") != frame1+"|"+forkEndFrame {
					t.Errorf("frames %q", frames)
				}
				r.assertPersistWritten(t)
			}},
		"stream setup error": {true, &forkanswer.Terminal{Type: "error", Phase: "setup", Data: setupBody, RerankFallback: []route.RerankFallback{}},
			func(t *testing.T, r *silenceRig, streamChan chan string, err error) {
				if err != nil {
					t.Fatal(err)
				}
				frames := drain(streamChan)
				if len(frames) != 2 || frames[1] != "data:"+addJSONSpacesOutsideStrings(setupBody)+"\n\n" {
					t.Errorf("frames %q", frames)
				}
			}},
		"non-stream final": {false, func() *forkanswer.Terminal {
			t := finalTerminal(persistOf(persistMessage, persistReference))
			t.Data = json.RawMessage(`{"answer":"a"}`)
			return t
		}(),
			func(t *testing.T, r *silenceRig, _ chan string, err error) {
				var success *forkanswer.RouteSuccess
				if !errors.As(err, &success) || string(success.Body) != `{"code": 0, "message": "success", "data": {"answer": "a"}}` {
					t.Errorf("error %v", err)
				}
				r.assertPersistWritten(t)
			}},
		"non-stream error": {false, &forkanswer.Terminal{Type: "error", Phase: "setup", Data: setupBody, HTTPStatus: new(int),
			RerankFallback: []route.RerankFallback{}},
			func(t *testing.T, r *silenceRig, _ chan string, err error) {
				var routeErr *forkanswer.RouteError
				if !errors.As(err, &routeErr) || string(routeErr.Body) != string(setupBody) {
					t.Errorf("error %v", err)
				}
			}},
		"boundary": {true, &forkanswer.Terminal{Type: "boundary", Code: "pass_all_history"},
			func(t *testing.T, r *silenceRig, streamChan chan string, err error) {
				assertFailure(t, r.forkFixture, err, streamChan, true, forkanswer.FailBoundary, 1)
			}},
	} {
		t.Run(name, func(t *testing.T) {
			r := newSilenceRig(t)
			r.ans.script = []forkStep{
				{event: event1, activity: forkDraining(c.terminal), hook: func() { r.afters[1].fire() }},
				{delay: 3 * time.Second}, // the drain that outlives its bound
			}
			r.ans.terminal = finalTerminal(nil) // never reached
			streamChan, err := r.runGuarded(t, forkBodyMsg1, c.stream)
			c.check(t, r, streamChan, err)
		})
	}
}
