//go:build integration

package datasetartifact

import (
	"context"
	"os"
	"slices"
	"strings"
	"testing"

	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
	"ragflow/internal/service/nav"
	"ragflow/internal/service/nlp"
)

// RC-650 X9 on the lab's qdrant-go (rc650_x9_cell_table.md, C4): the read routes
// of a fork-profile dataset, over the router the engine package builds
// installed as the process engine. Compiled rows ("C") sit in the dataset
// collection chunks_ragflow_u7it<run>_<kb>, written through the router before
// the profile row exists (the upstream surface); source rows ("S") sit in the
// tenant collection ragflow_u7it<run>, where the fork store keeps its rows,
// planted with raw HTTP. Harness: rc644Setup and the x1b raw helpers of this
// package. Endpoint and run id come from the runner (U7IT_QDRANT_URL,
// U7IT_RUN); never localhost:6333, which is production's Qdrant.

// x9Raw wraps rc644's environment in the x1b raw-HTTP helpers (decoy planting).
func x9Raw(env *rc644Env) *x1bEnv {
	return &x1bEnv{t: env.t, endpoint: os.Getenv("U7IT_QDRANT_URL"), tenant: env.tenant, base: env.base, db: env.db,
		router: env.eng, view: engine.CompileStore(env.eng)}
}

// x9Fork gives the dataset its fork profile row.
func x9Fork(env *rc644Env, kb string) {
	env.t.Helper()
	if err := env.db.Create(&entity.ForkDatasetProfile{KbID: kb, Profile: "fork", ParserConfig: entity.JSONMap{}}).Error; err != nil {
		env.t.Fatal(err)
	}
	// Runs before the dataset's store drop: the bounded engine refuses a drop.
	env.t.Cleanup(func() { env.db.Delete(&entity.ForkDatasetProfile{}, "kb_id = ?", kb) })
}

// x9ForkNoStore adds a fork dataset that has no compile collection at all.
func x9ForkNoStore(env *rc644Env, kb string) {
	env.t.Helper()
	valid := string(entity.StatusValid)
	for _, row := range []any{
		&entity.Knowledgebase{ID: kb, TenantID: env.tenant, Name: kb, EmbdID: "embed@x",
			Permission: string(entity.TenantPermissionMe), CreatedBy: env.tenant, ParserID: string(entity.ParserTypeNaive),
			ParserConfig: entity.JSONMap{}, Status: &valid},
		&entity.ForkDatasetProfile{KbID: kb, Profile: "fork", ParserConfig: entity.JSONMap{}},
	} {
		if err := env.db.Create(row).Error; err != nil {
			env.t.Fatal(err)
		}
	}
}

// x9Plant writes rows into the dataset's compile collection through the router.
func x9Plant(env *rc644Env, kb string, rows ...map[string]any) {
	env.t.Helper()
	chunks := make([]map[string]interface{}, len(rows))
	for i, row := range rows {
		if _, ok := row["q_4_vec"]; !ok {
			row["q_4_vec"] = []float64{1, 0.5, 0.25, 0.1}
		}
		if _, ok := row["doc_id"]; !ok {
			row["doc_id"] = "x9-doc"
		}
		if _, ok := row["available_int"]; !ok {
			row["available_int"] = 1
		}
		chunks[i] = row
	}
	if _, err := env.eng.InsertChunks(context.Background(), chunks, env.base, kb, "English"); err != nil {
		env.t.Fatalf("plant rows: %v", err)
	}
}

// x9EntityIDs reads the entity rows' ids by name from the dataset's store.
func x9EntityIDs(env *rc644Env, kb string) map[string]string {
	env.t.Helper()
	res, err := env.eng.Search(context.Background(), &types.SearchRequest{
		IndexNames: []string{env.base}, KbIDs: []string{kb}, Limit: 10,
		SelectFields: []string{"id", "name_kwd"},
		Filter:       map[string]interface{}{"knowledge_graph_kwd": []string{"entity"}, "kb_id": []string{kb}},
	})
	if err != nil || res == nil {
		env.t.Fatalf("read entity ids: %v", err)
	}
	ids := map[string]string{}
	for _, c := range res.Chunks {
		ids[strings.ToLower(graphStr(c["name_kwd"]))] = graphStr(c["id"])
	}
	return ids
}

func x9StructureNames(resp *DatasetStructureGraphResponse) []string {
	var names []string
	for _, tpl := range resp.Templates {
		for _, n := range tpl.Entities {
			names = append(names, graphStr(n["name"]))
		}
	}
	return names
}

// x9Entity is an rc644 entity bucket naming one source chunk.
func x9Entity(name, description, sourceChunk string) knowledge_compile.StructureBucket {
	b := rc644Entity("tpl-a", name, description)
	b.SourceChunkIDs = []string{sourceChunk}
	return b
}

// X9P91: a fork dataset's compiled rows are served through the three routes
// (structure, wiki page list, wiki page read), and the structure bucket lists
// its rows in SOURCE order, read from the fork store: the row ids sort one way
// and the planted chunk_order_int values the other. buildBucket swallows an
// order-lookup error, so only the reversed order shows C4 ran.
func TestRC650X9P91_ForkDatasetCompiledRowsAreServed(t *testing.T) {
	env := rc644Setup(t)
	kb := env.dataset("x9p91")
	env.write(kb, x9Entity("Alpha", "first", "x9p91-src-a"), x9Entity("Beta", "second", "x9p91-src-b"))
	const slug = "x9p91"
	x9Plant(env, kb, x1bPage("x9p91-page", kb, slug, "compiled body"))
	ids := x9EntityIDs(env, kb)
	if ids["alpha"] == "" || ids["beta"] == "" {
		t.Fatalf("entity ids = %v; want both planted entities", ids)
	}
	first, second := "Alpha", "Beta" // by row id order
	if ids["beta"] < ids["alpha"] {
		first, second = "Beta", "Alpha"
	}
	src := map[string]string{"Alpha": "x9p91-src-a", "Beta": "x9p91-src-b"}
	x9Fork(env, kb)
	raw := x9Raw(env)
	raw.plantS(kb,
		map[string]any{"id": src[first], "chunk_order_int": 9},
		map[string]any{"id": src[second], "chunk_order_int": 1},
	)

	resp, err := env.structure(kb, "")
	if err != nil {
		t.Fatalf("structure = %v; want nil", err)
	}
	if got, want := x9StructureNames(resp), []string{second, first}; !slices.Equal(got, want) {
		t.Errorf("structure entities = %v; want source order %v (id order is %v)", got, want, []string{first, second})
	}
	items, total, err := env.svc.ListWikiPages(context.Background(), env.tenant, kb, "", "", "", 1, 10)
	if err != nil || total != 1 || len(items) != 1 {
		t.Errorf("ListWikiPages = %v, %d, %v; want the one planted page", items, total, err)
	}
	detail, err := env.svc.GetWikiPage(context.Background(), env.tenant, kb, "entity", slug)
	if err != nil || detail == nil || detail.ContentMd != "compiled body" {
		t.Errorf("GetWikiPage = %+v, %v; want the compiled page", detail, err)
	}
}

// X9P92: a fork dataset that was never compiled answers the three routes empty
// and without an error (this replaces rc644 P14, which expected a refusal).
func TestRC650X9P92_NeverCompiledForkDatasetAnswersEmpty(t *testing.T) {
	env := rc644Setup(t)
	const kb = "x9p92"
	x9ForkNoStore(env, kb)

	resp, err := env.structure(kb, "")
	if err != nil || resp == nil || len(resp.Templates) != 0 {
		t.Errorf("structure = %+v, %v; want empty and nil", resp, err)
	}
	items, total, err := env.svc.ListWikiPages(context.Background(), env.tenant, kb, "", "", "", 1, 10)
	if err != nil || total != 0 || len(items) != 0 {
		t.Errorf("ListWikiPages = %v, %d, %v; want empty and nil", items, total, err)
	}
	detail, err := env.svc.GetWikiPage(context.Background(), env.tenant, kb, "entity", "none")
	if err != nil || detail != nil {
		t.Errorf("GetWikiPage = %+v, %v; want nil and nil", detail, err)
	}
}

// x9SourceRows is the five source ids of X9P95a: two own rows with a reading
// order (3 and 0), an own row without the field, an id absent from the fork
// store, and an id owned by another dataset of the same tenant collection.
func x9SourceRows(ids ...string) []map[string]interface{} {
	list := make([]interface{}, len(ids))
	for i, id := range ids {
		list[i] = id
	}
	return []map[string]interface{}{{"source_chunk_ids": list}}
}

// X9P95a: structureSourceOrder on a fork dataset reads the fork store by id:
// the order 0 is kept, a row without chunk_order_int and the two foreign ids
// are absent.
func TestRC650X9P95a_SourceOrderReadsTheForkStore(t *testing.T) {
	env := rc644Setup(t)
	kb := env.dataset("x9p95a")
	x9Fork(env, kb)
	raw := x9Raw(env)
	raw.plantS(kb,
		map[string]any{"id": "x9-own3", "chunk_order_int": 3},
		map[string]any{"id": "x9-own0", "chunk_order_int": 0},
		map[string]any{"id": "x9-nofield"},
	)
	raw.plantS("x9p95a-other", map[string]any{"id": "x9-foreign", "chunk_order_int": 7})

	got, err := env.svc.structureSourceOrder(context.Background(), env.tenant, kb,
		x9SourceRows("x9-own3", "x9-own0", "x9-nofield", "x9-absent", "x9-foreign"))
	want := map[string]int{"x9-own3": 3, "x9-own0": 0}
	if err != nil || len(got) != len(want) || got["x9-own3"] != 3 || got["x9-own0"] != 0 {
		t.Fatalf("structureSourceOrder = %v, %v; want exactly %v", got, err, want)
	}
	if _, ok := got["x9-own0"]; !ok {
		t.Error("the order 0 was dropped")
	}
}

// X9P95b: control, an upstream dataset (no profile row) keeps the filtered
// search over its own chunk store.
func TestRC650X9P95b_SourceOrderOfAnUpstreamDatasetIsUnchanged(t *testing.T) {
	env := rc644Setup(t)
	kb := env.dataset("x9p95b")
	x9Plant(env, kb,
		map[string]any{"id": "x9b-one", "chunk_order_int": 4},
		map[string]any{"id": "x9b-zero", "chunk_order_int": 0},
	)
	got, err := env.svc.structureSourceOrder(context.Background(), env.tenant, kb, x9SourceRows("x9b-one", "x9b-zero", "x9b-absent"))
	if err != nil || len(got) != 2 || got["x9b-one"] != 4 || got["x9b-zero"] != 0 {
		t.Fatalf("structureSourceOrder = %v, %v; want {x9b-one: 4, x9b-zero: 0}", got, err)
	}
}

// x9NavEmbedder embeds every text to one fixed 4-dimensional vector.
type x9NavEmbedder struct{}

func (x9NavEmbedder) Encode(_ context.Context, _ string, texts []string) ([][]float32, error) {
	out := make([][]float32, len(texts))
	for i := range texts {
		out[i] = []float32{1, 0.5, 0.25, 0.1}
	}
	return out, nil
}

// X9P96: the nav browse routes of a fork dataset read the compile collection:
// the planted tree (one root cluster, one document under it) is listed.
func TestRC650X9P96_ForkDatasetNavTreeIsBrowsable(t *testing.T) {
	env := rc644Setup(t)
	kb := env.dataset("x9p96")
	previous := nav.GetNavService()
	t.Cleanup(func() { nav.SetNavService(previous) })
	svc := nlp.NewNavService(x9NavEmbedder{})
	nav.SetNavService(svc)
	if err := svc.UpsertDoc(context.Background(), nav.UpsertDocInput{TenantID: env.tenant, KbID: kb, DocID: "x9p96-doc", Summary: "a planted document summary"}); err != nil {
		t.Fatalf("plant nav tree: %v", err)
	}
	x9Fork(env, kb)

	clusters, total, err := env.svc.ListNavClusters(context.Background(), env.tenant, kb, "")
	if err != nil || total < 1 || len(clusters) == 0 {
		t.Fatalf("ListNavClusters = %v, %d, %v; want the planted root cluster", clusters, total, err)
	}
	children, _, err := env.svc.ListNavChildren(context.Background(), env.tenant, kb, clusters[0].Name, "")
	if err != nil || len(children) == 0 {
		t.Fatalf("ListNavChildren(%q) = %v, %v; want the planted document", clusters[0].Name, children, err)
	}
}
