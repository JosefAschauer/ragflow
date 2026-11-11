package worker

import (
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"sync/atomic"
	"syscall"
	"testing"
	"time"
)

// The test binary doubles as a fake worker speaking fork-query.v1 when
// FAKE_QUERY_WORKER is set; the question of each retrieve frame selects its
// behaviour.
func TestMain(m *testing.M) {
	switch os.Getenv("FAKE_QUERY_WORKER") {
	case "worker":
		os.Exit(fakeWorker())
	case "sleeper":
		time.Sleep(time.Hour)
		os.Exit(0)
	}
	os.Exit(m.Run())
}

func fakeWorker() int {
	in, out := os.Stdin, os.Stdout
	start, err := readFrame(in, MaxRequestFrame)
	if err != nil {
		return 2
	}
	var sf map[string]any
	if json.Unmarshal(start, &sf) != nil || sf["type"] != "start" {
		return 2
	}
	// Each start appends its pid to "starts" in the working directory.
	if f, err := os.OpenFile("starts", os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o600); err == nil {
		fmt.Fprintln(f, os.Getpid())
		f.Close()
	}
	if d, err := time.ParseDuration(os.Getenv("FAKE_READY_DELAY")); err == nil {
		time.Sleep(d)
	}
	switch os.Getenv("FAKE_READY") {
	case "never":
		time.Sleep(time.Hour)
	case "wrong":
		_ = writeFrame(out, []byte(`{"type":"ready","protocol":"fork-query.v0"}`), MaxResultFrame)
		time.Sleep(time.Hour)
	}
	// FAKE_PROTOCOL and FAKE_NAME make it another worker kind on the same frames.
	protocol, name := os.Getenv("FAKE_PROTOCOL"), os.Getenv("FAKE_NAME")
	if protocol == "" {
		protocol, name = QueryProtocol, "canonical-query"
	}
	_ = writeFrame(out, []byte(`{"type":"ready","protocol":"`+protocol+`","import_seconds":0.1,"rss_bytes":1}`), MaxResultFrame)
	fmt.Fprintln(os.Stderr, name+": ready import_seconds=0.10 rss_mib=1 max_rss_mib=1")
	var hold [][]byte
	for {
		body, err := readFrame(in, MaxRequestFrame)
		if err != nil {
			return 0
		}
		var req struct {
			Type      string `json:"type"`
			RequestID string `json:"request_id"`
			ChatID    string `json:"chat_id"`
			Params    struct {
				Question string `json:"question"`
			} `json:"params"`
		}
		_ = json.Unmarshal(body, &req)
		if req.Type == "answer" {
			fakeAnswer(out, name, req.RequestID, req.ChatID, &hold)
			continue
		}
		answer := map[string]any{"type": "result", "request_id": req.RequestID, "ok": true,
			"ranks": map[string]any{"pid": os.Getpid(), "env": os.Environ(), "start": sf, "question": req.Params.Question}}
		switch req.Params.Question {
		case "sleep":
			time.Sleep(time.Hour)
		case "crash":
			fmt.Fprintln(os.Stderr, name+": worker_crash")
			time.Sleep(200 * time.Millisecond) // the stderr line is read before stdout ends
			return 1
		case "bad frame":
			_, _ = out.Write([]byte{0, 0, 0, 0})
			continue
		case "grow":
			for i := 0; i < 64; i++ {
				block := make([]byte, 4<<20)
				for j := range block {
					block[j] = 1
				}
				hold = append(hold, block)
			}
			time.Sleep(time.Hour)
		case "fatal":
			_ = writeFrame(out, []byte(`{"type":"fatal","code":"x"}`), MaxResultFrame)
			fmt.Fprintln(os.Stderr, "canonical-query: x")
			return 1
		case "wrong id":
			answer["request_id"] = "other"
		case "extra frame":
			blob, _ := json.Marshal(answer)
			_ = writeFrame(out, blob, MaxResultFrame)
		case "grow then answer":
			for i := 0; i < 64; i++ {
				block := make([]byte, 4<<20)
				for j := range block {
					block[j] = 1
				}
				hold = append(hold, block)
			}
		case "child":
			child := exec.Command(os.Args[0])
			child.Env = []string{"FAKE_QUERY_WORKER=sleeper"}
			if child.Start() != nil {
				return 3
			}
			answer["ranks"] = map[string]any{"pid": os.Getpid(), "child": child.Process.Pid}
		}
		blob, _ := json.Marshal(answer)
		_ = writeFrame(out, blob, MaxResultFrame)
	}
}

func testConfig(t *testing.T, env ...string) Config {
	t.Helper()
	self, err := filepath.Abs(os.Args[0])
	if err != nil {
		t.Fatal(err)
	}
	return Config{Executable: self, Env: append([]string{"FAKE_QUERY_WORKER=worker"}, env...), Dir: t.TempDir(),
		Start: Start{GatewayURL: "http://127.0.0.1:9384", Allow: []Endpoint{{"127.0.0.1", 9384}, {"model-egress", 8080}},
			Qdrant: QdrantSettings{SparseModel: "token", SparseVocabSize: 1 << 32, TextIndexTokenizer: "multilingual"}},
		Workers: 1, StartupBudget: 10 * time.Second, MaxRSSBytes: 1 << 40, RSSInterval: 20 * time.Millisecond,
		StopGrace: time.Second, RestartBackoff: 20 * time.Millisecond, MaxRestartBackoff: 100 * time.Millisecond}
}

func startPool(t *testing.T, cfg Config) *Pool {
	t.Helper()
	pool, err := NewPool(cfg)
	if err != nil {
		t.Fatal(err)
	}
	pool.Start()
	t.Cleanup(pool.Stop)
	return pool
}

type answer struct {
	Ranks struct {
		PID   int            `json:"pid"`
		Child int            `json:"child"`
		Env   []string       `json:"env"`
		Start map[string]any `json:"start"`
	} `json:"ranks"`
}

func call(t *testing.T, pool *Pool, question string, timeout time.Duration) (*answer, error) {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), timeout)
	defer cancel()
	return callCtx(t, ctx, pool, question)
}

// requestSeq makes every request id unique, as the shell's are.
var requestSeq atomic.Int64

func callCtx(t *testing.T, ctx context.Context, pool *Pool, question string) (*answer, error) {
	t.Helper()
	id := fmt.Sprintf("r-%d", requestSeq.Add(1))
	body, err := pool.Call(ctx, []byte(`{"type":"retrieve","request_id":"`+id+`","params":{"question":"`+question+`"}}`))
	if err != nil {
		return nil, err
	}
	var a answer
	if err := json.Unmarshal(body, &a); err != nil {
		t.Fatalf("answer %s: %v", body, err)
	}
	return &a, nil
}

func mustCall(t *testing.T, pool *Pool, question string) *answer {
	t.Helper()
	a, err := call(t, pool, question, 10*time.Second)
	if err != nil {
		t.Fatalf("%s: %v", question, err)
	}
	return a
}

// running reports a live process; a zombie (state Z) has ended.
func running(pid int) bool {
	status, err := os.ReadFile(fmt.Sprintf("/proc/%d/stat", pid))
	return err == nil && !strings.Contains(string(status), ") Z ")
}

// gone waits up to 2 s for pid to end.
func gone(pid int) bool {
	for i := 0; i < 200; i++ {
		if !running(pid) {
			return true
		}
		time.Sleep(10 * time.Millisecond)
	}
	return false
}

// The start frame and the whole environment reach the worker; one worker
// serves requests one after another.
func TestStartFrameAndEnvironment(t *testing.T) {
	pool := startPool(t, testConfig(t, "ONLY=this"))
	a := mustCall(t, pool, "echo")
	if strings.Join(a.Ranks.Env, " ") != "FAKE_QUERY_WORKER=worker ONLY=this" {
		t.Errorf("worker environment %v", a.Ranks.Env)
	}
	want := `{"allow":[["127.0.0.1",9384],["model-egress",8080]],"gateway_url":"http://127.0.0.1:9384",` +
		`"settings":{"qdrant":{"sparse_model":"token","sparse_vocab_size":4294967296,"text_index_tokenizer":"multilingual"}},"type":"start"}`
	if got, _ := json.Marshal(a.Ranks.Start); string(got) != want {
		t.Errorf("start frame %s\nwant %s", got, want)
	}
	if b := mustCall(t, pool, "echo"); b.Ranks.PID != a.Ranks.PID {
		t.Errorf("a healthy worker was replaced")
	}
}

// Each failure ends the request by name, kills the worker and a fresh one
// serves the next request.
func TestFailuresReplaceTheWorker(t *testing.T) {
	for _, tc := range []struct {
		question string
		timeout  time.Duration
		want     error
	}{
		{"sleep", 300 * time.Millisecond, ErrDeadline},
		{"crash", 10 * time.Second, ErrCrashed},
		{"bad frame", 10 * time.Second, ErrProtocol},
		{"grow", 10 * time.Second, ErrMemory},
		// QUERY.md: a fatal frame or any frame that is not this request's result.
		{"fatal", 10 * time.Second, nil}, // ErrProtocol, or ErrCrashed when the exit closes stdout first
		{"wrong id", 10 * time.Second, ErrProtocol},
	} {
		t.Run(tc.question, func(t *testing.T) {
			cfg := testConfig(t)
			cfg.MaxRSSBytes = 128 << 20
			pool := startPool(t, cfg)
			first := mustCall(t, pool, "echo")
			_, err := call(t, pool, tc.question, tc.timeout)
			if tc.want == nil {
				if !errors.Is(err, ErrProtocol) && !errors.Is(err, ErrCrashed) {
					t.Fatalf("error %v, want ErrProtocol or ErrCrashed", err)
				}
			} else if !errors.Is(err, tc.want) {
				t.Fatalf("error %v, want %v", err, tc.want)
			}
			if !gone(first.Ranks.PID) {
				t.Errorf("worker %d still running", first.Ranks.PID)
			}
			if next := mustCall(t, pool, "echo"); next.Ranks.PID == first.Ranks.PID {
				t.Errorf("not replaced")
			}
		})
	}
}

// A deadline kills the worker's whole process group.
func TestDeadlineKillsTheProcessGroup(t *testing.T) {
	pool := startPool(t, testConfig(t))
	a := mustCall(t, pool, "child")
	if a.Ranks.Child == 0 || !running(a.Ranks.Child) {
		t.Fatalf("no grandchild: %+v", a.Ranks)
	}
	if _, err := call(t, pool, "sleep", 200*time.Millisecond); !errors.Is(err, ErrDeadline) {
		t.Fatalf("error %v", err)
	}
	if !gone(a.Ranks.Child) {
		_ = syscall.Kill(a.Ranks.Child, syscall.SIGKILL)
		t.Errorf("grandchild %d survived", a.Ranks.Child)
	}
}

// Start-up is not charged to a request: one arriving first waits within its
// own deadline; a worker that never becomes ready fails it by deadline.
func TestStartupWithinTheRequestDeadline(t *testing.T) {
	pool := startPool(t, testConfig(t, "FAKE_READY_DELAY=300ms"))
	if _, err := call(t, pool, "echo", 5*time.Second); err != nil {
		t.Fatalf("request arriving during start-up: %v", err)
	}
	for _, mode := range []string{"never", "wrong"} {
		cfg := testConfig(t, "FAKE_READY="+mode)
		cfg.StartupBudget = 200 * time.Millisecond
		pool := startPool(t, cfg)
		// While no worker has ever been ready, a request fails by name after the
		// start-up budget, within its own (longer) deadline (plan q1d3 v2 A10).
		began := time.Now()
		if _, err := call(t, pool, "echo", 5*time.Second); !errors.Is(err, ErrNotStarted) {
			t.Errorf("%s: error %v, want ErrNotStarted", mode, err)
		}
		if waited := time.Since(began); waited > 2*time.Second {
			t.Errorf("%s: waited %v for ErrNotStarted, want about the start-up budget", mode, waited)
		}
		// The start-up budget kills a worker that is not ready and starts another.
		var pids []string
		for end := time.Now().Add(5 * time.Second); len(pids) < 2 && time.Now().Before(end); {
			data, _ := os.ReadFile(filepath.Join(cfg.Dir, "starts"))
			if pids = strings.Fields(string(data)); len(pids) < 2 {
				time.Sleep(20 * time.Millisecond)
			}
		}
		if len(pids) < 2 {
			t.Fatalf("%s: %d starts, want a replacement", mode, len(pids))
		}
		var first int
		fmt.Sscan(pids[0], &first)
		if !gone(first) {
			t.Errorf("%s: worker %d over its start-up budget still runs", mode, first)
		}
	}
}

// The queue is bounded, and queue wait counts against the request's deadline.
func TestQueueBound(t *testing.T) {
	cfg := testConfig(t)
	cfg.Queue = 1
	pool := startPool(t, cfg)
	mustCall(t, pool, "echo")
	// Wait for admission, not for wall time: under load a fixed sleep lets the
	// queued request's deadline pass before the third arrives.
	admitted := func(n int) {
		t.Helper()
		for i := 0; len(pool.admit) < n; i++ {
			if i == 1000 {
				t.Fatalf("%d requests admitted, want %d", len(pool.admit), n)
			}
			time.Sleep(5 * time.Millisecond)
		}
	}
	busy := make(chan error, 1)
	go func() { _, err := call(t, pool, "sleep", 3*time.Second); busy <- err }()
	admitted(1)
	queued := make(chan error, 1)
	go func() { _, err := call(t, pool, "echo", 2*time.Second); queued <- err }()
	admitted(2)
	if _, err := call(t, pool, "echo", time.Second); !errors.Is(err, ErrBusy) {
		t.Errorf("third request: %v, want ErrBusy", err)
	}
	if err := <-queued; !errors.Is(err, ErrDeadline) {
		t.Errorf("queued request: %v, want ErrDeadline", err)
	}
	if err := <-busy; !errors.Is(err, ErrDeadline) {
		t.Errorf("busy request: %v", err)
	}
	mustCall(t, pool, "echo")
}

// Stop ends every worker, also one mid-request.
func TestStopEndsWorkers(t *testing.T) {
	pool, err := NewPool(testConfig(t))
	if err != nil {
		t.Fatal(err)
	}
	pool.Start()
	a := mustCall(t, pool, "echo")
	inflight := make(chan error, 1)
	go func() { _, err := call(t, pool, "sleep", time.Hour); inflight <- err }()
	time.Sleep(100 * time.Millisecond)
	stopped := make(chan struct{})
	go func() { pool.Stop(); close(stopped) }()
	select {
	case <-stopped:
	case <-time.After(5 * time.Second):
		t.Fatal("Stop did not return")
	}
	if err := <-inflight; err == nil {
		t.Errorf("in-flight request succeeded after Stop")
	}
	if !gone(a.Ranks.PID) {
		t.Errorf("worker survived Stop")
	}
	if _, err := call(t, pool, "echo", time.Second); !errors.Is(err, ErrStopped) {
		t.Errorf("after Stop: %v", err)
	}
}

func TestFrames(t *testing.T) {
	r, w := io.Pipe()
	go func() { _ = writeFrame(w, []byte(`{"a":1}`), 16); _ = w.Close() }()
	if body, err := readFrame(r, 16); err != nil || string(body) != `{"a":1}` {
		t.Errorf("frame %q %v", body, err)
	}
	var header [4]byte
	binary.BigEndian.PutUint32(header[:], 17)
	if _, err := readFrame(strings.NewReader(string(header[:])), 16); !errors.Is(err, errFrameSize) {
		t.Errorf("oversized frame: %v", err)
	}
	if err := writeFrame(io.Discard, nil, 16); !errors.Is(err, errFrameSize) {
		t.Errorf("empty frame: %v", err)
	}
	if _, err := NewPool(Config{Executable: "python"}); err == nil {
		t.Errorf("relative executable admitted")
	}
}

// An extra frame ends the worker: the next request is not answered with it.
func TestExtraFrameEndsTheWorker(t *testing.T) {
	pool := startPool(t, testConfig(t))
	first := mustCall(t, pool, "echo")
	if a := mustCall(t, pool, "extra frame"); a.Ranks.PID != first.Ranks.PID {
		t.Fatalf("answer from another worker")
	}
	if _, err := call(t, pool, "echo", 10*time.Second); !errors.Is(err, ErrProtocol) {
		t.Fatalf("stale frame: %v, want ErrProtocol", err)
	}
	if next := mustCall(t, pool, "echo"); next.Ranks.PID == first.Ranks.PID {
		t.Errorf("worker with a stale frame reused")
	}
}

// The answer's resident size is checked after the answer too: the request
// fails named and the worker is replaced (plan v2 Q1-2).
func TestMemoryAfterTheAnswer(t *testing.T) {
	cfg := testConfig(t)
	cfg.MaxRSSBytes, cfg.RSSInterval = 128<<20, time.Hour
	pool := startPool(t, cfg)
	first := mustCall(t, pool, "echo")
	if _, err := call(t, pool, "grow then answer", 10*time.Second); !errors.Is(err, ErrMemory) {
		t.Fatalf("error %v, want ErrMemory", err)
	}
	if next := mustCall(t, pool, "echo"); next.Ranks.PID == first.Ranks.PID {
		t.Errorf("not replaced")
	}
}

// A request whose context already ended never uses the worker.
func TestEndedContextLeavesTheWorker(t *testing.T) {
	pool := startPool(t, testConfig(t))
	first := mustCall(t, pool, "echo")
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	for i := 0; i < 50; i++ {
		if _, err := callCtx(t, ctx, pool, "echo"); !errors.Is(err, ErrDeadline) {
			t.Fatalf("ended context: %v", err)
		}
	}
	if next := mustCall(t, pool, "echo"); next.Ranks.PID != first.Ranks.PID {
		t.Errorf("a worker was killed for requests that never ran")
	}
}

// A deadline racing the answer settles once: a request that got its answer
// never leaves a kill behind for the next one.
func TestDeadlineRacingTheAnswer(t *testing.T) {
	pool := startPool(t, testConfig(t))
	mustCall(t, pool, "echo")
	for i := 0; i < 200; i++ {
		ctx, cancel := context.WithTimeout(context.Background(), time.Duration(i%40)*25*time.Microsecond)
		raced, err := callCtx(t, ctx, pool, "echo")
		cancel()
		if err != nil && !errors.Is(err, ErrDeadline) {
			t.Fatalf("racing request: %v", err)
		}
		next, err := call(t, pool, "echo", 10*time.Second)
		if err != nil {
			t.Fatalf("request after a race (round %d): %v", i, err)
		}
		if raced != nil && next.Ranks.PID != raced.Ranks.PID {
			t.Fatalf("round %d: the worker that answered was killed afterwards", i)
		}
	}
}

// A deadline arriving with the answer, after it settled, kills nothing: the
// answer is served and its worker serves the next request.
func TestDeadlineAfterTheAnswerSettled(t *testing.T) {
	pool := startPool(t, testConfig(t))
	mustCall(t, pool, "echo")
	ctx, cancel := context.WithCancel(context.Background())
	afterAnswer = func() {
		cancel()
		time.Sleep(100 * time.Millisecond) // the watchdog sees the ended context
	}
	answered, err := callCtx(t, ctx, pool, "echo")
	afterAnswer = nil
	if err != nil {
		t.Fatalf("settled answer: %v", err)
	}
	if next := mustCall(t, pool, "echo"); next.Ranks.PID != answered.Ranks.PID {
		t.Errorf("the worker that answered was killed")
	}
}

// Workers that end leave no goroutine behind (the stderr reader stops on any
// read error, the reaper ends).
func TestNoGoroutineLeak(t *testing.T) {
	baseline := runtime.NumGoroutine()
	cfg := testConfig(t)
	pool, err := NewPool(cfg)
	if err != nil {
		t.Fatal(err)
	}
	pool.Start()
	for i := 0; i < 10; i++ {
		mustCall(t, pool, "echo")
		if _, err := call(t, pool, "crash", 10*time.Second); !errors.Is(err, ErrCrashed) {
			t.Fatalf("crash: %v", err)
		}
	}
	pool.Stop()
	for i := 0; runtime.NumGoroutine() > baseline; i++ {
		if i == 300 {
			buf := make([]byte, 1<<16)
			t.Fatalf("goroutines %d > %d:\n%s", runtime.NumGoroutine(), baseline, buf[:runtime.Stack(buf, true)])
		}
		time.Sleep(10 * time.Millisecond)
	}
}

// A result frame the configured check rejects ends the worker (QUERY.md: a
// protocol error replaces the worker).
func TestCheckAnswerEndsTheWorker(t *testing.T) {
	cfg := testConfig(t)
	cfg.CheckAnswer = func(answer []byte) error {
		if strings.Contains(string(answer), `"pid"`) && strings.Contains(string(answer), "reject-me") {
			return errors.New("bad shape")
		}
		return nil
	}
	pool := startPool(t, cfg)
	first := mustCall(t, pool, "echo")
	if _, err := call(t, pool, "reject-me", 10*time.Second); !errors.Is(err, ErrProtocol) {
		t.Fatalf("error %v, want ErrProtocol", err)
	}
	if next := mustCall(t, pool, "echo"); next.Ranks.PID == first.Ranks.PID {
		t.Errorf("worker with a malformed answer reused")
	}
}

// otherKind is another worker contract on the same frames.
type otherKind struct{ protocol, name string }

func (otherKind) Frame() ([]byte, error) { return []byte(`{"type":"start","kind":"other"}`), nil }
func (k otherKind) Protocol() string     { return k.protocol }
func (k otherKind) Name() string         { return k.name }

// The contract decides the start frame, the ready protocol and the stderr
// grammar; the query worker's contract is Start.
func TestContractSelectsTheWorkerKind(t *testing.T) {
	cfg := testConfig(t, "FAKE_PROTOCOL=fork-other.v1", "FAKE_NAME=canonical-other")
	cfg.Start = otherKind{"fork-other.v1", "canonical-other"}
	pool := startPool(t, cfg)
	a := mustCall(t, pool, "echo")
	if got, _ := json.Marshal(a.Ranks.Start); string(got) != `{"kind":"other","type":"start"}` {
		t.Errorf("start frame %s", got)
	}
	// The worker's own stderr line is read in its grammar.
	if _, err := call(t, pool, "crash", 10*time.Second); !errors.Is(err, ErrCrashed) ||
		!strings.Contains(err.Error(), "canonical-other: worker_crash") {
		t.Errorf("crash: %v", err)
	}
	// A worker announcing another protocol never becomes ready.
	cfg = testConfig(t)
	cfg.Start, cfg.StartupBudget = otherKind{"fork-other.v1", "canonical-other"}, 300*time.Millisecond
	if _, err := call(t, startPool(t, cfg), "echo", 5*time.Second); !errors.Is(err, ErrNotStarted) {
		t.Errorf("protocol mismatch: %v, want ErrNotStarted", err)
	}
	for _, bad := range []Contract{nil, otherKind{"", "canonical-other"}, otherKind{"p", "Canonical other"}} {
		cfg := testConfig(t)
		cfg.Start = bad
		if _, err := NewPool(cfg); err == nil {
			t.Errorf("contract %#v admitted", bad)
		}
	}
}

// U5 (wp9_design.md §3.3a): the worker generation counts the workers that
// reached ready; a replaced worker raises it, a reused one does not.
func TestGenerationCountsReadyWorkers(t *testing.T) {
	pool, err := NewPool(testConfig(t))
	if err != nil {
		t.Fatal(err)
	}
	if pool.Generation() != 0 {
		t.Fatalf("generation %d before start", pool.Generation())
	}
	pool.Start()
	t.Cleanup(pool.Stop)
	first := mustCall(t, pool, "echo")
	gen := pool.Generation()
	if gen != 1 {
		t.Fatalf("generation %d after the first ready worker", gen)
	}
	if again := mustCall(t, pool, "echo"); again.Ranks.PID != first.Ranks.PID || pool.Generation() != gen {
		t.Fatalf("a reused worker changed the generation: %d", pool.Generation())
	}
	if _, err := call(t, pool, "crash", 10*time.Second); !errors.Is(err, ErrCrashed) {
		t.Fatalf("crash: %v", err)
	}
	if next := mustCall(t, pool, "echo"); next.Ranks.PID == first.Ranks.PID || pool.Generation() != gen+1 {
		t.Fatalf("replaced worker: pid %d, generation %d", next.Ranks.PID, pool.Generation())
	}
	// CallGeneration names the generation of the worker that answered.
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	answer, answered, err := pool.CallGeneration(ctx, []byte(`{"type":"retrieve","request_id":"gen-1","params":{"question":"echo"}}`))
	if err != nil || len(answer) == 0 || answered != gen+1 {
		t.Fatalf("CallGeneration: generation %d, %v", answered, err)
	}
	if _, answered, err := pool.CallGeneration(ctx, []byte(`{"type":"retrieve","request_id":"gen-2","params":{"question":"crash"}}`)); err == nil || answered != 0 {
		t.Fatalf("a failed call: generation %d, %v", answered, err)
	}
}

// CallGeneration names the answering worker, not the pool's latest: in a
// two-worker pool the two workers answer with their own generations.
func TestCallGenerationNamesTheAnsweringWorker(t *testing.T) {
	cfg := testConfig(t)
	cfg.Workers = 2
	pool := startPool(t, cfg)
	// Both workers ready first: the pool's generation is then 2 whichever answers.
	for i := 0; i < 500 && pool.Generation() < 2; i++ {
		time.Sleep(10 * time.Millisecond)
	}
	if pool.Generation() != 2 {
		t.Fatalf("generation %d: the two workers did not start", pool.Generation())
	}
	byPID := map[int]uint64{}
	for i := 0; i < 200 && len(byPID) < 2; i++ {
		ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		id := fmt.Sprintf("cg-%d", requestSeq.Add(1))
		answer, generation, err := pool.CallGeneration(ctx, []byte(`{"type":"retrieve","request_id":"`+id+`","params":{"question":"echo"}}`))
		cancel()
		if err != nil {
			t.Fatal(err)
		}
		var a struct {
			Ranks struct {
				PID int `json:"pid"`
			} `json:"ranks"`
		}
		if err := json.Unmarshal(answer, &a); err != nil {
			t.Fatal(err)
		}
		if previous, seen := byPID[a.Ranks.PID]; seen && previous != generation {
			t.Fatalf("worker %d answered as generation %d and %d", a.Ranks.PID, previous, generation)
		}
		byPID[a.Ranks.PID] = generation
	}
	if len(byPID) != 2 {
		t.Fatalf("only %d workers answered", len(byPID))
	}
	gens := map[uint64]bool{}
	for _, g := range byPID {
		gens[g] = true
	}
	if !gens[1] || !gens[2] {
		t.Fatalf("generations %v, want 1 and 2", byPID)
	}
}
