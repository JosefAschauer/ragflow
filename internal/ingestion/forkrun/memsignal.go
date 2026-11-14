package forkrun

import (
	"bytes"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"

	"go.uber.org/zap"

	"ragflow/internal/common"
)

// MemSignal is what the child admission reads before every decision: the
// cgroup the ingestor runs in (p5_u2_fewer_workers_design.md v3.2, A1).
type MemSignal interface {
	Read() (MemReading, error)
}

// MemReading is one read of the signal: Limit is memory.max, Used the
// cgroup's non-reclaimable use (the sum of the memory.stat keys of
// nonReclaimableKeys present on this kernel; shmem carries the sidecar's
// tmpfs copies), TmpAvail the bytes free on /tmp, Tasks the cgroup's
// pids.current (every thread of every process in the cgroup), OOMKills the
// oom_kill count of memory.events (a child's kill is a rise across its life)
// and OOMs its oom count (the cgroup's own exhaustion, which a global OOM does
// not raise; a kill is a refusal only with it, sol r1 F2), HostAvail the host's MemAvailable of /proc/meminfo (the container reads
// the host's value; operator decision 2026-11-12 after a global OOM killed a
// child while the cgroup sat at a third of its limit).
type MemReading struct {
	Limit, Used, TmpAvail, Tasks, OOMKills, OOMs, HostAvail int64
	// User is the anon + shmem part of Used: what processes and tmpfs files
	// hold, without the kernel's own classes (the binding term U − tree ≤
	// floor of a kill is read on it, sol r2 R2-1: kernel classes are in no
	// tree).
	User int64
}

// Headroom is what the admission has for new reservations: the cgroup's
// L - U or the host's MemAvailable, whichever is smaller.
func (r MemReading) Headroom() int64 { return min(r.Limit-r.Used, r.HostAvail) }

// nonReclaimableKeys are the memory.stat keys the admission sums as U; a
// kernel without one of them (5.15 has percpu and no vmalloc) contributes
// the keys it has.
var nonReclaimableKeys = []string{"anon", "shmem", "kernel_stack", "pagetables", "percpu", "sock", "slab_unreclaimable", "vmalloc"}

// cgroupSignal reads the cgroup v2 files under root (/sys/fs/cgroup, the
// container's own cgroup; a read-only mount suffices), statfs of tmp and
// MemAvailable of meminfo (/proc/meminfo).
type cgroupSignal struct {
	root, tmp, meminfo string
}

// newCgroupSignal checks the signal once: memory.max must hold a limit (a
// cgroup without one, "max", refuses to start rather than defaulting to the
// host's total on a host that runs production too), memory.stat must carry
// at least one of the keys, pids.current, memory.events, the tmp
// filesystem and meminfo's MemAvailable must be readable. Every error names
// the path.
func newCgroupSignal(root, tmp, meminfo string) (*cgroupSignal, error) {
	s := &cgroupSignal{root: root, tmp: tmp, meminfo: meminfo}
	reading, keys, err := s.read()
	if err != nil {
		return nil, err
	}
	common.Info("fork admission: cgroup memory signal", zap.String("root", root), zap.Int64("limit", reading.Limit),
		zap.Int64("used", reading.Used), zap.Strings("keys", keys), zap.String("tmp", tmp), zap.Int64("tmp_avail", reading.TmpAvail),
		zap.String("meminfo", meminfo), zap.Int64("host_avail", reading.HostAvail))
	return s, nil
}

func (s *cgroupSignal) Read() (MemReading, error) {
	reading, _, err := s.read()
	return reading, err
}

// read reads the four files and returns the keys memory.stat had.
func (s *cgroupSignal) read() (MemReading, []string, error) {
	var reading MemReading
	var err error
	if reading.Limit, err = readCgroupLimit(filepath.Join(s.root, "memory.max")); err != nil {
		return reading, nil, err
	}
	keys, used, user, err := readCgroupStat(filepath.Join(s.root, "memory.stat"))
	if err != nil {
		return reading, nil, err
	}
	reading.Used, reading.User = used, user
	if reading.Tasks, err = readCgroupCount(filepath.Join(s.root, "pids.current")); err != nil {
		return reading, nil, err
	}
	if reading.OOMKills, err = readCgroupEvent(filepath.Join(s.root, "memory.events"), "oom_kill"); err != nil {
		return reading, nil, err
	}
	if reading.OOMs, err = readCgroupEvent(filepath.Join(s.root, "memory.events"), "oom"); err != nil {
		return reading, nil, err
	}
	var fs syscall.Statfs_t
	if err := syscall.Statfs(s.tmp, &fs); err != nil {
		return reading, nil, fmt.Errorf("fork admission: statfs %s: %w", s.tmp, err)
	}
	reading.TmpAvail = int64(fs.Bavail) * fs.Bsize
	if reading.HostAvail, err = readMemAvailable(s.meminfo); err != nil {
		return reading, nil, err
	}
	return reading, keys, nil
}

// readMemAvailable is MemAvailable of a /proc/meminfo in bytes.
func readMemAvailable(path string) (int64, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return 0, fmt.Errorf("fork admission: %w", err)
	}
	for _, line := range bytes.Split(data, []byte("\n")) {
		fields := strings.Fields(string(line))
		if len(fields) < 2 || fields[0] != "MemAvailable:" {
			continue
		}
		n, err := strconv.ParseInt(fields[1], 10, 64)
		if err != nil || n < 0 {
			return 0, fmt.Errorf("fork admission: %s: MemAvailable is not a count: %q", path, fields[1])
		}
		return n << 10, nil
	}
	return 0, fmt.Errorf("fork admission: %s: no MemAvailable line", path)
}

// errNoCgroupLimit is memory.max holding "max": no limit to admit against.
var errNoCgroupLimit = errors.New("the admission needs a cgroup memory limit")

func readCgroupLimit(path string) (int64, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return 0, fmt.Errorf("fork admission: %w", err)
	}
	text := strings.TrimSpace(string(data))
	if text == "max" {
		return 0, fmt.Errorf("fork admission: %s: %w", path, errNoCgroupLimit)
	}
	limit, err := strconv.ParseInt(text, 10, 64)
	if err != nil || limit <= 0 {
		return 0, fmt.Errorf("fork admission: %s: not a byte count: %q", path, text)
	}
	return limit, nil
}

func readCgroupCount(path string) (int64, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return 0, fmt.Errorf("fork admission: %w", err)
	}
	n, err := strconv.ParseInt(strings.TrimSpace(string(data)), 10, 64)
	if err != nil || n < 0 {
		return 0, fmt.Errorf("fork admission: %s: not a count: %q", path, strings.TrimSpace(string(data)))
	}
	return n, nil
}

// readCgroupEvent is the count of one key of memory.events.
func readCgroupEvent(path, key string) (int64, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return 0, fmt.Errorf("fork admission: %w", err)
	}
	for _, line := range bytes.Split(data, []byte("\n")) {
		k, value, ok := strings.Cut(strings.TrimSpace(string(line)), " ")
		if !ok || k != key {
			continue
		}
		n, err := strconv.ParseInt(value, 10, 64)
		if err != nil || n < 0 {
			return 0, fmt.Errorf("fork admission: %s: %s is not a count: %q", path, key, value)
		}
		return n, nil
	}
	return 0, fmt.Errorf("fork admission: %s: no %s line", path, key)
}

// readCgroupStat sums the non-reclaimable keys memory.stat carries (and
// anon + shmem of them as the user part) and returns them in the file's
// order; none present, or a present key without a byte count, is an error
// naming the path.
func readCgroupStat(path string) ([]string, int64, int64, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, 0, 0, fmt.Errorf("fork admission: %w", err)
	}
	var keys []string
	var sum, user int64
	for _, line := range bytes.Split(data, []byte("\n")) {
		key, value, ok := strings.Cut(strings.TrimSpace(string(line)), " ")
		if !ok || !nonReclaimable(key) {
			continue
		}
		n, err := strconv.ParseInt(value, 10, 64)
		if err != nil || n < 0 {
			return nil, 0, 0, fmt.Errorf("fork admission: %s: %s is not a byte count: %q", path, key, value)
		}
		keys = append(keys, key)
		sum += n
		if key == "anon" || key == "shmem" {
			user += n
		}
	}
	if len(keys) == 0 {
		return nil, 0, 0, fmt.Errorf("fork admission: %s: none of %v present", path, nonReclaimableKeys)
	}
	return keys, sum, user, nil
}

func nonReclaimable(key string) bool {
	for _, k := range nonReclaimableKeys {
		if k == key {
			return true
		}
	}
	return false
}
