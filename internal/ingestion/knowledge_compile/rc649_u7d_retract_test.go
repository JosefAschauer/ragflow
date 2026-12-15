package knowledge_compile

import (
	"context"
	"fmt"
	"slices"
	"strings"
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/entity"
	"ragflow/internal/service/nav"
)

// RC-649 U7d (rc649_u7_design_20261214.md B4, B7 D3): the document delete now
// enqueues its doc_deleted with an empty snapshot too (RC-670). The consumer
// has to retract the same way for a scoped and for an unscoped event, and
// the dataset log keeps skipping an unscoped delete-only batch.

// u7dRetract runs one doc_deleted of d1 (variants as given) through the
// consumer on the R6 fixture and returns what the writer and navigation saw.
func u7dRetract(t *testing.T, variants []string) (searches, deletes, updates, removed []string) {
	t.Helper()
	previous := nav.GetNavService()
	recorder := &recordingNavService{}
	nav.SetNavService(recorder)
	t.Cleanup(func() { nav.SetNavService(previous) })

	eng := &rc649UpdateRecorder{fakeEngine: &fakeEngine{engineType: "infinity", windowed: true, searchChunks: []map[string]interface{}{
		{"id": "merged-1", "doc_id": "kb-1", "available_int": 1, "scope_kwd": "dataset", "compile_kwd": "tree", "source_doc_ids": []interface{}{"d1", "d2"}},
		{"id": "d1-source", "doc_id": "d1"},
		{"id": "d1-tree", "doc_id": "d1", "compile_kwd": "tree", "available_int": 1},
		{"id": "d2-tree", "doc_id": "d2", "compile_kwd": "tree", "available_int": 1},
	}}}
	consumer := NewConsumer(
		NewFakeScheduler(),
		WithReader(&fakeReader{}),
		WithWriter(engineWriter{eng: eng}),
		withWikiContributionStore(&memoryWikiContributionStore{items: map[string]wikiDocumentContribution{}}),
	)
	if err := consumer.processBatch(context.Background(), "tenant-1", "kb-1", "", []BacklogEntry{
		{DocID: "d1", EventType: string(EventTypeDeleted), Variants: variants},
	}, nil); err != nil {
		t.Fatalf("processBatch: %v", err)
	}
	for _, req := range eng.searchReqs {
		searches = append(searches, fmt.Sprint(req.Filter))
	}
	for _, condition := range eng.deleteConds {
		deletes = append(deletes, fmt.Sprint(condition))
	}
	return searches, deletes, eng.recorded(), recorder.removed
}

// D3: an unscoped doc_deleted (the empty snapshot of RC-670) retracts d1 from
// the dataset-level products exactly as a scoped one does, and touches nothing
// of d2.
func TestRC649U7dD3_UnscopedDeleteRetractsLikeAScopedOne(t *testing.T) {
	scopedSearches, scopedDeletes, scopedUpdates, scopedRemoved := u7dRetract(t, []string{"tree", "wiki"})
	bareSearches, bareDeletes, bareUpdates, bareRemoved := u7dRetract(t, nil)

	if want := []string{"merged-1 source_doc_ids=[d2]"}; !slices.Equal(scopedUpdates, want) {
		t.Fatalf("scoped updates %q, want %q (fixture check)", scopedUpdates, want)
	}
	if !slices.Equal(bareUpdates, scopedUpdates) {
		t.Errorf("unscoped updates %q, scoped %q; want identical writer calls for d1", bareUpdates, scopedUpdates)
	}
	if !slices.Equal(bareRemoved, []string{"d1"}) || !slices.Equal(scopedRemoved, []string{"d1"}) {
		t.Errorf("navigation removed %v (unscoped), %v (scoped); want d1 only", bareRemoved, scopedRemoved)
	}
	// Retraction rewrites merged rows; it never deletes on this fixture, by row
	// id, by doc_id or unfiltered.
	if len(scopedDeletes) != 0 {
		t.Errorf("scoped engine deletes %q, want none", scopedDeletes)
	}
	if !slices.Equal(bareDeletes, scopedDeletes) {
		t.Errorf("unscoped engine deletes %q, scoped %q; want identical", bareDeletes, scopedDeletes)
	}
	if !slices.Equal(bareSearches, scopedSearches) {
		t.Errorf("unscoped searches %q, scoped %q; want identical", bareSearches, scopedSearches)
	}
	// d2 owns d2-tree alone: no run deletes or updates it.
	for name, calls := range map[string][]string{
		"unscoped updates": bareUpdates, "unscoped deletes": bareDeletes,
		"scoped updates": scopedUpdates, "scoped deletes": scopedDeletes,
	} {
		for _, call := range calls {
			if strings.Contains(call, "d2-tree") {
				t.Errorf("%s: call %q touches the row owned by d2", name, call)
			}
		}
	}
}

// D3l: the dataset log of a delete-only batch. An unscoped doc_deleted writes
// no dataset-log row (there is no safe type to log); a scoped one writes its
// row. Unchanged consumer code, pinned because U7d now enqueues unscoped
// deletes.
func TestRC649U7dD3l_UnscopedDeleteWritesNoDatasetLog(t *testing.T) {
	logRows := func(t *testing.T, name string, entries []BacklogEntry) int64 {
		t.Helper()
		db, err := gorm.Open(sqlite.Open("file:u7d-d3l-"+name+"?mode=memory&cache=shared"), &gorm.Config{})
		if err != nil {
			t.Fatalf("open sqlite: %v", err)
		}
		if err := db.AutoMigrate(&entity.PipelineOperationLog{}, &entity.IngestionTaskLog{}); err != nil {
			t.Fatalf("migrate: %v", err)
		}
		consumer := &Consumer{db: db}
		if err := consumer.startDatasetCompileLog(t.Context(), "tenant-1", "kb-1", "claim-"+name, entries); err != nil {
			t.Fatalf("start dataset log: %v", err)
		}
		var n int64
		if err := db.Model(&entity.PipelineOperationLog{}).Count(&n).Error; err != nil {
			t.Fatal(err)
		}
		return n
	}
	if n := logRows(t, "unscoped", []BacklogEntry{{DocID: "d1", EventType: string(EventTypeDeleted)}}); n != 0 {
		t.Errorf("unscoped delete-only batch wrote %d dataset-log rows, want none", n)
	}
	if n := logRows(t, "scoped", []BacklogEntry{{DocID: "d1", EventType: string(EventTypeDeleted), Variants: []string{"tree", "wiki"}}}); n == 0 {
		t.Error("scoped delete-only batch wrote no dataset-log row, want its row")
	}
}
