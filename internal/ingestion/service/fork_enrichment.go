package service

import (
	"context"
	"fmt"

	"go.uber.org/zap"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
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
