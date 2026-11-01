package service

import (
	"context"
	"errors"
	"fmt"
	"time"

	"go.uber.org/zap"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	taskpkg "ragflow/internal/ingestion/task"
)

// createEnrichmentRow queues the document's artifact enrichment for this parse
// run (design §3.1 step 2a): after the run and before its result reaches the
// document, while the ingestion task is still RUNNING and the run lease held.
// The row is published once completeTask returned (publishPendingEnrichment).
// A failed create is logged by document and leaves the parse alone, as the
// fork's queueing never fails the settle.
func (e *Ingestor) createEnrichmentRow(ctx context.Context, task *entity.IngestionTask, docID string, out *forkrun.Output) {
	e.clearPendingEnrichment(task.ID)
	if out == nil || !out.Enrichment.Enabled || dao.DB == nil {
		return
	}
	verdict := forkrun.EnrichmentVerdict{Generation: *task.PipelineLogID, SettingsGeneration: out.SettingsGeneration,
		ExpectedVersion: out.Enrichment.ExpectedVersion, VLMModel: out.Enrichment.VLMModel, VisionForDoc: out.Enrichment.VisionForDoc}
	id, err := forkrun.EnrichmentRows{DB: dao.DB}.Create(ctx, docID, task.ID, verdict)
	if err != nil {
		common.Warn("fork enrichment: the row was not created; the document is not enriched until a re-parse or a config change",
			zap.String("doc_id", docID), zap.String("task_id", task.ID), zap.Error(err))
		return
	}
	if id == "" {
		return
	}
	e.pendingEnrichmentMu.Lock()
	e.pendingEnrichment[task.ID] = id
	e.pendingEnrichmentMu.Unlock()
}

func (e *Ingestor) clearPendingEnrichment(taskID string) {
	e.pendingEnrichmentMu.Lock()
	delete(e.pendingEnrichment, taskID)
	e.pendingEnrichmentMu.Unlock()
}

// publishPendingEnrichment publishes the row the run created, after
// completeTask returned nil (design §3.1 step 2b). A failure leaves the row
// unpublished for the sweep.
func (e *Ingestor) publishPendingEnrichment(ctx context.Context, task *entity.IngestionTask) {
	e.pendingEnrichmentMu.Lock()
	id, ok := e.pendingEnrichment[task.ID]
	delete(e.pendingEnrichment, task.ID)
	e.pendingEnrichmentMu.Unlock()
	if !ok {
		return
	}
	if _, err := (forkrun.EnrichmentRows{DB: dao.DB}).PublishUnpublished(ctx, e.enrichmentPublisher, id); err != nil {
		common.Warn(fmt.Sprintf("fork enrichment: publish row %s of document %s: %v (the sweep publishes it)", id, task.DocumentID, err))
	}
}

// handleForkEnrichment runs one enrichment wake-up (design Q1 dispatch, §3.1
// steps 3-6): the row must be an enrichment row (anything else is acked and
// skipped); the document's run lease is taken as a parse delivery takes it (held
// elsewhere: the broker lease is renewed and nothing is written); the row is
// claimed; the run's result becomes the terminal row and the message is acked.
// A run whose lease ended writes no terminal row and is nacked for
// redelivery, which resumes the 0.01 row; an infrastructure error before a
// terminal write is nacked too.
func (e *Ingestor) handleForkEnrichment(hb *Heartbeat, handle common.TaskHandle, rowID string) {
	defer func() {
		if r := recover(); r != nil {
			common.Error(fmt.Sprintf("fork enrichment row %s panicked: %v", rowID, r), fmt.Errorf("%v", r))
			e.nackHandle(hb, handle, rowID)
		}
	}()
	if dao.DB == nil {
		e.nackHandle(hb, handle, rowID)
		return
	}
	rows := forkrun.EnrichmentRows{DB: dao.DB}
	row, _, err := rows.Get(e.ctx, rowID)
	switch {
	case errors.Is(err, forkrun.ErrEnrichmentRowNotFound):
		common.Warn(fmt.Sprintf("fork enrichment row %s not found, ack", rowID))
		e.ackHandle(hb, handle, rowID)
		return
	case row == nil:
		common.Error(fmt.Sprintf("read fork enrichment row %s", rowID), err)
		e.nackHandle(hb, handle, rowID)
		return
	case err != nil:
		common.Warn(fmt.Sprintf("fork enrichment wake-up for task %s, which is no enrichment row (%v): ack-skip", rowID, err))
		e.ackHandle(hb, handle, rowID)
		return
	}
	held, release, err := forkrun.HoldRunLease(e.ctx, row.DocID, fmt.Sprintf("%s:enrich:%s:%d", e.id, rowID, time.Now().UnixNano()))
	if errors.Is(err, forkrun.ErrLeaseUnavailable) {
		e.renewDuplicateHandle(hb, handle, rowID)
		return
	}
	if err != nil {
		common.Error(fmt.Sprintf("fork run lease for enrichment row %s", rowID), err)
		e.nackHandle(hb, handle, rowID)
		return
	}
	defer release()
	row, verdict, claim, err := rows.Claim(held, rowID)
	if err != nil {
		common.Error(fmt.Sprintf("claim fork enrichment row %s", rowID), err)
		e.nackHandle(hb, handle, rowID)
		return
	}
	if claim != forkrun.EnrichmentClaimed {
		common.Info(fmt.Sprintf("fork enrichment row %s: %s, ack", rowID, claim))
		e.ackHandle(hb, handle, rowID)
		return
	}
	terminal, err := e.runForkEnrichment(held, row, verdict)
	if err != nil {
		common.Error(fmt.Sprintf("run fork enrichment row %s", rowID), err)
		e.nackHandle(hb, handle, rowID)
		return
	}
	if terminal == nil {
		common.Info(fmt.Sprintf("fork enrichment row %s lost its run lease, leaving for redelivery", rowID))
		e.nackHandle(hb, handle, rowID)
		return
	}
	if err := rows.Finish(held, rowID, verdict, *terminal); err != nil {
		common.Error(fmt.Sprintf("finish fork enrichment row %s", rowID), err)
		e.nackHandle(hb, handle, rowID)
		return
	}
	if terminal.Progress != 1 {
		common.Warn("fork enrichment ended -1", zap.String("task_id", rowID), zap.String("doc_id", row.DocID),
			zap.String("cause", terminal.Cause), zap.String("message", terminal.Message))
	}
	e.ackHandle(hb, handle, rowID)
}

// runForkEnrichment runs a claimed row and classifies its end; nil is a run
// whose lease ended (no terminal row). An error is an infrastructure failure
// before the run (the runner or the document's context could not be loaded).
func (e *Ingestor) runForkEnrichment(held context.Context, row *entity.Task, verdict forkrun.EnrichmentVerdict) (*forkrun.EnrichmentTerminal, error) {
	runner, err := e.forkRunner()
	if err != nil {
		return nil, err
	}
	docCtx, err := taskpkg.LoadFromIngestionTask(held, &entity.IngestionTask{ID: row.ID, DocumentID: row.DocID})
	if err != nil {
		if held.Err() != nil {
			return nil, nil
		}
		return nil, err
	}
	start := time.Now()
	call, runErr := runner.Enrich(held, forkrun.EnrichInput{Row: row, Verdict: verdict, Doc: &docCtx.Doc, KB: &docCtx.KB, Tenant: &docCtx.Tenant})
	leaseEnded := held.Err() != nil || forkrun.LeaseLost(held, runErr) || (call != nil && forkrun.LeaseLost(held, call.Err))
	return forkrun.ClassifyEnrichment(leaseEnded, call, runErr, time.Since(start).Seconds()), nil
}
