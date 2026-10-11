package document

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forksettings"
	"ragflow/internal/forksettings/validate"
	"ragflow/internal/ingestion/forkrun"

	"go.uber.org/zap"
	"gorm.io/gorm"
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
		if errors.Is(err, forksettings.ErrAudioDefaults) {
			return nil, forkDocumentRefusal(err.Error())
		}
		return nil, validate.Failure(err)
	}
	if plan.Refusal != nil {
		return nil, &validate.RouteError{Status: http.StatusOK, Code: plan.Refusal.Code, Message: plan.Refusal.Message}
	}
	if pipeline, ok := reqBody["pipeline_id"].(string); ok && pipeline != "" {
		return nil, forkDocumentRefusal("custom pipelines are refused in fork-profile datasets")
	}

	effects := &forkPatchEffects{s: s, ctx: ctx, kb: kb, doc: doc}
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
		if err := s.applyDocumentRename(ctx, doc, kb.TenantID, *rename, renameSQLOnly); err != nil {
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
// DocumentEffects). The reset path is the existing plan-before-purge one: the
// document's run lease (forkrun.GuardForkDocuments), the fork's prior-parse
// refusal, the admission of the would-be document (L32), the guard's purge
// and resetDocumentForReparse. F-g refines the reset itself (plan v2 F6).
type forkPatchEffects struct {
	s       *DocumentService
	ctx     context.Context
	kb      *entity.Knowledgebase
	doc     *entity.Document
	name    *string
	guard   *forkrun.Guard
	checked bool
}

func (e *forkPatchEffects) release() {
	if e.guard != nil {
		e.guard.Release()
	}
}

// CheckReset takes the run lease (held until the PATCH ends), refuses an
// in-flight prior parse with the fork's message and admits the document as
// it will be re-parsed (new parser, pipeline and name), before any write.
func (e *forkPatchEffects) CheckReset(r forksettings.Reset) (*forksettings.Refusal, error) {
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
		if err := e.s.admitForkReparse(e.ctx, &wouldBe); err != nil {
			return &forksettings.Refusal{Code: common.CodeDataError, Message: err.Error()}, nil
		}
	}
	e.checked = true
	return nil, nil
}

// Reset purges the document's fork output under the held lease and resets it
// for a reparse (the row re-read, so a second reset of one PATCH sees the
// first one's counters).
func (e *forkPatchEffects) Reset(r forksettings.Reset) (*forksettings.Refusal, error) {
	if e.guard == nil {
		if refusal, err := e.CheckReset(r); refusal != nil || err != nil {
			return refusal, err
		}
	}
	if err := e.guard.Purge(); err != nil {
		return nil, err
	}
	current, err := e.s.documentDAO.GetByID(e.ctx, dao.DB, e.doc.ID)
	if err != nil {
		return nil, err
	}
	var parserID *string
	if r.ParserID != nil {
		id := entity.GoParserID(*r.ParserID)
		parserID = &id
	}
	return nil, e.s.resetDocumentForReparse(e.ctx, current, e.kb.TenantID, parserID, r.PipelineID)
}

// WriteParserConfig merges the write into the document's existing fork row
// (forksettings.ApplyConfigWrite); it never creates a row.
func (e *forkPatchEffects) WriteParserConfig(w forksettings.ConfigWrite) error {
	_, err := dao.NewForkProfileDAO().UpdateDocumentConfig(e.ctx, dao.DB, e.doc.ID,
		func(_ *gorm.DB, stored map[string]any) (map[string]any, bool, error) {
			return forksettings.ApplyConfigWrite(stored, w)
		})
	return err
}

// TriggerEnrichmentBackfill decides the fork's enrichment backfill on the
// re-read row; the lab has no artifact-enrichment queue, so a queued decision
// is logged by name (never a silent no-op; the fork's trigger never fails the
// PATCH either).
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
	if decision != nil {
		common.Warn("document PATCH: the fork would queue an artifact-enrichment backfill; the lab serves no enrichment queue (lab deferral fork_enrichment_backfill)",
			zap.String("document_id", decision.DocumentID))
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
