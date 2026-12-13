package knowledge_compile

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"sort"
	"testing"

	"gorm.io/gorm"

	kccommon "ragflow/internal/ingestion/component/knowledge_compiler/common"
)

// RC-710: the pages a batch merges follow the contributions the batch commits,
// not a second read of the document status. The pins run the consumer over a
// writer that models the merged Wiki pages and a reader that serves them back,
// and check after every batch that the stored contributions and the merged
// pages agree.

const rc710Slug = "cao-cao"

var rc710Key = wikiPageMergeKey(rc672U4WikiPage("d", rc710Slug, ""))

type rc710ChatStub struct{}

func (rc710ChatStub) Chat(context.Context, kccommon.ChatRequest) (*kccommon.ChatResponse, error) {
	return &kccommon.ChatResponse{Content: "rewritten page"}, nil
}

// rc710InstallChat installs the chat model the rewrite of a merged page needs,
// which a group of two documents on one slug calls.
func rc710InstallChat(t *testing.T) {
	t.Helper()
	kccommon.SetDepsResolver(func(context.Context, string, string, string) (kccommon.Deps, error) {
		return kccommon.Deps{Chat: rc710ChatStub{}}, nil
	})
	t.Cleanup(func() { kccommon.SetDepsResolver(nil) })
}

type rc710MergedPage struct {
	id       string
	slug     string
	pageType string
	sources  []string
}

// rc710Writer models the dataset-level merged Wiki pages: one page per merge
// key, its source documents as the last write left them.
type rc710Writer struct {
	rc672WikiPageWriter
	byKey map[string]*rc710MergedPage
	idKey map[string]string
	// stripped is every document id a StripMergedSources call named.
	stripped []string
}

func newRC710Writer() *rc710Writer {
	return &rc710Writer{
		rc672WikiPageWriter: rc672WikiPageWriter{&fakeWriter{}},
		byKey:               map[string]*rc710MergedPage{},
		idKey:               map[string]string{},
	}
}

func (w *rc710Writer) WriteMerged(ctx context.Context, tenant, kb string, products []kccommon.Product) error {
	for _, p := range products {
		if p.Variant != kccommon.VariantWiki || kccommon.MetaString(p.Meta, "kind") != "page" {
			continue
		}
		key := wikiPageMergeKey(p)
		w.byKey[key] = &rc710MergedPage{
			id:       p.ID,
			slug:     kccommon.MetaString(p.Meta, "slug"),
			pageType: kccommon.MetaString(p.Meta, "page_type"),
			sources:  slices.Clone(kccommon.MetaStringSlice(p.Meta, "source_doc_ids")),
		}
		w.idKey[p.ID] = key
	}
	return w.rc672WikiPageWriter.WriteMerged(ctx, tenant, kb, products)
}

func (w *rc710Writer) DeleteMergedWikiPages(_ context.Context, _, _ string, ids []string) error {
	for _, id := range ids {
		if key, ok := w.idKey[id]; ok {
			delete(w.byKey, key)
		}
	}
	return nil
}

func (w *rc710Writer) StripMergedSources(ctx context.Context, tenant, kb string, docIDs []string) error {
	w.stripped = append(w.stripped, docIDs...)
	for key, page := range w.byKey {
		page.sources = slices.DeleteFunc(page.sources, func(doc string) bool { return slices.Contains(docIDs, doc) })
		if len(page.sources) == 0 {
			delete(w.byKey, key)
		}
	}
	return w.rc672WikiPageWriter.StripMergedSources(ctx, tenant, kb, docIDs)
}

func (w *rc710Writer) onPage(doc, key string) bool {
	page, ok := w.byKey[key]
	return ok && slices.Contains(page.sources, doc)
}

// rc710Reader serves the document-level pages without any status filter (the
// production reader has none) and the writer's live merged pages. A document in
// hide has no rows at the slug load, and beforeLoad runs once, before it.
type rc710Reader struct {
	rc672WikiPageReader
	writer     *rc710Writer
	hide       map[string]bool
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
	kept := pages[:0:0]
	for _, p := range pages {
		if !r.hide[p.DocID] {
			kept = append(kept, p)
		}
	}
	return kept, nil
}

func (r *rc710Reader) LoadMergedWikiPages(context.Context, string, string) ([]kccommon.Product, error) {
	keys := make([]string, 0, len(r.writer.byKey))
	for key := range r.writer.byKey {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	pages := make([]kccommon.Product, 0, len(keys))
	for _, key := range keys {
		page := r.writer.byKey[key]
		pages = append(pages, kccommon.Product{
			ID: page.id, DocID: rc653KB, Variant: kccommon.VariantWiki, Merged: true,
			Meta: map[string]any{
				"kind": "page", "slug": page.slug, "page_type": page.pageType,
				"source_doc_ids": slices.Clone(page.sources),
			},
		})
	}
	return pages, nil
}

type rc710Env struct {
	h      *rc653Harness
	reader *rc710Reader
	writer *rc710Writer
	withDB bool
	rows   map[string]bool
}

// newRC710Env builds a consumer over the pin reader and writer. withDB false is
// the no-database consumer, which classifies every winner by its event.
func newRC710Env(t *testing.T, withDB bool, pages ...kccommon.Product) *rc710Env {
	t.Helper()
	rc710InstallChat(t)
	h := newRC653Harness(t, pages...)
	writer := newRC710Writer()
	reader := &rc710Reader{rc672WikiPageReader: rc672WikiPageReader{&fakeReader{products: pages}}, writer: writer}
	var db *gorm.DB
	if withDB {
		db = h.db
	}
	h.c = NewConsumer(NewFakeScheduler(),
		WithStorage(&fakeEngine{engineType: "infinity"}, db),
		WithReader(reader),
		WithWriter(writer),
		WithDeduperFactory(func(context.Context, string) (Deduper, error) { return NewNoopDeduper(), nil }),
		withWikiContributionStore(h.store),
	)
	return &rc710Env{h: h, reader: reader, writer: writer, withDB: withDB, rows: map[string]bool{}}
}

// setStatus writes the document row, creating or deleting it as the status asks.
func (e *rc710Env) setStatus(t *testing.T, doc, status string) {
	t.Helper()
	switch {
	case status == rc653Missing:
		if err := e.h.db.Exec("DELETE FROM document WHERE id = ?", doc).Error; err != nil {
			t.Fatal(err)
		}
		e.rows[doc] = false
	case !e.rows[doc]:
		e.h.setDoc(t, doc, status)
		e.rows[doc] = true
	default:
		e.h.writeStatus(t, doc, status)
	}
}

func (e *rc710Env) statusOf(t *testing.T, doc string) (sql.NullString, bool) {
	t.Helper()
	var status sql.NullString
	err := e.h.db.Raw("SELECT status FROM document WHERE id = ?", doc).Row().Scan(&status)
	if errors.Is(err, sql.ErrNoRows) {
		return status, false
	}
	if err != nil {
		t.Fatal(err)
	}
	return status, true
}

func (e *rc710Env) holds(doc string) bool {
	c, ok := e.h.store.items[rc653KB+"\x00"+doc]
	return ok && contributionHoldsKey(c, rc710Key)
}

// disagreement lists every way the stored contributions and the merged pages
// differ: a document whose contribution holds a key but is missing from that
// page (the direction that sticks), and a page source that has a contribution
// without the key, or has none and is not kept by the no-contribution rule.
func (e *rc710Env) disagreement(t *testing.T) []string {
	t.Helper()
	var out []string
	for _, contribution := range e.h.store.items {
		doc := contribution.DocumentID
		for _, page := range contribution.Pages {
			if !e.writer.onPage(doc, page.Key) {
				out = append(out, fmt.Sprintf("%s holds %q but is not on its page", doc, page.Key))
			}
		}
	}
	for key, page := range e.writer.byKey {
		for _, doc := range page.sources {
			contribution, has := e.h.store.items[rc653KB+"\x00"+doc]
			if has {
				if !contributionHoldsKey(contribution, key) {
					out = append(out, fmt.Sprintf("%s is on page %q but its contribution lacks the key", doc, key))
				}
				continue
			}
			if !e.withDB {
				continue
			}
			status, found := e.statusOf(t, doc)
			if !found || (status.Valid && status.String == "0") {
				out = append(out, fmt.Sprintf("%s is on page %q without a contribution and is not enabled", doc, key))
			}
		}
	}
	sort.Strings(out)
	return out
}

func (e *rc710Env) assertAgreement(t *testing.T, label string) {
	t.Helper()
	if bad := e.disagreement(t); len(bad) > 0 {
		t.Errorf("%s: stored contributions and merged pages disagree: %v", label, bad)
	}
}

func (e *rc710Env) process(t *testing.T, entries ...BacklogEntry) {
	t.Helper()
	if err := e.h.process(entries...); err != nil {
		t.Fatalf("processBatch: %v", err)
	}
}

// run processes one batch and checks the agreement.
func (e *rc710Env) run(t *testing.T, label string, entries ...BacklogEntry) {
	t.Helper()
	e.process(t, entries...)
	e.assertAgreement(t, label)
}

func (e *rc710Env) wantOnPage(t *testing.T, label, doc string, want bool) {
	t.Helper()
	if got := e.writer.onPage(doc, rc710Key); got != want {
		t.Errorf("%s: %s on the merged page = %v, want %v (sources %v)", label, doc, got, want, rc710Sources(e.writer))
	}
}

func rc710Sources(w *rc710Writer) []string {
	if page, ok := w.byKey[rc710Key]; ok {
		return page.sources
	}
	return nil
}

func rc710Page(doc string) kccommon.Product {
	return rc672U4WikiPage(doc, rc710Slug, doc+" content")
}

func rc710Events(et ...EventType) []BacklogEntry {
	entries := make([]BacklogEntry, 0, len(et))
	for _, e := range et {
		entries = append(entries, rc653Event("d", e, "wiki"))
	}
	return entries
}

var rc710Rules = []struct {
	name   string
	withDB bool
}{{"status_rule", true}, {"event_rule", false}}

// P1: control. d enabled at status 1 merges.
func TestRC710P1_ControlEnabledDocumentMerges(t *testing.T) {
	for _, rule := range rc710Rules {
		t.Run(rule.name, func(t *testing.T) {
			e := newRC710Env(t, rule.withDB, rc710Page("d"))
			e.setStatus(t, "d", "1")
			e.run(t, "batch 1", rc710Events(EventTypeEnabled)...)
			e.wantOnPage(t, "end", "d", true)
			if e.h.storedPages(t, "d") == 0 {
				t.Error("end: no stored contribution for d")
			}
		})
	}
}

// rc710S1 is the race of the diagnosis: d's disable commits between the
// classification and the page load of its own enable batch.
func rc710S1(t *testing.T, withDB bool) {
	e := newRC710Env(t, withDB, rc710Page("d"))
	e.setStatus(t, "d", "1")
	e.reader.beforeLoad = func() { e.setStatus(t, "d", "0") }
	e.run(t, "batch 1 [E], disable commits before the load", rc710Events(EventTypeEnabled)...)
	e.setStatus(t, "d", "1")
	e.run(t, "batch 2 [D,E,D]", rc710Events(EventTypeDisabled, EventTypeEnabled, EventTypeDisabled)...)
	if !withDB {
		// The last event retracts d: its loaded rows are not merged and nothing is
		// stored. The agreement check alone accepts a re-merged d without a
		// contribution when there is no database to read its status from.
		e.wantOnPage(t, "batch 2", "d", false)
		if n := e.h.storedPages(t, "d"); n != 0 {
			t.Errorf("batch 2: d has %d stored contribution page(s), want none", n)
		}
	}
	e.setStatus(t, "d", "1")
	e.run(t, "batch 3 [E]", rc710Events(EventTypeEnabled)...)
	e.wantOnPage(t, "end", "d", true)
	if e.h.storedPages(t, "d") == 0 {
		t.Error("end: no stored contribution for d")
	}
}

// P2: status rule, a disable commits before the page load.
func TestRC710P2_StatusRuleDisableBeforeLoadAgrees(t *testing.T) { rc710S1(t, true) }

// P3: event rule. Batch 2 retracts d by its last event while its rows load.
func TestRC710P3_EventRuleRetractedDocumentIsNotMerged(t *testing.T) { rc710S1(t, false) }

// P4: the disable commits before the load of the first batch, whose second batch
// is the enable that must restore the page.
func TestRC710P4_SplitBatchesEndWithTheDocument(t *testing.T) {
	for _, rule := range rc710Rules {
		t.Run(rule.name, func(t *testing.T) {
			e := newRC710Env(t, rule.withDB, rc710Page("d"))
			e.setStatus(t, "d", "1")
			e.reader.beforeLoad = func() { e.setStatus(t, "d", "0") }
			e.run(t, "batch 1 [E], disable commits before the load", rc710Events(EventTypeEnabled)...)
			e.setStatus(t, "d", "1")
			e.run(t, "batch 2 [D,E]", rc710Events(EventTypeDisabled, EventTypeEnabled)...)
			e.wantOnPage(t, "end", "d", true)
			if e.h.storedPages(t, "d") == 0 {
				t.Error("end: no stored contribution for d")
			}
		})
	}
}

// P5: a completion winner at status 0 is a disabled document: retracted, nothing
// stored, not on a page; its enable then merges it.
func TestRC710P5_CompletionAtStatusZeroIsDisabled(t *testing.T) {
	e := newRC710Env(t, true, rc710Page("d"))
	e.setStatus(t, "d", "0")
	e.run(t, "batch 1 [C]@0", rc653Event("d", EventTypeCompleted, "wiki"))
	if !slices.Contains(e.writer.stripped, "d") {
		t.Error("batch 1: d was not retracted")
	}
	if n := e.h.storedPages(t, "d"); n != 0 {
		t.Errorf("batch 1: d has %d stored contribution page(s), want none", n)
	}
	e.wantOnPage(t, "batch 1", "d", false)
	e.setStatus(t, "d", "1")
	e.run(t, "batch 2 [E]@1", rc710Events(EventTypeEnabled)...)
	e.wantOnPage(t, "end", "d", true)
	if e.h.storedPages(t, "d") == 0 {
		t.Error("end: no stored contribution for d")
	}
}

// P6: without a database the status is unknown, so a completion merges.
func TestRC710P6_CompletionWithoutDatabaseMerges(t *testing.T) {
	e := newRC710Env(t, false, rc710Page("d"))
	e.setStatus(t, "d", "0")
	e.run(t, "batch 1 [C]", rc653Event("d", EventTypeCompleted, "wiki"))
	e.wantOnPage(t, "batch 1", "d", true)
	if e.h.storedPages(t, "d") == 0 {
		t.Error("batch 1: no stored contribution for d")
	}
	e.run(t, "batch 2 [E]", rc710Events(EventTypeEnabled)...)
	e.wantOnPage(t, "end", "d", true)
}

// P7: x is outside d's batch and momentarily disabled at d's page load; its
// stored contribution, not its status, keeps it on the page.
func TestRC710P7_NonBatchDocumentKeepsItsContributionKey(t *testing.T) {
	for _, rule := range rc710Rules {
		t.Run(rule.name, func(t *testing.T) {
			e := newRC710Env(t, rule.withDB, rc710Page("d"), rc710Page("x"))
			e.setStatus(t, "d", "0")
			e.setStatus(t, "x", "1")
			e.run(t, "batch 1 x [E]", rc653Event("x", EventTypeEnabled, "wiki"))
			e.wantOnPage(t, "batch 1", "x", true)
			e.setStatus(t, "d", "1")
			e.reader.beforeLoad = func() { e.setStatus(t, "x", "0") }
			e.run(t, "batch 2 d [E], x disabled before the load", rc653Event("d", EventTypeEnabled, "wiki"))
			e.wantOnPage(t, "batch 2", "x", true)
			e.wantOnPage(t, "batch 2", "d", true)
			e.setStatus(t, "x", "1")
			e.run(t, "batch 3 x [D,E]", rc653Event("x", EventTypeDisabled, "wiki"), rc653Event("x", EventTypeEnabled, "wiki"))
			e.wantOnPage(t, "end", "x", true)
			e.wantOnPage(t, "end", "d", true)
			if e.h.storedPages(t, "x") == 0 {
				t.Error("end: no stored contribution for x")
			}
		})
	}
	t.Run("rule3_drop_without_the_key", rc710P7DropWithoutKey)
}

// P7 rule 3, drop direction: x is outside d's batch and has a live row on the
// loaded slug, but its stored contribution holds another key, so its row is not
// merged into the page for this key.
func rc710P7DropWithoutKey(t *testing.T) {
	e := newRC710Env(t, true, rc710Page("d"), rc710Page("x"))
	e.setStatus(t, "d", "1")
	e.setStatus(t, "x", "1")
	other := wikiDocumentContribution{DocumentID: "x", Pages: []wikiContributionPage{{Key: "entity\x00other", Slug: "other"}}}
	if err := e.h.store.Put(t.Context(), rc653Tenant, rc653KB, other); err != nil {
		t.Fatal(err)
	}
	e.process(t, rc653Event("d", EventTypeEnabled, "wiki"))
	e.wantOnPage(t, "batch 1", "d", true)
	e.wantOnPage(t, "batch 1", "x", false)
}

// P8: d is disabled at classification and its enable commits before the load: the
// batch retracts d, so its loaded rows are not merged.
func TestRC710P8_RetractedDocumentRowsAreNotMerged(t *testing.T) {
	e := newRC710Env(t, true, rc710Page("d"))
	e.setStatus(t, "d", "1")
	e.run(t, "batch 1 [E]", rc710Events(EventTypeEnabled)...)
	e.wantOnPage(t, "batch 1", "d", true)
	e.setStatus(t, "d", "0")
	e.reader.beforeLoad = func() { e.setStatus(t, "d", "1") }
	e.run(t, "batch 2 [D]@0, enable commits before the load", rc710Events(EventTypeDisabled)...)
	e.wantOnPage(t, "batch 2", "d", false)
	if n := e.h.storedPages(t, "d"); n != 0 {
		t.Errorf("batch 2: d has %d stored contribution page(s), want none", n)
	}
	e.run(t, "batch 3 [E]@1", rc710Events(EventTypeEnabled)...)
	e.wantOnPage(t, "end", "d", true)
}

// P9: a completion whose Variants exclude wiki commits an empty contribution, so
// its loaded rows on an affected slug are not merged.
func TestRC710P9_CompletionWithoutWikiVariantDoesNotMergeItsRows(t *testing.T) {
	e := newRC710Env(t, true, rc710Page("d"))
	e.setStatus(t, "d", "1")
	e.run(t, "batch 1 [E]", rc710Events(EventTypeEnabled)...)
	e.wantOnPage(t, "batch 1", "d", true)
	e.run(t, "batch 2 [C tree]", rc653Event("d", EventTypeCompleted, "tree"))
	if _, ok := e.writer.byKey[rc710Key]; ok {
		t.Errorf("batch 2: merged page kept with sources %v, want it removed", rc710Sources(e.writer))
	}
	if n := e.h.storedPages(t, "d"); n != 0 {
		t.Errorf("batch 2: d has %d stored contribution page(s), want none", n)
	}
}

// P10: a document outside the batch with no stored contribution stays on the page
// only if its status is not 0 (NULL included), or there is no database.
func TestRC710P10_NoContributionFallbackFollowsStatus(t *testing.T) {
	for _, tc := range []struct {
		name   string
		withDB bool
		status string
		keep   bool
	}{
		{"status_0", true, "0", false},
		{"status_1", true, "1", true},
		{"status_null", true, rc653Null, true},
		{"row_gone", true, rc653Missing, false},
		{"no_database", false, "0", true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			e := newRC710Env(t, tc.withDB, rc710Page("d"), rc710Page("y"))
			e.setStatus(t, "d", "1")
			e.setStatus(t, "y", tc.status)
			e.run(t, "batch 1 d [E]", rc653Event("d", EventTypeEnabled, "wiki"))
			e.wantOnPage(t, "batch 1", "d", true)
			e.wantOnPage(t, "batch 1", "y", tc.keep)
		})
	}
}

// P11: the classification of a completion winner, from one status read.
func TestRC710P11_CompletionWinnerClassification(t *testing.T) {
	newDoc := func(t *testing.T, status string) *rc653Harness {
		t.Helper()
		rc710InstallChat(t)
		h := newRC653Harness(t, rc672TreeRoot("d"), rc710Page("d"))
		h.setDoc(t, "d", status)
		return h
	}
	t.Run("status_0_is_disabled", func(t *testing.T) {
		h := newDoc(t, "0")
		if err := h.process(rc653Event("d", EventTypeCompleted)); err != nil {
			t.Fatalf("processBatch: %v", err)
		}
		if !h.retracted("d") || h.merged("d") || h.storedPages(t, "d") != 0 {
			t.Fatalf("retracted %v merged %v stored %d; want retracted, not merged, nothing stored", h.retracted("d"), h.merged("d"), h.storedPages(t, "d"))
		}
	})
	t.Run("row_gone_with_doc_deleted_is_deleted", func(t *testing.T) {
		h := newDoc(t, rc653Missing)
		if err := h.process(rc653Event("d", EventTypeDeleted), rc653Event("d", EventTypeCompleted)); err != nil {
			t.Fatalf("processBatch: %v", err)
		}
		if !h.retracted("d") || h.merged("d") {
			t.Fatalf("retracted %v merged %v; want the document retracted and not merged", h.retracted("d"), h.merged("d"))
		}
	})
	t.Run("row_gone_without_doc_deleted_is_dropped", func(t *testing.T) {
		h := newDoc(t, rc653Missing)
		if err := h.process(rc653Event("d", EventTypeCompleted)); err != nil {
			t.Fatalf("processBatch: %v", err)
		}
		if !h.untouched() {
			t.Fatalf("strips %v upserts %+v stored %v; want nothing written", h.writer.stripMergedCalls, h.nav.upserted, h.store.items)
		}
	})
	for _, status := range []string{rc653Null, "1"} {
		t.Run("status_"+status+"_is_completed_with_its_event_variants", func(t *testing.T) {
			h := newDoc(t, status)
			if err := h.process(rc653Event("d", EventTypeCompleted, "wiki")); err != nil {
				t.Fatalf("processBatch: %v", err)
			}
			if h.retracted("d") || h.merged("d") || h.storedPages(t, "d") == 0 {
				t.Fatalf("retracted %v merged %v stored %d; want completed for wiki only: not retracted, tree not merged, contribution stored", h.retracted("d"), h.merged("d"), h.storedPages(t, "d"))
			}
		})
	}
	t.Run("read_error_with_only_a_completion_fails_the_batch", func(t *testing.T) {
		h := newDoc(t, "1")
		if err := h.db.Exec("DROP TABLE document").Error; err != nil {
			t.Fatal(err)
		}
		if err := h.process(rc653Event("d", EventTypeCompleted, "wiki")); err == nil {
			t.Fatal("processBatch = nil, want the status read error")
		}
		if !h.untouched() {
			t.Fatalf("strips %v upserts %+v stored %v; want nothing written", h.writer.stripMergedCalls, h.nav.upserted, h.store.items)
		}
	})
}

func rc710ContributionRow(t *testing.T, doc string) map[string]interface{} {
	t.Helper()
	payload, err := json.Marshal(wikiDocumentContribution{DocumentID: doc, Pages: []wikiContributionPage{{Key: rc710Key, Slug: rc710Slug}}})
	if err != nil {
		t.Fatal(err)
	}
	return map[string]interface{}{"id": wikiContributionStateID(rc653KB, doc), "content_with_weight": string(payload)}
}

// P12: GetMany reads the contributions of many documents in bounded searches.
func TestRC710P12_GetManyReadsInBoundedSearches(t *testing.T) {
	ctx := context.Background()
	t.Run("engine_201_ids_make_two_searches", func(t *testing.T) {
		eng := &fakeEngine{searchChunks: []map[string]interface{}{rc710ContributionRow(t, "doc-3"), rc710ContributionRow(t, "stranger")}}
		store := &engineWikiContributionStore{engine: eng}
		ids := make([]string, 0, 201)
		for i := 0; i < 201; i++ {
			ids = append(ids, fmt.Sprintf("doc-%d", i))
		}
		got, err := store.GetMany(ctx, "tenant-1", rc653KB, ids)
		if err != nil {
			t.Fatal(err)
		}
		if len(eng.searchReqs) != 2 {
			t.Fatalf("searches = %d, want 2", len(eng.searchReqs))
		}
		for i, wantLimit := range []int{200, 1} {
			req := eng.searchReqs[i]
			if req.Limit != wantLimit {
				t.Errorf("search %d limit = %d, want %d", i, req.Limit, wantLimit)
			}
			idFilter, _ := req.Filter["id"].([]string)
			if len(idFilter) != wantLimit {
				t.Errorf("search %d id filter has %d ids, want %d", i, len(idFilter), wantLimit)
			}
			if req.Filter["type_kwd"] != wikiContributionCompileKWD || req.Filter["available_int"] != 0 {
				t.Errorf("search %d filter = %v, want type_kwd %q and available_int 0", i, req.Filter, wikiContributionCompileKWD)
			}
			if len(req.KbIDs) != 1 || req.KbIDs[0] != rc653KB || len(req.IndexNames) != 1 || req.IndexNames[0] != "ragflow_tenant-1" {
				t.Errorf("search %d scope = %v %v", i, req.IndexNames, req.KbIDs)
			}
		}
		if _, ok := got["doc-3"]; !ok || len(got) != 1 {
			t.Errorf("result keys = %v, want only doc-3 (absent ids and unrequested rows are not returned)", mapKeys(got))
		}
	})
	t.Run("engine_duplicates_are_asked_once", func(t *testing.T) {
		eng := &fakeEngine{searchChunks: []map[string]interface{}{rc710ContributionRow(t, "doc-1")}}
		store := &engineWikiContributionStore{engine: eng}
		got, err := store.GetMany(ctx, "tenant-1", rc653KB, []string{"doc-1", "doc-1", "doc-1"})
		if err != nil {
			t.Fatal(err)
		}
		idFilter, _ := eng.searchReqs[0].Filter["id"].([]string)
		if len(eng.searchReqs) != 1 || len(idFilter) != 1 || eng.searchReqs[0].Limit != 1 {
			t.Errorf("searches %d, ids %v, limit %d; want one search for one id", len(eng.searchReqs), idFilter, eng.searchReqs[0].Limit)
		}
		if _, ok := got["doc-1"]; !ok {
			t.Errorf("result keys = %v, want doc-1", mapKeys(got))
		}
	})
	t.Run("engine_exactly_200_ids_make_one_search", func(t *testing.T) {
		eng := &fakeEngine{}
		store := &engineWikiContributionStore{engine: eng}
		ids := make([]string, 0, 200)
		for i := 0; i < 200; i++ {
			ids = append(ids, fmt.Sprintf("doc-%d", i))
		}
		if _, err := store.GetMany(ctx, "tenant-1", rc653KB, ids); err != nil {
			t.Fatal(err)
		}
		if len(eng.searchReqs) != 1 || eng.searchReqs[0].Limit != 200 {
			t.Errorf("searches %d, want one with limit 200", len(eng.searchReqs))
		}
	})
	t.Run("engine_empty_input_searches_nothing", func(t *testing.T) {
		eng := &fakeEngine{}
		store := &engineWikiContributionStore{engine: eng}
		got, err := store.GetMany(ctx, "tenant-1", rc653KB, nil)
		if err != nil || got == nil || len(got) != 0 || eng.searchCalls != 0 {
			t.Errorf("got %v, err %v, searches %d; want an empty map and no search", got, err, eng.searchCalls)
		}
	})
	t.Run("memory_matches_the_engine", func(t *testing.T) {
		mem := &memoryWikiContributionStore{items: map[string]wikiDocumentContribution{}}
		if err := mem.Put(ctx, "tenant-1", rc653KB, wikiDocumentContribution{DocumentID: "doc-3", Pages: []wikiContributionPage{{Key: rc710Key, Slug: rc710Slug}}}); err != nil {
			t.Fatal(err)
		}
		got, err := mem.GetMany(ctx, "tenant-1", rc653KB, []string{"doc-3", "doc-3", "doc-9"})
		if err != nil || len(got) != 1 || len(got["doc-3"].Pages) != 1 {
			t.Errorf("got %v, err %v; want only doc-3 with its page", got, err)
		}
		empty, err := mem.GetMany(ctx, "tenant-1", rc653KB, nil)
		if err != nil || empty == nil || len(empty) != 0 {
			t.Errorf("empty input: got %v, err %v; want an empty map", empty, err)
		}
	})
	t.Run("unconfigured_fails_fast", func(t *testing.T) {
		_, err := newWikiContributionStore(nil).GetMany(ctx, "tenant-1", rc653KB, []string{"doc-1"})
		requireEngineError(t, err)
	})
}

func mapKeys[V any](m map[string]V) []string {
	keys := make([]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	return keys
}

// P13: x's rows are absent at another batch's slug load, so the page drops x while
// its contribution keeps the key. A replace of x with an identical signature must
// still bring x back onto the page.
func TestRC710P13_ReplacedDocumentReturnsToItsPage(t *testing.T) {
	e := newRC710Env(t, true, rc710Page("x"), rc710Page("d"))
	e.setStatus(t, "x", "1")
	e.setStatus(t, "d", "1")
	e.run(t, "batch 1 x [E]", rc653Event("x", EventTypeEnabled, "wiki"))
	e.wantOnPage(t, "batch 1", "x", true)

	e.reader.hide = map[string]bool{"x": true}
	e.process(t, rc653Event("d", EventTypeEnabled, "wiki"))
	e.reader.hide = nil
	if !e.holds("x") || e.writer.onPage("x", rc710Key) {
		t.Fatalf("batch 2 fixture: want x's contribution to hold the key and the page to lack x (holds %v, sources %v)", e.holds("x"), rc710Sources(e.writer))
	}

	e.run(t, "batch 3 x [D,C]", rc653Event("x", EventTypeDeleted, "wiki"), rc653Event("x", EventTypeCompleted, "wiki"))
	e.wantOnPage(t, "end", "x", true)
	e.wantOnPage(t, "end", "d", true)
	if !e.holds("x") {
		t.Error("end: x's stored contribution lost the key")
	}
}
