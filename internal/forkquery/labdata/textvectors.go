package labdata

import (
	"bufio"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"syscall"
	"time"

	"github.com/google/uuid"

	"ragflow/internal/engine/qdrant"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/pyvalue"
)

// The PB-3 remedy B migration (fq21_remedy_b_plan.md Q6): chunk rows of the
// imported datasets whose embedding text is empty lose their dense, sparse and
// text_lexical vectors. A Python selection (the worktree's string_utils
// predicate) names the rows; DeleteTextVectors re-reads every batch before it
// deletes and refuses a point that is missing, has moved to another document
// or whose evidence fields changed since the selection was taken.

// TextVectorSelection is fq21b_selection.json.
type TextVectorSelection struct {
	Collection  string
	GeneratedAt string
	// PredicateSource is the string_utils.py the selection ran with.
	PredicatePath, PredicateSHA256 string
	Rows                           []TextVectorRow
	// SHA256 is sha256(canonical({"predicate_sha256", "rows"})).
	SHA256 string
}

// TextVectorRow is one selected chunk row: its payload kb_id, doc_id and id,
// its Qdrant point id and the digest of its evidence fields as stored.
type TextVectorRow struct {
	KBID, DocID, ID, StorageID, EvidenceSHA256 string
}

var hexDigest = regexp.MustCompile(`^[0-9a-f]{64}$`)

// LoadTextVectorSelection reads and validates a selection file: exactly the
// schema's keys, nonempty strings, rows in ascending storage-id order with
// each storage id the point id of its row id, and a sha256 that recomputes.
func LoadTextVectorSelection(path string) (*TextVectorSelection, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	return parseTextVectorSelection(data)
}

func parseTextVectorSelection(data []byte) (*TextVectorSelection, error) {
	fail := func(format string, args ...any) (*TextVectorSelection, error) {
		return nil, fmt.Errorf("selection: "+format, args...)
	}
	parsed, err := forkindex.StrictJSON(data)
	if err != nil {
		return fail("%v", err)
	}
	top, err := exactObject(parsed, "collection", "generated_at", "predicate_source", "rows", "sha256")
	if err != nil {
		return fail("%v", err)
	}
	source, err := exactObject(top["predicate_source"], "path", "sha256")
	if err != nil {
		return fail("predicate_source: %v", err)
	}
	sel := &TextVectorSelection{}
	for dst, value := range map[*string]any{&sel.Collection: top["collection"], &sel.GeneratedAt: top["generated_at"],
		&sel.SHA256: top["sha256"], &sel.PredicatePath: source["path"], &sel.PredicateSHA256: source["sha256"]} {
		s, ok := value.(string)
		if !ok || s == "" {
			return fail("collection, generated_at, sha256 and predicate_source must be nonempty strings")
		}
		*dst = s
	}
	if !hexDigest.MatchString(sel.SHA256) || !hexDigest.MatchString(sel.PredicateSHA256) {
		return fail("sha256 values must be 64 lowercase hex digits")
	}
	if !qdrant.TextCollection(sel.Collection) {
		return fail("collection %q is not a text collection", sel.Collection)
	}
	rows, ok := top["rows"].([]any)
	if !ok || len(rows) == 0 {
		return fail("rows must be a nonempty list")
	}
	for i, item := range rows {
		obj, err := exactObject(item, "kb_id", "doc_id", "id", "storage_id", "evidence_sha256")
		if err != nil {
			return fail("row %d: %v", i, err)
		}
		var row TextVectorRow
		for dst, key := range map[*string]string{&row.KBID: "kb_id", &row.DocID: "doc_id", &row.ID: "id",
			&row.StorageID: "storage_id", &row.EvidenceSHA256: "evidence_sha256"} {
			s, ok := obj[key].(string)
			if !ok || s == "" {
				return fail("row %d: %s must be a nonempty string", i, key)
			}
			*dst = s
		}
		if !hexDigest.MatchString(row.EvidenceSHA256) {
			return fail("row %d: evidence_sha256 is not 64 lowercase hex digits", i)
		}
		if storage, err := pointIDString(row.ID); err != nil || storage != row.StorageID {
			return fail("row %d: storage_id %s is not the point id of %q", i, row.StorageID, row.ID)
		}
		if i > 0 && sel.Rows[i-1].StorageID >= row.StorageID {
			return fail("row %d: storage ids are not strictly ascending", i)
		}
		sel.Rows = append(sel.Rows, row)
	}
	digest, err := pyCanonicalSHA256(map[string]any{"predicate_sha256": sel.PredicateSHA256, "rows": rows})
	if err != nil {
		return fail("%v", err)
	}
	if digest != sel.SHA256 {
		return fail("sha256 %s does not recompute (%s)", sel.SHA256, digest)
	}
	return sel, nil
}

// pointIDString is the point id of a chunk id as Qdrant reports it and the
// selector records it (str(point.id)): StorageID keeps a chunk id that is
// already a UUID in its own spelling (32 hex, braces, URN, upper case), which
// Qdrant stores in the canonical lower-case hyphenated form.
func pointIDString(chunkID string) (string, error) {
	storage, err := qdrant.StorageID(chunkID)
	if err != nil {
		return "", err
	}
	s, ok := storage.(string)
	if !ok {
		return fmt.Sprint(storage), nil
	}
	parsed, err := uuid.Parse(s)
	if err != nil {
		return "", err
	}
	return parsed.String(), nil
}

// exactObject returns value as an object holding exactly keys.
func exactObject(value any, keys ...string) (map[string]any, error) {
	obj, err := forkindex.StrictObject(value, keys...)
	if err != nil {
		return nil, err
	}
	for _, key := range keys {
		if _, ok := obj[key]; !ok {
			return nil, fmt.Errorf("missing key %s", key)
		}
	}
	return obj, nil
}

// evidenceSHA256 is the selection's evidence digest of a stored payload:
// sha256 of canonical([question_kwd, content_with_weight, artifact_label,
// content_ltks]), a missing field as null.
func evidenceSHA256(payload map[string]any) (string, error) {
	return pyCanonicalSHA256([]any{payload["question_kwd"], payload["content_with_weight"], payload["artifact_label"], payload["content_ltks"]})
}

func pyCanonicalSHA256(value any) (string, error) {
	var buf bytes.Buffer
	if err := writePyCanonical(&buf, value); err != nil {
		return "", err
	}
	sum := sha256.Sum256(buf.Bytes())
	return hex.EncodeToString(sum[:]), nil
}

var pyInteger = regexp.MustCompile(`^-?(0|[1-9][0-9]*)$`)

// writePyCanonical writes Python's json.dumps(value, ensure_ascii=False,
// sort_keys=True, separators=(",", ":")) of a decoded JSON value. A number
// other than an integer is refused: its Python float repr may differ from the
// JSON text, and the evidence fields hold strings and lists of strings.
func writePyCanonical(buf *bytes.Buffer, value any) error {
	switch v := value.(type) {
	case nil:
		buf.WriteString("null")
	case bool:
		if v {
			buf.WriteString("true")
		} else {
			buf.WriteString("false")
		}
	case string:
		buf.WriteString(pyvalue.JSONDumps(v))
	case json.Number:
		if !pyInteger.MatchString(v.String()) {
			return fmt.Errorf("canonical JSON: non-integer number %s", v)
		}
		buf.WriteString(v.String())
	case []any:
		buf.WriteByte('[')
		for i, item := range v {
			if i > 0 {
				buf.WriteByte(',')
			}
			if err := writePyCanonical(buf, item); err != nil {
				return err
			}
		}
		buf.WriteByte(']')
	case map[string]any:
		buf.WriteByte('{')
		for i, key := range sortedKeys(v) {
			if i > 0 {
				buf.WriteByte(',')
			}
			buf.WriteString(pyvalue.JSONDumps(key))
			buf.WriteByte(':')
			if err := writePyCanonical(buf, v[key]); err != nil {
				return err
			}
		}
		buf.WriteByte('}')
	default:
		return fmt.Errorf("canonical JSON: unsupported value %T", value)
	}
	return nil
}

// TextVectorStore is what the migration needs of the Qdrant client.
type TextVectorStore interface {
	GetPointsPayloads(ctx context.Context, collections []string, refs []qdrant.ScopedID) (map[string]map[string]any, error)
	DeleteTextSimilarityVectors(ctx context.Context, collection string, refs []qdrant.ScopedID) (int, error)
}

// TextVectorDeleteConfig configures one run.
type TextVectorDeleteConfig struct {
	Selection *TextVectorSelection
	Store     TextVectorStore
	// StateDir holds the journal; a dry run never touches it.
	StateDir string
	// DryRun reads and checks every batch and writes nothing.
	DryRun bool
	Log    func(format string, args ...any)
}

// TextVectorDeleteReport counts a run.
type TextVectorDeleteReport struct {
	DryRun  bool `json:"dry_run"`
	Batches int  `json:"batches"`
	Rows    int  `json:"rows"`
	// Checked are the rows re-read and matched; Deleted the rows whose delete
	// request completed in this run; Skipped the rows of batches a previous run
	// of the same selection journalled done.
	Checked int `json:"checked"`
	Deleted int `json:"deleted"`
	Skipped int `json:"skipped"`
}

const (
	textVectorJournalName = "fq21b_vector_delete_journal.jsonl"
	textVectorLockName    = "fq21b_vector_delete.lock"
	textVectorBatchSize   = 256
)

type textVectorBatch struct {
	key  string
	rows []TextVectorRow
}

// textVectorBatches groups rows by (kb_id, doc_id) in sorted order and cuts
// each group into batches of at most textVectorBatchSize, the order of the
// Python delete_batches of step M.
func textVectorBatches(rows []TextVectorRow) []textVectorBatch {
	groups := map[[2]string][]TextVectorRow{}
	var scopes [][2]string
	for _, row := range rows {
		scope := [2]string{row.KBID, row.DocID}
		if _, ok := groups[scope]; !ok {
			scopes = append(scopes, scope)
		}
		groups[scope] = append(groups[scope], row)
	}
	sort.Slice(scopes, func(i, j int) bool {
		if scopes[i][0] != scopes[j][0] {
			return scopes[i][0] < scopes[j][0]
		}
		return scopes[i][1] < scopes[j][1]
	})
	var batches []textVectorBatch
	for _, scope := range scopes {
		group := groups[scope]
		for start := 0; start < len(group); start += textVectorBatchSize {
			end := min(start+textVectorBatchSize, len(group))
			batches = append(batches, textVectorBatch{key: fmt.Sprintf("%s/%s/%d", scope[0], scope[1], start/textVectorBatchSize), rows: group[start:end]})
		}
	}
	return batches
}

// textVectorEntry is one journal line. A begin line is written and synced
// before a batch's delete request, a done line after it completed.
type textVectorEntry struct {
	At         time.Time `json:"at"`
	Kind       string    `json:"kind"` // header, batch
	Selection  string    `json:"selection_sha256,omitempty"`
	Collection string    `json:"collection,omitempty"`
	Key        string    `json:"key,omitempty"`
	State      string    `json:"state,omitempty"` // begin, done
	IDs        []string  `json:"storage_ids,omitempty"`
}

type textVectorJournal struct {
	file *os.File
	lock *os.File
	done map[string]bool
}

// openTextVectorJournal locks the state directory and opens the journal. An
// existing journal must belong to the same selection; its done batches are
// skipped. A torn or foreign journal is refused for the operator to inspect.
func openTextVectorJournal(dir string, sel *TextVectorSelection) (_ *textVectorJournal, err error) {
	lockPath := filepath.Join(dir, textVectorLockName)
	lock, err := os.OpenFile(lockPath, os.O_CREATE|os.O_RDWR, 0o600)
	if err != nil {
		return nil, err
	}
	if err := syscall.Flock(int(lock.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		lock.Close()
		return nil, fmt.Errorf("journal lock %s (another run holds it?): %w", lockPath, err)
	}
	defer func() {
		if err != nil {
			lock.Close()
		}
	}()
	path := filepath.Join(dir, textVectorJournalName)
	j := &textVectorJournal{lock: lock, done: map[string]bool{}}
	existing, err := os.ReadFile(path)
	switch {
	case errors.Is(err, os.ErrNotExist):
	case err != nil:
		return nil, err
	default:
		if len(existing) > 0 && existing[len(existing)-1] != '\n' {
			return nil, fmt.Errorf("journal %s ends in an unfinished line", path)
		}
		scanner := bufio.NewScanner(bytes.NewReader(existing))
		scanner.Buffer(make([]byte, 1<<20), 64<<20)
		for n := 0; scanner.Scan(); n++ {
			var e textVectorEntry
			if err := json.Unmarshal(scanner.Bytes(), &e); err != nil {
				return nil, fmt.Errorf("journal %s line %d: %w", path, n+1, err)
			}
			if n == 0 && (e.Kind != "header" || e.Selection != sel.SHA256 || e.Collection != sel.Collection) {
				return nil, fmt.Errorf("journal %s belongs to another selection or collection", path)
			}
			if e.Kind == "batch" && e.State == "done" {
				j.done[e.Key] = true
			}
		}
		if err := scanner.Err(); err != nil {
			return nil, err
		}
	}
	j.file, err = os.OpenFile(path, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0o600)
	if err != nil {
		return nil, err
	}
	if len(existing) == 0 {
		if err := j.write(textVectorEntry{Kind: "header", Selection: sel.SHA256, Collection: sel.Collection}); err != nil {
			j.file.Close()
			return nil, err
		}
	}
	return j, nil
}

func (j *textVectorJournal) write(e textVectorEntry) error {
	e.At = time.Now().UTC()
	data, err := json.Marshal(e)
	if err != nil {
		return err
	}
	if _, err := j.file.Write(append(data, '\n')); err != nil {
		return err
	}
	return j.file.Sync()
}

func (j *textVectorJournal) close() error {
	err := j.file.Close()
	if lerr := j.lock.Close(); err == nil {
		err = lerr
	}
	return err
}

// DeleteTextVectors runs the migration of one selection. Each batch is re-read
// by its scoped refs (kb_id, doc_id, id: a point that moved to another
// document or dataset is refused by the read) and every row must be present
// with its selected evidence digest before the batch's delete is journalled
// and sent. A dry run performs the reads and checks only.
func DeleteTextVectors(ctx context.Context, cfg TextVectorDeleteConfig) (TextVectorDeleteReport, error) {
	report := TextVectorDeleteReport{DryRun: cfg.DryRun}
	sel := cfg.Selection
	if sel == nil || cfg.Store == nil {
		return report, errors.New("text vector delete: selection and store are required")
	}
	logf := cfg.Log
	if logf == nil {
		logf = func(string, ...any) {}
	}
	batches := textVectorBatches(sel.Rows)
	report.Batches, report.Rows = len(batches), len(sel.Rows)
	var journal *textVectorJournal
	if !cfg.DryRun {
		if cfg.StateDir == "" {
			return report, errors.New("text vector delete: a state directory is required")
		}
		var err error
		if journal, err = openTextVectorJournal(cfg.StateDir, sel); err != nil {
			return report, err
		}
		defer journal.close()
	}
	for _, batch := range batches {
		if journal != nil && journal.done[batch.key] {
			report.Skipped += len(batch.rows)
			continue
		}
		refs := make([]qdrant.ScopedID, len(batch.rows))
		ids := make([]string, len(batch.rows))
		for i, row := range batch.rows {
			refs[i] = qdrant.ScopedID{ID: row.ID, Scope: qdrant.Scope{DatasetID: row.KBID, DocID: row.DocID}}
			ids[i] = row.StorageID
		}
		payloads, err := cfg.Store.GetPointsPayloads(ctx, []string{sel.Collection}, refs)
		if err != nil {
			return report, fmt.Errorf("batch %s: re-read: %w", batch.key, err)
		}
		for _, row := range batch.rows {
			payload, ok := payloads[row.ID]
			if !ok {
				return report, fmt.Errorf("batch %s: point %s (%s) is missing", batch.key, row.ID, row.StorageID)
			}
			if payload["kb_id"] != row.KBID || payload["doc_id"] != row.DocID {
				return report, fmt.Errorf("batch %s: point %s is outside its selected dataset or document", batch.key, row.ID)
			}
			digest, err := evidenceSHA256(payload)
			if err != nil {
				return report, fmt.Errorf("batch %s: point %s: %w", batch.key, row.ID, err)
			}
			if digest != row.EvidenceSHA256 {
				return report, fmt.Errorf("batch %s: point %s evidence digest %s differs from the selection's %s", batch.key, row.ID, digest, row.EvidenceSHA256)
			}
		}
		report.Checked += len(batch.rows)
		if cfg.DryRun {
			continue
		}
		if err := journal.write(textVectorEntry{Kind: "batch", Key: batch.key, State: "begin", IDs: ids}); err != nil {
			return report, err
		}
		n, err := cfg.Store.DeleteTextSimilarityVectors(ctx, sel.Collection, refs)
		if err != nil {
			return report, fmt.Errorf("batch %s: delete: %w", batch.key, err)
		}
		if n != len(refs) {
			return report, fmt.Errorf("batch %s: delete covered %d of %d refs", batch.key, n, len(refs))
		}
		if err := journal.write(textVectorEntry{Kind: "batch", Key: batch.key, State: "done"}); err != nil {
			return report, err
		}
		report.Deleted += n
	}
	logf("text vector delete %s: %d batches, %d rows, %d checked, %d deleted, %d skipped (dry run %v)",
		sel.Collection, report.Batches, report.Rows, report.Checked, report.Deleted, report.Skipped, report.DryRun)
	return report, nil
}
