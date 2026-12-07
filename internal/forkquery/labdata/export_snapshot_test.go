package labdata

import (
	"context"
	"database/sql"
	"database/sql/driver"
	"errors"
	"io"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"
)

// snapshotFixture is an exporter over prodSQLite (the given knowledgebase row,
// the fixture document) and a fake Qdrant holding the fixture points under the
// row's vision generation, after selectScope; visualGraph selects the
// dataset's visual graph.
type snapshotFixture struct {
	e      *Exporter
	exec   func(stmt string, args ...any)
	qdrant *fakeQdrant
	url    string
	ledger *Ledger
}

func newSnapshotFixture(t *testing.T, kb Row, visualGraph bool) *snapshotFixture {
	t.Helper()
	generation, err := rowVisionGeneration(kb)
	if err != nil {
		t.Fatal(err)
	}
	return newSnapshotFixtureAt(t, kb, visualGraph, generation)
}

// newSnapshotFixtureAt seeds the fake Qdrant at the given generation, which
// need not be the row's (a row the export refuses).
func newSnapshotFixtureAt(t *testing.T, kb Row, visualGraph bool, generation int64) *snapshotFixture {
	t.Helper()
	prod, exec := prodSQLite(t, map[string][]Row{"knowledgebase": {kb}, "document": {fixtureDocumentRow()}})
	q, server := newFakeQdrant(t)
	points := fixtureStorePoints(t)
	sel := Selection{TenantID: fixtureTenant, Datasets: []Dataset{{ID: fixtureKB, DocIDs: []string{fixtureDoc}, VisualGraph: true}}}
	for _, store := range mustStores(t, sel, generationsAt(sel, generation)) {
		q.addPoints(t, store.Collection, points[store.Name]...)
	}
	qledger, err := OpenLedger(filepath.Join(fastTempDir(t), "qdrant.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { qledger.Close() })
	cfg := ExportConfig{Dir: fastTempDir(t), TenantID: fixtureTenant, DatasetNames: []string{"Psychology"}, Pause: time.Millisecond}
	if visualGraph {
		cfg.VisualGraphDatasets = []string{"Psychology"}
	}
	e := newExporter(cfg)
	e.mysql, e.qdrant = prod, NewProdQdrant(server.URL, qledger)
	if err := e.selectScope(t.Context()); err != nil {
		t.Fatal(err)
	}
	return &snapshotFixture{e: e, exec: exec, qdrant: q, url: server.URL, ledger: qledger}
}

// A dataset-level task (a visual-graph build runs under doc_id
// graph_raptor_x) is read by the ids the knowledgebase row names: recorded,
// compared before/after, and refused while it runs. The abandoned task
// production's TCM names (0.392398 since 2026-08-01) passes.
func TestSnapshotRecordsAndRefusesDatasetTasks(t *testing.T) {
	now := time.Now().UnixMilli()
	f := newSnapshotFixture(t, fixtureKnowledgebaseRow(), false)
	before, err := f.e.snapshot(t.Context())
	if err != nil {
		t.Fatalf("the abandoned, failed and finished dataset tasks refused the snapshot: %v", err)
	}
	if !reflect.DeepEqual(before.Tasks, fixtureTaskStates()) {
		t.Fatalf("tasks %+v, want %+v", before.Tasks, fixtureTaskStates())
	}

	for name, c := range map[string]struct {
		stmt    string
		args    []any
		refused string // snapshot error; "" passes the snapshot
		changed bool   // compareSnapshots against before fails
	}{
		"abandoned task moves (stale stamp)": {stmt: `UPDATE task SET progress = 0.4 WHERE id = ?`, args: []any{fixtureVGTask}, changed: true},
		"abandoned task restamped":           {stmt: `UPDATE task SET update_time = 1785607798003 WHERE id = ?`, args: []any{fixtureVGTask}, changed: true},
		"task row gone":                      {stmt: `DELETE FROM task WHERE id = ?`, args: []any{fixtureVGTask}, changed: true},
		"build running":                      {stmt: `UPDATE task SET progress = 0.5, update_time = ? WHERE id = ?`, args: []any{now, fixtureVGTask}, refused: "dataset tasks " + fixtureVGTask + " are in flight"},
		"build starting at 0":                {stmt: `UPDATE task SET progress = 0, update_time = ? WHERE id = ?`, args: []any{now, fixtureVGTask}, refused: "are in flight"},
		"running, update_time NULL":          {stmt: `UPDATE task SET progress = 0.5, update_time = NULL WHERE id = ?`, args: []any{fixtureVGTask}, refused: "update_time"},
		"progress unparsable":                {stmt: `UPDATE task SET progress = 'x' WHERE id = ?`, args: []any{fixtureVGTask}, refused: "progress"},
		"finished just now":                  {stmt: `UPDATE task SET progress = 1, update_time = ? WHERE id = ?`, args: []any{now, fixtureVGTask}, changed: true},
		"failed just now":                    {stmt: `UPDATE task SET progress = -1, update_time = ? WHERE id = ?`, args: []any{now, fixtureVGTask}, changed: true},
		"another tenant's task runs":         {stmt: `INSERT INTO task VALUES ('aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', 'graph_raptor_x', 0.5, ?)`, args: []any{now}},
	} {
		t.Run(name, func(t *testing.T) {
			f := newSnapshotFixture(t, fixtureKnowledgebaseRow(), false)
			f.exec(c.stmt, c.args...)
			after, err := f.e.snapshot(t.Context())
			if c.refused != "" {
				if err == nil || !strings.Contains(err.Error(), c.refused) {
					t.Fatalf("snapshot %v, want a refusal naming %q", err, c.refused)
				}
				return
			}
			if err != nil {
				t.Fatalf("snapshot refused: %v", err)
			}
			err = compareSnapshots(before, after)
			if c.changed && (err == nil || !strings.Contains(err.Error(), "dataset task "+fixtureVGTask)) {
				t.Fatalf("compare %v, want the task change", err)
			}
			if !c.changed && err != nil {
				t.Fatalf("compare refused: %v", err)
			}
		})
	}

	// A dataset naming no task sends no task statement ({ids} refuses an
	// empty list, and a refused render fails the ledger check).
	kb := fixtureKnowledgebaseRow()
	for column := range kb {
		if strings.HasSuffix(column, "_task_id") {
			kb[column] = nil
		}
	}
	none := newSnapshotFixture(t, kb, false)
	s, err := none.e.snapshot(t.Context())
	if err != nil || len(s.Tasks) != 0 {
		t.Fatalf("no task ids: %+v %v", s, err)
	}
	entries, err := ReadLedger(none.e.mysql.ledger.file.Name())
	if err != nil {
		t.Fatal(err)
	}
	for _, entry := range entries {
		if strings.Contains(entry.Target, "FROM task WHERE id IN") || entry.Refused != "" {
			t.Fatalf("no task ids, ledger entry %+v", entry)
		}
	}
}

// The visual-graph store's (id, source_id) is digested before and after
// (a source_id-only scroll without vectors) and from the copy; a source_id
// rewritten in place by the purge of a non-selected document, with ids,
// filter membership and counts unchanged, fails the comparison.
func TestSnapshotDigestsVisualGraphSources(t *testing.T) {
	f := newSnapshotFixture(t, fixtureKnowledgebaseRow(), true)
	before, err := f.e.snapshot(t.Context())
	if err != nil {
		t.Fatal(err)
	}
	want := NewDigester()
	for _, p := range fixtureStorePoints(t)["visual_graph"] {
		reduced, err := sourcePoint(p)
		if err != nil {
			t.Fatal(err)
		}
		_ = want.Add(reduced)
	}
	key := "visual_graph/" + fixtureKB
	if before.Sources[key] != want.Sum() || len(before.Sources) != 1 {
		t.Fatalf("sources %v, want %s", before.Sources, want.Sum())
	}
	if len(f.qdrant.scrolls) != 1 {
		t.Fatalf("snapshot sent %d scrolls, want 1", len(f.qdrant.scrolls))
	}
	body := f.qdrant.scrolls[0]
	selector, _ := body["with_payload"].(map[string]any)
	include, _ := selector["include"].([]any)
	if body["with_vector"] != false || len(include) != 1 || include[0] != "source_id" {
		t.Fatalf("source scroll body %v", body)
	}

	stores := mustStores(t, f.e.manifest.Selection, generationsAt(f.e.manifest.Selection, 0))
	copied, err := f.e.exportStore(t.Context(), stores[1])
	if err != nil || stores[1].Name != "visual_graph" {
		t.Fatalf("%v %v", stores[1].Name, err)
	}
	if copied.Sources != want.Sum() {
		t.Fatalf("copied sources %s, want %s", copied.Sources, want.Sum())
	}
	if err := checkCopiedSources(before, []StoreResult{*copied}); err != nil {
		t.Fatal(err)
	}
	if err := checkCopiedSources(before, nil); err == nil {
		t.Fatal("a snapshot store without its copy passed")
	}

	// The purge of a non-selected document detaches it from a shared row.
	const otherDoc = "20fd28667051bc27f0c9b80a6194b97c"
	shared := fixturePoint(t, `{"id":"0000344a-a28e-50e8-b345-bba85e602d1d","payload":{"kb_id":"`+fixtureKB+`","source_id":["`+fixtureDoc+`","`+otherDoc+`"],"visual_graph_kwd":"vg1","knowledge_graph_kwd":"relation","weight_int":4,"available_int":0},"vector":{"dense":[0.5,0.5],"sparse":{"indices":[],"values":[]},"text_lexical":{"indices":[4],"values":[1]}}}`)
	f.qdrant.addPoints(t, textCollection(fixtureTenant), shared)
	after, err := f.e.snapshot(t.Context())
	if err != nil {
		t.Fatal(err)
	}
	if after.Counts[key] != before.Counts[key] {
		t.Fatalf("count moved %d -> %d", before.Counts[key], after.Counts[key])
	}
	if err := compareSnapshots(before, after); err == nil || !strings.Contains(err.Error(), "source_id digest "+key) {
		t.Fatalf("a source_id rewrite passed compareSnapshots: %v", err)
	}
	// The same rewrite between the before snapshot and the copy.
	g := newSnapshotFixture(t, fixtureKnowledgebaseRow(), true)
	g.qdrant.addPoints(t, textCollection(fixtureTenant), shared)
	recopied, err := g.e.exportStore(t.Context(), stores[1])
	if err != nil {
		t.Fatal(err)
	}
	if err := checkCopiedSources(before, []StoreResult{*recopied}); err == nil {
		t.Fatal("a copy taken after a source_id rewrite passed")
	}

	// A dataset without a copied visual graph sends no source scroll.
	plain := newSnapshotFixture(t, fixtureKnowledgebaseRow(), false)
	s, err := plain.e.snapshot(t.Context())
	if err != nil || len(s.Sources) != 0 || len(plain.qdrant.scrolls) != 0 {
		t.Fatalf("no visual graph: sources %v, %d scrolls, %v", s.Sources, len(plain.qdrant.scrolls), err)
	}
}

// cannedConnector is a database/sql connector whose server answers
// selectActiveTasks with the given columns and rows and every other query
// with no rows: it stands in for a count answer COUNT(*) on a real engine
// never gives (no row, two rows, a non-numeric or NULL n).
type cannedConnector struct {
	columns []string
	rows    [][]driver.Value
}

func (c cannedConnector) Connect(context.Context) (driver.Conn, error) { return cannedConn{c}, nil }
func (c cannedConnector) Driver() driver.Driver                        { return nil }

type cannedConn struct{ c cannedConnector }

func (cannedConn) Prepare(string) (driver.Stmt, error) { return nil, errors.New("canned: no prepare") }
func (cannedConn) Close() error                        { return nil }
func (cannedConn) Begin() (driver.Tx, error)           { return nil, errors.New("canned: no transactions") }

func (c cannedConn) QueryContext(_ context.Context, query string, _ []driver.NamedValue) (driver.Rows, error) {
	if strings.HasPrefix(query, "SELECT COUNT(*) AS n FROM task ") {
		return &cannedRows{columns: c.c.columns, rows: c.c.rows}, nil
	}
	return &cannedRows{columns: []string{"id"}}, nil
}

type cannedRows struct {
	columns []string
	rows    [][]driver.Value
	next    int
}

func (r *cannedRows) Columns() []string { return r.columns }
func (r *cannedRows) Close() error      { return nil }
func (r *cannedRows) Next(dest []driver.Value) error {
	if r.next >= len(r.rows) {
		return io.EOF
	}
	copy(dest, r.rows[r.next])
	r.next++
	return nil
}

// A missing, repeated, non-numeric or NULL active-task count refuses the
// snapshot instead of reading as 0.
func TestSnapshotRefusesAnUnreadableTaskCount(t *testing.T) {
	for name, c := range map[string]struct {
		rows [][]driver.Value
		want string
	}{
		"no row":      {nil, "active task count: 0 rows"},
		"two rows":    {[][]driver.Value{{int64(0)}, {int64(0)}}, "active task count: 2 rows"},
		"non-numeric": {[][]driver.Value{{"zero"}}, `active task count "zero"`},
		"NULL":        {[][]driver.Value{{nil}}, `active task count ""`},
	} {
		t.Run(name, func(t *testing.T) {
			db := sql.OpenDB(cannedConnector{columns: []string{"n"}, rows: c.rows})
			db.SetMaxOpenConns(1)
			conn, err := db.Conn(t.Context())
			if err != nil {
				t.Fatal(err)
			}
			ledger, err := OpenLedger(filepath.Join(fastTempDir(t), "mysql.jsonl"))
			if err != nil {
				t.Fatal(err)
			}
			p := &ProdMySQL{db: db, conn: conn, ledger: ledger}
			t.Cleanup(func() { ledger.Close(); p.Close() })
			e := newExporter(ExportConfig{})
			e.mysql = p
			e.manifest.Selection = Selection{TenantID: fixtureTenant, Datasets: []Dataset{{ID: fixtureKB, DocIDs: []string{fixtureDoc}}}}
			if _, err := e.snapshot(t.Context()); err == nil || !strings.Contains(err.Error(), c.want) {
				t.Fatalf("snapshot %v, want %q", err, c.want)
			}
		})
	}
	// The one numeric row passes the count (the snapshot then needs Qdrant).
	if n, err := activeTaskCount([]Row{row(map[string]string{"n": "0"})}); err != nil || n != 0 {
		t.Fatalf("count 0: %d %v", n, err)
	}
}
