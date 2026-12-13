package knowledge_compile

import (
	"context"
	"slices"
	"testing"

	"gorm.io/gorm"

	kccommon "ragflow/internal/ingestion/component/knowledge_compiler/common"
)

// RC-710 diagnosis: one batch reads the document status twice. The
// classification reads it once (documentStatuses, RC-653 U5); the Wiki page
// load reads it again (enabledDocumentIDs in LoadDocumentWikiPagesBySlugs) and
// drops the pages of a document that is disabled by then. The contribution the
// batch stores comes from LoadDocProductsByDocs, which has no status filter.
// A disable that commits between the two reads therefore leaves the
// document's contribution stored while no merged page carries it, and a later
// enable whose contribution is unchanged writes nothing.

// rc710Reader applies the production page-load status filter
// (enabledDocumentIDs, doc_id IN) to the fake reader's slug load, after a hook
// that models a status write committing between the two reads.
type rc710Reader struct {
	rc672WikiPageReader
	db         *gorm.DB
	beforeLoad func()
}

func (r *rc710Reader) LoadDocumentWikiPagesBySlugs(ctx context.Context, tenant, kb string, slugs []string) ([]kccommon.Product, error) {
	if r.beforeLoad != nil {
		r.beforeLoad()
		r.beforeLoad = nil
	}
	pages, err := r.rc672WikiPageReader.LoadDocumentWikiPagesBySlugs(ctx, tenant, kb, slugs)
	if err != nil {
		return nil, err
	}
	enabled, statusAvailable, err := enabledDocumentIDs(ctx, r.db, kb)
	if err != nil || !statusAvailable {
		return pages, err
	}
	var kept []kccommon.Product
	for _, p := range pages {
		if slices.Contains(enabled, p.DocID) {
			kept = append(kept, p)
		}
	}
	return kept, nil
}

// rc710Writer records the Wiki pages of every WriteMerged call.
type rc710Writer struct {
	rc672WikiPageWriter
	// pagesWithD is the model of the merged state for d: true after a write of a
	// page sourced from d, false after a strip naming d.
	pagesWithD bool
	wroteWithD bool
}

func (w *rc710Writer) WriteMerged(ctx context.Context, tenant, kb string, products []kccommon.Product) error {
	for _, p := range products {
		if p.Variant == kccommon.VariantWiki && slices.Contains(kccommon.MetaStringSlice(p.Meta, "source_doc_ids"), "d") {
			w.pagesWithD, w.wroteWithD = true, true
		}
	}
	return w.rc672WikiPageWriter.WriteMerged(ctx, tenant, kb, products)
}

func (w *rc710Writer) StripMergedSources(ctx context.Context, tenant, kb string, docIDs []string) error {
	if slices.Contains(docIDs, "d") {
		w.pagesWithD = false
	}
	return w.rc672WikiPageWriter.StripMergedSources(ctx, tenant, kb, docIDs)
}

type rc710Batch struct {
	events []EventType
	// status is d's status when the batch starts.
	status string
	// flipTo, when set, is committed between the classification read and the
	// page load.
	flipTo string
}

// rc710Run starts with d disabled, unmerged and without a stored contribution,
// runs the batches, and reports per batch whether the stored contribution and
// the merged pages agree, then the end state. eventRule runs the consumer
// without a database, so the event type classifies status winners (the rule
// before RC-653 U5); the page load still filters by status.
func rc710Run(t *testing.T, eventRule bool, batches ...rc710Batch) (inconsistentAfter []int, endStored int, endPages bool) {
	t.Helper()
	h := newRC653Harness(t, rc672U4WikiPage("d", "cao-cao", "same content"))
	h.setDoc(t, "d", "0")
	reader := &rc710Reader{rc672WikiPageReader: rc672WikiPageReader{&fakeReader{products: []kccommon.Product{rc672U4WikiPage("d", "cao-cao", "same content")}}}, db: h.db}
	writer := &rc710Writer{rc672WikiPageWriter: rc672WikiPageWriter{&fakeWriter{}}}
	var db *gorm.DB
	if !eventRule {
		db = h.db
	}
	h.c = NewConsumer(NewFakeScheduler(),
		WithStorage(&fakeEngine{engineType: "infinity"}, db),
		WithReader(reader),
		WithWriter(writer),
		WithDeduperFactory(func(context.Context, string) (Deduper, error) { return NewNoopDeduper(), nil }),
		withWikiContributionStore(h.store),
	)
	for i, b := range batches {
		h.writeStatus(t, "d", b.status)
		if b.flipTo != "" {
			flip := b.flipTo
			reader.beforeLoad = func() { h.writeStatus(t, "d", flip) }
		} else {
			reader.beforeLoad = nil
		}
		var entries []BacklogEntry
		for _, et := range b.events {
			entries = append(entries, rc653Event("d", et, "wiki"))
		}
		if err := h.process(entries...); err != nil {
			t.Fatalf("batch %d: processBatch: %v", i+1, err)
		}
		if (h.storedPages(t, "d") > 0) != writer.pagesWithD {
			inconsistentAfter = append(inconsistentAfter, i+1)
		}
	}
	return inconsistentAfter, h.storedPages(t, "d"), writer.pagesWithD
}

func TestRC710Diag(t *testing.T) {
	E, D := EventTypeEnabled, EventTypeDisabled
	s1 := []rc710Batch{
		{events: []EventType{E}, status: "1", flipTo: "0"},
		{events: []EventType{D, E, D}, status: "1"},
		{events: []EventType{E}, status: "1"},
	}
	split := []rc710Batch{
		{events: []EventType{E}, status: "1", flipTo: "0"},
		{events: []EventType{D, E}, status: "1"},
	}
	control := []rc710Batch{{events: []EventType{E}, status: "1"}}
	// completedDisabled: a doc_completed winner (a re-parse or a Wiki refresh of
	// a disabled document) is classified by its event, not by status, so no
	// status flip is needed: the page load drops d while the contribution is
	// stored, and the later enable is a no-op.
	completedDisabled := []rc710Batch{
		{events: []EventType{EventTypeCompleted}, status: "0"},
		{events: []EventType{E}, status: "1"},
	}
	cells := []struct {
		name      string
		eventRule bool
		batches   []rc710Batch
	}{
		{"control_status_rule", false, control},
		{"control_event_rule", true, control},
		{"s1_status_rule", false, s1},
		{"s1_event_rule", true, s1},
		{"split_status_rule", false, split},
		{"split_event_rule", true, split},
		{"completed_disabled_status_rule", false, completedDisabled},
		{"completed_disabled_event_rule", true, completedDisabled},
	}
	for _, cell := range cells {
		t.Run(cell.name, func(t *testing.T) {
			bad, stored, pages := rc710Run(t, cell.eventRule, cell.batches...)
			t.Logf("RC710 %s: inconsistent_after_batches=%v end_stored_pages=%d end_merged_pages_with_d=%v", cell.name, bad, stored, pages)
			if len(bad) > 0 {
				t.Errorf("stored contribution and merged pages disagree after batches %v", bad)
			}
			if !pages {
				t.Errorf("d ends enabled (status 1) but no merged page carries it (stored contribution pages %d)", stored)
			}
		})
	}
}

// rc710SharedWriter records, per document, whether the last Wiki page written
// for the shared slug carries it (a strip naming the document clears it).
type rc710SharedWriter struct {
	rc672WikiPageWriter
	pagesWith map[string]bool
}

func (w *rc710SharedWriter) WriteMerged(ctx context.Context, tenant, kb string, products []kccommon.Product) error {
	for _, p := range products {
		if p.Variant != kccommon.VariantWiki {
			continue
		}
		sources := kccommon.MetaStringSlice(p.Meta, "source_doc_ids")
		for _, doc := range []string{"d", "x"} {
			w.pagesWith[doc] = slices.Contains(sources, doc)
		}
	}
	return w.rc672WikiPageWriter.WriteMerged(ctx, tenant, kb, products)
}

func (w *rc710SharedWriter) StripMergedSources(ctx context.Context, tenant, kb string, docIDs []string) error {
	for _, doc := range docIDs {
		w.pagesWith[doc] = false
	}
	return w.rc672WikiPageWriter.StripMergedSources(ctx, tenant, kb, docIDs)
}

// TestRC710DiagSharedSlug: a document outside the batch. x is merged on the
// slug d shares; d's enable reloads the slug while x is momentarily disabled
// (x's disable committed, its re-enable not yet), so the page is rewritten
// without x while x's stored contribution stays. x's own [D,E] batch then reads
// status 1, finds its contribution unchanged and writes nothing.
func TestRC710DiagSharedSlug(t *testing.T) {
	for _, eventRule := range []bool{false, true} {
		name := "status_rule"
		if eventRule {
			name = "event_rule"
		}
		t.Run(name, func(t *testing.T) {
			dPage := rc672U4WikiPage("d", "cao-cao", "d content")
			xPage := rc672U4WikiPage("x", "cao-cao", "x content")
			h := newRC653Harness(t, dPage, xPage)
			h.setDoc(t, "d", "0")
			h.setDoc(t, "x", "1")
			reader := &rc710Reader{rc672WikiPageReader: rc672WikiPageReader{&fakeReader{products: []kccommon.Product{dPage, xPage}}}, db: h.db}
			writer := &rc710SharedWriter{rc672WikiPageWriter: rc672WikiPageWriter{&fakeWriter{}}, pagesWith: map[string]bool{}}
			var db *gorm.DB
			if !eventRule {
				db = h.db
			}
			h.c = NewConsumer(NewFakeScheduler(),
				WithStorage(&fakeEngine{engineType: "infinity"}, db),
				WithReader(reader),
				WithWriter(writer),
				WithDeduperFactory(func(context.Context, string) (Deduper, error) { return NewNoopDeduper(), nil }),
				withWikiContributionStore(h.store),
			)
			// Batch 1: x merges alone (d is disabled, so the load holds one page).
			if err := h.process(rc653Event("x", EventTypeEnabled, "wiki")); err != nil {
				t.Fatalf("batch 1: %v", err)
			}
			if !writer.pagesWith["x"] || h.storedPages(t, "x") == 0 {
				t.Fatalf("setup: x not merged (pages %v, stored %d)", writer.pagesWith["x"], h.storedPages(t, "x"))
			}
			// Batch 2: d's enable; x's disable commits before the page load.
			h.writeStatus(t, "d", "1")
			reader.beforeLoad = func() { h.writeStatus(t, "x", "0") }
			if err := h.process(rc653Event("d", EventTypeEnabled, "wiki")); err != nil {
				t.Fatalf("batch 2: %v", err)
			}
			afterB2 := writer.pagesWith["x"]
			// Batch 3: x's re-enable committed; its [D,E] runs at status 1.
			h.writeStatus(t, "x", "1")
			if err := h.process(rc653Event("x", EventTypeDisabled, "wiki"), rc653Event("x", EventTypeEnabled, "wiki")); err != nil {
				t.Fatalf("batch 3: %v", err)
			}
			t.Logf("RC710 shared_slug %s: x_on_page_after_b2=%v end_x_on_page=%v end_x_stored_pages=%d end_d_on_page=%v",
				name, afterB2, writer.pagesWith["x"], h.storedPages(t, "x"), writer.pagesWith["d"])
			if !writer.pagesWith["x"] {
				t.Errorf("x ends enabled with a stored contribution (%d pages) but the merged page does not carry it", h.storedPages(t, "x"))
			}
		})
	}
}
