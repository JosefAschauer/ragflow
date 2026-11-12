//go:build linux

package visioncanonical

import (
	"context"
	"errors"
	"os"
	"strconv"
	"sync"
	"syscall"
	"testing"
	"time"
)

// Pins of the boundary hooks (p5_u2_fewer_workers_design.md v3.2, 3.4 and
// the "hooks" cell): Started is called with the live pid before Reaped;
// Reaped carries the reaped state with its rusage; a child killed by the
// timeout still reaches Reaped; a child that never started reaches neither;
// a nil Supervise runs as today (every other test of this package).

type recordingSupervisor struct {
	mu      sync.Mutex
	started []int
	reaped  []*os.ProcessState
	// aliveAtStart is whether the pid was alive when Started ran.
	aliveAtStart bool
	// order records the calls in sequence.
	order []string
}

func (s *recordingSupervisor) Started(pid int) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.started = append(s.started, pid)
	s.aliveAtStart = syscall.Kill(pid, 0) == nil
	s.order = append(s.order, "started")
}

func (s *recordingSupervisor) Reaped(state *os.ProcessState) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.reaped = append(s.reaped, state)
	s.order = append(s.order, "reaped")
}

// hooks: a successful call tells Started the child's own pid (the marker it
// wrote) while it is alive, then Reaped its exited state with rusage.
func TestSuperviseSeesTheLivePidThenTheReapedState(t *testing.T) {
	command := helperCommand(t, "success")
	marker := t.TempDir() + "/pid"
	command.Env = append(command.Env, "VISIONCANONICAL_TEST_PID="+marker)
	sup := &recordingSupervisor{}
	command.Supervise = sup
	if _, err := Call(context.Background(), command, testRequest(), testExpected(), testLimits()); err != nil {
		t.Fatal(err)
	}
	written, err := os.ReadFile(marker)
	if err != nil {
		t.Fatal(err)
	}
	pid, _ := strconv.Atoi(string(written))
	if len(sup.started) != 1 || sup.started[0] != pid || !sup.aliveAtStart {
		t.Fatalf("started %v (alive %v); want the child's pid %d, alive", sup.started, sup.aliveAtStart, pid)
	}
	if len(sup.reaped) != 1 || sup.reaped[0] == nil || !sup.reaped[0].Exited() || sup.reaped[0].ExitCode() != 0 {
		t.Fatalf("reaped %v; want the exited state", sup.reaped)
	}
	if usage, ok := sup.reaped[0].SysUsage().(*syscall.Rusage); !ok || usage.Maxrss <= 0 {
		t.Fatalf("rusage %v; want Maxrss from wait4", sup.reaped[0].SysUsage())
	}
	if len(sup.order) != 2 || sup.order[0] != "started" || sup.order[1] != "reaped" {
		t.Fatalf("order %v", sup.order)
	}
}

// hooks: a child the timeout killed still reaches Reaped, with the signalled
// state, before the call reports the deadline.
func TestSuperviseSeesATimedOutChildReaped(t *testing.T) {
	command := helperCommand(t, "wait")
	sup := &recordingSupervisor{}
	command.Supervise = sup
	l := testLimits()
	l.Timeout = 50 * time.Millisecond
	if _, err := Call(context.Background(), command, testRequest(), testExpected(), l); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("err = %v; want the deadline", err)
	}
	if len(sup.started) != 1 || len(sup.reaped) != 1 || sup.reaped[0] == nil || sup.reaped[0].Exited() {
		t.Fatalf("started %v, reaped %v; want one of each, the child killed", sup.started, sup.reaped)
	}
	if status, ok := sup.reaped[0].Sys().(syscall.WaitStatus); !ok || !status.Signaled() || status.Signal() != syscall.SIGKILL {
		t.Fatalf("status %v; want SIGKILL", sup.reaped[0].Sys())
	}
}

// hooks: a child that never started (no executable) reaches neither hook.
func TestSuperviseSkipsAChildThatNeverStarted(t *testing.T) {
	command := helperCommand(t, "success")
	command.Executable = "/nonexistent/sidecar"
	sup := &recordingSupervisor{}
	command.Supervise = sup
	if _, err := Call(context.Background(), command, testRequest(), testExpected(), testLimits()); err == nil {
		t.Fatal("a missing executable succeeded")
	}
	if len(sup.started) != 0 || len(sup.reaped) != 0 {
		t.Fatalf("started %v, reaped %v; want neither", sup.started, sup.reaped)
	}
}
