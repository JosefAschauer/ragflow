package document

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/dao/locktest"
	"ragflow/internal/entity"
	"ragflow/internal/forksettings"
	"ragflow/internal/ingestion/forkrun"
)

// The fork PATCH's reset internals (Gate F slice F-g, plan v2 F6): the run
// lease, Guard.Purge, the document row (progress, progress_msg, parser,
// pipeline), the counters released unconditionally, the ingestion task row
// reset so the run derives UNSTART, the admission of the would-be
// configuration, and no refusal after the PATCH wrote (lab F-SET-10).

const forkResetBody = `{"parser_config":{"ocr_override":{"scan_policy":"force"}}}`

func (f *reparseFixture) docRow() *entity.Document {
	f.t.Helper()
	doc, err := f.svc.documentDAO.GetByID(f.t.Context(), f.db, "doc-1")
	if err != nil {
		f.t.Fatal(err)
	}
	return doc
}

func (f *reparseFixture) kbRow() *entity.Knowledgebase {
	f.t.Helper()
	kb, err := f.svc.kbDAO.GetByID(f.t.Context(), f.db, "kb-1")
	if err != nil {
		f.t.Fatal(err)
	}
	return kb
}

func (f *reparseFixture) setDoc(values map[string]any) {
	f.t.Helper()
	if err := f.db.Model(&entity.Document{}).Where("id = ?", "doc-1").Updates(values).Error; err != nil {
		f.t.Fatal(err)
	}
}

func (f *reparseFixture) taskRows() []entity.IngestionTask {
	f.t.Helper()
	var tasks []entity.IngestionTask
	if err := f.db.Where("document_id = ?", "doc-1").Order("id").Find(&tasks).Error; err != nil {
		f.t.Fatal(err)
	}
	return tasks
}

// TestForkPatchResetReleasesCountersUnconditionally pins plan v2 F6's
// "counters released unconditionally (not only when TokenNum > 0)": a
// document with chunks and a duration but no tokens gives its chunks back to
// the dataset and ends at zero, as release_reparse_counters does.
func TestForkPatchResetReleasesCountersUnconditionally(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	f.setDoc(map[string]any{"token_num": 0, "chunk_num": 4, "process_duration": 2.5})
	if err := f.db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-1").Updates(map[string]any{"token_num": 0, "chunk_num": 4}).Error; err != nil {
		t.Fatal(err)
	}
	if _, err := f.forkPatch(forkResetBody); err != nil {
		t.Fatalf("PATCH = %v", err)
	}
	doc, kb := f.docRow(), f.kbRow()
	if doc.TokenNum != 0 || doc.ChunkNum != 0 || doc.ProcessDuration != 0 {
		t.Fatalf("document counters = %d/%d/%v; want 0/0/0", doc.TokenNum, doc.ChunkNum, doc.ProcessDuration)
	}
	if kb.TokenNum != 0 || kb.ChunkNum != 0 {
		t.Fatalf("dataset counters = %d/%d; want the document's 4 chunks released", kb.TokenNum, kb.ChunkNum)
	}
}

// TestForkPatchResetClearsTheRunFields pins the document row the reset
// writes: progress 0 and progress_msg "" (the fork's update_fields), the
// parser kept on a config-triggered reset, and the ingestion task rows reset
// so the run derives UNSTART (Go has no document.run column): the PATCH's
// answer and forkRunStatus see no task.
func TestForkPatchResetClearsTheRunFields(t *testing.T) {
	for _, status := range []string{common.COMPLETED, common.FAILED, common.STOPPED} {
		t.Run(status, func(t *testing.T) { testForkPatchResetClearsTheRunFields(t, status) })
	}
}

func testForkPatchResetClearsTheRunFields(t *testing.T, status string) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	f.setDoc(map[string]any{"progress": -1, "progress_msg": "12:00:00 Done"})
	if err := f.db.Model(&entity.IngestionTask{}).Where("id = ?", "it-doc-1").Update("status", status).Error; err != nil {
		t.Fatal(err)
	}
	resp, err := f.forkPatch(forkResetBody)
	if err != nil {
		t.Fatalf("PATCH = %v", err)
	}
	doc := f.docRow()
	if doc.Progress != 0 || doc.ProgressMsg == nil || *doc.ProgressMsg != "" || doc.ParserID != "general" {
		t.Fatalf("document = progress %v, progress_msg %v, parser %s; want 0, \"\", general", doc.Progress, doc.ProgressMsg, doc.ParserID)
	}
	if tasks := f.taskRows(); len(tasks) != 0 {
		t.Fatalf("ingestion tasks left: %+v; want none (run UNSTART)", tasks)
	}
	task, err := f.svc.ingestionTaskDAO.GetByDocumentID(t.Context(), f.db, "doc-1")
	if err != nil || forkRunStatus(task) != entity.TaskStatusUnstart {
		t.Fatalf("run = %v (%v); want UNSTART", forkRunStatus(task), err)
	}
	if resp.IngestionStatus != "UNSTART" || resp.Progress != 0 || resp.ProgressMsg == nil || *resp.ProgressMsg != "" {
		t.Fatalf("answer = ingestion %q progress %v msg %v; want the reset row", resp.IngestionStatus, resp.Progress, resp.ProgressMsg)
	}
}

// TestForkPatchTwoResetsReleaseOnce pins a PATCH with two resets (the same
// method on a pipeline document plus an ocr_override change: the pipeline
// reset, then the config-triggered one, as update_document runs them): the
// second reset re-reads the locked row, so the dataset gives back the
// document's counts once.
func TestForkPatchTwoResetsReleaseOnce(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	f.setDoc(map[string]any{"pipeline_id": "0123456789abcdef0123456789abcdef"})
	if _, err := f.forkPatch(`{"chunk_method":"naive","parser_config":{"ocr_override":{"scan_policy":"force"}}}`); err != nil {
		t.Fatalf("PATCH = %v", err)
	}
	if got := f.log.String(); got != "lease doc-1, admit doc-1, purge doc-1, purge doc-1, release doc-1" {
		t.Fatalf("order = %s; want one admission and two purges under one lease", got)
	}
	doc, kb := f.docRow(), f.kbRow()
	if doc.PipelineID == nil || *doc.PipelineID != "" || doc.ChunkNum != 0 || doc.TokenNum != 0 {
		t.Fatalf("document = pipeline %v chunks %d tokens %d", doc.PipelineID, doc.ChunkNum, doc.TokenNum)
	}
	if kb.TokenNum != 0 || kb.ChunkNum != 0 {
		t.Fatalf("dataset counters = %d/%d; want 0/0 (released once)", kb.TokenNum, kb.ChunkNum)
	}
}

// TestForkPatchAdmitsTheWouldBeConfiguration pins plan v2 F6 / L32 on the
// PATCH: the admission judges the configuration the re-parse reads after
// the PATCH, not the stored one: a write the run would refuse is refused
// before anything is written, a write that repairs a refused stored config is
// admitted, a key parser_config_reset_keys removes is judged absent, and the
// judged record equals the row the run reads (its value model: a written 2.0
// reads as 2).
func TestForkPatchAdmitsTheWouldBeConfiguration(t *testing.T) {
	refuseBad := func(doc map[string]any) string {
		if config, _ := doc["parser_config"].(map[string]any); config["layout_recognize"] == "Bad" {
			return "bad_layout"
		}
		return ""
	}

	t.Run("a refused write writes nothing", func(t *testing.T) {
		f := forkPatchFixture(t, `{"chunk_token_num":7,"layout_recognize":"DeepDOC"}`)
		f.admitter.invalid = refuseBad
		before, beforeRow := f.snapshot(), f.forkRow()
		_, err := f.forkPatch(`{"parser_config":{"layout_recognize":"Bad","ocr_override":{"scan_policy":"force"}}}`)
		if r := forkRouteError(t, err); r.Code != common.CodeDataError || !strings.Contains(r.Message, "bad_layout") {
			t.Fatalf("answer = %+v; want the admission's refusal", r)
		}
		if f.snapshot() != before || f.forkRow() != beforeRow || len(f.purger.docs) != 0 || f.locks.heldCount() != 0 {
			t.Fatalf("the refusal wrote, purged or kept a lease")
		}
	})

	t.Run("a repairing write is admitted", func(t *testing.T) {
		f := forkPatchFixture(t, `{"chunk_token_num":7,"layout_recognize":"Bad"}`)
		f.admitter.invalid = refuseBad
		if _, err := f.forkPatch(`{"parser_config":{"layout_recognize":"DeepDOC","ocr_override":{"scan_policy":"force"}}}`); err != nil {
			t.Fatalf("PATCH = %v; want the would-be config admitted", err)
		}
	})

	t.Run("the judged record is the row the run reads", func(t *testing.T) {
		f := forkPatchFixture(t, `{"chunk_token_num":7,"artifact_enrichment_enabled":true}`)
		if _, err := f.forkPatch(`{"parser_config":{"chunk_token_num":2.0,"ocr_override":{"scan_policy":"force"}},` +
			`"parser_config_reset_keys":["artifact_enrichment_enabled"]}`); err != nil {
			t.Fatalf("PATCH = %v", err)
		}
		if len(f.admitter.calls) != 1 || len(f.admitter.calls[0].records) != 1 {
			t.Fatalf("admission calls = %+v", f.admitter.calls)
		}
		judged, _ := f.admitter.calls[0].records[0]["parser_config"].(map[string]any)
		if _, ok := judged["artifact_enrichment_enabled"]; ok {
			t.Fatalf("judged config %v keeps the key the PATCH removes", judged)
		}
		row, err := forkrun.SQLStore{DB: f.db}.DocumentConfig(t.Context(), "doc-1")
		if err != nil || row == nil {
			t.Fatalf("row = %v, %v", row, err)
		}
		if !reflect.DeepEqual(judged, map[string]any(row.ParserConfig)) {
			t.Fatalf("judged config %v; the run reads %v", judged, row.ParserConfig)
		}
		if raw := f.admitter.calls[0].raw[0]; !bytes.Contains(raw, []byte(`"chunk_token_num":2,`)) {
			t.Fatalf("judged frame %s; want chunk_token_num as the run reads it (2)", raw)
		}
	})
}

// TestForkPatchResetSupersedesATaskQueuedAfterTheCheck pins the closed
// CheckReset-passes-then-reset-refuses race: a parse request that queues the
// document between CheckReset and the reset (IngestDocuments does not take
// the run lease, so it can; the lease keeps the task from RUNNING) does not
// make the reset refuse after the PATCH wrote: the queued task is superseded
// (its run log cancelled) and deleted, the config is written and the run
// derives UNSTART.
func TestForkPatchResetSupersedesATaskQueuedAfterTheCheck(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	if err := f.db.Model(&entity.IngestionTask{}).Where("id = ?", "it-doc-1").Update("status", common.FAILED).Error; err != nil {
		t.Fatal(err)
	}
	queued := false
	f.purger.onPurge = func(string) {
		if queued {
			return
		}
		queued = true
		responses, err := f.svc.IngestDocuments(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", []string{"doc-1"})
		if err != nil || len(responses) != 1 || !strings.HasPrefix(responses[0].Result, "task_id:") {
			t.Fatalf("queueing during the reset = %+v, %v", responses, err)
		}
		task, err := f.svc.ingestionTaskDAO.GetByDocumentID(t.Context(), f.db, "doc-1")
		if err != nil || task == nil || !common.IsActiveTaskStatus(task.Status) {
			t.Fatalf("queued task = %+v, %v", task, err)
		}
	}
	if _, err := f.forkPatch(forkResetBody); err != nil {
		t.Fatalf("PATCH = %v; want the reset to complete", err)
	}
	if !queued {
		t.Fatal("the race was not staged")
	}
	if tasks := f.taskRows(); len(tasks) != 0 {
		t.Fatalf("ingestion tasks left: %+v; want the queued one superseded and deleted", tasks)
	}
	var logs []entity.PipelineOperationLog
	if err := f.db.Where("document_id = ?", "doc-1").Find(&logs).Error; err != nil {
		t.Fatal(err)
	}
	if len(logs) != 1 || logs[0].OperationStatus != string(entity.TaskStatusCancel) {
		t.Fatalf("run logs = %+v; want the queued run cancelled", logs)
	}
	if !strings.Contains(f.forkRow(), `"scan_policy":"force"`) || f.docRow().ChunkNum != 0 {
		t.Fatalf("row %s, document %+v; want the write and the reset", f.forkRow(), f.docRow())
	}
}

// TestForkPatchResetFailsClosedOnARunningTask pins the reset's last check:
// a task row that survives the task reset (RUNNING: the Kvrocks run lease
// keeps the ingestor from it, so only a lost lease or a writer that bypasses
// the lease gets there) fails the reset before the document row or its
// counters change.
func TestForkPatchResetFailsClosedOnARunningTask(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	f.purger.onPurge = func(string) {
		if err := f.db.Model(&entity.IngestionTask{}).Where("id = ?", "it-doc-1").Update("status", common.RUNNING).Error; err != nil {
			t.Fatal(err)
		}
	}
	_, err := f.forkPatch(forkResetBody)
	if r := forkRouteError(t, err); r.Code != common.CodeDataError || !strings.Contains(r.Message, "RUNNING") {
		t.Fatalf("answer = %+v; want the running task named", r)
	}
	doc, kb := f.docRow(), f.kbRow()
	if doc.Progress != 1 || doc.ChunkNum != 10 || doc.TokenNum != 30 || kb.ChunkNum != 10 || kb.TokenNum != 30 {
		t.Fatalf("document %+v, dataset %d/%d; want both untouched", doc, kb.TokenNum, kb.ChunkNum)
	}
}

// TestForkPatchResetFenceRefusalThenRetryConverges pins the PATCH's reset at
// the visual-graph fence, on a method switch with a parser_config: the fence
// held elsewhere past the wait answers the refusal (102) before any write
// (the reset runs before the config write, register RC-120), with the
// document neither reset nor switched and the row unchanged. The same PATCH
// with the fence free resets and switches the document, and the row holds
// the requested config.
func TestForkPatchResetFenceRefusalThenRetryConverges(t *testing.T) {
	const body = `{"chunk_method":"book","parser_config":{"chunk_token_num":9}}`
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	fence := useHeldVGFence(t, f.db, f.store)

	_, err := f.forkPatch(body)
	if r := forkRouteError(t, err); r.Code != common.CodeDataError || !strings.Contains(r.Message, forkrun.ErrLeaseUnavailable.Error()) {
		t.Fatalf("answer = %+v; want 102 carrying the fence's refusal", r)
	}
	if doc := f.docRow(); doc.ParserID != "general" || doc.ChunkNum != 10 || doc.Progress != 1 || len(f.taskRows()) != 1 {
		t.Fatalf("document %+v, tasks %v; want neither reset nor switched", doc, f.taskRows())
	}
	if got := f.forkRow(); got != `{"chunk_token_num":7}` {
		t.Fatalf("row = %s; want it unchanged: nothing was written before the refused reset", got)
	}
	if fence.raised != 1 || fence.lowered != 1 || f.locks.heldCount() != 0 {
		t.Fatalf("bump-pending raised %d, lowered %d, leases left %v; want 1, 1, none", fence.raised, fence.lowered, f.locks.held)
	}

	fence.held = false
	if _, err := f.forkPatch(body); err != nil {
		t.Fatalf("retry with the fence free = %v; want the reset", err)
	}
	if doc := f.docRow(); doc.ParserID != "book" || doc.ChunkNum != 0 || doc.Progress != 0 || len(f.taskRows()) != 0 {
		t.Fatalf("document %+v, tasks %v; want switched to book and reset", doc, f.taskRows())
	}
	if kb := f.kbRow(); kb.ChunkNum != 0 || kb.TokenNum != 0 {
		t.Fatalf("dataset counters = %d/%d; want the document's released", kb.TokenNum, kb.ChunkNum)
	}
	if got := f.forkRow(); got != `{"chunk_token_num":9}` {
		t.Fatalf("row = %s; want the requested config", got)
	}
	if fence.raised != 2 || fence.lowered != 2 || f.locks.heldCount() != 0 {
		t.Fatalf("bump-pending raised %d, lowered %d, leases left %v; want 2, 2, none", fence.raised, fence.lowered, f.locks.held)
	}
}

// TestForkResetWithoutItsCheckChangesNothing pins that Reset never runs
// without CheckReset's lease and admission.
func TestForkResetWithoutItsCheckChangesNothing(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	kb, doc := f.kbRow(), f.docRow()
	before := f.snapshot()
	e := &forkPatchEffects{s: f.svc, ctx: t.Context(), kb: kb, doc: doc}
	if refusal, err := e.Reset(forksettings.Reset{}); refusal != nil || !errors.Is(err, errResetUnchecked) {
		t.Fatalf("Reset = %v, %v; want errResetUnchecked", refusal, err)
	}
	f.assertUntouched(before)
}

// TestForkResetFollowsTheL18LockOrder pins the reset's row transaction: the
// document row first, then the knowledgebase row (L18).
func TestForkResetFollowsTheL18LockOrder(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	locks := locktest.Record(t, dao.DB)
	if err := f.svc.resetForkDocument(t.Context(), "doc-1", "kb-1"); err != nil {
		t.Fatal(err)
	}
	locks.AssertSequence(t, "document", "knowledgebase")
	if kb := f.kbRow(); kb.ChunkNum != 0 {
		t.Fatalf("dataset chunks = %d", kb.ChunkNum)
	}
}

// TestForkPatchResetSupersedesATaskRequeuedInsideTheTaskStep pins review_f_g
// finding 1: a parse request that re-queues the document's FAILED task inside
// the task step (staged in the task-state purge, between the step's read and
// its delete) is superseded before its row goes, so its run log is cancelled,
// never left SCHEDULE; the PATCH completes and the run derives UNSTART.
func TestForkPatchResetSupersedesATaskRequeuedInsideTheTaskStep(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	if err := f.db.Model(&entity.IngestionTask{}).Where("id = ?", "it-doc-1").Update("status", common.FAILED).Error; err != nil {
		t.Fatal(err)
	}
	requeued := false
	f.svc.purgeTaskState = func(ctx context.Context, _ string) error {
		if requeued {
			return nil
		}
		requeued = true
		responses, err := f.svc.IngestDocuments(documentTestContextFor(ctx, "tenant-1"), "kb-1", []string{"doc-1"})
		if err != nil || len(responses) != 1 || !strings.HasPrefix(responses[0].Result, "task_id:") {
			t.Fatalf("re-queue inside the task step = %+v, %v", responses, err)
		}
		return nil
	}
	if _, err := f.forkPatch(forkResetBody); err != nil {
		t.Fatalf("PATCH = %v; want the reset to complete", err)
	}
	if !requeued {
		t.Fatal("the re-queue was not staged")
	}
	if tasks := f.taskRows(); len(tasks) != 0 {
		t.Fatalf("ingestion tasks left: %+v", tasks)
	}
	var logs []entity.PipelineOperationLog
	if err := f.db.Where("document_id = ?", "doc-1").Find(&logs).Error; err != nil {
		t.Fatal(err)
	}
	if len(logs) != 1 || logs[0].OperationStatus != string(entity.TaskStatusCancel) {
		t.Fatalf("run logs = %+v; want the re-queued run cancelled", logs)
	}
}

// TestForkPatchReadmitsAConcurrentlyWrittenConfiguration pins review_f_g
// finding 2: a config-only PATCH of the same document that writes between
// this PATCH's admission and its own write is merged under this PATCH's
// write; the reset admits the configuration as it then stands before the
// purge. Refused: an error, nothing purged, counters and task untouched, and
// the row holds the other PATCH's write only (this PATCH writes its config
// after the reset, register RC-120). Admitted: a second admission, then the
// reset.
func TestForkPatchReadmitsAConcurrentlyWrittenConfiguration(t *testing.T) {
	for _, c := range []struct {
		name, layout string
		refused      bool
	}{{"refused", "Bad", true}, {"admitted", "Docling", false}} {
		t.Run(c.name, func(t *testing.T) {
			f := forkPatchFixture(t, `{"chunk_token_num":7,"layout_recognize":"DeepDOC"}`)
			concurrent := false
			f.admitter.invalid = func(doc map[string]any) string {
				if !concurrent {
					concurrent = true
					// The other PATCH's write lands after this admission.
					row := `{"chunk_token_num":7,"layout_recognize":"` + c.layout + `"}`
					if err := f.db.Exec("UPDATE fork_document_config SET parser_config = ? WHERE doc_id = ?", row, "doc-1").Error; err != nil {
						t.Fatal(err)
					}
					return ""
				}
				if config, _ := doc["parser_config"].(map[string]any); config["layout_recognize"] == "Bad" {
					return "bad_layout"
				}
				return ""
			}
			_, err := f.forkPatch(forkResetBody)
			if !concurrent || len(f.admitter.calls) != 2 {
				t.Fatalf("admissions = %d; want the PATCH's and the re-admission", len(f.admitter.calls))
			}
			judged, _ := f.admitter.calls[1].records[0]["parser_config"].(map[string]any)
			if judged["layout_recognize"] != c.layout || judged["ocr_override"] == nil {
				t.Fatalf("re-admitted config %v; want the merged row", judged)
			}
			if !c.refused {
				if err != nil || f.docRow().ChunkNum != 0 || len(f.purger.docs) != 1 {
					t.Fatalf("PATCH = %v, purges %v; want the reset", err, f.purger.docs)
				}
				// This PATCH's write lands after the reset, on top of the
				// concurrent one (RC-120).
				var row map[string]any
				if err := json.Unmarshal([]byte(f.forkRow()), &row); err != nil || row["layout_recognize"] != c.layout || row["ocr_override"] == nil {
					t.Fatalf("row = %s; want the concurrent layout_recognize and this PATCH's ocr_override", f.forkRow())
				}
				return
			}
			if r := forkRouteError(t, err); !strings.Contains(r.Message, "changed concurrently") || !strings.Contains(r.Message, "bad_layout") {
				t.Fatalf("answer = %+v; want the re-admission's refusal", r)
			}
			doc := f.docRow()
			if len(f.purger.docs) != 0 || doc.ChunkNum != 10 || doc.Progress != 1 || len(f.taskRows()) != 1 {
				t.Fatalf("purges %v, document %+v; want nothing purged or reset", f.purger.docs, doc)
			}
			if row := f.forkRow(); row != `{"chunk_token_num":7,"layout_recognize":"Bad"}` {
				t.Fatalf("row = %s; want the other PATCH's write only", row)
			}
		})
	}
}

// TestForkResetStopsWithALostLease pins review_f_g finding 3: the task step
// and the row transaction run on the guard's lease context, so a lease lost
// after the purge stops them: the task row, the document row and the
// counters stay as they were.
func TestForkResetStopsWithALostLease(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	kb, doc := f.kbRow(), f.docRow()
	leaseCtx, lose := context.WithCancel(t.Context())
	defer lose()
	f.purger.onPurge = func(string) { lose() }
	guard, err := forkrun.HoldGuard(leaseCtx, f.purger, []forkrun.Target{{TenantID: "tenant-1", KbID: "kb-1", DocID: "doc-1"}})
	if err != nil {
		t.Fatal(err)
	}
	defer guard.Release()
	e := &forkPatchEffects{s: f.svc, ctx: t.Context(), kb: kb, doc: doc, guard: guard, checked: true}
	if _, err := e.Reset(forksettings.Reset{}); !errors.Is(err, context.Canceled) {
		t.Fatalf("Reset = %v; want the lost lease's cancellation", err)
	}
	after := f.docRow()
	if len(f.taskRows()) != 1 || after.ChunkNum != 10 || after.Progress != 1 || f.kbRow().ChunkNum != 10 {
		t.Fatalf("document %+v, tasks %v; want nothing reset after the lease was lost", after, f.taskRows())
	}
}

// TestClearParseResultsStopsWithALostLease pins the same rule on the
// re-parse clear (clearParseResults): under an enclosing guard whose lease is
// lost during the purge, the task step and the counter release stop.
func TestClearParseResultsStopsWithALostLease(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	doc := f.docRow()
	leaseCtx, lose := context.WithCancel(t.Context())
	defer lose()
	f.purger.onPurge = func(string) { lose() }
	guard, err := forkrun.HoldGuard(leaseCtx, f.purger, []forkrun.Target{{TenantID: "tenant-1", KbID: "kb-1", DocID: "doc-1"}})
	if err != nil {
		t.Fatal(err)
	}
	defer guard.Release()
	if err := f.svc.clearDocumentParseResults(forkrun.WithGuard(t.Context(), guard), doc, "tenant-1", taskTerminalMessageParseResultsDeleted); !errors.Is(err, context.Canceled) {
		t.Fatalf("clear = %v; want the lost lease's cancellation", err)
	}
	after := f.docRow()
	if len(f.taskRows()) != 1 || after.ChunkNum != 10 || f.kbRow().ChunkNum != 10 {
		t.Fatalf("document %+v, tasks %v; want nothing cleared after the lease was lost", after, f.taskRows())
	}
}
