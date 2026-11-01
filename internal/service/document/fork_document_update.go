package document

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"reflect"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forksettings"
	"ragflow/internal/forksettings/validate"
	"ragflow/internal/ingestion/forkrun"

	"go.uber.org/zap"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// The fork's document PATCH on fork-profile datasets (Gate F slice F-e,
// rebase invariant L31): UpdateDocumentReq in the validator worker on the raw
// body, the fork's ownership checks and messages, then the Go port of the
// route's config path (forksettings.PlanDocumentPatch) with the lab's order:
// every refusal and the reset precondition before any write (F-SET-10), the
// config merged into the document's existing fork_document_config row only.

// ForkSettingsMode reports whether the document PATCH is the fork's: on the
// qdrant engine every dataset is fork-profile (rebase invariant L18).
func (s *DocumentService) ForkSettingsMode() bool {
	return s != nil && s.docEngine != nil && s.docEngine.GetType() == "qdrant"
}

// errForkPriorParse is reset_document_for_reparse's refusal
// (document_api_service.py:130-132): the prior parse is in flight (its latest
// ingestion task is CREATED, SCHEDULED, RUNNING or STOPPING, plan v2.3 V22-8).
const errForkPriorParse = "The prior parse is still active or being cleaned; stop it and wait before reparsing."

func forkDocumentRefusal(message string) *validate.RouteError {
	return &validate.RouteError{Status: http.StatusOK, Code: common.CodeDataError, Message: message}
}

// forkRunStatus is the fork's document `run` for a Go ingestion task status
// (no task: never started).
func forkRunStatus(task *entity.IngestionTask) entity.TaskStatus {
	if task == nil {
		return entity.TaskStatusUnstart
	}
	switch task.Status {
	case common.CREATED, common.SCHEDULED:
		return entity.TaskStatusSchedule
	case common.RUNNING, common.STOPPING:
		return entity.TaskStatusRunning
	case common.COMPLETED:
		return entity.TaskStatusDone
	case common.FAILED:
		return entity.TaskStatusFail
	case common.STOPPED:
		return entity.TaskStatusCancel
	}
	return entity.TaskStatusUnstart
}

// UpdateForkDocument is PATCH /datasets/<id>/documents/<doc> on the
// fork-profile engine (update_document, document_api.py:274-386). Order:
// the validator (an uncaught exception or the explicit null-name refusal
// answers first), the ownership checks with the fork's messages,
// UpdateDocumentReq's message (102), the stored fork row (a document without
// one is refused: rows are never created here), PlanDocumentPatch, the
// pipeline refusal (F20), the reset precondition and admission (lab
// F-SET-10, L32), then meta_fields, the rename, the config path (write,
// enrichment trigger, reset) and enabled. A refusal is a *validate.RouteError.
func (s *DocumentService) UpdateForkDocument(ctx context.Context, tenantID, datasetID, documentID string, contentType *string, body []byte) (*UpdateDatasetDocumentResponse, error) {
	validator, err := validate.Validators()
	if err != nil {
		return nil, validate.Failure(err)
	}
	answer, err := validator.Validate(ctx, validate.Request{Kind: validate.DocumentUpdate, ContentType: contentType, Body: body})
	if err != nil {
		return nil, validate.Failure(err)
	}
	if refusal := validate.DocumentEarlyError(answer); refusal != nil {
		return nil, refusal
	}

	kb, err := s.kbDAO.GetByIDAndTenantID(ctx, dao.DB, datasetID, tenantID)
	if err != nil {
		if dao.IsNotFoundErr(err) {
			return nil, forkDocumentRefusal("you don't own the dataset")
		}
		return nil, forkDocumentRefusal("Can't find this dataset!")
	}
	doc, err := s.documentDAO.GetByDocumentIDAndDatasetID(ctx, dao.DB, documentID, datasetID)
	if err != nil {
		if dao.IsNotFoundErr(err) {
			return nil, forkDocumentRefusal("the dataset doesn't own the document")
		}
		return nil, validate.Failure(err)
	}
	if refusal := validate.DocumentModelError(answer); refusal != nil {
		return nil, refusal
	}

	storedConfig, err := forkDocumentConfig(ctx, kb.ID, doc.ID)
	if errors.Is(err, dao.ErrNoDocumentConfig) {
		return nil, forkDocumentRefusal(err.Error())
	} else if err != nil {
		return nil, validate.Failure(err)
	}
	reqBody, err := forksettings.DecodeConfig(answer.DocumentBody)
	if err != nil {
		return nil, validate.Failure(err)
	}
	task, err := s.ingestionTaskDAO.GetByDocumentID(ctx, dao.DB, doc.ID)
	if err != nil {
		return nil, validate.Failure(err)
	}
	row := forksettings.DocumentRow{
		ParserID: entity.LegacyParserID(doc.ParserID), PipelineID: ptrString(doc.PipelineID), Run: forkRunStatus(task),
		Type: doc.Type, Name: ptrString(doc.Name), ChunkNum: doc.ChunkNum, TokenNum: doc.TokenNum, Progress: doc.Progress,
	}
	docsNamed := func(name string) ([]string, error) {
		docs, err := s.documentDAO.GetByNameAndKBID(ctx, dao.DB, name, doc.KbID)
		if err != nil {
			return nil, err
		}
		names := make([]string, 0, len(docs))
		for _, d := range docs {
			names = append(names, ptrString(d.Name))
		}
		return names, nil
	}
	plan, err := forksettings.PlanDocumentPatch(reqBody, row, storedConfig, forksettings.ProductionEnv(), docsNamed)
	if err != nil {
		return nil, validate.Failure(err)
	}
	if plan.Refusal != nil {
		return nil, &validate.RouteError{Status: http.StatusOK, Code: plan.Refusal.Code, Message: plan.Refusal.Message}
	}
	if pipeline, ok := reqBody["pipeline_id"].(string); ok && pipeline != "" {
		return nil, forkDocumentRefusal("custom pipelines are refused in fork-profile datasets")
	}

	effects := &forkPatchEffects{s: s, ctx: ctx, kb: kb, doc: doc}
	for _, step := range plan.Steps {
		if step.Kind == forksettings.StepWriteConfig {
			effects.writes = append(effects.writes, step.Write)
		}
	}
	defer effects.release()
	if name, ok := reqBody["name"].(string); ok {
		effects.name = &name
	}
	if refusal, err := plan.Precheck(effects); err != nil {
		return nil, validate.Failure(err)
	} else if refusal != nil {
		return nil, &validate.RouteError{Status: http.StatusOK, Code: refusal.Code, Message: refusal.Message}
	}

	// The rename's refusal (indexed chunks the lab cannot rename, a failed
	// probe) comes before meta_fields, the name and the config (F-SET-10).
	// The rename below applies this one check's answer: a second check after
	// the meta_fields write could refuse with the metadata already replaced.
	var rename *string
	renameSQLOnly := false
	if name, ok := reqBody["name"].(string); ok && name != ptrString(doc.Name) {
		sqlOnly, err := s.checkRename(ctx, doc, kb.TenantID)
		if err != nil {
			return nil, forkDocumentRefusal(err.Error())
		}
		rename, renameSQLOnly = &name, sqlOnly
	}
	if _, ok := reqBody["meta_fields"]; ok {
		var meta map[string]any
		if len(answer.Model.MetaFields) > 0 {
			if err := json.Unmarshal(answer.Model.MetaFields, &meta); err != nil {
				return nil, validate.Failure(err)
			}
		}
		if err := s.replaceDocumentMetadata(ctx, doc.ID, meta); err != nil {
			return nil, forkDocumentRefusal(err.Error())
		}
	}
	if rename != nil {
		if err := s.applyDocumentRename(ctx, doc, kb, *rename, renameSQLOnly); err != nil {
			return nil, forkDocumentRefusal(err.Error())
		}
	}
	if refusal, err := plan.Execute(effects); err != nil {
		return nil, forkDocumentRefusal(err.Error())
	} else if refusal != nil {
		return nil, &validate.RouteError{Status: http.StatusOK, Code: refusal.Code, Message: refusal.Message}
	}
	if _, ok := reqBody["enabled"]; ok && answer.Model.Enabled != nil {
		enabled, err := answer.Model.Enabled.Int64()
		if err != nil {
			return nil, validate.Failure(err)
		}
		current, err := s.documentDAO.GetByID(ctx, dao.DB, doc.ID)
		if err != nil {
			return nil, validate.Failure(err)
		}
		if err := s.updateDocumentStatusOnly(ctx, current, kb, int(enabled)); err != nil {
			return nil, &validate.RouteError{Status: http.StatusOK, Code: common.CodeServerError, Message: err.Error()}
		}
	}

	updated, err := s.documentDAO.GetByID(ctx, dao.DB, doc.ID)
	if err != nil {
		return nil, forkDocumentRefusal(fmt.Sprintf("Can not get document by id:%s", doc.ID))
	}
	metaFields := map[string]interface{}{}
	if s.docEngine != nil && s.metadataSvc != nil {
		metaFields, _ = s.GetDocumentMetadataByID(ctx, updated.ID)
	}
	resp, err := s.toUpdateDatasetDocumentResponse(ctx, updated, metaFields)
	if err != nil {
		return nil, validate.Failure(err)
	}
	return resp, nil
}

// forkDocumentConfig reads a document's fork config with the ports' value
// model (json.Number).
func forkDocumentConfig(ctx context.Context, kbID, docID string) (map[string]any, error) {
	configs, err := dao.NewForkProfileDAO().DocumentConfigs(ctx, dao.DB, kbID, []string{docID})
	if err != nil {
		return nil, err
	}
	config, ok := configs[docID]
	if !ok {
		return nil, fmt.Errorf("%w: %s", dao.ErrNoDocumentConfig, docID)
	}
	return config, nil
}

func ptrString(s *string) string {
	if s == nil {
		return ""
	}
	return *s
}

// forkPatchEffects are a fork PATCH's side effects (forksettings.
// DocumentEffects). The reset path (Gate F F-g, plan v2 F6): CheckReset takes
// the document's run lease (forkrun.GuardForkDocuments), answers the fork's
// prior-parse refusal and admits the would-be document (L32) before any write;
// Reset, under that lease, purges the fork output (Guard.Purge) and resets the
// document (resetForkDocument). Every refusal is CheckReset's: once the lease
// is held Reset answers no refusal, only a failure.
type forkPatchEffects struct {
	s       *DocumentService
	ctx     context.Context
	kb      *entity.Knowledgebase
	doc     *entity.Document
	name    *string
	guard   *forkrun.Guard
	checked bool
	// wouldBe and judged are the document and configuration (run value
	// model) CheckReset admitted; nil when the guard holds no fork document.
	wouldBe *entity.Document
	judged  map[string]any
	// writes are the plan's config writes in order; written counts those
	// WriteParserConfig has made.
	writes  []forksettings.ConfigWrite
	written int
}

func (e *forkPatchEffects) release() {
	if e.guard != nil {
		e.guard.Release()
	}
}

// CheckReset takes the run lease (held until the PATCH ends), refuses an
// in-flight prior parse with the fork's message and admits the document as
// it will be re-parsed (new parser, pipeline and name, and config, the
// plan's parser_config after all its writes), before any write.
func (e *forkPatchEffects) CheckReset(r forksettings.Reset, config map[string]any) (*forksettings.Refusal, error) {
	if e.checked {
		return nil, nil
	}
	if e.guard == nil {
		guard, err := forkrun.GuardForkDocuments(e.ctx, e.kb.TenantID, e.doc.KbID, e.doc.ID)
		if err != nil {
			return &forksettings.Refusal{Code: common.CodeDataError, Message: err.Error()}, nil
		}
		e.guard = guard
	}
	task, err := e.s.ingestionTaskDAO.GetByDocumentID(e.ctx, dao.DB, e.doc.ID)
	if err != nil {
		return nil, err
	}
	if task != nil && common.IsActiveTaskStatus(task.Status) {
		return &forksettings.Refusal{Code: common.CodeDataError, Message: errForkPriorParse}, nil
	}
	if e.guard.Holds(e.doc.ID) {
		wouldBe := *e.doc
		if r.ParserID != nil {
			wouldBe.ParserID = entity.GoParserID(*r.ParserID)
		}
		if r.PipelineID != nil {
			pipelineID := *r.PipelineID
			wouldBe.PipelineID = &pipelineID
		}
		if e.name != nil {
			name := *e.name
			wouldBe.Name = &name
		}
		if err := e.s.admitForkReparseAs(e.ctx, &wouldBe, config); err != nil {
			return &forksettings.Refusal{Code: common.CodeDataError, Message: err.Error()}, nil
		}
		judged, err := forkrun.RunConfig(config)
		if err != nil {
			return nil, err
		}
		e.wouldBe, e.judged = &wouldBe, judged
	}
	e.checked = true
	return nil, nil
}

// recheckWritten admits the configuration the run will read, as the row now
// stands with the PATCH's remaining writes folded over it, when it differs
// from the one CheckReset admitted: a concurrent config-only PATCH of the
// document (no reset, so no lease) may have written between the plan's read
// and this PATCH's write, which merges over it. Both sides are compared in
// the run's value model (forkrun.RunConfig). A refusal is answered as an
// error before the purge: the config is written, nothing is purged
// (f_g_report deviation 2's class).
func (e *forkPatchEffects) recheckWritten(ctx context.Context) error {
	if e.wouldBe == nil {
		return nil
	}
	config, err := forkDocumentConfig(ctx, e.doc.KbID, e.doc.ID)
	if err != nil {
		return err
	}
	for _, w := range e.writes[e.written:] {
		after, written, err := forksettings.ApplyConfigWrite(config, w)
		if err != nil {
			return err
		}
		if written {
			config = after
		}
	}
	row, err := forkrun.RunConfig(config)
	if err != nil {
		return err
	}
	if reflect.DeepEqual(row, e.judged) {
		return nil
	}
	if err := e.s.admitForkReparseAs(ctx, e.wouldBe, config); err != nil {
		return fmt.Errorf("the document's configuration changed concurrently and is not admitted; nothing was purged: %w", err)
	}
	e.judged = row
	return nil
}

// errResetUnchecked is a Reset without its CheckReset: the plan runs
// Precheck before any step, so it is a programming error, answered before
// anything changes.
var errResetUnchecked = errors.New("document reset without its precheck (run lease and admission)")

// Reset purges the document's fork output under the lease CheckReset took
// and resets the document for a re-parse (resetForkDocument). It answers no
// refusal: everything that refuses is CheckReset's, before the PATCH wrote
// anything (lab F-SET-10). Before the purge it re-admits the row's config
// when a concurrent writer changed it (recheckWritten). A failure here comes
// after the PATCH's writes and is answered as an error; every step is
// idempotent, so a re-parse with delete, or the next reset, completes it.
func (e *forkPatchEffects) Reset(r forksettings.Reset) (*forksettings.Refusal, error) {
	if e.guard == nil || !e.checked {
		return nil, errResetUnchecked
	}
	// Everything under the lease runs on its context: a lost lease stops it.
	leaseCtx := e.guard.Context(e.ctx)
	if err := e.recheckWritten(leaseCtx); err != nil {
		return nil, err
	}
	if err := e.guard.Purge(); err != nil {
		return nil, err
	}
	var parserID *string
	if r.ParserID != nil {
		id := entity.GoParserID(*r.ParserID)
		parserID = &id
	}
	return nil, e.s.resetForkDocument(leaseCtx, e.doc.ID, e.doc.KbID, parserID, r.PipelineID)
}

// resetForkDocument is the rest of reset_document_for_reparse
// (document_api_service.py:108-177) for a fork-profile document whose fork
// output the caller purged under its run lease (Gate F F-g, plan v2 F6):
//
//   - the ingestion task row is reset so the document's run derives UNSTART
//     (Go has no document.run column; forkRunStatus and docRunFromTasks read
//     the latest task) by resetDocumentTasks: a queued row is superseded
//     before it goes, a settled row is deleted only while it is still
//     settled, and every row is re-read until none is left, so a parse request
//     that queues the document before the step's last read (IngestDocuments
//     takes no lease; the lease keeps its task from RUNNING, L24) is
//     superseded, never deleted with its run log left open; one queued after
//     that read keeps its row and runs once the lease is released. A RUNNING or
//     STOPPING row (a lost lease, or a writer that bypasses it) fails the
//     reset (fail closed; the purge is the one step before it). The caller
//     runs this on the guard's lease context, so a lost lease stops it;
//   - one transaction on the document row (locked first, then the
//     knowledgebase row: L18): progress 0, progress_msg "", the new parser
//     and pipeline when given, and the counters released unconditionally
//     (release_reparse_counters: the locked row's committed token, chunk and
//     duration counts, whatever token_num is).
//
// The text, vision, object, metadata and ledger cleanup the fork does in this
// function is Guard.Purge (L23), which runs before.
func (s *DocumentService) resetForkDocument(ctx context.Context, docID, kbID string, parserID, pipelineID *string) error {
	if err := s.resetDocumentTasks(ctx, docID); err != nil {
		return err
	}

	updates := map[string]any{"progress": 0, "progress_msg": ""}
	if parserID != nil {
		updates["parser_id"] = *parserID
	}
	if pipelineID != nil {
		updates["pipeline_id"] = *pipelineID
	}
	return dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var row entity.Document
		if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).Where("id = ? AND kb_id = ?", docID, kbID).
			First(&row).Error; err != nil {
			if errors.Is(err, gorm.ErrRecordNotFound) {
				return errors.New("document not found")
			}
			return err
		}
		if err := tx.Model(&entity.Document{}).Where("id = ?", docID).Updates(updates).Error; err != nil {
			return err
		}
		return releaseDocumentCounters(tx, docID, kbID)
	})
}

// WriteParserConfig merges the write into the document's existing fork row
// (forksettings.ApplyConfigWrite); it never creates a row.
func (e *forkPatchEffects) WriteParserConfig(w forksettings.ConfigWrite) error {
	_, err := dao.NewForkProfileDAO().UpdateDocumentConfig(e.ctx, dao.DB, e.doc.ID,
		func(_ *gorm.DB, stored map[string]any) (map[string]any, bool, error) {
			return forksettings.ApplyConfigWrite(stored, w)
		})
	if err == nil {
		e.written++
	}
	return err
}

// TriggerEnrichmentBackfill decides the fork's enrichment backfill on the
// re-read row and queues a decision through forkrun.EnrichmentBackfills: the
// document is planned once with its new configuration and its enrichment row
// created and published for the COMPLETED parse, under its run lease. A failure
// is logged by document; like the fork's trigger it never fails the PATCH.
func (e *forkPatchEffects) TriggerEnrichmentBackfill(old, next map[string]any) {
	decision := forksettings.EnrichmentBackfill(old, next, func() (forksettings.DocumentState, bool) {
		current, err := e.s.documentDAO.GetByID(e.ctx, dao.DB, e.doc.ID)
		if err != nil {
			return forksettings.DocumentState{}, false
		}
		config, err := forkDocumentConfig(e.ctx, current.KbID, current.ID)
		if err != nil {
			return forksettings.DocumentState{}, false
		}
		task, err := e.s.ingestionTaskDAO.GetByDocumentID(e.ctx, dao.DB, current.ID)
		if err != nil {
			return forksettings.DocumentState{}, false
		}
		return forksettings.DocumentState{ID: current.ID, Run: forkRunStatus(task), ParserConfig: config}, true
	})
	if decision == nil {
		return
	}
	backfill, err := forkrun.EnrichmentBackfills()
	if err != nil {
		common.Warn("document PATCH: the artifact-enrichment backfill was not queued", zap.String("document_id", decision.DocumentID), zap.Error(err))
		return
	}
	id, err := backfill.Queue(e.ctx, decision.DocumentID)
	if err != nil {
		reason := "the plan or the row create failed"
		switch {
		case errors.Is(err, forkrun.ErrLeaseUnavailable):
			reason = "a parse, enrichment run or purge of the document holds its run lease"
		case errors.Is(err, context.Canceled), errors.Is(err, context.DeadlineExceeded):
			reason = "the PATCH request ended before the backfill"
		case errors.Is(err, forkrun.ErrNotAdmitted):
			reason = "the plan refused the new configuration"
		}
		common.Warn("document PATCH: the artifact-enrichment backfill was not queued; the new configuration is not enriched until a re-parse or another config change",
			zap.String("document_id", decision.DocumentID), zap.String("reason", reason), zap.Error(err))
		return
	}
	if id != "" {
		common.Info("document PATCH: artifact-enrichment backfill queued", zap.String("document_id", decision.DocumentID), zap.String("task_id", id))
	}
}

// applyForkKB is the ingest request's apply_kb for a fork-profile document
// (Gate F F18; _run_sync, document_api.py:1639-1646): the dataset config's
// llm_id, enable_metadata and metadata are copied into the document's fork
// row (forksettings.ApplyKB) in one transaction that reads the profile and
// then locks the row (rebase invariant L18 order). It runs after the clear
// and before the enqueue, where the fork runs it. A document of a dataset
// without a fork profile is left as upstream Go leaves it (apply_kb is not
// read there); a fork document without its row is refused by name.
func applyForkKB(ctx context.Context, doc *entity.Document) error {
	profiles := dao.NewForkProfileDAO()
	return dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		_, datasetConfig, fork, err := profiles.ProfileConfig(ctx, tx, doc.KbID)
		if err != nil {
			return fmt.Errorf("apply_kb: read the fork config of dataset %s: %w", doc.KbID, err)
		}
		if !fork {
			return nil
		}
		_, err = profiles.UpdateDocumentConfig(ctx, tx, doc.ID, func(_ *gorm.DB, stored map[string]any) (map[string]any, bool, error) {
			// The fork sets the keys on its loaded copy of the config and then
			// merges that copy into the stored row (update_parser_config's
			// dfs_update), so a dict metadata merges into the row's.
			loaded, err := copyConfig(stored)
			if err != nil {
				return nil, false, err
			}
			write, err := forksettings.ApplyKB(map[string]any{"apply_kb": true}, loaded,
				func() (any, bool, error) { return datasetConfig, true, nil })
			if err != nil || write == nil {
				return nil, false, err
			}
			return forksettings.ApplyConfigWrite(stored, *write)
		})
		if err != nil {
			return fmt.Errorf("apply_kb: %w", err)
		}
		return nil
	})
}

// checkForkKB answers applyForkKB's refusal before any write: a document of
// a fork-profile dataset without its fork_document_config row. The parse
// start runs it before the clear; applyForkKB still refuses a row that went
// missing in between.
func checkForkKB(ctx context.Context, doc *entity.Document) error {
	return checkForkDocumentRow(ctx, doc, "apply_kb")
}

// checkForkDocumentRow refuses, before any write, a document of a
// fork-profile dataset without its fork_document_config row, which the
// ingest request's key (apply_kb, enable_vision_rag) would write into.
func checkForkDocumentRow(ctx context.Context, doc *entity.Document, key string) error {
	profiles := dao.NewForkProfileDAO()
	_, _, fork, err := profiles.ProfileConfig(ctx, dao.DB, doc.KbID)
	if err != nil {
		return fmt.Errorf("%s: read the fork config of dataset %s: %w", key, doc.KbID, err)
	}
	if !fork {
		return nil
	}
	configs, err := profiles.DocumentConfigs(ctx, dao.DB, doc.KbID, []string{doc.ID})
	if err != nil {
		return fmt.Errorf("%s: %w", key, err)
	}
	if _, ok := configs[doc.ID]; !ok {
		return fmt.Errorf("%s: %w: %s", key, dao.ErrNoDocumentConfig, doc.ID)
	}
	return nil
}

// errIngestVisionToggle is _run_sync's answer to a present enable_vision_rag
// that is not a boolean (document_api.py:1570-1571, ARGUMENT_ERROR).
var errIngestVisionToggle = errors.New(`"enable_vision_rag" must be a boolean.`)

// ingestVisionToggle reads the ingest request's enable_vision_rag: nil when
// the key is absent, errIngestVisionToggle for any value but a JSON boolean
// (null included, as the fork's isinstance check).
func ingestVisionToggle(raw json.RawMessage) (*bool, error) {
	if len(raw) == 0 {
		return nil, nil
	}
	var value any
	if err := json.Unmarshal(raw, &value); err != nil {
		return nil, errIngestVisionToggle
	}
	toggle, ok := value.(bool)
	if !ok {
		return nil, errIngestVisionToggle
	}
	return &toggle, nil
}

// applyForkVisionToggle is the ingest request's enable_vision_rag for a
// fork-profile document (_run_sync, document_api.py:1627-1630: the
// document's parser_config gets the key, whatever `run` is): the value is
// merged into the document's fork row (profile read, then the row locked,
// L18). A document of a dataset without a fork profile is left as upstream
// Go leaves it; a fork document without its row is refused by name. The
// run's effective vision config then reads it as the fork's does (a
// document-level false opts out; a true never enables vision on a dataset
// without it).
func applyForkVisionToggle(ctx context.Context, doc *entity.Document, enabled bool) error {
	profiles := dao.NewForkProfileDAO()
	return dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		_, _, fork, err := profiles.ProfileConfig(ctx, tx, doc.KbID)
		if err != nil {
			return fmt.Errorf("enable_vision_rag: read the fork config of dataset %s: %w", doc.KbID, err)
		}
		if !fork {
			return nil
		}
		_, err = profiles.UpdateDocumentConfig(ctx, tx, doc.ID, func(_ *gorm.DB, stored map[string]any) (map[string]any, bool, error) {
			return forksettings.ApplyConfigWrite(stored, forksettings.ConfigWrite{Config: map[string]any{"enable_vision_rag": enabled}})
		})
		if err != nil {
			return fmt.Errorf("enable_vision_rag: %w", err)
		}
		return nil
	})
}

// copyConfig is a deep copy of a decoded config (number tokens kept).
func copyConfig(config map[string]any) (map[string]any, error) {
	raw, err := json.Marshal(config)
	if err != nil {
		return nil, err
	}
	return forksettings.DecodeConfig(raw)
}
