package store

import (
	"errors"
	"math/big"
	"os"
	"path/filepath"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/pyvalue"

	"go.uber.org/zap"
)

// Run kinds of the persisted run file (S6/S7, wp9_design.md §3.4).
const (
	RunCoverage   = "coverage"
	RunEvaluation = "evaluation"
)

// InterruptedMessage is a run found running at API start (D2).
const InterruptedMessage = "interrupted by a server restart"

func bigInt(n int64) *big.Int { return big.NewInt(n) }

// PyTime is time.time() of t: seconds since the epoch as a float.
func PyTime(t time.Time) float64 { return float64(t.UnixNano()) / 1e9 }

// RunPath is the run file of one user on one dataset:
// eval_runs/<safe dataset id>/<safe user id>.json.
func (s *Store) RunPath(datasetID, userID string) string {
	return filepath.Join(s.cfg.RunsDir, ManagedSafeID(datasetID), ManagedSafeID(userID)+".json")
}

// ReadRuns is the run file {"coverage": {map: run}, "evaluation": {mode: run}}
// of one user on one dataset (an empty dict when absent).
func (s *Store) ReadRuns(datasetID, userID string) (*pyvalue.Dict, error) {
	if !s.Enabled() {
		return nil, ErrNotConfigured
	}
	return readRunFile(s.RunPath(datasetID, userID))
}

func readRunFile(path string) (*pyvalue.Dict, error) {
	data, found, syntax, err := loadJSON(path)
	if err != nil {
		return nil, err
	}
	if !found {
		return pyvalue.NewDict(), nil
	}
	d, isDict := data.(*pyvalue.Dict)
	if syntax || !isDict {
		return nil, errors.New("eval run file is corrupt: " + path)
	}
	return d, nil
}

// UpdateRun replaces one run entry (kind, key) of a user's run file with
// update(current entry, nil when absent), under an exclusive flock on the
// file's ".lock" around the read-modify-write: the sibling entries are re-read
// under the lock, never written from memory (S11). The file is replaced
// atomically (unique temp, fsync, rename, directory fsync). An update
// answering nil leaves the file unchanged.
func (s *Store) UpdateRun(datasetID, userID, kind, key string, update func(current *pyvalue.Dict) *pyvalue.Dict) error {
	if !s.Enabled() {
		return ErrNotConfigured
	}
	path := s.RunPath(datasetID, userID)
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	unlock, err := lockFile(path + ".lock")
	if err != nil {
		return err
	}
	defer unlock()
	runs, err := readRunFile(path)
	if err != nil {
		return err
	}
	group := pyvalue.NewDict()
	if g, _ := runs.Get(kind); g != nil {
		existing, isDict := g.(*pyvalue.Dict)
		if !isDict {
			return errors.New("eval run file is corrupt: " + path)
		}
		group = existing
	}
	var current *pyvalue.Dict
	if c, _ := group.Get(key); c != nil {
		current, _ = c.(*pyvalue.Dict)
	}
	next := update(current)
	if next == nil {
		return nil
	}
	group.Set(key, next)
	runs.Set(kind, group)
	return replaceFile(s.fs, dir, filepath.Base(path), path, []byte(pyvalue.JSONDumps(runs)))
}

// SweepInterrupted marks every persisted run still "running" as "error"
// with InterruptedMessage and finished_at now (D2): runs do not resume after
// an API restart. A run file that cannot be read is logged and left as it
// is; the count of runs marked is answered.
func (s *Store) SweepInterrupted() (int, error) {
	if !s.Enabled() {
		return 0, nil
	}
	files, err := filepath.Glob(filepath.Join(s.cfg.RunsDir, "*", "*.json"))
	if err != nil {
		return 0, err
	}
	marked := 0
	for _, path := range files {
		n, err := sweepFile(s.fs, path, PyTime(s.now()))
		if err != nil {
			common.Warn("eval run sweep: file skipped", zap.String("path", path), zap.Error(err))
			continue
		}
		marked += n
	}
	return marked, nil
}

func sweepFile(fs FS, path string, now float64) (int, error) {
	unlock, err := lockFile(path + ".lock")
	if err != nil {
		return 0, err
	}
	defer unlock()
	runs, err := readRunFile(path)
	if err != nil {
		return 0, err
	}
	marked := 0
	for _, kind := range runs.Keys() {
		g, _ := runs.Get(kind)
		group, isDict := g.(*pyvalue.Dict)
		if !isDict {
			continue
		}
		for _, key := range group.Keys() {
			r, _ := group.Get(key)
			run, isDict := r.(*pyvalue.Dict)
			if !isDict {
				continue
			}
			if status, _ := run.Get("status"); status == "running" {
				run.Set("status", "error")
				run.Set("error", InterruptedMessage)
				run.Set("finished_at", now)
				marked++
			}
		}
	}
	if marked == 0 {
		return 0, nil
	}
	return marked, replaceFile(fs, filepath.Dir(path), filepath.Base(path), path, []byte(pyvalue.JSONDumps(runs)))
}
