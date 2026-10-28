package worker

import (
	"bytes"
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"strings"
	"testing"
	"time"
)

// fakeAnswer is the fake worker's fork-answer.v1 side: the answer frame's
// chat_id selects the behaviour. Frames are written as literal bytes (spaces
// after ":" and ","), so a relay that re-encodes them is visible.
func fakeAnswer(out *os.File, name, id, behaviour string, hold *[][]byte) {
	head := func(kind string, seq int) string {
		return fmt.Sprintf(`{"type": "%s", "request_id": "%s", "seq": %d`, kind, id, seq)
	}
	event := func(seq int, text string) {
		_ = writeFrame(out, []byte(head("event", seq)+fmt.Sprintf(`, "data": {"answer": "%s", "n": 1.50, "big": 9007199254740993}}`, text)), MaxResultFrame)
	}
	final := func(seq int, retire bool) {
		_ = writeFrame(out, []byte(head("final", seq)+fmt.Sprintf(`, "data": {"pid": %d}, "persist": {"message": {"role": "assistant"}, "reference": {}}, "rerank_fallback": [], "retire": %t}`, os.Getpid(), retire)), MaxResultFrame)
	}
	switch behaviour {
	case "events then final":
		event(1, "a")
		event(2, "b")
		event(3, "c")
		final(4, false)
	case "retire":
		final(1, true)
		fmt.Fprintln(os.Stderr, name+": retired final")
		// Stays alive until the parent kills it (review r2 N3): only the pool's
		// kill on retire ends it, never reap timing.
		time.Sleep(time.Hour)
	case "seq gap":
		event(1, "a")
		event(3, "b")
		final(4, false)
	case "foreign id":
		_ = writeFrame(out, []byte(`{"type": "event", "request_id": "other", "seq": 1, "data": {}}`), MaxResultFrame)
		final(2, false)
	case "fatal mid-stream":
		event(1, "a")
		_ = writeFrame(out, []byte(head("fatal", 2)+`, "code": "x"}`), MaxResultFrame)
		time.Sleep(time.Hour)
	case "unknown type":
		event(1, "a")
		_ = writeFrame(out, []byte(head("result", 2)+`, "ok": true}`), MaxResultFrame)
		time.Sleep(time.Hour)
	case "oversize event":
		_ = writeFrame(out, []byte(head("event", 1)+`, "data": "`+strings.Repeat("x", 17<<20)+`"}`), MaxResultFrame)
		final(2, false)
	case "oversize terminal":
		body := []byte(head("final", 1) + `, "data": "` + strings.Repeat("x", 65<<20) + `", "persist": null, "rerank_fallback": [], "retire": false}`)
		var size [4]byte
		binary.BigEndian.PutUint32(size[:], uint32(len(body)))
		_, _ = out.Write(append(size[:], body...))
		time.Sleep(time.Hour)
	case "crash mid-stream":
		event(1, "a")
		fmt.Fprintln(os.Stderr, name+": worker_crash")
		time.Sleep(200 * time.Millisecond) // the stderr line is read before stdout ends
		os.Exit(1)
	case "silent":
		time.Sleep(time.Hour)
	case "liveness":
		_ = writeFrame(out, []byte(head("bound", 1)+`, "idle_timeout": 615, "keepalive_interval": 15}`), MaxResultFrame)
		_ = writeFrame(out, []byte(head("alive", 2)+`}`), MaxResultFrame)
		event(3, "a")
		// A draining frame carries the whole answer: read under the result limit, not the event limit.
		_ = writeFrame(out, []byte(head("draining", 4)+`, "kind": "final", "data": "`+strings.Repeat("x", 17<<20)+`", "persist": null, "rerank_fallback": []}`), MaxResultFrame)
		final(5, false)
	case "slow final":
		time.Sleep(600 * time.Millisecond)
		final(1, false)
	case "sleep mid-stream":
		event(1, "a")
		time.Sleep(time.Hour)
	case "grow then final":
		for i := 0; i < 64; i++ {
			block := make([]byte, 4<<20)
			for j := range block {
				block[j] = 1
			}
			*hold = append(*hold, block)
		}
		final(1, false)
	case "reject me":
		_ = writeFrame(out, []byte(head("final", 1)+`, "data": null, "persist": null, "rerank_fallback": [], "retire": false, "extra": 1}`), MaxResultFrame)
	case "retire null":
		_ = writeFrame(out, []byte(head("final", 1)+`, "data": null, "persist": null, "rerank_fallback": [], "retire": null}`), MaxResultFrame)
	case "error generate":
		event(1, "a")
		_ = writeFrame(out, []byte(head("error", 2)+`, "phase": "generate", "data": {"code": 500}, "http_status": null, "persist": null, "rerank_fallback": [], "retire": false}`), MaxResultFrame)
	case "refused":
		_ = writeFrame(out, []byte(head("refused", 1)+`, "retire": false}`), MaxResultFrame)
	case "boundary":
		_ = writeFrame(out, []byte(head("boundary", 1)+`, "code": "kb_scope", "retire": false}`), MaxResultFrame)
	}
}

func answerConfig(t *testing.T) Config {
	cfg := testConfig(t, "FAKE_PROTOCOL=fork-answer.v1", "FAKE_NAME=canonical-answer")
	cfg.Start = otherKind{"fork-answer.v1", "canonical-answer"}
	return cfg
}

// streamCall runs one answer request; it returns the terminal frame, the
// event frames onEvent received, and the error.
func streamCall(t *testing.T, pool *Pool, behaviour string, timeout time.Duration, onEvent func([]byte) error) ([]byte, [][]byte, error) {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), timeout)
	defer cancel()
	id := fmt.Sprintf("a-%d", requestSeq.Add(1))
	var events [][]byte
	terminal, err := pool.Stream(ctx, []byte(`{"type":"answer","request_id":"`+id+`","chat_id":"`+behaviour+`"}`),
		func(frame []byte) error {
			events = append(events, append([]byte(nil), frame...))
			if onEvent != nil {
				return onEvent(frame)
			}
			return nil
		})
	return terminal, events, err
}

// streamPID is the pid a final frame of the fake reports.
func streamPID(t *testing.T, terminal []byte) int {
	t.Helper()
	var f struct {
		Data struct {
			PID int `json:"pid"`
		} `json:"data"`
	}
	if err := json.Unmarshal(terminal, &f); err != nil || f.Data.PID == 0 {
		t.Fatalf("terminal %s: %v", terminal, err)
	}
	return f.Data.PID
}

func mustStream(t *testing.T, pool *Pool) int {
	t.Helper()
	terminal, _, err := streamCall(t, pool, "events then final", 10*time.Second, nil)
	if err != nil {
		t.Fatalf("events then final: %v", err)
	}
	return streamPID(t, terminal)
}

// A-P1: events reach onEvent in order as the worker's bytes; the terminal
// frame is returned after the last event; the worker serves the next request.
func TestStreamRelaysEventsThenTerminal(t *testing.T) {
	pool := startPool(t, answerConfig(t))
	var order []string
	terminal, events, err := streamCall(t, pool, "events then final", 10*time.Second, func(frame []byte) error {
		order = append(order, string(frame))
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
	if len(events) != 3 {
		t.Fatalf("%d events, want 3", len(events))
	}
	for i, text := range []string{"a", "b", "c"} {
		var head struct {
			RequestID string `json:"request_id"`
		}
		_ = json.Unmarshal(events[i], &head)
		want := fmt.Sprintf(`{"type": "event", "request_id": "%s", "seq": %d, "data": {"answer": "%s", "n": 1.50, "big": 9007199254740993}}`,
			head.RequestID, i+1, text)
		if string(events[i]) != want {
			t.Errorf("event %d = %s\nwant %s", i+1, events[i], want)
		}
	}
	if !bytes.HasPrefix(terminal, []byte(`{"type": "final"`)) || !bytes.Contains(terminal, []byte(`"seq": 4`)) {
		t.Errorf("terminal %s", terminal)
	}
	if pid := mustStream(t, pool); pid != streamPID(t, terminal) {
		t.Errorf("a healthy worker was replaced (%d, then %d)", streamPID(t, terminal), pid)
	}
}

// A-P2, A-P3, A-P4, A-P10: frames that break the protocol end the request
// with ErrProtocol and the worker; a fresh one serves the next request.
func TestStreamProtocolViolationsReplaceTheWorker(t *testing.T) {
	for _, behaviour := range []string{"seq gap", "foreign id", "fatal mid-stream", "unknown type", "oversize event",
		"oversize terminal", "reject me", "retire null"} {
		t.Run(behaviour, func(t *testing.T) {
			cfg := answerConfig(t)
			cfg.CheckTerminal = func(terminal []byte) error {
				if bytes.Contains(terminal, []byte(`"extra"`)) {
					return errors.New("unknown key extra")
				}
				return nil
			}
			pool := startPool(t, cfg)
			first := mustStream(t, pool)
			if _, _, err := streamCall(t, pool, behaviour, 20*time.Second, nil); !errors.Is(err, ErrProtocol) {
				t.Fatalf("error %v, want ErrProtocol", err)
			}
			if !gone(first) {
				t.Errorf("worker %d still running", first)
			}
			if next := mustStream(t, pool); next == first {
				t.Errorf("not replaced")
			}
		})
	}
}

// A-P5: the request's deadline ends a worker silent before its first frame,
// and one silent after an event (which was delivered).
func TestStreamDeadline(t *testing.T) {
	for _, tc := range []struct {
		behaviour string
		events    int
	}{{"silent", 0}, {"sleep mid-stream", 1}} {
		t.Run(tc.behaviour, func(t *testing.T) {
			pool := startPool(t, answerConfig(t))
			first := mustStream(t, pool)
			type outcome struct {
				events [][]byte
				err    error
			}
			done := make(chan outcome, 1)
			go func() {
				_, events, err := streamCall(t, pool, tc.behaviour, time.Second, nil)
				done <- outcome{events, err}
			}()
			var events [][]byte
			var err error
			select {
			case o := <-done:
				events, err = o.events, o.err
			case <-time.After(10 * time.Second):
				t.Fatal("Stream outlived its deadline by 9 s")
			}
			if !errors.Is(err, ErrDeadline) {
				t.Fatalf("error %v, want ErrDeadline", err)
			}
			if len(events) != tc.events {
				t.Errorf("%d events delivered, want %d", len(events), tc.events)
			}
			if !gone(first) {
				t.Errorf("worker %d still running", first)
			}
		})
	}
}

// A-P6: the resident size is checked after the terminal frame too.
func TestStreamMemoryAfterTheTerminal(t *testing.T) {
	cfg := answerConfig(t)
	cfg.MaxRSSBytes, cfg.RSSInterval = 128<<20, time.Hour
	pool := startPool(t, cfg)
	first := mustStream(t, pool)
	if _, _, err := streamCall(t, pool, "grow then final", 10*time.Second, nil); !errors.Is(err, ErrMemory) {
		t.Fatalf("error %v, want ErrMemory", err)
	}
	if !gone(first) {
		t.Errorf("worker %d still running", first)
	}
}

// A-P7: a retiring terminal frame is returned and its worker ends before it
// can be lent again, although the fake stays alive until killed.
func TestStreamRetireReplacesTheWorker(t *testing.T) {
	pool := startPool(t, answerConfig(t))
	mustStream(t, pool)
	terminal, _, err := streamCall(t, pool, "retire", 10*time.Second, nil)
	if err != nil {
		t.Fatalf("retire: %v", err)
	}
	retired := streamPID(t, terminal)
	next, _, err := streamCall(t, pool, "events then final", 5*time.Second, nil)
	if err != nil {
		t.Fatalf("request after a retirement: %v", err)
	}
	if streamPID(t, next) == retired {
		t.Errorf("the retired worker %d served again", retired)
	}
	if !gone(retired) {
		t.Errorf("retired worker %d still running", retired)
	}
}

// A-P8: an onEvent error ends the request with that error and the worker;
// no event follows it.
func TestStreamConsumerError(t *testing.T) {
	pool := startPool(t, answerConfig(t))
	first := mustStream(t, pool)
	stop := errors.New("client gone")
	calls := 0
	_, _, err := streamCall(t, pool, "events then final", 10*time.Second, func([]byte) error {
		calls++
		if calls == 2 {
			return stop
		}
		return nil
	})
	if !errors.Is(err, stop) {
		t.Fatalf("error %v, want the consumer's", err)
	}
	if calls != 2 {
		t.Errorf("onEvent called %d times, want 2", calls)
	}
	if !gone(first) {
		t.Errorf("worker %d still running", first)
	}
}

// A-P9: a crash mid-stream is ErrCrashed with the worker's code.
func TestStreamCrash(t *testing.T) {
	pool := startPool(t, answerConfig(t))
	mustStream(t, pool)
	_, events, err := streamCall(t, pool, "crash mid-stream", 10*time.Second, nil)
	if !errors.Is(err, ErrCrashed) || !strings.Contains(err.Error(), "canonical-answer: worker_crash") {
		t.Fatalf("error %v", err)
	}
	if len(events) != 1 {
		t.Errorf("%d events, want 1", len(events))
	}
	mustStream(t, pool)
}

// Every terminal kind ends the request and is returned as written.
func TestStreamTerminalKinds(t *testing.T) {
	pool := startPool(t, answerConfig(t))
	for _, tc := range []struct{ behaviour, kind string }{{"error generate", "error"}, {"refused", "refused"}, {"boundary", "boundary"}} {
		terminal, _, err := streamCall(t, pool, tc.behaviour, 10*time.Second, nil)
		if err != nil || !bytes.HasPrefix(terminal, []byte(`{"type": "`+tc.kind+`"`)) {
			t.Errorf("%s: %s %v", tc.behaviour, terminal, err)
		}
	}
	mustStream(t, pool)
}

// A-P12: the retirement line is the worker's code.
func TestStderrGrammarReadsRetirement(t *testing.T) {
	p := &process{grammar: stderrGrammar("canonical-answer")}
	p.lastLine.Store("")
	p.readStderr(strings.NewReader("canonical-answer: ready import_seconds=1.0 rss_mib=1 max_rss_mib=1\ncanonical-answer: retired final\n"))
	if got := p.code(); got != "canonical-answer: retired final" {
		t.Errorf("code() = %q", got)
	}
}

// A panic in onEvent ends the worker and returns its lease: the panic reaches
// the caller, the next request runs on a new worker, and Stop returns.
func TestStreamOnEventPanicReturnsTheLease(t *testing.T) {
	pool, err := NewPool(answerConfig(t))
	if err != nil {
		t.Fatal(err)
	}
	pool.Start()
	first := mustStream(t, pool)
	recovered := func() (r any) {
		defer func() { r = recover() }()
		// No deadline: a context the caller cancels while unwinding would let
		// the watchdog kill the worker in place of Stream's own cleanup.
		_, _ = pool.Stream(context.Background(), []byte(`{"type":"answer","request_id":"panic-1","chat_id":"events then final"}`),
			func([]byte) error { panic("consumer bug") })
		return nil
	}()
	if recovered != "consumer bug" {
		t.Fatalf("recovered %v, want the consumer's panic", recovered)
	}
	if !gone(first) {
		t.Errorf("worker %d still running", first)
	}
	next, _, err := streamCall(t, pool, "events then final", 5*time.Second, nil)
	if err != nil {
		t.Fatalf("request after the panic: %v", err)
	}
	if streamPID(t, next) == first {
		t.Errorf("the worker of the panicked request served again")
	}
	stopped := make(chan struct{})
	go func() { pool.Stop(); close(stopped) }()
	select {
	case <-stopped:
	case <-time.After(5 * time.Second):
		t.Fatal("Stop did not return")
	}
}

// inv-199a: the answer pool relays its liveness frames (Config.StreamFrames)
// to onFrame in order, a draining frame up to the result limit; a pool
// without them (query, admit, validate) refuses them as protocol errors.
func TestStreamLivenessFrames(t *testing.T) {
	cfg := answerConfig(t)
	cfg.StreamFrames = []string{"bound", "alive", "draining"}
	pool := startPool(t, cfg)
	terminal, frames, err := streamCall(t, pool, "liveness", 20*time.Second, nil)
	if err != nil {
		t.Fatal(err)
	}
	var kinds []string
	for _, frame := range frames {
		var head streamHead
		_ = json.Unmarshal(frame, &head)
		kinds = append(kinds, head.Type)
	}
	if strings.Join(kinds, ",") != "bound,alive,event,draining" || !bytes.Contains(terminal, []byte(`"final"`)) {
		t.Fatalf("frames %v, terminal %.80s", kinds, terminal)
	}
	without := startPool(t, answerConfig(t))
	if _, _, err := streamCall(t, without, "liveness", 20*time.Second, nil); !errors.Is(err, ErrProtocol) {
		t.Fatalf("pool without StreamFrames: %v, want ErrProtocol", err)
	}
}

// inv-199a: a context cancelled with a cause ends the request with that
// cause (the fork turn dispatches on it); a deadline or a bare cancel is
// ErrDeadline.
func TestStreamCancelCause(t *testing.T) {
	pool := startPool(t, answerConfig(t))
	first := mustStream(t, pool)
	cause := errors.New("producer silent")
	ctx, cancel := context.WithCancelCause(context.Background())
	time.AfterFunc(300*time.Millisecond, func() { cancel(cause) })
	_, err := pool.Stream(ctx, []byte(`{"type":"answer","request_id":"a-cause","chat_id":"sleep mid-stream"}`),
		func([]byte) error { return nil })
	if !errors.Is(err, cause) || errors.Is(err, ErrDeadline) {
		t.Fatalf("error %v, want the cause", err)
	}
	if !gone(first) {
		t.Errorf("worker %d still running", first)
	}
	ctx, stop := context.WithCancel(context.Background())
	time.AfterFunc(300*time.Millisecond, stop)
	if _, err := pool.Stream(ctx, []byte(`{"type":"answer","request_id":"a-bare","chat_id":"silent"}`),
		func([]byte) error { return nil }); !errors.Is(err, ErrDeadline) {
		t.Fatalf("bare cancel: %v, want ErrDeadline", err)
	}
}

// inv-199a (L11): QueueTimeout bounds the wait for a worker only; a request
// that got one computes past it.
func TestStreamQueueTimeout(t *testing.T) {
	cfg := answerConfig(t)
	cfg.QueueTimeout = 300 * time.Millisecond
	cfg.Queue = 1
	pool := startPool(t, cfg)
	mustStream(t, pool)
	if _, _, err := streamCall(t, pool, "slow final", 10*time.Second, nil); err != nil {
		t.Fatalf("a computation past the queue timeout: %v", err)
	}
	held := make(chan error, 1)
	go func() {
		_, _, err := streamCall(t, pool, "silent", 3*time.Second, nil)
		held <- err
	}()
	time.Sleep(100 * time.Millisecond) // the silent request holds the one worker
	began := time.Now()
	if _, _, err := streamCall(t, pool, "events then final", 10*time.Second, nil); !errors.Is(err, ErrQueueTimeout) {
		t.Fatalf("queued request: %v, want ErrQueueTimeout", err)
	}
	if waited := time.Since(began); waited > 2*time.Second {
		t.Errorf("waited %v for the queue timeout", waited)
	}
	<-held
}
