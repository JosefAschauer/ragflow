package task

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"os"
	"reflect"
	"slices"
	"strings"
	"sync"
	"sync/atomic"
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/engine"
	enginetypes "ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/ingestion"
	kc "ragflow/internal/ingestion/component/knowledge_compiler/common"
	"ragflow/internal/tokenizer"
)

// RC-650 X5: the post-run compile of a bound fork document.

// x5RowEngine answers Search with fixed rows and records every DeleteChunks
// condition; every other DocEngine method panics on the nil embedded interface.
type x5RowEngine struct {
	engine.DocEngine
	rows    []map[string]any
	deletes []map[string]any
}

func (e *x5RowEngine) Search(_ context.Context, req *enginetypes.SearchRequest) (*enginetypes.SearchResult, error) {
	end := min(req.Offset+req.Limit, len(e.rows))
	return &enginetypes.SearchResult{Chunks: e.rows[min(req.Offset, end):end], Total: int64(len(e.rows))}, nil
}

func (e *x5RowEngine) DeleteChunks(_ context.Context, condition map[string]any, _, _ string) (int64, error) {
	e.deletes = append(e.deletes, condition)
	return 0, nil
}

func x5Compiled(id string) map[string]any {
	return map[string]any{"id": id, "compile_kwd": "wiki", "type_kwd": "wiki_page"}
}

// TestRC650X5P514_StaleSetAndReconcile pins K6: the free staleCompiledIDs is the
// reconcile's former stale set, and the pipeline reconcile still deletes it.
func TestRC650X5P514_StaleSetAndReconcile(t *testing.T) {
	cases := []struct {
		name   string
		old    []string
		chunks []map[string]any
		want   []string
	}{
		{"all kept", []string{"a", "b"}, []map[string]any{x5Compiled("a"), x5Compiled("b")}, []string{}},
		{"some stale, old order kept", []string{"c", "a", "b"}, []map[string]any{x5Compiled("b")}, []string{"c", "a"}},
		{"none old", nil, []map[string]any{x5Compiled("a")}, []string{}},
		{"every old stale", []string{"a", "b"}, nil, []string{"a", "b"}},
		{"a source row with the same id does not keep it", []string{"a"}, []map[string]any{{"id": "a"}}, []string{"a"}},
		{"padded ids compare trimmed", []string{"a"}, []map[string]any{x5Compiled(" a ")}, []string{}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if got := staleCompiledIDs(tc.old, tc.chunks); !reflect.DeepEqual(got, tc.want) {
				t.Fatalf("stale = %v, want %v", got, tc.want)
			}
		})
	}

	t.Run("the pipeline reconcile deletes the same set by id and kb", func(t *testing.T) {
		eng := &x5RowEngine{}
		name := "doc"
		exec := &PipelineExecutor{
			taskCtx: &TaskContext{Tenant: entity.Tenant{ID: "t1"}, Doc: entity.Document{ID: "d1", KbID: "kb1", Name: &name}},
			deps:    &ingestion.Deps{Engine: eng},
		}
		old := []string{"c", "a", "b"}
		chunks := []map[string]any{x5Compiled("b")}
		if err := exec.reconcileDocumentCompiledProducts(t.Context(), old, chunks); err != nil {
			t.Fatal(err)
		}
		want := []map[string]any{{"id": staleCompiledIDs(old, chunks), "kb_id": "kb1"}}
		if !reflect.DeepEqual(eng.deletes, want) || !reflect.DeepEqual(staleCompiledIDs(old, chunks), []string{"c", "a"}) {
			t.Fatalf("deletes = %v, want %v", eng.deletes, want)
		}
	})

	t.Run("the reconcile still appends tombstones for what it deletes", func(t *testing.T) {
		// The community tree's chunkversion.AppendTombstones records nothing, so the
		// call itself is what the pin can see.
		body, err := os.ReadFile("pipeline_executor.go")
		if err != nil {
			t.Fatal(err)
		}
		src := string(body)
		start := strings.Index(src, "func (s *PipelineExecutor) reconcileDocumentCompiledProducts(")
		end := strings.Index(src[start:], "\n}\n")
		fn := src[start : start+end]
		if !strings.Contains(fn, "staleCompiledIDs(oldIDs, chunks)") || !strings.Contains(fn, "chunkversion.AppendTombstones(ctx, s.deps.DB, s.taskCtx.Doc.KbID, s.taskCtx.Doc.ID, version, staleIDs[start:end]") {
			t.Fatalf("the reconcile no longer takes its set from staleCompiledIDs or no longer tombstones it:\n%s", fn)
		}
	})

	t.Run("loadCompiledState lists compile rows and skips navigation rows", func(t *testing.T) {
		eng := &x5RowEngine{rows: []map[string]any{
			x5Compiled("a"),
			{"id": "src"},
			{"id": "nav", "compile_kwd": "dataset_nav"},
			{"id": "t", "compile_kwd": "structure", "compilation_template_kind_kwd": "structure"},
		}}
		ids, variants, _, err := loadCompiledState(t.Context(), eng, "t1", "kb1", "d1")
		if err != nil {
			t.Fatal(err)
		}
		if !reflect.DeepEqual(ids, []string{"a", "t"}) || !reflect.DeepEqual(variants, []string{"structure", "wiki"}) {
			t.Fatalf("ids %v variants %v", ids, variants)
		}
	})
}

// ---- the fork compile fixture ------------------------------------------------

const x5Tenant, x5KB, x5Doc = "t1", "kb1", "d1"

// x5DBs numbers the databases of one test binary: a shared-cache memory database
// lives as long as its name, and a test builds more than one.
var x5DBs atomic.Int64

// x5Engine is the engine of one handle. Search tells the three reads apart by
// their filter (the document's source rows, the compiled-state snapshot, a MAP
// active-state get) and InsertChunks tells a MAP put from a compiled insert;
// every operation runs through call, which records it, lets a test hook run
// (to cancel a context at a step) and returns the error armed for it. Any
// other DocEngine method panics on the nil embedded interface.
type x5Engine struct {
	engine.DocEngine
	mu        sync.Mutex
	ops       []string
	source    []map[string]any
	snapshot  []map[string]any
	maps      map[string]string
	inserted  []map[string]any
	attempted []string
	deletes   []map[string]any
	deleteIdx []string
	deleteDS  []string
	failOn    map[string]error
	partial   bool
	drift     bool
	hook      func(op string)
	created   []string
	sizes     []int
}

func (e *x5Engine) call(op string) error {
	e.mu.Lock()
	e.ops = append(e.ops, op)
	hook, err := e.hook, e.failOn[op]
	e.mu.Unlock()
	if hook != nil {
		hook(op)
	}
	return err
}

func (e *x5Engine) opCount(op string) int {
	e.mu.Lock()
	defer e.mu.Unlock()
	n := 0
	for _, o := range e.ops {
		if o == op {
			n++
		}
	}
	return n
}

func (e *x5Engine) GetType() string { return "elasticsearch" }

func (e *x5Engine) Search(_ context.Context, req *enginetypes.SearchRequest) (*enginetypes.SearchResult, error) {
	// The store's active-state read: X5 no longer issues it, but a fixture
	// that answers it truthfully keeps the RC-737 pins red on a pre-put read.
	if req.Filter["type_kwd"] == "wiki_map_active" {
		if err := e.call("map-get"); err != nil {
			return nil, err
		}
		e.mu.Lock()
		defer e.mu.Unlock()
		for _, id := range req.Filter["id"].([]string) {
			if payload, ok := e.maps[id]; ok {
				return &enginetypes.SearchResult{Total: 1, Chunks: []map[string]any{{"id": id, "content_with_weight": payload}}}, nil
			}
		}
		return &enginetypes.SearchResult{}, nil
	}
	rows, op := e.source, "source"
	if _, snapshot := req.Filter["doc_id"].([]string); snapshot {
		rows, op = e.snapshot, "snapshot"
	}
	if err := e.call(op); err != nil {
		return nil, err
	}
	end := min(req.Offset+req.Limit, len(rows))
	chunks := make([]map[string]any, 0)
	for i := min(req.Offset, end); i < end; i++ {
		row := map[string]any{}
		for k, v := range rows[i] {
			row[k] = v
		}
		chunks = append(chunks, row)
	}
	total := int64(len(rows))
	if e.drift && req.Offset > 0 {
		total++
	}
	return &enginetypes.SearchResult{Chunks: chunks, Total: total}, nil
}

func (e *x5Engine) CreateChunkStore(_ context.Context, baseName, datasetID string, vectorSize int, _, _ string) error {
	if err := e.call("create"); err != nil {
		return err
	}
	e.mu.Lock()
	defer e.mu.Unlock()
	e.created = append(e.created, baseName+"/"+datasetID)
	e.sizes = append(e.sizes, vectorSize)
	return nil
}

func (e *x5Engine) InsertChunks(_ context.Context, rows []map[string]any, _, _, _ string) ([]string, error) {
	if len(rows) == 1 && rows[0]["type_kwd"] == "wiki_map_active" {
		if err := e.call("map-put"); err != nil {
			return nil, err
		}
		e.mu.Lock()
		defer e.mu.Unlock()
		if e.maps == nil {
			e.maps = map[string]string{}
		}
		e.maps[rows[0]["id"].(string)] = rows[0]["content_with_weight"].(string)
		return nil, nil
	}
	e.mu.Lock()
	for _, row := range rows {
		e.attempted = append(e.attempted, fmt.Sprint(row["id"]))
	}
	e.mu.Unlock()
	if err := e.call("insert"); err != nil {
		if e.partial && len(rows) > 0 {
			e.mu.Lock()
			e.inserted = append(e.inserted, rows[0])
			e.mu.Unlock()
		}
		return nil, err
	}
	e.mu.Lock()
	defer e.mu.Unlock()
	e.inserted = append(e.inserted, rows...)
	return nil, nil
}

func (e *x5Engine) DeleteChunks(_ context.Context, condition map[string]any, indexName, datasetID string) (int64, error) {
	e.mu.Lock()
	e.deletes = append(e.deletes, condition)
	e.deleteIdx = append(e.deleteIdx, indexName)
	e.deleteDS = append(e.deleteDS, datasetID)
	e.mu.Unlock()
	return 0, e.call("delete")
}

func (e *x5Engine) insertedIDs() []string {
	e.mu.Lock()
	defer e.mu.Unlock()
	ids := make([]string, 0, len(e.inserted))
	for _, row := range e.inserted {
		ids = append(ids, fmt.Sprint(row["id"]))
	}
	return ids
}

// x5Versions is the compiler's MAP version cache. Its active-state read is the
// compile engine's MAP rows, which is what the compile's own put writes.
type x5Versions struct {
	mu       sync.Mutex
	eng      *x5Engine
	versions map[string][]byte
}

func (v *x5Versions) GetWikiMapVersions(_ context.Context, _, _ string, keys []string) (map[string][]byte, error) {
	v.mu.Lock()
	defer v.mu.Unlock()
	out := map[string][]byte{}
	for _, key := range keys {
		if payload, ok := v.versions[key]; ok {
			out[key] = payload
		}
	}
	return out, nil
}

func (v *x5Versions) PutWikiMapVersions(_ context.Context, versions []kc.WikiMapVersion) error {
	v.mu.Lock()
	defer v.mu.Unlock()
	if v.versions == nil {
		v.versions = map[string][]byte{}
	}
	for _, version := range versions {
		v.versions[version.Key] = version.Payload
	}
	return nil
}

func (v *x5Versions) GetWikiMapActiveState(_ context.Context, _, _, key string) ([]byte, error) {
	v.eng.mu.Lock()
	defer v.eng.mu.Unlock()
	if payload, ok := v.eng.maps[key]; ok {
		return []byte(payload), nil
	}
	return nil, nil
}

func (v *x5Versions) PutWikiMapActiveState(context.Context, kc.WikiMapActiveState) error { return nil }

// x5Chat answers every call: prose (the text, or an echo of the prompt) and, in
// JSON mode, an empty object, as the component package's own prose fake does.
type x5Chat struct {
	text string
	err  error
}

func (c x5Chat) Chat(_ context.Context, req kc.ChatRequest) (*kc.ChatResponse, error) {
	if c.err != nil {
		return nil, c.err
	}
	if req.JSONMode {
		return &kc.ChatResponse{Content: `{"ok":true}`}, nil
	}
	if c.text != "" {
		return &kc.ChatResponse{Content: c.text}, nil
	}
	words := strings.Fields(req.UserPrompt)
	return &kc.ChatResponse{Content: "Summary of: " + strings.Join(words[:min(24, len(words))], " ")}, nil
}

type x5Embed struct{ dim int }

func (m x5Embed) Dimensions() int { return m.dim }
func (m x5Embed) Encode(_ context.Context, texts []string) ([][]float32, error) {
	out := make([][]float32, len(texts))
	for i, text := range texts {
		v := make([]float32, m.dim)
		for j := range v {
			v[j] = float32((len(text)+i+j)%7+1) / 8
		}
		out[i] = v
	}
	return out, nil
}

type x5Tpl struct{ id, kind, status string }

type x5Fix struct {
	t         *testing.T
	db        *gorm.DB
	source    *x5Engine
	compile   *x5Engine
	versions  *x5Versions
	in        ForkCompileInput
	rec       ForkCompileRecord
	chat      kc.ChatInvoker
	sizeErr   error
	depsErr   error
	templates []string
	llms      []string
}

var x5SourceRows = []map[string]any{
	{"id": "s1", "doc_id": x5Doc, "available_int": 1, "chunk_order_int": 1, "content_with_weight": "The quick brown fox jumps over the lazy dog near the river bank."},
	{"id": "s2", "doc_id": x5Doc, "available_int": 1, "chunk_order_int": 2, "content_with_weight": "A red fox and a lazy dog rest beside a calm river at dawn."},
	{"id": "s3", "doc_id": x5Doc, "available_int": 1, "chunk_order_int": 3, "content_with_weight": "Rivers flow through valleys carrying water from the mountains."},
}

// x5Setup builds a database with a fork profile binding group g1 (llm_id m1) whose
// templates are tpls, a source engine holding three document rows, an empty compile
// engine, and the compiler's model, template and vector-size seams on fakes.
func x5Setup(t *testing.T, tpls ...x5Tpl) *x5Fix {
	t.Helper()
	forkmodetest.On(t)
	db, err := gorm.Open(sqlite.Open(fmt.Sprintf("file:x5-%d-%s?mode=memory&cache=shared", x5DBs.Add(1), url.QueryEscape(t.Name()))), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = sqlDB.Close() })
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}, &entity.ForkDocumentConfig{}, &entity.CompilationTemplateGroup{},
		&entity.CompilationTemplate{}, &entity.Document{}); err != nil {
		t.Fatal(err)
	}
	valid, tenant, group := "1", x5Tenant, "g1"
	one := "1"
	mustCreate := func(row any) {
		t.Helper()
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	mustCreate(&entity.ForkDatasetProfile{KbID: x5KB, Profile: entity.ForkProfileV1,
		ParserConfig: entity.JSONMap{"compilation_template_group_id": "g1", "llm_id": "m1"}})
	mustCreate(&entity.CompilationTemplateGroup{ID: group, TenantID: tenant, Name: group, Scope: "tenant", Status: &valid})
	for i, tpl := range tpls {
		status := tpl.status
		if status == "" {
			status = valid
		}
		row := &entity.CompilationTemplate{ID: tpl.id, TenantID: &tenant, GroupID: &group, Name: tpl.id, Kind: tpl.kind,
			Config: entity.JSONMap{}, Status: &status}
		createTime := int64(100 + i)
		row.CreateTime = &createTime
		mustCreate(row)
	}
	doc := entity.Document{ID: x5Doc, KbID: x5KB, Status: &one, ParserConfig: entity.JSONMap{}}
	mustCreate(&doc)

	f := &x5Fix{t: t, db: db, source: &x5Engine{source: x5SourceRows}, compile: &x5Engine{}, chat: x5Chat{}}
	f.versions = &x5Versions{eng: f.compile}
	f.in = ForkCompileInput{DB: db, Source: f.source, Compile: f.compile, Tenant: &entity.Tenant{ID: x5Tenant},
		KB: &entity.Knowledgebase{ID: x5KB}, Doc: &doc}

	kc.SetDepsResolver(func(_ context.Context, tenantID, llmID, _ string) (kc.Deps, error) {
		f.llms = append(f.llms, llmID)
		if f.depsErr != nil {
			return kc.Deps{}, f.depsErr
		}
		return kc.Deps{Chat: f.chat, Embed: x5Embed{dim: 8}, WikiMapVersions: f.versions, TenantID: tenantID,
			ModelContextLen: kc.DefaultLLMContextLength}, nil
	})
	realTemplates := newKnowledgeCompilerTemplateResolver()
	kc.SetTemplateResolver(func(ctx context.Context, db *gorm.DB, tenantID, templateID string) (kc.TemplateInfo, error) {
		f.templates = append(f.templates, templateID)
		return realTemplates(ctx, db, tenantID, templateID)
	})
	previousSize := forkCompileVectorSize
	forkCompileVectorSize = func(string, string) func(context.Context) (int, error) {
		return func(context.Context) (int, error) {
			if f.sizeErr != nil {
				return 0, f.sizeErr
			}
			return 8, nil
		}
	}
	t.Cleanup(func() {
		forkCompileVectorSize = previousSize
		kc.SetDepsResolver(newKnowledgeCompilerDepsResolver())
		kc.SetTemplateResolver(newKnowledgeCompilerTemplateResolver())
	})
	return f
}

func (f *x5Fix) run(ctx context.Context) (ForkCompileResult, error) {
	f.t.Helper()
	return CompileForkDocument(ctx, f.in, &f.rec)
}

func (f *x5Fix) mustRun() ForkCompileResult {
	f.t.Helper()
	res, err := f.run(f.t.Context())
	if err != nil || res.CompileErr != nil {
		f.t.Fatalf("compile: err %v, CompileErr %v", err, res.CompileErr)
	}
	return res
}

// noDeletes is the table's P5.14 second half: the fork path issues no delete
// of its own before DONE, on either handle.
func (f *x5Fix) noDeletes() {
	f.t.Helper()
	if len(f.source.deletes) != 0 || len(f.compile.deletes) != 0 {
		f.t.Errorf("DeleteChunks issued: source %v, compile %v", f.source.deletes, f.compile.deletes)
	}
}

// x5StructureChat answers the structure variant's three call shapes with one
// entity pair and one relation, citing the first source row.
type x5StructureChat struct{}

func (x5StructureChat) Chat(_ context.Context, req kc.ChatRequest) (*kc.ChatResponse, error) {
	items := func(rows ...map[string]any) *kc.ChatResponse {
		for _, row := range rows {
			row["source_chunk_ids"] = []string{"s1"}
		}
		body, _ := json.Marshal(map[string]any{"items": rows})
		return &kc.ChatResponse{Content: string(body)}
	}
	switch {
	case strings.HasPrefix(req.UserPrompt, "Pair "):
		return &kc.ChatResponse{Content: `{"pairs":[]}`}, nil
	case strings.HasPrefix(req.UserPrompt, "Item A (existing):"):
		return &kc.ChatResponse{Content: `{"duplicated":false,"merged":null}`}, nil
	case strings.Contains(req.SystemPrompt, "## Known Entities:"):
		return items(map[string]any{"type": "linked", "source": "Fox", "target": "Dog", "description": "the fox passes the dog"}), nil
	default:
		return items(map[string]any{"type": "animal", "name": "Fox", "description": "a quick fox"},
			map[string]any{"type": "animal", "name": "Dog", "description": "a lazy dog"}), nil
	}
}

func x5Contains(ids []string, id string) bool { return slices.Contains(ids, id) }

// ---- P51 ---------------------------------------------------------------------

// TestRC650X5P51_NotBound pins K1: a document that binds no template compiles
// nothing and reaches neither engine handle.
func TestRC650X5P51_NotBound(t *testing.T) {
	cases := []struct {
		name  string
		setup func(t *testing.T) *x5Fix
	}{
		{"no fork profile", func(t *testing.T) *x5Fix {
			f := x5Setup(t, x5Tpl{id: "tpl-wiki", kind: "wiki"})
			f.in.KB = &entity.Knowledgebase{ID: "kb-plain"}
			return f
		}},
		{"fork mode off", func(t *testing.T) *x5Fix {
			f := x5Setup(t, x5Tpl{id: "tpl-wiki", kind: "wiki"})
			forkmodetest.Off(t)
			return f
		}},
		{"bound, every template of the group invalid", func(t *testing.T) *x5Fix {
			return x5Setup(t, x5Tpl{id: "tpl-wiki", kind: "wiki", status: "0"}, x5Tpl{id: "tpl-tree", kind: "tree", status: "0"})
		}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			f := tc.setup(t)
			res, err := f.run(t.Context())
			if err != nil || res.CompileErr != nil || len(res.Variants) != 0 || len(res.TaskTypes) != 0 {
				t.Fatalf("result %+v, err %v; want the zero result", res, err)
			}
			if len(f.source.ops) != 0 || len(f.compile.ops) != 0 {
				t.Fatalf("engine calls: source %v, compile %v; want none", f.source.ops, f.compile.ops)
			}
			if len(f.rec.NewIDs) != 0 || len(f.rec.StaleIDs) != 0 {
				t.Fatalf("record %+v; want empty", f.rec)
			}
		})
	}
}

// ---- P54 ---------------------------------------------------------------------

func TestRC650X5P54_CompileRun(t *testing.T) {
	wiki := x5Tpl{id: "tpl-wiki", kind: "wiki"}
	tree := x5Tpl{id: "tpl-tree", kind: "tree"}

	t.Run("a wiki template writes compiled rows only, hidden, with the binding's params", func(t *testing.T) {
		f := x5Setup(t, wiki)
		res := f.mustRun()
		if !reflect.DeepEqual(res.Variants, []string{"wiki"}) || len(res.TaskTypes) == 0 {
			t.Fatalf("variants %v, task types %v", res.Variants, res.TaskTypes)
		}
		if len(f.compile.inserted) == 0 {
			t.Fatal("no compiled row inserted")
		}
		hasPage := false
		for _, row := range f.compile.inserted {
			if asCompiledKwd(row) == "" {
				t.Errorf("row %v has no compile kwd (K2: the source rows must not be written)", row["id"])
			}
			if strings.HasPrefix(fmt.Sprint(row["id"]), "s") && len(fmt.Sprint(row["id"])) == 2 {
				t.Errorf("source row %v written", row["id"])
			}
			if row["type_kwd"] == "wiki_page" {
				hasPage = true
			}
			if row["available_int"] != 0 {
				t.Errorf("wiki row %v visible: available_int %v", row["id"], row["available_int"])
			}
		}
		if !hasPage {
			t.Error("no wiki page row")
		}
		if !reflect.DeepEqual(f.templates, []string{"tpl-wiki"}) {
			t.Errorf("templates resolved %v; want the group's template", f.templates)
		}
		if len(f.llms) == 0 || f.llms[0] != "m1" {
			t.Errorf("llm ids %v; want the binding's m1", f.llms)
		}
		if !reflect.DeepEqual(f.compile.created, []string{"ragflow_t1/kb1"}) || !reflect.DeepEqual(f.compile.sizes, []int{8}) {
			t.Errorf("store creates %v sizes %v", f.compile.created, f.compile.sizes)
		}
		if f.source.opCount("create")+f.source.opCount("insert")+f.source.opCount("map-put") != 0 {
			t.Errorf("the source handle was written: %v", f.source.ops)
		}
		if len(f.compile.maps) != 1 {
			t.Fatalf("MAP rows %v; want one", f.compile.maps)
		}
		for key := range f.compile.maps {
			if !x5Contains(f.rec.NewIDs, key) {
				t.Errorf("new MAP key %s is not in NewIDs %v", key, f.rec.NewIDs)
			}
		}
		for _, id := range f.compile.insertedIDs() {
			if !x5Contains(f.rec.NewIDs, id) {
				t.Errorf("inserted id %s is not in NewIDs", id)
			}
		}
		if f.rec.TenantID != x5Tenant || f.rec.KbID != x5KB || len(f.rec.StaleIDs) != 0 {
			t.Errorf("record %+v", f.rec)
		}
		f.noDeletes()
	})

	t.Run("a tree template returns no state and no error", func(t *testing.T) {
		f := x5Setup(t, tree)
		res := f.mustRun()
		if !reflect.DeepEqual(res.Variants, []string{"tree"}) || len(f.compile.inserted) == 0 {
			t.Fatalf("variants %v, inserted %d", res.Variants, len(f.compile.inserted))
		}
		if f.compile.opCount("map-put") != 0 {
			t.Errorf("MAP ops %v for a template with no state", f.compile.ops)
		}
		for _, row := range f.compile.inserted {
			if asCompiledKwd(row) == "" || enginetypes.IsNavigationRow(row) {
				t.Errorf("row %v is not a compiled row", row["id"])
			}
		}
	})

	t.Run("a structure template returns no state and no error; its rows are visible compiled rows", func(t *testing.T) {
		f := x5Setup(t, x5Tpl{id: "tpl-structure", kind: "structure"})
		f.chat = x5StructureChat{}
		res := f.mustRun()
		if !reflect.DeepEqual(res.Variants, []string{"structure"}) || len(f.compile.inserted) == 0 {
			t.Fatalf("variants %v, inserted %d", res.Variants, len(f.compile.inserted))
		}
		if f.compile.opCount("map-put") != 0 {
			t.Errorf("MAP ops %v for a template with no state", f.compile.ops)
		}
		for _, row := range f.compile.inserted {
			if asCompiledKwd(row) == "" || enginetypes.IsNavigationRow(row) || row["available_int"] == 0 {
				t.Errorf("row %v is not a visible compiled row", row)
			}
			// The persisted kind is the canonical one: structure is stored as graph.
			if got := asCompiledKwd(row); got != "graph" {
				t.Errorf("row %v: compile_kwd %q; want the canonical graph", row["id"], got)
			}
		}
	})

	t.Run("empty sources compile nothing", func(t *testing.T) {
		f := x5Setup(t, wiki)
		f.source.source = nil
		res := f.mustRun()
		if len(res.Variants) != 0 || len(f.compile.ops) != 0 {
			t.Fatalf("variants %v, compile ops %v", res.Variants, f.compile.ops)
		}
	})

	t.Run("a rerun is a full compile, not an incremental one", func(t *testing.T) {
		f := x5Setup(t, wiki)
		f.mustRun()
		first := slices.Clone(f.compile.insertedIDs())
		f.compile.inserted = nil
		f.rec = ForkCompileRecord{}
		f.mustRun()
		if second := f.compile.insertedIDs(); !reflect.DeepEqual(second, first) || len(first) == 0 {
			t.Fatalf("rerun wrote %v, first run %v; want every page again", second, first)
		}
	})

	// RC-737: an overwritten MAP state is recorded like a new one, so a failed
	// attempt's discard deletes it instead of leaving its plan as the next base.
	t.Run("a new and an existing MAP key are both recorded", func(t *testing.T) {
		f := x5Setup(t, wiki)
		f.mustRun()
		var key string
		for k := range f.compile.maps {
			key = k
		}
		if !x5Contains(f.rec.NewIDs, key) {
			t.Fatalf("first run: key %s not in NewIDs %v", key, f.rec.NewIDs)
		}
		f.rec = ForkCompileRecord{}
		f.mustRun()
		if !x5Contains(f.rec.NewIDs, key) {
			t.Errorf("second run: existing key %s not in NewIDs %v", key, f.rec.NewIDs)
		}
	})

	t.Run("an existing MAP key is recorded before a put that fails", func(t *testing.T) {
		f := x5Setup(t, wiki)
		f.mustRun()
		var key string
		for k := range f.compile.maps {
			key = k
		}
		f.rec = ForkCompileRecord{}
		f.compile.failOn = map[string]error{"map-put": errors.New("put down")}
		res, err := f.run(t.Context())
		if err != nil || res.CompileErr == nil {
			t.Fatalf("err %v, CompileErr %v; want a swallowed compile failure", err, res.CompileErr)
		}
		if !x5Contains(f.rec.NewIDs, key) {
			t.Errorf("existing key %s not in NewIDs %v after a failed put", key, f.rec.NewIDs)
		}
	})

	t.Run("StaleIDs is the snapshot minus what the attempt rewrote, set at the end", func(t *testing.T) {
		probe := x5Setup(t, wiki)
		probe.mustRun()
		rewritten := probe.compile.insertedIDs()[0]

		f := x5Setup(t, wiki)
		f.compile.snapshot = []map[string]any{x5Compiled("old-1"), x5Compiled(rewritten), x5Compiled("old-2")}
		f.mustRun()
		if want := []string{"old-1", "old-2"}; !reflect.DeepEqual(f.rec.StaleIDs, want) {
			t.Fatalf("StaleIDs %v, want %v", f.rec.StaleIDs, want)
		}
		if x5Contains(f.rec.NewIDs, rewritten) || x5Contains(f.rec.NewIDs, "old-1") {
			t.Errorf("snapshot ids in NewIDs %v", f.rec.NewIDs)
		}
		f.noDeletes()
	})

	// F1: a step failure the run survives. The record holds what the attempt
	// had attempted by then; StaleIDs is never set on a failure (D13).
	f1 := []struct {
		name  string
		tpl   x5Tpl
		arm   func(f *x5Fix)
		newOK func(f *x5Fix) bool
	}{
		{"binding read", wiki, func(f *x5Fix) { _ = f.db.Migrator().DropTable(&entity.ForkDocumentConfig{}) }, func(f *x5Fix) bool { return len(f.rec.NewIDs) == 0 }},
		{"source read", wiki, func(f *x5Fix) { f.source.failOn = map[string]error{"source": errors.New("source down")} }, func(f *x5Fix) bool { return len(f.rec.NewIDs) == 0 }},
		{"source rows changed", wiki, func(f *x5Fix) { f.source.drift = true; forkSourcePageSizeFor(f.t, 1) }, func(f *x5Fix) bool { return len(f.rec.NewIDs) == 0 }},
		{"vector size", wiki, func(f *x5Fix) { f.sizeErr = errors.New("no embedder") }, func(f *x5Fix) bool { return len(f.rec.NewIDs) == 0 }},
		{"store create", wiki, func(f *x5Fix) { f.compile.failOn = map[string]error{"create": errors.New("create down")} }, func(f *x5Fix) bool { return len(f.rec.NewIDs) == 0 }},
		{"snapshot", wiki, func(f *x5Fix) { f.compile.failOn = map[string]error{"snapshot": errors.New("search down")} }, func(f *x5Fix) bool { return len(f.rec.NewIDs) == 0 }},
		{"compiler", wiki, func(f *x5Fix) { f.depsErr = errors.New("model down") }, func(f *x5Fix) bool { return len(f.rec.NewIDs) == 0 }},
		{"insert", wiki, func(f *x5Fix) { f.compile.failOn = map[string]error{"insert": errors.New("insert down")} }, func(f *x5Fix) bool { return len(f.rec.NewIDs) > 0 }},
		{"MAP put", wiki, func(f *x5Fix) { f.compile.failOn = map[string]error{"map-put": errors.New("put down")} }, func(f *x5Fix) bool { return len(f.rec.NewIDs) > 0 }},
	}
	for _, tc := range f1 {
		t.Run("F1 at "+tc.name, func(t *testing.T) {
			f := x5Setup(t, tc.tpl)
			f.compile.snapshot = []map[string]any{x5Compiled("old-1")}
			tc.arm(f)
			res, err := f.run(t.Context())
			if err != nil || res.CompileErr == nil {
				t.Fatalf("err %v, CompileErr %v; want a swallowed compile failure", err, res.CompileErr)
			}
			if !tc.newOK(f) {
				t.Errorf("record %+v at this step", f.rec)
			}
			if len(f.rec.StaleIDs) != 0 {
				t.Errorf("StaleIDs %v set on a failed attempt (D13)", f.rec.StaleIDs)
			}
			f.noDeletes()
		})
	}

	t.Run("a partial insert leaves every attempted id in NewIDs", func(t *testing.T) {
		f := x5Setup(t, wiki, tree)
		f.compile.failOn = map[string]error{"insert": errors.New("batch 2 failed")}
		f.compile.partial = true
		res, err := f.run(t.Context())
		if err != nil || res.CompileErr == nil {
			t.Fatalf("err %v, CompileErr %v", err, res.CompileErr)
		}
		if len(f.compile.attempted) < 2 || len(f.compile.inserted) != 1 {
			t.Fatalf("attempted %v persisted %d; the fixture needs a partial write", f.compile.attempted, len(f.compile.inserted))
		}
		for _, id := range f.compile.attempted {
			if !x5Contains(f.rec.NewIDs, id) {
				t.Errorf("attempted id %s missing from NewIDs %v", id, f.rec.NewIDs)
			}
		}
	})

	t.Run("an inner deadline is a compile failure", func(t *testing.T) {
		f := x5Setup(t, wiki)
		f.compile.failOn = map[string]error{"create": fmt.Errorf("store: %w", context.DeadlineExceeded)}
		res, err := f.run(t.Context())
		if err != nil || res.CompileErr == nil {
			t.Fatalf("err %v, CompileErr %v; want F1", err, res.CompileErr)
		}
	})

	// F2: a cancelled context stops the run; the record stays as filled.
	for _, withCause := range []bool{false, true} {
		t.Run(fmt.Sprintf("F2 on a cancelled context, cause=%t", withCause), func(t *testing.T) {
			f := x5Setup(t, wiki)
			ctx, cancel := context.WithCancelCause(t.Context())
			defer cancel(nil)
			f.compile.failOn = map[string]error{"insert": context.Canceled}
			f.compile.hook = func(op string) {
				if op == "insert" {
					if withCause {
						cancel(errors.New("lease lost"))
					} else {
						cancel(nil)
					}
				}
			}
			res, err := f.run(ctx)
			if err == nil || res.CompileErr != nil || !errors.Is(err, context.Canceled) {
				t.Fatalf("err %v, CompileErr %v; want the stop as the error only", err, res.CompileErr)
			}
			if len(f.rec.NewIDs) == 0 {
				t.Error("the record lost the attempted ids")
			}
		})
	}
}

// forkSourcePageSizeFor shrinks the source read's page for one test.
func forkSourcePageSizeFor(t *testing.T, n int) {
	t.Helper()
	previous := forkSourcePageSize
	forkSourcePageSize = n
	t.Cleanup(func() { forkSourcePageSize = previous })
}

// ---- P513 --------------------------------------------------------------------

// TestRC650X5P513_DatasetLanguage pins K3: the compiled rows are tokenized with
// the dataset's language, and the component's default when the dataset has none.
func TestRC650X5P513_DatasetLanguage(t *testing.T) {
	if err := tokenizer.Init(nil); err != nil {
		t.Fatalf("tokenizer pool: %v", err)
	}
	const prose = "résumés cafés ÉQUIPE"
	ltks := func(language *string) string {
		f := x5Setup(t, x5Tpl{id: "tpl-tree", kind: "tree"})
		f.chat = x5Chat{text: prose}
		f.in.KB = &entity.Knowledgebase{ID: x5KB, Language: language}
		f.mustRun()
		var all []string
		for _, row := range f.compile.inserted {
			all = append(all, fmt.Sprint(row["content_ltks"]))
		}
		return strings.Join(all, " | ")
	}
	french, empty := "French", ""
	if got := ltks(&french); !strings.Contains(got, "résum caf équip") {
		t.Errorf("French dataset: content_ltks %q; want the French stems", got)
	}
	for name, language := range map[string]*string{"unset": nil, "empty": &empty} {
		if got := ltks(language); !strings.Contains(got, "résumés cafés équipe") {
			t.Errorf("%s language: content_ltks %q; want the default (English) tokens", name, got)
		}
	}
}

// TestRC650X5P54_DeleteForkCompileIDs pins the delete's paging: pages of 1000,
// each carrying the id list and the dataset, on the tenant's index, stopping at
// the first error.
func TestRC650X5P54_DeleteForkCompileIDs(t *testing.T) {
	ids := make([]string, 2001)
	for i := range ids {
		ids[i] = fmt.Sprintf("id-%04d", i)
	}
	t.Run("2001 ids go in pages of 1000, 1000 and 1", func(t *testing.T) {
		eng := &x5Engine{}
		if err := DeleteForkCompileIDs(t.Context(), eng, x5Tenant, x5KB, ids); err != nil {
			t.Fatal(err)
		}
		if len(eng.deletes) != 3 {
			t.Fatalf("%d delete calls; want 3", len(eng.deletes))
		}
		var all []string
		for i, want := range []int{1000, 1000, 1} {
			page, _ := eng.deletes[i]["id"].([]string)
			if len(page) != want || eng.deletes[i]["kb_id"] != x5KB || eng.deleteIdx[i] != "ragflow_"+x5Tenant || eng.deleteDS[i] != x5KB {
				t.Errorf("page %d: %d ids, filter %v, index %q, dataset %q; want %d ids, kb_id %s, index ragflow_%s, dataset %s", i, len(page), eng.deletes[i], eng.deleteIdx[i], eng.deleteDS[i], want, x5KB, x5Tenant, x5KB)
			}
			all = append(all, page...)
		}
		if !slices.Equal(all, ids) {
			t.Error("the pages do not cover the ids in order")
		}
	})
	t.Run("an error on page 2 stops with no page 3", func(t *testing.T) {
		eng := &x5Engine{failOn: map[string]error{}}
		// The error is read before the hook runs, so arming it on the first call fails the second.
		eng.hook = func(string) {
			eng.mu.Lock()
			eng.failOn["delete"] = errors.New("engine down")
			eng.mu.Unlock()
		}
		if err := DeleteForkCompileIDs(t.Context(), eng, x5Tenant, x5KB, ids); err == nil {
			t.Fatal("no error from a failed page")
		}
		if len(eng.deletes) != 2 {
			t.Fatalf("%d delete calls; want 2 (stop at the failed page)", len(eng.deletes))
		}
	})
}
