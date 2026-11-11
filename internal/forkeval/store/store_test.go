package store

import (
	"bufio"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"ragflow/internal/pyvalue"
)

// S2: concurrent appends never share an id and never interleave a line.
func TestConcurrentAppends(t *testing.T) {
	now := time.UnixMilli(1731240000500)
	s, _ := testStore(t, now) // a frozen clock: every id comes from the bump rule
	var wg sync.WaitGroup
	ids := make([]string, 32)
	for i := range ids {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			entry := pyvalue.NewDict()
			entry.Set("id", "")
			entry.Set("question", strings.Repeat("q", 4000+i))
			id, err := s.Append(entry)
			if err != nil {
				t.Error(err)
			}
			ids[i] = id
		}(i)
	}
	wg.Wait()
	seen := map[string]bool{}
	for _, id := range ids {
		if seen[id] {
			t.Fatalf("duplicate id %s", id)
		}
		seen[id] = true
	}
	f, err := os.Open(s.cfg.FeedbackPath)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	lines := 0
	for sc.Scan() {
		v, err := pyvalue.JSONLoads(sc.Text(), 8, pyvalue.SurrogatePass)
		if err != nil {
			t.Fatalf("line %d is not one entry: %v", lines, err)
		}
		id, _ := v.(*pyvalue.Dict).Get("id")
		if !seen[id.(string)] {
			t.Fatalf("line id %v not answered", id)
		}
		lines++
	}
	if lines != 32 {
		t.Fatalf("%d lines", lines)
	}
}

// recordingFS records the durable-append steps in order.
type recordingFS struct {
	OSFS
	steps []string
}

func (r *recordingFS) OpenAppend(path string) (File, error) {
	r.steps = append(r.steps, "open")
	return r.OSFS.OpenAppend(path)
}
func (r *recordingFS) Lock(f File) error {
	r.steps = append(r.steps, "flock")
	return r.OSFS.Lock(f)
}
func (r *recordingFS) Write(f File, b []byte) error {
	r.steps = append(r.steps, "write")
	return r.OSFS.Write(f, b)
}
func (r *recordingFS) Sync(f File) error {
	r.steps = append(r.steps, "fsync file")
	return r.OSFS.Sync(f)
}
func (r *recordingFS) SyncDir(dir string) error {
	r.steps = append(r.steps, "fsync dir")
	return r.OSFS.SyncDir(dir)
}

// S3: an append takes the flock, writes, fsyncs the file, then the directory.
func TestAppendIsDurable(t *testing.T) {
	s, _ := testStore(t, time.UnixMilli(1))
	fs := &recordingFS{}
	s.fs = fs
	entry := pyvalue.NewDict()
	entry.Set("id", "")
	if _, err := s.Append(entry); err != nil {
		t.Fatal(err)
	}
	if got := strings.Join(fs.steps, ", "); got != "open, flock, write, fsync file, fsync dir" {
		t.Fatalf("steps %s", got)
	}
	// D6: the clock moving backwards still answers a fresh id.
	s.now = func() time.Time { return time.UnixMilli(0) }
	id, err := s.Append(pyvalue.NewDict())
	if err != nil || id != "fb-2" {
		t.Fatalf("id %s %v", id, err)
	}
}

// S8: the managed file name is the fork's sanitised id; the write leaves no
// temp file and holds the lock file.
func TestManagedPathAndWrite(t *testing.T) {
	for id, want := range map[string]string{"../x": "x.json", "": "unknown.json", "a b/c-d_é": "abc-d_é.json", "..": "unknown.json"} {
		if got := filepath.Base((&Store{}).ManagedPath(id)); got != want {
			t.Errorf("%q: %s, want %s", id, got, want)
		}
	}
	s, _ := testStore(t, time.UnixMilli(1))
	c := pyvalue.NewDict()
	c.Set("question", "Q")
	if err := s.WriteManaged("../x", []any{c}); err != nil {
		t.Fatal(err)
	}
	entries, _ := os.ReadDir(s.cfg.GoldSetDir)
	var names []string
	for _, e := range entries {
		names = append(names, e.Name())
	}
	if strings.Join(names, ",") != "x.json,x.lock" {
		t.Fatalf("gold_sets holds %v", names)
	}
	raw, _ := os.ReadFile(filepath.Join(s.cfg.GoldSetDir, "x.json"))
	if string(raw) != `{"dataset_id": "../x", "cases": [{"question": "Q"}]}` {
		t.Fatalf("written %s", raw)
	}
	// A lone surrogate cannot be written: refused, the file unchanged.
	bad := pyvalue.NewDict()
	bad.Set("question", "\xed\xa0\x80")
	if err := s.WriteManaged("../x", []any{bad}); err == nil {
		t.Fatal("a lone surrogate was written")
	}
	if again, _ := os.ReadFile(filepath.Join(s.cfg.GoldSetDir, "x.json")); string(again) != string(raw) {
		t.Fatal("the refused write changed the file")
	}
}

func run(status string) *pyvalue.Dict {
	r := pyvalue.NewDict()
	r.Set("status", status)
	return r
}

// S10: runs are per user (never the auth tenant ""), and a run found running
// at start-up becomes an error.
func TestRunsPerUserAndSweep(t *testing.T) {
	s, _ := testStore(t, time.Unix(100, 0))
	for _, user := range []string{"u1", "u2"} {
		user := user
		if err := s.UpdateRun(testDS, user, RunCoverage, "tcm", func(*pyvalue.Dict) *pyvalue.Dict {
			r := run("running")
			r.Set("user_id", user)
			return r
		}); err != nil {
			t.Fatal(err)
		}
	}
	if err := s.UpdateRun(testDS, "u1", RunEvaluation, "retrieval", func(*pyvalue.Dict) *pyvalue.Dict { return run("done") }); err != nil {
		t.Fatal(err)
	}
	runs, err := s.ReadRuns(testDS, "u2")
	if err != nil {
		t.Fatal(err)
	}
	if got := pyvalue.JSONDumps(runs); got != `{"coverage": {"tcm": {"status": "running", "user_id": "u2"}}}` {
		t.Fatalf("u2 runs %s", got)
	}
	if s.RunPath(testDS, "u1") == s.RunPath(testDS, "") {
		t.Fatal("a user's runs share the empty user's file")
	}
	n, err := s.SweepInterrupted()
	if err != nil || n != 2 {
		t.Fatalf("swept %d %v", n, err)
	}
	runs, _ = s.ReadRuns(testDS, "u1")
	if got := pyvalue.JSONDumps(runs); got != `{"coverage": {"tcm": {"status": "error", "user_id": "u1", "error": "interrupted by a server restart", "finished_at": 100.0}}, "evaluation": {"retrieval": {"status": "done"}}}` {
		t.Fatalf("u1 after the sweep %s", got)
	}
}

// S11: three runs of one user and dataset updated concurrently, each
// checkpointing then finishing: every entry ends in its own final state.
func TestConcurrentRunUpdatesKeepSiblings(t *testing.T) {
	s, _ := testStore(t, time.Unix(1, 0))
	jobs := []struct{ kind, key string }{{RunCoverage, "a"}, {RunCoverage, "b"}, {RunEvaluation, "retrieval"}}
	var wg sync.WaitGroup
	for _, j := range jobs {
		wg.Add(1)
		go func(kind, key string) {
			defer wg.Done()
			for step := 0; step < 20; step++ {
				step := step
				if err := s.UpdateRun(testDS, "u1", kind, key, func(cur *pyvalue.Dict) *pyvalue.Dict {
					r := run("running")
					r.Set("done", int64ToBig(step))
					if step == 19 {
						r.Set("status", "done")
					}
					return r
				}); err != nil {
					t.Error(err)
				}
			}
		}(j.kind, j.key)
	}
	wg.Wait()
	runs, err := s.ReadRuns(testDS, "u1")
	if err != nil {
		t.Fatal(err)
	}
	want := `{"coverage": {"a": {"status": "done", "done": 19}, "b": {"status": "done", "done": 19}}, "evaluation": {"retrieval": {"status": "done", "done": 19}}}`
	got := pyvalue.JSONDumps(runs)
	// The coverage keys may be created in either order.
	alt := strings.Replace(want, `"a": {"status": "done", "done": 19}, "b": {"status": "done", "done": 19}`,
		`"b": {"status": "done", "done": 19}, "a": {"status": "done", "done": 19}`, 1)
	if got != want && got != alt && !sameRuns(got, want) {
		t.Fatalf("runs %s", got)
	}
}

func int64ToBig(n int) any { return bigInt(int64(n)) }

// sameRuns accepts the evaluation group created before the coverage one.
func sameRuns(got, want string) bool {
	for _, perm := range []string{
		`{"evaluation": {"retrieval": {"status": "done", "done": 19}}, "coverage": {"a": {"status": "done", "done": 19}, "b": {"status": "done", "done": 19}}}`,
		`{"evaluation": {"retrieval": {"status": "done", "done": 19}}, "coverage": {"b": {"status": "done", "done": 19}, "a": {"status": "done", "done": 19}}}`,
		`{"coverage": {"a": {"status": "done", "done": 19}, "b": {"status": "done", "done": 19}}, "evaluation": {"retrieval": {"status": "done", "done": 19}}}`,
		`{"coverage": {"b": {"status": "done", "done": 19}, "a": {"status": "done", "done": 19}}, "evaluation": {"retrieval": {"status": "done", "done": 19}}}`,
	} {
		if got == perm {
			return true
		}
	}
	_ = want
	return false
}

// failingSyncDir fails the directory fsync and nothing else, counting calls.
type failingSyncDir struct {
	OSFS
	calls int
}

func (f *failingSyncDir) SyncDir(string) error {
	f.calls++
	return errors.New("dir fsync failed")
}

// review r1 #3: once the rename succeeded the file is committed; a failed
// directory fsync is logged, not returned, for every replace writer.
func TestReplaceCommitsDespiteADirFsyncFailure(t *testing.T) {
	s, _ := testStore(t, time.UnixMilli(1))
	fs := &failingSyncDir{}
	s.fs = fs
	r := pyvalue.NewDict()
	r.Set("candidate_key", "k")
	if err := s.WriteArtifactRecords("ds-1", []*pyvalue.Dict{r}); err != nil {
		t.Fatalf("S4: %v", err)
	}
	if err := s.WriteABResult("ds-1", r); err != nil {
		t.Fatalf("S5: %v", err)
	}
	if err := s.WriteManaged("ds-1", []any{}); err != nil {
		t.Fatalf("managed: %v", err)
	}
	for _, p := range []string{filepath.Join(s.cfg.ArtifactGoldDir, "ds-1.json"),
		filepath.Join(s.cfg.ArtifactGoldDir, "ds-1.abtest.json"), filepath.Join(s.cfg.GoldSetDir, "ds-1.json")} {
		if _, err := os.Stat(p); err != nil {
			t.Errorf("%s not committed: %v", p, err)
		}
	}
	if fs.calls != 3 {
		t.Errorf("directory fsync attempted %d times, want 3 (one per replace)", fs.calls)
	}
}
