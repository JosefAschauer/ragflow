package worker

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

// Failures of one worker process. Each ends the process; the pool replaces it.
var (
	ErrDeadline = errors.New("worker: request deadline passed")
	ErrCrashed  = errors.New("worker: process ended")
	ErrProtocol = errors.New("worker: protocol violation")
	ErrMemory   = errors.New("worker: resident memory over the bound")
	ErrStartup  = errors.New("worker: start-up failed")
)

// stderrGrammar is a worker's own stderr grammar (QUERY.md "Process",
// ANSWER.md "Process"): the ready line, "<name>: <code>" on exit 1 and
// "<name>: retired <code>" before a retirement exit 0. Nothing else is logged,
// so no input, credential or fork output reaches the logs.
func stderrGrammar(name string) *regexp.Regexp {
	return regexp.MustCompile(`^` + regexp.QuoteMeta(name) + `: ([a-z_]{1,64}|retired [a-z_]{1,64}|missing_dependency:[A-Za-z0-9_.]{1,128}|runtime_failure:[A-Za-z_][A-Za-z0-9_]{0,63}:[A-Za-z0-9_.]{1,128}|ready import_seconds=[0-9.]+ rss_mib=[0-9]+ max_rss_mib=[0-9]+)$`)
}

// Ready is the worker's ready frame.
type Ready struct {
	Type          string          `json:"type"`
	Protocol      string          `json:"protocol"`
	ImportSeconds float64         `json:"import_seconds"`
	RSSBytes      int64           `json:"rss_bytes"`
	MaxRSSBytes   int64           `json:"max_rss_bytes"`
	Provenance    json.RawMessage `json:"provenance"`
	Executed      json.RawMessage `json:"executed"`
	// Masked is the answer worker's narrowing result (ANSWER.md "ready").
	Masked json.RawMessage `json:"masked"`
}

// process is one live worker child.
type process struct {
	cmd    *exec.Cmd
	stdin  io.WriteCloser
	stdout *bufio.Reader
	ready  Ready
	// grammar is the worker's stderr grammar.
	grammar *regexp.Regexp
	// exited is closed once the process has exited, its group has been
	// killed and it has been reaped.
	exited chan struct{}
	// lastLine is the last stderr line matching grammar.
	lastLine atomic.Value
	dead     atomic.Bool
	// mu guards reaped: the group is signalled only while the leader is not
	// reaped, so its pid and process group id cannot have been reused.
	mu     sync.Mutex
	reaped bool
	// generation is the pool's generation this worker reached ready as (set
	// by its slot before the worker is lent).
	generation uint64
}

// spawn starts the worker, sends the start frame and waits for ready within
// budget, or until ctx ends. The process runs in its own process group.
func spawn(ctx context.Context, cfg *Config, start []byte) (*process, error) {
	cmd := exec.Command(cfg.Executable, cfg.Args...)
	cmd.Env = append([]string{}, cfg.Env...)
	cmd.Dir = cfg.Dir
	setProcessGroup(cmd)
	stdin, err := cmd.StdinPipe()
	if err != nil {
		return nil, err
	}
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return nil, err
	}
	stderr, err := cmd.StderrPipe()
	if err != nil {
		return nil, err
	}
	if err := cmd.Start(); err != nil {
		return nil, fmt.Errorf("%w: %v", ErrStartup, err)
	}
	p := &process{cmd: cmd, stdin: stdin, stdout: bufio.NewReaderSize(stdout, 1<<16), grammar: stderrGrammar(cfg.Start.Name()),
		exited: make(chan struct{})}
	p.lastLine.Store("")
	stderrDone := make(chan struct{})
	go func() {
		p.readStderr(stderr)
		close(stderrDone)
	}()
	go p.reap(stderrDone)
	timer := time.AfterFunc(cfg.StartupBudget, p.kill)
	defer timer.Stop()
	defer context.AfterFunc(ctx, p.kill)()
	if err := writeFrame(stdin, start, MaxRequestFrame); err != nil {
		p.kill()
		return nil, fmt.Errorf("%w: start frame: %v", ErrStartup, err)
	}
	body, err := readFrame(p.stdout, MaxResultFrame)
	if err != nil {
		p.kill()
		return nil, fmt.Errorf("%w: %v (%s)", ErrStartup, err, p.code())
	}
	var ready Ready
	if json.Unmarshal(body, &ready) != nil || ready.Type != "ready" || ready.Protocol != cfg.Start.Protocol() {
		p.kill()
		return nil, fmt.Errorf("%w: unexpected first frame (%s)", ErrStartup, p.code())
	}
	p.ready = ready
	return p, nil
}

// reap waits for the leader to exit without reaping it, kills what is left of
// its group, lets the stderr reader drain to EOF (bounded), then reaps.
func (p *process) reap(stderrDone <-chan struct{}) {
	if !waitExited(p.cmd.Process.Pid) {
		// The leader cannot be left unreaped here: reap it (os.Process signals
		// a reaped child safely, so kill keeps working until then).
		_ = p.cmd.Wait()
		p.mu.Lock()
		p.reaped = true
		p.mu.Unlock()
		p.dead.Store(true)
		close(p.exited)
		return
	}
	p.dead.Store(true)
	p.mu.Lock()
	killGroup(p.cmd)
	p.reaped = true
	p.mu.Unlock()
	select {
	case <-stderrDone:
	case <-time.After(2 * time.Second):
	}
	_ = p.cmd.Wait()
	close(p.exited)
}

// readStderr keeps the last line in the worker's stderr grammar; an overlong
// line is skipped; any read error (EOF, a closed pipe) ends it.
func (p *process) readStderr(r io.Reader) {
	reader := bufio.NewReaderSize(r, 4096)
	skipping := false
	for {
		line, err := reader.ReadSlice('\n')
		switch {
		case errors.Is(err, bufio.ErrBufferFull):
			skipping = true
			continue
		case err != nil && len(line) == 0:
			return
		}
		if !skipping {
			if text := strings.TrimSpace(string(line)); p.grammar.MatchString(text) {
				p.lastLine.Store(text)
			}
		}
		skipping = false
		if err != nil {
			return
		}
	}
}

// code is the worker's last recognised stderr line ("" when none).
func (p *process) code() string { return p.lastLine.Load().(string) }

// kill ends the whole process group (unless it has been reaped already).
func (p *process) kill() {
	p.dead.Store(true)
	p.mu.Lock()
	if !p.reaped {
		killGroup(p.cmd)
	}
	p.mu.Unlock()
	_ = p.stdin.Close()
}

// stop closes stdin (EOF ends the worker with exit 0) and kills the group if
// it is still there after grace.
func (p *process) stop(grace time.Duration) {
	_ = p.stdin.Close()
	select {
	case <-p.exited:
		return
	case <-time.After(grace):
	}
	p.kill()
}

func (p *process) alive() bool { return !p.dead.Load() }

// afterAnswer runs between an answer's settling and the end of its watchdog
// (tests: a deadline arriving with the answer).
var afterAnswer func()

// Outcomes of one request: the answer and the watchdog race for the request;
// the first to settle wins.
const (
	callRunning int32 = iota
	callAnswered
	callKilled
)

// watchdog ends one request when its context ends (contextFailure) or the
// worker's resident size exceeds maxRSS (checked every rssInterval,
// ErrMemory), killing the process, unless the request settled first.
type watchdog struct {
	p       *process
	state   atomic.Int32
	cause   error
	done    chan struct{}
	watched chan struct{}
}

func (p *process) watch(ctx context.Context, maxRSS int64, rssInterval time.Duration) *watchdog {
	w := &watchdog{p: p, done: make(chan struct{}), watched: make(chan struct{})}
	go func() {
		defer close(w.watched)
		ticker := time.NewTicker(rssInterval)
		defer ticker.Stop()
		for {
			select {
			case <-w.done:
				return
			case <-p.exited:
				return
			case <-ctx.Done():
				w.end(contextFailure(ctx))
				return
			case <-ticker.C:
				if p.overMemory(maxRSS) {
					w.end(ErrMemory)
					return
				}
			}
		}
	}()
	return w
}

func (w *watchdog) end(why error) {
	if w.state.CompareAndSwap(callRunning, callKilled) {
		w.cause = why
		w.p.kill()
	}
}

// settle claims the request for its answer; false when the watchdog ended it first.
func (w *watchdog) settle() bool { return w.state.CompareAndSwap(callRunning, callAnswered) }

// stop ends the watchdog and waits for it; cause is readable afterwards.
func (w *watchdog) stop() {
	close(w.done)
	<-w.watched
}

func (w *watchdog) killed() bool { return w.state.Load() == callKilled }

// call sends one request frame and reads its answer. ctx's end, a crash, a
// malformed frame or a resident size over maxRSS (checked every rssInterval
// and after the answer) fail the call by name and kill the process.
func (p *process) call(ctx context.Context, request []byte, maxRSS int64, rssInterval time.Duration) ([]byte, error) {
	if !p.alive() {
		return nil, ErrCrashed
	}
	w := p.watch(ctx, maxRSS, rssInterval)
	answer, err := p.exchange(request)
	answered := err == nil && w.settle()
	if afterAnswer != nil {
		afterAnswer()
	}
	w.stop()
	switch {
	case w.killed():
		p.kill() // already killed by end(); dead is set before the lease returns
		return nil, w.cause
	case !answered:
		p.kill()
		return nil, err
	case p.overMemory(maxRSS):
		// The answer is complete, but the request fails named (plan v2 Q1-2).
		p.kill()
		return nil, ErrMemory
	}
	return answer, nil
}

// stream sends one request frame and relays its frames until the terminal
// frame, under call's watchdog and post-answer resident size check. A
// terminal frame with retire set ends the process before the lease returns
// (ANSWER.md "Drain and retirement": the worker exits after that frame, and
// alive() would only notice once its exit is reaped).
func (p *process) stream(ctx context.Context, request []byte, requestID string, check func([]byte) error,
	frames []string, onFrame func([]byte) error, maxRSS int64, rssInterval time.Duration) ([]byte, error) {
	if !p.alive() {
		return nil, ErrCrashed
	}
	w := p.watch(ctx, maxRSS, rssInterval)
	relayed := false
	defer func() {
		if !relayed {
			// onFrame panicked: end the worker and its watchdog; the panic goes on.
			p.kill()
			w.stop()
		}
	}()
	terminal, retire, err := p.relay(request, requestID, check, frames, onFrame)
	relayed = true
	answered := err == nil && w.settle()
	w.stop()
	switch {
	case w.killed():
		p.kill()
		return nil, w.cause
	case !answered:
		p.kill()
		return nil, err
	case p.overMemory(maxRSS):
		p.kill()
		return nil, ErrMemory
	case retire:
		p.kill()
	}
	return terminal, nil
}

// relay writes the request frame and reads frames until the terminal one.
// Every frame is this request's, numbered 1, 2, … across events, the frames
// types names and the terminal frame (ANSWER.md "Frames"); events and those
// frames go to onFrame as read.
func (p *process) relay(request []byte, requestID string, check func([]byte) error, frames []string,
	onFrame func([]byte) error) ([]byte, bool, error) {
	if err := writeFrame(p.stdin, request, MaxRequestFrame); err != nil {
		if errors.Is(err, errFrameSize) {
			return nil, false, err
		}
		return nil, false, fmt.Errorf("%w: %v", ErrCrashed, err)
	}
	for seq := int64(1); ; seq++ {
		body, err := readFrame(p.stdout, MaxResultFrame)
		switch {
		case errors.Is(err, errFrameSize):
			return nil, false, fmt.Errorf("%w: %v", ErrProtocol, err)
		case err != nil:
			return nil, false, fmt.Errorf("%w: %v (%s)", ErrCrashed, err, p.code())
		}
		var head streamHead
		switch {
		case json.Unmarshal(body, &head) != nil:
			return nil, false, fmt.Errorf("%w: frame %d does not decode", ErrProtocol, seq)
		case head.RequestID != requestID:
			return nil, false, fmt.Errorf("%w: frame %d is not the request's (%s)", ErrProtocol, seq, p.code())
		case head.Seq != seq:
			return nil, false, fmt.Errorf("%w: frame seq %d, want %d", ErrProtocol, head.Seq, seq)
		}
		switch head.Type {
		case "event":
			if len(body) > MaxEventFrame {
				return nil, false, fmt.Errorf("%w: %v: event of %d bytes", ErrProtocol, errFrameSize, len(body))
			}
			if err := onFrame(body); err != nil {
				return nil, false, err
			}
		case "final", "error", "refused", "boundary":
			if head.Retire == nil {
				return nil, false, fmt.Errorf("%w: terminal frame without a boolean retire", ErrProtocol)
			}
			if check != nil {
				if err := check(body); err != nil {
					return nil, false, fmt.Errorf("%w: malformed terminal frame: %v", ErrProtocol, err)
				}
			}
			return body, *head.Retire, nil
		default:
			if !slices.Contains(frames, head.Type) {
				return nil, false, fmt.Errorf("%w: unexpected %q frame (%s)", ErrProtocol, head.Type, p.code())
			}
			if err := onFrame(body); err != nil {
				return nil, false, err
			}
		}
	}
}

// overMemory reports a resident size over maxRSS of the live leader.
func (p *process) overMemory(maxRSS int64) bool {
	if !p.alive() {
		return false
	}
	rss, err := residentBytes(p.cmd.Process.Pid)
	return err == nil && rss > maxRSS
}

func (p *process) exchange(request []byte) ([]byte, error) {
	if err := writeFrame(p.stdin, request, MaxRequestFrame); err != nil {
		if errors.Is(err, errFrameSize) {
			return nil, err
		}
		return nil, fmt.Errorf("%w: %v", ErrCrashed, err)
	}
	body, err := readFrame(p.stdout, MaxResultFrame)
	switch {
	case errors.Is(err, errFrameSize):
		return nil, fmt.Errorf("%w: %v", ErrProtocol, err)
	case err != nil:
		return nil, fmt.Errorf("%w: %v (%s)", ErrCrashed, err, p.code())
	}
	return body, nil
}

// residentBytes is the process's VmRSS.
func residentBytes(pid int) (int64, error) {
	data, err := os.ReadFile("/proc/" + strconv.Itoa(pid) + "/status")
	if err != nil {
		return 0, err
	}
	for _, line := range bytes.Split(data, []byte("\n")) {
		if rest, ok := bytes.CutPrefix(line, []byte("VmRSS:")); ok {
			fields := strings.Fields(string(rest))
			if len(fields) == 2 && fields[1] == "kB" {
				kb, err := strconv.ParseInt(fields[0], 10, 64)
				return kb << 10, err
			}
		}
	}
	return 0, errors.New("worker: no VmRSS")
}
