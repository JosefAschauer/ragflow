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
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

// Protocol is the wire version the worker announces in its ready frame.
const Protocol = "fork-query.v1"

// Failures of one worker process. Each ends the process; the pool replaces it.
var (
	ErrDeadline = errors.New("worker: request deadline passed")
	ErrCrashed  = errors.New("worker: process ended")
	ErrProtocol = errors.New("worker: protocol violation")
	ErrMemory   = errors.New("worker: resident memory over the bound")
	ErrStartup  = errors.New("worker: start-up failed")
)

// stderrCode is the worker's own stderr grammar (QUERY.md "Process"): the
// ready line and "canonical-query: <code>" on exit 1. Nothing else is logged,
// so no input, credential or fork output reaches the logs.
var stderrCode = regexp.MustCompile(`^canonical-query: ([a-z_]{1,64}|missing_dependency:[A-Za-z0-9_.]{1,128}|runtime_failure:[A-Za-z_][A-Za-z0-9_]{0,63}:[A-Za-z0-9_.]{1,128}|ready import_seconds=[0-9.]+ rss_mib=[0-9]+ max_rss_mib=[0-9]+)$`)

// Ready is the worker's ready frame.
type Ready struct {
	Type          string          `json:"type"`
	Protocol      string          `json:"protocol"`
	ImportSeconds float64         `json:"import_seconds"`
	RSSBytes      int64           `json:"rss_bytes"`
	MaxRSSBytes   int64           `json:"max_rss_bytes"`
	Provenance    json.RawMessage `json:"provenance"`
	Executed      json.RawMessage `json:"executed"`
}

// process is one live worker child.
type process struct {
	cmd    *exec.Cmd
	stdin  io.WriteCloser
	stdout *bufio.Reader
	ready  Ready
	// exited is closed when the process has been reaped.
	exited chan struct{}
	// lastLine is the last stderr line matching stderrCode.
	lastLine atomic.Value
	dead     atomic.Bool
	killOnce sync.Once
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
	p := &process{cmd: cmd, stdin: stdin, stdout: bufio.NewReaderSize(stdout, 1<<16), exited: make(chan struct{})}
	p.lastLine.Store("")
	go p.readStderr(stderr)
	go func() {
		_ = cmd.Wait()
		p.dead.Store(true)
		close(p.exited)
	}()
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
	if json.Unmarshal(body, &ready) != nil || ready.Type != "ready" || ready.Protocol != Protocol {
		p.kill()
		return nil, fmt.Errorf("%w: unexpected first frame (%s)", ErrStartup, p.code())
	}
	p.ready = ready
	return p, nil
}

func (p *process) readStderr(r io.Reader) {
	scanner := bufio.NewScanner(r)
	scanner.Buffer(make([]byte, 4096), 4096)
	for {
		if !scanner.Scan() {
			if scanner.Err() == nil {
				return
			}
			// An overlong line: skip it and keep draining.
			scanner = bufio.NewScanner(r)
			scanner.Buffer(make([]byte, 4096), 4096)
			continue
		}
		line := strings.TrimSpace(scanner.Text())
		if stderrCode.MatchString(line) {
			p.lastLine.Store(line)
		}
	}
}

// code is the worker's last recognised stderr line ("" when none).
func (p *process) code() string { return p.lastLine.Load().(string) }

// kill ends the whole process group.
func (p *process) kill() {
	p.killOnce.Do(func() {
		p.dead.Store(true)
		killGroup(p.cmd)
		_ = p.stdin.Close()
	})
}

// stop closes stdin (EOF ends the worker with exit 0) and kills the group if
// it is still there after grace.
func (p *process) stop(grace time.Duration) {
	_ = p.stdin.Close()
	select {
	case <-p.exited:
	case <-time.After(grace):
	}
	p.kill()
}

func (p *process) alive() bool { return !p.dead.Load() }

// call sends one request frame and reads its answer. ctx's end, a crash, a
// malformed answer or a resident size over maxRSS (checked every
// rssInterval and after the answer) kill the process.
func (p *process) call(ctx context.Context, request []byte, maxRSS int64, rssInterval time.Duration) ([]byte, error) {
	if !p.alive() {
		return nil, ErrCrashed
	}
	var cause atomic.Value
	done := make(chan struct{})
	go func() {
		ticker := time.NewTicker(rssInterval)
		defer ticker.Stop()
		for {
			select {
			case <-done:
				return
			case <-p.exited:
				return
			case <-ctx.Done():
				cause.CompareAndSwap(nil, ErrDeadline)
				p.kill()
				return
			case <-ticker.C:
				if rss, err := residentBytes(p.cmd.Process.Pid); err == nil && rss > maxRSS {
					cause.CompareAndSwap(nil, ErrMemory)
					p.kill()
					return
				}
			}
		}
	}()
	answer, err := p.exchange(request)
	close(done)
	if why, _ := cause.Load().(error); why != nil {
		return nil, why
	}
	if err != nil {
		p.kill()
		return nil, err
	}
	if rss, rerr := residentBytes(p.cmd.Process.Pid); rerr == nil && rss > maxRSS {
		// The answer is complete; the process is not reused.
		p.kill()
	}
	return answer, nil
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
