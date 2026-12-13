//go:build integration

package task

import (
	"context"
	"encoding/json"
	"net/http"
	"slices"
	"testing"

	enginetypes "ragflow/internal/engine/types"
	"ragflow/internal/entity"
	kc "ragflow/internal/ingestion/component/knowledge_compiler/common"
	"ragflow/internal/ingestion/knowledge_compile"
)

// RC-650 X5 on the lab's qdrant-go: CompileForkDocument over the router (the
// document's source rows, in the tenant collection) and the compile view (the
// dataset's own collection), on a fork-profile dataset that binds one template.
// The model, the template store and the vector size are fakes; the engine
// handles, the binding read, the component and the MAP store are the real ones.

const x5QdrantDoc = "x5-doc"

var x5QdrantSources = []map[string]any{
	{"id": "x5-s1", "doc_id": x5QdrantDoc, "chunk_order_int": 1, "content_with_weight": "The quick brown fox jumps over the lazy dog near the river bank."},
	{"id": "x5-s2", "doc_id": x5QdrantDoc, "chunk_order_int": 2, "content_with_weight": "A red fox and a lazy dog rest beside a calm river at dawn."},
}

type x5QdrantFix struct {
	env *x1bEnv
	kb  string
	in  ForkCompileInput
	rec ForkCompileRecord
}

// x5QdrantSetup creates the dataset (its compile collection holds the planted
// snapshot rows), binds a template of the given kind through the fork profile,
// plants the document's source rows in the tenant collection and wires the
// compiler's model and vector-size seams.
func x5QdrantSetup(t *testing.T, kb, kind string, chat kc.ChatInvoker, snapshot ...map[string]any) *x5QdrantFix {
	t.Helper()
	env := x1bSetup(t)
	env.dataset(kb)
	if len(snapshot) > 0 {
		// A fresh dataset's compile collection is created by the compile itself.
		env.plantC(kb, snapshot...)
	}
	if err := env.db.AutoMigrate(&entity.ForkDocumentConfig{}, &entity.CompilationTemplateGroup{}, &entity.CompilationTemplate{}, &entity.Document{}); err != nil {
		t.Fatal(err)
	}
	valid, group, tenant := "1", "x5-group", env.tenant
	create := func(row any) {
		t.Helper()
		if err := env.db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	create(&entity.ForkDatasetProfile{KbID: kb, Profile: entity.ForkProfileV1,
		ParserConfig: entity.JSONMap{"compilation_template_group_id": group, "llm_id": "m1"}})
	create(&entity.CompilationTemplateGroup{ID: group, TenantID: tenant, Name: group, Scope: "tenant", Status: &valid})
	create(&entity.CompilationTemplate{ID: "x5-template", TenantID: &tenant, GroupID: &group, Name: kind, Kind: kind,
		Config: entity.JSONMap{}, Status: &valid})
	doc := entity.Document{ID: x5QdrantDoc, KbID: kb, Status: &valid, ParserConfig: entity.JSONMap{}}
	create(&doc)
	var sources []map[string]any
	for _, row := range x5QdrantSources {
		sources = append(sources, map[string]any{"id": row["id"], "doc_id": row["doc_id"], "chunk_order_int": row["chunk_order_int"],
			"content_with_weight": row["content_with_weight"]})
	}
	env.plantS(kb, sources...)

	const dim = 2
	kc.SetDepsResolver(func(_ context.Context, tenantID, _, _ string) (kc.Deps, error) {
		store := knowledge_compile.NewWikiMapVersionStoreWithVectorSizeResolver(env.db, env.view, func(context.Context) (int, error) { return dim, nil })
		return kc.Deps{Chat: chat, Embed: x5Embed{dim: dim}, WikiMapVersions: store.(kc.WikiMapVersionStore), TenantID: tenantID,
			ModelContextLen: kc.DefaultLLMContextLength}, nil
	})
	previousSize := forkCompileVectorSize
	forkCompileVectorSize = func(string, string) func(context.Context) (int, error) {
		return func(context.Context) (int, error) { return dim, nil }
	}
	t.Cleanup(func() {
		forkCompileVectorSize = previousSize
		kc.SetDepsResolver(newKnowledgeCompilerDepsResolver())
	})
	return &x5QdrantFix{env: env, kb: kb, in: ForkCompileInput{DB: env.db, Source: env.router, Compile: env.view,
		Tenant: &entity.Tenant{ID: env.tenant}, KB: &entity.Knowledgebase{ID: kb}, Doc: &doc}}
}

// rows scrolls every payload of the dataset's compile collection by raw HTTP.
func (f *x5QdrantFix) rows() []map[string]any {
	f.env.t.Helper()
	code, body := f.env.raw(http.MethodPost, "/collections/"+f.env.compile(f.kb)+"/points/scroll",
		map[string]any{"limit": 1000, "with_payload": true, "with_vector": false})
	if code/100 != 2 {
		f.env.t.Fatalf("scroll %s = %d %s", f.env.compile(f.kb), code, body)
	}
	var out struct {
		Result struct {
			Points []struct {
				Payload map[string]any `json:"payload"`
			} `json:"points"`
		} `json:"result"`
	}
	if err := json.Unmarshal(body, &out); err != nil {
		f.env.t.Fatal(err)
	}
	rows := make([]map[string]any, 0, len(out.Result.Points))
	for _, p := range out.Result.Points {
		rows = append(rows, p.Payload)
	}
	return rows
}

func (f *x5QdrantFix) run(t *testing.T) ForkCompileResult {
	t.Helper()
	res, err := CompileForkDocument(t.Context(), f.in, &f.rec)
	if err != nil || res.CompileErr != nil {
		t.Fatalf("compile: err %v, CompileErr %v", err, res.CompileErr)
	}
	return res
}

func x5RowID(row map[string]any) string { s, _ := row["id"].(string); return s }

// assertCompileCollection checks what the table's P5.2 and P5.3 name: every row
// is a compiled row (a compile kwd, never a source row) and no row is a
// navigation row.
func (f *x5QdrantFix) assertCompileCollection(t *testing.T) {
	t.Helper()
	for _, row := range f.rows() {
		id := x5RowID(row)
		if id == "x5-s1" || id == "x5-s2" {
			t.Errorf("source row %s is in the compile collection", id)
		}
		if asCompiledKwd(row) == "" {
			t.Errorf("row %s has no compile kwd: %v", id, row)
		}
		if enginetypes.IsNavigationRow(row) {
			t.Errorf("navigation row %s written by the compile", id)
		}
	}
}

// P52: a bound wiki template writes hidden wiki rows and the doc's MAP active
// row to the compile collection, never a source row; snapshot rows this attempt
// does not rewrite are listed as stale and stay.
func TestRC650X5P52_BoundWikiTemplate(t *testing.T) {
	snapshot := func(id string) map[string]any {
		return map[string]any{"id": id, "doc_id": x5QdrantDoc, "type_kwd": "wiki_page", "compile_kwd": "wiki", "available_int": 0,
			"slug_kwd": "entity/" + id, "content_with_weight": "an earlier generation"}
	}
	f := x5QdrantSetup(t, "x5p52", "wiki", x5Chat{}, snapshot("x5-old-1"), snapshot("x5-old-2"))
	res := f.run(t)
	if !slices.Equal(res.Variants, []string{"wiki"}) {
		t.Fatalf("variants %v; want wiki", res.Variants)
	}
	f.assertCompileCollection(t)

	var pages, maps int
	for _, row := range f.rows() {
		switch row["type_kwd"] {
		case "wiki_page", "wiki_section":
			if row["available_int"] != float64(0) {
				t.Errorf("wiki row %s is visible: available_int %v", x5RowID(row), row["available_int"])
			}
			if doc, _ := row["doc_id"].(string); doc == x5QdrantDoc && !slices.Contains([]string{"x5-old-1", "x5-old-2"}, x5RowID(row)) {
				pages++
			}
		case "wiki_map_active":
			maps++
		}
	}
	if pages == 0 || maps != 1 {
		t.Fatalf("compiled wiki rows %d, MAP active rows %d; want rows and one MAP row for the document", pages, maps)
	}
	// The order is the engine's search order, which is not part of the contract.
	if want := []string{"x5-old-1", "x5-old-2"}; !slices.Equal(slices.Sorted(slices.Values(f.rec.StaleIDs)), want) {
		t.Fatalf("StaleIDs %v; want the snapshot rows this attempt did not rewrite %v", f.rec.StaleIDs, want)
	}
	for _, id := range f.rec.StaleIDs {
		if f.env.payload(f.env.compile(f.kb), id) == nil {
			t.Errorf("stale row %s was deleted by the compile; it must stay until the task is DONE", id)
		}
		if slices.Contains(f.rec.NewIDs, id) {
			t.Errorf("snapshot row %s is in NewIDs", id)
		}
	}
	if len(f.rec.NewIDs) < pages+1 {
		t.Errorf("NewIDs %v; want every compiled row and the MAP key", f.rec.NewIDs)
	}
}

// P53: a bound non-wiki template writes visible rows, names its variant, needs
// no active state and writes no navigation row.
func TestRC650X5P53_BoundTreeTemplate(t *testing.T) {
	for _, tc := range []struct {
		kind string
		chat kc.ChatInvoker
	}{{"tree", x5Chat{}}, {"structure", x5StructureChat{}}} {
		t.Run(tc.kind, func(t *testing.T) { x5NonWikiTemplate(t, tc.kind, tc.chat) })
	}
}

func x5NonWikiTemplate(t *testing.T, kind string, chat kc.ChatInvoker) {
	f := x5QdrantSetup(t, "x5p53"+kind, kind, chat)
	res := f.run(t)
	if !slices.Equal(res.Variants, []string{kind}) {
		t.Fatalf("variants %v; want %s", res.Variants, kind)
	}
	f.assertCompileCollection(t)
	rows := f.rows()
	if len(rows) == 0 {
		t.Fatal("no compiled row in the compile collection")
	}
	for _, row := range rows {
		if row["available_int"] != float64(1) {
			t.Errorf("%s row %s available_int %v; want visible (1)", kind, x5RowID(row), row["available_int"])
		}
		if row["type_kwd"] == "wiki_map_active" {
			t.Errorf("MAP active row %s for a template with no state", x5RowID(row))
		}
	}
	if len(f.rec.StaleIDs) != 0 {
		t.Errorf("StaleIDs %v on a fresh dataset", f.rec.StaleIDs)
	}
}
