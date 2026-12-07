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
	"ragflow/internal/forkmode"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/ingestion/forkrun"
	taskpkg "ragflow/internal/ingestion/task"

	"gorm.io/gorm"
)

// createEnrichmentRow queues the document's artifact enrichment for this parse
// run (design §3.1 step 2a): after the run and before its result reaches the
// document, while the ingestion task is still RUNNING and the run lease held.
// The row is published once completeTask returned (publishPendingEnrichment).
// A failed create is logged by document and leaves the parse alone, as the
// fork's queueing never fails the settle. visionGeneration is the run's stamp
// (runForkDocument refuses a run without one).
func (e *Ingestor) createEnrichmentRow(ctx context.Context, task *entity.IngestionTask, docID string, out *forkrun.Output, visionGeneration int32) {
	e.clearPendingEnrichment(task.ID)
	if out == nil || !out.Enrichment.Enabled || dao.DB == nil {
		return
	}
	verdict := forkrun.EnrichmentVerdict{Generation: *task.PipelineLogID, SettingsGeneration: out.SettingsGeneration,
		VisionGeneration: visionGeneration, ExpectedVersion: out.Enrichment.ExpectedVersion, VLMModel: out.Enrichment.VLMModel,
		VisionForDoc: out.Enrichment.VisionForDoc}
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

// errNoVisionGeneration fails a fork run whose output names no vision
// generation: neither its enrichment row nor the DONE gate may guess one.
var errNoVisionGeneration = errors.New("the fork run reported no vision generation")

// runStamp is the vision generation a successful fork run reports, or
// errNoVisionGeneration when it reports none.
func runStamp(out *forkrun.Output) (int32, error) {
	if out == nil || out.VisionGeneration == nil {
		return 0, errNoVisionGeneration
	}
	return *out.VisionGeneration, nil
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

// handleForkEnrichment runs one enrichment wake-up (design Q1 dispatch, unit 4
// design §4.3, §6): the row must be an enrichment row (anything else is acked
// and skipped); the document's run lease is taken as a parse delivery takes it
// (held elsewhere: the broker lease is renewed and nothing is written); the
// run is resolved (its models give the row's resource keys) and the row
// claimed, which may end it without a run (reconciled, interrupted, gated:
// acked); the run's result becomes the terminal row under the handler fence
// and the message is acked. A failure loading the runner or the document, and
// a panic after the claim, end the row through Finish like a setup error. A
// run whose lease ended writes no terminal row and is nacked; when the
// ingestor stops with the lease still held the row is handed back to queued.
func (e *Ingestor) handleForkEnrichment(hb *Heartbeat, handle common.TaskHandle, rowID string) {
	defer func() {
		// A panic before the claim (a run's own panic is its row's failure).
		if r := recover(); r != nil {
			common.Error(fmt.Sprintf("fork enrichment row %s panicked before its run: %v", rowID, r), fmt.Errorf("%v", r))
			e.nackHandle(hb, handle, rowID)
		}
	}()
	if dao.DB == nil {
		e.nackHandle(hb, handle, rowID)
		return
	}
	if !forkmode.Enabled() {
		// Off fork mode no path touches a fork table (rebase invariant L57): the
		// run's claim reads fork_resource_hold.
		common.Warn(fmt.Sprintf("fork enrichment wake-up for task %s off fork mode: ack-skip", rowID))
		e.ackHandle(hb, handle, rowID)
		return
	}
	rows := forkrun.EnrichmentRows{DB: dao.DB}
	row, initial, err := rows.Get(e.ctx, rowID)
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
	prepared := e.prepareForkEnrichment(held, row, initial)
	row, verdict, claim, err := rows.Claim(held, rowID, prepared.keys.Declared(), prepared.childIdentity)
	if err != nil {
		common.Error(fmt.Sprintf("claim fork enrichment row %s", rowID), err)
		e.nackHandle(hb, handle, rowID)
		return
	}
	if claim == forkrun.EnrichmentForeign {
		// Re-armed for another build's identity: that build's consumer runs it.
		common.Info(fmt.Sprintf("fork enrichment row %s is re-armed for another build, nack", rowID))
		e.nackHandle(hb, handle, rowID)
		return
	}
	if claim != forkrun.EnrichmentClaimed {
		common.Info(fmt.Sprintf("fork enrichment row %s: %s, ack", rowID, claim))
		e.ackHandle(hb, handle, rowID)
		return
	}
	terminal := e.runForkEnrichment(held, row, verdict, prepared)
	if terminal == nil {
		if e.ctx.Err() != nil && !forkrun.LeaseLost(held, nil) {
			// The ingestor stops and the lease is still held: hand the row back
			// so the next delivery runs it at once.
			if _, err := rows.HandBack(context.WithoutCancel(held), rowID, verdict); err != nil {
				common.Warn(fmt.Sprintf("fork enrichment row %s: hand-back at shutdown failed: %v", rowID, err))
			}
		}
		common.Info(fmt.Sprintf("fork enrichment row %s ended without a terminal write (lease ended), leaving for redelivery", rowID))
		e.nackHandle(hb, handle, rowID)
		return
	}
	if terminal.Cause == forkrun.EnrichmentFailed || terminal.Cause == forkrun.EnrichmentRefused {
		terminal.Identity = forkrun.CodeIdentity(terminal.Code, prepared.childIdentity)
	}
	applied, err := rows.Finish(held, row, verdict, *terminal)
	if err != nil {
		common.Error(fmt.Sprintf("finish fork enrichment row %s", rowID), err)
		e.nackHandle(hb, handle, rowID)
		return
	}
	if !applied {
		common.Warn(fmt.Sprintf("fork enrichment row %s: another claim took the row; this run's end is not written", rowID))
	} else if terminal.Progress != 1 {
		common.Warn("fork enrichment ended without its enrichment", zap.String("task_id", rowID), zap.String("doc_id", row.DocID),
			zap.String("cause", terminal.Cause), zap.String("class", terminal.Class), zap.String("resource", terminal.Resource),
			zap.String("code", terminal.Code), zap.String("message", terminal.Message))
	}
	e.ackHandle(hb, handle, rowID)
}

// preparedEnrichment is a row's run as resolved before its claim: the runner,
// the plan, the row's resource keys (the base kinds when the run could not be
// resolved), the live code identity and the setup error, if any.
type preparedEnrichment struct {
	runner        *forkrun.Runner
	plan          *forkrun.EnrichPlan
	keys          forkrun.EnrichmentKeys
	childIdentity string
	err           error
}

// prepareForkEnrichment resolves the row's run before its claim, so the claim
// gate knows the row's resource keys (unit 4 design §5.3 rule 2). A failure
// here ends the claimed row through Finish (design F12): a runner that cannot
// be built is CodeRunner, a document context that cannot be loaded a store
// read.
func (e *Ingestor) prepareForkEnrichment(held context.Context, row *entity.Task, verdict forkrun.EnrichmentVerdict) preparedEnrichment {
	out := preparedEnrichment{keys: forkrun.BaseEnrichmentKeys()}
	runner, err := e.forkRunner()
	if err != nil {
		out.err = &forkrun.SetupError{Code: forkrun.CodeRunner, Err: err}
		return out
	}
	out.runner, out.childIdentity = runner, runner.EnrichmentIdentity
	docCtx, err := taskpkg.LoadFromIngestionTask(held, e.deps.DB, &entity.IngestionTask{ID: row.ID, DocumentID: row.DocID})
	if err != nil {
		out.err = &forkrun.ResourceError{Resource: forkindex.ResourceStore, Err: fmt.Errorf("load the document context: %w", err)}
		return out
	}
	plan, err := runner.PrepareEnrich(held, forkrun.EnrichInput{Row: row, Verdict: verdict, Doc: &docCtx.Doc, KB: &docCtx.KB, Tenant: &docCtx.Tenant})
	if err != nil {
		out.err = err
		return out
	}
	out.plan, out.keys = plan, plan.Keys
	return out
}

// runForkEnrichment runs a claimed row and classifies its end; nil is a run
// whose lease ended (no terminal row). A panic of the run is the row's
// failure (CodePanic), never a bare nack.
func (e *Ingestor) runForkEnrichment(held context.Context, row *entity.Task, verdict forkrun.EnrichmentVerdict,
	prepared preparedEnrichment) (terminal *forkrun.EnrichmentTerminal) {
	start := time.Now()
	defer func() {
		if r := recover(); r != nil {
			common.Error(fmt.Sprintf("fork enrichment row %s panicked: %v", row.ID, r), fmt.Errorf("%v", r))
			terminal = forkrun.ClassifyEnrichment(forkrun.ClassifyInput{Keys: prepared.keys, Expected: verdict.ExpectedVersion,
				SetupErr: &forkrun.SetupError{Code: forkrun.CodePanic, Err: fmt.Errorf("panic: %v", r)}, Duration: time.Since(start).Seconds()})
		}
	}()
	in := forkrun.ClassifyInput{Keys: prepared.keys, Expected: verdict.ExpectedVersion, SetupErr: prepared.err}
	if prepared.err == nil {
		call, runErr := prepared.runner.Enrich(held, prepared.plan)
		in.Call, in.SetupErr = call, runErr
		in.LeaseLost = forkrun.LeaseLost(held, runErr) || (call != nil && forkrun.LeaseLost(held, call.Err))
	}
	in.LeaseLost = in.LeaseLost || held.Err() != nil
	in.Duration = time.Since(start).Seconds()
	return forkrun.ClassifyEnrichment(in)
}

// sweepForkEnrichment is the enrichment rows' bounded sweep on the purge
// sweep's ticker (design Q8 and the S4 design line): the eligible candidates,
// read from where the previous pass stopped (forkrun.EnrichmentRows.
// SweepCandidates), are each re-decided under their document's run lease
// (SweepRow): unpublished rows by their parse, retryable failures and stale
// published rows re-queued up to the bound, capped lane rows re-queued once
// the configured call cap exceeds the cap their run used. A document whose
// lease is held is left for the next pass.
func (e *Ingestor) sweepForkEnrichment(db *gorm.DB) {
	rows := forkrun.EnrichmentRows{DB: db}
	runner, err := e.forkRunner()
	if err != nil {
		// Without a fork runner nothing here runs a row: warn only when rows wait.
		if waiting, listErr := rows.SweepCandidates(e.ctx, forkrun.EnrichmentSweep{}, nil); listErr == nil && len(waiting) > 0 {
			common.Warn(fmt.Sprintf("fork enrichment sweep: %v", err))
		}
		return
	}
	if e.enrichmentSweepCursor == nil {
		e.enrichmentSweepCursor = forkrun.EnrichmentSweepCursor{}
	}
	if e.enrichmentSweepSkip == nil {
		e.enrichmentSweepSkip = map[string]bool{}
	}
	sweep := forkrun.NewEnrichmentSweep(runner.VLMCallCap, runner.EnrichmentIdentity, e.enrichmentSweepSkip)
	candidates, err := rows.SweepCandidates(e.ctx, sweep, e.enrichmentSweepCursor)
	if err != nil {
		if !errors.Is(err, context.Canceled) {
			common.Warn(fmt.Sprintf("fork enrichment sweep: %v", err))
		}
		return
	}
	for _, c := range candidates {
		_, err := e.sweepEnrichmentRow(rows, c, sweep)
		// A row not re-decided is no trial head until it is (code review r1 F4).
		sweep.Decided(c.ID, err == nil)
		switch {
		case errors.Is(err, forkrun.ErrLeaseUnavailable):
		case err != nil:
			common.Warn(fmt.Sprintf("fork enrichment sweep of row %s (document %s): %v (retried next sweep)", c.ID, c.DocID, err))
		}
	}
}

func (e *Ingestor) sweepEnrichmentRow(rows forkrun.EnrichmentRows, c forkrun.EnrichmentCandidate, sweep forkrun.EnrichmentSweep) (string, error) {
	held, release, err := forkrun.HoldRunLease(e.ctx, c.DocID, fmt.Sprintf("%s:enrichment-sweep:%d", e.id, time.Now().UnixNano()))
	if err != nil {
		return "", err
	}
	defer release()
	return rows.SweepRow(held, e.enrichmentPublisher, c.ID, sweep)
}

// startForkEnrichmentMarkers runs the enrichment marker pass at startup and
// then on its own ticker (design S6 §3), in its own goroutine so a pass of
// slow plans never delays the purge sweep.
func (e *Ingestor) startForkEnrichmentMarkers() {
	db := dao.DB
	// Off fork mode the pass would read fork tables (the source's profile and
	// document config): it does not start (rebase invariant L57).
	if db == nil || !forkmode.Enabled() {
		return
	}
	e.forkSweepWg.Add(1)
	go func() {
		defer e.forkSweepWg.Done()
		e.sweepForkEnrichmentMarkers(db)
		ticker := time.NewTicker(forkSweepInterval)
		defer ticker.Stop()
		for {
			select {
			case <-e.ctx.Done():
				return
			case <-ticker.C:
				e.sweepForkEnrichmentMarkers(db)
			}
		}
	}()
}

// sweepForkEnrichmentMarkers is one marker pass: up to
// forkrun.EnrichmentMarkerBatch due markers from where the previous pass
// stopped, each resolved under its document's run lease
// (forkrun.EnrichmentBackfill.ResolveMarker) with the ingestor's plan process,
// store and publisher.
func (e *Ingestor) sweepForkEnrichmentMarkers(db *gorm.DB) {
	rows := forkrun.EnrichmentRows{DB: db}
	runner, err := e.forkRunner()
	if err != nil {
		// Without a fork runner no marker can be planned: warn only when some wait.
		if waiting, _, listErr := rows.DueMarkers(e.ctx, ""); listErr == nil && len(waiting) > 0 {
			common.Warn(fmt.Sprintf("fork enrichment markers: %v", err))
		}
		return
	}
	markers, next, err := rows.DueMarkers(e.ctx, e.enrichmentMarkerCursor)
	if err != nil {
		if !errors.Is(err, context.Canceled) {
			common.Warn(fmt.Sprintf("fork enrichment markers: %v", err))
		}
		return
	}
	e.enrichmentMarkerCursor = next
	backfill := &forkrun.EnrichmentBackfill{Planner: runner.Sidecar, Store: runner.Store, Rows: rows, Publisher: e.enrichmentPublisher, Owner: e.id,
		LargeSourceLock: runner.LargeSourceLock, LockTTL: runner.LockTTL, LockRenewEvery: runner.LockRenewEvery}
	for _, m := range markers {
		if e.ctx.Err() != nil {
			return
		}
		outcome, err := backfill.ResolveMarker(e.ctx, m)
		switch {
		case outcome == forkrun.MarkerRefused:
			common.Warn("fork enrichment backfill refused by the plan; the document is not enriched until another config change",
				zap.String("doc_id", m.DocID), zap.Error(err))
		case outcome == forkrun.MarkerQueued && err != nil:
			common.Warn(fmt.Sprintf("fork enrichment backfill of document %s: %v (the row sweep publishes the row)", m.DocID, err))
		case err != nil && !errors.Is(err, context.Canceled):
			common.Warn(fmt.Sprintf("fork enrichment backfill of document %s (%s): %v", m.DocID, outcome, err))
		}
	}
}
