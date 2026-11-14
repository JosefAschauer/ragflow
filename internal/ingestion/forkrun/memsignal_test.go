package forkrun

import (
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// Pins of the cgroup signal (p5_u2_fewer_workers_design.md v3.2 V1): every
// file missing, "max", a parse error and an absent key, each naming the path;
// the present keys are summed.

// fakeCgroup writes a cgroup root with the given memory.max, memory.stat and
// pids.current contents ("" leaves the file out) and returns it.
func fakeCgroup(t *testing.T, limit, stat, pids string) string {
	t.Helper()
	return fakeCgroupEvents(t, limit, stat, pids, "low 0\nhigh 0\nmax 3\noom 0\noom_kill 2\n")
}

// labMeminfo is /proc/meminfo as the container reads it: the host's values.
const labMeminfo = "MemTotal:       65511652 kB\nMemFree:         1234567 kB\nMemAvailable:   19114680 kB\nBuffers:          123456 kB\n"

// fakeMeminfo writes a meminfo with body ("" leaves it out) and returns its path.
func fakeMeminfo(t *testing.T, body string) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "meminfo")
	if body != "" {
		if err := os.WriteFile(path, []byte(body), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	return path
}

// fakeCgroupEvents is fakeCgroup with the memory.events contents.
func fakeCgroupEvents(t *testing.T, limit, stat, pids, events string) string {
	t.Helper()
	root := t.TempDir()
	for name, body := range map[string]string{"memory.max": limit, "memory.stat": stat, "pids.current": pids, "memory.events": events} {
		if body == "" {
			continue
		}
		if err := os.WriteFile(filepath.Join(root, name), []byte(body), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	return root
}

// labStat is memory.stat as the lab's 5.15 kernel writes it: percpu present,
// vmalloc absent, reclaimable keys in between.
const labStat = "anon 1000\nfile 500000\nkernel_stack 10\npagetables 20\npercpu 30\nsock 40\nshmem 2000\nfile_mapped 7\nslab_reclaimable 99\nslab_unreclaimable 50\n"

// V1 present keys summed: U is anon + shmem + kernel_stack + pagetables +
// percpu + sock + slab_unreclaimable, never file or slab_reclaimable; the
// absent vmalloc contributes nothing; L, pids.current and /tmp are read.
func TestCgroupSignalSumsThePresentKeys(t *testing.T) {
	root := fakeCgroup(t, "21474836480\n", labStat, "17\n")
	signal, err := newCgroupSignal(root, t.TempDir(), fakeMeminfo(t, labMeminfo))
	if err != nil {
		t.Fatal(err)
	}
	got, err := signal.Read()
	if err != nil {
		t.Fatal(err)
	}
	if got.Limit != 21474836480 || got.Used != 1000+2000+10+20+30+40+50 || got.User != 1000+2000 || got.Tasks != 17 || got.TmpAvail <= 0 || got.OOMKills != 2 || got.HostAvail != 19114680<<10 {
		t.Fatalf("reading %+v; want L 21474836480, U 3150, user 3000 (anon + shmem), tasks 17, tmp available, 2 oom kills, host MemAvailable 19114680 kB", got)
	}
	if got.Headroom() != got.HostAvail {
		t.Fatalf("headroom %d; want the host's %d (tighter than L - U)", got.Headroom(), got.HostAvail)
	}
}

// V1 failure states: each file missing, memory.max "max", a memory.max that
// is no byte count, a memory.stat value that is none, no key present, a tmp
// path that cannot be statfs'd: the start-up check fails naming the path,
// nothing defaults.
func TestCgroupSignalFailsClosedNamingThePath(t *testing.T) {
	tmp := t.TempDir()
	for name, c := range map[string]struct {
		limit, stat, pids, tmp string
		want                   string
	}{
		"memory.max missing":   {"", labStat, "1\n", tmp, "memory.max"},
		"memory.stat missing":  {"1024\n", "", "1\n", tmp, "memory.stat"},
		"pids.current missing": {"1024\n", labStat, "", tmp, "pids.current"},
		"no limit":             {"max\n", labStat, "1\n", tmp, "memory.max: " + errNoCgroupLimit.Error()},
		"limit not a count":    {"lots\n", labStat, "1\n", tmp, "memory.max: not a byte count"},
		"stat value not bytes": {"1024\n", "anon many\nshmem 1\n", "1\n", tmp, "memory.stat: anon is not a byte count"},
		"no key present":       {"1024\n", "file 1\nslab_reclaimable 2\n", "1\n", tmp, "memory.stat: none of"},
		"pids not a count":     {"1024\n", labStat, "x\n", tmp, "pids.current: not a count"},
		"tmp missing":          {"1024\n", labStat, "1\n", filepath.Join(tmp, "nowhere"), "statfs " + filepath.Join(tmp, "nowhere")},
		"events missing":       {"1024\n", labStat, "1\n", tmp, "memory.events"},
		"events without kills": {"1024\n", labStat, "1\n", tmp, "memory.events: no oom_kill line"},
	} {
		t.Run(name, func(t *testing.T) {
			events := "oom 0\noom_kill 0\n"
			switch name {
			case "events missing":
				events = ""
			case "events without kills":
				events = "oom 0\n"
			}
			root := fakeCgroupEvents(t, c.limit, c.stat, c.pids, events)
			signal, err := newCgroupSignal(root, c.tmp, fakeMeminfo(t, labMeminfo))
			if err == nil || signal != nil || !strings.Contains(err.Error(), c.want) {
				t.Fatalf("err = %v; want one naming %q", err, c.want)
			}
			if name == "no limit" && !errors.Is(err, errNoCgroupLimit) {
				t.Fatalf("err = %v; want errNoCgroupLimit", err)
			}
		})
	}
}

// V1 a read after start-up that fails returns the error (the admission keeps
// its waiter queued and re-reads on the clock); the file's removal is named.
func TestCgroupSignalReadErrorNamesThePath(t *testing.T) {
	root := fakeCgroup(t, "1024\n", labStat, "1\n")
	signal, err := newCgroupSignal(root, t.TempDir(), fakeMeminfo(t, labMeminfo))
	if err != nil {
		t.Fatal(err)
	}
	if err := os.Remove(filepath.Join(root, "memory.stat")); err != nil {
		t.Fatal(err)
	}
	if _, err := signal.Read(); err == nil || !strings.Contains(err.Error(), "memory.stat") {
		t.Fatalf("err = %v; want one naming memory.stat", err)
	}
}

// V1 the builder's own cgroup (docker --memory) reads as a limit with a
// positive U; skipped where the test runs without a cgroup v2 limit.
func TestCgroupSignalReadsTheRealCgroup(t *testing.T) {
	if _, err := os.Stat("/sys/fs/cgroup/memory.max"); err != nil {
		t.Skip("no cgroup v2 memory.max")
	}
	signal, err := newCgroupSignal("/sys/fs/cgroup", "/tmp", "/proc/meminfo")
	if errors.Is(err, errNoCgroupLimit) {
		t.Skip("no cgroup memory limit here")
	}
	if err != nil {
		t.Fatal(err)
	}
	got, err := signal.Read()
	if err != nil || got.Limit <= 0 || got.Used <= 0 || got.Tasks <= 0 || got.TmpAvail <= 0 || got.HostAvail <= 0 {
		t.Fatalf("reading %+v, %v", got, err)
	}
}

// V6 host signal: meminfo missing, without a MemAvailable line, or with one
// that is no count fails naming the path; a read error after start-up is
// returned like any cgroup file's.
func TestCgroupSignalReadsTheHostMemAvailable(t *testing.T) {
	for name, c := range map[string]struct{ body, want string }{
		"missing":     {"", "meminfo"},
		"no line":     {"MemTotal: 1 kB\nMemFree: 1 kB\n", "no MemAvailable line"},
		"not a count": {"MemAvailable: lots kB\n", "MemAvailable is not a count"},
	} {
		t.Run(name, func(t *testing.T) {
			root := fakeCgroup(t, "1024\n", labStat, "1\n")
			signal, err := newCgroupSignal(root, t.TempDir(), fakeMeminfo(t, c.body))
			if err == nil || signal != nil || !strings.Contains(err.Error(), c.want) {
				t.Fatalf("err = %v; want one naming %q", err, c.want)
			}
		})
	}
	root := fakeCgroup(t, "1024\n", labStat, "1\n")
	meminfo := fakeMeminfo(t, labMeminfo)
	signal, err := newCgroupSignal(root, t.TempDir(), meminfo)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.Remove(meminfo); err != nil {
		t.Fatal(err)
	}
	if _, err := signal.Read(); err == nil || !strings.Contains(err.Error(), "meminfo") {
		t.Fatalf("err = %v; want one naming meminfo", err)
	}
}
