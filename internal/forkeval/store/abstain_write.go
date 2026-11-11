package store

import (
	"errors"
	"os"
	"path/filepath"
	"syscall"
	"unicode/utf8"

	"ragflow/internal/pyvalue"
)

// ErrBusy: another holder has the dataset's abstain lock (abstain_busy, D14).
var ErrBusy = errors.New("abstain_busy")

// TryLockArtifact takes the dataset's S4/S5 lock (<id>.lock in the
// artifact-gold directory, artifact_gold_service._locked) without waiting
// (WP9 U11e, D14): O_CREAT|O_RDWR 0644, flock(LOCK_EX|LOCK_NB); a held lock
// is ErrBusy. The writes below run under it and take no lock themselves (a
// second flock in this process would wait for the first).
func (s *Store) TryLockArtifact(datasetID string) (func(), error) {
	if !s.Enabled() {
		return nil, ErrNotConfigured
	}
	path, err := s.ArtifactLockPath(datasetID)
	if err != nil {
		return nil, err
	}
	if err := os.MkdirAll(s.cfg.ArtifactGoldDir, 0o755); err != nil {
		return nil, err
	}
	f, err := os.OpenFile(path, os.O_CREATE|os.O_RDWR, 0o644)
	if err != nil {
		return nil, err
	}
	if err := syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		f.Close()
		if errors.Is(err, syscall.EWOULDBLOCK) {
			return nil, ErrBusy
		}
		return nil, err
	}
	return func() {
		_ = syscall.Flock(int(f.Fd()), syscall.LOCK_UN)
		f.Close()
	}, nil
}

// WriteArtifactRecords is artifact_gold_service._write_records_unlocked (S6):
// the records that are dicts with a truthy candidate_key, written as
// json.dump({"dataset_id", "records"}, ensure_ascii=False, indent=2) to a
// unique temp file <id>.*.tmp in the directory, fsynced, replaced onto the
// confined S4 path; the temp file is removed on any failure. The caller holds
// TryLockArtifact.
func (s *Store) WriteArtifactRecords(datasetID string, records []*pyvalue.Dict) error {
	if !s.Enabled() {
		return ErrNotConfigured
	}
	ds, err := ArtifactSafeID(datasetID)
	if err != nil {
		return err
	}
	clean := []any{}
	for _, r := range records {
		if key, _ := r.Get("candidate_key"); pyvalue.Truthy(key) {
			clean = append(clean, r)
		}
	}
	payload := pyvalue.NewDict()
	payload.Set("dataset_id", datasetID)
	payload.Set("records", clean)
	dir := s.cfg.ArtifactGoldDir
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	target, err := s.ArtifactPath(datasetID)
	if err != nil {
		return err
	}
	return s.replaceText(dir, ds, target, pyvalue.JSONDumpsIndent(payload, false))
}

// WriteABResult is the file half of abstain_eval_service.save_ab_result (S5):
// payload (built by the caller in the fork's key order) written as
// json.dump(payload, ensure_ascii=False, indent=2) through <id>.abtest.*.tmp
// onto <id>.abtest.json. The caller holds TryLockArtifact.
func (s *Store) WriteABResult(datasetID string, payload *pyvalue.Dict) error {
	if !s.Enabled() {
		return ErrNotConfigured
	}
	ds, err := ArtifactSafeID(datasetID)
	if err != nil {
		return err
	}
	dir := s.cfg.ArtifactGoldDir
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	return s.replaceText(dir, ds+".abtest", filepath.Join(dir, ds+".abtest.json"), pyvalue.JSONDumpsIndent(payload, false))
}

// replaceText is replaceFile for json.dump text written through a utf-8
// file: a lone surrogate raises UnicodeEncodeError and the target stays as it
// was, as CPython's encoder does mid-write (the fork then unlinks its temp).
func (s *Store) replaceText(dir, prefix, target, text string) error {
	if !utf8.ValidString(text) {
		return errSurrogate()
	}
	return replaceFile(s.fs, dir, prefix, target, []byte(text))
}
