package knowledge_compile

import (
	"context"
	"reflect"
	"slices"
	"testing"

	"ragflow/internal/service/nav"
)

// R6 (RC-649 U1, rc649_fix_design_20261211.md §2.1 step 4): a doc_deleted
// retracts dataset-level products only. With the engine writer on a store
// double that holds d1's own rows, no delete with a doc_id condition reaches
// the engine; d1 is stripped from the merged products, the structure ghost
// cleanup runs for it, and it leaves navigation.
func TestRC649R6RetractionDeletesNoDocumentRows(t *testing.T) {
	previous := nav.GetNavService()
	recorder := &recordingNavService{}
	nav.SetNavService(recorder)
	t.Cleanup(func() { nav.SetNavService(previous) })

	eng := &fakeEngine{engineType: "infinity", windowed: true, searchChunks: []map[string]interface{}{
		{"id": "merged-1", "doc_id": "kb-1", "available_int": 1, "scope_kwd": "dataset", "compile_kwd": "tree", "source_doc_ids": []interface{}{"d1", "d2"}},
		{"id": "d1-source", "doc_id": "d1"},
		{"id": "d1-tree", "doc_id": "d1", "compile_kwd": "tree", "available_int": 1},
	}}
	consumer := NewConsumer(
		NewFakeScheduler(),
		WithReader(&fakeReader{}),
		WithWriter(engineWriter{eng: eng}),
		withWikiContributionStore(&memoryWikiContributionStore{items: map[string]wikiDocumentContribution{}}),
	)
	if err := consumer.processBatch(context.Background(), "tenant-1", "kb-1", "", []BacklogEntry{
		{DocID: "d1", EventType: string(EventTypeDeleted), Variants: []string{"tree"}},
	}, nil); err != nil {
		t.Fatalf("processBatch: %v", err)
	}
	for _, condition := range eng.deleteConds {
		if _, ok := condition["doc_id"]; ok {
			t.Errorf("engine delete %v carries a doc_id condition; the consumer must not delete document rows", condition)
		}
	}
	var stripped, structure bool
	for _, req := range eng.searchReqs {
		if reflect.DeepEqual(req.Filter["source_doc_ids"], []string{"d1"}) {
			stripped = true
		}
		if req.Filter["scope_kwd"] == "dataset" {
			structure = true
		}
	}
	if !stripped || !structure || !slices.Equal(recorder.removed, []string{"d1"}) {
		t.Errorf("strip search %v, structure cleanup %v, navigation removed %v; want d1 stripped, cleaned and removed",
			stripped, structure, recorder.removed)
	}
}
