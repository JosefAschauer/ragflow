package document

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"sort"
	"strings"
	"sync"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
	"ragflow/internal/service"
	"ragflow/internal/storage"

	"gorm.io/gorm"
)

// U1 (RC-649 a0, rc649_fix_design_20261211.md §2.1): the re-parse cleanup
// owns the document's rows. Its order: bump 1, resolve variants, publish
// doc_deleted, compiled pass (delete + verify), the available_int 0 delete,
// chunk images, source delete (+ verify), bump 2, final compiled pass.

// rc649Store is a row-holding store double: Search honours the doc_id filter
// and the availability default (hidden rows only with IncludeUnavailable),
// pages by offset in id order, and DeleteChunks removes what its condition
// names ({id, kb_id}, or every hidden row of {doc_id, kb_id, available_int:
// 0}). Every call lands in log, the order the pins read.
// rc649Log returns a copy of the call log.
func rc649Log(log *[]string) []string {
	rc649Mu.Lock()
	defer rc649Mu.Unlock()
	return slices.Clone(*log)
}

// rc649Mu guards the doubles' rows and the shared call log: the MySQL lock
// pin reads them while the cleanup runs in another goroutine.
var rc649Mu sync.Mutex

type rc649Store struct {
	fakeChatDocEngine
	rows map[string]map[string]any
	log  *[]string
	// stuck maps an id to the number of deletes it survives (-1: every one).
	stuck map[string]int
	// failDelete fails a delete whose condition it returns an error for.
	failDelete func(map[string]any) error
}

func newRC649Store(log *[]string, rows ...map[string]any) *rc649Store {
	s := &rc649Store{rows: map[string]map[string]any{}, log: log, stuck: map[string]int{}}
	for _, row := range rows {
		s.put(row)
	}
	return s
}

func (s *rc649Store) put(row map[string]any) {
	rc649Mu.Lock()
	defer rc649Mu.Unlock()
	if row["doc_id"] == nil {
		row["doc_id"] = "doc-1"
	}
	row["kb_id"] = "kb-1"
	s.rows[row["id"].(string)] = row
}

func rc649Available(row map[string]any) int {
	if v, ok := row["available_int"].(int); ok {
		return v
	}
	return 1
}

func rc649DocIDs(v any) []string {
	switch v := v.(type) {
	case string:
		return []string{v}
	case []string:
		return v
	}
	return nil
}

func (s *rc649Store) ChunkStoreExists(context.Context, string, string) (bool, error) {
	return true, nil
}

func (s *rc649Store) Search(_ context.Context, req *types.SearchRequest) (*types.SearchResult, error) {
	rc649Mu.Lock()
	defer rc649Mu.Unlock()
	kind := "scan"
	switch {
	case slices.Contains(req.SelectFields, "img_id"):
		kind = "images"
	case slices.Contains(req.SelectFields, "compilation_template_kind_kwd"):
		kind = "variants"
	}
	if req.Offset == 0 {
		*s.log = append(*s.log, kind)
	}
	docIDs := rc649DocIDs(req.Filter["doc_id"])
	var ids []string
	for id, row := range s.rows {
		if !slices.Contains(docIDs, row["doc_id"].(string)) {
			continue
		}
		if !req.IncludeUnavailable && rc649Available(row) == 0 {
			continue
		}
		ids = append(ids, id)
	}
	sort.Strings(ids)
	total := int64(len(ids))
	start := min(req.Offset, len(ids))
	end := len(ids)
	if req.Limit > 0 {
		end = min(start+req.Limit, len(ids))
	}
	chunks := make([]map[string]any, 0, end-start)
	for _, id := range ids[start:end] {
		row := make(map[string]any, len(s.rows[id]))
		for k, v := range s.rows[id] {
			row[k] = v
		}
		chunks = append(chunks, row)
	}
	return &types.SearchResult{Chunks: chunks, Total: total}, nil
}

func (s *rc649Store) DeleteChunks(_ context.Context, condition map[string]any, _, datasetID string) (int64, error) {
	rc649Mu.Lock()
	defer rc649Mu.Unlock()
	if datasetID != "kb-1" || condition["kb_id"] != "kb-1" {
		return 0, fmt.Errorf("unscoped delete %v on %s", condition, datasetID)
	}
	if s.failDelete != nil {
		if err := s.failDelete(condition); err != nil {
			*s.log = append(*s.log, "delete failed")
			return 0, err
		}
	}
	if ids, ok := condition["id"].([]string); ok {
		*s.log = append(*s.log, "delete "+strings.Join(ids, ","))
		var n int64
		for _, id := range ids {
			if left := s.stuck[id]; left != 0 {
				if left > 0 {
					s.stuck[id] = left - 1
				}
				continue
			}
			if _, ok := s.rows[id]; ok {
				delete(s.rows, id)
				n++
			}
		}
		return n, nil
	}
	if condition["available_int"] == 0 && condition["doc_id"] != nil && len(condition) == 3 {
		*s.log = append(*s.log, "delete hidden")
		var n int64
		for id, row := range s.rows {
			if row["doc_id"] == condition["doc_id"] && rc649Available(row) == 0 {
				delete(s.rows, id)
				n++
			}
		}
		return n, nil
	}
	return 0, fmt.Errorf("unexpected delete condition %v", condition)
}

func (s *rc649Store) ids() []string {
	rc649Mu.Lock()
	defer rc649Mu.Unlock()
	var out []string
	for id := range s.rows {
		out = append(out, id)
	}
	sort.Strings(out)
	return out
}

// rc649Publisher records the published events in the shared log.
type rc649Publisher struct {
	log    *[]string
	events []string
	err    error
}

func (p *rc649Publisher) Publish(_ context.Context, _, _, docID, eventType string, variants, _ []string) error {
	rc649Mu.Lock()
	defer rc649Mu.Unlock()
	*p.log = append(*p.log, "publish "+eventType)
	if p.err != nil {
		return p.err
	}
	p.events = append(p.events, docID+"/"+eventType+"/"+strings.Join(variants, ","))
	return nil
}

// EnqueueTx gives the double the transactional role of a status toggle (RC-649
// U7c): it ignores the transaction, logs "enqueue <event type>" per entry and
// records the entries like Publish. The returned func is a no-op.
func (p *rc649Publisher) EnqueueTx(_ *gorm.DB, _, _ string, entries []knowledge_compile.BacklogEntry, _ knowledge_compile.EnqueueOptions) (func(), error) {
	rc649Mu.Lock()
	defer rc649Mu.Unlock()
	for _, entry := range entries {
		*p.log = append(*p.log, "enqueue "+entry.EventType)
		if p.err != nil {
			return func() {}, p.err
		}
		p.events = append(p.events, entry.DocID+"/"+entry.EventType+"/"+strings.Join(entry.Variants, ","))
	}
	return func() {}, nil
}

// EnsureScheduled is the scheduling-row half of the transactional role.
func (p *rc649Publisher) EnsureScheduled(context.Context, string, string) error { return nil }

// rc649Bump replaces the cleanup's bump: it records the call, its deadline,
// and runs hook (the n-th call, from 1) when set.
type rc649Bump struct {
	log       *[]string
	calls     int
	deadlines []time.Duration
	hook      func(call int) error
	// honourCtx fails a call whose context is done, as the real bump does.
	honourCtx bool
}

func (b *rc649Bump) install(t *testing.T) {
	t.Helper()
	previous := bumpWikiDirtyRevision
	bumpWikiDirtyRevision = func(ctx context.Context, documentID string) error {
		b.calls++
		*b.log = append(*b.log, "bump "+documentID)
		if deadline, ok := ctx.Deadline(); ok {
			b.deadlines = append(b.deadlines, time.Until(deadline))
		} else {
			b.deadlines = append(b.deadlines, 0)
		}
		if b.honourCtx && ctx.Err() != nil {
			return ctx.Err()
		}
		if b.hook != nil {
			return b.hook(b.calls)
		}
		return nil
	}
	t.Cleanup(func() { bumpWikiDirtyRevision = previous })
}

type rc649Env struct {
	svc   *DocumentService
	doc   *entity.Document
	store *rc649Store
	pub   *rc649Publisher
	bump  *rc649Bump
	log   *[]string
}

// rc649Setup prepares doc-1 in kb-1 with a completed task, the store double
// holding rows, a recording publisher and a recording bump.
func rc649Setup(t *testing.T, rows ...map[string]any) *rc649Env {
	t.Helper()
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertTestKB(t, "kb-1", "tenant-1", 1, 10, 5)
	insertTestDoc(t, "doc-1", "kb-1", 10, 5)
	insertTestIngestionTaskWithStatus(t, "task-1", "user-1", "doc-1", "kb-1", common.COMPLETED)
	log := &[]string{}
	env := &rc649Env{log: log, store: newRC649Store(log, rows...), pub: &rc649Publisher{log: log}, bump: &rc649Bump{log: log}}
	previous := knowledge_compile.DefaultPublisher()
	knowledge_compile.SetScheduler(env.pub)
	t.Cleanup(func() { knowledge_compile.SetScheduler(previous) })
	env.bump.install(t)
	env.svc = testDocumentService(t)
	env.svc.docEngine = env.store
	doc, err := dao.NewDocumentDAO().GetByID(t.Context(), db, "doc-1")
	if err != nil {
		t.Fatalf("get doc: %v", err)
	}
	env.doc = doc
	return env
}

func (e *rc649Env) clear(t *testing.T) error {
	t.Helper()
	return e.svc.clearParseResults(t.Context(), e.doc, "tenant-1", taskTerminalMessageSuperseded, nil)
}

// The rows of a compiled document: a visible tree row, a hidden wiki staging
// row, a TOC row, two source chunks (one with an image).
func rc649Compiled() map[string]any {
	return map[string]any{"id": "c-tree", "compile_kwd": "tree", "available_int": 1}
}
func rc649Staging() map[string]any {
	return map[string]any{"id": "c-wiki", "compile_kwd": "wiki", "type_kwd": "wiki_page", "available_int": 0}
}
func rc649TOC() map[string]any {
	return map[string]any{"id": "toc", "toc_kwd": "toc", "available_int": 0}
}
func rc649Source(id string) map[string]any {
	return map[string]any{"id": id, "img_id": "kb-1-" + id}
}
func rc649Nav() map[string]any {
	return map[string]any{"id": "nav", "compile_kwd": "wiki", "type_kwd": "nav_doc", "available_int": 0}
}

// R8d (+ R8e on the same fixture): the recorded order of one cleanup. The bump
// seam inserts a compiled row of the document when bump 2 is called (the
// between-bumps worker's accepted write); the final pass removes it. Each
// bump runs on its own 15 s deadline.
func TestRC649R8dCleanupOrder(t *testing.T) {
	env := rc649Setup(t, rc649Compiled(), rc649Staging(), rc649TOC(), rc649Source("s-1"), rc649Source("s-2"),
		// A legacy compiled row (type_kwd only) goes with the compiled pass,
		// not with the sources.
		map[string]any{"id": "c-legacy", "type_kwd": "wiki_section", "available_int": 1})
	// The navigation row in the shape the nav service writes (hidden): never
	// among the compiled-pass delete ids, removed by the available_int 0 delete.
	env.store.put(rc649Nav())
	imageStore := newFakeUploadStorage()
	factory := storage.GetStorageFactory()
	previousStore := factory.GetStorage()
	factory.SetStorage(imageStore)
	t.Cleanup(func() { factory.SetStorage(previousStore) })
	env.bump.hook = func(call int) error {
		if call == 2 {
			env.store.put(map[string]any{"id": "c-late", "compile_kwd": "wiki", "type_kwd": "wiki_page", "available_int": 0})
		}
		return nil
	}
	if err := env.clear(t); err != nil {
		t.Fatalf("clearParseResults: %v", err)
	}
	want := []string{
		"bump doc-1",
		"variants", "publish doc_deleted",
		"scan", "delete c-legacy,c-tree,c-wiki", "scan",
		"delete hidden",
		"images",
		"scan", "delete s-1,s-2", "scan",
		"bump doc-1",
		"scan", "delete c-late", "scan",
	}
	if !slices.Equal(*env.log, want) {
		t.Errorf("cleanup order\n got %q\nwant %q", *env.log, want)
	}
	if got := env.store.ids(); len(got) != 0 {
		t.Errorf("rows left = %v, want none (the navigation row included)", got)
	}
	for i, left := range env.bump.deadlines {
		if left <= 14*time.Second || left > wikiDirtyBumpTimeout {
			t.Errorf("bump %d deadline in %v, want within (14s, 15s]", i+1, left)
		}
	}
}

// R1b: a source-only document (no variants) publishes nothing and still
// loses every row.
func TestRC649R1bSourceOnlyDocumentLosesItsChunks(t *testing.T) {
	env := rc649Setup(t, rc649Source("s-1"), rc649Source("s-2"), rc649TOC())
	if err := env.clear(t); err != nil {
		t.Fatalf("clearParseResults: %v", err)
	}
	if left := env.store.ids(); len(left) != 0 || len(env.pub.events) != 0 || slices.Contains(*env.log, "publish doc_deleted") {
		t.Errorf("rows left %v, events %v; want none and no publish", left, env.pub.events)
	}
}

// R3 + R3b: the compiled-row delete fails; the error returns after the
// retraction was enqueued and before the sources were touched. The retry
// publishes again and removes every row.
func TestRC649R3CompiledDeleteFailureAfterPublishThenRetry(t *testing.T) {
	env := rc649Setup(t, rc649Compiled(), rc649Source("s-1"))
	failure := errors.New("injected compiled delete failure")
	env.store.failDelete = func(condition map[string]any) error {
		if ids, ok := condition["id"].([]string); ok && slices.Contains(ids, "c-tree") {
			return failure
		}
		return nil
	}
	err := env.clear(t)
	if !errors.Is(err, failure) {
		t.Fatalf("clearParseResults = %v, want %v", err, failure)
	}
	if !slices.Equal(env.pub.events, []string{"doc-1/doc_deleted/tree"}) || env.store.rows["s-1"] == nil || env.store.rows["c-tree"] == nil {
		t.Errorf("after the failure: events %v, rows %v; want one doc_deleted and every row kept", env.pub.events, env.store.ids())
	}
	env.store.failDelete = nil
	if err := env.clear(t); err != nil {
		t.Fatalf("retry: %v", err)
	}
	if !slices.Equal(env.pub.events, []string{"doc-1/doc_deleted/tree", "doc-1/doc_deleted/tree"}) || len(env.store.ids()) != 0 {
		t.Errorf("after the retry: events %v, rows %v; want two doc_deleted and no row", env.pub.events, env.store.ids())
	}
}

// R5: a compiled row survives every delete pass; the error names the
// document and is ROWS-REMAIN, and the source chunks are untouched.
func TestRC649R5CompiledVerifyFails(t *testing.T) {
	env := rc649Setup(t, rc649Compiled(), rc649Source("s-1"))
	env.store.stuck["c-tree"] = -1
	err := env.clear(t)
	if !errors.Is(err, errCompiledRowsRemain) || !strings.Contains(err.Error(), "doc-1") {
		t.Fatalf("clearParseResults = %v, want ROWS-REMAIN naming doc-1", err)
	}
	if env.store.rows["s-1"] == nil || env.bump.calls != 1 {
		t.Errorf("source row kept %v, bumps %d; want the source untouched and no second bump", env.store.rows["s-1"] != nil, env.bump.calls)
	}
}

// R8c: bump 1 fails; nothing reached the store or the publisher.
func TestRC649R8cFirstBumpFailureChangesNothing(t *testing.T) {
	env := rc649Setup(t, rc649Compiled(), rc649Source("s-1"))
	failure := errors.New("injected bump failure")
	env.bump.hook = func(int) error { return failure }
	if err := env.clear(t); !errors.Is(err, failure) {
		t.Fatalf("clearParseResults = %v, want %v", err, failure)
	}
	if !slices.Equal(*env.log, []string{"bump doc-1"}) || len(env.store.ids()) != 2 {
		t.Errorf("calls %q, rows %v; want only the bump and every row kept", *env.log, env.store.ids())
	}
	if task, err := env.svc.ingestionTaskDAO.GetByDocumentID(t.Context(), dao.DB, "doc-1"); err != nil || task == nil {
		t.Errorf("ingestion task after a refused clear = %+v (err %v), want it kept", task, err)
	}
}

// R8f: bump 2 fails (FINAL-BUMP-FAILED): the error returns after the source
// delete, the retraction is enqueued, the final pass did not run; a retry
// completes and no compiled row is left.
func TestRC649R8fFinalBumpFailure(t *testing.T) {
	env := rc649Setup(t, rc649Compiled(), rc649Source("s-1"))
	failure := errors.New("injected final bump failure")
	env.bump.hook = func(call int) error {
		if call == 2 {
			// A between-bumps worker's write lands, then the bump fails.
			env.store.put(map[string]any{"id": "c-late", "compile_kwd": "wiki", "type_kwd": "wiki_page", "available_int": 0})
			return failure
		}
		return nil
	}
	if err := env.clear(t); !errors.Is(err, failure) {
		t.Fatalf("clearParseResults = %v, want %v", err, failure)
	}
	if env.store.rows["s-1"] != nil || env.store.rows["c-late"] == nil || len(env.pub.events) == 0 {
		t.Errorf("rows %v, events %v; want the source gone, the late row kept (no final pass) and doc_deleted enqueued",
			env.store.ids(), env.pub.events)
	}
	if last := (*env.log)[len(*env.log)-1]; last != "bump doc-1" {
		t.Errorf("last call = %q, want the failed bump", last)
	}
	env.bump.hook = nil
	if err := env.clear(t); err != nil {
		t.Fatalf("retry: %v", err)
	}
	if left := env.store.ids(); len(left) != 0 {
		t.Errorf("rows after the retry = %v, want none", left)
	}
}

// R8i: (i) a source row survives the first source-delete pass; the next pass
// removes it and bump 2 runs. (ii) it survives every pass: SOURCES-REMAIN,
// bump 2 not called.
func TestRC649R8iSourceVerify(t *testing.T) {
	t.Run("i one pass skipped", func(t *testing.T) {
		env := rc649Setup(t, rc649Compiled(), rc649Source("s-1"), rc649Source("s-2"))
		env.store.stuck["s-2"] = 1
		if err := env.clear(t); err != nil {
			t.Fatalf("clearParseResults: %v", err)
		}
		if left := env.store.ids(); len(left) != 0 || env.bump.calls != 2 {
			t.Errorf("rows %v, bumps %d; want none and two bumps", left, env.bump.calls)
		}
	})
	t.Run("ii every pass", func(t *testing.T) {
		env := rc649Setup(t, rc649Compiled(), rc649Source("s-1"))
		env.store.stuck["s-1"] = -1
		err := env.clear(t)
		if !errors.Is(err, errSourceRowsRemain) || !strings.Contains(err.Error(), "doc-1") {
			t.Fatalf("clearParseResults = %v, want SOURCES-REMAIN naming doc-1", err)
		}
		if env.bump.calls != 1 {
			t.Errorf("bumps = %d, want 1 (bump 2 not called after a failed source verify)", env.bump.calls)
		}
	})
}

// R9 (GUARD, behaviour record of candidate C3): a document whose only
// products are legacy rows (type_kwd only) loses them, and no doc_deleted is
// published, since no variant resolves from them. The assertion flips when
// C3 is fixed.
func TestRC649R9LegacyRowsDeletedWithoutEvent(t *testing.T) {
	env := rc649Setup(t, map[string]any{"id": "legacy", "type_kwd": "wiki_page", "available_int": 1}, rc649Source("s-1"))
	if err := env.clear(t); err != nil {
		t.Fatalf("clearParseResults: %v", err)
	}
	if left := env.store.ids(); len(left) != 0 || len(env.pub.events) != 0 {
		t.Errorf("rows %v, events %v; want none and no event", left, env.pub.events)
	}
}

// R7 (GUARD): document delete keeps its unfiltered {doc_id} delete; since the
// U1 review r1 fold it runs twice, around bump 2. The doc_deleted no longer
// comes from deleteDocEngineData on success: it commits with the row delete
// (RC-649 U7d).
func TestRC649R7DocumentDeleteKeepsItsDocIDDelete(t *testing.T) {
	env := rc649Setup(t)
	engine := &rc649DocDeleteEngine{rc649Store: env.store, log: env.log}
	env.svc.docEngine = engine
	if err := env.svc.deleteDocEngineData(t.Context(), "doc-1", "tenant-1", "kb-1", []string{"wiki"}, nil); err != nil {
		t.Fatalf("deleteDocEngineData: %v", err)
	}
	want := []string{"bump doc-1", "delete map[doc_id:doc-1]", "bump doc-1", "delete map[doc_id:doc-1]"}
	if !slices.Equal(*env.log, want) || len(env.pub.events) != 0 {
		t.Errorf("calls %q, events %v; want %q and no event", *env.log, env.pub.events, want)
	}
}

// rc649DocDeleteEngine is the row-holding store under a document delete: its
// {doc_id} delete removes every row of the document (hidden ones included)
// and records the condition; failSweep fails the n-th such delete (from 1).
// The metadata delete is recorded too. A cancelled context fails both, as a
// real engine call does.
type rc649DocDeleteEngine struct {
	*rc649Store
	log       *[]string
	sweeps    int
	failSweep func(call int) error
}

func (e *rc649DocDeleteEngine) DeleteChunks(ctx context.Context, condition map[string]any, _, datasetID string) (int64, error) {
	rc649Mu.Lock()
	defer rc649Mu.Unlock()
	e.sweeps++
	*e.log = append(*e.log, fmt.Sprintf("delete %v", condition))
	if err := ctx.Err(); err != nil {
		return 0, err
	}
	if e.failSweep != nil {
		if err := e.failSweep(e.sweeps); err != nil {
			return 0, err
		}
	}
	docID, ok := condition["doc_id"].(string)
	if !ok || len(condition) != 1 || datasetID != "kb-1" {
		return 0, fmt.Errorf("unexpected document delete %v on %s", condition, datasetID)
	}
	var n int64
	for id, row := range e.rows {
		if row["doc_id"] == docID {
			delete(e.rows, id)
			n++
		}
	}
	return n, nil
}

func (e *rc649DocDeleteEngine) DeleteMetadata(ctx context.Context, _ map[string]any, _ string) (int64, error) {
	rc649Mu.Lock()
	defer rc649Mu.Unlock()
	*e.log = append(*e.log, "metadata")
	return 1, ctx.Err()
}

// rc649DocDeleteSetup is rc649Setup with the document-delete store holding a
// compiled tree row, a hidden Wiki staging row and a source chunk of doc-1,
// and a metadata service on that store.
func rc649DocDeleteSetup(t *testing.T) (*rc649Env, *rc649DocDeleteEngine) {
	t.Helper()
	env := rc649Setup(t, rc649Compiled(), rc649Staging(), rc649Source("s-1"))
	engine := &rc649DocDeleteEngine{rc649Store: env.store, log: env.log}
	env.svc.docEngine = engine
	env.svc.metadataSvc = service.NewMetadataServiceForTest(dao.NewKnowledgebaseDAO(), engine)
	return env, engine
}

func rc649DocRowKept(t *testing.T) bool {
	t.Helper()
	_, err := dao.NewDocumentDAO().GetByID(t.Context(), dao.DB, "doc-1")
	return err == nil
}

// F1a (U1 review r1 fold, document delete): the recorded order B1 < S < B2 <
// S2 < metadata < D. A dirty compile's accepted write that lands at bump 2
// (between the sweeps) is removed by the final sweep, before D; D commits with
// the document row delete (RC-649 U7d).
func TestRC649F1aDocumentDeleteOrder(t *testing.T) {
	env, _ := rc649DocDeleteSetup(t)
	env.bump.hook = func(call int) error {
		if call == 2 {
			env.store.put(map[string]any{"id": "c-late", "compile_kwd": "wiki", "type_kwd": "wiki_page", "available_int": 0})
		}
		return nil
	}
	if err := env.svc.deleteDocumentFull(t.Context(), "doc-1"); err != nil {
		t.Fatalf("deleteDocumentFull: %v", err)
	}
	want := []string{
		"variants",
		"bump doc-1", "delete map[doc_id:doc-1]",
		"bump doc-1", "delete map[doc_id:doc-1]",
		"metadata", "enqueue doc_deleted",
	}
	if !slices.Equal(*env.log, want) {
		t.Errorf("delete order\n got %q\nwant %q", *env.log, want)
	}
	if left := env.store.ids(); len(left) != 0 || rc649DocRowKept(t) {
		t.Errorf("rows left %v, document row kept %v; want none and the row deleted", left, rc649DocRowKept(t))
	}
	if !slices.Equal(env.pub.events, []string{"doc-1/doc_deleted/tree,wiki"}) {
		t.Errorf("events %v, want one doc_deleted with the resolved variants", env.pub.events)
	}
	for i, left := range env.bump.deadlines {
		if left <= 14*time.Second || left > wikiDirtyBumpTimeout {
			t.Errorf("bump %d deadline in %v, want within (14s, 15s]", i+1, left)
		}
	}
}

// F1b (U1 review r1 fold, document delete failure states). (i) B1 fails: no
// engine delete, no publish, the error returns and the row stays. (ii) B2
// fails and (iii) the final sweep fails: D is attempted once, after the failed
// step, the error returns, the metadata delete does not run and the document
// row stays. (iv) The first sweep fails (both attempts): no bump 2, no final
// sweep, no publish; the error returns and the row stays. (v) D fails on the
// success path: the row delete rolls back with it (DELETE-ENQUEUE-FAILED), the
// best effort fails too and the row stays (RC-649 U7d).
func TestRC649F1bDocumentDeleteFailureStates(t *testing.T) {
	failure := errors.New("injected failure")
	t.Run("iv sweep", func(t *testing.T) {
		env, engine := rc649DocDeleteSetup(t)
		engine.failSweep = func(int) error { return failure }
		if err := env.svc.deleteDocumentFull(t.Context(), "doc-1"); !errors.Is(err, failure) {
			t.Fatalf("deleteDocumentFull = %v, want %v", err, failure)
		}
		want := []string{"variants", "bump doc-1", "delete map[doc_id:doc-1]", "delete map[doc_id:doc-1]"}
		if !slices.Equal(*env.log, want) || !rc649DocRowKept(t) {
			t.Errorf("calls %q, document row kept %v; want %q and the row kept", *env.log, rc649DocRowKept(t), want)
		}
	})
	t.Run("v enqueue", func(t *testing.T) {
		env, _ := rc649DocDeleteSetup(t)
		env.pub.err = failure
		err := env.svc.deleteDocumentFull(t.Context(), "doc-1")
		if err == nil || !strings.Contains(err.Error(), "DELETE-ENQUEUE-FAILED") {
			t.Fatalf("deleteDocumentFull = %v, want DELETE-ENQUEUE-FAILED (the doc_deleted rolls the row delete back)", err)
		}
		// The transaction's enqueue and the best effort on its own transaction.
		want := []string{
			"variants",
			"bump doc-1", "delete map[doc_id:doc-1]",
			"bump doc-1", "delete map[doc_id:doc-1]",
			"metadata", "enqueue doc_deleted", "enqueue doc_deleted",
		}
		if !slices.Equal(*env.log, want) || !rc649DocRowKept(t) {
			t.Errorf("calls %q, document row kept %v; want %q and the row kept", *env.log, rc649DocRowKept(t), want)
		}
	})
	t.Run("i bump 1", func(t *testing.T) {
		env, _ := rc649DocDeleteSetup(t)
		env.bump.hook = func(int) error { return failure }
		if err := env.svc.deleteDocumentFull(t.Context(), "doc-1"); !errors.Is(err, failure) {
			t.Fatalf("deleteDocumentFull = %v, want %v", err, failure)
		}
		if want := []string{"variants", "bump doc-1"}; !slices.Equal(*env.log, want) {
			t.Errorf("calls %q, want %q", *env.log, want)
		}
		if left := env.store.ids(); len(left) != 3 || !rc649DocRowKept(t) {
			t.Errorf("rows %v, document row kept %v; want every row and the document row kept", left, rc649DocRowKept(t))
		}
	})
	for _, tc := range []struct {
		name  string
		bump  func(int) error
		sweep func(int) error
	}{
		{name: "ii bump 2", bump: func(call int) error {
			if call == 2 {
				return failure
			}
			return nil
		}},
		// Sweep calls: 1 is S; 2 and 3 are S2 and its retry.
		{name: "iii final sweep", sweep: func(call int) error {
			if call >= 2 {
				return failure
			}
			return nil
		}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			env, engine := rc649DocDeleteSetup(t)
			env.bump.hook = tc.bump
			engine.failSweep = tc.sweep
			if err := env.svc.deleteDocumentFull(t.Context(), "doc-1"); !errors.Is(err, failure) {
				t.Fatalf("deleteDocumentFull = %v, want %v", err, failure)
			}
			log := *env.log
			if n := slices.Index(log, "enqueue doc_deleted"); n < 0 || slices.Contains(log[n+1:], "enqueue doc_deleted") ||
				slices.Contains(log, "metadata") || len(env.pub.events) != 1 {
				t.Errorf("calls %q, events %v; want doc_deleted attempted once and no metadata delete", log, env.pub.events)
			}
			if log[len(log)-1] != "enqueue doc_deleted" {
				t.Errorf("last call %q, want the doc_deleted after the failed fence step", log[len(log)-1])
			}
			if !rc649DocRowKept(t) {
				t.Error("document row deleted, want it kept for the retry")
			}
		})
	}
}

// F1d (U1 review r1 fold): a client cancel after the sweep does not leave the
// fence half done: bump 2, the final sweep and D run detached from the
// request.
func TestRC649F1dFenceRunsDetachedAfterTheSweep(t *testing.T) {
	env, engine := rc649DocDeleteSetup(t)
	env.svc.metadataSvc = nil
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()
	engine.failSweep = func(call int) error {
		if call == 1 {
			// The client goes away once the sweep has removed the rows.
			cancel()
		}
		return nil
	}
	env.bump.honourCtx = true
	if err := env.svc.deleteDocEngineData(ctx, "doc-1", "tenant-1", "kb-1", []string{"tree"}, nil); err != nil {
		t.Fatalf("deleteDocEngineData = %v, want nil (the fence detached from the request)", err)
	}
	want := []string{"bump doc-1", "delete map[doc_id:doc-1]", "bump doc-1", "delete map[doc_id:doc-1]"}
	if !slices.Equal(*env.log, want) || len(env.pub.events) != 0 {
		t.Errorf("calls %q, events %v; want %q and no event (D commits with the row delete)", *env.log, env.pub.events, want)
	}
}
