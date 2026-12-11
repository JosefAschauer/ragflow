//go:build integration

package datasetartifact

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"regexp"
	"slices"
	"sort"
	"strings"
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	"ragflow/internal/ingestion/knowledge_compile"
	"ragflow/internal/tokenizer"
)

// The dataset-structure read routes on the lab's qdrant-go (RC-644 fix unit,
// rc644_fix_design_20261211.md §3): GetDatasetStructure and GetDocumentGraph
// through the forkQdrantRouter the engine package builds, over rows the
// compile writer wrote. Endpoint and run id as in the knowledge_compile pins
// (U7IT_QDRANT_URL, U7IT_RUN; never localhost:6333, which is production's
// Qdrant); every collection is chunks_ragflow_u7it<run>_<dataset>, refused when
// present and dropped in the cleanup.

var rc644Run = regexp.MustCompile(`^[a-z0-9]{8,24}$`)

const rc644Dim = 4

type rc644Env struct {
	t      *testing.T
	eng    engine.DocEngine
	db     *gorm.DB
	tenant string
	base   string
	svc    *DatasetArtifactService
}

// rc644Setup opens the router on qdrant-go, installs it as the process engine
// (the structure routes read engine.Get), and points dao.DB at a database
// with the knowledgebase and fork-profile tables (no profile: upstream kind).
func rc644Setup(t *testing.T) *rc644Env {
	t.Helper()
	endpoint, run := os.Getenv("U7IT_QDRANT_URL"), os.Getenv("U7IT_RUN")
	if endpoint == "" && run == "" {
		t.Skip("U7IT_QDRANT_URL and U7IT_RUN are unset (the lab qdrant-go runner sets them)")
	}
	if !rc644Run.MatchString(run) {
		t.Fatalf("refusing run id %q", run)
	}
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	sqlDB.SetMaxOpenConns(1)
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.ForkDatasetProfile{}, &entity.CompilationTemplate{}); err != nil {
		t.Fatal(err)
	}
	pushServiceDB(t, db)
	t.Cleanup(forkmode.Set(true))
	// The rag analyzer pool, as --api and --ingestor run it: the writer then
	// stores tokenized content and the keyword fallback tokenizes its query
	// (RC-644 review F1), so the content pins hold on the indexed terms.
	if !tokenizer.IsInitialized() {
		if err := tokenizer.Init(&tokenizer.PoolConfig{MinSize: 1, MaxSize: 2}); err != nil {
			t.Fatalf("tokenizer pool: %v", err)
		}
		t.Cleanup(tokenizer.Close)
	}
	eng, err := engine.NewQdrantEngineForIntegration(endpoint, func() *gorm.DB { return db })
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(engine.InstallForIntegration(eng))
	tenant := "u7it" + run
	return &rc644Env{t: t, eng: eng, db: db, tenant: tenant, base: "ragflow_" + tenant, svc: NewDatasetArtifactService()}
}

// dataset adds an upstream dataset and creates its collection.
func (e *rc644Env) dataset(kb string) string {
	e.t.Helper()
	valid := string(entity.StatusValid)
	if err := e.db.Create(&entity.Knowledgebase{ID: kb, TenantID: e.tenant, Name: kb, EmbdID: "embed@x",
		Permission: string(entity.TenantPermissionMe), CreatedBy: e.tenant, ParserID: string(entity.ParserTypeNaive),
		ParserConfig: entity.JSONMap{}, Status: &valid}).Error; err != nil {
		e.t.Fatal(err)
	}
	ctx := context.Background()
	exists, err := e.eng.ChunkStoreExists(ctx, e.base, kb)
	if err != nil {
		e.t.Fatalf("store exists check: %v", err)
	}
	if exists {
		e.t.Fatalf("the store of %s/%s already exists", e.base, kb)
	}
	if err := e.eng.CreateChunkStore(ctx, e.base, kb, rc644Dim, "naive", "English"); err != nil {
		e.t.Fatalf("create store: %v", err)
	}
	e.t.Cleanup(func() {
		if err := e.eng.DropChunkStore(context.Background(), e.base, kb); err != nil {
			e.t.Errorf("drop store %s/%s: %v", e.base, kb, err)
		}
	})
	return kb
}

func (e *rc644Env) write(kb string, buckets ...knowledge_compile.StructureBucket) {
	e.t.Helper()
	if err := knowledge_compile.WriteMergedStructureForIntegration(context.Background(), e.eng, e.tenant, kb, buckets); err != nil {
		e.t.Fatalf("WriteMergedStructure: %v", err)
	}
}

func rc644Entity(template, name, description string) knowledge_compile.StructureBucket {
	return knowledge_compile.StructureBucket{
		Name: name, Type: "concept", Description: description, CompileKwd: "graph", TemplateKind: "graph",
		TemplateID: template, SourceDocIDs: []string{"d1"}, Vector: []float32{1, 1, 0.5, 0.25},
	}
}

func rc644Relation(template, from, to string) knowledge_compile.StructureBucket {
	return knowledge_compile.StructureBucket{
		Name: from + " " + to, Description: from + " links " + to, FromEntity: from, ToEntity: to, RelationType: "links",
		CompileKwd: "graph", TemplateKind: "graph", TemplateID: template, SourceDocIDs: []string{"d1"},
		Vector: []float32{0.5, 1, 0.5, 0.25},
	}
}

func (e *rc644Env) structure(kb, keywords string) (*DatasetStructureGraphResponse, error) {
	return e.svc.GetDatasetStructure(context.Background(), DatasetStructureGraphInput{
		TenantID: e.tenant, DatasetID: kb, Kind: "graph", Keywords: keywords,
	})
}

func entityNames(templates []DocumentStructureGraphTemplate) []string {
	var names []string
	for _, tpl := range templates {
		for _, n := range tpl.Entities {
			names = append(names, graphStr(n["name"]))
		}
	}
	sort.Strings(names)
	return names
}

// rc644Graph is a small graph: Alpha, Beta, Gamma and Alpha->Beta, Beta->Gamma,
// with descriptions that carry terms no entity name holds.
func (e *rc644Env) rc644Graph(kb string) {
	e.write(kb,
		rc644Entity("tpl-a", "Alpha", "zephyr winds over the plain"),
		rc644Entity("tpl-a", "Beta", "quokka colony near the river"),
		rc644Entity("tpl-a", "Gamma", "the -foo marker stone"),
		rc644Relation("tpl-a", "Alpha", "Beta"),
		rc644Relation("tpl-a", "Beta", "Gamma"),
	)
}

// P8 (O10): the totals count every entity and relation.
func TestRC644P8StructureTotals(t *testing.T) {
	env := rc644Setup(t)
	kb := env.dataset("rc644p8")
	env.rc644Graph(kb)
	resp, err := env.structure(kb, "")
	if err != nil || resp.TotalEntities != 3 || resp.TotalRelations != 2 {
		t.Fatalf("structure = %+v, %v; want totals 3 and 2", resp, err)
	}
}

// P9 (O11): the full load ordered by id returns every row (order not asserted).
func TestRC644P9OrderedLoadReturnsEveryRow(t *testing.T) {
	env := rc644Setup(t)
	kb := env.dataset("rc644p9")
	env.rc644Graph(kb)
	resp, err := env.structure(kb, "")
	if err != nil || !slices.Equal(entityNames(resp.Templates), []string{"Alpha", "Beta", "Gamma"}) || resp.ReturnedRelations != 2 {
		t.Fatalf("structure = %+v, %v; want Alpha, Beta, Gamma and 2 relations", resp, err)
	}
}

// P10 (O12): the name scan pages past its first 1000 names.
func TestRC644P10NameScanSeesEveryPage(t *testing.T) {
	env := rc644Setup(t)
	kb := env.dataset("rc644p10")
	const n = 1010
	buckets := make([]knowledge_compile.StructureBucket, 0, n)
	for i := range n {
		buckets = append(buckets, rc644Entity("tpl-a", fmt.Sprintf("Node %04d", i), "plain filler"))
	}
	env.write(kb, buckets...)
	resp, err := env.structure(kb, "node")
	if err != nil || resp.ReturnedEntities != n {
		t.Fatalf("keyword node: returned %d entities, err %v; want %d", respEntities(resp), err, n)
	}
}

func respEntities(resp *DatasetStructureGraphResponse) int {
	if resp == nil {
		return -1
	}
	return resp.ReturnedEntities
}

// P11 (O13 + C3): a keyword no name holds is served by the content fallback.
func TestRC644P11KeywordFallbackServed(t *testing.T) {
	env := rc644Setup(t)
	kb := env.dataset("rc644p11")
	env.rc644Graph(kb)
	resp, err := env.structure(kb, "zephyr")
	if err != nil || !matched(resp.Templates, "Alpha") {
		t.Fatalf("keyword zephyr: %+v, %v; want Alpha matched", resp, err)
	}
}

// P11b (C4): an upper-case operator word is a literal term on Qdrant, kept as
// a term: Delta shares only `and` with the query, so dropping the word loses it.
func TestRC644P11bOperatorWordIsATerm(t *testing.T) {
	env := rc644Setup(t)
	kb := env.dataset("rc644p11b")
	env.rc644Graph(kb)
	env.write(kb, rc644Entity("tpl-a", "Delta", "salt and pepper"))
	resp, err := env.structure(kb, "zephyr AND quokka")
	if err != nil || !matched(resp.Templates, "Alpha") || !matched(resp.Templates, "Beta") || !matched(resp.Templates, "Delta") {
		t.Fatalf("keyword 'zephyr AND quokka': %+v, %v; want Alpha, Beta and Delta matched", resp, err)
	}
}

// contentTerms reads the content_ltks terms the writer stored for an entity.
func (e *rc644Env) contentTerms(kb, name string) []string {
	e.t.Helper()
	res, err := e.eng.Search(context.Background(), &types.SearchRequest{
		IndexNames: []string{e.base}, KbIDs: []string{kb}, SelectFields: []string{"id", "content_ltks"},
		Filter: map[string]interface{}{"kb_id": kb, "name_kwd": strings.ToLower(name)}, Limit: 10,
	})
	if err != nil || len(res.Chunks) != 1 {
		e.t.Fatalf("read back %s: %+v, %v; want one row", name, res, err)
	}
	ltks, _ := res.Chunks[0]["content_ltks"].(string)
	return strings.Fields(ltks)
}

// P11c (C4 + review F1): a leading minus is no prohibition, and the keyword
// meets the tokenized content: the writer stored `-foo` as the term `foo`.
func TestRC644P11cLeadingMinusMeetsTokenizedContent(t *testing.T) {
	env := rc644Setup(t)
	kb := env.dataset("rc644p11c")
	env.rc644Graph(kb)
	if terms := env.contentTerms(kb, "Gamma"); !slices.Contains(terms, "foo") || slices.Contains(terms, "-foo") {
		t.Fatalf("Gamma content_ltks = %q; want the tokenized term foo and no -foo", terms)
	}
	resp, err := env.structure(kb, "-foo")
	if err != nil || !matched(resp.Templates, "Gamma") {
		t.Fatalf("keyword -foo: %+v, %v; want Gamma matched", resp, err)
	}
}

// P11g (review F1): a hyphenated keyword is searched as its tokens; the
// untokenized `foo-bar` is no stored term.
func TestRC644P11gHyphenatedKeywordMeetsTokenizedContent(t *testing.T) {
	env := rc644Setup(t)
	kb := env.dataset("rc644p11g")
	env.rc644Graph(kb)
	resp, err := env.structure(kb, "foo-bar")
	if err != nil || !matched(resp.Templates, "Gamma") {
		t.Fatalf("keyword foo-bar: %+v, %v; want Gamma matched", resp, err)
	}
}

// P11f (C4): an ideographic space separates two terms.
func TestRC644P11fIdeographicSpaceSeparatesTerms(t *testing.T) {
	env := rc644Setup(t)
	kb := env.dataset("rc644p11f")
	env.rc644Graph(kb)
	resp, err := env.structure(kb, "zephyr　quokka")
	if err != nil || !matched(resp.Templates, "Alpha") || !matched(resp.Templates, "Beta") {
		t.Fatalf("keyword 'zephyr<U+3000>quokka': %+v, %v; want Alpha and Beta matched", resp, err)
	}
}

// P11d (O13 on both routes): the document graph's keyword fallback is served
// too. The document-level rows are the compiled document products
// (productsToChunkDocs' shape), which the compile writer does not write, so
// they are inserted here. Their content columns are tokenized as
// productsToChunkDocs tokenizes them (tokenizer.New(language).Tokenize, then
// FineGrainedTokenize), with the pool the fixture opened.
func TestRC644P11dKeywordFallbackOnBothRoutes(t *testing.T) {
	env := rc644Setup(t)
	kb := env.dataset("rc644p11d")
	env.rc644Graph(kb)
	tok := tokenizer.New("")
	var rows []map[string]interface{}
	for _, e := range []struct{ id, name, description string }{
		{"rc644_doc_alpha", "Alpha", "zephyr winds over the plain"},
		{"rc644_doc_beta", "Beta", "quokka colony near the river"},
	} {
		payload, _ := json.Marshal(map[string]string{"name": e.name, "type": "concept", "description": e.description})
		ltks, err := tok.Tokenize(e.description)
		if err != nil {
			t.Fatalf("tokenize %q: %v", e.description, err)
		}
		smLtks, err := tok.FineGrainedTokenize(ltks)
		if err != nil {
			t.Fatalf("fine-grained tokenize %q: %v", ltks, err)
		}
		rows = append(rows, map[string]interface{}{
			"id": e.id, "doc_id": "doc1", "kb_id": kb, "available_int": 0, "compile_kwd": "graph", "scope_kwd": "doc",
			"type_kwd": "entity", "name_kwd": strings.ToLower(e.name), "compilation_template_ids": []string{"tpl-a"},
			"content_with_weight": string(payload), "content_ltks": ltks, "content_sm_ltks": smLtks,
			"source_doc_ids": []string{"doc1"},
		})
	}
	if _, err := env.eng.InsertChunks(context.Background(), rows, env.base, kb, ""); err != nil {
		t.Fatalf("seed document rows: %v", err)
	}
	dataset, dErr := env.structure(kb, "zephyr")
	document, gErr := env.svc.GetDocumentGraph(context.Background(), DocumentStructureGraphInput{
		TenantID: env.tenant, DatasetID: kb, DocumentID: "doc1", Keywords: "zephyr",
	})
	if dErr != nil || gErr != nil || !matched(dataset.Templates, "Alpha") || !matched(document.Templates, "Alpha") {
		t.Fatalf("dataset route %+v, %v; document route %+v, %v; want Alpha matched on both", dataset, dErr, document, gErr)
	}
}

// P12 (O14): the relation expansion from a matched entity returns its
// neighbour.
func TestRC644P12RelationExpansionReturnsNeighbours(t *testing.T) {
	env := rc644Setup(t)
	kb := env.dataset("rc644p12")
	env.rc644Graph(kb)
	resp, err := env.structure(kb, "alpha")
	if err != nil || !slices.Contains(entityNames(resp.Templates), "Beta") {
		t.Fatalf("keyword alpha: %+v, %v; want the neighbour Beta", resp, err)
	}
}

// P13 (O15): the grouped read returns each template once.
func TestRC644P13GroupedReadOncePerTemplate(t *testing.T) {
	env := rc644Setup(t)
	kb := env.dataset("rc644p13")
	env.write(kb,
		rc644Entity("tpl-a", "Alpha", "first template"),
		rc644Entity("tpl-a", "Beta", "first template"),
		rc644Entity("tpl-b", "Gamma", "second template"),
	)
	resp, err := env.structure(kb, "")
	var ids []string
	if resp != nil {
		for _, tpl := range resp.Templates {
			ids = append(ids, tpl.TemplateID)
		}
	}
	sort.Strings(ids)
	if err != nil || !slices.Equal(ids, []string{"tpl-a", "tpl-b"}) {
		t.Fatalf("templates %v, err %v; want tpl-a and tpl-b once each", ids, err)
	}
}

// P14: a fork-profile dataset gets the bounded engine's refusal naming the
// fork route, not an empty answer.
func TestRC644P14ForkProfileDatasetRefusedByName(t *testing.T) {
	env := rc644Setup(t)
	kb := "rc644p14"
	valid := string(entity.StatusValid)
	for _, row := range []any{
		&entity.Knowledgebase{ID: kb, TenantID: env.tenant, Name: kb, EmbdID: "embed@x",
			Permission: string(entity.TenantPermissionMe), CreatedBy: env.tenant, ParserID: string(entity.ParserTypeNaive),
			ParserConfig: entity.JSONMap{}, Status: &valid},
		&entity.ForkDatasetProfile{KbID: kb, Profile: "fork", ParserConfig: entity.JSONMap{}},
	} {
		if err := env.db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	resp, err := env.structure(kb, "")
	if err == nil || !strings.Contains(err.Error(), "POST /api/v1/retrieval") {
		t.Fatalf("fork-profile structure = %+v, %v; want the bounded refusal naming the fork route", resp, err)
	}
}

func matched(templates []DocumentStructureGraphTemplate, name string) bool {
	for _, tpl := range templates {
		for _, n := range tpl.Entities {
			if graphStr(n["name"]) == name && n["matched"] == true {
				return true
			}
		}
	}
	return false
}
