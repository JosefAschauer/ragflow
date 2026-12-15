package document

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"maps"
	"math/big"
	"path/filepath"

	"ragflow/internal/permission"
	"ragflow/internal/service"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/entity"
	"ragflow/internal/forkprofile"
	componentpkg "ragflow/internal/ingestion/component"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/knowledge_compile"
	pipelinepkg "ragflow/internal/ingestion/pipeline"
	permissionresponse "ragflow/internal/permission/response"
	"ragflow/internal/pyvalue"
	"ragflow/internal/service/datasetversion"
	"ragflow/internal/tokenizer"
	"ragflow/internal/utility"

	"go.uber.org/zap"
	"gorm.io/gorm"
)

// ErrDocumentNameTaken is returned when a restore cannot put a document back
// under its recorded name because another document of the dataset holds it.
var ErrDocumentNameTaken = errors.New("another document of the dataset already holds that name")

func (s *DocumentService) BatchUpdateDocumentStatus(ctx context.Context, datasetID, status string, documentIDs []string) (map[string]interface{}, common.ErrorCode, error) {
	statusInt, convErr := strconv.Atoi(status)
	if convErr != nil {
		return nil, common.CodeArgumentError, fmt.Errorf("invalid status: %s", status)
	}

	result := make(map[string]interface{}, len(documentIDs))
	hasError := false

	documents, err := s.documentDAO.GetByIDs(ctx, dao.DB, documentIDs)
	if err != nil {
		return nil, common.CodeServerError, fmt.Errorf("failed to fetch documents: %w", err)
	}
	documentByID := make(map[string]*entity.Document, len(documents))
	for _, doc := range documents {
		documentByID[doc.ID] = doc
	}
	inDataset := make([]string, 0, len(documentIDs))
	for _, id := range documentIDs {
		if doc := documentByID[id]; doc != nil && doc.KbID == datasetID {
			inDataset = append(inDataset, id)
		}
	}
	checkWrite := service.PrepareDocumentWriteCheck(ctx, datasetID, inDataset, permission.OperationUpdate, permission.OperationUpdate)
	accessibleDocuments := make(map[string]*entity.Document, len(documentIDs))
	var permissionDenied error
	otherFailures := 0
	for _, docID := range documentIDs {
		doc, ok := documentByID[docID]
		if !ok || doc.KbID != datasetID {
			result[docID] = map[string]string{"error": "Document not found in this dataset."}
			otherFailures++
			hasError = true
			continue
		}
		if err := checkWrite(doc.ID); err != nil {
			_, normalizedErr := permissionresponse.Normalize(err)
			result[docID] = map[string]string{"error": normalizedErr.Error()}
			if permissionresponse.IsPermissionError(err) {
				permissionDenied = err
			} else {
				otherFailures++
			}
			hasError = true
			continue
		}
		accessibleDocuments[docID] = doc
	}
	if len(accessibleDocuments) == 0 {
		if hasError {
			if permissionDenied != nil && otherFailures == 0 {
				code, normalizedErr := permissionresponse.Normalize(permissionDenied)
				return result, code, normalizedErr
			}
			return result, common.CodeServerError, fmt.Errorf("partial failure: %v", result)
		}
		return result, common.CodeSuccess, nil
	}
	kb, err := s.kbDAO.GetByID(ctx, dao.DB, datasetID)
	if err != nil {
		return result, common.CodeDataError, fmt.Errorf("dataset not found")
	}

	// changed collects the documents this call actually moved, so the dataset
	// timeline records one version for the switch instead of one per document.
	changed := make([]DocumentStatusChange, 0, len(accessibleDocuments))
	for _, docID := range documentIDs {
		doc, ok := accessibleDocuments[docID]
		if !ok {
			continue
		}

		currentStatus := ""
		if doc.Status != nil {
			currentStatus = *doc.Status
		}
		if currentStatus == status {
			result[docID] = map[string]string{"status": status}
			continue
		}
		previousStatus := interface{}(nil)
		if doc.Status != nil {
			previousStatus = *doc.Status
		}
		after, err := s.writeStatusTx(ctx, kb.TenantID, doc.KbID, docID, status)
		if err != nil {
			result[docID] = map[string]string{"error": "Database error (Document update): " + err.Error()}
			hasError = true
			continue
		}

		if doc.ChunkNum > 0 {
			if s.docEngine == nil {
				msg := "Document store update failed: document engine not initialized"
				if revertErr := s.revertStatusToggle(ctx, kb.TenantID, doc.KbID, docID, status, previousStatus, false, false); revertErr != nil {
					msg += "; " + revertErr.Error()
				}
				after()
				result[docID] = map[string]string{"error": msg}
				hasError = true
				continue
			}
			err = s.updateDocumentChunkAvailability(ctx, kb.TenantID, doc.KbID, docID, statusInt)
			if err != nil {
				// Earlier 1,000-id batches may already carry the new availability.
				revertErr := s.revertStatusToggle(ctx, kb.TenantID, doc.KbID, docID, status, previousStatus, true, false)
				after()
				msg := err.Error()
				if strings.Contains(msg, "3022") {
					msg = "Document store table missing."
				} else {
					msg = "Document store update failed: " + msg
				}
				if revertErr != nil {
					msg += "; " + revertErr.Error()
				}
				result[docID] = map[string]string{"error": msg}
				hasError = true
				continue
			}
			// Vision points follow the text availability, inside the same
			// chunk_num guard as the fork (document_api.py:2192-2222). Unlike the
			// fork, a failure restores the status and the availability written so
			// far, so the retry is not answered by the equal-status early return
			// while the vision points keep the old availability (fork defect F-V-2).
			if err := forkrun.SetVisionDocAvailability(ctx, s.docEngine, kb.TenantID, doc.KbID, docID, statusInt); err != nil {
				msg := "Vision availability update failed: " + err.Error()
				if revertErr := s.revertStatusToggle(ctx, kb.TenantID, doc.KbID, docID, status, previousStatus, true, true); revertErr != nil {
					msg += "; " + revertErr.Error()
				}
				after()
				result[docID] = map[string]string{"error": msg}
				hasError = true
				continue
			}
		}
		after()
		result[docID] = map[string]string{"status": status}
		changed = append(changed, DocumentStatusChange{
			DocumentID: docID,
			DatasetID:  datasetID,
			Name:       documentNameOf(doc),
			Status:     status,
		})
	}

	// The switch takes the document's chunks out of retrieval, so it is a change
	// to what the dataset exposes: one version for the batch, with a state row per
	// document so a restore can put the switch back. A toggle that moved nothing
	// records nothing.
	if recordErr := RecordDocumentStatusChangesEE(ctx, dao.DB, datasetID, changed); recordErr != nil {
		return result, common.CodeServerError, fmt.Errorf("documents updated but their status version was not recorded: %w", recordErr)
	}

	if hasError {
		return result, common.CodeServerError, fmt.Errorf("partial failure: %v", result)
	}
	return result, common.CodeSuccess, nil
}

// Every step of a status revert has its own bound, so one expired step cannot
// starve the next: statusRevertTimeout bounds the restore transaction, the
// autocommit fallback and the store restores each, and statusRevertEventTimeout
// bounds the fallback's best-effort event. They are variables so a test can
// shorten them.
var (
	statusRevertTimeout      = 30 * time.Second
	statusRevertEventTimeout = 10 * time.Second
)

// statusEventType is the status event of a document status: doc_disabled for
// status 0, doc_enabled otherwise.
func statusEventType(status int) knowledge_compile.EventType {
	if status == 0 {
		return knowledge_compile.EventTypeDisabled
	}
	return knowledge_compile.EventTypeEnabled
}

// writeStatusTx writes the document's status and enqueues its status event in
// one short transaction (RC-649 U7c): the document row, then the dataset's
// scheduling row (L18). The event has no variants and no task types, so the
// consumer loads every product the document holds and reads the status itself.
// A dataset with no scheduling row gets no event and no row (OnlyIfScheduled:
// the toggle never creates it). A failed enqueue rolls the status back too
// (STATUS-ENQUEUE-FAILED). A batch calls it once per document, never one
// transaction over the batch: a transaction that misses the scheduling row
// holds the gap until it ends.
//
// The returned after wakes the compile workers and is never nil; the caller
// runs it once, last, after the store writes (or the revert) that follow the
// commit. After an error it does nothing. A status transition changes document
// availability, not its parsed content, so no delayed Wiki recompilation is
// scheduled: it would duplicate the event and make the Wiki oscillate for 20
// seconds.
func (s *DocumentService) writeStatusTx(ctx context.Context, tenantID, datasetID, documentID, status string) (after func(), err error) {
	after = func() {}
	entries := []knowledge_compile.BacklogEntry{{DocID: documentID, EventType: string(statusEventType(statusInt(status)))}}
	err = dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		if err := s.documentDAO.UpdateByID(ctx, tx, documentID, map[string]interface{}{"status": status}); err != nil {
			return err
		}
		enqueued, err := knowledge_compile.EnqueueTx(tx, tenantID, datasetID, entries, knowledge_compile.EnqueueOptions{OnlyIfScheduled: true})
		if err != nil {
			return fmt.Errorf("STATUS-ENQUEUE-FAILED: %w", err)
		}
		after = enqueued
		return nil
	})
	if err != nil {
		return func() {}, err
	}
	return after, nil
}

// revertStatusToggle undoes a status toggle that failed after the SQL status was
// written to newStatus: the SQL status returns to previousStatus and, when
// textWritten / visionWritten say that store may already carry the new
// availability, that store returns to the previous availability. The retry then
// re-applies every store instead of meeting the equal-status early return.
//
// Every step runs on a context detached from ctx's cancellation (a cancelled
// request still restores) with its own bound:
//  1. One transaction restores the status, only while it is still newStatus,
//     and enqueues the previous status's event with it (OnlyIfScheduled; the
//     document row, then the scheduling row).
//  2. When that transaction fails, the restore alone runs again, autocommit and
//     without the scheduling row, so a held or missing scheduling row cannot
//     keep the status wrong.
//  3. When both fail, the document stays at newStatus: the error says so and no
//     event and no store restore follows.
//  4. When the restore changed no row, another request holds the status: it
//     stands, the stores are left alone and no event is enqueued (that request
//     enqueues its own).
//  5. The stores return to the previous availability (with a document engine).
//  6. Only after the fallback restored a row, its event is enqueued best effort
//     in a transaction of its own after the store restores; a failure is
//     logged (REVERT-EVENT-FAILED) and changes nothing else.
//  7. The workers are woken last, after the store restores.
//
// The event of the status a toggle's own event announced may already have been
// processed at the transient status, so the corrective event follows the
// restore. The returned error lists the store restores that failed.
func (s *DocumentService) revertStatusToggle(ctx context.Context, tenantID, datasetID, documentID, newStatus string, previousStatus interface{}, textWritten, visionWritten bool) error {
	previous := statusInt(previousStatus)
	entries := []knowledge_compile.BacklogEntry{{DocID: documentID, EventType: string(statusEventType(previous))}}
	opts := knowledge_compile.EnqueueOptions{OnlyIfScheduled: true}
	restore := func(db *gorm.DB) *gorm.DB {
		return db.Model(&entity.Document{}).
			Where("id = ? AND status = ?", documentID, newStatus).
			Updates(map[string]interface{}{"status": previousStatus})
	}

	var rows int64
	after := func() {}
	rctx, cancelRestore := context.WithTimeout(context.WithoutCancel(ctx), statusRevertTimeout)
	txErr := dao.DB.WithContext(rctx).Transaction(func(tx *gorm.DB) error {
		res := restore(tx)
		if res.Error != nil {
			return res.Error
		}
		rows = res.RowsAffected
		if rows == 0 {
			return nil
		}
		enqueued, err := knowledge_compile.EnqueueTx(tx, tenantID, datasetID, entries, opts)
		if err != nil {
			return err
		}
		after = enqueued
		return nil
	})
	cancelRestore()

	fallbackRestored := false
	if txErr != nil {
		rows, after = 0, func() {}
		common.Warn("document status toggle: the restore transaction failed, restoring without the event",
			zap.String("document_id", documentID), zap.Error(txErr))
		fctx, cancelFallback := context.WithTimeout(context.WithoutCancel(ctx), statusRevertTimeout)
		res := restore(dao.DB.WithContext(fctx))
		cancelFallback()
		if res.Error != nil {
			common.Warn("document status toggle: failed to restore the status",
				zap.String("document_id", documentID), zap.Error(res.Error))
			return fmt.Errorf("status restore failed (the document stays at status %s): %w", newStatus, errors.Join(txErr, res.Error))
		}
		rows = res.RowsAffected
		fallbackRestored = rows > 0
	}
	if rows == 0 {
		return nil
	}

	var failures []error
	if s.docEngine != nil {
		sctx, cancelStores := context.WithTimeout(context.WithoutCancel(ctx), statusRevertTimeout)
		if textWritten {
			if err := s.updateDocumentChunkAvailability(sctx, tenantID, datasetID, documentID, previous); err != nil {
				common.Warn("document status toggle: failed to restore the text availability",
					zap.String("document_id", documentID), zap.Error(err))
				failures = append(failures, fmt.Errorf("text availability restore failed: %w", err))
			}
		}
		if visionWritten {
			if err := forkrun.SetVisionDocAvailability(sctx, s.docEngine, tenantID, datasetID, documentID, previous); err != nil {
				common.Warn("document status toggle: failed to restore the vision availability",
					zap.String("document_id", documentID), zap.Error(err))
				failures = append(failures, fmt.Errorf("vision availability restore failed: %w", err))
			}
		}
		cancelStores()
	}

	if fallbackRestored {
		ectx, cancelEvent := context.WithTimeout(context.WithoutCancel(ctx), statusRevertEventTimeout)
		err := dao.DB.WithContext(ectx).Transaction(func(tx *gorm.DB) error {
			enqueued, err := knowledge_compile.EnqueueTx(tx, tenantID, datasetID, entries, opts)
			if err != nil {
				return err
			}
			after = enqueued
			return nil
		})
		cancelEvent()
		if err != nil {
			after = func() {}
			common.Warn("document status toggle: REVERT-EVENT-FAILED",
				zap.String("document_id", documentID), zap.Error(err))
		}
	}
	after()
	return errors.Join(failures...)
}

// statusInt is the integer of a document status value; a missing or
// unparsable one counts as enabled (1).
func statusInt(status interface{}) int {
	if text, ok := status.(string); ok {
		if n, err := strconv.Atoi(text); err == nil {
			return n
		}
	}
	return 1
}

func (s *DocumentService) UpdateDatasetDocument(ctx context.Context, datasetID, documentID string, req *UpdateDatasetDocumentRequest, present map[string]bool) (*UpdateDatasetDocumentResponse, common.ErrorCode, error) {
	kb, err := s.kbDAO.GetByID(ctx, dao.DB, datasetID)
	if err != nil {
		if dao.IsNotFoundErr(err) {
			return nil, common.CodeNotFound, permission.ErrResourceNotFound
		}
		return nil, common.CodeDataError, errors.New("can't find this dataset")
	}

	doc, err := s.documentDAO.GetByDocumentIDAndDatasetID(ctx, dao.DB, documentID, datasetID)
	if err != nil {
		if dao.IsNotFoundErr(err) {
			return nil, common.CodeDataError, errors.New("can't find this document")
		}
		return nil, common.CodeServerError, err
	}
	if err := service.CheckDocumentManage(ctx, documentID, datasetID, permission.OperationUpdate, permission.OperationUpdate); err != nil {
		code, permissionErr := permissionresponse.Normalize(err)
		return nil, code, permissionErr
	}
	if code, err := s.validateDatasetDocumentUpdate(ctx, datasetID, documentID, doc, req, present); err != nil {
		return nil, code, err
	}
	// A fork-profile document's config is its fork row, changed through the
	// fork's document PATCH (rebase invariant L31): this route refuses it by
	// name before it writes anything.
	if err = forkprofile.Guard(dao.ErrForkDocumentPatch)(ctx, dao.DB, []string{doc.KbID}); err != nil {
		return nil, common.CodeDataError, err
	}

	parseType, parserID := req.ParseType, req.ParserID
	hasSelection := parseType != nil ||
		(parserID != nil && strings.TrimSpace(*parserID) != "") ||
		(req.PipelineID != nil && strings.TrimSpace(*req.PipelineID) != "")
	if !hasSelection && present["chunk_method"] {
		builtin := int(service.ParseModeBuiltIn)
		parseType, parserID = &builtin, req.ChunkMethod
	}
	sel, selErr := service.FromRequest(parseType, parserID, req.PipelineID)
	if selErr != nil {
		return nil, common.CodeDataError, selErr
	}
	current := service.CurrentSelection(doc.ParserID, doc.PipelineID)
	eff, _ := service.Resolve(current, sel)
	isPipeline, effParserID, effPipelineID := eff.Effective()
	selectionChanged := current.Mode != eff.Mode ||
		(isPipeline && current.PipelineID != eff.PipelineID) ||
		(!isPipeline && current.ParserID != effParserID)
	if selectionChanged && current.IsBuiltIn() && eff.IsBuiltIn() {
		registry, err := pipelinepkg.DefaultRegistry()
		if err != nil {
			return nil, common.CodeDataError, fmt.Errorf("builtin pipeline registry: %w", err)
		}
		previous, previousOK := registry.Get(current.ParserID)
		target, targetOK := registry.Get(effParserID)
		selectionChanged = !previousOK || !targetOK || previous.ParserID != target.ParserID
	}
	hasConfig := present["parser_config"] && req.ParserConfig != nil

	effectiveVersionID := doc.PipelineVersionID
	repointVersion := false
	if isPipeline && effPipelineID != nil && strings.TrimSpace(*effPipelineID) != "" && present["pipeline_version_id"] {
		canvasID := strings.TrimSpace(*effPipelineID)
		if req.PipelineVersionID != nil && strings.TrimSpace(*req.PipelineVersionID) != "" {
			requested := strings.TrimSpace(*req.PipelineVersionID)
			v, verr := dao.NewUserCanvasVersionDAO().GetByID(ctx, dao.DB, requested)
			if verr != nil {
				if errors.Is(verr, dao.ErrUserCanvasVersionNotFound) {
					return nil, common.CodeDataError, fmt.Errorf("pipeline version %s not found: %w", requested, service.ErrPipelineVersionMissing)
				}
				return nil, common.CodeServerError, fmt.Errorf("load pipeline version %s: %w", requested, verr)
			}
			if v.UserCanvasID != canvasID {
				return nil, common.CodeDataError, fmt.Errorf("pipeline version %s does not belong to canvas %s: %w", requested, canvasID, service.ErrPipelineVersionMissing)
			}
			effectiveVersionID = &requested
		} else {
			if isPipeline && effPipelineID != nil && strings.TrimSpace(*effPipelineID) != "" {
				return nil, common.CodeBadRequest, service.ErrPipelineVersionEmpty
			}
			effectiveVersionID = nil
		}
		repointVersion = true
	}

	if !present["pipeline_version_id"] && effPipelineID != nil && strings.TrimSpace(*effPipelineID) != "" {
		// C5/G3: a canvas-to-canvas switch without supplying a version is a
		// missing-version Save and is rejected, so the document cannot silently
		// track the new canvas latest. A builtin-to-canvas switch is allowed: it
		// tracks the new canvas latest, and any broken-DSL error surfaces below.
		docOnCanvas := doc.PipelineID != nil && strings.TrimSpace(*doc.PipelineID) != ""
		pipelineChanged := doc.PipelineID == nil || strings.TrimSpace(*doc.PipelineID) != strings.TrimSpace(*effPipelineID)
		if docOnCanvas && pipelineChanged {
			return nil, common.CodeBadRequest, service.ErrPipelineVersionEmpty
		}
	}

	versionChanged := false
	if repointVersion {
		oldV := ""
		if doc.PipelineVersionID != nil {
			oldV = strings.TrimSpace(*doc.PipelineVersionID)
		}
		newV := ""
		if effectiveVersionID != nil {
			newV = strings.TrimSpace(*effectiveVersionID)
		}
		versionChanged = newV != oldV
	}

	if (sel != nil || present["parser_config"]) && isPipeline && effPipelineID != nil && strings.TrimSpace(*effPipelineID) != "" {
		accessErr := permission.NewDatabaseChecker(dao.DB).CheckDependencies(
			ctx,
			permission.ResourceRef{Kind: permission.ResourceKindDocument, ID: doc.ID},
			[]permission.ResourceRef{{Kind: permission.ResourceKindCanvas, ID: strings.TrimSpace(*effPipelineID)}},
			permission.OperationUpdate,
			permission.OperationUse,
		)
		if accessErr != nil {
			code, permissionErr := permissionresponse.Normalize(accessErr)
			return nil, code, permissionErr
		}
	}

	parserUpdates := map[string]interface{}{}
	if sel != nil || hasConfig {
		dslJSON, err := service.LoadPipelineDSL(ctx, isPipeline, effParserID, effPipelineID, effectiveVersionID)
		if err != nil {
			return nil, common.CodeDataError, err
		}
		rawConfig := req.ParserConfig
		if !selectionChanged {
			rawConfig = common.DeepMergeMaps(doc.ParserConfig, req.ParserConfig)
		}
		cleaned, err := pipelinepkg.BuildParserConfig(dslJSON, rawConfig)
		if err != nil {
			return nil, common.CodeDataError, fmt.Errorf("invalid pipeline DSL: %w", err)
		}
		// File-family compatibility is only declared by builtin parser DSLs. Canvas
		// pipelines do not declare supported file families, so skip the check there.
		if !isPipeline && doc.Name != nil {
			family := componentpkg.ParserFileFamily(utility.GetFileExtension(*doc.Name))
			if family != "" {
				if declared, found := configDeclaredFamily(cleaned, family); found && !declared {
					return nil, common.CodeDataError, fmt.Errorf("selected pipeline does not support file type %q", family)
				}
			}
		}
		if selectionChanged || hasConfig {
			parentChildOverrides := maps.Clone(rawConfig)
			for componentID, raw := range req.ParserConfig {
				if requested, ok := raw.(map[string]any); ok {
					if _, provided := requested["parent_child"]; provided {
						parentChildOverrides[componentID] = requested
					}
				}
			}
			pipelinepkg.ApplyParentChildChunkerConfig(cleaned, parentChildOverrides)
			llmID := ""
			if modelInfo, modelErr := service.NewModelFactory().DefaultModelRefPreservingGroup(permission.WithTenantID(ctx, kb.TenantID), entity.ModelTypeChat); modelErr == nil {
				llmID = modelInfo
			}
			cleaned = service.ApplyComponentScopedParserConfig(cleaned, llmID)
			parserUpdates["parser_config"] = cleaned
		}
	}

	// C3 / A3: a pipeline (canvas) switch OR a version switch resets
	// parser_config to the new DSL defaults — but only when the request carried
	// no parser_config of its own. A submitted config has already been
	// reconciled against the new version's DSL by BuildParserConfig above
	// (unknown operators dropped, missing params defaulted), and the settings
	// form resets itself to the new defaults on a switch before the user
	// edits — so a submitted config is authoritative and must not be
	// discarded. This mirrors the dataset-layer behavior so the two layers
	// stay consistent.
	//
	// pipelineChanged tracks a genuine canvas change (incl. builtin→canvas);
	// versionChanged tracks a pinned-version change. Builtin→builtin switches are
	// not pipelineID changes and stay outside this reset (they are handled by the
	// first block as a normal selection rebuild).
	pipelineChanged := isPipeline && req.PipelineID != nil &&
		(doc.PipelineID == nil || strings.TrimSpace(*req.PipelineID) != strings.TrimSpace(*doc.PipelineID))
	if (pipelineChanged || versionChanged) && !hasConfig {
		cpDefaults, cpErr := service.ResolveComponentParamsDefaults(ctx, effParserID, effPipelineID, effectiveVersionID)
		if cpErr != nil {
			common.Warn("document pipeline/version switch: failed to resolve component params defaults, keeping prior parser_config",
				zap.String("parserID", effParserID), zap.Error(cpErr))
		} else {
			llmID := ""
			if modelInfo, llmErr := service.NewModelFactory().DefaultModelRefPreservingGroup(permission.WithTenantID(ctx, kb.TenantID), entity.ModelTypeChat); llmErr == nil {
				llmID = modelInfo
			} else if !errors.Is(llmErr, service.ErrNoDefaultModel) {
				common.Warn("document pipeline/version switch: failed to resolve default chat model, falling back to no llm binding",
					zap.String("tenant_id", kb.TenantID), zap.Error(llmErr))
			}
			cleaned := service.ApplyComponentScopedParserConfig(cpDefaults, llmID)
			parserUpdates["parser_config"] = cleaned
		}
	}

	if sel != nil {
		if isPipeline {
			parserUpdates["pipeline_id"] = *effPipelineID
		} else {
			parserUpdates["parser_id"] = effParserID
			parserUpdates["pipeline_id"] = ""
			// The pin names a version of the canvas the document just left: it is
			// dropped with the pipeline, so the row does not keep naming a version
			// it no longer runs under (the history reads the pair as one change).
			if doc.PipelineVersionID != nil {
				parserUpdates["pipeline_version_id"] = nil
			}
		}
	}

	if repointVersion {
		var colValue interface{}
		if effectiveVersionID != nil {
			colValue = *effectiveVersionID
		}
		parserUpdates["pipeline_version_id"] = colValue
	}

	if present["meta_fields"] {
		// The metadata values live in the metadata store, not on the document row, so
		// the state being replaced is read from there. A store that is not wired
		// answers with nothing, and the request is then taken at its word: what was
		// just written is the change.
		beforeMetadata := s.documentMetadataForUpdate(ctx, doc.ID)
		if err = s.replaceDocumentMetadata(ctx, documentID, req.MetaFields); err != nil {
			return nil, common.CodeDataError, err
		}
		// An edit of the values is a version of its own: the store is not rebuilt by a
		// restore, so the timeline is what says whose metadata moved and when.
		if configValueChanged(beforeMetadata, req.MetaFields) && kb != nil {
			// The version is part of the edit: a change the timeline cannot name
			// fails the request instead of leaving values no restore can reach.
			if err := recordDocumentMetadataEditEE(ctx, kb.ID, doc, beforeMetadata, req.MetaFields); err != nil {
				return nil, common.CodeServerError, fmt.Errorf("failed to record the metadata history: %w", err)
			}
		}
	}
	if present["name"] && req.Name != nil && (doc.Name == nil || *req.Name != *doc.Name) {
		if err = s.updateDocumentNameOnly(ctx, doc, kb, *req.Name); err != nil {
			return nil, common.CodeDataError, err
		}
	}
	// A save resends the settings form, so parserUpdates is filled even when
	// nothing moved. The write stays - it also reconciles the row with the current
	// pipeline template - but the version and the settings history below do not: a
	// timeline entry for an edit the user never made would fill the history with
	// no-ops, each one restorable to the state it already holds.
	//
	// What counts as a change is the request's own selection, its pinned pipeline
	// version, and the parameters it submitted. A parameter the request omits is
	// the rebuild's business, not the user's: the template fills it in.
	parserSettingsChanged := len(parserUpdates) > 0 &&
		(selectionChanged || versionChanged ||
			(hasConfig && parserConfigSubmittedChanged(doc.ParserConfig, req.ParserConfig)))
	if len(parserUpdates) > 0 {
		if err = s.documentDAO.UpdateByID(ctx, dao.DB, doc.ID, parserUpdates); err != nil {
			return nil, common.CodeDataError, err
		}
	}

	if present["enabled"] && req.Enabled != nil {
		if err = s.updateDocumentStatusOnly(ctx, doc, kb, *req.Enabled); err != nil {
			return nil, common.CodeServerError, err
		}
	}

	updatedDoc, err := s.documentDAO.GetByID(ctx, dao.DB, doc.ID)
	if err != nil {
		if dao.IsNotFoundErr(err) {
			return nil, common.CodeDataError, fmt.Errorf("can not get document by id:%s", doc.ID)
		}
		return nil, common.CodeDataError, fmt.Errorf("database operation failed: %w", err)
	}

	if parserSettingsChanged {
		// The document's parse settings moved, which changes what its next parse
		// runs under, so the dataset timeline names it the same way a
		// dataset-level configuration change does. Best effort: the settings are
		// already written and a history row must not undo them.
		//
		// The settings themselves are recorded under that version, which is what a
		// restore reads to put them back. One record: an edit that lands in the
		// same millisecond as another still gets its own version number, so a
		// restore can tell the two apart instead of reading one overwritten row.
		if err := recordDocumentVersionSettingsOwnTx(ctx, datasetID,
			[]entity.DatasetVersionChange{documentVersionChange(entity.DatasetVersionChangeActionUpdate, updatedDoc)},
			[]*entity.Document{updatedDoc}, entity.JSONMap(req.ParserConfigDefaults)); err != nil {
			return nil, common.CodeServerError, fmt.Errorf("failed to record the settings history: %w", err)
		}
	}

	metaFields := map[string]interface{}{}
	if s.docEngine != nil && s.metadataSvc != nil {
		metaFields, _ = s.GetDocumentMetadataByID(ctx, updatedDoc.ID)
	}

	resp, err := s.toUpdateDatasetDocumentResponse(ctx, updatedDoc, metaFields)
	if err != nil {
		return nil, common.CodeServerError, err
	}
	return resp, common.CodeSuccess, nil
}

func activeTaskStatusLabel(status string) string {
	switch status {
	case common.CREATED, common.SCHEDULED:
		return "Queued"
	case common.RUNNING, common.STOPPING:
		return "Parsing"
	default:
		return status
	}
}

// validateDocumentModifiable rejects configuration edits while the document is
// actively parsing or scheduled.
func (s *DocumentService) validateDocumentModifiable(ctx context.Context, doc *entity.Document) (common.ErrorCode, error) {
	if s.ingestionTaskDAO == nil {
		return common.CodeServerError, errors.New("ingestion task DAO not initialized")
	}
	if doc == nil || doc.ID == "" {
		return common.CodeDataError, errors.New("document is nil or has empty ID")
	}
	task, err := s.ingestionTaskDAO.GetByDocumentID(ctx, dao.DB, doc.ID)
	if err != nil {
		return common.CodeServerError, fmt.Errorf("failed to get ingestion task for document %s: %w", doc.ID, err)
	}
	if task == nil {
		return common.CodeSuccess, nil
	}
	switch {
	case common.IsActiveTaskStatus(task.Status):
		return common.CodeDataError, fmt.Errorf(
			"document is currently %q and cannot be modified; stop parsing or wait for it to finish before updating its configuration", activeTaskStatusLabel(task.Status))
	case common.IsTerminalTaskStatus(task.Status):
		return common.CodeSuccess, nil
	default:
		return common.CodeDataError, fmt.Errorf("document has unrecognized task status %q", task.Status)
	}
}

func (s *DocumentService) validateDatasetDocumentUpdate(ctx context.Context, datasetID, documentID string, doc *entity.Document, req *UpdateDatasetDocumentRequest, present map[string]bool) (common.ErrorCode, error) {
	if req == nil {
		return common.CodeDataError, errors.New("invalid request payload")
	}

	if len(present) > 0 {
		if code, err := s.validateDocumentModifiable(ctx, doc); err != nil {
			return code, err
		}
	}
	// The fork's route refuses an explicit null name before anything else.
	if present["name"] && req.Name == nil && !req.typeErrors["name"] {
		return common.CodeDataError, errors.New("Field: <name> - Message: <Input should be a valid string> - Value: <None>")
	}
	if err := req.fieldErrors(present); err != nil {
		return common.CodeDataError, err
	}

	// validate_document_update_fields: the immutable fields, the name, then
	// validate_chunk_method.
	if err := validateImmutableDocumentFields(doc, immutableDocumentFields{
		chunkNum:            requestField(req.ChunkCount, present["chunk_count"]),
		chunkNumRequestName: "chunk_count",
		tokenNum:            requestField(req.TokenCount, present["token_count"]),
		tokenNumRequestName: "token_count",
		progress:            requestField(req.Progress, present["progress"]),
	}); err != nil {
		return common.CodeDataError, err
	}
	if present["name"] {
		if code, err := s.validateDocumentName(ctx, doc, *req.Name); err != nil {
			return code, err
		}
	}
	if present["chunk_method"] {
		// The empty string passes UpdateDocumentReq and is refused here; null
		// passes both.
		cm := ""
		if req.ChunkMethod != nil {
			if cm = *req.ChunkMethod; cm == "" {
				return common.CodeDataError, errors.New("`chunk_method` (empty string) is not valid")
			}
		}
		if (doc.Type == "visual" && cm != "picture") || (isPresentationFile(doc.Name) && cm != "presentation") {
			return common.CodeDataError, errors.New("not supported yet")
		}
		if req.ChunkMethod != nil {
			registry, err := pipelinepkg.DefaultRegistry()
			if err != nil {
				return common.CodeDataError, fmt.Errorf("builtin pipeline registry: %w", err)
			}
			if !registry.IsValid(*req.ChunkMethod) {
				return common.CodeDataError, fmt.Errorf("unknown builtin parser_id: %s", strings.TrimSpace(*req.ChunkMethod))
			}
		}
	}

	if present["enabled"] && req.Enabled == nil {
		return common.CodeDataError, errors.New("`enabled` value invalid, only accept 0 or 1")
	}

	if present["parse_type"] || present["parser_id"] || present["pipeline_id"] {
		sel, err := service.FromRequest(req.ParseType, req.ParserID, req.PipelineID)
		if err != nil {
			return common.CodeDataError, err
		}
		// The parser_id type constraint (visual/presentation) only applies in
		// builtin mode — in pipeline mode parser_id is not applicable.
		if sel != nil && sel.IsBuiltIn() && present["parser_id"] && req.ParserID != nil {
			parserID := strings.TrimSpace(*req.ParserID)
			if (doc.Type == "visual" && parserID != "picture") || (isPresentationFile(doc.Name) && parserID != "presentation") {
				return common.CodeDataError, errors.New("not supported yet")
			}
		}
	}
	if present["parser_config"] && req.ParserConfig != nil {
		if err := pipelinepkg.NormalizeParserConfigPages(req.ParserConfig); err != nil {
			return common.CodeDataError, err
		}
	}

	return common.CodeSuccess, nil
}
func requestField[T any](value *T, present bool) *T {
	if !present {
		return nil
	}
	return value
}

// validateDocumentName mirrors Python's validate_document_name: length check
// (101), then extension check (101), then duplicate check (102). The length is
// the fork's 255 bytes for a fork dataset (validation_utils.py; the
// sidecar's source-name check refuses longer names), upstream's 255
// characters for any other.
func (s *DocumentService) validateDocumentName(ctx context.Context, doc *entity.Document, newName string) (common.ErrorCode, error) {
	fork, err := s.ForkDataset(ctx, doc.KbID)
	if err != nil {
		return common.CodeServerError, err
	}
	if fork {
		if len(newName) > common.NameLimit255 {
			return common.CodeArgumentError, errors.New("File name must be 255 bytes or less.")
		}
	} else if err := common.ValidateNameRunes(newName, common.NameLimit255); err != nil {
		return common.CodeArgumentError, err
	}

	oldName := ""
	if doc.Name != nil {
		oldName = *doc.Name
	}

	if strings.ToLower(filepath.Ext(newName)) != strings.ToLower(filepath.Ext(oldName)) {
		return common.CodeArgumentError, errors.New("the extension of file can't be changed")
	}

	available, err := common.NameAvailable(oldName, newName, func(candidate string) (bool, error) {
		return s.documentDAO.NameExistsInKB(ctx, dao.DB, doc.KbID, candidate)
	})
	if err != nil {
		return common.CodeServerError, err
	}
	if !available {
		return common.CodeDataError, errors.New("duplicated document name in the same dataset")
	}

	return common.CodeSuccess, nil
}

func isPresentationFile(name *string) bool {
	if name == nil {
		return false
	}
	ext := strings.ToLower(filepath.Ext(*name))
	return ext == ".ppt" || ext == ".pptx" || ext == ".pages"
}

// validateMetaFields is UpdateDocumentReq.validate_document_meta_fields over
// the json.loads value of meta_fields: in key order, every value a str, an int
// (a bool included: isinstance(True, int)) or a float, or a list of them.
func validateMetaFields(meta any) error {
	dict, ok := meta.(*pyvalue.Dict)
	if !ok {
		return nil // None; a non-dict is the handler's type error
	}
	for _, key := range dict.Keys() {
		value, _ := dict.Get(key)
		if list, isList := value.([]any); isList {
			for _, item := range list {
				if !metaFieldScalar(item) {
					return fmt.Errorf("Field: <meta_fields> - Message: <The type is not supported in list: %s> - Value: <%s>", pyvalue.Str(list), ValidationValue(pyvalue.Str(dict)))
				}
			}
		} else if !metaFieldScalar(value) {
			return fmt.Errorf("Field: <meta_fields> - Message: <The type is not supported: %s> - Value: <%s>", pyvalue.Str(value), ValidationValue(pyvalue.Str(dict)))
		}
	}
	return nil
}

func metaFieldScalar(value any) bool {
	switch value.(type) {
	case string, *big.Int, float64, bool:
		return true
	}
	return false
}

// maxRequestDepth bounds the nesting pyInput decodes; encoding/json, which
// decoded the request first, refuses deeper text.
const maxRequestDepth = 10000

// updateDocumentModelFields are UpdateDocumentReq's fields this request
// carries, in the model's field order, each with the Go type it decodes to
// and pydantic's (strict) type error message.
var updateDocumentModelFields = []struct {
	name, typeMessage string
	target            func() any
}{
	{"name", "Input should be a valid string", func() any { return new(*string) }},
	{"chunk_method", "Input should be a valid string", func() any { return new(*string) }},
	{"pipeline_id", "Input should be a valid string", func() any { return new(*string) }},
	{"enabled", "Input should be a valid integer", func() any { return new(*int) }},
	{"chunk_count", "Input should be a valid integer", func() any { return new(*int64) }},
	{"token_count", "Input should be a valid integer", func() any { return new(*int64) }},
	{"progress", "Input should be a valid number", func() any { return new(*float64) }},
	{"parser_config", "Input should be a valid dictionary or instance of ParserConfig", func() any { return new(map[string]any) }},
	{"meta_fields", "Input should be a valid dictionary", func() any { return new(map[string]any) }},
}

// UnmarshalJSON decodes the request and keeps each field's JSON text. A type
// error in one of UpdateDocumentReq's fields does not fail the decoding: the
// field stays unset and is recorded, so fieldErrors reports it in the
// model's field order with the other fields' errors, after the ownership
// checks, as the fork's route does. A type error elsewhere (the Go-only
// parser_id and parse_type, or a case alias encoding/json matches) is still
// the decoding error. MetaFields is decoded again from the last exact
// "meta_fields" text alone, as json.loads keeps it: encoding/json merges every
// object it matches to the field (a repeated key, a case alias such as
// "META_FIELDS") into one map, so the stored dict would differ from the one
// validateMetaFields checks.
func (r *UpdateDatasetDocumentRequest) UnmarshalJSON(data []byte) error {
	type plain UpdateDatasetDocumentRequest
	var inputs map[string]json.RawMessage
	if err := json.Unmarshal(data, &inputs); err != nil {
		return err
	}
	var typeErrors map[string]bool
	for _, field := range updateDocumentModelFields {
		raw, ok := inputs[field.name]
		if !ok {
			continue
		}
		if err := json.Unmarshal(raw, field.target()); err != nil {
			var typeErr *json.UnmarshalTypeError
			if !errors.As(err, &typeErr) {
				return err
			}
			if typeErrors == nil {
				typeErrors = map[string]bool{}
			}
			typeErrors[field.name] = true
		}
	}
	body := data
	if len(typeErrors) > 0 {
		valid := make(map[string]json.RawMessage, len(inputs))
		for key, raw := range inputs {
			if !typeErrors[key] {
				valid[key] = raw
			}
		}
		var err error
		if body, err = json.Marshal(valid); err != nil {
			return err
		}
	}
	if err := json.Unmarshal(body, (*plain)(r)); err != nil {
		return err
	}
	r.inputs, r.typeErrors = inputs, typeErrors
	r.MetaFields = nil
	if raw, ok := r.inputs["meta_fields"]; ok && !typeErrors["meta_fields"] {
		return json.Unmarshal(raw, &r.MetaFields)
	}
	return nil
}

// pyInput is the request's field as json.loads makes it of the JSON text (an
// int or a float as written, a dict in its key order); ok is false for a
// request that was not decoded from JSON or lacks the field.
func (r *UpdateDatasetDocumentRequest) pyInput(field string) (any, bool) {
	raw, ok := r.inputs[field]
	if !ok {
		return nil, false
	}
	value, err := pyvalue.JSONLoads(string(raw), maxRequestDepth, pyvalue.SurrogatePass)
	return value, err == nil
}

// fieldErrors is UpdateDocumentReq(**req)'s ValidationError as
// format_validation_error_message answers it: every failing field's line, in
// the model's field order (name, chunk_method, pipeline_id, enabled,
// chunk_count, token_count, progress, parser_config, meta_fields), joined by
// "\n". A field's type error replaces its other checks; its constraints run
// before its validator (max_length=65535 on name, chunk_method and
// pipeline_id); the Value is str() of the input. parser_config's keys and
// size are the handler's (dataset.ValidateDocumentParserConfig drops the
// unscoped keys before this runs).
func (r *UpdateDatasetDocumentRequest) fieldErrors(present map[string]bool) error {
	var lines []string
	add := func(field, message, fallback string) {
		value := fallback
		if input, ok := r.pyInput(field); ok {
			value = pyvalue.Str(input)
		}
		lines = append(lines, fmt.Sprintf("Field: <%s> - Message: <%s> - Value: <%s>", field, message, ValidationValue(value)))
	}
	const ge0, le1 = "Input should be greater than or equal to 0", "Input should be less than or equal to 1"
	for _, field := range updateDocumentModelFields {
		if !present[field.name] {
			continue
		}
		if r.typeErrors[field.name] {
			add(field.name, field.typeMessage, "")
			continue
		}
		// max_length=65535 on name, chunk_method and pipeline_id, in code
		// points (len() of the str); the constraint runs before
		// chunk_method's validator, which pydantic then skips.
		if text := r.maxLengthField(field.name); text != nil && utf8.RuneCountInString(*text) > updateDocumentMaxLength {
			add(field.name, fmt.Sprintf("String should have at most %d characters", updateDocumentMaxLength), *text)
			continue
		}
		switch field.name {
		case "enabled":
			if r.Enabled != nil {
				if *r.Enabled < 0 {
					add("enabled", ge0, strconv.Itoa(*r.Enabled))
				} else if *r.Enabled > 1 {
					add("enabled", le1, strconv.Itoa(*r.Enabled))
				}
			}
		case "chunk_count", "token_count":
			value := r.ChunkCount
			if field.name == "token_count" {
				value = r.TokenCount
			}
			if value != nil && *value < 0 {
				add(field.name, ge0, strconv.FormatInt(*value, 10))
			}
		case "progress":
			if r.Progress != nil {
				if *r.Progress < 0 {
					add("progress", ge0, pyvalue.FloatRepr(*r.Progress))
				} else if *r.Progress > 1 {
					add("progress", le1, pyvalue.FloatRepr(*r.Progress))
				}
			}
		case "meta_fields":
			if err := validateMetaFields(r.metaFieldsInput()); err != nil {
				lines = append(lines, err.Error())
			}
		}
	}
	if len(lines) == 0 {
		return nil
	}
	return errors.New(strings.Join(lines, "\n"))
}

// updateDocumentMaxLength is UpdateDocumentReq's max_length on its str fields.
const updateDocumentMaxLength = 65535

// maxLengthField is the value of a field UpdateDocumentReq bounds by
// max_length (name, chunk_method, pipeline_id), nil for any other field or an
// absent value.
func (r *UpdateDatasetDocumentRequest) maxLengthField(name string) *string {
	switch name {
	case "name":
		return r.Name
	case "chunk_method":
		return r.ChunkMethod
	case "pipeline_id":
		return r.PipelineID
	}
	return nil
}

// metaFieldsInput is the json.loads value of meta_fields; for a request built
// in code, of its MetaFields as encoding/json writes them.
func (r *UpdateDatasetDocumentRequest) metaFieldsInput() any {
	if value, ok := r.pyInput("meta_fields"); ok {
		return value
	}
	raw, err := json.Marshal(r.MetaFields)
	if err != nil {
		return nil
	}
	value, _ := pyvalue.JSONLoads(string(raw), maxRequestDepth, pyvalue.SurrogatePass)
	return value
}

// errRenameIndexed is the lab's refusal of a rename the fork would apply to
// indexed chunks: its update (qdrant_conn.py:1586-1704) rewrites docnm_kwd,
// title_tks and title_sm_tks with rag_tokenizer and, because the title
// fields are text-lexical sources, rebuilds each point's text_lexical
// vector. Go has neither the fork's tokens nor its lexical encoder, and fork
// rows reach Qdrant only through the index sidecar (rebase invariants L4,
// L17), so the rename is refused before any write.
var errRenameIndexed = errors.New("renaming a document whose chunks are indexed is not served in the lab: the fork rewrites the chunks' title tokens and text-lexical vectors, which only its index path computes (lab deviation fork_rename_indexed)")

// indexedChunkProbe is the qdrant engine's DocumentChunksIndexed.
type indexedChunkProbe interface {
	DocumentChunksIndexed(ctx context.Context, baseName, datasetID, docID string) (bool, error)
}

// checkRename answers a rename's refusal before any write. A fork-profile
// dataset's chunks on qdrant cannot be renamed by Go: a document with points
// in the tenant text collection is errRenameIndexed; without points the
// rename is the fork's SQL-only rename and sqlOnly is true. A failed probe is
// returned (fail closed). Any other dataset, also on qdrant, takes upstream's
// rename, which rewrites the chunks' title fields.
func (s *DocumentService) checkRename(ctx context.Context, doc *entity.Document, tenantID string) (sqlOnly bool, err error) {
	if s.docEngine == nil {
		return false, nil
	}
	if s.docEngine.GetType() == "qdrant" {
		profile, err := forkprofile.Of(ctx, dao.DB, doc.KbID)
		if err != nil {
			return false, fmt.Errorf("rename: fork profile of dataset %s: %w", doc.KbID, err)
		}
		if profile == nil {
			return false, nil
		}
	}
	probe, ok := s.docEngine.(indexedChunkProbe)
	if !ok {
		if s.docEngine.GetType() == "qdrant" {
			// Fail closed: a qdrant engine without the probe would reach
			// UpdateChunks' refusal only after the SQL rename.
			return false, fmt.Errorf("rename: the qdrant engine %T cannot report indexed chunks", s.docEngine)
		}
		return false, nil
	}
	indexed, err := probe.DocumentChunksIndexed(ctx, fmt.Sprintf("ragflow_%s", tenantID), doc.KbID, doc.ID)
	if err != nil {
		return false, fmt.Errorf("rename: check the document's indexed chunks: %w", err)
	}
	if indexed {
		return false, errRenameIndexed
	}
	return true, nil
}

// updateDocumentNameOnly checks the rename, applies it and records the rename
// as a version of its own: a name is metadata, not content, so the timeline
// says who renamed which file while the document set is left alone (it is
// keyed on ids, and the names it carries are a snapshot of the moment it was
// taken).
func (s *DocumentService) updateDocumentNameOnly(ctx context.Context, doc *entity.Document, kb *entity.Knowledgebase, newName string) error {
	sqlOnly, err := s.checkRename(ctx, doc, kb.TenantID)
	if err != nil {
		return err
	}
	// Captured before the row moves: a version older than this rename has no
	// rename of its own to answer with, so this entry carries the name it replaced
	// and is what that older version reads (see datasetVersionDocumentNames).
	previousName := ""
	if doc.Name != nil {
		previousName = *doc.Name
	}
	if err := s.applyDocumentRename(ctx, doc, kb, newName, sqlOnly); err != nil {
		return err
	}
	// Recorded after the row moved: the index title fields the rename also writes
	// are a mirror of it, and a failure there does not undo the rename.
	if kb != nil {
		if _, err := datasetversion.RecordContentVersionChangesOwnTx(
			ctx, kb.ID, entity.DatasetVersionKindDocumentRename,
			[]entity.DatasetVersionChange{{
				DocID:        doc.ID,
				Entity:       entity.DatasetVersionChangeEntityDocument,
				Action:       entity.DatasetVersionChangeActionRename,
				Name:         newName,
				PreviousName: previousName,
			}}); err != nil {
			return err
		}
	}
	return nil
}

// RenameDocumentForRestore puts a document back under the name it carried at the
// version being restored, and reports whether it moved.
//
// No version is recorded here: the restore that calls this records one version for
// the whole operation, and a rename version written mid-restore would describe a
// state the restore itself is undoing. A name another document of the dataset
// already holds is refused with ErrDocumentNameTaken - the caller keeps the current
// name rather than failing, because the content still came back.
func (s *DocumentService) RenameDocumentForRestore(ctx context.Context, datasetID, docID, name string) (bool, error) {
	name = strings.TrimSpace(name)
	if datasetID == "" || docID == "" || name == "" || dao.DB == nil {
		return false, nil
	}
	doc, err := s.documentDAO.GetByID(ctx, dao.DB, docID)
	if err != nil {
		if errors.Is(err, gorm.ErrRecordNotFound) {
			// The document did not come back (its row was gone), so there is no
			// row to rename.
			return false, nil
		}
		return false, fmt.Errorf("load document %s for its restore: %w", docID, err)
	}
	if doc == nil || doc.KbID != datasetID {
		return false, nil
	}
	if doc.Name != nil && *doc.Name == name {
		return false, nil
	}
	taken, err := s.documentDAO.NameExistsInKB(ctx, dao.DB, datasetID, name)
	if err != nil {
		return false, fmt.Errorf("check the restored name of %s: %w", docID, err)
	}
	if taken {
		return false, ErrDocumentNameTaken
	}
	kb, err := dao.NewKnowledgebaseDAO().GetByID(ctx, dao.DB, datasetID)
	if err != nil {
		return false, fmt.Errorf("load dataset %s for a document rename: %w", datasetID, err)
	}
	if kb == nil {
		return false, nil
	}
	sqlOnly, err := s.checkRename(ctx, doc, kb.TenantID)
	if err != nil {
		return false, err
	}
	return true, s.applyDocumentRename(ctx, doc, kb, name, sqlOnly)
}

// applyDocumentRename renames the document and its file, and re-tokenizes its
// chunks' title fields with the dataset language (the way ingestion tokenized
// them) unless checkRename answered sqlOnly. A caller that writes between the
// check and the rename passes the check's answer, so no second check can
// refuse after that write. It records nothing: a user rename wraps it with a
// version, a restore does not (it has one of its own).
func (s *DocumentService) applyDocumentRename(ctx context.Context, doc *entity.Document, kb *entity.Knowledgebase, newName string, sqlOnly bool) error {
	if err := s.documentDAO.UpdateByID(ctx, dao.DB, doc.ID, map[string]interface{}{"name": newName}); err != nil {
		return fmt.Errorf("database error (Document rename): %w", err)
	}

	mappings, err := s.file2DocumentDAO.GetByDocumentID(ctx, dao.DB, doc.ID)
	if err == nil && len(mappings) > 0 && mappings[0].FileID != nil && s.fileDAO != nil {
		err = s.fileDAO.UpdateByID(ctx, dao.DB, *mappings[0].FileID, map[string]interface{}{"name": newName})
		if err != nil {
			return fmt.Errorf("file rename failed after document rename: %w", err)
		}
	}

	if s.docEngine == nil || sqlOnly {
		return nil
	}

	language := ""
	if kb.Language != nil {
		language = *kb.Language
	}
	tok := tokenizer.New(language)
	titleTks, _ := tok.Tokenize(newName)
	titleSmTks, _ := tok.FineGrainedTokenize(titleTks)
	indexName := fmt.Sprintf("ragflow_%s", kb.TenantID)
	docEngineType := engine.Type(s.docEngine)
	if doc.ChunkNum == 0 && (docEngineType == engine.EngineElasticsearch || docEngineType == engine.EngineOpenSearch) {
		exists, err := s.docEngine.ChunkStoreExists(ctx, indexName, doc.KbID)
		if err != nil {
			return err
		}
		if !exists {
			return nil
		}
	}
	return s.docEngine.UpdateChunks(
		ctx,
		map[string]interface{}{"doc_id": doc.ID},
		map[string]interface{}{
			"docnm_kwd":    newName,
			"title_tks":    titleTks,
			"title_sm_tks": titleSmTks,
		},
		indexName,
		doc.KbID,
	)
}

func (s *DocumentService) toUpdateDatasetDocumentResponse(ctx context.Context, doc *entity.Document, metaFields map[string]interface{}) (*UpdateDatasetDocumentResponse, error) {
	if metaFields == nil {
		metaFields = map[string]interface{}{}
	}
	ingestionStatus := "UNSTART"
	var task *entity.IngestionTask
	if s.ingestionTaskDAO != nil && doc != nil && doc.ID != "" {
		var err error
		task, err = s.ingestionTaskDAO.GetByDocumentID(ctx, dao.DB, doc.ID)
		if err != nil {
			return nil, fmt.Errorf("failed to get ingestion task for document %s: %w", doc.ID, err)
		}
		if task != nil && task.Status != "" {
			ingestionStatus = task.Status
		}
	}
	latestEventsByDocument, err := s.latestIngestionEventsByDocument(ctx, map[string]*entity.IngestionTask{doc.ID: task})
	if err != nil {
		common.Warn(fmt.Sprintf("get latest ingestion event for document %s: %v", doc.ID, err))
		latestEventsByDocument = make(map[string]*service.IngestionEventItem)
	}
	return &UpdateDatasetDocumentResponse{
		ID:                   doc.ID,
		Thumbnail:            doc.Thumbnail,
		DatasetID:            doc.KbID,
		ParserID:             doc.ParserID,
		PipelineID:           doc.PipelineID,
		PipelineVersionID:    doc.PipelineVersionID,
		ParserConfig:         doc.ParserConfig,
		SourceType:           doc.SourceType,
		Type:                 doc.Type,
		CreatedBy:            doc.CreatedBy,
		Name:                 doc.Name,
		Location:             doc.Location,
		Size:                 doc.Size,
		TokenCount:           doc.TokenNum,
		ChunkCount:           doc.ChunkNum,
		Progress:             doc.Progress,
		ProgressMsg:          doc.ProgressMsg,
		LatestIngestionEvent: latestEventsByDocument[doc.ID],
		ProcessBeginAt:       doc.ProcessBeginAt,
		ProcessDuration:      doc.ProcessDuration,
		ContentHash:          doc.ContentHash,
		MetaFields:           metaFields,
		Suffix:               doc.Suffix,
		IngestionStatus:      ingestionStatus,
		Status:               doc.Status,
		CreateTime:           doc.CreateTime,
		CreateDate:           doc.CreateDate,
		UpdateTime:           doc.UpdateTime,
		UpdateDate:           doc.UpdateDate,
	}, nil
}

// ValidationValue is the Value of the fork's format_validation_error_message
// ("Field: <f> - Message: <m> - Value: <v>"): str() of the input, past 128
// characters its first 125 and "...".
func ValidationValue(s string) string {
	if utf8.RuneCountInString(s) <= 128 {
		return s
	}
	return string([]rune(s)[:125]) + "..."
}

// documentMetadataForUpdate reads the metadata values a save is about to replace.
//
// It answers nil when the metadata store is not wired or cannot be read: the caller
// then treats the submitted values as the change, rather than dropping the edit
// from the timeline. A store that is simply empty reads as an empty map, which is
// what makes "nothing moved" detectable.
func (s *DocumentService) documentMetadataForUpdate(ctx context.Context, docID string) map[string]interface{} {
	if s.docEngine == nil || s.metadataSvc == nil || !s.metadataSvc.Available() || docID == "" {
		return nil
	}
	meta, err := s.GetDocumentMetadataByID(ctx, docID)
	if err != nil {
		return nil
	}
	return meta
}

// documentNameOf is a document's display name, empty when the row carries none.
func documentNameOf(doc *entity.Document) string {
	if doc == nil || doc.Name == nil {
		return ""
	}
	return *doc.Name
}

// parserConfigSubmittedChanged reports whether the configuration a save carries
// differs from the one the document holds.
//
// Only the parameters the request names are compared. The settings form resends
// the values it shows and omits the rest, and the rebuild that follows fills every
// omitted parameter from the pipeline template; a template default arriving is not
// an edit the user made, so it must not append a version to the timeline.
//
// Values compare through their JSON form, so a number read back from storage as
// float64 equals the int the request carried, and an unset parameter (absent,
// null or empty) equals another unset one - the form renders all three as one
// empty field.
func parserConfigSubmittedChanged(stored entity.JSONMap, submitted map[string]any) bool {
	if len(submitted) == 0 {
		return false
	}
	return configValueChanged(stored, submitted)
}

// configValueChanged descends into the objects a parameter is nested in. A
// component the stored row does not carry reads as an empty one, so a component
// whose submitted values are all unset is not a change either.
func configValueChanged(stored any, submitted any) bool {
	submittedObject, submittedIsObject := submitted.(map[string]any)
	if !submittedIsObject {
		return configValueKey(stored) != configValueKey(submitted)
	}
	storedObject, storedIsObject := stored.(map[string]any)
	if !storedIsObject {
		if jsonMap, ok := stored.(entity.JSONMap); ok {
			storedObject, storedIsObject = jsonMap, true
		}
	}
	if !storedIsObject {
		storedObject = map[string]any{}
	}
	for key, value := range submittedObject {
		if configValueChanged(storedObject[key], value) {
			return true
		}
	}
	return false
}

// configValueKey renders one parameter for comparison: an unset value
// answers the empty key, everything else answers its JSON form.
func configValueKey(value any) string {
	if value == nil {
		return ""
	}
	if text, ok := value.(string); ok && text == "" {
		return ""
	}
	encoded, err := json.Marshal(value)
	if err != nil {
		return fmt.Sprintf("%v", value)
	}
	return string(encoded)
}
