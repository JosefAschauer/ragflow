package store

import (
	"os"
	"path/filepath"
	"strconv"
	"syscall"
	"unicode/utf8"

	"go.uber.org/zap"

	"ragflow/internal/common"
	"ragflow/internal/forkeval/py"
	"ragflow/internal/pyvalue"
)

// unionFields is gold_set_service._UNION_FIELDS.
var unionFields = []string{"gold_citations", "negatives", "figure_targets", "answer_contains", "gold_facts",
	"evidence_anchors", "expect_retrieval_query_contains", "expect_retrieval_query_excludes"}

func isUnionField(key string) bool {
	for _, f := range unionFields {
		if f == key {
			return true
		}
	}
	return false
}

// caseKey is gold_set_service._case_key: "question:<stripped question>", else
// "turns:<the stripped non-empty turns>", else none (ok false). The turns key
// is an identity only; it is encoded with JSONDumps (the fork's compact
// separators make no difference to equality).
func caseKey(c *pyvalue.Dict) (string, bool, error) {
	q, _ := c.Get("question")
	if question := pyvalue.Strip(py.StrOr(q)); question != "" {
		return "question:" + question, true, nil
	}
	raw, _ := c.Get("turns")
	items, err := py.IterOr(raw)
	if err != nil {
		return "", false, err
	}
	var turns []any
	for _, t := range items {
		if s := pyvalue.Strip(pyvalue.Str(t)); s != "" {
			turns = append(turns, s)
		}
	}
	if len(turns) > 0 {
		return "turns:" + pyvalue.JSONDumps(turns), true, nil
	}
	return "", false, nil
}

// loadJSON reads a stored JSON file: (value, found, syntaxError, err). A
// missing file is not found; a JSON syntax error is reported apart from a
// failed read (not UTF-8, an I/O error, a ValueError of json.loads).
func loadJSON(path string) (any, bool, bool, error) {
	text, err := readText(path)
	if os.IsNotExist(err) {
		return nil, false, false, nil
	}
	if err != nil {
		return nil, false, false, err
	}
	v, err := pyvalue.JSONLoads(text, maxDepth, pyvalue.SurrogatePass)
	if err == pyvalue.ErrJSONSyntax {
		return nil, true, true, nil
	}
	if err != nil {
		return nil, true, false, err
	}
	return v, true, false, nil
}

// ReadManaged is gold_set_service.read_managed_cases: the managed cases with
// a key, each with "source": "managed"; a missing or unparsable file is empty.
func (s *Store) ReadManaged(datasetID string) ([]any, error) {
	if !s.Enabled() {
		return nil, ErrNotConfigured
	}
	data, found, syntax, err := loadJSON(s.ManagedPath(datasetID))
	if err != nil {
		return nil, err
	}
	if !found || syntax {
		return []any{}, nil
	}
	cases := data
	if d, isDict := data.(*pyvalue.Dict); isDict {
		cases, _ = d.Get("cases")
	}
	items, err := py.IterOr(cases)
	if err != nil {
		return nil, err
	}
	out := []any{}
	for _, item := range items {
		c, isDict := item.(*pyvalue.Dict)
		if !isDict {
			continue
		}
		if _, ok, err := caseKey(c); err != nil {
			return nil, err
		} else if !ok {
			continue
		}
		cp := copyDict(c)
		cp.Set("source", "managed")
		out = append(out, cp)
	}
	return out, nil
}

// WriteManaged is gold_set_service.write_managed_cases, durable (D7): the
// cases that are objects with a key, "source" dropped, written as
// {"dataset_id", "cases"} under gold_sets/<safe id>.lock (flock), to a unique
// temp file, fsynced, renamed over the managed file, the directory fsynced.
// JSON is written with json.dumps' default separators, without indent (D7).
// Output that is not UTF-8 (a lone surrogate) is refused before any write.
func (s *Store) WriteManaged(datasetID string, cases []any) error {
	if !s.Enabled() {
		return ErrNotConfigured
	}
	clean := []any{}
	for _, item := range cases {
		c, isDict := item.(*pyvalue.Dict)
		if !isDict {
			continue
		}
		if _, ok, err := caseKey(c); err != nil {
			return err
		} else if !ok {
			continue
		}
		out := pyvalue.NewDict()
		for _, k := range c.Keys() {
			if k != "source" {
				v, _ := c.Get(k)
				out.Set(k, v)
			}
		}
		clean = append(clean, out)
	}
	payload := pyvalue.NewDict()
	payload.Set("dataset_id", datasetID)
	payload.Set("cases", clean)
	text := pyvalue.JSONDumps(payload)
	if !utf8.ValidString(text) {
		return errSurrogate()
	}
	dir := s.cfg.GoldSetDir
	safe := ManagedSafeID(datasetID)
	return s.replaceLocked(dir, filepath.Join(dir, safe+".lock"), safe, filepath.Join(dir, safe+".json"), []byte(text))
}

// replaceLocked writes data to target atomically under an exclusive flock on
// lockPath: unique temp file in dir, written, fsynced, renamed, dir fsynced.
func (s *Store) replaceLocked(dir, lockPath, prefix, target string, data []byte) error {
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	unlock, err := lockFile(lockPath)
	if err != nil {
		return err
	}
	defer unlock()
	return replaceFile(s.fs, dir, prefix, target, data)
}

// lockFile takes an exclusive flock on path (created when absent).
func lockFile(path string) (func(), error) {
	f, err := os.OpenFile(path, os.O_CREATE|os.O_RDWR, 0o644)
	if err != nil {
		return nil, err
	}
	if err := syscall.Flock(int(f.Fd()), syscall.LOCK_EX); err != nil {
		f.Close()
		return nil, err
	}
	return func() {
		_ = syscall.Flock(int(f.Fd()), syscall.LOCK_UN)
		f.Close()
	}, nil
}

// replaceFile writes data to a unique temp file in dir, fsyncs it and renames
// it onto target; the temp file is removed on any failure before the rename.
// Once the rename succeeded the file is committed: a failed directory fsync
// is logged, not returned (the fork's writers make none).
func replaceFile(fs FS, dir, prefix, target string, data []byte) error {
	tmp, err := os.CreateTemp(dir, prefix+".*.tmp")
	if err != nil {
		return err
	}
	name := tmp.Name()
	ok := false
	defer func() {
		if !ok {
			_ = os.Remove(name)
		}
	}()
	if _, err := tmp.Write(data); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Sync(); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	if err := os.Rename(name, target); err != nil {
		return err
	}
	ok = true
	if err := fs.SyncDir(dir); err != nil {
		common.Warn("eval store: directory fsync after replace failed", zap.String("dir", dir), zap.Error(err))
	}
	return nil
}

// errSurrogate is what CPython's utf-8 file write raises for a lone surrogate.
func errSurrogate() error {
	return &py.Exc{Type: "UnicodeEncodeError", Msg: "'utf-8' codec can't encode a surrogate: surrogates not allowed"}
}

func copyDict(d *pyvalue.Dict) *pyvalue.Dict {
	out := pyvalue.NewDict()
	for _, k := range d.Keys() {
		v, _ := d.Get(k)
		out.Set(k, v)
	}
	return out
}

// orderedCases is a dict keyed by a string, in insertion order.
type orderedCases struct {
	keys []string
	byID map[string]*pyvalue.Dict
}

func (o *orderedCases) get(key string) *pyvalue.Dict { return o.byID[key] }

func (o *orderedCases) set(key string, c *pyvalue.Dict) {
	if o.byID == nil {
		o.byID = map[string]*pyvalue.Dict{}
	}
	if _, ok := o.byID[key]; !ok {
		o.keys = append(o.keys, key)
	}
	o.byID[key] = c
}

// Captured is gold_set_service.captured_cases_for_dataset: the journal's
// verdicts for this dataset folded into cases keyed by question.
func (s *Store) Captured(datasetID string) ([]*pyvalue.Dict, error) {
	if !s.Enabled() {
		return nil, ErrNotConfigured
	}
	entries, err := s.journalEntries()
	if err != nil {
		return nil, err
	}
	wanted := pyvalue.Strip(datasetID)
	var byQ orderedCases
	for _, entry := range entries {
		prov, err := py.GetOrEmpty(entry, "provenance")
		if err != nil {
			return nil, err
		}
		citation, err := py.GetOrEmpty(prov, "citation")
		if err != nil {
			return nil, err
		}
		ds, err := py.Get(citation, "dataset_id")
		if err != nil {
			return nil, err
		}
		if pyvalue.Strip(py.StrOr(ds)) != wanted {
			continue
		}
		q, _ := py.Get(entry, "question")
		question := pyvalue.Strip(py.StrOr(q))
		if question == "" {
			continue
		}
		c := byQ.get(question)
		if c == nil {
			id, _ := py.Get(entry, "id")
			c = pyvalue.NewDict()
			c.Set("id", py.Or(id, "cap-"+strconv.Itoa(len(byQ.keys))))
			c.Set("question", question)
			c.Set("gold_citations", []any{})
			c.Set("negatives", []any{})
			c.Set("figure_targets", []any{})
			c.Set("source", "captured")
			byQ.set(question, c)
		}
		v, _ := py.Get(prov, "verdict")
		verdict := pyvalue.Lower(py.StrOr(v))
		docName, _ := py.Get(citation, "doc_name")
		docID, _ := py.Get(citation, "doc_id")
		ref := pyvalue.NewDict()
		ref.Set("doc", py.Or(py.Or(docName, docID), ""))
		if page, _ := py.Get(citation, "page"); page != nil {
			ref.Set("page", page)
		}
		imageID, _ := py.Get(citation, "image_id")
		if pyvalue.Truthy(imageID) {
			ref.Set("region", imageID)
		}
		switch verdict {
		case "correct":
			raw, _ := py.Get(entry, "gold_citations")
			items := []any{ref}
			if pyvalue.Truthy(raw) {
				if items, err = py.Iter(raw); err != nil {
					return nil, err
				}
			}
			golds, _ := c.Get("gold_citations")
			list := golds.([]any)
			for _, item := range items {
				g, isDict := item.(*pyvalue.Dict)
				if !isDict {
					return nil, &py.Exc{Type: "TypeError", Msg: "lab: a journal gold citation that is not an object (" + py.TypeName(item) + ")"}
				}
				g = copyDict(g)
				if region, _ := g.Get("region"); !pyvalue.Truthy(region) && pyvalue.Truthy(imageID) {
					g.Set("region", imageID)
				}
				if !py.Contains(list, g) {
					list = append(list, g)
				}
			}
			c.Set("gold_citations", list)
		case "wrong", "missing":
			negs, _ := c.Get("negatives")
			list := negs.([]any)
			if doc, _ := ref.Get("doc"); pyvalue.Truthy(doc) && !py.Contains(list, ref) {
				c.Set("negatives", append(list, ref))
			}
		}
		raw, _ := py.Get(entry, "figure_targets")
		items, err := py.IterOr(raw)
		if err != nil {
			return nil, err
		}
		fts, _ := c.Get("figure_targets")
		list := fts.([]any)
		for _, ft := range items {
			if !py.Contains(list, ft) {
				list = append(list, ft)
			}
		}
		c.Set("figure_targets", list)
	}
	out := make([]*pyvalue.Dict, 0, len(byQ.keys))
	for _, k := range byQ.keys {
		out = append(out, byQ.byID[k])
	}
	return out, nil
}

// GoldSet is gold_set_service.get_gold_set: captured cases then managed
// cases merged by key; union fields unioned (Python membership, py.Contains),
// other managed fields win, "source" managed | captured | both.
func (s *Store) GoldSet(datasetID string) ([]any, error) {
	captured, err := s.Captured(datasetID)
	if err != nil {
		return nil, err
	}
	managed, err := s.ReadManaged(datasetID)
	if err != nil {
		return nil, err
	}
	all := make([]*pyvalue.Dict, 0, len(captured)+len(managed))
	all = append(all, captured...)
	for _, m := range managed {
		all = append(all, m.(*pyvalue.Dict))
	}
	var merged orderedCases
	sources := map[string][]string{}
	for _, c := range all {
		key, ok, err := caseKey(c)
		if err != nil {
			return nil, err
		}
		if !ok {
			continue
		}
		src, has := c.Get("source")
		if !has {
			src = "captured"
		}
		srcText := pyvalue.Str(src)
		if m := merged.get(key); m == nil {
			item := pyvalue.NewDict()
			for _, k := range c.Keys() {
				if k != "source" && k != "sources" {
					v, _ := c.Get(k)
					item.Set(k, v)
				}
			}
			id, _ := item.Get("id")
			item.Set("id", py.Or(id, "g-"+strconv.Itoa(len(merged.keys))))
			if q, _ := c.Get("question"); pyvalue.Truthy(q) {
				item.Set("question", pyvalue.Strip(pyvalue.Str(q)))
			}
			for _, f := range unionFields {
				v, _ := c.Get(f)
				items, err := py.IterOr(v)
				if err != nil {
					return nil, err
				}
				item.Set(f, append([]any{}, items...))
			}
			item.Set("sources", nil) // the set's position; filled below
			sources[key] = []string{srcText}
			merged.set(key, item)
		} else {
			for _, f := range unionFields {
				v, _ := c.Get(f)
				items, err := py.IterOr(v)
				if err != nil {
					return nil, err
				}
				cur, _ := m.Get(f)
				list := cur.([]any)
				for _, it := range items {
					if !py.Contains(list, it) {
						list = append(list, it)
					}
				}
				m.Set(f, list)
			}
			for _, k := range c.Keys() {
				if !isUnionField(k) && k != "question" && k != "source" && k != "sources" {
					v, _ := c.Get(k)
					m.Set(k, v)
				}
			}
			if !containsString(sources[key], srcText) {
				sources[key] = append(sources[key], srcText)
			}
		}
	}
	out := []any{}
	for _, key := range merged.keys {
		m := merged.byID[key]
		m.Pop("sources")
		srcs := sources[key]
		if len(srcs) > 1 {
			m.Set("source", "both")
		} else {
			m.Set("source", srcs[0])
		}
		out = append(out, m)
	}
	return out, nil
}

func containsString(list []string, s string) bool {
	for _, x := range list {
		if x == s {
			return true
		}
	}
	return false
}
