package labdata

import (
	"path/filepath"
	"strings"
	"testing"
)

func TestCompareSnapshots(t *testing.T) {
	snapshot := func() *Snapshot {
		return &Snapshot{
			Documents: map[string]DocState{"d1": {Run: "3", Progress: "1", ChunkNum: "52", UpdateTime: "1789723180000"}},
			Datasets:  map[string]string{"kb": "1789000000001"},
			Counts:    map[string]int64{"text/kb": 52, "visual_graph/kb": 7, "vision/kb": 9},
		}
	}
	if err := compareSnapshots(snapshot(), snapshot()); err != nil {
		t.Fatal(err)
	}
	for name, mutate := range map[string]func(s *Snapshot){
		"document reset": func(s *Snapshot) {
			s.Documents["d1"] = DocState{Run: "0", Progress: "0", ChunkNum: "0", UpdateTime: "1789723190000"}
		},
		"chunk_num":             func(s *Snapshot) { d := s.Documents["d1"]; d.ChunkNum = "51"; s.Documents["d1"] = d },
		"document gone":         func(s *Snapshot) { delete(s.Documents, "d1") },
		"dataset update_time":   func(s *Snapshot) { s.Datasets["kb"] = "1789000000002" },
		"visual graph count":    func(s *Snapshot) { s.Counts["visual_graph/kb"] = 6 },
		"vision count vanished": func(s *Snapshot) { delete(s.Counts, "vision/kb") },
	} {
		after := snapshot()
		mutate(after)
		if err := compareSnapshots(snapshot(), after); err == nil {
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
			Datasets:  map[string]string{fixtureKB: "1789000000001"},
		}
	}
	tables := func() map[string][]Row {
		return map[string][]Row{"document": {fixtureDocumentRow()}, "knowledgebase": {fixtureKnowledgebaseRow()}}
	}
	if err := checkCachedRows(tables(), snapshot()); err != nil {
		t.Fatalf("matching rows refused: %v", err)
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
		"dataset update_time":         func(_ map[string][]Row, s *Snapshot) { s.Datasets[fixtureKB] = "1789000000002" },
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
	stores := sel.Stores()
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
