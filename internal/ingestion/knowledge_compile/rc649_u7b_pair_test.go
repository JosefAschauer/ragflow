package knowledge_compile

import (
	"context"
	"slices"
	"testing"

	"ragflow/internal/service/nav"
)

// RC-649 U7b P8e (GUARD): the stale repair pair of the ingestor (a doc_deleted
// with no variants, then a doc_completed with them) re-scopes a document the
// consumer already holds. A batch C, D, C and a D, C batch after a processed C
// both classify the document "replaced": its structure contribution is
// stripped, then merged again from the rows left.
func TestRC649U7bP8e_PairReplacesTheDocument(t *testing.T) {
	const d = "d1"
	full := rc672FullVariants
	C := func() BacklogEntry { return rc672Entry(d, EventTypeCompleted, full...) }
	D := func() BacklogEntry { return rc672Entry(d, EventTypeDeleted) }
	run := func(t *testing.T, batches ...[]BacklogEntry) *fakeWriter {
		t.Helper()
		previous := nav.GetNavService()
		recorder := &recordingNavService{}
		nav.SetNavService(recorder)
		t.Cleanup(func() { nav.SetNavService(previous) })
		fw := &fakeWriter{}
		c := NewConsumer(
			NewFakeScheduler(),
			WithReader(&fakeReader{products: rc672DocProducts(d)}),
			WithWriter(fw),
			WithDeduperFactory(func(context.Context, string) (Deduper, error) { return NewNoopDeduper(), nil }),
			withWikiContributionStore(&memoryWikiContributionStore{items: map[string]wikiDocumentContribution{}}),
		)
		for _, batch := range batches {
			if err := c.processBatch(context.Background(), "tenant-1", "kb-1", "", batch, nil); err != nil {
				t.Fatalf("processBatch: %v", err)
			}
		}
		return fw
	}
	replaced := func(t *testing.T, fw *fakeWriter, strips int) {
		t.Helper()
		if len(fw.stripStructureCalls) != strips || (strips > 0 && !slices.Equal(fw.stripStructureCalls[strips-1], []string{d})) {
			t.Errorf("StripStructureSources calls %v; want %d, the last of [%s]", fw.stripStructureCalls, strips, d)
		}
		merged := false
		for _, b := range fw.buckets {
			if b.Name == "Alpha" && slices.Contains(b.SourceDocIDs, d) {
				merged = true
			}
		}
		if !merged {
			t.Errorf("buckets %v; want %s merged", fw.buckets, d)
		}
	}
	t.Run("C, D, C in one batch", func(t *testing.T) {
		replaced(t, run(t, []BacklogEntry{C(), D(), C()}), 1)
	})
	t.Run("D, C after a processed C", func(t *testing.T) {
		replaced(t, run(t, []BacklogEntry{C()}, []BacklogEntry{D(), C()}), 1)
	})
}
