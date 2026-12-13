package forkprofile

import (
	"errors"
	"fmt"
	"reflect"
	"strings"
	"sync"
	"testing"

	"ragflow/internal/forkmode/forkmodetest"

	"gorm.io/gorm"
)

// queryCount counts the queries of each table through a callback.
type queryCount struct {
	mu  sync.Mutex
	n   map[string]int
	sql map[string][]string
}

func countQueries(t *testing.T, db *gorm.DB) *queryCount {
	t.Helper()
	q := &queryCount{n: map[string]int{}, sql: map[string][]string{}}
	err := db.Callback().Query().After("gorm:query").Register("x2b_count_"+t.Name(), func(c *gorm.DB) {
		if c.Statement == nil {
			return
		}
		q.mu.Lock()
		q.n[c.Statement.Table]++
		q.sql[c.Statement.Table] = append(q.sql[c.Statement.Table], fmt.Sprintf("%s vars=%v", c.Statement.SQL.String(), c.Statement.Vars))
		q.mu.Unlock()
	})
	if err != nil {
		t.Fatal(err)
	}
	return q
}

func (q *queryCount) of(table string) int {
	q.mu.Lock()
	defer q.mu.Unlock()
	return q.n[table]
}

func (q *queryCount) reset() {
	q.mu.Lock()
	defer q.mu.Unlock()
	q.n = map[string]int{}
}

func normIDs(ids []string) []string {
	if len(ids) == 0 {
		return nil
	}
	return ids
}

// P10: ReadCompileBindings returns, for every requested document, the binding
// ReadCompileBinding returns, and resolves each distinct group list once.
func TestRC650X2bP10_BatchEqualsSingle(t *testing.T) {
	db := bindingDB(t, map[string]any{groupKey: "g2", "llm_id": "pm"})
	seedValidGroups(t, db)
	forkmodetest.On(t)
	addDocConfig(t, db, "doc-a", map[string]any{groupKey: []any{"g1"}})
	addDocConfig(t, db, "doc-b", map[string]any{groupKey: "g1"})
	addDocConfig(t, db, "doc-c", map[string]any{groupKey: []any{"g2", "g1"}, "llm_id": " m1 "})
	addDocConfig(t, db, "doc-e", map[string]any{}) // a row without groups: unbound although the profile binds
	addDocConfig(t, db, "doc-f", map[string]any{groupKey: []any{"g1"}, "llm_id": "m2"})
	// doc-d and doc-missing have no row: the profile's binding.
	docs := []string{"doc-a", "doc-b", "doc-c", "doc-d", "doc-e", "doc-f", "doc-missing"}

	q := countQueries(t, db)
	got, err := ReadCompileBindings(t.Context(), db, "t1", "kb-fork", docs)
	if err != nil {
		t.Fatal(err)
	}
	// Distinct lists: [g1] (a, b, f), [g2 g1] (c), [g2] (d, missing), and the
	// empty list (e) that queries nothing: 1 + 2 + 1 group reads.
	if n := q.of("compilation_template_group"); n != 4 {
		t.Errorf("group reads = %d, want 4 (one per group of each distinct list)", n)
	}
	if n := q.of("fork_dataset_profile"); n != 1 {
		t.Errorf("profile reads = %d, want 1", n)
	}
	if n := q.of("fork_document_config"); n != 1 {
		t.Errorf("fork row reads = %d, want 1", n)
	}
	// The recorded query form: every id bound, none in the SQL text.
	rowSQL := q.sql["fork_document_config"][0]
	t.Logf("fork rows query: %s", rowSQL)
	if !strings.Contains(rowSQL, "doc_id IN (") || strings.Contains(strings.SplitN(rowSQL, " vars=", 2)[0], "doc-") {
		t.Errorf("fork rows query is not a bound doc_id IN: %s", rowSQL)
	}
	if len(got) != len(docs) {
		t.Fatalf("%d entries for %d documents: %v", len(got), len(docs), got)
	}
	for _, doc := range docs {
		single, err := ReadCompileBinding(t.Context(), db, "t1", "kb-fork", doc)
		if err != nil {
			t.Fatal(err)
		}
		b, ok := got[doc]
		if !ok {
			t.Fatalf("%s has no entry", doc)
		}
		if !reflect.DeepEqual(normIDs(b.TemplateIDs), normIDs(single.TemplateIDs)) || b.LLMID != single.LLMID {
			t.Errorf("%s: batch %+v, single %+v", doc, b, single)
		}
	}
	// The cells themselves, so a wrong rule shared by both calls still fails.
	want := map[string]CompileBinding{
		"doc-a": {TemplateIDs: []string{"t-g1"}}, "doc-b": {TemplateIDs: []string{"t-g1"}},
		"doc-c": {TemplateIDs: []string{"t-g2", "t-g1"}, LLMID: "m1"},
		"doc-d": {TemplateIDs: []string{"t-g2"}, LLMID: "pm"}, "doc-e": {},
		"doc-f": {TemplateIDs: []string{"t-g1"}, LLMID: "m2"}, "doc-missing": {TemplateIDs: []string{"t-g2"}, LLMID: "pm"},
	}
	for doc, w := range want {
		if b := got[doc]; !reflect.DeepEqual(normIDs(b.TemplateIDs), w.TemplateIDs) || b.LLMID != w.LLMID {
			t.Errorf("%s = %+v, want %+v", doc, b, w)
		}
	}
}

// The fork rows are read in queries of at most 1000 ids.
func TestRC650X2bP10_ForkRowReadsAreChunked(t *testing.T) {
	db := bindingDB(t, map[string]any{groupKey: "g1"})
	seedValidGroups(t, db)
	forkmodetest.On(t)
	docs := make([]string, 0, 1001)
	for i := range 1001 {
		docs = append(docs, fmt.Sprintf("doc-%04d", i))
	}
	addDocConfig(t, db, docs[1000], map[string]any{groupKey: "g2"})
	q := countQueries(t, db)
	got, err := ReadCompileBindings(t.Context(), db, "t1", "kb-fork", docs)
	if err != nil {
		t.Fatal(err)
	}
	if n := q.of("fork_document_config"); n != 2 {
		t.Errorf("fork row reads = %d, want 2 for 1001 documents", n)
	}
	if b := got[docs[1000]]; !reflect.DeepEqual(b.TemplateIDs, []string{"t-g2"}) {
		t.Errorf("document in the second chunk = %+v", b)
	}
	if b := got[docs[0]]; !reflect.DeepEqual(b.TemplateIDs, []string{"t-g1"}) {
		t.Errorf("document in the first chunk = %+v", b)
	}
}

// No fork profile and fork mode off give an empty map and no error; a
// database error gives no map.
func TestRC650X2bP10_NoProfileAndErrors(t *testing.T) {
	db := bindingDB(t, map[string]any{groupKey: "g1"})
	seedValidGroups(t, db)
	forkmodetest.On(t)
	got, err := ReadCompileBindings(t.Context(), db, "t1", "kb-plain", []string{"doc-1"})
	if err != nil || len(got) != 0 {
		t.Errorf("no profile: %v, %v", got, err)
	}
	forkmodetest.Off(t)
	got, err = ReadCompileBindings(t.Context(), db, "t1", "kb-fork", []string{"doc-1"})
	if err != nil || len(got) != 0 {
		t.Errorf("fork mode off: %v, %v", got, err)
	}
	forkmodetest.On(t)
	for _, table := range []string{"fork_document_config", "compilation_template_group", "compilation_template"} {
		t.Run("error on "+table, func(t *testing.T) {
			db := bindingDB(t, map[string]any{groupKey: "g1"})
			seedValidGroups(t, db)
			addDocConfig(t, db, "doc-1", map[string]any{groupKey: "g1"})
			err := db.Callback().Query().After("gorm:query").Register("x2b_err_"+t.Name(), func(c *gorm.DB) {
				if c.Statement != nil && c.Statement.Table == table {
					c.AddError(errors.New("forced"))
				}
			})
			if err != nil {
				t.Fatal(err)
			}
			got, err := ReadCompileBindings(t.Context(), db, "t1", "kb-fork", []string{"doc-1"})
			if err == nil || got != nil {
				t.Fatalf("got %v, err %v", got, err)
			}
			if !strings.Contains(err.Error(), "forced") {
				t.Fatalf("error does not wrap the cause: %v", err)
			}
		})
	}
}
