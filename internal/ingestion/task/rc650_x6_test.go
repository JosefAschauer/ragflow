package task

// RC-650 X6: the dirty recompile of a fork document, fenced by the run lease.
// The source engine (below the loader) and the compile store are doubles; the
// binding read, the loader, the digest, the window and the dirty-row
// replacement are production code. The component is replaced by one seam
// (dirtyWikiCompile), the lock by an in-memory one (forkrun.RunLocks).

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"net/url"
	"reflect"
	"slices"
	"sync"
	"testing"
	"time"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/knowledge_compile"
)

const (
	x6Doc       = "document"
	x6Key       = "x6-map-key"
	x6Key2      = "x6-map-key-2"
	x6WikiTpl2  = "tpl-wiki-2"
	x6OldState  = `{"plan":[{"slug":"old","page_type":"entity"}],"chunks":{}}`
	x6NewState  = `{"plan":[{"slug":"a","page_type":"entity"}],"chunks":{}}`
	x6PageID    = "x6-page"
	x6Group     = "g1"
	x6WikiTpl   = "tpl-wiki"
	x6GraphTpl  = "tpl-graph"
	x6Embedding = "embd-1"
)

func x6Hash(payload []byte) string {
	if len(payload) == 0 {
		return ""
	}
	sum := sha256.Sum256(payload)
	return hex.EncodeToString(sum[:])
}

// x6Source is the source store below the loader: it serves {doc_id} pages of
// the stored rows and fails once the request context is done.
type x6Source struct {
	engine.DocEngine
	mu       sync.Mutex
	rows     []map[string]any
	searches int
	onSearch func(n int)
}

func (s *x6Source) GetType() string { return "elasticsearch" }

func (s *x6Source) Search(ctx context.Context, req *types.SearchRequest) (*types.SearchResult, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	s.mu.Lock()
	s.searches++
	n := s.searches
	hook := s.onSearch
	s.mu.Unlock()
	if hook != nil {
		hook(n)
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	var matched []map[string]any
	for _, row := range s.rows {
		switch want := req.Filter["doc_id"].(type) {
		case string:
			if row["doc_id"] != want {
				continue
			}
		case []string:
			if !slices.Contains(want, row["doc_id"].(string)) {
				continue
			}
		}
		if want, ok := req.Filter["available_int"]; ok && row["available_int"] != want {
			continue
		}
		cp := make(map[string]any, len(row))
		for k, v := range row {
			cp[k] = v
		}
		matched = append(matched, cp)
	}
	total := int64(len(matched))
	if req.Offset >= len(matched) {
		matched = nil
	} else {
		matched = matched[req.Offset:]
	}
	if req.Limit > 0 && len(matched) > req.Limit {
		matched = matched[:req.Limit]
	}
	return &types.SearchResult{Chunks: matched, Total: total}, nil
}

func (s *x6Source) set(id, key string, value any) {
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, row := range s.rows {
		if row["id"] == id {
			row[key] = value
		}
	}
}

func (s *x6Source) remove(id string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.rows = slices.DeleteFunc(s.rows, func(row map[string]any) bool { return row["id"] == id })
}

func x6Rows() []map[string]any {
	return []map[string]any{
		{"id": "s1", "doc_id": x6Doc, "chunk_order_int": 1, "available_int": 1, "content_with_weight": "alpha"},
		{"id": "s2", "doc_id": x6Doc, "chunk_order_int": 2, "available_int": 1, "content_with_weight": "beta"},
		{"id": "s3", "doc_id": x6Doc, "chunk_order_int": 3, "available_int": 1, "content_with_weight": "gamma"},
	}
}

// x6Compile is the compile store: product rows and MAP state rows by id. Every
// call fails once its context is done.
type x6Compile struct {
	engine.DocEngine
	mu           sync.Mutex
	rows         map[string]map[string]any
	inserts      int
	pageInserts  int
	deletes      int
	onProducts   func()
	onInsert     func(ctx context.Context) error
	onDelete     func()
	heldAtDelete []bool
}

func (c *x6Compile) GetType() string { return "elasticsearch" }

func (c *x6Compile) Search(ctx context.Context, req *types.SearchRequest) (*types.SearchResult, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	if _, byID := req.Filter["id"]; !byID && c.onProducts != nil {
		c.onProducts()
		if err := ctx.Err(); err != nil {
			return nil, err
		}
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	var out []map[string]any
	if ids, byID := req.Filter["id"].([]string); byID {
		for _, id := range ids {
			if row, ok := c.rows[id]; ok && row["type_kwd"] == req.Filter["type_kwd"] {
				out = append(out, map[string]any{"id": id, "content_with_weight": row["content_with_weight"]})
			}
		}
		return &types.SearchResult{Chunks: out, Total: int64(len(out))}, nil
	}
	for _, row := range c.rows {
		if row["doc_id"] == x6Doc && (row["type_kwd"] == "wiki_page" || row["type_kwd"] == "wiki_section") {
			cp := make(map[string]any, len(row))
			for k, v := range row {
				cp[k] = v
			}
			out = append(out, cp)
		}
	}
	return &types.SearchResult{Chunks: out, Total: int64(len(out))}, nil
}

func (c *x6Compile) InsertChunks(ctx context.Context, rows []map[string]any, _, _, _ string) ([]string, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	if c.onInsert != nil {
		if err := c.onInsert(ctx); err != nil {
			return nil, err
		}
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	for _, row := range rows {
		c.inserts++
		if row["type_kwd"] == "wiki_page" {
			c.pageInserts++
		}
		c.rows[row["id"].(string)] = row
	}
	return nil, nil
}

func (c *x6Compile) DeleteChunks(ctx context.Context, cond map[string]any, _, _ string) (int64, error) {
	if err := ctx.Err(); err != nil {
		return 0, err
	}
	if c.onDelete != nil {
		c.onDelete()
	}
	c.mu.Lock()
	defer c.mu.Unlock()
	c.deletes++
	var ids []string
	if byID, ok := cond["id"].([]string); ok {
		ids = byID
	} else {
		for id, row := range c.rows {
			if row["type_kwd"] == "wiki_map_active" {
				ids = append(ids, id)
			}
		}
	}
	for _, id := range ids {
		delete(c.rows, id)
	}
	return int64(len(ids)), nil
}

func (c *x6Compile) payload(key string) []byte {
	c.mu.Lock()
	defer c.mu.Unlock()
	if row, ok := c.rows[key]; ok {
		return []byte(row["content_with_weight"].(string))
	}
	return nil
}

func (c *x6Compile) setState(key, payload string) {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.rows[key] = map[string]any{"id": key, "type_kwd": "wiki_map_active", "doc_id": "wiki_map_active:" + x6Doc,
		"kb_id": "dataset", "available_int": 0, "source_doc_ids": []string{x6Doc}, "content_with_weight": payload}
}

// x6Locks is an in-memory run lease: one holder per document.
type x6Locks struct {
	mu        sync.Mutex
	held      map[string]string
	factory   int
	acquires  int
	onAcquire func(n int)
}

type x6Lock struct {
	locks      *x6Locks
	doc, owner string
}

func (l *x6Lock) AcquireWithin(context.Context) (bool, error) {
	l.locks.mu.Lock()
	if _, busy := l.locks.held[l.doc]; busy {
		l.locks.mu.Unlock()
		return false, nil
	}
	l.locks.held[l.doc] = l.owner
	l.locks.acquires++
	n := l.locks.acquires
	hook := l.locks.onAcquire
	l.locks.mu.Unlock()
	if hook != nil {
		hook(n)
	}
	return true, nil
}
func (l *x6Lock) Renew(context.Context) bool { return true }
func (l *x6Lock) Release(context.Context) bool {
	l.locks.mu.Lock()
	defer l.locks.mu.Unlock()
	if l.locks.held[l.doc] == l.owner {
		delete(l.locks.held, l.doc)
	}
	return true
}

func (l *x6Locks) isHeld(doc string) bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	_, held := l.held[doc]
	return held
}

func (l *x6Locks) holdBy(doc, owner string) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.held[doc] = owner
}

// probe reports whether another owner could take the lease now.
func (l *x6Locks) probe(doc string) bool { return !l.isHeld(doc) }

type x6Call struct {
	params, inputs map[string]any
	chunkIDs       []string
	lockFree       bool
}

type x6Opts struct {
	noFork      bool // fork mode off
	noProfile   bool // fork mode on, the dataset has no profile
	binding     map[string]any
	docStatus   string // "" keeps the default
	docConfig   entity.JSONMap
	mixed       bool // add a non-wiki template to the group
	twoWiki     bool // add a second wiki template to the group
	language    string
	rows        []map[string]any
	storedState bool // plant x6OldState under x6Key
}

type x6Fix struct {
	t       *testing.T
	db      *gorm.DB
	src     *x6Source
	cmp     *x6Compile
	locks   *x6Locks
	pub     *dirtyWikiReconcilePublisher
	req     knowledge_compile.WikiDirtyRequest
	calls   []x6Call
	seam    func(f *x6Fix, call x6Call)
	leases  int
	cancel  context.CancelFunc
	cancels int
}

func x6Binding(llm string) map[string]any {
	b := map[string]any{"compilation_template_group_id": x6Group}
	if llm != "" {
		b["llm_id"] = llm
	}
	return b
}

func x6Setup(t *testing.T, o x6Opts) *x6Fix {
	t.Helper()
	if o.noFork {
		forkmodetest.Off(t)
	} else {
		forkmodetest.On(t)
	}
	db, err := gorm.Open(sqlite.Open("file:"+url.QueryEscape(t.Name())+"?mode=memory&cache=shared"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = sqlDB.Close() })
	if err := db.AutoMigrate(&entity.WikiDocumentDirty{}, &entity.Knowledgebase{}, &entity.Document{}, &entity.CompilationTemplate{},
		&entity.CompilationTemplateGroup{}, &entity.ForkDatasetProfile{}, &entity.ForkDocumentConfig{}, &entity.KnowledgeCompileDataset{}); err != nil {
		t.Fatal(err)
	}
	create := func(row any) {
		t.Helper()
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	valid, tenant := string(entity.StatusValid), "tenant"
	create(&entity.WikiDocumentDirty{DocumentID: x6Doc, DatasetID: "dataset", TenantID: "tenant", Revision: 2,
		State: entity.WikiDirtyStateRunning, ClaimOwner: "worker"})
	kb := &entity.Knowledgebase{ID: "dataset", TenantID: "tenant", Name: "ds", EmbdID: x6Embedding, CreatedBy: "owner", Status: &valid}
	if o.language != "" {
		kb.Language = &o.language
	}
	create(kb)
	if o.docConfig == nil {
		o.docConfig = entity.JSONMap{}
	}
	doc := &entity.Document{ID: x6Doc, KbID: "dataset", ParserConfig: o.docConfig}
	if o.docStatus != "" {
		doc.Status = &o.docStatus
	}
	create(doc)
	group := x6Group
	create(&entity.CompilationTemplateGroup{ID: x6Group, TenantID: tenant, Name: "g", Scope: "tenant", Status: &valid})
	wiki := &entity.CompilationTemplate{ID: x6WikiTpl, Name: "wiki", Kind: "wiki", Config: entity.JSONMap{}, GroupID: &group, Status: &valid, TenantID: &tenant}
	ct := int64(100)
	wiki.CreateTime = &ct
	create(wiki)
	if o.mixed {
		graph := &entity.CompilationTemplate{ID: x6GraphTpl, Name: "graph", Kind: "graph", Config: entity.JSONMap{}, GroupID: &group, Status: &valid, TenantID: &tenant}
		ct2 := int64(101)
		graph.CreateTime = &ct2
		create(graph)
	}
	if o.twoWiki {
		second := &entity.CompilationTemplate{ID: x6WikiTpl2, Name: "wiki2", Kind: "wiki", Config: entity.JSONMap{}, GroupID: &group, Status: &valid, TenantID: &tenant}
		ct3 := int64(102)
		second.CreateTime = &ct3
		create(second)
	}
	if !o.noProfile {
		create(&entity.ForkDatasetProfile{KbID: "dataset", Profile: entity.ForkProfileV1, ParserConfig: entity.JSONMap{}})
	}
	if o.binding != nil {
		create(&entity.ForkDocumentConfig{DocID: x6Doc, KbID: "dataset", ParserConfig: entity.JSONMap(o.binding)})
	}

	f := &x6Fix{t: t, db: db, locks: &x6Locks{held: map[string]string{}}, pub: &dirtyWikiReconcilePublisher{},
		req: knowledge_compile.WikiDirtyRequest{TenantID: "tenant", DatasetID: "dataset", DocumentID: x6Doc, Revision: 2, Owner: "worker"}}
	rows := o.rows
	if rows == nil {
		rows = x6Rows()
	}
	f.src = &x6Source{rows: rows}
	f.cmp = &x6Compile{rows: map[string]map[string]any{}}
	f.cmp.onDelete = func() {
		f.cmp.heldAtDelete = append(f.cmp.heldAtDelete, f.locks.isHeld(x6Doc))
	}
	if o.storedState {
		f.cmp.setState(x6Key, x6OldState)
	}

	prevDeps, prevPub := kcWiringDeps, knowledge_compile.DefaultPublisher()
	kcWiringDeps.DB, kcWiringDeps.SourceEngine, kcWiringDeps.Engine = db, f.src, f.cmp
	knowledge_compile.SetScheduler(f.pub)
	prevLocks, prevHold, prevWindow, prevSeam := forkrun.RunLocks, holdDirtyRunLease, wikiDirtyWriteWindow, dirtyWikiCompile
	forkrun.RunLocks = func(docID, owner string) (forkrun.Lock, error) {
		f.locks.mu.Lock()
		f.locks.factory++
		f.locks.mu.Unlock()
		return &x6Lock{locks: f.locks, doc: docID, owner: owner}, nil
	}
	holdDirtyRunLease = func(ctx context.Context, docID, owner string) (context.Context, func(), error) {
		lease, release, err := prevHold(ctx, docID, owner)
		if err != nil {
			return nil, nil, err
		}
		f.leases++
		cctx, cancel := context.WithCancel(lease)
		f.cancel = cancel
		return cctx, func() { cancel(); release() }, nil
	}
	dirtyWikiCompile = func(_ context.Context, params, inputs map[string]any) (map[string]any, error) {
		call := x6Call{params: params, inputs: inputs, lockFree: f.locks.probe(x6Doc)}
		if chunks, ok := inputs["chunks"].([]map[string]any); ok {
			for _, c := range chunks {
				call.chunkIDs = append(call.chunkIDs, c["id"].(string))
			}
		}
		f.calls = append(f.calls, call)
		key := x6Key
		if params["compilation_template_id"] == x6WikiTpl2 {
			key = x6Key2
		}
		base := x6Hash(f.cmp.payload(key))
		if f.seam != nil {
			f.seam(f, call)
		}
		return x6Output(key, base), nil
	}
	t.Cleanup(func() {
		kcWiringDeps = prevDeps
		knowledge_compile.SetScheduler(prevPub)
		forkrun.RunLocks, holdDirtyRunLease, wikiDirtyWriteWindow, dirtyWikiCompile = prevLocks, prevHold, prevWindow, prevSeam
	})
	return f
}

// x6Output is the component output the seam returns: one wiki page and one
// complete active state under x6Key, reporting base as the hash it read.
func x6Output(key, base string) map[string]any {
	return map[string]any{
		"chunks": []any{map[string]any{"id": x6PageID, "slug_kwd": "entity/a", "type_kwd": "wiki_page", "compile_kwd": "wiki",
			"doc_id": x6Doc, "kb_id": "dataset", "content_with_weight": "page body"}},
		"wiki_active_map_states": []map[string]any{{"key": key, "tenant_id": "tenant", "dataset_id": "dataset",
			"document_id": x6Doc, "payload": x6NewState, "base_sha256": base}},
	}
}

func (f *x6Fix) run() error { return compileDirtyWikiDocument(f.t.Context(), f.req) }

// onWindowAcquire runs fn at the second lease acquisition (the write window's;
// the first is the pre-check's), right after the lock is taken.
func (f *x6Fix) onWindowAcquire(fn func()) {
	f.locks.onAcquire = func(n int) {
		if n == 2 {
			fn()
		}
	}
}

// wantWritten asserts the compile reached the store and published once.
func (f *x6Fix) wantWritten() {
	f.t.Helper()
	if f.cmp.pageInserts != 1 || f.pub.calls != 1 {
		f.t.Fatalf("page inserts=%d publishes=%d, want 1 and 1", f.cmp.pageInserts, f.pub.calls)
	}
}

// wantNothingWritten asserts neither an insert, a delete nor a publish.
func (f *x6Fix) wantNothingWritten() {
	f.t.Helper()
	if f.cmp.inserts != 0 || f.cmp.deletes != 0 || f.pub.calls != 0 {
		f.t.Fatalf("inserts=%d deletes=%d publishes=%d, want none", f.cmp.inserts, f.cmp.deletes, f.pub.calls)
	}
}

func (f *x6Fix) wantLeaseFree() {
	f.t.Helper()
	if f.locks.isHeld(x6Doc) {
		f.t.Fatal("the run lease is still held")
	}
}

func (f *x6Fix) bind(config map[string]any) {
	f.t.Helper()
	if err := f.db.Model(&entity.ForkDocumentConfig{}).Where("doc_id = ?", x6Doc).Update("parser_config", entity.JSONMap(config)).Error; err != nil {
		f.t.Fatal(err)
	}
}

func TestRC650X6P1_ForkLoaderSelectionReachesTheCompile(t *testing.T) {
	rows := []map[string]any{
		{"id": "a", "doc_id": x6Doc, "chunk_order_int": 3, "available_int": 1, "content_with_weight": "third"},
		{"id": "b", "doc_id": x6Doc, "chunk_order_int": 1, "content_with_weight": "first"}, // available_int missing
		{"id": "c", "doc_id": x6Doc, "chunk_order_int": 2, "available_int": 0, "content_with_weight": "switched off"},
		{"id": "d", "doc_id": x6Doc, "chunk_order_int": 4, "available_int": 1, "artifact_group_kind": "grp", "content_with_weight": "artifact"},
		{"id": "e", "doc_id": x6Doc, "chunk_order_int": 5, "available_int": 1, "compile_kwd": "wiki", "content_with_weight": "compiled"},
		{"id": "f", "doc_id": x6Doc, "chunk_order_int": 2, "available_int": 1, "content_with_weight": "second"},
	}
	f := x6Setup(t, x6Opts{binding: x6Binding(""), rows: rows, storedState: true})
	if err := f.run(); err != nil {
		t.Fatalf("compileDirtyWikiDocument: %v", err)
	}
	if len(f.calls) != 1 || !reflect.DeepEqual(f.calls[0].chunkIDs, []string{"b", "f", "a"}) {
		t.Fatalf("seam calls %+v, want one call over [b f a]", f.calls)
	}
	f.wantWritten()
	f.wantLeaseFree()
	if got := f.cmp.payload(x6Key); string(got) != x6NewState {
		t.Fatalf("stored state %q, want the compile's", got)
	}
}

func TestRC650X6P3_NonForkDocumentTakesNoLease(t *testing.T) {
	for name, o := range map[string]x6Opts{
		"fork mode on, no profile": {noProfile: true, docConfig: entity.JSONMap{"compilation_template_id": x6WikiTpl}},
		"fork mode off":            {noFork: true, docConfig: entity.JSONMap{"compilation_template_id": x6WikiTpl}},
	} {
		t.Run(name, func(t *testing.T) {
			f := x6Setup(t, o)
			if err := f.run(); err != nil {
				t.Fatalf("compileDirtyWikiDocument: %v", err)
			}
			if f.locks.factory != 0 {
				t.Fatalf("the lock factory was called %d times", f.locks.factory)
			}
			if len(f.calls) != 1 || !reflect.DeepEqual(f.calls[0].params, map[string]any{"compilation_template_id": x6WikiTpl}) {
				t.Fatalf("seam calls %+v, want one with the document's legacy params", f.calls)
			}
			f.wantWritten()
		})
	}
}

func TestRC650X6P3w_ForkParamsAndInputsFollowTheBinding(t *testing.T) {
	f := x6Setup(t, x6Opts{binding: x6Binding("m1"), mixed: true, language: "German",
		docConfig: entity.JSONMap{"compilation_template_id": "legacy-template", "llm_id": "legacy-llm"}})
	if err := f.run(); err != nil {
		t.Fatalf("compileDirtyWikiDocument: %v", err)
	}
	if len(f.calls) != 1 {
		t.Fatalf("seam calls = %d, want 1 (the wiki template only)", len(f.calls))
	}
	if want := map[string]any{"compilation_template_id": x6WikiTpl, "llm_id": "m1"}; !reflect.DeepEqual(f.calls[0].params, want) {
		t.Fatalf("params %v, want %v", f.calls[0].params, want)
	}
	in := f.calls[0].inputs
	if in["wiki_incremental"] != true || in["lang"] != "German" || in["tenant_id"] != "tenant" || in["dataset_id"] != "dataset" ||
		in["kb_id"] != "dataset" || in["doc_id"] != x6Doc {
		t.Fatalf("inputs %v", in)
	}
}

func TestRC650X6P4_RevisionBumpedDuringTheCompileWritesNothing(t *testing.T) {
	f := x6Setup(t, x6Opts{binding: x6Binding("")})
	f.seam = func(f *x6Fix, _ x6Call) {
		if err := f.db.Model(&entity.WikiDocumentDirty{}).Where("document_id = ?", x6Doc).UpdateColumn("revision", 3).Error; err != nil {
			f.t.Fatal(err)
		}
	}
	if err := f.run(); err != nil {
		t.Fatalf("compileDirtyWikiDocument: %v", err)
	}
	if len(f.calls) != 1 {
		t.Fatalf("seam calls = %d, want 1", len(f.calls))
	}
	f.wantNothingWritten()
}

func TestRC650X6P5_LeaseHeldAtThePreCheckSpendsNoCompile(t *testing.T) {
	f := x6Setup(t, x6Opts{binding: x6Binding("")})
	f.locks.holdBy(x6Doc, "run")
	err := f.run()
	if !errors.Is(err, errDirtyRunLeaseHeld) {
		t.Fatalf("error %v, want errDirtyRunLeaseHeld", err)
	}
	if len(f.calls) != 0 {
		t.Fatalf("seam calls = %d, want 0", len(f.calls))
	}
	f.wantNothingWritten()
}

func TestRC650X6P6_LeaseTakenDuringTheCompileRefusesTheWrite(t *testing.T) {
	f := x6Setup(t, x6Opts{binding: x6Binding("")})
	f.seam = func(f *x6Fix, _ x6Call) { f.locks.holdBy(x6Doc, "run") }
	err := f.run()
	if !errors.Is(err, errDirtyRunLeaseHeld) {
		t.Fatalf("error %v, want errDirtyRunLeaseHeld", err)
	}
	if len(f.calls) != 1 {
		t.Fatalf("seam calls = %d, want 1", len(f.calls))
	}
	f.wantNothingWritten()
}

func TestRC650X6P7_SourcesChangedDuringTheCompileAreRefused(t *testing.T) {
	f := x6Setup(t, x6Opts{binding: x6Binding("")})
	f.seam = func(f *x6Fix, _ x6Call) { f.src.set("s2", "content_with_weight", "changed by a run") }
	if err := f.run(); !errors.Is(err, errDirtyInputsChanged) {
		t.Fatalf("error %v, want errDirtyInputsChanged", err)
	}
	if len(f.calls) != 1 {
		t.Fatalf("seam calls = %d, want 1", len(f.calls))
	}
	f.wantNothingWritten()
}

// The window cells change the inputs from the acquire hook of the window's
// lock, after the lock is taken: a re-read before the lock misses the change.
func x6WindowChange(t *testing.T, change func(f *x6Fix)) {
	t.Helper()
	f := x6Setup(t, x6Opts{binding: x6Binding("m1")})
	fired := false
	f.onWindowAcquire(func() { fired = true; change(f) })
	if err := f.run(); !errors.Is(err, errDirtyInputsChanged) {
		t.Fatalf("error %v, want errDirtyInputsChanged", err)
	}
	if !fired || len(f.calls) != 1 {
		t.Fatalf("window hook fired=%t, seam calls=%d", fired, len(f.calls))
	}
	f.wantNothingWritten()
	f.wantLeaseFree()
}

func TestRC650X6P7b_RowRemovedAtTheWindowIsRefused(t *testing.T) {
	x6WindowChange(t, func(f *x6Fix) { f.src.remove("s3") })
}

func TestRC650X6P7c_ContentChangedAtTheWindowIsRefused(t *testing.T) {
	x6WindowChange(t, func(f *x6Fix) { f.src.set("s2", "content_with_weight", "same id, new content") })
}

func TestRC650X6P7d_OrderSwappedAtTheWindowIsRefused(t *testing.T) {
	x6WindowChange(t, func(f *x6Fix) {
		f.src.set("s1", "chunk_order_int", 2)
		f.src.set("s2", "chunk_order_int", 1)
	})
}

func TestRC650X6P7e_LeaseContextCancelledDuringTheReloadFails(t *testing.T) {
	f := x6Setup(t, x6Opts{binding: x6Binding("")})
	cancelled := false
	f.src.onSearch = func(n int) {
		if n >= 2 && f.cancel != nil {
			cancelled = true
			f.cancel()
		}
	}
	if err := f.run(); err == nil {
		t.Fatal("compileDirtyWikiDocument returned nil with the lease context cancelled during the re-load")
	}
	if !cancelled || len(f.calls) != 1 {
		t.Fatalf("cancelled=%t, seam calls=%d", cancelled, len(f.calls))
	}
	f.wantNothingWritten()
}

func TestRC650X6P7f_NoLeaseIsHeldWhileTheCompileRuns(t *testing.T) {
	f := x6Setup(t, x6Opts{binding: x6Binding("")})
	if err := f.run(); err != nil {
		t.Fatalf("compileDirtyWikiDocument: %v", err)
	}
	if len(f.calls) != 1 || !f.calls[0].lockFree {
		t.Fatalf("seam calls %+v, want one with the lease free", f.calls)
	}
	f.wantWritten()
	f.wantLeaseFree()
}

func TestRC650X6P8_LeaseIsHeldThroughThePublish(t *testing.T) {
	f := x6Setup(t, x6Opts{binding: x6Binding("")})
	heldDuringPublish := false
	f.pub.publish = func() error {
		done := make(chan bool, 1)
		go func() { done <- f.locks.probe(x6Doc) }()
		select {
		case free := <-done:
			heldDuringPublish = !free
		case <-time.After(2 * time.Second):
			f.t.Error("the probe of the lease did not return within 2s")
		}
		return nil
	}
	if err := f.run(); err != nil {
		t.Fatalf("compileDirtyWikiDocument: %v", err)
	}
	if !heldDuringPublish {
		t.Fatal("another owner could take the lease during the publish")
	}
	f.wantWritten()
	f.wantLeaseFree()
}

func TestRC650X6P9_WindowDeadlineAndLeaseContextBoundTheWrite(t *testing.T) {
	t.Run("deadline", func(t *testing.T) {
		f := x6Setup(t, x6Opts{binding: x6Binding("")})
		wikiDirtyWriteWindow = time.Millisecond
		f.cmp.onInsert = func(ctx context.Context) error {
			select {
			case <-ctx.Done():
				return ctx.Err()
			case <-time.After(2 * time.Second):
				t.Error("the insert was not bounded by the window deadline")
				return errors.New("x6: the insert ran unbounded")
			}
		}
		if err := f.run(); err == nil {
			t.Fatal("compileDirtyWikiDocument returned nil with an expired window")
		}
		if f.pub.calls != 0 {
			t.Fatalf("publishes = %d, want 0", f.pub.calls)
		}
	})
	t.Run("lease context cancelled", func(t *testing.T) {
		f := x6Setup(t, x6Opts{binding: x6Binding("")})
		fired := false
		f.cmp.onProducts = func() {
			if f.cancel != nil {
				fired = true
				f.cancel()
			}
		}
		if err := f.run(); err == nil {
			t.Fatal("compileDirtyWikiDocument returned nil with the lease context cancelled at the write")
		}
		if !fired || f.pub.calls != 0 || f.cmp.inserts != 0 {
			t.Fatalf("fired=%t publishes=%d inserts=%d", fired, f.pub.calls, f.cmp.inserts)
		}
	})
}

// A full delete runs under the lease: the store double records the lease at each delete.
func x6WantDeleteUnderLease(f *x6Fix) {
	f.t.Helper()
	if f.cmp.deletes == 0 {
		f.t.Fatal("no delete ran")
	}
	for _, held := range f.cmp.heldAtDelete {
		if !held {
			f.t.Fatalf("a delete ran without the run lease: %v", f.cmp.heldAtDelete)
		}
	}
	if f.cmp.pageInserts != 0 {
		f.t.Fatalf("page inserts = %d, want 0", f.cmp.pageInserts)
	}
	if f.pub.calls != 1 {
		f.t.Fatalf("publishes = %d, want 1", f.pub.calls)
	}
}

func x6PlantProducts(f *x6Fix) {
	f.cmp.rows["old-page"] = map[string]any{"id": "old-page", "slug_kwd": "entity/old", "type_kwd": "wiki_page", "compile_kwd": "wiki",
		"doc_id": x6Doc, "kb_id": "dataset", "available_int": 0}
	f.cmp.setState(x6Key, x6OldState)
}

func TestRC650X6P10a_UnboundForkDocumentDeletesUnderTheLease(t *testing.T) {
	f := x6Setup(t, x6Opts{binding: map[string]any{}})
	x6PlantProducts(f)
	if err := f.run(); err != nil {
		t.Fatalf("compileDirtyWikiDocument: %v", err)
	}
	if len(f.calls) != 0 {
		t.Fatalf("seam calls = %d, want 0", len(f.calls))
	}
	x6WantDeleteUnderLease(f)
	f.wantLeaseFree()
}

func TestRC650X6P10b_DisabledForkDocumentDeletesUnderTheLease(t *testing.T) {
	f := x6Setup(t, x6Opts{binding: x6Binding(""), docStatus: "0"})
	x6PlantProducts(f)
	if err := f.run(); err != nil {
		t.Fatalf("compileDirtyWikiDocument: %v", err)
	}
	if len(f.calls) != 0 {
		t.Fatalf("seam calls = %d, want 0", len(f.calls))
	}
	x6WantDeleteUnderLease(f)
	f.wantLeaseFree()
}

func TestRC650X6P10c_BindingGainedAtTheWindowIsRefused(t *testing.T) {
	f := x6Setup(t, x6Opts{binding: map[string]any{}})
	x6PlantProducts(f)
	fired := false
	f.onWindowAcquire(func() { fired = true; f.bind(x6Binding("")) })
	if err := f.run(); !errors.Is(err, errDirtyInputsChanged) {
		t.Fatalf("error %v, want errDirtyInputsChanged", err)
	}
	if !fired || f.cmp.deletes != 0 || f.pub.calls != 0 {
		t.Fatalf("fired=%t deletes=%d publishes=%d", fired, f.cmp.deletes, f.pub.calls)
	}
}

func x6StateChangeCell(t *testing.T, change func(f *x6Fix)) {
	t.Helper()
	f := x6Setup(t, x6Opts{binding: x6Binding(""), storedState: true})
	change(f)
	if err := f.run(); !errors.Is(err, errDirtyInputsChanged) {
		t.Fatalf("error %v, want errDirtyInputsChanged", err)
	}
	if len(f.calls) != 1 {
		t.Fatalf("seam calls = %d, want 1", len(f.calls))
	}
	f.wantNothingWritten()
}

func TestRC650X6P11a_StateReplacedAfterTheCompileReadItIsRefused(t *testing.T) {
	x6StateChangeCell(t, func(f *x6Fix) {
		f.seam = func(f *x6Fix, _ x6Call) { f.cmp.setState(x6Key, `{"plan":[],"chunks":{"run":{}}}`) }
	})
}

func TestRC650X6P11b_StateReplacedAtTheWindowIsRefused(t *testing.T) {
	x6StateChangeCell(t, func(f *x6Fix) {
		f.onWindowAcquire(func() { f.cmp.setState(x6Key, `{"plan":[],"chunks":{"run":{}}}`) })
	})
}

func TestRC650X6P11e_DecoderReadsTheBaseHash(t *testing.T) {
	entry := func(base any) map[string]any {
		m := map[string]any{"key": "k", "tenant_id": "t", "dataset_id": "d", "document_id": "x", "payload": "{}"}
		if base != nil {
			m["base_sha256"] = base
		}
		return m
	}
	for name, tc := range map[string]struct {
		output map[string]any
		want   string
	}{
		"maps":        {map[string]any{"wiki_active_map_states": []map[string]any{entry("abc")}}, "abc"},
		"any":         {map[string]any{"wiki_active_map_states": []any{entry("def")}}, "def"},
		"absent maps": {map[string]any{"wiki_active_map_states": []map[string]any{entry(nil)}}, ""},
		"absent any":  {map[string]any{"wiki_active_map_states": []any{entry(nil)}}, ""},
	} {
		t.Run(name, func(t *testing.T) {
			states, err := wikiActiveStates(tc.output)
			if err != nil || len(states) != 1 {
				t.Fatalf("states %v, err %v", states, err)
			}
			if states[0].BaseSHA256 != tc.want {
				t.Fatalf("BaseSHA256 = %q, want %q", states[0].BaseSHA256, tc.want)
			}
		})
	}
}

func TestRC650X6P12_DocumentDeletedAtTheWindowWritesNothing(t *testing.T) {
	f := x6Setup(t, x6Opts{binding: x6Binding(""), rows: []map[string]any{}})
	x6PlantProducts(f)
	fired := false
	f.onWindowAcquire(func() {
		fired = true
		if err := f.db.Delete(&entity.Document{}, "id = ?", x6Doc).Error; err != nil {
			f.t.Fatal(err)
		}
	})
	if err := f.run(); err != nil {
		t.Fatalf("compileDirtyWikiDocument: %v", err)
	}
	if !fired {
		t.Fatal("window hook did not fire")
	}
	f.wantNothingWritten()
	f.wantLeaseFree()
}

func TestRC650X6P15_LLMChangedAtTheWindowIsRefused(t *testing.T) {
	x6WindowChange(t, func(f *x6Fix) { f.bind(x6Binding("changed-llm")) })
}

func TestRC650X6P16_DocumentMovedAtTheWindowIsDeletedUnderTheLease(t *testing.T) {
	f := x6Setup(t, x6Opts{binding: x6Binding(""), storedState: true})
	x6PlantProducts(f)
	fired := false
	f.onWindowAcquire(func() {
		fired = true
		if err := f.db.Model(&entity.Document{}).Where("id = ?", x6Doc).Update("kb_id", "other-dataset").Error; err != nil {
			f.t.Fatal(err)
		}
	})
	if err := f.run(); err != nil {
		t.Fatalf("compileDirtyWikiDocument: %v", err)
	}
	if !fired || len(f.calls) != 1 {
		t.Fatalf("fired=%t seam calls=%d", fired, len(f.calls))
	}
	x6WantDeleteUnderLease(f)
	f.wantLeaseFree()
}

func TestRC650X6P17_StatusChangedAtTheWindowIsRefused(t *testing.T) {
	x6WindowChange(t, func(f *x6Fix) {
		if err := f.db.Model(&entity.Document{}).Where("id = ?", x6Doc).Update("status", "0").Error; err != nil {
			f.t.Fatal(err)
		}
	})
}

func TestRC650X6P18_EmbeddingModelChangedAtTheWindowIsRefused(t *testing.T) {
	x6WindowChange(t, func(f *x6Fix) {
		if err := f.db.Model(&entity.Knowledgebase{}).Where("id = ?", "dataset").Update("embd_id", "embd-2").Error; err != nil {
			f.t.Fatal(err)
		}
	})
}

// X6P11f: no state was stored when the compile read, so it reports the empty
// hash; a state stored before the window is a change.
func TestRC650X6P11f_StateStoredAfterAnAbsentReadIsRefused(t *testing.T) {
	f := x6Setup(t, x6Opts{binding: x6Binding("")})
	f.onWindowAcquire(func() { f.cmp.setState(x6Key, `{"plan":[],"chunks":{"run":{}}}`) })
	if err := f.run(); !errors.Is(err, errDirtyInputsChanged) {
		t.Fatalf("error %v, want errDirtyInputsChanged", err)
	}
	if len(f.calls) != 1 {
		t.Fatalf("seam calls = %d, want 1", len(f.calls))
	}
	f.wantNothingWritten()
}

// X6P11g: a state was stored and read; it is gone at the window.
func TestRC650X6P11g_StateDeletedAtTheWindowIsRefused(t *testing.T) {
	f := x6Setup(t, x6Opts{binding: x6Binding(""), storedState: true})
	f.onWindowAcquire(func() {
		f.cmp.mu.Lock()
		delete(f.cmp.rows, x6Key)
		f.cmp.mu.Unlock()
	})
	if err := f.run(); !errors.Is(err, errDirtyInputsChanged) {
		t.Fatalf("error %v, want errDirtyInputsChanged", err)
	}
	if len(f.calls) != 1 {
		t.Fatalf("seam calls = %d, want 1", len(f.calls))
	}
	f.wantNothingWritten()
}

// X6P11h: two wiki templates, one state each; only the second key's stored
// state changes at the window.
func TestRC650X6P11h_SecondTemplateStateChangedAtTheWindowIsRefused(t *testing.T) {
	f := x6Setup(t, x6Opts{binding: x6Binding(""), twoWiki: true, storedState: true})
	f.cmp.setState(x6Key2, x6OldState)
	f.onWindowAcquire(func() { f.cmp.setState(x6Key2, `{"plan":[],"chunks":{"run":{}}}`) })
	if err := f.run(); !errors.Is(err, errDirtyInputsChanged) {
		t.Fatalf("error %v, want errDirtyInputsChanged", err)
	}
	if len(f.calls) != 2 {
		t.Fatalf("seam calls = %d, want 2 (one per wiki template)", len(f.calls))
	}
	f.wantNothingWritten()
}
