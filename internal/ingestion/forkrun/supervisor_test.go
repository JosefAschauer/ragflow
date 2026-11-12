package forkrun

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"strconv"
	"sync"
	"testing"
	"time"

	"ragflow/internal/visioncanonical"
)

// Pins of the group supervisor (p5_u2_fewer_workers_design.md v3.2, 3.2
// and 3.4; the "tree_i", "/tmp reservation" and V2 failure-state cells).

// fakeSignal is a MemSignal under the test's control.
type fakeSignal struct {
	mu      sync.Mutex
	reading MemReading
	err     error
	reads   int
}

func (f *fakeSignal) Read() (MemReading, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.reads++
	return f.reading, f.err
}

func (f *fakeSignal) set(fn func(r *MemReading)) {
	f.mu.Lock()
	defer f.mu.Unlock()
	fn(&f.reading)
}

// fakeProc writes a /proc with the given processes: pid, pgrp, VmRSS and
// VmHWM in KiB (a negative RSS writes no Vm lines: a zombie).
func fakeProc(t *testing.T, procs [][4]int) string {
	t.Helper()
	root := t.TempDir()
	for _, p := range procs {
		dir := filepath.Join(root, strconv.Itoa(p[0]))
		if err := os.Mkdir(dir, 0o700); err != nil {
			t.Fatal(err)
		}
		stat := strconv.Itoa(p[0]) + " (python3 (spawn)) S 1 " + strconv.Itoa(p[1]) + " 1 0 -1 4194560 0 0 0 0 0 0 0 0 20 0 1 0 1 0 0\n"
		status := "Name:\tpython3\nState:\tS (sleeping)\n"
		if p[2] >= 0 {
			status += "VmPeak:\t 999999 kB\nVmHWM:\t" + strconv.Itoa(p[3]) + " kB\nVmRSS:\t" + strconv.Itoa(p[2]) + " kB\nRssAnon:\t 1 kB\nThreads:\t2\n"
		} else {
			status += "Threads:\t1\n"
		}
		for name, body := range map[string]string{"stat": stat, "status": status} {
			if err := os.WriteFile(filepath.Join(dir, name), []byte(body), 0o600); err != nil {
				t.Fatal(err)
			}
		}
	}
	// Non-process entries are skipped.
	if err := os.WriteFile(filepath.Join(root, "meminfo"), []byte("x"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.Mkdir(filepath.Join(root, "sys"), 0o700); err != nil {
		t.Fatal(err)
	}
	// This process has three threads.
	for _, task := range []string{"1", "2", "3"} {
		if err := os.MkdirAll(filepath.Join(root, "self", "task", task), 0o700); err != nil {
			t.Fatal(err)
		}
	}
	return root
}

// tree_i cell: the group's Σ VmRSS and Σ VmHWM over the members whose pgrp
// is the child's pid (a comm with spaces and parens is parsed past its last
// paren), a zombie counted without bytes; a process outside the group is
// not summed; the peak is the larger of rusage and the sampled HWM.
func TestSupervisorSumsTheProcessGroupOnly(t *testing.T) {
	proc := fakeProc(t, [][4]int{{100, 100, 10, 12}, {101, 100, 5, 7}, {102, 999, 1000, 1000}, {103, 100, -1, 0}})
	signal := &fakeSignal{reading: MemReading{Limit: 100 << 20, Used: 30 << 20, OOMKills: 4}}
	var got childObservation
	s := &childSupervisor{proc: proc, interval: time.Hour, signal: signal, reaped: func(o childObservation) { got = o }}
	s.Started(100)
	tree, landed := s.live()
	if tree != 15<<10 || landed != 0 {
		t.Fatalf("tree %d, landed %d; want 15 KiB of the two live members, nothing landed", tree, landed)
	}
	s.Reaped(nil)
	if got.Pid != 100 || got.HWM != 19<<10 || got.Members != 3 || got.Tree != 15<<10 || got.Used != 30<<20 || got.OOMKilled || got.Unreadable {
		t.Fatalf("observation %+v; want pid 100, HWM 19 KiB, 3 members (the zombie counted), tree 15 KiB, U 30 MiB, no kill", got)
	}
	if got.Peak != 19<<10 || got.Rusage != 0 {
		t.Fatalf("peak %d, rusage %d; want the sampled HWM with no reaped state", got.Peak, got.Rusage)
	}
}

// OOM cell: a rise of the cgroup's oom_kill count over the child's life
// marks the observation killed; a count that stayed does not. A foreign
// task is pids.current above this process's threads plus the group's
// (3 + 2 here): 5 tasks is nobody else, 6 is a foreign process.
func TestSupervisorReadsAnOOMKillFromTheEventsDelta(t *testing.T) {
	proc := fakeProc(t, [][4]int{{100, 100, 10, 12}})
	signal := &fakeSignal{reading: MemReading{Limit: 100 << 20, Used: 30 << 20, OOMKills: 4, Tasks: 5}}
	var got childObservation
	s := &childSupervisor{proc: proc, interval: time.Hour, signal: signal, reaped: func(o childObservation) { got = o }}
	s.Started(100)
	signal.set(func(r *MemReading) { r.OOMKills = 5; r.Used = 90 << 20 })
	s.Reaped(nil)
	if !got.OOMKilled || got.Used != 90<<20 || got.Foreign {
		t.Fatalf("observation %+v; want killed with the last sample's U, no foreign task", got)
	}
	signal.set(func(r *MemReading) { r.Tasks = 6 })
	s.sample()
	s.Reaped(nil)
	if !s.observation().Foreign {
		t.Fatal("a sixth task was not read as foreign")
	}
}

// V2 failure state: a sampler without /proc access reports the observation
// as the rusage floor, flagged unreadable, and the live tree as 0.
func TestSupervisorWithoutProcReportsTheRusageFloor(t *testing.T) {
	signal := &fakeSignal{reading: MemReading{Limit: 100 << 20}}
	var got childObservation
	s := &childSupervisor{proc: filepath.Join(t.TempDir(), "noproc"), interval: time.Hour, signal: signal,
		reaped: func(o childObservation) { got = o }}
	s.Started(100)
	if tree, _ := s.live(); tree != 0 {
		t.Fatalf("tree %d without /proc; want 0", tree)
	}
	s.Reaped(nil)
	if !got.Unreadable || got.HWM != 0 || got.Members != 0 {
		t.Fatalf("observation %+v; want flagged unreadable with no sampled bytes", got)
	}
}

// /tmp reservation cell, the supervisor's part: the bytes landed in the
// call's workdir are sampled with the group (a directory not yet created is
// 0).
func TestSupervisorSamplesTheWorkdirBytes(t *testing.T) {
	proc := fakeProc(t, [][4]int{{100, 100, 10, 12}})
	workdir := filepath.Join(t.TempDir(), "docling", "task")
	s := &childSupervisor{proc: proc, interval: time.Hour, signal: &fakeSignal{}, workdir: workdir}
	s.Started(100)
	if _, landed := s.live(); landed != 0 {
		t.Fatalf("landed %d before the directory exists; want 0", landed)
	}
	if err := os.MkdirAll(filepath.Join(workdir, "sub"), 0o700); err != nil {
		t.Fatal(err)
	}
	for name, size := range map[string]int{"doc.pdf": 300, "sub/page.png": 200} {
		if err := os.WriteFile(filepath.Join(workdir, name), make([]byte, size), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	s.sample()
	if _, landed := s.live(); landed != 500 {
		t.Fatalf("landed %d; want 500", landed)
	}
	s.Reaped(nil)
}

// hooks on a real child: the supervisor on the Command sees the blocking
// helper's pid, samples a live tree with at least the child while it runs,
// and reports its reap with rusage and the kill, never an OOM, when the call
// is stopped.
func TestSupervisorObservesARealChild(t *testing.T) {
	command, seen := blockingChild(t)
	signal := &fakeSignal{reading: MemReading{Limit: 1 << 40, OOMKills: 1}}
	var (
		mu  sync.Mutex
		got *childObservation
	)
	s := &childSupervisor{proc: "/proc", interval: 20 * time.Millisecond, signal: signal, reaped: func(o childObservation) {
		mu.Lock()
		defer mu.Unlock()
		got = &o
	}}
	command.Supervise = s
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := make(chan error, 1)
	go func() {
		_, err := visioncanonical.CallPlan(ctx, command, planInputs(), testLimits())
		done <- err
	}()
	if !started(seen) {
		t.Fatal("the child never started")
	}
	deadline := time.Now().Add(exclusionWait)
	for {
		if tree, _ := s.live(); tree > 0 {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("the live tree stayed 0 while the child ran")
		}
		time.Sleep(5 * time.Millisecond)
	}
	cancel()
	select {
	case err := <-done:
		if !errors.Is(err, context.Canceled) {
			t.Fatalf("err = %v; want the stop", err)
		}
	case <-time.After(exclusionWait):
		t.Fatal("the call never returned")
	}
	mu.Lock()
	defer mu.Unlock()
	if got == nil || got.Pid == 0 || got.Rusage <= 0 || got.Peak < got.HWM || got.Peak < got.Rusage || got.Members < 1 || got.Exited || got.OOMKilled || got.Unreadable {
		t.Fatalf("observation %+v; want the reaped child with rusage, a peak at least both sources, at least one member, killed, no OOM", got)
	}
}
