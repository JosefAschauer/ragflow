package store

import (
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"unicode/utf8"

	"ragflow/internal/forkeval/py"
	"ragflow/internal/pyvalue"
)

// Append writes one feedback entry to the journal (S1) as the fork's
// append_citation_feedback does: one json.dumps(entry, ensure_ascii=False)
// line, the file opened O_APPEND, flock(LOCK_EX), written, fsynced, then the
// directory fsynced under the same lock. Within the process appends are
// serialised and the entry's "id" is assigned here (D6): "fb-<epoch ms>",
// bumped to the last id + 1 when the clock has not moved past it. It answers
// the id. A line that is not UTF-8 (a lone surrogate) is refused before the
// file is touched, as Python's encode would raise.
func (s *Store) Append(entry *pyvalue.Dict) (string, error) {
	if !s.Enabled() {
		return "", ErrNotConfigured
	}
	s.journal.Lock()
	defer s.journal.Unlock()
	ms := s.now().UnixMilli()
	if ms <= s.lastID {
		ms = s.lastID + 1
	}
	id := "fb-" + strconv.FormatInt(ms, 10)
	entry.Set("id", id)
	line := pyvalue.JSONDumps(entry) + "\n"
	if !utf8.ValidString(line) {
		return "", &py.Exc{Type: "UnicodeEncodeError", Msg: "'utf-8' codec can't encode a surrogate: surrogates not allowed"}
	}
	path := s.cfg.FeedbackPath
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return "", err
	}
	f, err := s.fs.OpenAppend(path)
	if err != nil {
		return "", err
	}
	defer f.Close()
	if err := s.fs.Lock(f); err != nil {
		return "", err
	}
	if err := s.fs.Write(f, []byte(line)); err != nil {
		return "", err
	}
	if err := s.fs.Sync(f); err != nil {
		return "", err
	}
	if err := s.fs.SyncDir(dir); err != nil {
		return "", err
	}
	s.lastID = ms
	return id, nil
}

// journalEntries is gold_set_service._iter_captured: the journal's lines
// (universal newlines), each stripped; an empty line skipped, a line that is
// not JSON skipped. A missing journal is empty; an unreadable one (not UTF-8,
// an I/O error) fails the read.
func (s *Store) journalEntries() ([]any, error) {
	text, err := readText(s.cfg.FeedbackPath)
	if os.IsNotExist(err) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	text = strings.ReplaceAll(strings.ReplaceAll(text, "\r\n", "\n"), "\r", "\n")
	var out []any
	for _, line := range strings.Split(text, "\n") {
		line = pyvalue.Strip(line)
		if line == "" {
			continue
		}
		v, err := pyvalue.JSONLoads(line, maxDepth, pyvalue.SurrogatePass)
		if err != nil {
			if err == pyvalue.ErrJSONSyntax {
				continue // json.JSONDecodeError: skipped
			}
			return nil, err // a ValueError (int digits) or RecursionError: raised
		}
		out = append(out, v)
	}
	return out, nil
}
