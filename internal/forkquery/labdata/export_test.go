package labdata

import (
	"context"
	"database/sql"
	"fmt"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// newVGTask is a visual-graph task id production would queue next.
const newVGTask = "f00df00d8d9511f1a2b67dc5da5b98f6"

// kbRowChanges are knowledgebase row edits production makes while it parses
// other documents of the dataset (volatile: the export passes) and edits of
// columns the import uses or that mark a dataset-level task (included: the
// export fails).
var (
	kbVolatileChanges = map[string]func(Row){
		"doc_num":     func(r Row) { r["doc_num"] = strPtr("56") },
		"chunk_num":   func(r Row) { r["chunk_num"] = strPtr("16010") },
		"token_num":   func(r Row) { r["token_num"] = strPtr("4999999") },
		"update_time": func(r Row) { r["update_time"] = strPtr("1789000000999") },
		"update_date": func(r Row) { r["update_date"] = strPtr("2026-10-09 12:00:00") },
	}
	kbIncludedChanges = map[string]func(Row){
		"parser_config": func(r Row) {
			r["parser_config"] = strPtr(strings.Replace(*r["parser_config"], `"chunk_token_num":512`, `"chunk_token_num":256`, 1))
		},
		"vision setting in parser_config": func(r Row) {
			r["parser_config"] = strPtr(strings.Replace(*r["parser_config"], `"vision_quantization":"none"`, `"vision_quantization":"binary"`, 1))
		},
		"embd_id":                func(r Row) { r["embd_id"] = strPtr("ffffffffffffffffffffffffffffffff") },
		"tenant_embd_id to NULL": func(r Row) { r["tenant_embd_id"] = nil },
		"NULL description set":   func(r Row) { r["description"] = strPtr("") },
		"visual_graph_task_id":   func(r Row) { r["visual_graph_task_id"] = strPtr(newVGTask) },
		"vision_generation":      func(r Row) { r["vision_generation"] = strPtr("1") },
		"new column":             func(r Row) { r["new_column"] = strPtr("x") },
		"column gone":            func(r Row) { delete(r, "permission") },
	}
)

func TestCompareSnapshots(t *testing.T) {
	snapshot := func(kbChange func(Row)) *Snapshot {
		kb := fixtureKnowledgebaseRow()
		if kbChange != nil {
			kbChange(kb)
		}
		return &Snapshot{
			Documents: map[string]DocState{"d1": {Run: "3", Progress: "1", ChunkNum: "52", UpdateTime: "1789723180000"}},
			Datasets:  map[string]DatasetState{fixtureKB: datasetState(kb)},
			Counts:    map[string]int64{"text/kb": 52, "visual_graph/kb": 7, "vision/kb": 9},
			Tasks:     fixtureTaskStates(),
			Sources:   map[string]string{"visual_graph/kb": "0"},
		}
	}
	if err := compareSnapshots(snapshot(nil), snapshot(nil)); err != nil {
		t.Fatal(err)
	}
	for name, change := range kbVolatileChanges {
		if err := compareSnapshots(snapshot(nil), snapshot(change)); err != nil {
			t.Errorf("dataset %s changed by a parse elsewhere refused: %v", name, err)
		}
	}
	for name, change := range kbIncludedChanges {
		if err := compareSnapshots(snapshot(nil), snapshot(change)); err == nil {
			t.Errorf("dataset %s: no change detected", name)
		}
	}
	for name, mutate := range map[string]func(s *Snapshot){
		"document reset": func(s *Snapshot) {
			s.Documents["d1"] = DocState{Run: "0", Progress: "0", ChunkNum: "0", UpdateTime: "1789723190000"}
		},
		"chunk_num":             func(s *Snapshot) { d := s.Documents["d1"]; d.ChunkNum = "51"; s.Documents["d1"] = d },
		"document gone":         func(s *Snapshot) { delete(s.Documents, "d1") },
		"dataset gone":          func(s *Snapshot) { delete(s.Datasets, fixtureKB) },
		"visual graph count":    func(s *Snapshot) { s.Counts["visual_graph/kb"] = 6 },
		"vision count vanished": func(s *Snapshot) { delete(s.Counts, "vision/kb") },
		"dataset task progress": func(s *Snapshot) { s.Tasks[fixtureVGTask] = TaskState{Progress: "0.4", UpdateTime: "1785607798002"} },
		"dataset task update_time": func(s *Snapshot) {
			s.Tasks[fixtureVGTask] = TaskState{Progress: "0.392398", UpdateTime: "1785607798003"}
		},
		"dataset task row gone":     func(s *Snapshot) { s.Tasks[fixtureVGTask] = TaskState{Absent: true} },
		"dataset task only after":   func(s *Snapshot) { s.Tasks[newVGTask] = TaskState{Absent: true} },
		"dataset task not recorded": func(s *Snapshot) { delete(s.Tasks, fixtureRaptorTask) },
		"source_id digest":          func(s *Snapshot) { s.Sources["visual_graph/kb"] = "1" },
		"source_id digest gone":     func(s *Snapshot) { delete(s.Sources, "visual_graph/kb") },
		"source_id digest only after": func(s *Snapshot) {
			s.Sources["visual_graph/other"] = "2"
		},
	} {
		after := snapshot(nil)
		mutate(after)
		if err := compareSnapshots(snapshot(nil), after); err == nil {
			t.Errorf("%s: no change detected", name)
		}
	}
}

// The exported knowledgebase and document rows are read before the before
// snapshot; a row that changed in between is stale and fails the export.
func TestCheckCachedRows(t *testing.T) {
	snapshot := func() *Snapshot {
		return &Snapshot{
			Documents: map[string]DocState{fixtureDoc: {Run: "3", Progress: "1", ChunkNum: "52", UpdateTime: "1789723180000"}},
			Datasets:  map[string]DatasetState{fixtureKB: datasetState(fixtureKnowledgebaseRow())},
		}
	}
	tables := func() map[string][]Row {
		return map[string][]Row{"document": {fixtureDocumentRow()}, "knowledgebase": {fixtureKnowledgebaseRow()}}
	}
	if err := checkCachedRows(tables(), snapshot()); err != nil {
		t.Fatalf("matching rows refused: %v", err)
	}
	for name, change := range kbVolatileChanges {
		tb := tables()
		change(tb["knowledgebase"][0])
		if err := checkCachedRows(tb, snapshot()); err != nil {
			t.Errorf("dataset %s changed by a parse elsewhere refused: %v", name, err)
		}
	}
	for name, change := range kbIncludedChanges {
		tb := tables()
		change(tb["knowledgebase"][0])
		if err := checkCachedRows(tb, snapshot()); err == nil {
			t.Errorf("dataset %s: not detected", name)
		}
	}
	for name, mutate := range map[string]func(map[string][]Row, *Snapshot){
		"document reset after the selection": func(_ map[string][]Row, s *Snapshot) {
			s.Documents[fixtureDoc] = DocState{Run: "0", Progress: "0", ChunkNum: "0", UpdateTime: "1789723190000"}
		},
		"document update_time": func(_ map[string][]Row, s *Snapshot) {
			d := s.Documents[fixtureDoc]
			d.UpdateTime = "1789723180001"
			s.Documents[fixtureDoc] = d
		},
		"duplicate dataset row": func(tb map[string][]Row, _ *Snapshot) {
			tb["knowledgebase"] = append(tb["knowledgebase"], fixtureKnowledgebaseRow())
		},
		"document gone from snapshot": func(_ map[string][]Row, s *Snapshot) { delete(s.Documents, fixtureDoc) },
		"dataset gone from snapshot":  func(_ map[string][]Row, s *Snapshot) { delete(s.Datasets, fixtureKB) },
		"snapshot document without a row": func(tb map[string][]Row, _ *Snapshot) {
			tb["document"] = nil
		},
		"duplicate document row": func(tb map[string][]Row, _ *Snapshot) {
			tb["document"] = append(tb["document"], fixtureDocumentRow())
		},
		"snapshot dataset without a row": func(tb map[string][]Row, _ *Snapshot) { tb["knowledgebase"] = nil },
	} {
		tb, s := tables(), snapshot()
		mutate(tb, s)
		if err := checkCachedRows(tb, s); err == nil {
			t.Errorf("%s: not detected", name)
		}
	}
}

// prodSQLite is a ProdMySQL over an in-memory SQLite database holding the
// given rows (TEXT columns) and a typed task table, so the export's rendered
// statements run against a SQL engine. exec writes through the same
// connection.
func prodSQLite(t *testing.T, tables map[string][]Row) (*ProdMySQL, func(stmt string, args ...any)) {
	t.Helper()
	db, err := sql.Open("sqlite", ":memory:")
	if err != nil {
		t.Fatal(err)
	}
	db.SetMaxOpenConns(1)
	conn, err := db.Conn(t.Context())
	if err != nil {
		t.Fatal(err)
	}
	exec := func(stmt string, args ...any) {
		t.Helper()
		if _, err := conn.ExecContext(context.Background(), stmt, args...); err != nil {
			t.Fatalf("%s: %v", stmt, err)
		}
	}
	exec(`CREATE TABLE task (id TEXT, doc_id TEXT, progress REAL, update_time INTEGER)`)
	for id, state := range fixtureTaskStates() {
		exec(`INSERT INTO task VALUES (?, 'graph_raptor_x', ?, ?)`, id, state.Progress, state.UpdateTime)
	}
	for table, rows := range tables {
		columns := map[string]bool{}
		for _, r := range rows {
			for c := range r {
				columns[c] = true
			}
		}
		names := sortedKeys(columns)
		quoted := make([]string, len(names))
		marks := make([]string, len(names))
		for i, c := range names {
			quoted[i], marks[i] = `"`+c+`"`, "?"
		}
		exec(fmt.Sprintf(`CREATE TABLE "%s" (%s TEXT)`, table, strings.Join(quoted, " TEXT, ")))
		for _, r := range rows {
			values := make([]any, len(names))
			for i, c := range names {
				if v := r[c]; v != nil {
					values[i] = *v
				}
			}
			exec(fmt.Sprintf(`INSERT INTO "%s" (%s) VALUES (%s)`, table, strings.Join(quoted, ", "), strings.Join(marks, ", ")), values...)
		}
	}
	ledger, err := OpenLedger(filepath.Join(fastTempDir(t), "mysql.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	p := &ProdMySQL{db: db, conn: conn, ledger: ledger}
	t.Cleanup(func() { ledger.Close(); p.Close() })
	return p, exec
}

// Production keeps parsing other documents of a selected dataset during the
// export: their in-flight tasks and the dataset counters they move do not
// refuse it; an in-flight task of a selected document refuses the before and
// the after snapshot.
func TestSnapshotRefusesOnlyTasksOfTheSelectedDocuments(t *testing.T) {
	const otherDoc = "591a391cb32c11f181271de208d4ec99"
	other := fixtureDocumentRow()
	other["id"], other["run"], other["progress"], other["chunk_num"] = strPtr(otherDoc), strPtr("1"), strPtr("0.4"), strPtr("0")
	prod, exec := prodSQLite(t, map[string][]Row{"knowledgebase": {fixtureKnowledgebaseRow()}, "document": {fixtureDocumentRow(), other}})
	now := time.Now().UnixMilli()
	exec(`INSERT INTO task VALUES ('t-other', ?, 0.4, ?)`, otherDoc, now)
	exec(`INSERT INTO task VALUES ('t-done', ?, 1, ?)`, fixtureDoc, now)
	exec(`INSERT INTO task VALUES ('t-failed', ?, -1, ?)`, fixtureDoc, now)
	exec(`INSERT INTO task VALUES ('t-stale', ?, 0.5, ?)`, fixtureDoc, now-2*time.Hour.Milliseconds())

	q, server := newFakeQdrant(t)
	points := fixtureStorePoints(t)
	sel := Selection{TenantID: fixtureTenant, Datasets: []Dataset{{ID: fixtureKB, DocIDs: []string{fixtureDoc}}}}
	for _, store := range mustStores(t, sel, generationsAt(sel, 0)) {
		q.addPoints(t, store.Collection, points[store.Name]...)
	}
	qledger, err := OpenLedger(filepath.Join(fastTempDir(t), "qdrant.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	defer qledger.Close()
	newExport := func() *Exporter {
		e := newExporter(ExportConfig{Dir: fastTempDir(t), TenantID: fixtureTenant, DatasetNames: []string{"Psychology"}})
		e.mysql, e.qdrant = prod, NewProdQdrant(server.URL, qledger)
		if err := e.selectScope(t.Context()); err != nil {
			t.Fatal(err)
		}
		if got := e.manifest.Selection.AllDocIDs(); len(got) != 1 || got[0] != fixtureDoc {
			t.Fatalf("selection %v", got)
		}
		return e
	}

	e := newExport()
	before, err := e.snapshot(t.Context())
	if err != nil {
		t.Fatalf("before: a task of a document outside the selection refused the export: %v", err)
	}
	if err := checkCachedRows(e.tables, before); err != nil {
		t.Fatalf("selection rows and before snapshot differ: %v", err)
	}
	// The other document's parse moves the dataset counters meanwhile.
	exec(`UPDATE knowledgebase SET doc_num = '55', chunk_num = '16000', token_num = '5000000', update_time = '1789000000999', update_date = '2026-10-09 12:00:00'`)
	after, err := e.snapshot(t.Context())
	if err != nil {
		t.Fatalf("after: %v", err)
	}
	if err := compareSnapshots(before, after); err != nil {
		t.Fatalf("a counter change refused the export: %v", err)
	}
	// An included column changes: the after snapshot differs.
	exec(`UPDATE knowledgebase SET visual_graph_task_id = ?`, newVGTask)
	changed, err := e.snapshot(t.Context())
	if err != nil {
		t.Fatal(err)
	}
	if err := compareSnapshots(before, changed); err == nil || !strings.Contains(err.Error(), "visual_graph_task_id") {
		t.Fatalf("a visual_graph_task_id change passed: %v", err)
	}

	// A task of the selected document starts during the export: the after
	// snapshot refuses.
	exec(`INSERT INTO task VALUES ('t-selected', ?, 0.1, ?)`, fixtureDoc, now)
	if _, err := e.snapshot(t.Context()); err == nil || !strings.Contains(err.Error(), "1 task rows of the selected documents") {
		t.Fatalf("after: an in-flight task of a selected document passed: %v", err)
	}
	// The same task present at the start: run refuses at the before snapshot.
	if err := newExport().run(t.Context()); err == nil || !strings.Contains(err.Error(), "snapshot before: 1 task rows of the selected documents") {
		t.Fatalf("before: an in-flight task of a selected document passed: %v", err)
	}
}

// The export scrolls a store page by page through the guarded production
// client: only scroll and count reach the server, every request is ledgered,
// image references are collected and a point selected by two stores of one
// collection fails the export.
func TestExportStoreReadsThroughTheGuard(t *testing.T) {
	q, server := newFakeQdrant(t)
	points := fixtureStorePoints(t)
	text := textCollection(fixtureTenant)
	q.addPoints(t, text, append(points["text"], points["visual_graph"]...)...)
	dir := fastTempDir(t)
	ledger, err := OpenLedger(filepath.Join(dir, "qdrant.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	e := newExporter(ExportConfig{Dir: dir})
	e.qdrant = NewProdQdrant(server.URL, ledger)
	sel := Selection{TenantID: fixtureTenant, Datasets: []Dataset{{ID: fixtureKB, DocIDs: []string{fixtureDoc}, VisualGraph: true}}}
	stores := mustStores(t, sel, generationsAt(sel, 0))
	textStore, graphStore := stores[0], stores[1]
	textStore.PageSize = 1
	result, err := e.exportStore(t.Context(), textStore)
	if err != nil {
		t.Fatal(err)
	}
	if result.Count != 2 || result.Pages != 2 || len(result.Files) != 2 || result.WithDoc != 2 || e.manifest.ChunkCounts[fixtureDoc] != 2 {
		t.Fatalf("text store %+v", result)
	}
	if ref, ok := e.refs[[2]string{fixtureKB, "img1"}]; !ok || ref.Kind != "image" || ref.DocID != fixtureDoc {
		t.Fatalf("image refs %+v", e.refs)
	}
	graph, err := e.exportStore(t.Context(), graphStore)
	if err != nil || graph.Count != 1 {
		t.Fatalf("visual graph store %+v %v", graph, err)
	}
	all := NewDigester()
	for _, p := range append(points["text"], points["visual_graph"]...) {
		_ = all.Add(p)
	}
	if e.manifest.Digests[text] != all.Sum() {
		t.Fatal("collection digest differs from the digest of the selected points")
	}
	read, err := ReadBatch(filepath.Join(dir, result.Files[1]))
	if err != nil || len(read) != 1 {
		t.Fatalf("batch file %v %v", read, err)
	}
	overlapping := textStore
	overlapping.Name = "text_again"
	if _, err := e.exportStore(t.Context(), overlapping); err == nil || !strings.Contains(err.Error(), "two stores") {
		t.Fatalf("a point selected twice was exported: %v", err)
	}
	ledger.Close()
	n, err := CheckLedgerFile(filepath.Join(dir, "qdrant.jsonl"))
	if err != nil || n == 0 {
		t.Fatalf("ledger %d %v", n, err)
	}
	for _, request := range q.requests {
		if !strings.HasPrefix(request, "POST ") {
			t.Fatalf("the export sent %s", request)
		}
	}
}
