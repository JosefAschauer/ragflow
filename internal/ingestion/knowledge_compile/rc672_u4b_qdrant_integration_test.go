//go:build integration

package knowledge_compile

import (
	"context"
	"fmt"
	"reflect"
	"slices"
	"sort"
	"strings"
	"testing"

	"ragflow/internal/engine"
	kccommon "ragflow/internal/ingestion/component/knowledge_compiler/common"
	"ragflow/internal/service/nav"
)

// RC-672 U4b integration pins (rc672_u4b_design_20261212.md r1, §3.1) on the
// lab's qdrant-go through the rc644 harness: processBatch with the real
// engineWriter. A batch holding a doc_deleted and ending in a completion for the
// same document must leave the structure rows and kg_build_meta markers the two
// batches [..D] and [rest] leave (oracle E, compared by logical identity).

const rc672Doc = "d"

// rc672Reader serves the documents' products like fakeReader and implements the
// two Wiki loaders, serving no page: the oracle's reference batches reach the
// scoped Wiki cleanup, which needs them to exist. Oracle E compares structure
// rows and markers only.
type rc672Reader struct{ *fakeReader }

func (rc672Reader) LoadMergedWikiPages(context.Context, string, string) ([]kccommon.Product, error) {
	return nil, nil
}

func (rc672Reader) LoadDocumentWikiPagesBySlugs(context.Context, string, string, []string) ([]kccommon.Product, error) {
	return nil, nil
}

// rc672Proc is one consumer with its own navigation recorder. The nav service
// is process-global, so process installs the recorder before each batch.
type rc672Proc struct {
	env   *rc644Env
	c     *Consumer
	nav   *recordingNavService
	store *memoryWikiContributionStore
}

func (e *rc644Env) rc672Consumer(w Writer, products []kccommon.Product, withContribution bool) *rc672Proc {
	e.t.Helper()
	store := &memoryWikiContributionStore{items: map[string]wikiDocumentContribution{}}
	if withContribution {
		contribution := buildWikiDocumentContribution(rc672Doc, products)
		if len(contribution.Pages) == 0 {
			e.t.Fatal("fixture: the contribution seed has no page")
		}
		if err := store.Put(context.Background(), e.tenant, e.kb, contribution); err != nil {
			e.t.Fatal(err)
		}
	}
	previous := nav.GetNavService()
	e.t.Cleanup(func() { nav.SetNavService(previous) })
	return &rc672Proc{env: e, nav: &recordingNavService{}, store: store, c: NewConsumer(
		NewFakeScheduler(),
		WithReader(rc672Reader{&fakeReader{products: products}}),
		WithWriter(w),
		WithDeduperFactory(func(context.Context, string) (Deduper, error) { return NewNoopDeduper(), nil }),
		withWikiContributionStore(store),
	)}
}

func (p *rc672Proc) process(entries []BacklogEntry) error {
	nav.SetNavService(p.nav)
	return p.c.processBatch(context.Background(), p.env.tenant, p.env.kb, "", entries, nil)
}

func rc672Struct(docID, name, kind string) kccommon.Product {
	return kccommon.Product{
		DocID: docID, Variant: kccommon.VariantStructure, Kind: kind, TemplateID: "tpl-" + kind,
		Content: fmt.Sprintf(`{"name":%q,"type":"concept","description":"%s description"}`, name, name),
		Vector:  rc644Vector(1),
		Meta:    map[string]any{"kind": "entity", "name": name, "entity_type": "concept"},
	}
}

func rc672Tree(docID string) kccommon.Product {
	return kccommon.Product{DocID: docID, Variant: kccommon.VariantTree, Content: "document summary",
		Meta: map[string]any{"kind": "root"}}
}

// rc672WikiPage is d's document-level page; the merged page P seeded by
// rc672SeedPage has the same slug and page type.
func rc672WikiPage(docID string) kccommon.Product {
	return kccommon.Product{DocID: docID, Variant: kccommon.VariantWiki, Content: "# Alpha\n\nBody", Vector: rc644Vector(1),
		Meta: map[string]any{"kind": "page", "slug": "entity/alpha", "page_type": "entity", "title": "Alpha"}}
}

func (e *rc644Env) rc672SeedPage() {
	e.t.Helper()
	err := e.writer().WriteMerged(context.Background(), e.tenant, e.kb, []kccommon.Product{{
		Variant: kccommon.VariantWiki, Content: "# Alpha\n\nBody", Vector: rc644Vector(1),
		Meta: map[string]any{"kind": "page", "slug": "entity/alpha", "page_type": "entity", "source_doc_ids": []string{rc672Doc}},
	}})
	if err != nil {
		e.t.Fatalf("seed wiki page: %v", err)
	}
	if got := e.rc672Pages(); len(got) != 1 {
		e.t.Fatalf("fixture: merged pages %v, want one", got)
	}
}

// rc672Pages reads the merged wiki pages: id -> sorted sources + body.
func (e *rc644Env) rc672Pages() map[string]string {
	out := map[string]string{}
	for id, row := range e.rows(map[string]any{"available_int": 1}, "id", "type_kwd", "source_doc_ids", "content_with_weight") {
		if structureString(row["type_kwd"]) == compileKwdWikiPage {
			out[id] = strings.Join(sortedStrings(row["source_doc_ids"]), ",") + "|" + structureString(row["content_with_weight"])
		}
	}
	return out
}

// rc672Identities is oracle E's view of a store: each structure row's logical
// identity with its sorted sources, and the kinds of the kg_build_meta markers.
func (e *rc644Env) rc672Identities() (map[string]string, []string) {
	e.t.Helper()
	rows := map[string]string{}
	for _, row := range e.rows(map[string]any{"scope_kwd": "dataset", "knowledge_graph_kwd": []string{"entity", "relation"}},
		"id", "compile_kwd", "compilation_template_ids", "compilation_template_kind_kwd", "type_kwd", "knowledge_graph_kwd",
		"name_kwd", "entity_type_kwd", "from_entity_kwd", "to_entity_kwd", "content_with_weight", "source_doc_ids") {
		identity := structureRowIdentity(row)
		if _, dup := rows[identity]; dup {
			e.t.Fatalf("two structure rows share identity %q", identity)
		}
		rows[identity] = strings.Join(sortedStrings(row["source_doc_ids"]), ",")
	}
	var kinds []string
	for _, marker := range e.markers() {
		kinds = append(kinds, structureString(marker["compile_kwd"]))
	}
	sort.Strings(kinds)
	return rows, kinds
}

// rc672Sources reads the dataset structure rows: bucket id -> sorted sources.
func (e *rc644Env) rc672Sources() map[string][]string {
	out := map[string][]string{}
	for id, row := range e.entities() {
		out[id] = sortedStrings(row["source_doc_ids"])
	}
	return out
}

func (e *rc644Env) rc672WantSources(want map[string][]string) {
	e.t.Helper()
	if got := e.rc672Sources(); !reflect.DeepEqual(got, want) {
		e.t.Errorf("structure rows (id -> sources) = %v, want %v", got, want)
	}
}

func (e *rc644Env) rc672WantMarkers(want ...string) {
	e.t.Helper()
	_, kinds := e.rc672Identities()
	if !slices.Equal(kinds, want) {
		e.t.Errorf("marker kinds = %v, want %v", kinds, want)
	}
}

// rc672Case is one pin's input, replayed by oracle E in a second store.
type rc672Case struct {
	kb               string
	seed             func(*rc644Env)
	products         []kccommon.Product
	withContribution bool
	entries          []BacklogEntry
}

// rc672OracleE processes cs in a second store (kb + "e") as two batches, the
// entries up to and including the last doc_deleted of d and then the rest, and
// requires the same structure identities and marker kinds as got.
func rc672OracleE(t *testing.T, cs rc672Case, got *rc644Env) {
	t.Helper()
	split := -1
	for i, entry := range cs.entries {
		if entry.DocID == rc672Doc && EventType(entry.EventType) == EventTypeDeleted {
			split = i
		}
	}
	if split < 0 {
		t.Fatal("fixture: oracle E needs a doc_deleted of d")
	}
	ref := rc644Setup(t, cs.kb+"e")
	cs.seed(ref)
	p := ref.rc672Consumer(ref.writer(), cs.products, cs.withContribution)
	if err := p.process(cs.entries[:split+1]); err != nil {
		t.Fatalf("oracle E: first reference batch: %v", err)
	}
	if rest := cs.entries[split+1:]; len(rest) > 0 {
		if err := p.process(rest); err != nil {
			t.Fatalf("oracle E: second reference batch: %v", err)
		}
	}
	gotRows, gotKinds := got.rc672Identities()
	wantRows, wantKinds := ref.rc672Identities()
	if !reflect.DeepEqual(gotRows, wantRows) || !slices.Equal(gotKinds, wantKinds) {
		t.Errorf("oracle E: one batch rows %v markers %v; two batches rows %v markers %v", gotRows, gotKinds, wantRows, wantKinds)
	}
}

// rc672Run seeds cs in its own store and processes its entries as one batch.
func rc672Run(t *testing.T, cs rc672Case) (*rc644Env, *rc672Proc) {
	t.Helper()
	env := rc644Setup(t, cs.kb)
	cs.seed(env)
	p := env.rc672Consumer(env.writer(), cs.products, cs.withContribution)
	if err := p.process(cs.entries); err != nil {
		t.Fatalf("processBatch: %v", err)
	}
	return env, p
}

func rc672D(docID string) BacklogEntry {
	return rc672Entry(docID, EventTypeDeleted, rc672FullVariants...)
}
func rc672C(docID string, variants ...string) BacklogEntry {
	if variants == nil {
		variants = rc672FullVariants
	}
	return rc672Entry(docID, EventTypeCompleted, variants...)
}

func (e *rc644Env) rc672SeedAB() {
	e.writeStructure(e.writer(), entityBucket("A", "graph", rc672Doc), entityBucket("B", "graph", rc672Doc, "e"))
}

// B1: the re-parse makes A only; B loses d.
func TestRC672B1ReparseStripsDroppedSources(t *testing.T) {
	cs := rc672Case{kb: "rc672b1", seed: (*rc644Env).rc672SeedAB,
		products: []kccommon.Product{rc672Struct(rc672Doc, "A", "graph")},
		entries:  []BacklogEntry{rc672D(rc672Doc), rc672C(rc672Doc)}}
	env, _ := rc672Run(t, cs)
	env.rc672WantSources(map[string][]string{
		env.bucketID(entityBucket("A", "graph")): {rc672Doc},
		env.bucketID(entityBucket("B", "graph")): {"e"},
	})
	rc672OracleE(t, cs, env)
}

// B2: the re-parse drops the timeline kind; its row and marker go.
func TestRC672B2ReparseDropsKindMarker(t *testing.T) {
	cs := rc672Case{kb: "rc672b2",
		seed:     func(e *rc644Env) { e.writeStructure(e.writer(), entityBucket("C", "timeline", rc672Doc)) },
		products: []kccommon.Product{rc672Struct(rc672Doc, "G", "graph")},
		entries:  []BacklogEntry{rc672D(rc672Doc), rc672C(rc672Doc)}}
	env, _ := rc672Run(t, cs)
	env.rc672WantSources(map[string][]string{env.bucketID(entityBucket("G", "graph")): {rc672Doc}})
	env.rc672WantMarkers("graph")
	rc672OracleE(t, cs, env)
}

// B3: a stale completion (no products for d) retracts d.
func TestRC672B3StaleCompletionRetracts(t *testing.T) {
	cs := rc672Case{kb: "rc672b3", seed: (*rc644Env).rc672SeedAB,
		entries: []BacklogEntry{rc672D(rc672Doc), rc672C(rc672Doc)}}
	env, _ := rc672Run(t, cs)
	env.rc672WantSources(map[string][]string{env.bucketID(entityBucket("B", "graph")): {"e"}})
	rc672OracleE(t, cs, env)
}

// B4 (guard): an unchanged wiki contribution keeps its merged page.
func TestRC672B4UnchangedWikiPageKept(t *testing.T) {
	cs := rc672Case{kb: "rc672b4",
		seed: func(e *rc644Env) {
			e.rc672SeedPage()
			e.writeStructure(e.writer(), entityBucket("A", "graph", rc672Doc))
		},
		products:         []kccommon.Product{rc672Struct(rc672Doc, "A", "graph"), rc672WikiPage(rc672Doc)},
		withContribution: true,
		entries:          []BacklogEntry{rc672D(rc672Doc), rc672C(rc672Doc)}}
	env := rc644Setup(t, cs.kb)
	cs.seed(env)
	pagesBefore := env.rc672Pages()
	p := env.rc672Consumer(env.writer(), cs.products, cs.withContribution)
	stored, _, _ := p.store.Get(context.Background(), env.tenant, env.kb, rc672Doc)
	if err := p.process(cs.entries); err != nil {
		t.Fatalf("processBatch: %v", err)
	}
	if got := env.rc672Pages(); !reflect.DeepEqual(got, pagesBefore) {
		t.Errorf("merged pages = %v, want unchanged %v", got, pagesBefore)
	}
	if after, ok, _ := p.store.Get(context.Background(), env.tenant, env.kb, rc672Doc); !ok || !reflect.DeepEqual(after, stored) {
		t.Errorf("contribution after = %v (present %v), want kept %v", after, ok, stored)
	}
	env.rc672WantSources(map[string][]string{env.bucketID(entityBucket("A", "graph")): {rc672Doc}})
	rc672OracleE(t, cs, env)
}

// B5: a re-parse to a wiki-only template with an unchanged contribution still
// retracts the old structure.
func TestRC672B5WikiOnlyTemplateRetractsStructure(t *testing.T) {
	cs := rc672Case{kb: "rc672b5",
		seed: func(e *rc644Env) {
			e.rc672SeedPage()
			e.writeStructure(e.writer(), entityBucket("A", "graph", rc672Doc))
		},
		products:         []kccommon.Product{rc672WikiPage(rc672Doc)},
		withContribution: true,
		entries:          []BacklogEntry{rc672D(rc672Doc), rc672C(rc672Doc, string(kccommon.VariantWiki))}}
	env := rc644Setup(t, cs.kb)
	cs.seed(env)
	pagesBefore := env.rc672Pages()
	p := env.rc672Consumer(env.writer(), cs.products, cs.withContribution)
	if err := p.process(cs.entries); err != nil {
		t.Fatalf("processBatch: %v", err)
	}
	env.rc672WantSources(map[string][]string{})
	if got := env.rc672Pages(); !reflect.DeepEqual(got, pagesBefore) {
		t.Errorf("merged pages = %v, want unchanged %v", got, pagesBefore)
	}
	rc672OracleE(t, cs, env)
}

// B6: the strip touches dataset structure rows only (server filter and client
// predicate), and finds a row that carries only knowledge_graph_kwd.
func TestRC672B6StripStructureTouchesOnlyStructure(t *testing.T) {
	env := rc644Setup(t, "rc672b6")
	a := entityBucket("A", "graph", rc672Doc)
	env.writeStructure(env.writer(), a)
	payload := `{"name":"K","type":"concept","description":"K description"}`
	if _, err := env.eng.InsertChunks(context.Background(), []map[string]interface{}{
		{"id": "rc672_wiki_entity", "doc_id": env.kb, "kb_id": env.kb, "available_int": 1, "compile_kwd": "wiki",
			"type_kwd": compileKwdWikiEntity, "scope_kwd": "dataset", "name_kwd": "alpha",
			"content_with_weight": "# Alpha", "source_doc_ids": []string{rc672Doc}},
		{"id": "rc672_kg_only", "doc_id": env.kb, "kb_id": env.kb, "available_int": 1, "compile_kwd": "graph",
			"knowledge_graph_kwd": "entity", "scope_kwd": "dataset", "name_kwd": "k",
			"content_with_weight": payload, "source_doc_ids": []string{rc672Doc, "e"}},
		{"id": "rc672_doc_scope", "doc_id": rc672Doc, "kb_id": env.kb, "available_int": 1, "compile_kwd": "graph",
			"type_kwd": "entity", "knowledge_graph_kwd": "entity", "scope_kwd": "doc", "name_kwd": "k",
			"content_with_weight": payload, "source_doc_ids": []string{rc672Doc}},
	}, env.base, env.kb, ""); err != nil {
		t.Fatalf("seed rows: %v", err)
	}
	all := func() map[string]map[string]any {
		return env.rows(map[string]any{}, "id", "type_kwd", "knowledge_graph_kwd", "scope_kwd", "source_doc_ids")
	}
	before := all()
	if kg := before["rc672_kg_only"]; kg == nil || structureString(kg["type_kwd"]) != "" || structureString(kg["knowledge_graph_kwd"]) != "entity" {
		t.Fatalf("fixture: kg-only row reads back as %v, want knowledge_graph_kwd=entity and no type_kwd", kg)
	}
	if err := rc672StripStructure(t, env.writer(), context.Background(), env.tenant, env.kb, []string{rc672Doc}); err != nil {
		t.Fatalf("StripStructureSources: %v", err)
	}
	after := all()
	for _, id := range []string{"rc672_wiki_entity", "rc672_doc_scope"} {
		if row := after[id]; row == nil || !slices.Equal(sortedStrings(row["source_doc_ids"]), []string{rc672Doc}) {
			t.Errorf("row %s after the strip = %v, want unchanged with sources [d]", id, row)
		}
	}
	if row, ok := after[env.bucketID(a)]; ok {
		t.Errorf("structure row A after the strip = %v, want deleted", row)
	}
	if row := after["rc672_kg_only"]; row == nil || !slices.Equal(sortedStrings(row["source_doc_ids"]), []string{"e"}) {
		t.Errorf("kg-only structure row after the strip = %v, want sources [e]", row)
	}
}

// rc672FailInsertEngine fails the first InsertChunks of dataset structure
// entity rows, once.
type rc672FailInsertEngine struct {
	engine.DocEngine
	fired bool
}

func (e *rc672FailInsertEngine) InsertChunks(ctx context.Context, chunks []map[string]interface{}, baseName, datasetID, language string) ([]string, error) {
	if !e.fired {
		for _, row := range chunks {
			if structureString(row["scope_kwd"]) == "dataset" && structureString(row["type_kwd"]) == "entity" {
				e.fired = true
				return nil, errInjected
			}
		}
	}
	return e.DocEngine.InsertChunks(ctx, chunks, baseName, datasetID, language)
}

// B7: the merge after the strip fails once; the failed run leaves d nowhere
// and B{e} in place, and the retry converges to B1's result.
func TestRC672B7RetryAfterFailedMergeConverges(t *testing.T) {
	cs := rc672Case{kb: "rc672b7", seed: (*rc644Env).rc672SeedAB,
		products: []kccommon.Product{rc672Struct(rc672Doc, "A", "graph")},
		entries:  []BacklogEntry{rc672D(rc672Doc), rc672C(rc672Doc)}}
	env := rc644Setup(t, cs.kb)
	cs.seed(env)
	eng := &rc672FailInsertEngine{DocEngine: env.eng}
	p := env.rc672Consumer(env.writerOn(eng), cs.products, false)
	if err := p.process(cs.entries); err == nil || !eng.fired {
		t.Fatalf("first run = %v (injected %v), want the injected error", err, eng.fired)
	}
	bID := env.bucketID(entityBucket("B", "graph"))
	if got := env.rc672Sources(); !reflect.DeepEqual(got, map[string][]string{bID: {"e"}}) {
		t.Errorf("rows after the failed run = %v, want only B{e}", got)
	}
	if err := p.process(cs.entries); err != nil {
		t.Fatalf("retry: %v", err)
	}
	env.rc672WantSources(map[string][]string{
		env.bucketID(entityBucket("A", "graph")): {rc672Doc},
		bID:                                      {"e"},
	})
	rc672OracleE(t, cs, env)
}

// rc672StripRecorder is the real writer with its StripStructureSources calls
// recorded.
type rc672StripRecorder struct {
	engineWriter
	t     *testing.T
	calls [][]string
}

func (w *rc672StripRecorder) StripStructureSources(ctx context.Context, tenant, kb string, docIDs []string) error {
	w.calls = append(w.calls, append([]string(nil), docIDs...))
	return rc672StripStructure(w.t, w.engineWriter, ctx, tenant, kb, docIDs)
}

// B8 (guard): a completion followed by a delete is a plain retraction.
func TestRC672B8CompletionThenDeleteIsPlainRetraction(t *testing.T) {
	env := rc644Setup(t, "rc672b8")
	env.writeStructure(env.writer(), entityBucket("A", "graph", rc672Doc))
	w := &rc672StripRecorder{engineWriter: env.writer(), t: t}
	p := env.rc672Consumer(w, []kccommon.Product{rc672Struct(rc672Doc, "A", "graph")}, false)
	if err := p.process([]BacklogEntry{rc672C(rc672Doc), rc672D(rc672Doc)}); err != nil {
		t.Fatalf("processBatch: %v", err)
	}
	env.rc672WantSources(map[string][]string{})
	if len(w.calls) != 0 {
		t.Errorf("StripStructureSources calls = %v, want none", w.calls)
	}
}

// B9: a wiki-only completion trailing a full one keeps d's structure and nav.
func TestRC672B9WikiOnlyTrailingCompletionKeepsStructure(t *testing.T) {
	cs := rc672Case{kb: "rc672b9",
		seed:     func(e *rc644Env) { e.writeStructure(e.writer(), entityBucket("A", "graph", rc672Doc)) },
		products: []kccommon.Product{rc672Struct(rc672Doc, "A", "graph"), rc672Tree(rc672Doc)},
		entries:  []BacklogEntry{rc672D(rc672Doc), rc672C(rc672Doc), rc672C(rc672Doc, string(kccommon.VariantWiki))}}
	env, p := rc672Run(t, cs)
	env.rc672WantSources(map[string][]string{env.bucketID(entityBucket("A", "graph")): {rc672Doc}})
	upserted := false
	for _, in := range p.nav.upserted {
		upserted = upserted || in.DocID == rc672Doc
	}
	if !upserted || slices.Contains(p.nav.removed, rc672Doc) {
		t.Errorf("nav upserted %v, removed %v; want d upserted and not removed", p.nav.upserted, p.nav.removed)
	}
	rc672OracleE(t, cs, env)
}

// B10 (guard): a replaced d and a deleted f share A{d,f}; the new parse of d
// still makes A.
func TestRC672B10ReplacedAndDeletedShareRow(t *testing.T) {
	cs := rc672Case{kb: "rc672b10",
		seed: func(e *rc644Env) {
			e.writeStructure(e.writer(), entityBucket("A", "graph", rc672Doc, "f"), entityBucket("B", "graph", "f", "g"))
		},
		products: []kccommon.Product{rc672Struct(rc672Doc, "A", "graph")},
		entries:  []BacklogEntry{rc672D(rc672Doc), rc672C(rc672Doc), rc672D("f")}}
	env, _ := rc672Run(t, cs)
	env.rc672WantSources(map[string][]string{
		env.bucketID(entityBucket("A", "graph")): {rc672Doc},
		env.bucketID(entityBucket("B", "graph")): {"g"},
	})
	rc672OracleE(t, cs, env)
}

// B11: the strip pages past one search page (2000 rows).
func TestRC672B11StripPagesPastOneBatch(t *testing.T) {
	const n = 2001
	cs := rc672Case{kb: "rc672b11",
		seed: func(e *rc644Env) {
			buckets := make([]StructureBucket, 0, n)
			for i := 0; i < n; i++ {
				buckets = append(buckets, entityBucket(fmt.Sprintf("N%04d", i), "graph", rc672Doc, "e"))
			}
			e.writeStructure(e.writer(), buckets...)
			if got := len(e.entities()); got != n {
				e.t.Fatalf("fixture: %d structure rows, want %d", got, n)
			}
		},
		entries: []BacklogEntry{rc672D(rc672Doc), rc672C(rc672Doc)}}
	env, _ := rc672Run(t, cs)
	got := env.rc672Sources()
	listing := 0
	for _, sources := range got {
		if !slices.Equal(sources, []string{"e"}) {
			listing++
		}
	}
	if len(got) != n || listing != 0 {
		t.Errorf("%d rows, %d not listing only e; want %d rows listing only e", len(got), listing, n)
	}
	rc672OracleE(t, cs, env)
}
