package document

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math/big"
	"path/filepath"
	"ragflow/internal/service"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	pipelinepkg "ragflow/internal/ingestion/pipeline"
	"ragflow/internal/pyvalue"
	"ragflow/internal/tokenizer"

	"go.uber.org/zap"
)

func (s *DocumentService) BatchUpdateDocumentStatus(ctx context.Context, userID, datasetID, status string, documentIDs []string) (map[string]interface{}, common.ErrorCode, error) {
	kb, err := s.kbDAO.GetByIDAndTenantID(ctx, dao.DB, datasetID, userID)
	if err != nil {
		return nil, common.CodeDataError, fmt.Errorf("you don't own the dataset")
	}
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

	for _, docID := range documentIDs {
		doc, ok := documentByID[docID]
		if !ok {
			result[docID] = map[string]string{"error": "Document not found"}
			hasError = true
			continue
		}

		if doc.KbID != datasetID {
			result[docID] = map[string]string{"error": "Document not found in this dataset."}
			hasError = true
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
		if err = s.documentDAO.UpdateByID(ctx, dao.DB, docID, map[string]interface{}{"status": status}); err != nil {
			result[docID] = map[string]string{"error": "Database error (Document update)!"}
			hasError = true
			continue
		}

		if doc.ChunkNum > 0 {
			if s.docEngine == nil {
				msg := "Document store update failed: document engine not initialized"
				if revertErr := s.revertStatusToggle(ctx, kb.TenantID, doc.KbID, docID, status, previousStatus, false, false); revertErr != nil {
					msg += "; " + revertErr.Error()
				}
				result[docID] = map[string]string{"error": msg}
				hasError = true
				continue
			}
			err = s.updateDocumentChunkAvailability(ctx, kb.TenantID, doc.KbID, docID, statusInt)
			if err != nil {
				// Earlier 1,000-id batches may already carry the new availability.
				revertErr := s.revertStatusToggle(ctx, kb.TenantID, doc.KbID, docID, status, previousStatus, true, false)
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
				result[docID] = map[string]string{"error": msg}
				hasError = true
				continue
			}
		}
		// A status transition changes document availability, not its parsed
		// content. The status event handles dataset-level retraction/re-enable;
		// scheduling a delayed Wiki recompilation here creates duplicate events
		// and a visible 20-second oscillation.
		s.publishKnowledgeCompileStatusChange(ctx, kb.TenantID, doc.KbID, docID, statusInt)
		result[docID] = map[string]string{"status": status}
	}

	if hasError {
		return result, common.CodeServerError, fmt.Errorf("partial failure")
	}
	return result, common.CodeSuccess, nil
}

// statusRevertTimeout bounds the restore of a failed status toggle.
const statusRevertTimeout = 30 * time.Second

// revertStatusToggle undoes a status toggle that failed after the SQL status was
// written to newStatus: the SQL status returns to previousStatus and, when
// textWritten / visionWritten say that store may already carry the new
// availability, that store returns to the previous availability. The retry then
// re-applies every store instead of meeting the equal-status early return.
//
// The restore runs on a context detached from ctx's cancellation (a cancelled
// request still restores) and bounded by statusRevertTimeout. The SQL restore
// applies only while the status is still newStatus; when another request has
// changed it since, that request's value stands and the stores are left alone.
// The returned error lists every restore that failed.
func (s *DocumentService) revertStatusToggle(ctx context.Context, tenantID, datasetID, documentID, newStatus string, previousStatus interface{}, textWritten, visionWritten bool) error {
	ctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), statusRevertTimeout)
	defer cancel()

	res := dao.DB.WithContext(ctx).Model(&entity.Document{}).
		Where("id = ? AND status = ?", documentID, newStatus).
		Updates(map[string]interface{}{"status": previousStatus})
	if res.Error != nil {
		common.Warn("document status toggle: failed to restore the status",
			zap.String("document_id", documentID), zap.Error(res.Error))
		return fmt.Errorf("status restore failed (the document stays at status %s): %w", newStatus, res.Error)
	}
	if res.RowsAffected == 0 {
		return nil
	}
	if s.docEngine == nil {
		return nil
	}
	previous := 1
	if text, ok := previousStatus.(string); ok {
		if n, convErr := strconv.Atoi(text); convErr == nil {
			previous = n
		}
	}
	var failures []error
	if textWritten {
		if err := s.updateDocumentChunkAvailability(ctx, tenantID, datasetID, documentID, previous); err != nil {
			common.Warn("document status toggle: failed to restore the text availability",
				zap.String("document_id", documentID), zap.Error(err))
			failures = append(failures, fmt.Errorf("text availability restore failed: %w", err))
		}
	}
	if visionWritten {
		if err := forkrun.SetVisionDocAvailability(ctx, s.docEngine, tenantID, datasetID, documentID, previous); err != nil {
			common.Warn("document status toggle: failed to restore the vision availability",
				zap.String("document_id", documentID), zap.Error(err))
			failures = append(failures, fmt.Errorf("vision availability restore failed: %w", err))
		}
	}
	return errors.Join(failures...)
}

func (s *DocumentService) UpdateDatasetDocument(ctx context.Context, userID, datasetID, documentID string, req *UpdateDatasetDocumentRequest, present map[string]bool) (*UpdateDatasetDocumentResponse, common.ErrorCode, error) {
	tenantID := userID
	kb, err := s.kbDAO.GetByIDAndTenantID(ctx, dao.DB, datasetID, tenantID)
	if err != nil {
		if dao.IsNotFoundErr(err) {
			return nil, common.CodeDataError, errors.New("you don't own the dataset")
		}
		return nil, common.CodeDataError, errors.New("can't find this dataset")
	}

	doc, err := s.documentDAO.GetByDocumentIDAndDatasetID(ctx, dao.DB, documentID, datasetID)
	if err != nil {
		if dao.IsNotFoundErr(err) {
			return nil, common.CodeDataError, errors.New("the dataset doesn't own the document")
		}
		return nil, common.CodeServerError, err
	}

	if code, err := s.validateDatasetDocumentUpdate(ctx, datasetID, documentID, userID, doc, req, present); err != nil {
		return nil, code, err
	}

	// A request that may re-parse takes a fork-profile document's run lease
	// before it changes anything, and holds it through the reset (rebase
	// invariant L24): a live fork run refuses the whole update.
	forkGuard := &forkrun.Guard{}
	if req.ParseType != nil || (present["chunk_method"] && req.ChunkMethod != nil) {
		if forkGuard, err = forkrun.GuardForkDocuments(ctx, kb.TenantID, doc.KbID, doc.ID); err != nil {
			return nil, common.CodeDataError, err
		}
		defer forkGuard.Release()
	}

	// Resolve the effective parse mode once: parse_type is authoritative when
	// present, otherwise inherit the dataset's current mode. Both the
	// parser_config cleaning and the reparse targeting derive from this single
	// resolution so they can never disagree. (See service.ResolveParseMode.)
	isPipeline, effParserID, effPipelineID := service.ResolveParseMode(
		req.ParseType, req.ParserID, req.PipelineID,
		service.ParseModeState{ParserID: kb.ParserID, PipelineID: kb.PipelineID})

	// Apply parser_id / pipeline_id changes. parse_type is validated earlier
	// (in validateDatasetDocumentUpdate); reparse only fires when parse_type
	// explicitly selects a mode. The mode direction comes from the same
	// isPipeline resolution above.
	var reparseParserID, reparsePipelineID *string
	if req.ParseType != nil {
		switch {
		case !isPipeline: // BuiltIn
			if present["parser_id"] && req.ParserID != nil {
				if p := strings.TrimSpace(*req.ParserID); p != "" {
					reparseParserID = &p
				}
			}
			// Drop any prior canvas so the worker falls back to the builtin template.
			empty := ""
			reparsePipelineID = &empty
		case isPipeline: // Pipeline
			if present["pipeline_id"] && req.PipelineID != nil {
				reparsePipelineID = req.PipelineID
			}
		}
	} else if present["chunk_method"] && req.ChunkMethod != nil {
		// chunk_method is the public alias for a direct parser change; it does
		// not require parse_type (mirrors Python's update_chunk_method).
		if p := strings.TrimSpace(*req.ChunkMethod); !strings.EqualFold(p, doc.ParserID) {
			reparseParserID = &p
			empty := ""
			reparsePipelineID = &empty
		} else if doc.PipelineID != nil && *doc.PipelineID != "" {
			empty := ""
			reparsePipelineID = &empty
		}
	}

	// A fork-profile document whose parser is reset is admitted as it will be
	// re-parsed (the new parser, pipeline and name) under its lease before any
	// field is written (rebase invariant L32): a refusal writes, purges and
	// resets nothing.
	if forkGuard.Holds(doc.ID) && (reparseParserID != nil || reparsePipelineID != nil) {
		wouldBe := *doc
		if reparseParserID != nil {
			wouldBe.ParserID = *reparseParserID
		}
		if reparsePipelineID != nil {
			pipelineID := *reparsePipelineID
			wouldBe.PipelineID = &pipelineID
		}
		if present["name"] && req.Name != nil {
			name := *req.Name
			wouldBe.Name = &name
		}
		if err = s.admitForkReparse(ctx, &wouldBe); err != nil {
			return nil, common.CodeDataError, err
		}
	}

	if present["meta_fields"] {
		if err = s.replaceDocumentMetadata(ctx, documentID, req.MetaFields); err != nil {
			return nil, common.CodeDataError, err
		}
	}

	if present["name"] && req.Name != nil && (doc.Name == nil || *req.Name != *doc.Name) {
		if err = s.updateDocumentNameOnly(ctx, doc, kb.TenantID, *req.Name); err != nil {
			return nil, common.CodeDataError, err
		}
	}

	if present["parser_config"] && req.ParserConfig != nil {
		// Normalize "pages" ranges before persistence. Invalid ranges are
		// rejected (fail-fast) — the request is aborted with a clear error.
		if err = pipelinepkg.NormalizeParserConfigPages(req.ParserConfig); err != nil {
			return nil, common.CodeDataError, err
		}
		var dslJSON []byte
		dslJSON, err = service.LoadPipelineDSL(ctx, isPipeline, effParserID, effPipelineID)
		if err != nil {
			common.Warn("cleanAndUpdateDocumentParserConfig: failed to load DSL, falling back to merge",
				zap.Error(err))
			if err = s.updateDocumentParserConfig(ctx, doc.ID, req.ParserConfig); err != nil {
				return nil, common.CodeDataError, err
			}
		} else {
			cleaned := pipelinepkg.BuildParserConfig(dslJSON, req.ParserConfig)
			pipelinepkg.ApplyParentChildChunkerConfig(cleaned, req.ParserConfig)
			tenant, tenantErr := dao.NewTenantDAO().GetByID(ctx, dao.DB, kb.TenantID)
			if tenantErr == nil && tenant != nil {
				cleaned = service.ApplyComponentScopedParserConfig(
					cleaned,
					tenant.LLMID,
				)
			}
			if err = s.documentDAO.UpdateByID(ctx, dao.DB, doc.ID, map[string]interface{}{
				"parser_config": cleaned,
			}); err != nil {
				return nil, common.CodeDataError, err
			}
		}
	}

	if reparseParserID != nil || reparsePipelineID != nil {
		if err = forkGuard.Purge(); err != nil {
			return nil, common.CodeDataError, err
		}
		if err = s.resetDocumentForReparse(ctx, doc, kb.TenantID, reparseParserID, reparsePipelineID); err != nil {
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
		return nil, common.CodeDataError, errors.New("database operation failed")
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
			"document is currently %q and cannot be modified; stop parsing or wait for it to finish before updating its configuration", task.Status)
	case common.IsTerminalTaskStatus(task.Status):
		return common.CodeSuccess, nil
	default:
		return common.CodeDataError, fmt.Errorf("document has unrecognized task status %q", task.Status)
	}
}

func (s *DocumentService) validateDatasetDocumentUpdate(ctx context.Context, datasetID, documentID, userID string, doc *entity.Document, req *UpdateDatasetDocumentRequest, present map[string]bool) (common.ErrorCode, error) {
	if req == nil {
		return common.CodeDataError, errors.New("invalid request payload")
	}

	// Reject any configuration edit while the document is parsing or scheduled.
	// This guard is field-agnostic: every editable field (name, parser_config,
	// chunk_method, pipeline_id, enabled, meta_fields) is blocked so the
	// in-flight parser never reads a config that changed underneath it.
	if len(present) > 0 {
		if code, err := s.validateDocumentModifiable(ctx, doc); err != nil {
			return code, err
		}
	}
	// The fork's route refuses an explicit null name before anything else.
	if present["name"] && req.Name == nil {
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
	}

	if present["enabled"] && req.Enabled == nil {
		return common.CodeDataError, errors.New("`enabled` value invalid, only accept 0 or 1")
	}

	if present["parse_type"] || present["parser_id"] || present["pipeline_id"] {
		isBuiltin, _, err := service.ValidateParseTypeMode(req.ParseType, req.ParserID, req.PipelineID)
		if err != nil {
			return common.CodeDataError, err
		}
		// The parser_id type constraint (visual/presentation) only applies in
		// builtin mode — in pipeline mode parser_id is not applicable.
		if isBuiltin && present["parser_id"] && req.ParserID != nil {
			parserID := strings.TrimSpace(*req.ParserID)
			if (doc.Type == "visual" && parserID != "picture") || (isPresentationFile(doc.Name) && parserID != "presentation") {
				return common.CodeDataError, errors.New("not supported yet")
			}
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
// (101), then extension check (101), then duplicate check (102).
func (s *DocumentService) validateDocumentName(ctx context.Context, doc *entity.Document, newName string) (common.ErrorCode, error) {
	if len([]byte(newName)) > 255 {
		return common.CodeArgumentError, errors.New("File name must be 255 bytes or less.")
	}

	oldName := ""
	if doc.Name != nil {
		oldName = *doc.Name
	}

	if strings.ToLower(filepath.Ext(newName)) != strings.ToLower(filepath.Ext(oldName)) {
		return common.CodeArgumentError, errors.New("the extension of file can't be changed")
	}

	docs, err := s.documentDAO.GetByNameAndKBID(ctx, dao.DB, newName, doc.KbID)
	if err != nil {
		return common.CodeServerError, err
	}
	for _, d := range docs {
		if d.ID != doc.ID && d.Name != nil && *d.Name == newName {
			return common.CodeDataError, errors.New("duplicated document name in the same dataset")
		}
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

// UnmarshalJSON decodes the request and keeps each field's JSON text.
// MetaFields is decoded again from the last exact "meta_fields" text alone,
// as json.loads keeps it: encoding/json merges every object it matches to the
// field (a repeated key, a case alias such as "META_FIELDS") into one map, so
// the stored dict would differ from the one validateMetaFields checks.
func (r *UpdateDatasetDocumentRequest) UnmarshalJSON(data []byte) error {
	type plain UpdateDatasetDocumentRequest
	if err := json.Unmarshal(data, (*plain)(r)); err != nil {
		return err
	}
	if err := json.Unmarshal(data, &r.inputs); err != nil {
		return err
	}
	r.MetaFields = nil
	if raw, ok := r.inputs["meta_fields"]; ok {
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
// the model's field order (chunk_method, enabled, chunk_count, token_count,
// progress, meta_fields), joined by "\n". A field's constraints run before
// its validator; the Value is str() of the input. Type errors are the
// handler's (encoding/json); parser_config is checked there too.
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
	if present["chunk_method"] && r.ChunkMethod != nil {
		if cm := *r.ChunkMethod; cm != "" && !validDocumentChunkMethods[cm] {
			add("chunk_method", fmt.Sprintf("`chunk_method` %s doesn't exist", cm), cm)
		}
	}
	if present["enabled"] && r.Enabled != nil {
		if *r.Enabled < 0 {
			add("enabled", ge0, strconv.Itoa(*r.Enabled))
		} else if *r.Enabled > 1 {
			add("enabled", le1, strconv.Itoa(*r.Enabled))
		}
	}
	for _, count := range []struct {
		field string
		value *int64
	}{{"chunk_count", r.ChunkCount}, {"token_count", r.TokenCount}} {
		if present[count.field] && count.value != nil && *count.value < 0 {
			add(count.field, ge0, strconv.FormatInt(*count.value, 10))
		}
	}
	if present["progress"] && r.Progress != nil {
		if *r.Progress < 0 {
			add("progress", ge0, pyvalue.FloatRepr(*r.Progress))
		} else if *r.Progress > 1 {
			add("progress", le1, pyvalue.FloatRepr(*r.Progress))
		}
	}
	if present["meta_fields"] {
		if err := validateMetaFields(r.metaFieldsInput()); err != nil {
			lines = append(lines, err.Error())
		}
	}
	if len(lines) == 0 {
		return nil
	}
	return errors.New(strings.Join(lines, "\n"))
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

func (s *DocumentService) updateDocumentNameOnly(ctx context.Context, doc *entity.Document, tenantID, newName string) error {
	if err := s.documentDAO.UpdateByID(ctx, dao.DB, doc.ID, map[string]interface{}{"name": newName}); err != nil {
		return errors.New("database error (Document rename)")
	}

	mappings, err := s.file2DocumentDAO.GetByDocumentID(ctx, dao.DB, doc.ID)
	if err == nil && len(mappings) > 0 && mappings[0].FileID != nil && s.fileDAO != nil {
		err = s.fileDAO.UpdateByID(ctx, dao.DB, *mappings[0].FileID, map[string]interface{}{"name": newName})
		if err != nil {
			return fmt.Errorf("file rename failed after document rename: %w", err)
		}
	}

	if s.docEngine == nil {
		return nil
	}

	titleTks, _ := tokenizer.Tokenize(newName)
	titleSmTks, _ := tokenizer.FineGrainedTokenize(titleTks)
	indexName := fmt.Sprintf("ragflow_%s", tenantID)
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

func (s *DocumentService) updateDocumentParserConfig(ctx context.Context, documentID string, config map[string]any) error {
	if len(config) == 0 {
		return nil
	}

	doc, err := s.documentDAO.GetByID(ctx, dao.DB, documentID)
	if err != nil {
		return fmt.Errorf("document(%s) not found", documentID)
	}

	merged := common.DeepMergeMaps(doc.ParserConfig, config)
	if _, ok := config["raptor"]; !ok {
		delete(merged, "raptor")
	}
	pipelinepkg.ApplyParentChildChunkerConfig(merged, config)

	return s.documentDAO.UpdateByID(ctx, dao.DB, documentID, map[string]interface{}{
		"parser_config": entity.JSONMap(merged),
	})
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

// validDocumentChunkMethods is UpdateDocumentReq's chunk_method set
// (validation_utils.py validate_document_chunk_method).
var validDocumentChunkMethods = map[string]bool{
	"naive": true, "manual": true, "qa": true, "table": true, "paper": true,
	"book": true, "laws": true, "presentation": true, "picture": true,
	"one": true, "knowledge_graph": true, "email": true, "audio": true, "tag": true,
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
