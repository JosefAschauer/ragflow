// Package store is the fork's evaluation stores in the lab (wp9_design.md §2,
// §3.4; U6): the citation-feedback journal (S1), the managed gold sets (S2),
// the live gold-set union (S3), the abstain records and A/B result read side
// (S4/S5) and the persisted coverage and evaluation runs (S6/S7). Every path
// lives under fork_sidecar.eval_store; Go is the only program writer. Values
// stay in pyvalue's Python value domain (pyvalue.JSONLoads / JSONDumps), so a
// stored 1.0 stays a float and key order is kept.
package store

import (
	"errors"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"time"
	"unicode/utf8"

	"ragflow/internal/forkeval/py"
	"ragflow/internal/pyvalue"
	"ragflow/internal/server/config"
)

// maxDepth bounds a stored file's nesting (CPython's json would raise
// RecursionError far deeper; the lab refuses past this as a failed read).
const maxDepth = 512

// FS is the file operations the stores' durable writes make, in order (a seam
// for the order pins; OSFS is the production one).
type FS interface {
	OpenAppend(path string) (File, error)
	Lock(f File) error
	Write(f File, b []byte) error
	Sync(f File) error
	SyncDir(dir string) error
}

// File is an open file of FS.
type File interface {
	Fd() uintptr
	Write(b []byte) (int, error)
	Sync() error
	Close() error
}

// OSFS is FS over the operating system: flock(LOCK_EX), fsync.
type OSFS struct{}

func (OSFS) OpenAppend(path string) (File, error) {
	return os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_APPEND, 0o644)
}

func (OSFS) Lock(f File) error { return syscall.Flock(int(f.Fd()), syscall.LOCK_EX) }

func (OSFS) Write(f File, b []byte) error {
	_, err := f.Write(b)
	return err
}

func (OSFS) Sync(f File) error { return f.Sync() }

func (OSFS) SyncDir(dir string) error {
	d, err := os.Open(dir)
	if err != nil {
		return err
	}
	defer d.Close()
	return d.Sync()
}

// Store is the evaluation stores over one configured root.
type Store struct {
	cfg config.ForkEvalStoreConfig
	fs  FS
	now func() time.Time

	// journal serialises appends within the process and remembers the last
	// id (D6: ids unique per process).
	journal sync.Mutex
	lastID  int64
}

// New is the stores over cfg (fork_sidecar.eval_store); fs and now default
// to the operating system and the clock.
func New(cfg config.ForkEvalStoreConfig, fs FS, now func() time.Time) *Store {
	if fs == nil {
		fs = OSFS{}
	}
	if now == nil {
		now = time.Now
	}
	return &Store{cfg: cfg, fs: fs, now: now}
}

// ErrNotConfigured: fork_sidecar.eval_store is absent.
var ErrNotConfigured = errors.New("fork_sidecar.eval_store is not configured")

// Enabled reports whether the stores are configured.
func (s *Store) Enabled() bool { return s != nil && s.cfg.Enabled() }

// ManagedSafeID is gold_set_service._managed_path's file stem: the id's
// alphanumeric, "-" and "_" characters, else "unknown".
func ManagedSafeID(datasetID string) string {
	var b strings.Builder
	for _, r := range datasetID {
		if py.IsAlnum(r) || r == '-' || r == '_' {
			b.WriteRune(r)
		}
	}
	if b.Len() == 0 {
		return "unknown"
	}
	return b.String()
}

// ManagedPath is the managed gold-set file of a dataset (S2).
func (s *Store) ManagedPath(datasetID string) string {
	return filepath.Join(s.cfg.GoldSetDir, ManagedSafeID(datasetID)+".json")
}

// ArtifactSafeID is artifact_gold_service._safe_dataset_component: the id
// stripped must be one non-empty path segment, else ValueError.
func ArtifactSafeID(datasetID string) (string, error) {
	ds := pyvalue.Strip(datasetID)
	if ds == "" || strings.Contains(ds, "/") || ds == "." || ds == ".." || strings.Contains(ds, "\x00") {
		return "", &py.Exc{Type: "ValueError", Msg: "unsafe dataset id for a gold filename: " + pyvalue.StrRepr(datasetID)}
	}
	return ds, nil
}

// ArtifactPath is the abstain record file (S4) of a dataset, confined to the
// artifact-gold directory through any symlink (artifact_gold_service._gold_path).
func (s *Store) ArtifactPath(datasetID string) (string, error) {
	return s.artifactFile(datasetID, ".json")
}

// ArtifactLockPath is the per-dataset lock file of S4/S5 (U11 takes it).
func (s *Store) ArtifactLockPath(datasetID string) (string, error) {
	ds, err := ArtifactSafeID(datasetID)
	if err != nil {
		return "", err
	}
	return filepath.Join(s.cfg.ArtifactGoldDir, ds+".lock"), nil
}

func (s *Store) artifactFile(datasetID, suffix string) (string, error) {
	ds, err := ArtifactSafeID(datasetID)
	if err != nil {
		return "", err
	}
	dir := s.cfg.ArtifactGoldDir
	path := filepath.Join(dir, ds+suffix)
	realDir, err := realpath(dir)
	if err != nil {
		return "", err
	}
	realPath, err := realpath(path)
	if err != nil {
		return "", err
	}
	if rel, err := filepath.Rel(realDir, realPath); err != nil || rel == ".." || strings.HasPrefix(rel, "../") {
		return "", &py.Exc{Type: "ValueError", Msg: "gold path escapes the artifact-gold directory: " + path}
	}
	return path, nil
}

// realpath is os.path.realpath: symlinks resolved as far as the path exists,
// the missing rest kept.
func realpath(path string) (string, error) {
	path = filepath.Clean(path)
	rest := ""
	for {
		resolved, err := filepath.EvalSymlinks(path)
		if err == nil {
			return filepath.Join(resolved, rest), nil
		}
		if !errors.Is(err, os.ErrNotExist) {
			return "", err
		}
		parent := filepath.Dir(path)
		if parent == path {
			return filepath.Join(path, rest), nil
		}
		rest = filepath.Join(filepath.Base(path), rest)
		path = parent
	}
}

// readText reads a stored JSON file as Python's open(encoding="utf-8").read():
// not UTF-8 raises UnicodeDecodeError (a failed read, never "corrupt").
func readText(path string) (string, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return "", err
	}
	if !utf8.Valid(raw) {
		return "", &py.Exc{Type: "UnicodeDecodeError", Msg: "'utf-8' codec can't decode " + path}
	}
	return string(raw), nil
}
