package document

import (
	"context"
	"errors"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/forksettings"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/service"

	"gorm.io/gorm"
)

// Register RC-120: a document PATCH whose reset fails is completed by the
// same PATCH retried. The reset runs before the PATCH's writes, so a failed
// reset leaves the config the retry plans the same reset from; meta_fields
// and the rename follow the resets, so the purge cannot delete them (RC-121).

// TestForkPatchConfigResetRefusedOnceThenRetryEndsReset pins a
// config-triggered reset (ocr_override) refused at the visual-graph fence:
// nothing is written (row, document, task, counters), and the same PATCH
// with the fence free resets the document and stores the override.
func TestForkPatchConfigResetRefusedOnceThenRetryEndsReset(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	fence := useHeldVGFence(t, f.db, f.store)

	_, err := f.forkPatch(forkResetBody)
	if r := forkRouteError(t, err); r.Code != common.CodeDataError || !strings.Contains(r.Message, forkrun.ErrLeaseUnavailable.Error()) {
		t.Fatalf("answer = %+v; want 102 carrying the fence's refusal", r)
	}
	if got := f.forkRow(); got != `{"chunk_token_num":7}` {
		t.Fatalf("row = %s; want it unchanged after the refused reset", got)
	}
	if doc := f.docRow(); doc.ChunkNum != 10 || doc.Progress != 1 || len(f.taskRows()) != 1 {
		t.Fatalf("document %+v, tasks %v; want it untouched", doc, f.taskRows())
	}
	if fence.raised != 1 || fence.lowered != 1 || f.locks.heldCount() != 0 {
		t.Fatalf("bump-pending raised %d, lowered %d, leases left %v; want 1, 1, none", fence.raised, fence.lowered, f.locks.held)
	}

	fence.held = false
	if _, err := f.forkPatch(forkResetBody); err != nil {
		t.Fatalf("retry with the fence free = %v; want the reset", err)
	}
	if doc := f.docRow(); doc.ChunkNum != 0 || doc.Progress != 0 || len(f.taskRows()) != 0 {
		t.Fatalf("document %+v, tasks %v; want it reset", doc, f.taskRows())
	}
	if kb := f.kbRow(); kb.ChunkNum != 0 || kb.TokenNum != 0 {
		t.Fatalf("dataset counters = %d/%d; want the document's released", kb.TokenNum, kb.ChunkNum)
	}
	if got := f.forkRow(); !strings.Contains(got, `"scan_policy":"force"`) {
		t.Fatalf("row = %s; want the override stored", got)
	}
	if fence.raised != 2 || fence.lowered != 2 || f.locks.heldCount() != 0 {
		t.Fatalf("bump-pending raised %d, lowered %d, leases left %v; want 2, 2, none", fence.raised, fence.lowered, f.locks.held)
	}
}

// TestForkPatchMetaFieldsSurviveTheReset pins RC-121 on the lab: a PATCH with
// meta_fields and a config-triggered reset keeps the meta_fields, though the
// purge deletes the document's metadata record (the fixture's purger deletes
// {"id": docID} from the metadata store the PATCH writes, as
// forkrun.EnginePurger does).
func TestForkPatchMetaFieldsSurviveTheReset(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	engine := newMetadataDocEngine(map[string]map[string]interface{}{"doc-1": {"old": "x"}}, map[string]string{"doc-1": "kb-1"})
	f.svc.docEngine = engine
	f.svc.metadataSvc = service.NewMetadataServiceForTest(dao.NewKnowledgebaseDAO(), engine)
	f.purger.onPurge = func(docID string) {
		if _, err := engine.DeleteMetadata(t.Context(), map[string]interface{}{"id": docID}, "tenant-1"); err != nil {
			t.Fatal(err)
		}
	}
	resp, err := f.forkPatch(`{"meta_fields":{"a":"b"},"parser_config":{"ocr_override":{"scan_policy":"force"}}}`)
	if err != nil {
		t.Fatalf("PATCH = %v", err)
	}
	if len(f.purger.docs) != 1 || f.docRow().ChunkNum != 0 {
		t.Fatalf("purges %v, document %+v; want the reset", f.purger.docs, f.docRow())
	}
	meta, err := f.svc.GetDocumentMetadataByID(t.Context(), "doc-1")
	if err != nil || len(meta) != 1 || meta["a"] != "b" {
		t.Fatalf("metadata = %v, %v; want {a: b}", meta, err)
	}
	if len(resp.MetaFields) != 1 || resp.MetaFields["a"] != "b" {
		t.Fatalf("answer meta_fields = %v; want {a: b}", resp.MetaFields)
	}
}

// TestForkPatchConfigWriteFailureAfterTheResetConverges pins a config write
// that fails after a completed reset: the PATCH answers the error with the
// document reset and the row unchanged, and the same PATCH retried re-plans
// the reset (the row still lacks the override), resets the reset document
// again (zero counters released) and writes the override.
func TestForkPatchConfigWriteFailureAfterTheResetConverges(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	injected := errors.New("injected fork_document_config write failure")
	failed := false
	f.hook("update", func(tx *gorm.DB) {
		if !failed && tx.Statement.Table == "fork_document_config" {
			failed = true
			_ = tx.AddError(injected)
		}
	})

	_, err := f.forkPatch(forkResetBody)
	if r := forkRouteError(t, err); r.Code != common.CodeDataError || !strings.Contains(r.Message, injected.Error()) {
		t.Fatalf("answer = %+v; want 102 carrying the write failure", r)
	}
	if !failed {
		t.Fatal("the write failure was not injected")
	}
	if doc := f.docRow(); doc.ChunkNum != 0 || doc.Progress != 0 || len(f.taskRows()) != 0 {
		t.Fatalf("document %+v, tasks %v; want it reset", doc, f.taskRows())
	}
	if got := f.forkRow(); got != `{"chunk_token_num":7}` {
		t.Fatalf("row = %s; want it unchanged", got)
	}

	if _, err := f.forkPatch(forkResetBody); err != nil {
		t.Fatalf("retry = %v; want the reset and the write", err)
	}
	if got := f.forkRow(); !strings.Contains(got, `"scan_policy":"force"`) {
		t.Fatalf("row = %s; want the override stored", got)
	}
	if len(f.purger.docs) != 2 {
		t.Fatalf("purges %v; want one per attempt", f.purger.docs)
	}
	if doc, kb := f.docRow(), f.kbRow(); doc.ChunkNum != 0 || doc.TokenNum != 0 || kb.ChunkNum != 0 || kb.TokenNum != 0 {
		t.Fatalf("document %d/%d, dataset %d/%d; want all zero", doc.TokenNum, doc.ChunkNum, kb.TokenNum, kb.ChunkNum)
	}
}

// TestForkPatchWritesStopWithALostLease pins design G4: after a reset the
// PATCH's writes (the config, meta_fields) run on the run lease's context, so
// a lease lost after the reset stops them: the row and the metadata stay.
func TestForkPatchWritesStopWithALostLease(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	engine := newMetadataDocEngine(map[string]map[string]interface{}{"doc-1": {"old": "x"}}, map[string]string{"doc-1": "kb-1"})
	f.svc.docEngine = engine
	f.svc.metadataSvc = service.NewMetadataServiceForTest(dao.NewKnowledgebaseDAO(), engine)
	kb, doc := f.kbRow(), f.docRow()
	leaseCtx, lose := context.WithCancel(t.Context())
	defer lose()
	guard, err := forkrun.HoldGuard(leaseCtx, f.purger, []forkrun.Target{{TenantID: "tenant-1", KbID: "kb-1", DocID: "doc-1"}})
	if err != nil {
		t.Fatal(err)
	}
	defer guard.Release()
	lose()
	e := &forkPatchEffects{s: f.svc, ctx: t.Context(), kb: kb, doc: doc, guard: guard, checked: true,
		writeMeta: true, meta: map[string]any{"a": "b"}}
	if err := e.BeforeWrites(); !errors.Is(err, context.Canceled) {
		t.Fatalf("BeforeWrites = %v; want the lost lease's cancellation", err)
	}
	if err := e.WriteParserConfig(forksettings.ConfigWrite{Config: map[string]any{"chunk_token_num": 9}}); !errors.Is(err, context.Canceled) {
		t.Fatalf("WriteParserConfig = %v; want the lost lease's cancellation", err)
	}
	if got := f.forkRow(); got != `{"chunk_token_num":7}` {
		t.Fatalf("row = %s; want it unchanged", got)
	}
	if meta := engine.records["doc-1"]; len(meta) != 1 || meta["old"] != "x" {
		t.Fatalf("metadata = %v; want it unchanged", meta)
	}
}

// TestForkPatchRenameFollowsTheReset pins a rename with a config-triggered
// reset: the document is reset, then renamed (BeforeWrites), and the row
// holds the override.
func TestForkPatchRenameFollowsTheReset(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	if _, err := f.forkPatch(`{"name":"renamed.pdf","parser_config":{"ocr_override":{"scan_policy":"force"}}}`); err != nil {
		t.Fatalf("PATCH = %v", err)
	}
	if doc := f.docRow(); doc.Name == nil || *doc.Name != "renamed.pdf" || doc.ChunkNum != 0 || len(f.purger.docs) != 1 {
		t.Fatalf("document %+v, purges %v; want it reset and renamed", doc, f.purger.docs)
	}
	if got := f.forkRow(); !strings.Contains(got, `"scan_policy":"force"`) {
		t.Fatalf("row = %s; want the override stored", got)
	}
}

// TestForkPatchMethodSwitchFailingAfterTheResetIsReplanned pins the reset's
// parser written last (commitReset): a method switch with a parser_config
// whose config write fails after a completed reset leaves the document reset
// with its old parser, so the same PATCH retried plans the reset again (the
// run lease, the admission, the purge) and ends with the new parser and
// config.
func TestForkPatchMethodSwitchFailingAfterTheResetIsReplanned(t *testing.T) {
	const body = `{"chunk_method":"book","parser_config":{"chunk_token_num":9}}`
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	injected := errors.New("injected fork_document_config write failure")
	failed := false
	f.hook("update", func(tx *gorm.DB) {
		if !failed && tx.Statement.Table == "fork_document_config" {
			failed = true
			_ = tx.AddError(injected)
		}
	})

	_, err := f.forkPatch(body)
	if r := forkRouteError(t, err); r.Code != common.CodeDataError || !strings.Contains(r.Message, injected.Error()) {
		t.Fatalf("answer = %+v; want 102 carrying the write failure", r)
	}
	if doc := f.docRow(); doc.ParserID != "general" || doc.ChunkNum != 0 || doc.Progress != 0 || len(f.taskRows()) != 0 {
		t.Fatalf("document %+v, tasks %v; want it reset with its old parser", doc, f.taskRows())
	}
	if got := f.forkRow(); got != `{"chunk_token_num":7}` {
		t.Fatalf("row = %s; want it unchanged", got)
	}

	if _, err := f.forkPatch(body); err != nil {
		t.Fatalf("retry = %v; want the reset, the write and the switch", err)
	}
	if got := f.log.String(); got != "lease doc-1, admit doc-1, purge doc-1, release doc-1, lease doc-1, admit doc-1, purge doc-1, release doc-1" {
		t.Fatalf("order = %s; want the retry to plan the reset under the lease again", got)
	}
	if doc := f.docRow(); doc.ParserID != "book" || doc.PipelineID == nil || *doc.PipelineID != "" {
		t.Fatalf("document parser %s pipeline %v; want book and no pipeline", doc.ParserID, doc.PipelineID)
	}
	if got := f.forkRow(); got != `{"chunk_token_num":9}` {
		t.Fatalf("row = %s; want the requested config", got)
	}
}

// startingMetaEngine is the metadata fake that runs onWrite as a metadata
// record is written.
type startingMetaEngine struct {
	*metadataDocEngine
	onWrite func()
}

func (m *startingMetaEngine) UpdateMetadata(ctx context.Context, docID, datasetID string, metaFields map[string]interface{}, tenantID string) error {
	m.onWrite()
	return m.metadataDocEngine.UpdateMetadata(ctx, docID, datasetID, metaFields, tenantID)
}

func (m *startingMetaEngine) InsertMetadata(ctx context.Context, metadata []map[string]interface{}, tenantID string) ([]string, error) {
	m.onWrite()
	return m.metadataDocEngine.InsertMetadata(ctx, metadata, tenantID)
}

// TestForkPatchRefusesTheParserWriteOnAStartedRun pins commitReset's check: a
// run that starts after the reset (here a RUNNING task appearing while the
// PATCH writes meta_fields: a lost lease, or a writer bypassing it) fails the
// PATCH before the new parser is written, so a retry plans the reset again.
func TestForkPatchRefusesTheParserWriteOnAStartedRun(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	engine := &startingMetaEngine{metadataDocEngine: newMetadataDocEngine(nil, map[string]string{"doc-1": "kb-1"})}
	engine.onWrite = func() {
		insertTestIngestionTaskWithStatus(t, "it-started", "tenant-1", "doc-1", "kb-1", common.RUNNING)
	}
	f.svc.docEngine = engine
	f.svc.metadataSvc = service.NewMetadataServiceForTest(dao.NewKnowledgebaseDAO(), engine)
	_, err := f.forkPatch(`{"chunk_method":"book","meta_fields":{"a":"b"}}`)
	if r := forkRouteError(t, err); r.Code != common.CodeDataError || !strings.Contains(r.Message, "a parse started during the reset") {
		t.Fatalf("answer = %+v; want the started run refused", r)
	}
	if doc := f.docRow(); doc.ParserID != "general" {
		t.Fatalf("parser = %s; want the old one kept", doc.ParserID)
	}
}
