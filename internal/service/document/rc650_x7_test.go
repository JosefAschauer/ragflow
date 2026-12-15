package document

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"sort"
	"strings"
	"testing"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
	"ragflow/internal/forksettings"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/knowledge_compile"
	"ragflow/internal/storage"
)

// RC-650 X7 unit pins (rc650_x7_cell_table.md, rc650_x7_implementer_brief.md): the
// document service's passes run on two stores, the dataset's router (source rows,
// fork store) and the compile store (compiled and generated rows). The doubles
// below are two row-holding engines that log into one shared call log, so a pin
// reads the order of the router's and the compile store's calls together with the
// bumps, the purge and the published events.
//
// The pins swap compileStoreOf and the cleanup's bump, so none runs in parallel.

var (
	errX7Delete  = errors.New("x7 injected delete failure")
	errX7Update  = errors.New("x7 injected update failure")
	errX7Profile = errors.New("x7 injected fork profile failure")
)

// x7Engine is a row-holding DocEngine double. It logs "<name>.<call>" into the
// shared log. Search ignores availability, as the Qdrant store does by default.
type x7Engine struct {
	fakeChatDocEngine
	name string
	typ  string
	log  *[]string
	rows map[string]map[string]any
	// exists is the answer of ChunkStoreExists; strict fails every other verb.
	exists bool
	strict bool
	// failDelete fails a delete whose condition it returns an error for.
	failDelete func(cond map[string]any) error
	// failUpdate decides an update: apply writes the rows, err fails the call.
	failUpdate func(ids []string, value any) (apply bool, err error)
	// probe adds a suffix to every delete entry (state sampled inside the call).
	probe func() string
}

func newX7Engine(name string, log *[]string) *x7Engine {
	return &x7Engine{name: name, typ: "x7", log: log, rows: map[string]map[string]any{}, exists: true}
}

func (e *x7Engine) note(entry string) {
	rc649Mu.Lock()
	defer rc649Mu.Unlock()
	*e.log = append(*e.log, e.name+"."+entry)
}

func (e *x7Engine) put(row map[string]any) {
	if row["doc_id"] == nil {
		row["doc_id"] = "doc-1"
	}
	row["kb_id"] = "kb-1"
	e.rows[row["id"].(string)] = row
}

func (e *x7Engine) rowIDs() []string {
	var ids []string
	for id := range e.rows {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	return ids
}

func (e *x7Engine) GetType() string { return e.typ }

func (e *x7Engine) ChunkStoreExists(context.Context, string, string) (bool, error) {
	e.note("exists")
	return e.exists, nil
}

func (e *x7Engine) Search(_ context.Context, req *types.SearchRequest) (*types.SearchResult, error) {
	kind := "scan"
	switch {
	case slices.Contains(req.SelectFields, "img_id"):
		kind = "images"
	case slices.Contains(req.SelectFields, "compilation_template_kind_kwd"):
		kind = "variants"
	case slices.Contains(req.SelectFields, "toc_kwd"):
		kind = "toggle"
	}
	if req.Offset == 0 {
		e.note("search:" + kind)
	}
	if e.strict {
		return nil, fmt.Errorf("x7: %s must not be searched", e.name)
	}
	docIDs := rc649DocIDs(req.Filter["doc_id"])
	var ids []string
	for id, row := range e.rows {
		if slices.Contains(docIDs, row["doc_id"].(string)) {
			ids = append(ids, id)
		}
	}
	sort.Strings(ids)
	start := min(req.Offset, len(ids))
	end := len(ids)
	if req.Limit > 0 {
		end = min(start+req.Limit, len(ids))
	}
	chunks := make([]map[string]any, 0, end-start)
	for _, id := range ids[start:end] {
		row := make(map[string]any, len(e.rows[id]))
		for k, v := range e.rows[id] {
			row[k] = v
		}
		chunks = append(chunks, row)
	}
	return &types.SearchResult{Chunks: chunks, Total: int64(len(ids))}, nil
}

func (e *x7Engine) DeleteChunks(_ context.Context, cond map[string]any, _, _ string) (int64, error) {
	suffix := ""
	if e.probe != nil {
		suffix = e.probe()
	}
	var kind string
	ids, byID := cond["id"].([]string)
	switch {
	case byID:
		kind = "ids " + strings.Join(ids, ",")
	case cond["available_int"] != nil:
		kind = "hidden"
	default:
		kind = "doc"
	}
	e.note("delete:" + kind + suffix)
	if e.strict {
		return 0, fmt.Errorf("x7: %s must not be written", e.name)
	}
	if e.failDelete != nil {
		if err := e.failDelete(cond); err != nil {
			return 0, err
		}
	}
	var n int64
	switch kind {
	case "hidden", "doc":
		for id, row := range e.rows {
			if row["doc_id"] != cond["doc_id"] {
				continue
			}
			if kind == "hidden" && rc649Available(row) != 0 {
				continue
			}
			delete(e.rows, id)
			n++
		}
	default:
		for _, id := range ids {
			if _, ok := e.rows[id]; ok {
				delete(e.rows, id)
				n++
			}
		}
	}
	return n, nil
}

func (e *x7Engine) UpdateChunks(_ context.Context, cond, value map[string]any, _, _ string) error {
	ids, _ := cond["id"].([]string)
	e.note(fmt.Sprintf("update:%v", value["available_int"]))
	if e.strict {
		return fmt.Errorf("x7: %s must not be written", e.name)
	}
	apply := true
	var failure error
	if e.failUpdate != nil {
		apply, failure = e.failUpdate(ids, value["available_int"])
	}
	if apply {
		for _, id := range ids {
			if row, ok := e.rows[id]; ok {
				row["available_int"] = value["available_int"]
			}
		}
	}
	return failure
}

// x7Probe is the router double of the rename pin: a qdrant-typed engine that
// reports indexed chunks (indexedChunkProbe).
type x7Probe struct {
	*x7Engine
	indexed bool
}

func (p *x7Probe) DocumentChunksIndexed(context.Context, string, string, string) (bool, error) {
	return p.indexed, nil
}

// x7NonComparable is a DocEngine value that cannot be compared with ==.
type x7NonComparable struct {
	fakeChatDocEngine
	m map[string]int
}

// x7ProfileProbe counts the fork_dataset_profile reads of one database and fails
// them while armed.
type x7ProfileProbe struct {
	queries int
	armed   bool
}

func installX7ProfileProbe(t *testing.T, db *gorm.DB) *x7ProfileProbe {
	t.Helper()
	p := &x7ProfileProbe{}
	const name = "x7:profile-probe"
	if err := db.Callback().Query().Before("gorm:query").Register(name, func(tx *gorm.DB) {
		if tx.Statement != nil && tx.Statement.Table == "fork_dataset_profile" {
			p.queries++
			if p.armed {
				_ = tx.AddError(errX7Profile)
			}
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Query().Remove(name) })
	return p
}

func swapCompileStore(t *testing.T, fn func(engine.DocEngine) engine.DocEngine) {
	t.Helper()
	previous := compileStoreOf
	compileStoreOf = fn
	t.Cleanup(func() { compileStoreOf = previous })
}

// x7Env is the reparse fixture with doc-1 in kb-1, a router double R as the
// service's engine and a compile-store double C behind compileStoreOf.
type x7Env struct {
	t    *testing.T
	f    *reparseFixture
	log  *[]string
	pub  *rc649Publisher
	bump *rc649Bump
	R, C *x7Engine
}

func wrapX7(t *testing.T, f *reparseFixture, swap bool) *x7Env {
	t.Helper()
	log := &[]string{}
	env := &x7Env{t: t, f: f, log: log, pub: &rc649Publisher{log: log}, bump: &rc649Bump{log: log},
		R: newX7Engine("R", log), C: newX7Engine("C", log)}
	previous := knowledge_compile.DefaultPublisher()
	knowledge_compile.SetScheduler(env.pub)
	t.Cleanup(func() { knowledge_compile.SetScheduler(previous) })
	env.bump.install(t)
	f.svc.docEngine = env.R
	if swap {
		swapCompileStore(t, func(engine.DocEngine) engine.DocEngine { return env.C })
	}
	f.purger.onPurge = func(docID string) {
		rc649Mu.Lock()
		defer rc649Mu.Unlock()
		*log = append(*log, "purge "+docID)
	}
	return env
}

// newX7Env is a dataset kb-1 with doc-1 (fork-profile or plain).
func newX7Env(t *testing.T, fork, swap bool) *x7Env {
	t.Helper()
	f := newReparseFixture(t)
	if fork {
		f.forkDataset("kb-1")
	} else {
		insertTestKB(t, "kb-1", "tenant-1", 0, 0, 0)
	}
	f.document("doc-1", "kb-1")
	return wrapX7(t, f, swap)
}

// newX7PatchEnv is forkPatchFixture (a fork document PATCHed through its
// service) with the doubles.
func newX7PatchEnv(t *testing.T, row string) *x7Env {
	t.Helper()
	return wrapX7(t, forkPatchFixture(t, row), true)
}

// compiled seeds the compile store with a document's final tree row and its
// hidden wiki staging row (variants tree and wiki), and the router with two
// source chunks.
func (e *x7Env) compiled() {
	e.C.put(map[string]any{"id": "c-tree", "compile_kwd": "tree", "available_int": 1})
	e.C.put(map[string]any{"id": "c-wiki", "compile_kwd": "wiki", "type_kwd": "wiki_page", "available_int": 0})
}

func (e *x7Env) sources() {
	e.R.put(map[string]any{"id": "s-1", "img_id": "kb-1-s-1", "available_int": 1})
	e.R.put(map[string]any{"id": "s-2", "available_int": 1})
}

func (e *x7Env) clear(reparse *reparseClear) error {
	e.t.Helper()
	return e.f.svc.clearParseResults(e.t.Context(), e.f.docRow(), "tenant-1", taskTerminalMessageSuperseded, reparse)
}

func (e *x7Env) logged() []string {
	rc649Mu.Lock()
	defer rc649Mu.Unlock()
	return slices.Clone(*e.log)
}

// with returns the entries that start with one of the prefixes, in order.
func x7With(entries []string, prefixes ...string) []string {
	var out []string
	for _, entry := range entries {
		for _, prefix := range prefixes {
			if strings.HasPrefix(entry, prefix) {
				out = append(out, entry)
				break
			}
		}
	}
	return out
}

func (e *x7Env) wantEvents(want ...string) {
	e.t.Helper()
	if !slices.Equal(e.pub.events, want) {
		e.t.Errorf("events %v, want %v", e.pub.events, want)
	}
}

// resetEffects holds the document's lease as the PATCH does and returns the
// effects whose Reset a pin drives.
func (e *x7Env) resetEffects(t *testing.T) *forkPatchEffects {
	t.Helper()
	guard, err := forkrun.HoldGuard(e.t.Context(), e.f.purger, []forkrun.Target{{TenantID: "tenant-1", KbID: "kb-1", DocID: "doc-1"}})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(guard.Release)
	return &forkPatchEffects{s: e.f.svc, ctx: e.t.Context(), kb: e.f.kbRow(), doc: e.f.docRow(), guard: guard, checked: true}
}

func x7ByID(cond map[string]any) bool {
	_, byID := cond["id"].([]string)
	return byID
}

// P7.2u: a compile store with no collection is asked once and then left alone;
// the source passes (images, source delete) still run on the router.
func TestRC650X7P72u_CompileGateSkipsTheCompiledPasses(t *testing.T) {
	env := newX7Env(t, true, true)
	env.C.exists, env.C.strict = false, true
	env.sources()
	store := newFakeUploadStorage()
	if err := store.Put(t.Context(), "kb-1", "s-1", []byte("img")); err != nil {
		t.Fatal(err)
	}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(store)
	t.Cleanup(func() { factory.SetStorage(previous) })

	if err := env.clear(nil); err != nil {
		t.Fatalf("clearParseResults: %v", err)
	}
	log := env.logged()
	if got := x7With(log, "C."); !slices.Equal(got, []string{"C.exists"}) {
		t.Errorf("compile store calls %q, want only its gate", got)
	}
	wantRouter := []string{"R.exists", "R.search:images", "R.search:scan", "R.delete:ids s-1,s-2", "R.search:scan"}
	if got := x7With(log, "R."); !slices.Equal(got, wantRouter) {
		t.Errorf("router calls %q, want %q", got, wantRouter)
	}
	if _, kept := store.objects[store.key("kb-1", "s-1")]; kept {
		t.Error("the chunk image was not removed by the images pass")
	}
	env.wantEvents()
}

// P7.4o: the delete path sweeps the router first. A failing router sweep sends
// nothing to the compile store, publishes no doc_deleted, and the retry still
// reads the variants (K4).
func TestRC650X7P74o_RouterSweepsFirst(t *testing.T) {
	env := newX7Env(t, true, true)
	env.compiled()
	env.sources()
	failing := true
	env.R.failDelete = func(map[string]any) error {
		if failing {
			return errX7Delete
		}
		return nil
	}
	err := env.f.svc.deleteDocumentFull(t.Context(), "doc-1")
	if !errors.Is(err, errX7Delete) {
		t.Fatalf("deleteDocumentFull = %v, want the router sweep's failure", err)
	}
	if got := x7With(env.logged(), "C.delete"); len(got) != 0 {
		t.Errorf("compile store deletes %q after a failing router sweep, want none", got)
	}
	env.wantEvents()
	failing = false
	if err := env.f.svc.deleteDocumentFull(t.Context(), "doc-1"); err != nil {
		t.Fatalf("retry: %v", err)
	}
	env.wantEvents("doc-1/doc_deleted/tree,wiki")
	if left := env.C.rowIDs(); len(left) != 0 {
		t.Errorf("compile rows after the retry %v, want none", left)
	}
}

// P7.4p: the router sweep succeeds and the compile sweep fails: no doc_deleted
// (it goes only where S succeeded), the compile rows stay, and the retry reads
// their variants and publishes once.
func TestRC650X7P74p_CompileSweepFailureKeepsTheVariants(t *testing.T) {
	env := newX7Env(t, true, true)
	env.compiled()
	env.sources()
	failing := true
	env.C.failDelete = func(map[string]any) error {
		if failing {
			return errX7Delete
		}
		return nil
	}
	err := env.f.svc.deleteDocumentFull(t.Context(), "doc-1")
	if !errors.Is(err, errX7Delete) {
		t.Fatalf("deleteDocumentFull = %v, want the compile sweep's failure", err)
	}
	env.wantEvents()
	if left := env.C.rowIDs(); !slices.Equal(left, []string{"c-tree", "c-wiki"}) {
		t.Errorf("compile rows %v, want both kept", left)
	}
	failing = false
	if err := env.f.svc.deleteDocumentFull(t.Context(), "doc-1"); err != nil {
		t.Fatalf("retry: %v", err)
	}
	env.wantEvents("doc-1/doc_deleted/tree,wiki")
}

// P7.4s: the final sweep S2 covers both stores, router first: a compiled row a
// dirty compile wrote at bump 2 goes, and doc_deleted (the row delete's enqueue) follows the sweeps.
func TestRC650X7P74s_FinalSweepCoversTheCompileStore(t *testing.T) {
	env := newX7Env(t, true, true)
	env.compiled()
	env.sources()
	env.bump.hook = func(call int) error {
		if call == 2 {
			env.C.put(map[string]any{"id": "c-late", "compile_kwd": "wiki", "type_kwd": "wiki_page", "available_int": 0})
		}
		return nil
	}
	if err := env.f.svc.deleteDocumentFull(t.Context(), "doc-1"); err != nil {
		t.Fatalf("deleteDocumentFull: %v", err)
	}
	want := []string{"bump doc-1", "R.delete:doc", "C.delete:doc", "bump doc-1", "R.delete:doc", "C.delete:doc", "enqueue doc_deleted"}
	if got := x7With(env.logged(), "bump", "R.delete", "C.delete", "enqueue"); !slices.Equal(got, want) {
		t.Errorf("delete order\n got %q\nwant %q", got, want)
	}
	if left := env.C.rowIDs(); len(left) != 0 {
		t.Errorf("compile rows %v, want none (the late row included)", left)
	}
	env.wantEvents("doc-1/doc_deleted/tree,wiki")
}

// resetOrder is the whole call log of one Reset on a compiled document (L8):
// bump 1, the purge, the compiled passes, bump 2 (a late compiled row lands
// there), the final compiled delete, and only then the document's reset.
func resetOrder() []string {
	return []string{
		"recheck read",
		"bump doc-1",
		"purge doc-1",
		"C.exists",
		"C.search:variants",
		"publish doc_deleted",
		"C.search:scan",
		"C.delete:ids c-tree,c-wiki progress=1",
		"C.search:scan",
		"C.delete:hidden progress=1",
		"bump doc-1",
		"C.search:scan",
		"C.delete:ids c-late progress=1",
		"C.search:scan",
	}
}

// logX7Reads logs "<label>" into the shared log for every query of table, so a
// pin can place a database read in the order of the engine calls.
func logX7Reads(t *testing.T, db *gorm.DB, log *[]string, table, label string) {
	t.Helper()
	name := "x7:log-" + table
	if err := db.Callback().Query().Before("gorm:query").Register(name, func(tx *gorm.DB) {
		if tx.Statement != nil && tx.Statement.Table == table {
			rc649Mu.Lock()
			defer rc649Mu.Unlock()
			*log = append(*log, label)
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Query().Remove(name) })
}

// P7.5o: Reset's order. Purge comes before the compiled passes (a refused purge
// must leave the compile store alone, P76r); bump 2 follows them; the document
// is reset last. The compile store's deletes sample the document's progress:
// still 1 when they run.
func TestRC650X7P75o_ResetOrder(t *testing.T) {
	env := newX7PatchEnv(t, `{"chunk_token_num":7}`)
	env.compiled()
	env.sources()
	env.C.probe = func() string { return fmt.Sprintf(" progress=%v", env.f.docRow().Progress) }
	env.bump.hook = func(call int) error {
		if call == 2 {
			env.C.put(map[string]any{"id": "c-late", "compile_kwd": "wiki", "type_kwd": "wiki_page", "available_int": 0})
		}
		return nil
	}
	e := env.resetEffects(t)
	// CheckReset's admission: the config the PATCH judged, so recheckWritten
	// reads the row again (and finds it unchanged).
	config, err := forkDocumentConfig(t.Context(), "kb-1", "doc-1")
	if err != nil {
		t.Fatal(err)
	}
	judged, err := forkrun.RunConfig(config)
	if err != nil {
		t.Fatal(err)
	}
	wouldBe := *e.doc
	e.wouldBe, e.judged = &wouldBe, judged
	logX7Reads(t, env.f.db, env.log, "fork_document_config", "recheck read")
	if _, err := e.Reset(forksettings.Reset{}); err != nil {
		t.Fatalf("Reset: %v", err)
	}
	if got := env.logged(); !slices.Equal(got, resetOrder()) {
		t.Errorf("reset order\n got %q\nwant %q", got, resetOrder())
	}
	if got := env.R.rowIDs(); !slices.Equal(got, []string{"s-1", "s-2"}) {
		t.Errorf("router rows %v: Reset's passes are compile-store only", got)
	}
	if doc := env.f.docRow(); doc.Progress != 0 || doc.ChunkNum != 0 {
		t.Errorf("document progress %v chunks %d, want it reset", doc.Progress, doc.ChunkNum)
	}
	env.wantEvents("doc-1/doc_deleted/tree,wiki")
}

// P7.6: a compiled pass that fails fails the Reset (RESET-COMPILED-PASS-FAILED):
// the document is not reset, the PATCH writes nothing, and the same PATCH with
// a healthy store completes. The purge before the pass stands.
func TestRC650X7P76_ResetStopsAtAFailedCompiledPass(t *testing.T) {
	env := newX7PatchEnv(t, `{"chunk_token_num":7}`)
	env.compiled()
	// The compiled delete fails once per armed attempt, so a Reset that went
	// on after the failed pass would find the store healthy at its final pass.
	failures := 0
	env.C.failDelete = func(cond map[string]any) error {
		if failures > 0 && x7ByID(cond) {
			failures--
			return errX7Delete
		}
		return nil
	}
	t.Run("the error wraps its cause", func(t *testing.T) {
		failures = 1
		e := env.resetEffects(t)
		if _, err := e.Reset(forksettings.Reset{}); !errors.Is(err, errX7Delete) {
			t.Fatalf("Reset = %v, want the compiled delete's failure wrapped", err)
		}
		if doc := env.f.docRow(); doc.Progress != 1 || doc.ChunkNum != 10 || len(env.f.taskRows()) != 1 {
			t.Fatalf("document %+v, tasks %v: want it not reset", doc, env.f.taskRows())
		}
	})
	t.Run("the PATCH writes nothing and its retry completes", func(t *testing.T) {
		failures = 1
		_, err := env.f.forkPatch(forkResetBody)
		if err == nil || !strings.Contains(err.Error(), errX7Delete.Error()) {
			t.Fatalf("PATCH = %v, want the compiled delete's failure", err)
		}
		if got := env.f.forkRow(); got != `{"chunk_token_num":7}` {
			t.Fatalf("row = %s, want it unchanged", got)
		}
		if doc := env.f.docRow(); doc.Progress != 1 || doc.ChunkNum != 10 || len(env.f.taskRows()) != 1 {
			t.Fatalf("document %+v, tasks %v: want it not reset", doc, env.f.taskRows())
		}
		if _, err := env.f.forkPatch(forkResetBody); err != nil {
			t.Fatalf("retry with a healthy store = %v", err)
		}
		if doc := env.f.docRow(); doc.Progress != 0 || doc.ChunkNum != 0 || len(env.f.taskRows()) != 0 {
			t.Fatalf("document %+v, tasks %v: want it reset", doc, env.f.taskRows())
		}
		if got := env.f.forkRow(); !strings.Contains(got, `"scan_policy":"force"`) {
			t.Fatalf("row = %s, want the override stored", got)
		}
	})
}

// P7.6r (L8): a Purge the visual-graph fence refuses leaves the compile store
// as it was: the 102 answer, no compile-store call, no doc_deleted.
func TestRC650X7P76r_RefusedPurgeLeavesTheCompileStore(t *testing.T) {
	env := newX7PatchEnv(t, `{"chunk_token_num":7}`)
	env.compiled()
	fence := useHeldVGFence(t, env.f.db, env.f.store)
	_, err := env.f.forkPatch(forkResetBody)
	if r := forkRouteError(t, err); r.Code != common.CodeDataError || !strings.Contains(r.Message, forkrun.ErrLeaseUnavailable.Error()) {
		t.Fatalf("answer = %+v, want 102 carrying the fence's refusal", r)
	}
	if got := x7With(env.logged(), "C.", "R.", "publish"); len(got) != 0 {
		t.Errorf("engine or publish calls %q after a refused purge, want none", got)
	}
	if got := env.C.rowIDs(); !slices.Equal(got, []string{"c-tree", "c-wiki"}) {
		t.Errorf("compile rows %v, want both intact", got)
	}
	env.wantEvents()
	if fence.raised != 1 || fence.lowered != 1 {
		t.Errorf("bump-pending raised %d lowered %d, want 1, 1", fence.raised, fence.lowered)
	}
}

// P7.6b (K12): a PATCH with two resets runs the passes per Reset; the second
// finds no compiled row, so one doc_deleted covers both.
func TestRC650X7P76b_TwoResetsPublishOnce(t *testing.T) {
	env := newX7PatchEnv(t, `{"chunk_token_num":7}`)
	env.f.setDoc(map[string]any{"pipeline_id": "0123456789abcdef0123456789abcdef"})
	env.compiled()
	if _, err := env.f.forkPatch(`{"chunk_method":"naive","parser_config":{"ocr_override":{"scan_policy":"force"}}}`); err != nil {
		t.Fatalf("PATCH: %v", err)
	}
	if got := env.f.log.String(); got != "lease doc-1, admit doc-1, purge doc-1, purge doc-1, release doc-1" {
		t.Errorf("order = %s, want one admission and two purges under one lease", got)
	}
	env.wantEvents("doc-1/doc_deleted/tree,wiki")
	if got := x7With(env.logged(), "C.search:variants"); len(got) != 2 {
		t.Errorf("variant reads %q, want one per Reset", got)
	}
	if doc := env.f.docRow(); doc.ChunkNum != 0 || doc.Progress != 0 {
		t.Errorf("document %+v, want both resets complete", doc)
	}
}

// P7.8f (K9): a toggle whose compile-store update fails after the router flipped
// is reverted on both stores.
func TestRC650X7P78f_RevertRestoresBothStores(t *testing.T) {
	env := newX7Env(t, true, true)
	env.compiled()
	env.sources()
	env.C.failUpdate = func(_ []string, value any) (bool, error) {
		if value == 0 {
			return true, errX7Update
		}
		return true, nil
	}
	result, code, err := env.f.svc.BatchUpdateDocumentStatus(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", "0", []string{"doc-1"})
	if err == nil || code != common.CodeServerError || !strings.Contains(docStatusError(result, "doc-1"), errX7Update.Error()) {
		t.Fatalf("toggle: code %v err %v result %v, want the compile store's failure", code, err, result)
	}
	if got := x7With(env.logged(), "R.update", "C.update"); !slices.Equal(got, []string{"R.update:0", "C.update:0", "R.update:1", "C.update:1"}) {
		t.Errorf("updates %q, want the flip then the restore on both stores", got)
	}
	if got := documentStatus(t); got != "1" {
		t.Errorf("status %q, want it restored to 1", got)
	}
	for name, row := range map[string]map[string]any{"router": env.R.rows["s-1"], "compile": env.C.rows["c-tree"]} {
		if row["available_int"] != 1 {
			t.Errorf("%s row available_int %v, want 1 after the revert", name, row["available_int"])
		}
	}
}

// P7.9u (K7): the rename probe stays on the router: with a compile store that
// has none, a no-points fork rename is SQL-only and an indexed one is refused.
func TestRC650X7P79u_RenameProbeStaysOnTheRouter(t *testing.T) {
	env := newX7Env(t, true, true)
	env.R.typ, env.C.typ = "qdrant", "qdrant"
	router := &x7Probe{x7Engine: env.R}
	env.f.svc.docEngine = router
	doc := env.f.docRow()
	sqlOnly, err := env.f.svc.checkRename(t.Context(), doc, "tenant-1")
	if err != nil || !sqlOnly {
		t.Fatalf("checkRename with no points = %v, %v, want the SQL-only rename", sqlOnly, err)
	}
	router.indexed = true
	if _, err := env.f.svc.checkRename(t.Context(), doc, "tenant-1"); !errors.Is(err, errRenameIndexed) {
		t.Fatalf("checkRename with points = %v, want errRenameIndexed", err)
	}
}

// P7.10e: an engine whose handles are one (the view is the engine itself) keeps
// the single gate and today's order: a missing store ends the clear after bump 1
// and the gate.
func TestRC650X7P710e_OneEngineKeepsTheSingleGate(t *testing.T) {
	env := newX7Env(t, false, false)
	env.R.typ, env.R.exists = "elasticsearch", false
	if err := env.clear(nil); err != nil {
		t.Fatalf("clearParseResults: %v", err)
	}
	if got := env.logged(); !slices.Equal(got, []string{"bump doc-1", "R.exists"}) {
		t.Errorf("calls %q, want bump 1 and the one gate", got)
	}
}

// P7.10p: a fork-profile dataset on an engine that is its own compile store
// takes one store per pass, with no profile read.
func TestRC650X7P710p_OneStorePerPassOnASingleEngine(t *testing.T) {
	env := newX7Env(t, true, false)
	env.compiled()
	env.sources()
	for id, row := range env.C.rows {
		env.R.rows[id] = row
	}
	probe := installX7ProfileProbe(t, env.f.db)
	ctx := documentTestContextFor(t.Context(), "tenant-1")

	if err := env.clear(nil); err != nil {
		t.Fatalf("clearParseResults: %v", err)
	}
	if got := x7With(env.logged(), "R.exists"); len(got) != 1 {
		t.Errorf("gates in the re-parse %q, want one", got)
	}

	env.R.put(map[string]any{"id": "s-1", "available_int": 1})
	env.f.setDoc(map[string]any{"chunk_num": 10})
	before := probe.queries
	if err := env.f.svc.updateDocumentChunkAvailability(ctx, "tenant-1", "kb-1", "doc-1", 0); err != nil {
		t.Fatalf("toggle: %v", err)
	}
	if err := env.f.svc.deleteDocEngineData(ctx, "doc-1", "tenant-1", "kb-1", nil, nil); err != nil {
		t.Fatalf("delete: %v", err)
	}
	if probe.queries != before {
		t.Errorf("fork profile reads inside the toggle and the delete = %d, want none", probe.queries-before)
	}
	if got := x7With(env.logged(), "R.delete:doc"); len(got) != 2 {
		t.Errorf("sweeps %q, want S and S2 once each", got)
	}

	env.R.put(map[string]any{"id": "s-2", "available_int": 1})
	mark := len(x7With(env.logged(), "R.update"))
	for _, status := range []string{"0", "1"} {
		if result, code, err := env.f.svc.BatchUpdateDocumentStatus(ctx, "kb-1", status, []string{"doc-1"}); err != nil || code != common.CodeSuccess {
			t.Fatalf("toggle to %s: code %v err %v result %v", status, code, err, result)
		}
	}
	if got := x7With(env.logged(), "R.update"); len(got)-mark != 2 {
		t.Errorf("updates across off and on %q, want one per toggle", got[mark:])
	}
}

// P7.11t: a failed store-set read in the toggle. Forward: it fails before any
// update and the status is reverted; in the revert: it is reported as a text
// availability restore failure.
func TestRC650X7P711t_ToggleReportsAFailedStoreSet(t *testing.T) {
	setup := func(t *testing.T) (*x7Env, *x7ProfileProbe) {
		env := newX7Env(t, true, true)
		env.compiled()
		env.sources()
		return env, installX7ProfileProbe(t, env.f.db)
	}
	toggle := func(env *x7Env) string {
		result, code, err := env.f.svc.BatchUpdateDocumentStatus(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", "0", []string{"doc-1"})
		if err == nil || code != common.CodeServerError {
			t.Fatalf("toggle: code %v err %v result %v, want a failure", code, err, result)
		}
		return docStatusError(result, "doc-1")
	}
	t.Run("forward", func(t *testing.T) {
		env, probe := setup(t)
		probe.armed = true
		msg := toggle(env)
		if !strings.Contains(msg, errX7Profile.Error()) || !strings.Contains(msg, "Document store update failed") {
			t.Errorf("message %q, want the forward failure", msg)
		}
		if got := x7With(env.logged(), "R.update", "C.update"); len(got) != 0 {
			t.Errorf("updates %q before the store set, want none", got)
		}
		if got := documentStatus(t); got != "1" {
			t.Errorf("status %q, want it reverted to 1", got)
		}
	})
	t.Run("revert", func(t *testing.T) {
		env, probe := setup(t)
		env.C.failUpdate = func([]string, any) (bool, error) {
			probe.armed = true
			return false, errX7Update
		}
		msg := toggle(env)
		if !strings.Contains(msg, "text availability restore failed") || !strings.Contains(msg, errX7Profile.Error()) {
			t.Errorf("message %q, want the restore failure with the profile error", msg)
		}
		if got := documentStatus(t); got != "1" {
			t.Errorf("status %q, want it reverted to 1", got)
		}
	})
}

// P7.11: a failed store-set read ends the clear and the delete before bump 1
// (and, in the clear, before the purge): nothing of theirs ran. The fault is
// installed inside beforePurge, after the guard read the profile.
func TestRC650X7P711_StoreSetFailsBeforeBump1(t *testing.T) {
	t.Run("clearParseResults", func(t *testing.T) {
		env := newX7Env(t, true, true)
		env.compiled()
		probe := installX7ProfileProbe(t, env.f.db)
		reparse := &reparseClear{beforePurge: func(context.Context) error {
			probe.armed = true
			return nil
		}}
		err := env.clear(reparse)
		if !errors.Is(err, errX7Profile) {
			t.Fatalf("clearParseResults = %v, want the profile failure", err)
		}
		if got := x7With(env.logged(), "bump", "purge", "R.", "C.", "publish"); len(got) != 0 {
			t.Errorf("calls %q before the store set, want none", got)
		}
	})
	t.Run("deleteDocEngineData", func(t *testing.T) {
		env := newX7Env(t, true, true)
		env.compiled()
		probe := installX7ProfileProbe(t, env.f.db)
		probe.armed = true
		err := env.f.svc.deleteDocEngineData(t.Context(), "doc-1", "tenant-1", "kb-1", []string{"tree"}, nil)
		if !errors.Is(err, errX7Profile) {
			t.Fatalf("deleteDocEngineData = %v, want the profile failure", err)
		}
		if got := x7With(env.logged(), "bump", "R.", "C.", "publish"); len(got) != 0 {
			t.Errorf("calls %q before the store set, want none", got)
		}
	})
}

// P7.14c (K6, L4): handles that cannot be compared count as the same engine: no
// panic and no profile read.
func TestRC650X7P714c_NonComparableHandles(t *testing.T) {
	t.Run("sameEngine", func(t *testing.T) {
		a, b := &x7Engine{}, &x7Engine{}
		for _, tc := range []struct {
			name string
			x, y engine.DocEngine
			want bool
		}{
			{"one pointer", a, a, true},
			{"two pointers", a, b, false},
			{"non-comparable values", x7NonComparable{}, x7NonComparable{}, true},
			{"non-comparable and a pointer", x7NonComparable{}, a, true},
		} {
			if got := sameEngine(tc.x, tc.y); got != tc.want {
				t.Errorf("%s: sameEngine = %v, want %v", tc.name, got, tc.want)
			}
		}
	})
	t.Run("documentRowStores", func(t *testing.T) {
		env := newX7Env(t, true, false)
		probe := installX7ProfileProbe(t, env.f.db)
		value := x7NonComparable{m: map[string]int{"a": 1}}
		env.f.svc.docEngine = value
		stores, err := env.f.svc.documentRowStores(t.Context(), "kb-1")
		if err != nil || len(stores) != 1 {
			t.Fatalf("documentRowStores = %v, %v, want the one engine", stores, err)
		}
		if probe.queries != 0 {
			t.Errorf("fork profile reads = %d, want none", probe.queries)
		}
	})
	t.Run("no engine", func(t *testing.T) {
		env := newX7Env(t, true, false)
		env.f.svc.docEngine = nil
		if stores, err := env.f.svc.documentRowStores(t.Context(), "kb-1"); stores != nil || err != nil {
			t.Fatalf("documentRowStores = %v, %v, want nil, nil", stores, err)
		}
	})
}
