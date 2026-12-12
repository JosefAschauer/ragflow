package knowledge_compile

import (
	"context"
	"reflect"
	"slices"
	"sort"
	"testing"

	kccommon "ragflow/internal/ingestion/component/knowledge_compiler/common"
	"ragflow/internal/service/nav"
)

// RC-672 U4b unit pins (rc672_u4b_design_20261212.md r1, §3.2): the "replaced"
// classification of processBatch on a recording fakeWriter, and the client
// predicate and engine guard of engineWriter.StripStructureSources on a
// fakeEngine.

// rc672StructureStripper is the method U4b adds to Writer. Tests reach it only
// through rc672StripStructure, so the pins compile before the method exists.
type rc672StructureStripper interface {
	StripStructureSources(ctx context.Context, tenant, kb string, docIDs []string) error
}

func rc672StripStructure(t *testing.T, w any, ctx context.Context, tenant, kb string, docIDs []string) error {
	t.Helper()
	s, ok := w.(rc672StructureStripper)
	if !ok {
		t.Fatalf("writer %T has no StripStructureSources", w)
	}
	return s.StripStructureSources(ctx, tenant, kb, docIDs)
}

var rc672FullVariants = []string{
	string(kccommon.VariantStructure), string(kccommon.VariantTree), string(kccommon.VariantWiki),
}

func rc672Entry(docID string, et EventType, variants ...string) BacklogEntry {
	return BacklogEntry{DocID: docID, EventType: string(et), Variants: variants}
}

// rc672DocProducts is d's current parse: one structure entity (bucket Alpha)
// and a tree root (navigation input). No wiki products.
func rc672DocProducts(docID string) []kccommon.Product {
	return []kccommon.Product{
		{
			DocID: docID, Variant: kccommon.VariantStructure, Kind: "graph", TemplateID: "tpl-graph",
			Content: `{"name":"Alpha","type":"concept","description":"Alpha description"}`,
			Meta:    map[string]any{"kind": "entity", "name": "Alpha", "entity_type": "concept"},
		},
		{
			DocID: docID, Variant: kccommon.VariantTree, Content: "document summary",
			Meta: map[string]any{"kind": "root"},
		},
	}
}

// TestRC672U1ReplacedClassification: StripStructureSources gets exactly the
// documents whose batch holds a doc_deleted and whose winner is a completion
// (doc_completed or doc_enabled); StripMergedSources and DeleteStructureForDocs
// keep their retraction inputs, the latter plus the replaced set; a completed
// document dispatches the union of its trailing completion run's Variants.
func TestRC672U1ReplacedClassification(t *testing.T) {
	const d = "d"
	full := rc672FullVariants
	structTree := []string{string(kccommon.VariantStructure), string(kccommon.VariantTree)}
	wiki := string(kccommon.VariantWiki)
	D := func() BacklogEntry { return rc672Entry(d, EventTypeDeleted, full...) }
	C := func(v ...string) BacklogEntry { return rc672Entry(d, EventTypeCompleted, v...) }
	E := func() BacklogEntry { return rc672Entry(d, EventTypeEnabled, full...) }
	X := func() BacklogEntry { return rc672Entry(d, EventTypeDisabled, full...) }
	one := [][]string{{d}}
	type want struct {
		stripStructure  [][]string
		stripMerged     [][]string
		deleteStructure [][]string
		// merged: d's structure product reaches the structure merge and d's
		// navigation is upserted and never removed. notMerged: neither reaches
		// the merge (the trailing run is wiki-only).
		merged, notMerged bool
	}
	cases := []struct {
		name    string
		entries []BacklogEntry
		want    want
	}{
		{"1_D", []BacklogEntry{D()}, want{stripMerged: one, deleteStructure: one}},
		{"2_C", []BacklogEntry{C(full...)}, want{merged: true}},
		{"3_D_C", []BacklogEntry{D(), C(full...)}, want{stripStructure: one, deleteStructure: one, merged: true}},
		// The union restarts at the doc_deleted: the structure variant of the
		// first completion does not survive it.
		{"4_C_D_Cwiki", []BacklogEntry{C(structTree...), D(), C(wiki)}, want{stripStructure: one, deleteStructure: one, notMerged: true}},
		{"5_D_E", []BacklogEntry{D(), E()}, want{stripStructure: one, deleteStructure: one, merged: true}},
		{"6_D_X", []BacklogEntry{D(), X()}, want{stripMerged: one, deleteStructure: one}},
		{"7_C_D", []BacklogEntry{C(full...), D()}, want{stripMerged: one, deleteStructure: one}},
		{"8a_X_C", []BacklogEntry{X(), C(full...)}, want{merged: true}},
		{"8b_X_E", []BacklogEntry{X(), E()}, want{merged: true}},
		{"9_D_X_C", []BacklogEntry{D(), X(), C(full...)}, want{stripStructure: one, deleteStructure: one, merged: true}},
		{"10_D_Cfull_Cwiki", []BacklogEntry{D(), C(full...), C(wiki)}, want{stripStructure: one, deleteStructure: one, merged: true}},
		{"11_Cfull_Cwiki", []BacklogEntry{C(full...), C(wiki)}, want{merged: true}},
		{"12_Clegacy_Cwiki", []BacklogEntry{C(), C(wiki)}, want{merged: true}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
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
			if err := c.processBatch(context.Background(), "tenant-1", "kb-1", "", tc.entries, nil); err != nil {
				t.Fatalf("processBatch: %v", err)
			}
			check := func(what string, got, want [][]string) {
				t.Helper()
				if len(got) == 0 && len(want) == 0 {
					return
				}
				if !reflect.DeepEqual(got, want) {
					t.Errorf("%s calls = %v, want %v", what, got, want)
				}
			}
			check("StripStructureSources", fw.stripStructureCalls, tc.want.stripStructure)
			check("StripMergedSources", fw.stripMergedCalls, tc.want.stripMerged)
			check("DeleteStructureForDocs", fw.deleteStructureCalls, tc.want.deleteStructure)
			merged := false
			for _, b := range fw.buckets {
				if b.Name == "Alpha" && slices.Contains(b.SourceDocIDs, d) {
					merged = true
				}
			}
			upserted := false
			for _, in := range recorder.upserted {
				if in.DocID == d {
					upserted = true
				}
			}
			removed := slices.Contains(recorder.removed, d)
			if tc.want.merged && (!merged || !upserted || removed) {
				t.Errorf("structure merged %v (buckets %v), nav upserted %v, nav removed %v; want d merged, upserted and not removed",
					merged, fw.buckets, upserted, removed)
			}
			if tc.want.notMerged && (merged || upserted) {
				t.Errorf("structure merged %v (buckets %v), nav upserted %v; want neither", merged, fw.buckets, upserted)
			}
		})
	}
}

// rc672UpdateEngine is the fakeEngine with every partial update recorded by row
// id (the new source_doc_ids).
type rc672UpdateEngine struct {
	*fakeEngine
	updates map[string][]string
}

func (e *rc672UpdateEngine) UpdateChunks(_ context.Context, cond, newValue map[string]interface{}, _, _ string) error {
	id, _ := cond["id"].(string)
	e.updates[id] = firstStringSlice(newValue["source_doc_ids"])
	return nil
}

func (e *rc672UpdateEngine) deletedIDs() []string {
	var ids []string
	for _, cond := range e.deleteConds {
		ids = append(ids, firstStringSlice(cond["id"])...)
	}
	sort.Strings(ids)
	return ids
}

func rc672StripRows() []map[string]interface{} {
	return []map[string]interface{}{
		{"id": "wiki-1", "kb_id": "kb-1", "available_int": 1, "scope_kwd": "dataset", "compile_kwd": "wiki",
			"type_kwd": "wiki_page", "source_doc_ids": []string{"d"}},
		{"id": "ent-typed", "kb_id": "kb-1", "available_int": 1, "scope_kwd": "dataset", "compile_kwd": "graph",
			"type_kwd": "entity", "source_doc_ids": []string{"d", "e"}},
		{"id": "ent-kg", "kb_id": "kb-1", "available_int": 1, "scope_kwd": "dataset", "compile_kwd": "graph",
			"knowledge_graph_kwd": "entity", "source_doc_ids": []string{"d"}},
	}
}

// TestRC672U2StripStructureSkipsWikiRows: fakeEngine ignores the filter, so
// only the client predicate keeps the wiki row out of the strip.
func TestRC672U2StripStructureSkipsWikiRows(t *testing.T) {
	eng := &rc672UpdateEngine{fakeEngine: &fakeEngine{engineType: "qdrant", searchChunks: rc672StripRows()}, updates: map[string][]string{}}
	w := engineWriter{eng: eng, pageVersionRecorder: silentPageHistory{}}
	if err := rc672StripStructure(t, w, context.Background(), "tenant-1", "kb-1", []string{"d"}); err != nil {
		t.Fatalf("StripStructureSources: %v", err)
	}
	if want := map[string][]string{"ent-typed": {"e"}}; !reflect.DeepEqual(eng.updates, want) {
		t.Errorf("updates = %v, want %v", eng.updates, want)
	}
	if got := eng.deletedIDs(); !slices.Equal(got, []string{"ent-kg"}) {
		t.Errorf("deleted = %v, want [ent-kg]", got)
	}
}

// TestRC672U3StripStructureUnsupportedEngine: an engine without dataset
// structure support fails the strip as DeleteStructureForDocs does, and writes
// nothing.
func TestRC672U3StripStructureUnsupportedEngine(t *testing.T) {
	eng := &rc672UpdateEngine{fakeEngine: &fakeEngine{engineType: "fake", searchChunks: rc672StripRows()}, updates: map[string][]string{}}
	w := engineWriter{eng: eng, pageVersionRecorder: silentPageHistory{}}
	if w.datasetStructureSupported() {
		t.Fatal("fixture: engine type fake is supported")
	}
	ctx := context.Background()
	err := rc672StripStructure(t, w, ctx, "tenant-1", "kb-1", []string{"d"})
	want := w.DeleteStructureForDocs(ctx, "tenant-1", "kb-1", []string{"d"})
	if err == nil || want == nil || err.Error() != want.Error() {
		t.Errorf("StripStructureSources = %v, want the DeleteStructureForDocs error %v", err, want)
	}
	if len(eng.updates) != 0 || len(eng.deleteConds) != 0 {
		t.Errorf("writes on an unsupported engine: updates %v, deletes %v; want none", eng.updates, eng.deleteConds)
	}
}
