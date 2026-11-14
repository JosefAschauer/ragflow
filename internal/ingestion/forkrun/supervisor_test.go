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
	// onRead runs inside every Read (an interleaving pin's hook).
	onRead func()
}

func (f *fakeSignal) Read() (MemReading, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.reads++
	if f.onRead != nil {
		f.onRead()
	}
	return f.reading, f.err
}

func (f *fakeSignal) set(fn func(r *MemReading)) {
	f.mu.Lock()
	defer f.mu.Unlock()
	fn(&f.reading)
}

// fakeProc writes a /proc with the given processes: pid, pgrp, VmRSS and
// VmHWM in KiB (a negative RSS writes no Vm lines and the Z state: a
// zombie). Pid 1 is this process (the supervisors' self).
func fakeProc(t *testing.T, procs [][4]int) string {
	t.Helper()
	root := t.TempDir()
	for _, p := range procs {
		fakeProcAdd(t, root, p)
	}
	// Non-process entries are skipped.
	if err := os.WriteFile(filepath.Join(root, "meminfo"), []byte("x"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.Mkdir(filepath.Join(root, "sys"), 0o700); err != nil {
		t.Fatal(err)
	}
	return root
}

// fakeProcAdd adds one process (pid, pgrp, VmRSS KiB, VmHWM KiB; a negative
// RSS is a zombie) to a fake /proc.
func fakeProcAdd(t *testing.T, root string, p [4]int) {
	t.Helper()
	dir := filepath.Join(root, strconv.Itoa(p[0]))
	if err := os.Mkdir(dir, 0o700); err != nil {
		t.Fatal(err)
	}
	state := "S"
	status := "Name:\tpython3\nState:\tS (sleeping)\n"
	if p[2] >= 0 {
		status += "VmPeak:\t 999999 kB\nVmHWM:\t" + strconv.Itoa(p[3]) + " kB\nVmRSS:\t" + strconv.Itoa(p[2]) + " kB\nRssAnon:\t 1 kB\nRssFile:\t 4 kB\nRssShmem:\t 2 kB\nThreads:\t2\n"
	} else {
		state = "Z"
		status = "Name:\ttesseract\nState:\tZ (zombie)\nThreads:\t1\n"
	}
	stat := strconv.Itoa(p[0]) + " (python3 (spawn)) " + state + " 1 " + strconv.Itoa(p[1]) + " 1 0 -1 4194560 0 0 0 0 0 0 0 0 20 0 1 0 1 0 0\n"
	for name, body := range map[string]string{"stat": stat, "status": status} {
		if err := os.WriteFile(filepath.Join(dir, name), []byte(body), 0o600); err != nil {
			t.Fatal(err)
		}
	}
}

// tree_i cell: the group's Σ VmRSS and Σ VmHWM over the members whose pgrp
// is the child's pid (a comm with spaces and parens is parsed past its last
// paren), a zombie counted without bytes; a process outside the group is
// not summed; the tree's user part is Σ RssAnon + RssShmem (not RssFile)
// beside the signal's; the peak is the larger of rusage and the sampled HWM.
func TestSupervisorSumsTheProcessGroupOnly(t *testing.T) {
	proc := fakeProc(t, [][4]int{{100, 100, 10, 12}, {101, 100, 5, 7}, {102, 999, 1000, 1000}, {103, 100, -1, 0}})
	signal := &fakeSignal{reading: MemReading{Limit: 100 << 20, Used: 30 << 20, User: 20 << 20, OOMKills: 4}}
	var got childObservation
	s := &childSupervisor{proc: proc, interval: time.Hour, signal: signal, self: 1, reaped: func(o childObservation) { got = o }}
	s.Started(100)
	tree, landed := s.live()
	if tree != 15<<10 || landed != 0 {
		t.Fatalf("tree %d, landed %d; want 15 KiB of the two live members, nothing landed", tree, landed)
	}
	s.Reaped(nil)
	if got.Pid != 100 || got.HWM != 19<<10 || got.Members != 3 || got.Tree != 15<<10 || got.Used != 30<<20 || got.OOMKilled || got.Unreadable || !got.Foreign {
		t.Fatalf("observation %+v; want pid 100, HWM 19 KiB, 3 members (the zombie counted), tree 15 KiB, U 30 MiB, no kill, the live process outside the group foreign", got)
	}
	if got.TreeUser != 6<<10 || got.User != 20<<20 || !got.Live {
		t.Fatalf("observation %+v; want the tree's user part 6 KiB (1 + 2 per live member), the signal's 20 MiB, a live sample", got)
	}
	if got.Peak != 19<<10 || got.Rusage != 0 {
		t.Fatalf("peak %d, rusage %d; want the sampled HWM with no reaped state", got.Peak, got.Rusage)
	}
}

// sol r2 R2-3: a tick after the child died (its group gone, or left as a
// zombie) and before Reaped stopped the sampler publishes nothing: the
// observation keeps the last live sample's tree, U, workdir bytes and
// foreign finding. A child never seen live reports no live sample.
func TestSupervisorKeepsTheLastLiveSample(t *testing.T) {
	for name, die := range map[string]func(t *testing.T, proc string){
		"group gone": func(t *testing.T, proc string) {
			if err := os.RemoveAll(filepath.Join(proc, "100")); err != nil {
				t.Fatal(err)
			}
		},
		"group a zombie": func(t *testing.T, proc string) {
			if err := os.RemoveAll(filepath.Join(proc, "100")); err != nil {
				t.Fatal(err)
			}
			fakeProcAdd(t, proc, [4]int{100, 100, -1, 0})
		},
	} {
		t.Run(name, func(t *testing.T) {
			proc := fakeProc(t, [][4]int{{1, 1, 5, 5}, {100, 100, 10, 12}, {200, 200, 1, 1}})
			workdir := t.TempDir()
			if err := os.WriteFile(filepath.Join(workdir, "page.png"), make([]byte, 500), 0o600); err != nil {
				t.Fatal(err)
			}
			signal := &fakeSignal{reading: MemReading{Limit: 100 << 20, Used: 30 << 20, User: 20 << 20}}
			var got childObservation
			s := &childSupervisor{proc: proc, interval: time.Millisecond, signal: signal, workdir: workdir, self: 1,
				reaped: func(o childObservation) { got = o }}
			s.Started(100)
			s.mu.Lock()
			before := s.samples
			s.mu.Unlock()
			die(t, proc)
			if err := os.RemoveAll(filepath.Join(proc, "200")); err != nil {
				t.Fatal(err)
			}
			if err := os.Remove(filepath.Join(workdir, "page.png")); err != nil {
				t.Fatal(err)
			}
			signal.set(func(r *MemReading) { r.Used, r.User = 1<<20, 1<<20 })
			for deadline := time.Now().Add(exclusionWait); ; {
				s.mu.Lock()
				ticks := s.samples - before
				s.mu.Unlock()
				if ticks >= 2 {
					break
				}
				if time.Now().After(deadline) {
					t.Fatal("the sampler never ticked after the child died")
				}
				time.Sleep(time.Millisecond)
			}
			s.Reaped(nil)
			if !got.Live || got.Tree != 10<<10 || got.TreeUser != 3<<10 || got.Used != 30<<20 || got.User != 20<<20 || got.Landed != 500 || !got.Foreign {
				t.Fatalf("observation %+v; want the last live sample: tree 10 KiB (user 3 KiB), U 30 MiB (user 20 MiB), 500 landed, foreign", got)
			}
		})
	}
	signal := &fakeSignal{reading: MemReading{Limit: 100 << 20, Used: 30 << 20, User: 20 << 20}}
	var got childObservation
	s := &childSupervisor{proc: fakeProc(t, nil), interval: time.Hour, signal: signal, self: 1, reaped: func(o childObservation) { got = o }}
	s.Started(100)
	s.Reaped(nil)
	if got.Live || got.Used != 0 || got.User != 0 {
		t.Fatalf("observation %+v; want no live sample and no U for a child never seen", got)
	}
}

// OOM cells (sol r1 F2, F3, F8, F12): a rise of the cgroup's oom_kill
// count over the child's life marks the observation killed and a rise of
// its oom count marks the cgroup's own exhaustion (a global OOM raises only
// oom_kill); a zombie outside the group is never foreign, a live process
// outside it is; the observation carries the last live sample (a process
// that appears after it is not seen by the reap); no counter baseline at
// the start attributes no kill.
func TestSupervisorReadsTheOOMCountersAndForeignProcesses(t *testing.T) {
	proc := fakeProc(t, [][4]int{{1, 1, 5, 5}, {100, 100, 10, 12}, {103, 500, -1, 0}})
	signal := &fakeSignal{reading: MemReading{Limit: 100 << 20, Used: 30 << 20, OOMKills: 4, OOMs: 7}}
	var got childObservation
	s := &childSupervisor{proc: proc, interval: time.Hour, signal: signal, self: 1, reaped: func(o childObservation) { got = o }}
	s.Started(100)
	signal.set(func(r *MemReading) { r.OOMKills = 5; r.Used = 90 << 20 })
	s.Reaped(nil)
	if !got.OOMKilled || got.CgroupOOM || got.Used != 30<<20 || got.Foreign {
		t.Fatalf("observation %+v; want a global kill (oom_kill rose, oom did not), the last live sample's U, the zombie not foreign", got)
	}
	// The cgroup's own exhaustion.
	s.Started(100)
	signal.set(func(r *MemReading) { r.OOMKills = 6; r.OOMs = 8 })
	s.Reaped(nil)
	if !got.OOMKilled || !got.CgroupOOM {
		t.Fatalf("observation %+v; want the cgroup's own kill", got)
	}
	// A live process outside the group is foreign; one that appears after the
	// last live sample is not seen by the reap.
	s.Started(100)
	fakeProcAdd(t, proc, [4]int{200, 200, 1, 1})
	s.Reaped(nil)
	if got.Foreign {
		t.Fatalf("observation %+v; want the last live sample, before the process appeared", got)
	}
	s.Started(100)
	s.Reaped(nil)
	if !got.Foreign {
		t.Fatalf("observation %+v; want the live process outside the group foreign", got)
	}
	// No baseline: the counters' rise is not this child's.
	signal.mu.Lock()
	signal.err = errors.New("fork admission: open memory.events: permission denied")
	signal.mu.Unlock()
	s.Started(100)
	signal.mu.Lock()
	signal.err = nil
	signal.reading.OOMKills, signal.reading.OOMs = 9, 9
	signal.mu.Unlock()
	s.Reaped(nil)
	if got.OOMKilled || got.CgroupOOM {
		t.Fatalf("observation %+v; want no kill attributed without a baseline", got)
	}
}

// V2 failure state: a sampler without /proc access reports the observation
// as the rusage floor, flagged unreadable, and the live tree as 0.
func TestSupervisorWithoutProcReportsTheRusageFloor(t *testing.T) {
	signal := &fakeSignal{reading: MemReading{Limit: 100 << 20}}
	var got childObservation
	s := &childSupervisor{proc: filepath.Join(t.TempDir(), "noproc"), interval: time.Hour, signal: signal, self: 1,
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
	s := &childSupervisor{proc: proc, interval: time.Hour, signal: &fakeSignal{}, workdir: workdir, self: 1}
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
	s := &childSupervisor{proc: "/proc", interval: 20 * time.Millisecond, signal: signal, self: os.Getpid(), reaped: func(o childObservation) {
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
