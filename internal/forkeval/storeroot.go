// Package forkeval holds the fork's evaluation stores in the lab: the feedback
// journal, the managed gold sets, the abstain records and the persisted runs,
// all under one root (fork_sidecar.eval_store, wp9_design.md §3.4).
package forkeval

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"syscall"

	"ragflow/internal/server/config"
)

// tmpfsMagic is TMPFS_MAGIC (linux/magic.h): the lab's logs/ tmpfs is lost on
// every recreate, so no store may live on one.
const tmpfsMagic = 0x01021994

// statfsType is the filesystem type of path.
func statfsType(path string) (int64, error) {
	var st syscall.Statfs_t
	if err := syscall.Statfs(path, &st); err != nil {
		return 0, err
	}
	return int64(st.Type), nil
}

// CheckStore is the start-up check of fork_sidecar.eval_store: the root
// exists, is a writable directory and is not a tmpfs; every effective path
// (the journal's directory, the gold set, abstain and runs directories)
// resolves inside the root through any symlink and, where it exists, is a
// writable directory that is not a tmpfs. A path that does not exist yet is
// checked through its nearest existing ancestor. Every failure is named
// "fork_sidecar.eval_store: ..." and fails the start.
func CheckStore(c config.ForkEvalStoreConfig) error {
	if !c.Enabled() {
		return nil
	}
	root, err := filepath.EvalSymlinks(c.Dir)
	if err != nil {
		return named("root %s: %v", c.Dir, err)
	}
	if err := checkDir(root); err != nil {
		return named("root %s: %v", c.Dir, err)
	}
	for _, p := range []struct{ key, path string }{
		{"feedback_path", filepath.Dir(c.FeedbackPath)},
		{"gold_set_dir", c.GoldSetDir},
		{"artifact_gold_dir", c.ArtifactGoldDir},
		{"runs", c.RunsDir},
	} {
		if err := checkInside(root, p.path); err != nil {
			return named("%s %s: %v", p.key, p.path, err)
		}
	}
	if info, err := os.Lstat(c.FeedbackPath); err == nil {
		resolved, err := filepath.EvalSymlinks(c.FeedbackPath)
		if err != nil {
			return named("feedback_path %s: %v", c.FeedbackPath, err)
		}
		if !inside(root, resolved) {
			return named("feedback_path %s: resolves to %s, outside the store root", c.FeedbackPath, resolved)
		}
		if resolvedInfo, err := os.Stat(resolved); err != nil || !resolvedInfo.Mode().IsRegular() {
			return named("feedback_path %s: not a regular file (%v)", c.FeedbackPath, info.Mode())
		}
	} else if !errors.Is(err, os.ErrNotExist) {
		return named("feedback_path %s: %v", c.FeedbackPath, err)
	}
	return nil
}

func named(format string, args ...any) error {
	return fmt.Errorf("fork_sidecar.eval_store: "+format, args...)
}

// checkInside checks one effective directory: its nearest existing ancestor
// (itself when it exists) resolves inside root, and is a writable directory
// that is not a tmpfs.
func checkInside(root, path string) error {
	existing := path
	for {
		if _, err := os.Lstat(existing); err == nil {
			break
		} else if !errors.Is(err, os.ErrNotExist) {
			return err
		}
		parent := filepath.Dir(existing)
		if parent == existing {
			return errors.New("no existing ancestor")
		}
		existing = parent
	}
	resolved, err := filepath.EvalSymlinks(existing)
	if err != nil {
		return err
	}
	if !inside(root, resolved) {
		return fmt.Errorf("resolves to %s, outside the store root %s", resolved, root)
	}
	return checkDir(resolved)
}

// inside reports whether resolved is root or below it.
func inside(root, resolved string) bool {
	rel, err := filepath.Rel(root, resolved)
	return err == nil && rel != ".." && !strings.HasPrefix(rel, "../") && !filepath.IsAbs(rel)
}

// checkDir: a directory, not a tmpfs, and writable (a temporary file is
// created and removed).
func checkDir(path string) error {
	info, err := os.Stat(path)
	if err != nil {
		return err
	}
	if !info.IsDir() {
		return errors.New("not a directory")
	}
	kind, err := statfsType(path)
	if err != nil {
		return err
	}
	if kind == tmpfsMagic {
		return errors.New("is a tmpfs (lost on every container recreate)")
	}
	probe, err := os.CreateTemp(path, ".eval-store-check-*")
	if err != nil {
		return fmt.Errorf("not writable: %v", err)
	}
	name := probe.Name()
	_ = probe.Close()
	if err := os.Remove(name); err != nil {
		return fmt.Errorf("not writable: %v", err)
	}
	return nil
}
