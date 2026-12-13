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
	"ragflow/internal/forkmode"
	"ragflow/internal/forkprofile"
	"ragflow/internal/forksettings"
	"ragflow/internal/forksettings/validate"
	"ragflow/internal/ingestion/forkrun"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// The fork's document PATCH on fork-profile datasets (Gate F slice F-e,
// rebase invariant L31): UpdateDocumentReq in the validator worker on the raw
// body, the fork's ownership checks and messages, then the Go port of the
// route's config path (forksettings.PlanDocumentPatch) with the lab's order:
// every refusal and the reset precondition before any write (F-SET-10), the
// config merged into the document's existing fork_document_config row only.

// ForkDataset reports whether the dataset carries a fork profile
// (forkprofile.Of); off fork mode it reads nothing and answers false.
func (s *DocumentService) ForkDataset(ctx context.Context, datasetID string) (bool, error) {
	profile, err := forkprofile.Of(ctx, dao.DB, datasetID)
	if err != nil {
		return false, fmt.Errorf("fork profile of dataset %s: %w", datasetID, err)
	}
	return profile != nil, nil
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
// F-SET-10, L32) and the rename's refusal, then the plan's Execute: the
// resets, meta_fields and the rename (BeforeWrites), the config write and
// the enrichment trigger (register RC-120), then the reset's new parser and
// pipeline (commitReset), then enabled. A refusal is a
// *validate.RouteError.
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
	// probe) comes before any write (F-SET-10). BeforeWrites applies this one
	// check's answer: a second check after the meta_fields write could refuse
	// with the metadata already replaced.
	if name, ok := reqBody["name"].(string); ok && name != ptrString(doc.Name) {
		sqlOnly, err := s.checkRename(ctx, doc, kb.TenantID)
		if err != nil {
			return nil, forkDocumentRefusal(err.Error())
		}
		effects.rename, effects.renameSQLOnly = &name, sqlOnly
	}
	if _, ok := reqBody["meta_fields"]; ok {
		var meta map[string]any
		if len(answer.Model.MetaFields) > 0 {
			if err := json.Unmarshal(answer.Model.MetaFields, &meta); err != nil {
				return nil, validate.Failure(err)
			}
		}
		effects.writeMeta, effects.meta = true, meta
	}
	if refusal, err := plan.Execute(effects); err != nil {
		return nil, forkDocumentRefusal(err.Error())
	} else if refusal != nil {
		return nil, &validate.RouteError{Status: http.StatusOK, Code: refusal.Code, Message: refusal.Message}
	}
	if err := effects.commitReset(); err != nil {
		return nil, forkDocumentRefusal(err.Error())
	}
	if _, ok := reqBody["enabled"]; ok && answer.Model.Enabled != nil {
		enabled, err := answer.Model.Enabled.Int64()
		if err != nil {
			return nil, validate.Failure(err)
		}
		// Under the reset's lease, as the plan's writes (RC-120 G4): a lost
		// lease ends this write too.
		leased := effects.guard.Context(ctx)
		current, err := s.documentDAO.GetByID(leased, dao.DB, doc.ID)
		if err != nil {
			return nil, validate.Failure(err)
		}
		if err := s.updateDocumentStatusOnly(leased, current, kb, int(enabled)); err != nil {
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
// Reset, under that lease, purges the fork output (Guard.Purge), clears the
// compile store's rows (deleteCompiledProducts) and resets the document
// (resetForkDocument). Every refusal is CheckReset's: once the lease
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
	// meta (when writeMeta) and rename are the PATCH's meta_fields and new
	// name, decoded and checked before Execute; BeforeWrites writes them.
	writeMeta     bool
	meta          map[string]any
	rename        *string
	renameSQLOnly bool
	// reset records that a Reset ran; parserID and pipelineID are the new
	// parser (Go's id) and pipeline its resets asked for, which commitReset
	// writes after every other write of the PATCH.
	reset      bool
	parserID   *string
	pipelineID *string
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
// and this check, and this PATCH's write merges over it after the reset. Both
// sides are compared in the run's value model (forkrun.RunConfig). A refusal
// is answered as an error before the purge: nothing of this PATCH is written
// and nothing is purged.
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

// Reset resets the document for a re-parse under the lease CheckReset took.
// Its order is the re-parse clear's (clearParseResults): bump 1 of the Wiki
// dirty revision, the purge of the fork output (Guard.Purge), the compile
// store's compiled passes (deleteCompiledProducts), bump 2, the final compiled
// delete, and last resetForkDocument. The purge comes first: it can refuse (a
// held visual-graph fence answers a 102 that promises nothing was written), and
// it deletes only fork-store rows, so the compile store's variants are still
// there for the passes after it. The passes run when the compile store holds
// the dataset's collection; the bumps run whatever it holds. It answers no
// refusal: everything that refuses is CheckReset's, before the PATCH wrote
// anything (lab F-SET-10). Before the purge it re-admits the row's config
// when a concurrent writer changed it (recheckWritten). The PATCH's writes
// come after every reset (register RC-120): a failure here is answered as an
// error with the config, the name and meta_fields not written, so the same
// PATCH re-plans the same reset; every step is idempotent, and what ran before
// the failing step (the purge, the compiled passes) stands. The new parser and
// pipeline are recorded, not written: the planner reads them, so commitReset
// writes them last.
func (e *forkPatchEffects) Reset(r forksettings.Reset) (*forksettings.Refusal, error) {
	if e.guard == nil || !e.checked {
		return nil, errResetUnchecked
	}
	// Everything under the lease runs on its context: a lost lease stops it.
	leaseCtx := e.guard.Context(e.ctx)
	if err := e.recheckWritten(leaseCtx); err != nil {
		return nil, err
	}
	docID, kbID, tenantID := e.doc.ID, e.doc.KbID, e.kb.TenantID
	if err := bumpDocumentWikiDirty(leaseCtx, docID); err != nil {
		return nil, fmt.Errorf("bump the Wiki dirty revision of document %s before its reset: %w", docID, err)
	}
	if err := e.guard.Purge(); err != nil {
		return nil, err
	}
	compileExists := false
	if compile := e.s.compileStore(); compile != nil {
		exists, err := compile.ChunkStoreExists(leaseCtx, fmt.Sprintf("ragflow_%s", tenantID), kbID)
		if err != nil {
			return nil, fmt.Errorf("check the compile store of document %s: %w", docID, err)
		}
		compileExists = exists
	}
	if compileExists {
		if err := e.s.deleteCompiledProducts(leaseCtx, tenantID, kbID, docID); err != nil {
			return nil, err
		}
	}
	if err := bumpDocumentWikiDirty(leaseCtx, docID); err != nil {
		return nil, fmt.Errorf("bump the Wiki dirty revision of document %s after its compiled delete: %w", docID, err)
	}
	if compileExists {
		if err := e.s.deleteFinalCompiledProducts(leaseCtx, tenantID, kbID, docID); err != nil {
			return nil, err
		}
	}
	if err := e.s.resetForkDocument(leaseCtx, docID, kbID); err != nil {
		return nil, err
	}
	e.reset = true
	if r.ParserID != nil {
		id := entity.GoParserID(*r.ParserID)
		e.parserID = &id
	}
	if r.PipelineID != nil {
		id := *r.PipelineID
		e.pipelineID = &id
	}
	return nil, nil
}

// commitReset is the PATCH's last write when it reset the document (register
// RC-120, the fork design's final transaction): under the run lease, one
// transaction locks the document row, fails when its run started (a RUNNING
// or STOPPING task: a lost lease, or a writer that bypasses it) and writes
// the new parser and pipeline the resets asked for. Every other write of the
// PATCH comes before it, so a failure anywhere before leaves the parser and
// pipeline the planner reads old and the same PATCH re-plans the reset. The
// exception is a reset triggered by the config alone (OCR override, template
// group): its trigger is the config row, written before this step, so a
// failure here is not re-planned; the config and the reset are already in
// place, and only this run check is lost. A PATCH without a reset writes
// nothing here.
func (e *forkPatchEffects) commitReset() error {
	if !e.reset {
		return nil
	}
	updates := map[string]any{}
	if e.parserID != nil {
		updates["parser_id"] = *e.parserID
	}
	if e.pipelineID != nil {
		updates["pipeline_id"] = *e.pipelineID
	}
	return dao.DB.WithContext(e.guard.Context(e.ctx)).Transaction(func(tx *gorm.DB) error {
		var row entity.Document
		if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).Where("id = ? AND kb_id = ?", e.doc.ID, e.doc.KbID).
			First(&row).Error; err != nil {
			if errors.Is(err, gorm.ErrRecordNotFound) {
				return errors.New("document not found")
			}
			return err
		}
		task, err := e.s.ingestionTaskDAO.GetByDocumentID(tx.Statement.Context, tx, e.doc.ID)
		if err != nil {
			return err
		}
		if task != nil && common.IsRunningOrStopping(task.Status) {
			return fmt.Errorf("document %s: a parse started during the reset (%s); stop it and retry", e.doc.ID, task.Status)
		}
		if len(updates) == 0 {
			return nil
		}
		return tx.Model(&entity.Document{}).Where("id = ?", e.doc.ID).Updates(updates).Error
	})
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
//     knowledgebase row: L18): progress 0, progress_msg "", and the counters
//     released unconditionally (release_reparse_counters: the locked row's
//     committed token, chunk and duration counts, whatever token_num is).
//
// The text, vision, object, metadata and ledger cleanup the fork does in this
// function is Guard.Purge (L23), which runs before. The new parser and
// pipeline are not written here: the PATCH writes them last (commitReset,
// register RC-120).
func (s *DocumentService) resetForkDocument(ctx context.Context, docID, kbID string) error {
	if err := s.resetDocumentTasks(ctx, docID, taskTerminalMessageSuperseded); err != nil {
		return err
	}

	updates := map[string]any{"progress": 0, "progress_msg": ""}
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
// (forksettings.ApplyConfigWrite); it never creates a row. A write that
// changes an enrichment-override key also marks the document's enrichment due
// in the same transaction (design S6 §2 W-a), whatever its run state: the
// ingestor's marker pass plans it once no parse is in flight.
//
// It runs on the run lease's context when a reset holds one (a lost lease
// stops it), else on the request's.
func (e *forkPatchEffects) WriteParserConfig(w forksettings.ConfigWrite) error {
	ctx := e.guard.Context(e.ctx)
	_, err := dao.NewForkProfileDAO().UpdateDocumentConfig(ctx, dao.DB, e.doc.ID,
		func(tx *gorm.DB, stored map[string]any) (map[string]any, bool, error) {
			next, write, err := forksettings.ApplyConfigWrite(stored, w)
			if err != nil || !write || !forksettings.EnrichmentKeysChanged(stored, next) {
				return next, write, err
			}
			if err := forkrun.MarkEnrichmentDue(ctx, tx, []string{e.doc.ID}); err != nil {
				return nil, false, err
			}
			return next, write, nil
		})
	if err == nil {
		e.written++
	}
	return err
}

// BeforeWrites writes the PATCH's meta_fields (a whole-record replacement)
// and its rename (with checkRename's answer), after every reset: the purge
// deletes the document's metadata record (register RC-121). It runs on the
// run lease's context when a reset holds one, else on the request's.
func (e *forkPatchEffects) BeforeWrites() error {
	ctx := e.guard.Context(e.ctx)
	if e.writeMeta {
		if err := e.s.replaceDocumentMetadata(ctx, e.doc.ID, e.meta); err != nil {
			return err
		}
	}
	if e.rename != nil {
		return e.s.applyDocumentRename(ctx, e.doc, e.kb, *e.rename, e.renameSQLOnly)
	}
	return nil
}

// TriggerEnrichmentBackfill does nothing: the enrichment-due marker is written
// with the config (WriteParserConfig).
func (e *forkPatchEffects) TriggerEnrichmentBackfill(map[string]any, map[string]any) {}

// applyForkKB is the ingest request's apply_kb for a fork-profile document
// (Gate F F18; _run_sync, document_api.py:1639-1646): the dataset config's
// llm_id, enable_metadata and metadata are copied into the document's fork
// row (forksettings.ApplyKB) in one transaction that reads the profile and
// then locks the row (rebase invariant L18 order). It runs after the clear
// and before the enqueue, where the fork runs it. A document of a dataset
// without a fork profile is left as upstream Go leaves it (apply_kb is not
// read there); a fork document without its row is refused by name. It runs
// only after checkForkKB reported a fork profile, so off fork mode it is not
// reached.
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
func checkForkKB(ctx context.Context, doc *entity.Document) (bool, error) {
	return checkForkDocumentRow(ctx, doc, "apply_kb")
}

// checkForkDocumentRow refuses, before any write, a document of a
// fork-profile dataset without its fork_document_config row, which the
// ingest request's key (apply_kb, enable_vision_rag) would write into. It
// reports whether doc's dataset has a fork profile; off fork mode it reads
// nothing and reports false.
func checkForkDocumentRow(ctx context.Context, doc *entity.Document, key string) (bool, error) {
	if !forkmode.Enabled() {
		return false, nil
	}
	profiles := dao.NewForkProfileDAO()
	_, _, fork, err := profiles.ProfileConfig(ctx, dao.DB, doc.KbID)
	if err != nil {
		return false, fmt.Errorf("%s: read the fork config of dataset %s: %w", key, doc.KbID, err)
	}
	if !fork {
		return false, nil
	}
	configs, err := profiles.DocumentConfigs(ctx, dao.DB, doc.KbID, []string{doc.ID})
	if err != nil {
		return true, fmt.Errorf("%s: %w", key, err)
	}
	if _, ok := configs[doc.ID]; !ok {
		return true, fmt.Errorf("%s: %w: %s", key, dao.ErrNoDocumentConfig, doc.ID)
	}
	return true, nil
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
// without it). Off fork mode it reads nothing.
func applyForkVisionToggle(ctx context.Context, doc *entity.Document, enabled bool) error {
	if !forkmode.Enabled() {
		return nil
	}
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
