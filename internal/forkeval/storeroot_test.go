package forkeval

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"ragflow/internal/server/config"
)

// storeConfig is the parsed block's effective paths for a root and overrides
// (relative, as config.parseForkEvalStore joins them).
func storeConfig(root, feedback, gold, artifact string) config.ForkEvalStoreConfig {
	return config.ForkEvalStoreConfig{Dir: root, FeedbackPath: filepath.Join(root, feedback),
		GoldSetDir: filepath.Join(root, gold), ArtifactGoldDir: filepath.Join(root, artifact),
		RunsDir: filepath.Join(root, "eval_runs")}
}

func defaultStore(root string) config.ForkEvalStoreConfig {
	return storeConfig(root, "eval_citation_feedback.jsonl", "gold_sets", "artifact_gold")
}

// shmDir is a fresh directory on a tmpfs: /dev/shm is one in the offline
// builder (and in any Docker container). Where it is not, the tmpfs cells
// skip by name (they run in the offline builder, docker/go-lab-test.sh).
func shmDir(t *testing.T) string {
	t.Helper()
	kind, err := statfsType("/dev/shm")
	if err != nil || kind != tmpfsMagic {
		t.Skipf("precondition: /dev/shm is not a tmpfs here (type %#x, %v); the tmpfs cells need one", kind, err)
	}
	dir, err := os.MkdirTemp("/dev/shm", "eval-store-test-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.RemoveAll(dir) })
	return dir
}

func wantNamed(t *testing.T, name string, err error, fragment string) {
	t.Helper()
	if err == nil || !strings.HasPrefix(err.Error(), "fork_sidecar.eval_store: ") || !strings.Contains(err.Error(), fragment) {
		t.Errorf("%s: err = %v, want a named fork_sidecar.eval_store error containing %q", name, err, fragment)
	}
}

// C1: a root that is missing, on a tmpfs, or read-only fails the start, named.
func TestCheckStoreRoot(t *testing.T) {
	if err := CheckStore(config.ForkEvalStoreConfig{}); err != nil {
		t.Fatalf("no store configured: %v", err)
	}
	ok := t.TempDir()
	if err := CheckStore(defaultStore(ok)); err != nil {
		t.Fatalf("a writable disk root: %v", err)
	}
	entries, _ := os.ReadDir(ok)
	if len(entries) != 0 {
		t.Fatalf("the check left %d entries in the root (the writability probe must be removed, nothing created)", len(entries))
	}
	wantNamed(t, "missing root", CheckStore(defaultStore(filepath.Join(ok, "missing"))), "root ")
	t.Run("tmpfs root", func(t *testing.T) {
		wantNamed(t, "tmpfs root", CheckStore(defaultStore(shmDir(t))), "is a tmpfs")
	})
	t.Run("read-only root", func(t *testing.T) {
		if os.Geteuid() == 0 {
			t.Skip("precondition: root writes into a read-only directory; the read-only cell runs as non-root (the offline builder runs as 1000)")
		}
		readOnly := t.TempDir()
		if err := os.Chmod(readOnly, 0o555); err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { _ = os.Chmod(readOnly, 0o755) })
		wantNamed(t, "read-only root", CheckStore(defaultStore(readOnly)), "not writable")
	})
	file := filepath.Join(ok, "plain")
	if err := os.WriteFile(file, nil, 0o644); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.Remove(file) })
	wantNamed(t, "root is a file", CheckStore(defaultStore(file)), "not a directory")
}

// C2: each override that resolves outside the root through a symlink (to a
// tmpfs, or to another disk directory) fails the start, named after its key;
// absolute and ".." overrides are refused by the config parse (config tests).
func TestCheckStoreOverridesStayInsideTheRoot(t *testing.T) {
	outside := t.TempDir()
	for _, kind := range []string{"tmpfs", "disk"} {
		t.Run(kind, func(t *testing.T) {
			target := outside
			if kind == "tmpfs" {
				target = shmDir(t)
			}
			overridesLeaving(t, target)
		})
	}
	// A default directory that is itself a symlink to a tmpfs.
	t.Run("runs to tmpfs", func(t *testing.T) {
		shm := shmDir(t)
		root := t.TempDir()
		if err := os.Symlink(shm, filepath.Join(root, "eval_runs")); err != nil {
			t.Fatal(err)
		}
		wantNamed(t, "runs symlink to tmpfs", CheckStore(defaultStore(root)), "runs ")
	})
	checkJournalAndFiles(t, outside)
}

// overridesLeaving: each override reached through a symlink to target, outside the root.
func overridesLeaving(t *testing.T, target string) {
	t.Helper()
	for _, key := range []string{"feedback_path", "gold_set_dir", "artifact_gold_dir"} {
		root := t.TempDir()
		if err := os.Symlink(target, filepath.Join(root, "link")); err != nil {
			t.Fatal(err)
		}
		c := defaultStore(root)
		switch key {
		case "feedback_path":
			c.FeedbackPath = filepath.Join(root, "link", "fb.jsonl")
		case "gold_set_dir":
			c.GoldSetDir = filepath.Join(root, "link")
		case "artifact_gold_dir":
			c.ArtifactGoldDir = filepath.Join(root, "link", "deeper", "not-yet")
		}
		wantNamed(t, key+" -> "+target, CheckStore(c), key+" ")
	}
}

// checkJournalAndFiles: the journal file a symlink leaving the root; an effective directory that is a file.
func checkJournalAndFiles(t *testing.T, outside string) {
	t.Helper()
	root := t.TempDir()
	target := filepath.Join(outside, "fb.jsonl")
	if err := os.WriteFile(target, nil, 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(target, filepath.Join(root, "eval_citation_feedback.jsonl")); err != nil {
		t.Fatal(err)
	}
	wantNamed(t, "journal symlink outside", CheckStore(defaultStore(root)), "feedback_path ")
	// An existing effective directory that is a file.
	root = t.TempDir()
	if err := os.WriteFile(filepath.Join(root, "gold_sets"), nil, 0o644); err != nil {
		t.Fatal(err)
	}
	wantNamed(t, "gold_sets is a file", CheckStore(defaultStore(root)), "gold_set_dir ")
}

// C3: overrides inside the root are checked at their own paths (existing or
// not yet created), and a symlink that stays inside the root is admitted.
func TestCheckStoreOverridesInsideTheRoot(t *testing.T) {
	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, "sub"), 0o750); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "sub", "fb.jsonl"), []byte("{}\n"), 0o640); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(filepath.Join(root, "sub"), filepath.Join(root, "inner")); err != nil {
		t.Fatal(err)
	}
	c := storeConfig(root, "sub/fb.jsonl", "inner", "x/y")
	if err := CheckStore(c); err != nil {
		t.Fatalf("overrides inside the root: %v", err)
	}
	// The effective directory itself is checked when it exists: a read-only one fails.
	t.Run("read-only override dir", func(t *testing.T) {
		if os.Geteuid() == 0 {
			t.Skip("precondition: root writes into a read-only directory; the read-only cell runs as non-root (the offline builder runs as 1000)")
		}
		if err := os.Chmod(filepath.Join(root, "sub"), 0o555); err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { _ = os.Chmod(filepath.Join(root, "sub"), 0o755) })
		wantNamed(t, "read-only override dir", CheckStore(c), "feedback_path ")
	})
}
