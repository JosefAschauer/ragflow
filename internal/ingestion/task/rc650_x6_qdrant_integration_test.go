//go:build integration

package task

import (
	"context"
	"reflect"
	"regexp"
	"slices"
	"strings"
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/engine"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	kc "ragflow/internal/ingestion/component/knowledge_compiler/common"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/knowledge_compile"
)

// RC-650 X6 on the lab's qdrant-go: compileDirtyWikiDocument of a fork document
// over the router (the document's source rows, in the tenant collection) and the
// compile view (the dataset's own collection). The model, the lock and the
// vector size are fakes; the engine handles, the binding read, the fork loader,
// the component, the MAP store, the compare and the replacement are real.

var x6qIDs = regexp.MustCompile(`x6q-s[0-9]`)

// x6qChat answers the MAP call with one entity and one claim naming every
// source chunk id its prompt carries, and the writer with prose.
type x6qChat struct{}

func (x6qChat) Chat(_ context.Context, req kc.ChatRequest) (*kc.ChatResponse, error) {
	if !req.JSONMode {
		return &kc.ChatResponse{Content: "# Alpha\n\nAlpha exists.\n"}, nil
	}
	ids := slices.Compact(slices.Sorted(slices.Values(x6qIDs.FindAllString(req.UserPrompt, -1))))
	if len(ids) == 0 {
		return &kc.ChatResponse{Content: `{"ok":true}`}, nil
	}
	list := `"` + strings.Join(ids, `","`) + `"`
	return &kc.ChatResponse{Content: `{"entities":[{"name":"Alpha","type":"thing","source_chunk_ids":[` + list + `]}],"concepts":[],` +
		`"claims":[{"statement":"Alpha exists","subject":"Alpha","confidence":"explicit","source_chunk_ids":[` + list + `]}],` +
		`"relations":[],"topics":["Alpha"]}`}, nil
}

type x6qFix struct {
	env *x1bEnv
	kb  string
	doc string
	req knowledge_compile.WikiDirtyRequest
	pub *dirtyWikiReconcilePublisher
}

// x6qSetup builds the dataset: its compile collection (holding compiled) is
// created through the router before the fork profile row exists.
func x6qSetup(t *testing.T, kb string, compiled ...map[string]any) *x6qFix {
	t.Helper()
	return x6qSetupWith(t, kb, x6qOpts{}, compiled...)
}

// x6qOpts varies the dataset x6qSetup builds. The zero value is the X6 dataset: the compile
// collection created, the profile bound to a group holding one wiki template, the
// document at status "1".
type x6qOpts struct {
	noCompile  bool   // the compile collection is never created
	noGroup    bool   // the profile names no compilation template group (an unbound dataset)
	templateOf string // the kind of the group's one template; "wiki" when empty
	docStatus  string // the document's status; "1" when empty
}

func x6qSetupWith(t *testing.T, kb string, o x6qOpts, compiled ...map[string]any) *x6qFix {
	t.Helper()
	env := x1bSetup(t)
	// The shared-cache database lets the dirty transaction and the readers inside
	// it use separate connections; x1bSetup's single-connection database cannot.
	db, err := gorm.Open(sqlite.Open("file:"+kb+"?mode=memory&cache=shared"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = sqlDB.Close() })
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.ForkDatasetProfile{}, &entity.ForkDocumentConfig{}, &entity.CompilationTemplateGroup{},
		&entity.CompilationTemplate{}, &entity.Document{}, &entity.WikiDocumentDirty{}, &entity.KnowledgeCompileDataset{}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(forkmode.Set(true))
	router, err := engine.NewQdrantEngineForIntegrationFenced(env.endpoint, func() *gorm.DB { return db },
		func(context.Context, string) error { return nil })
	if err != nil {
		t.Fatal(err)
	}
	env.db, env.router, env.view = db, router, engine.CompileStore(router)
	env.dataset(kb)
	switch {
	case o.noCompile && len(compiled) > 0:
		t.Fatal("x6qSetupWith: compiled rows need the compile collection")
	case o.noCompile:
	case len(compiled) > 0:
		env.plantC(kb, compiled...)
	default:
		env.store(kb)
	}
	valid, group, tenant := "1", "x6q-group", env.tenant
	status, kind := valid, o.templateOf
	if o.docStatus != "" {
		status = o.docStatus
	}
	if kind == "" {
		kind = "wiki"
	}
	create := func(row any) {
		t.Helper()
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	profile := entity.JSONMap{"llm_id": "m1"}
	if !o.noGroup {
		profile["compilation_template_group_id"] = group
	}
	create(&entity.ForkDatasetProfile{KbID: kb, Profile: entity.ForkProfileV1, ParserConfig: profile})
	if !o.noGroup {
		create(&entity.CompilationTemplateGroup{ID: group, TenantID: tenant, Name: group, Scope: "tenant", Status: &valid})
		create(&entity.CompilationTemplate{ID: "x6q-template", TenantID: &tenant, GroupID: &group, Name: kind, Kind: kind,
			Config: entity.JSONMap{}, Status: &valid})
	}
	doc := "x6q-doc"
	create(&entity.Document{ID: doc, KbID: kb, Status: &status, ParserConfig: entity.JSONMap{}})
	create(&entity.WikiDocumentDirty{DocumentID: doc, DatasetID: kb, TenantID: tenant, Revision: 2,
		State: entity.WikiDirtyStateRunning, ClaimOwner: "worker"})
	var sources []map[string]any
	for i, id := range []string{"x6q-s1", "x6q-s2", "x6q-s3"} {
		sources = append(sources, map[string]any{"id": id, "doc_id": doc, "chunk_order_int": i + 1, "available_int": 1,
			"content_with_weight": "Alpha fact number " + id + " about the river bank and the quick brown fox."})
	}
	env.plantS(kb, sources...)

	const dim = 2
	kc.SetDepsResolver(func(_ context.Context, tenantID, _, _ string) (kc.Deps, error) {
		store := knowledge_compile.NewWikiMapVersionStoreWithVectorSizeResolver(db, env.view, func(context.Context) (int, error) { return dim, nil })
		return kc.Deps{Chat: x6qChat{}, Embed: x5Embed{dim: dim}, WikiMapVersions: store.(kc.WikiMapVersionStore), TenantID: tenantID,
			ModelContextLen: kc.DefaultLLMContextLength}, nil
	})
	locks := &x6Locks{held: map[string]string{}}
	previousLocks, previousDeps, previousPublisher := forkrun.RunLocks, kcWiringDeps, knowledge_compile.DefaultPublisher()
	forkrun.RunLocks = func(docID, owner string) (forkrun.Lock, error) {
		return &x6Lock{locks: locks, doc: docID, owner: owner}, nil
	}
	pub := &dirtyWikiReconcilePublisher{}
	knowledge_compile.SetScheduler(pub)
	InitKnowledgeCompilerDeps(db, router)
	t.Cleanup(func() {
		forkrun.RunLocks, kcWiringDeps = previousLocks, previousDeps
		knowledge_compile.SetScheduler(previousPublisher)
		kc.SetDepsResolver(newKnowledgeCompilerDepsResolver())
	})
	return &x6qFix{env: env, kb: kb, doc: doc, pub: pub,
		req: knowledge_compile.WikiDirtyRequest{TenantID: tenant, DatasetID: kb, DocumentID: doc, Revision: 2, Owner: "worker"}}
}

// switchOff switches a source chunk off through the router, in the shape a
// chunk switch writes it.
func (f *x6qFix) switchOff(t *testing.T, id string) {
	t.Helper()
	if err := f.env.router.UpdateChunks(t.Context(), map[string]any{"id": id, "doc_id": f.doc},
		map[string]any{"available_int": 0, "id": id}, f.env.base, f.kb); err != nil {
		t.Fatalf("switch %s off: %v", id, err)
	}
}

func (f *x6qFix) compileRows() []map[string]any {
	return (&x5QdrantFix{env: f.env, kb: f.kb}).rows()
}

func (f *x6qFix) tenantRows() map[string]map[string]any {
	out := map[string]map[string]any{}
	for _, id := range []string{"x6q-s1", "x6q-s2", "x6q-s3"} {
		out[id] = f.env.payload(f.env.base, id)
	}
	return out
}

func x6qIDList(v any) []string {
	var out []string
	switch ids := v.(type) {
	case []any:
		for _, id := range ids {
			if s, ok := id.(string); ok {
				out = append(out, s)
			}
		}
	case string:
		out = strings.Fields(strings.NewReplacer(",", " ").Replace(ids))
	}
	slices.Sort(out)
	return out
}

func TestRC650X6P1q_DirtyCompileOfAForkDocumentOnQdrant(t *testing.T) {
	f := x6qSetup(t, "x6qp1")
	f.switchOff(t, "x6q-s2")
	tenantBefore := f.tenantRows()
	if tenantBefore["x6q-s2"]["available_int"] != float64(0) {
		t.Fatalf("the switch did not land: %v", tenantBefore["x6q-s2"])
	}

	if err := compileDirtyWikiDocument(t.Context(), f.req); err != nil {
		t.Fatalf("run 1: %v", err)
	}
	if f.pub.calls != 1 {
		t.Fatalf("publishes after run 1 = %d, want 1", f.pub.calls)
	}
	var pages, states int
	for _, row := range f.compileRows() {
		switch row["type_kwd"] {
		case "wiki_page", "wiki_section":
			if doc, _ := row["doc_id"].(string); doc != f.doc {
				continue
			}
			pages++
			got := x6qIDList(row["source_chunk_ids"])
			if row["type_kwd"] == "wiki_page" && !reflect.DeepEqual(got, []string{"x6q-s1", "x6q-s3"}) {
				t.Errorf("page %s source_chunk_ids = %v, want the two remaining chunks", x5RowID(row), got)
			}
		case "wiki_map_active":
			states++
			if content, _ := row["content_with_weight"].(string); content == "" {
				t.Errorf("active state row %s has an empty payload", x5RowID(row))
			}
		}
	}
	if pages == 0 || states != 1 {
		t.Fatalf("compile collection: %d wiki rows, %d active states; want rows and one state", pages, states)
	}
	if !reflect.DeepEqual(tenantBefore, f.tenantRows()) {
		t.Fatalf("the tenant collection changed: before %v, after %v", tenantBefore, f.tenantRows())
	}

	// Run 2 with a new claim: the compile reports the hash of the state run 1
	// stored, so the compare passes. Without base_sha256 on the wire it refuses.
	if err := f.env.db.Model(&entity.WikiDocumentDirty{}).Where("document_id = ?", f.doc).UpdateColumn("revision", 3).Error; err != nil {
		t.Fatal(err)
	}
	f.req.Revision = 3
	if err := compileDirtyWikiDocument(t.Context(), f.req); err != nil {
		t.Fatalf("run 2: %v", err)
	}
	if f.pub.calls != 2 {
		t.Fatalf("publishes after run 2 = %d, want 2", f.pub.calls)
	}
}

func TestRC650X6P2q_AllSourcesOffDeletesTheProductsOnTheCompileStore(t *testing.T) {
	page := func(id string) map[string]any {
		return map[string]any{"id": id, "doc_id": "x6q-doc", "type_kwd": "wiki_page", "compile_kwd": "wiki", "available_int": 0,
			"slug_kwd": "entity/" + id, "content_with_weight": "an earlier generation"}
	}
	state := map[string]any{"id": "x6q-state", "doc_id": "wiki_map_active:x6q-doc", "type_kwd": "wiki_map_active", "compile_kwd": "wiki",
		"scope_kwd": "doc", "source_doc_ids": []string{"x6q-doc"}, "available_int": 0, "content_with_weight": `{"plan":[],"chunks":{}}`}
	f := x6qSetup(t, "x6qp2", page("x6q-old-1"), page("x6q-old-2"), state)
	for _, id := range []string{"x6q-s1", "x6q-s2", "x6q-s3"} {
		f.switchOff(t, id)
	}
	tenantBefore := f.tenantRows()

	if err := compileDirtyWikiDocument(t.Context(), f.req); err != nil {
		t.Fatalf("compileDirtyWikiDocument: %v", err)
	}
	for _, id := range []string{"x6q-old-1", "x6q-old-2", "x6q-state"} {
		if got := f.env.payload(f.env.compile(f.kb), id); got != nil {
			t.Errorf("compiled row %s is still in the compile collection: %v", id, got)
		}
	}
	if !reflect.DeepEqual(tenantBefore, f.tenantRows()) {
		t.Fatalf("the tenant collection changed: before %v, after %v", tenantBefore, f.tenantRows())
	}
	if f.pub.calls != 1 {
		t.Fatalf("publishes = %d, want 1", f.pub.calls)
	}
}
