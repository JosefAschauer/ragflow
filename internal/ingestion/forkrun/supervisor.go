package forkrun

import (
	"bytes"
	"io/fs"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"

	"go.uber.org/zap"

	"ragflow/internal/common"
)

// childSupervisor observes one sidecar child's process tree from Started to
// Reaped (p5_u2_fewer_workers_design.md v3.2, 3.2 and 3.4): every interval it
// samples the child's process group (every /proc/<p> whose pgid is the
// child's pid: the child, its render grandchild, any program it started),
// summing VmRSS (the live tree, for the reservation's remaining growth) and
// VmHWM (the kernel-kept peak per member, for the observation) and RssAnon +
// RssShmem (the tree's part of the cgroup's anon + shmem), the bytes
// landed in the call's Docling workdir, and the signal's U and oom_kill
// count. The tree peak is max(rusage Maxrss of the child, the largest
// sampled Σ VmHWM). One per call; the admission builds it and reads it under
// its own mutex.
type childSupervisor struct {
	proc     string
	interval time.Duration
	signal   MemSignal
	workdir  string
	reaped   func(childObservation)
	// self is this process's pid (the foreign count leaves it out).
	self int

	mu sync.Mutex
	// pid is the child (0 before Started); tree, treeUser and landed are
	// the latest live sample, hwm the largest Σ VmHWM sampled, members the
	// most members one sample saw, used and user the signal's U and its anon
	// + shmem at the last live sample, oomKills its oom_kill count at Started
	// and at the last sample, samples the count, unreadable whether a sample
	// could not read /proc.
	pid               int
	tree, treeUser    int64
	landed            int64
	hwm               int64
	members, samples  int
	used, user        int64
	oomAtStart, oom   int64
	oomsAtStart, ooms int64
	// baseline is whether Started read the counters: without it no kill is
	// attributed to this child (sol r1 F12).
	baseline   bool
	unreadable bool
	// seenLive is whether a sample saw a live group member since Started (the
	// R2-3 condition's terms exist only then).
	seenLive bool
	// foreign is whether the last live sample saw a live (non-zombie)
	// process in the container outside this process and the child's group.
	foreign    bool
	stop, done chan struct{}
	last       *childObservation
}

// childObservation is what Reaped reports: the tree peak with its two
// sources, the members and samples seen, how the child ended, whether the
// cgroup's oom_kill count rose over its life, and the signal's U, its anon
// + shmem, the tree, its anon + shmem and the workdir bytes at the last live
// sample before the reap (the R2-3 condition's terms).
type childObservation struct {
	Pid               int
	Peak, Rusage, HWM int64
	Members, Samples  int
	Exited            bool
	ExitCode          int
	// OOMKilled is a rise of the cgroup's oom_kill count (any OOM killer),
	// CgroupOOM a rise of its oom count (the cgroup's own limit).
	OOMKilled, CgroupOOM bool
	Used, Tree           int64
	User, TreeUser       int64
	Landed               int64
	Foreign              bool
	Unreadable           bool
	// Live is whether a sample saw a live group member: without one the
	// terms above are not the child's.
	Live                bool
	StartedAt, ReapedAt time.Time
}

// Started begins the sampler.
func (s *childSupervisor) Started(pid int) {
	stop, done := make(chan struct{}), make(chan struct{})
	s.mu.Lock()
	s.pid = pid
	s.stop, s.done = stop, done
	s.baseline, s.seenLive = false, false
	if reading, err := s.signal.Read(); err == nil {
		s.oomAtStart, s.oom, s.oomsAtStart, s.ooms = reading.OOMKills, reading.OOMKills, reading.OOMs, reading.OOMs
		s.baseline = true
	} else {
		common.Warn("fork admission: no counter baseline at the child's start; no kill will be attributed to it",
			zap.Int("pid", pid), zap.Error(err))
	}
	s.mu.Unlock()
	s.sample()
	go func() {
		defer close(done)
		ticker := time.NewTicker(s.interval)
		defer ticker.Stop()
		for {
			select {
			case <-stop:
				return
			case <-ticker.C:
				s.sample()
			}
		}
	}()
}

// Reaped stops the sampler and reports the observation: the last live
// sample's tree, U and foreign finding (never a post-exit sample, sol r1
// F8) with the counters read now.
func (s *childSupervisor) Reaped(state *os.ProcessState) {
	s.mu.Lock()
	stop, done := s.stop, s.done
	s.stop, s.done = nil, nil
	s.mu.Unlock()
	if stop != nil {
		close(stop)
		<-done
	}
	var final MemReading
	finalErr := error(nil)
	if s.signal != nil {
		final, finalErr = s.signal.Read()
	}
	s.mu.Lock()
	if finalErr == nil && s.signal != nil {
		s.oom, s.ooms = final.OOMKills, final.OOMs
	}
	obs := childObservation{Pid: s.pid, HWM: s.hwm, Members: s.members, Samples: s.samples, Used: s.used, Tree: s.tree,
		User: s.user, TreeUser: s.treeUser, Foreign: s.foreign, Unreadable: s.unreadable, Live: s.seenLive, Landed: s.landed, OOMKilled: s.baseline && s.oom > s.oomAtStart,
		CgroupOOM: s.baseline && s.ooms > s.oomsAtStart, ReapedAt: time.Now()}
	s.mu.Unlock()
	if state != nil {
		obs.Exited, obs.ExitCode = state.Exited(), state.ExitCode()
		if usage, ok := state.SysUsage().(*syscall.Rusage); ok {
			obs.Rusage = usage.Maxrss << 10 // KiB on Linux
		}
	}
	obs.Peak = max(obs.Rusage, obs.HWM)
	s.mu.Lock()
	s.last = &obs
	s.mu.Unlock()
	if s.reaped != nil {
		s.reaped(obs)
	}
}

// observation is what Reaped reported (nil before the reap).
func (s *childSupervisor) observation() *childObservation {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.last
}

// live is the latest sample: the tree's Σ VmRSS and the workdir bytes landed.
func (s *childSupervisor) live() (tree, landed int64) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.tree, s.landed
}

// sample reads the group once. Tree, U, foreign and the workdir bytes are
// published only from a sample that saw a live group member: a tick after
// the child died and before Reaped stopped the sampler keeps the last live
// sample's terms (sol r2 R2-3).
func (s *childSupervisor) sample() {
	s.mu.Lock()
	pid, proc, workdir := s.pid, s.proc, s.workdir
	s.mu.Unlock()
	if pid == 0 {
		return
	}
	g, err := processGroup(proc, pid)
	foreign := foreignProcesses(proc, s.self, pid)
	var landed int64
	if workdir != "" {
		landed = dirBytes(workdir)
	}
	var reading MemReading
	readErr := error(nil)
	if s.signal != nil {
		reading, readErr = s.signal.Read()
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	s.samples++
	if err != nil {
		if !s.unreadable {
			common.Warn("fork admission: the child's process group is unreadable; the observation is the rusage floor",
				zap.Int("pid", pid), zap.String("proc", proc), zap.Error(err))
		}
		s.unreadable = true
	} else {
		s.members = max(s.members, g.members)
		s.hwm = max(s.hwm, g.hwm)
	}
	if readErr == nil && s.signal != nil {
		s.oom, s.ooms = reading.OOMKills, reading.OOMs
	}
	if err != nil || g.live == 0 {
		return
	}
	s.seenLive = true
	s.tree, s.treeUser, s.landed = g.rss, g.user, landed
	if readErr == nil && s.signal != nil {
		s.used, s.user = reading.Used, reading.User
	}
	s.foreign = foreign > 0
}

// foreignProcesses counts the live (non-zombie, non-dead) processes of proc
// other than self and the process group of group (0: no group). Zombies
// hold no memory and are never foreign (sol r1 F3); an unreadable proc
// counts none.
func foreignProcesses(proc string, self, group int) int64 {
	entries, err := os.ReadDir(proc)
	if err != nil {
		return 0
	}
	var n int64
	for _, e := range entries {
		p := e.Name()
		if !e.IsDir() || p == "" || p[0] < '0' || p[0] > '9' {
			continue
		}
		pid, err := strconv.Atoi(p)
		if err != nil || pid == self {
			continue
		}
		stat, err := os.ReadFile(filepath.Join(proc, p, "stat"))
		if err != nil {
			continue
		}
		end := bytes.LastIndexByte(stat, ')')
		if end < 0 {
			continue
		}
		fields := strings.Fields(string(stat[end+1:]))
		if len(fields) < 3 || fields[0] == "Z" || fields[0] == "X" {
			continue
		}
		if group != 0 && fields[2] == strconv.Itoa(group) {
			continue
		}
		n++
	}
	return n
}

// groupSample is one sample of a process group: Σ VmRSS, Σ VmHWM, Σ RssAnon +
// RssShmem, the members and the live (non-zombie, non-dead) members.
type groupSample struct {
	rss, hwm, user int64
	members, live  int
}

// processGroup sums VmRSS, VmHWM and RssAnon + RssShmem over the processes
// of proc whose process group is pid and counts them; a member without the
// lines (a zombie) counts and contributes nothing, and is not live. The
// error is proc itself being unreadable.
func processGroup(proc string, pid int) (g groupSample, err error) {
	entries, err := os.ReadDir(proc)
	if err != nil {
		return g, err
	}
	group := strconv.Itoa(pid)
	for _, e := range entries {
		p := e.Name()
		if !e.IsDir() || p == "" || p[0] < '0' || p[0] > '9' {
			continue
		}
		stat, err := os.ReadFile(filepath.Join(proc, p, "stat"))
		if err != nil {
			continue // gone since the listing
		}
		// pid (comm) state ppid pgrp ...: the comm may hold spaces and parens.
		end := bytes.LastIndexByte(stat, ')')
		if end < 0 {
			continue
		}
		fields := strings.Fields(string(stat[end+1:]))
		if len(fields) < 3 || fields[2] != group {
			continue
		}
		g.members++
		if fields[0] != "Z" && fields[0] != "X" {
			g.live++
		}
		status, err := os.ReadFile(filepath.Join(proc, p, "status"))
		if err != nil {
			continue
		}
		g.rss += statusKiB(status, "VmRSS:")
		g.hwm += statusKiB(status, "VmHWM:")
		g.user += statusKiB(status, "RssAnon:") + statusKiB(status, "RssShmem:")
	}
	return g, nil
}

// statusKiB is one "Vm...:\t<n> kB" line of /proc/<p>/status in bytes (0
// when absent).
func statusKiB(status []byte, key string) int64 {
	for _, line := range bytes.Split(status, []byte("\n")) {
		if !bytes.HasPrefix(line, []byte(key)) {
			continue
		}
		fields := strings.Fields(string(line[len(key):]))
		if len(fields) == 0 {
			return 0
		}
		n, err := strconv.ParseInt(fields[0], 10, 64)
		if err != nil {
			return 0
		}
		return n << 10
	}
	return 0
}

// dirBytes is the size of the regular files under dir (0 when it does not
// exist yet).
func dirBytes(dir string) int64 {
	var total int64
	_ = filepath.WalkDir(dir, func(_ string, d fs.DirEntry, err error) error {
		if err != nil || d.IsDir() {
			return nil
		}
		if info, err := d.Info(); err == nil && info.Mode().IsRegular() {
			total += info.Size()
		}
		return nil
	})
	return total
}
