package abstain

import (
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"

	"ragflow/internal/forkeval/py"
	"ragflow/internal/forkeval/store"
	"ragflow/internal/pyvalue"
	"ragflow/internal/server/config"
)

func testStore(t *testing.T) (*store.Store, string) {
	t.Helper()
	root := t.TempDir()
	dir := filepath.Join(root, "artifact_gold")
	cfg := config.ForkEvalStoreConfig{Dir: root, FeedbackPath: filepath.Join(root, "fb.jsonl"),
		GoldSetDir: filepath.Join(root, "gold_sets"), ArtifactGoldDir: dir, RunsDir: filepath.Join(root, "eval_runs")}
	return store.New(cfg, nil, nil), dir
}

func cellsOf(t *testing.T, section string) []*pyvalue.Dict {
	t.Helper()
	raw, err := os.ReadFile("testdata/write_goldens.json")
	if err != nil {
		t.Fatal(err)
	}
	v, _ := loads(t, string(raw)).(*pyvalue.Dict).Get(section)
	var out []*pyvalue.Dict
	for _, c := range v.([]any) {
		out = append(out, c.(*pyvalue.Dict))
	}
	return out
}

func str(d *pyvalue.Dict, key string) string { v, _ := d.Get(key); return v.(string) }

// AX-22, AB-7, AB-7b (WP9 U11e): the S4 and S5 files are byte-equal to what
// the vendored _write_records_unlocked and save_ab_result (clock frozen at
// microsecond 0 and 123456) leave on disk (testdata/write_goldens.json, lab
// image): indent 2, ensure_ascii off, keyless and non-dict records dropped,
// NaN/Infinity by name, 1.0 kept, a big int, model_id as typed, the
// isoformat with and without the fraction, mode 0600.
func TestWritesAreTheForks(t *testing.T) {
	st, dir := testStore(t)
	for _, c := range cellsOf(t, "records") {
		var records []*pyvalue.Dict
		for _, r := range loads(t, str(c, "records")).([]any) {
			if d, ok := r.(*pyvalue.Dict); ok {
				records = append(records, d)
			}
		}
		if err := st.WriteArtifactRecords(str(c, "dataset_id"), records); err != nil {
			t.Fatal(err)
		}
		path, _ := st.ArtifactPath(str(c, "dataset_id"))
		checkFile(t, path, str(c, "file"), str(c, "mode"))
	}
	for _, c := range cellsOf(t, "ab") {
		micro, _ := c.Get("unix_micro")
		payload := ABPayload(str(c, "dataset_id"), str(c, "model_id"), time.UnixMicro(asInt64(micro)),
			loads(t, str(c, "decisions")), loads(t, str(c, "ab_result")))
		if err := st.WriteABResult(str(c, "dataset_id"), payload); err != nil {
			t.Fatal(err)
		}
		checkFile(t, filepath.Join(dir, "ds-1.abtest.json"), str(c, "file"), str(c, "mode"))
	}
	if left, _ := filepath.Glob(filepath.Join(dir, "*.tmp")); len(left) != 0 {
		t.Errorf("temp files left: %v", left)
	}
}

func asInt64(v any) int64 {
	n, _ := pyvalue.ParseInt(pyvalue.Str(v))
	return n.Int64()
}

func checkFile(t *testing.T, path, want, mode string) {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	if string(raw) != want {
		t.Errorf("%s\n got %q\nwant %q", path, raw, want)
	}
	info, _ := os.Stat(path)
	if got := "0o" + formatMode(info.Mode().Perm()); got != mode {
		t.Errorf("%s mode %s, want %s", path, got, mode)
	}
}

func formatMode(m os.FileMode) string {
	return string([]byte{'0' + byte(m>>6&7), '0' + byte(m>>3&7), '0' + byte(m&7)})
}

// AB-7b: PyIsoformatUTC omits the fraction at microsecond 0, keeps it
// otherwise, always +00:00 (never Z), in UTC whatever the location.
func TestPyIsoformatUTC(t *testing.T) {
	loc := time.FixedZone("x", 3600)
	for in, want := range map[time.Time]string{
		time.Date(2026, 11, 10, 13, 30, 5, 0, loc):              "2026-11-10T12:30:05+00:00",
		time.Date(2026, 11, 10, 12, 30, 5, 123456789, time.UTC): "2026-11-10T12:30:05.123456+00:00",
		time.Date(2026, 1, 2, 3, 4, 5, 1000, time.UTC):          "2026-01-02T03:04:05.000001+00:00",
	} {
		if got := PyIsoformatUTC(in); got != want {
			t.Errorf("%v: %s, want %s", in, got, want)
		}
	}
}

// AX-2/AB-9 primitive (D14): a second take while the lock is held is
// ErrBusy at once; after the release it succeeds; the lock file is 0644.
func TestTryLockArtifact(t *testing.T) {
	st, dir := testStore(t)
	unlock, err := st.TryLockArtifact("ds-1")
	if err != nil {
		t.Fatal(err)
	}
	done := make(chan error, 1)
	go func() { _, err := st.TryLockArtifact(" ds-1 "); done <- err }()
	select {
	case err := <-done:
		if !errors.Is(err, store.ErrBusy) {
			t.Fatalf("second take: %v, want ErrBusy", err)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("the second take waited")
	}
	unlock()
	again, err := st.TryLockArtifact("ds-1")
	if err != nil {
		t.Fatalf("after release: %v", err)
	}
	again()
	if info, _ := os.Stat(filepath.Join(dir, "ds-1.lock")); info.Mode().Perm() != 0o644 {
		t.Errorf("lock mode %v", info.Mode().Perm())
	}
}

// A failed replace leaves no temp file and the target as it was, for both
// writers.
func TestWriteFailureRemovesTheTemp(t *testing.T) {
	st, dir := testStore(t)
	for name, write := range map[string]func() error{
		"ds-1.json":        func() error { return st.WriteArtifactRecords("ds-1", nil) },
		"ds-1.abtest.json": func() error { return st.WriteABResult("ds-1", pyvalue.NewDict()) },
	} {
		target := filepath.Join(dir, name)
		if err := os.MkdirAll(filepath.Join(target, "keep"), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := write(); err == nil {
			t.Fatalf("%s: replace onto a non-empty directory succeeded", name)
		}
		if left, _ := filepath.Glob(filepath.Join(dir, "*.tmp")); len(left) != 0 {
			t.Errorf("%s: temp files left: %v", name, left)
		}
		if _, err := os.Stat(filepath.Join(target, "keep")); err != nil {
			t.Errorf("%s: target changed: %v", name, err)
		}
	}
}

// review r1 #1: a lone surrogate in a record or an A/B payload raises
// UnicodeEncodeError (CPython's utf-8 write under ensure_ascii=False); the
// target keeps its bytes and no temp file is left, for both writers.
func TestLoneSurrogateIsRefused(t *testing.T) {
	st, dir := testStore(t)
	good := pyvalue.NewDict()
	good.Set("candidate_key", "k")
	if err := st.WriteArtifactRecords("ds-1", []*pyvalue.Dict{good}); err != nil {
		t.Fatal(err)
	}
	if err := st.WriteABResult("ds-1", good); err != nil {
		t.Fatal(err)
	}
	bad := pyvalue.NewDict()
	bad.Set("candidate_key", "k")
	bad.Set("ocr_preview", "\xed\xa0\x80")
	for name, write := range map[string]func() error{
		"ds-1.json":        func() error { return st.WriteArtifactRecords("ds-1", []*pyvalue.Dict{bad}) },
		"ds-1.abtest.json": func() error { return st.WriteABResult("ds-1", bad) },
	} {
		before, _ := os.ReadFile(filepath.Join(dir, name))
		err := write()
		var exc *py.Exc
		if !errors.As(err, &exc) || exc.Type != "UnicodeEncodeError" {
			t.Fatalf("%s: %v, want UnicodeEncodeError", name, err)
		}
		if after, _ := os.ReadFile(filepath.Join(dir, name)); string(after) != string(before) {
			t.Errorf("%s: the refused write changed the file", name)
		}
		if left, _ := filepath.Glob(filepath.Join(dir, "*.tmp")); len(left) != 0 {
			t.Errorf("%s: temp files left: %v", name, left)
		}
	}
}
