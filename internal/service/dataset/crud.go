package dataset

import (
	"context"
	"errors"
	"fmt"
	"sort"
	"strings"
	"time"
	"unicode/utf8"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	"ragflow/internal/forkprofile"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/knowledge_compile"
	pipelinepkg "ragflow/internal/ingestion/pipeline"
	"ragflow/internal/permission"
	permissionresponse "ragflow/internal/permission/response"
	"ragflow/internal/service"
	"ragflow/internal/storage"

	"go.uber.org/zap"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// ErrDatasetChanged refuses a dataset delete when a document arrived after the
// delete read the dataset's documents (RC-172): every row stays, and the
// request can be repeated.
var ErrDatasetChanged = errors.New("the dataset got a new document while it was being deleted; try again")

// datasetDeleteRowsSeam runs between a dataset delete's pre-transaction steps
// and its row transaction. Tests only.
var datasetDeleteRowsSeam func(kbID string)

// compileStoreOf is the dataset delete's compile-store handle: on the lab's
// qdrant router the view of the dataset's own chunks_ collection, any other
// engine as is. Unit pins replace it.
var compileStoreOf = func(e engine.DocEngine) engine.DocEngine { return engine.CompileStore(e) }

// newDeleteLeaseKeeper builds the keeper of a dataset delete's compile lease.
// Tests wrap it to cancel the lease context the way the keeper does.
var newDeleteLeaseKeeper = knowledge_compile.NewDeleteLeaseKeeper

// leaseStepError answers a failed step of a dataset delete that ran on leaseCtx
// (RC-787): when the keeper cancelled the lease context because the lease was
// lost, the cause is what the caller sees, wrapped with the step, not the
// step's own "context canceled". Any other failure, a cancelled request or the
// cleanup's own timeout included, comes back unchanged.
func leaseStepError(leaseCtx context.Context, step string, err error) error {
	if cause := context.Cause(leaseCtx); errors.Is(cause, knowledge_compile.ErrDatasetLeaseLost) {
		return fmt.Errorf("%s: %w", step, cause)
	}
	return err
}

// deleteDatasetErrorCode answers a failed dataset delete: a document that
// arrived during the delete, a dataset another writer holds or whose delete
// lease was lost, a fork lease another holder has (a document's run lease, the
// visual-graph fence or detach mutex: forkrun.ErrLeaseUnavailable), and a lock
// conflict can be repeated; anything else is a server error.
func deleteDatasetErrorCode(err error) common.ErrorCode {
	if errors.Is(err, ErrDatasetChanged) || errors.Is(err, knowledge_compile.ErrDatasetLeaseBusy) ||
		errors.Is(err, knowledge_compile.ErrDatasetLeaseLost) || errors.Is(err, forkrun.ErrLeaseUnavailable) ||
		dao.IsLockConflict(err) {
		return common.CodeConflict
	}
	return common.CodeServerError
}

// resolvePipelineVersionID determines which canvas version to bind for a
// dataset/document in Pipeline mode (design section 5 sticky snapshot). When a
// specific version is requested it must belong to the bound pipeline (ownership
// check, design T13); otherwise the latest version of the bound canvas is used.
// BuiltIn mode (no pipelineID) yields nil.
func resolvePipelineVersionID(ctx context.Context, db *gorm.DB, pipelineID *string, requestedVersionID *string) (*string, error) {
	if pipelineID == nil || strings.TrimSpace(*pipelineID) == "" {
		return nil, nil
	}
	canvasID := strings.TrimSpace(*pipelineID)
	if requestedVersionID != nil && strings.TrimSpace(*requestedVersionID) != "" {
		v, err := dao.NewUserCanvasVersionDAO().GetByID(ctx, db, strings.TrimSpace(*requestedVersionID))
		if err != nil {
			if errors.Is(err, dao.ErrUserCanvasVersionNotFound) {
				return nil, fmt.Errorf("pipeline version %s not found: %w", *requestedVersionID, service.ErrPipelineVersionMissing)
			}
			return nil, fmt.Errorf("load pipeline version %s: %w", *requestedVersionID, err)
		}
		if v.UserCanvasID != canvasID {
			return nil, fmt.Errorf("pipeline version %s does not belong to canvas %s: %w", *requestedVersionID, canvasID, service.ErrPipelineVersionMissing)
		}
		return requestedVersionID, nil
	}
	if v, err := dao.NewUserCanvasVersionDAO().GetLatest(ctx, db, canvasID); err == nil && v != nil {
		return &v.ID, nil
	}
	return nil, nil
}

// CreateDataset validates the caller's tenant and parser settings before persisting a dataset.
func (d *DatasetService) CreateDataset(ctx context.Context, req *service.CreateDatasetRequest) (map[string]interface{}, common.ErrorCode, error) {
	userID := strings.TrimSpace(permission.UserIDFromContext(ctx))
	tenantID := strings.TrimSpace(permission.TenantIDFromContext(ctx))
	if tenantID == "" {
		tenantID = userID
	}
	if tenantID == "" || userID == "" {
		return nil, common.CodeUnauthorized, errors.New("user id and tenant id are required")
	}
	if !common.IsValidString(req.Name) {
		return nil, common.CodeDataError, errors.New("dataset name must be string")
	}

	name := strings.TrimSpace(req.Name)
	if name == "" {
		return nil, common.CodeDataError, errors.New("dataset name can't be empty")
	}
	if utf8.RuneCountInString(name) > entity.DatasetNameLimit {
		return nil, common.CodeDataError, fmt.Errorf("dataset name length is %d which is larger than %d", utf8.RuneCountInString(name), entity.DatasetNameLimit)
	}

	tenant, err := d.tenantDAO.GetByID(ctx, dao.DB, tenantID)
	if err != nil || tenant == nil {
		return nil, common.CodeDataError, errors.New("tenant not found")
	}
	if err := permission.NewDatabaseChecker(dao.DB).CheckTenant(ctx, tenantID, permission.TenantMember); err != nil {
		code, permissionErr := permissionresponse.Normalize(err)
		return nil, code, permissionErr
	}
	if err := permission.NewDatabaseChecker(dao.DB).CheckFeature(ctx, "dataset", permission.ActionWrite); err != nil {
		code, permissionErr := permissionresponse.Normalize(err)
		return nil, code, permissionErr
	}

	// parse_type is required on dataset creation: it explicitly selects BuiltIn
	// (1) or Pipeline (2) mode. This replaces the previous silent default to
	// BuiltIn when the field was omitted. FromRequest validates the
	// parse_type/parser_id/pipeline_id triple; Resolve enforces that a selection
	// is actually present (current is nil on create).
	sel, err := service.FromRequest(req.ParseType, req.ParserID, req.PipelineID)
	if err != nil {
		return nil, common.CodeDataError, err
	}
	if _, err = service.Resolve(nil, sel); err != nil {
		return nil, common.CodeDataError, err
	}
	if sel.IsBuiltIn() && req.PipelineID != nil {
		req.PipelineID = nil
	}
	if sel.IsPipeline() && req.ParserID != nil {
		req.ParserID = nil
	}

	parserID := string(entity.ParserTypeGeneral)
	visibility := "me"
	embeddingModel := ""
	var language *string
	pipelineID := req.PipelineID

	if req.Permission != nil {
		visibility = strings.TrimSpace(*req.Permission)
		if visibility != "me" && visibility != "team" {
			return nil, common.CodeDataError, errors.New("Input should be 'me' or 'team'")
		}
	}
	if req.ParserID != nil {
		canonicalID, err := canonicalDatasetParserID(strings.TrimSpace(*req.ParserID))
		if err != nil {
			return nil, common.CodeDataError, err
		}
		parserID = canonicalID
		pipelineID = nil
	}
	if req.PipelineID != nil {
		normalizedPipelineID, err := normalizeDatasetPipelineID(*req.PipelineID)
		if err != nil {
			return nil, common.CodeDataError, err
		}
		pipelineID = normalizedPipelineID
		if pipelineID != nil && strings.TrimSpace(*pipelineID) != "" {
			parserID = ""
		}
	}
	if req.EmbeddingModel != nil {
		embeddingModel = strings.TrimSpace(*req.EmbeddingModel)
		if err = validateDatasetEmbeddingModel(embeddingModel); err != nil {
			return nil, common.CodeDataError, err
		}
	}
	if req.Language != nil {
		normalized, err := normalizeDatasetLanguage(*req.Language)
		if err != nil {
			return nil, common.CodeDataError, err
		}
		language = &normalized
	}

	if pipelineID != nil && strings.TrimSpace(*pipelineID) != "" {
		if ok, err := canvasAccessibleForUser(ctx, strings.TrimSpace(*pipelineID)); err != nil {
			return nil, common.CodeServerError, err
		} else if !ok {
			return nil, common.CodeDataError, errors.New("canvas is not accessible")
		}
	}

	if req.ParserConfig != nil {
		dropped, err := ValidateParserConfig(req.ParserConfig)
		if len(dropped) > 0 {
			common.Warn("dropping unscoped (flat) parser_config keys; keys must be component-scoped (contain ':')",
				zap.Strings("keys", dropped),
				zap.String("tenant_id", tenantID),
			)
		}
		if err != nil {
			return nil, common.CodeArgumentError, err
		}
		if err := pipelinepkg.NormalizeParserConfigPages(req.ParserConfig); err != nil {
			return nil, common.CodeArgumentError, err
		}
	}
	isPipeline := pipelineID != nil && strings.TrimSpace(*pipelineID) != ""
	// design C5/G3: an empty version in Pipeline mode is no longer auto-backfilled
	// to the canvas latest; the Save is rejected so the UI can show the red Missing
	// badge and surface the "版本信息缺失" error. BuiltIn mode (no canvas bound) is
	// exempt.
	if isPipeline && (req.PipelineVersionID == nil || strings.TrimSpace(*req.PipelineVersionID) == "") {
		return nil, common.CodeBadRequest, service.ErrPipelineVersionEmpty
	}
	pipelineVersionID, verr := resolvePipelineVersionID(ctx, dao.DB, pipelineID, req.PipelineVersionID)
	if verr != nil {
		return nil, common.CodeBadRequest, verr
	}

	modelFactory := service.NewModelFactory()
	modelCtx := permission.WithTenantID(ctx, tenantID)
	embdID, tenantEmbdID := "", ""
	if embeddingModel == "" {
		embeddingInfo, embeddingErr := modelFactory.ResolveDefaultInfo(modelCtx, entity.ModelTypeEmbedding)
		if embeddingErr == nil {
			embdID = service.ModelReference(embeddingInfo)
			tenantEmbdID = embeddingInfo.ID
		} else if !errors.Is(embeddingErr, service.ErrNoDefaultModel) {
			return nil, common.CodeServerError, embeddingErr
		}
	}
	if embeddingModel != "" {
		ok, message := d.verifyEmbeddingAvailability(ctx, embeddingModel, tenantID)
		if !ok {
			return nil, common.CodeDataError, errors.New(message)
		}
		embdID = embeddingModel
		tenantEmbdID = ""
	}
	if embdID != "" && tenantEmbdID == "" {
		target, err := modelFactory.ResolveInfo(modelCtx, entity.ModelTypeEmbedding, embdID)
		if err == nil {
			tenantEmbdID = target.ID
		} else {
			return nil, common.CodeDataError, err
		}
	}

	kbID := common.GenerateToken()
	status := string(entity.StatusValid)
	// Fall back to a numbered name when the requested one is already taken.
	dedupedName, dedupeErr := d.dedupeDatasetName(ctx, name, tenantID)
	if dedupeErr != nil {
		return nil, common.CodeServerError, dedupeErr
	}
	name = dedupedName

	llmID := ""
	// A gp- default must keep its group reference: ResolveDefaultInfo picks
	// the group's first active member and stamps that member's name into the
	// extractor/compiler llm_id — the UI then echoes a member name where the
	// group name is expected, and parse time loses the group's failover
	// provenance. Same pattern as search.go's completion-plan default.
	if ref, refErr := modelFactory.DefaultModelReference(modelCtx, entity.ModelTypeChat); refErr == nil {
		if _, isGroup := common.ParseGroupModelRef(ref); isGroup {
			llmID = ref
		}
	}
	if llmID == "" {
		chatInfo, chatErr := modelFactory.ResolveDefaultInfo(modelCtx, entity.ModelTypeChat)
		if chatErr == nil {
			llmID = service.ModelReference(chatInfo)
		} else if !errors.Is(chatErr, service.ErrNoDefaultModel) {
			return nil, common.CodeServerError, chatErr
		}
	}
	parserConfig, err := UpstreamParserConfig(ctx, parserID, pipelineID, pipelineVersionID, req.ParserConfig, llmID)
	if err != nil {
		return nil, common.CodeArgumentError, err
	}

	kb := &entity.Knowledgebase{
		ID:                kbID,
		PipelineVersionID: pipelineVersionID,
		Name:              name,
		UserID:            userID,
		TenantID:          tenantID,
		CreatedBy:         userID,
		ParserID:          parserID,
		PipelineID:        pipelineID,
		ParserConfig:      parserConfig,
		Permission:        visibility,
		Language:          language,
		EmbdID:            embdID,
		TenantEmbdID:      stringPtrIfNotEmpty(tenantEmbdID),
		Status:            &status,
	}

	if err = dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		if err := d.kbDAO.Create(ctx, tx, kb); err != nil {
			return err
		}
		if err := permission.NewDatabaseChecker(tx).GrantResourceOwner(ctx, permission.ResourceRef{Kind: permission.ResourceKindDataset, ID: kb.ID}); err != nil {
			return err
		}
		// Version 0 describes the dataset as created, so every later change has a
		// starting point to diff against and restore to.
		return d.seedDatasetBaselineVersionTxEE(ctx, tx, kb, userID)
	}); err != nil {
		if dao.IsDuplicateKeyErr(err) {
			return nil, common.CodeDataError, fmt.Errorf("dataset name '%s' already exists", name)
		}
		// Surface the real underlying DB error instead of masking it. The
		// generic "failed to save dataset" message made schema/constraint
		// mismatches in the go scheme impossible to diagnose in CI.
		common.Error("failed to save dataset", err, zap.String("name", name), zap.String("tenant_id", tenantID))
		return nil, common.CodeServerError, fmt.Errorf("failed to save dataset: %w", err)
	}

	createdKB, err := d.kbDAO.GetByID(ctx, dao.DB, kbID)
	if err != nil {
		return nil, common.CodeServerError, fmt.Errorf("load created dataset: %w", err)
	}
	if createdKB == nil {
		return nil, common.CodeServerError, errors.New("dataset created failed")
	}

	return datasetToMap(ctx, createdKB), common.CodeSuccess, nil
}

// UpstreamParserConfig is the knowledgebase.parser_config column a new
// dataset stores: the pipeline DSL's config for the method or pipeline with the
// requested keys, the parent_child block scoped onto every chunker node (its
// default shape when none is requested) and, when one is requested, the
// chunkers' children delimiters derived from it, and the
// component-scoped defaults with the tenant's llm_id. A fork-profile dataset
// stores it with no requested keys (its own config is the profile's), and so
// does the lab-data importer (forkquery/labdata) for the datasets it imports.
func UpstreamParserConfig(ctx context.Context, parserID string, pipelineID, pipelineVersionID *string, requested map[string]interface{}, llmID string) (entity.JSONMap, error) {
	isPipeline := pipelineID != nil && strings.TrimSpace(*pipelineID) != ""
	dslJSON, dslErr := service.LoadPipelineDSL(ctx, isPipeline, parserID, pipelineID, pipelineVersionID)
	parserConfig := entity.JSONMap{}
	if dslErr != nil {
		common.Warn("failed to load pipeline DSL for building parser_config",
			zap.String("parserID", parserID), zap.Error(dslErr))
	} else {
		var err error
		if parserConfig, err = pipelinepkg.BuildParserConfig(dslJSON, requested); err != nil {
			return nil, err
		}
	}

	// Preserve the public default shape without overriding pipeline delimiters
	// unless the request explicitly configures parent_child.
	parentChild := resolveParentChild(requested)
	parentChildConfigured := parentChild != nil
	if parentChild == nil {
		parentChild = map[string]interface{}{
			"use_parent_child":   false,
			"children_delimiter": "\n",
		}
	}
	// Scope parent_child onto every chunker node (component-scoped); no flat key.
	for componentID, value := range parserConfig {
		if !pipelinepkg.IsChunkerComponent(componentID) {
			continue
		}
		params, ok := value.(map[string]interface{})
		if !ok {
			params = map[string]interface{}{}
			parserConfig[componentID] = params
		}
		params["parent_child"] = parentChild
	}

	parentChildConfig := map[string]interface{}{}
	for componentID, value := range requested {
		if pipelinepkg.IsChunkerComponent(componentID) {
			parentChildConfig[componentID] = value
		}
	}
	if parentChildConfigured {
		pipelinepkg.ApplyParentChildChunkerConfig(parserConfig, parentChildConfig)
	}
	return service.ApplyComponentScopedParserConfig(parserConfig, llmID), nil
}

// dedupeDatasetName returns a non-colliding dataset name within the tenant,
// appending (1), (2), ... when the requested name is already taken.
func (d *DatasetService) dedupeDatasetName(ctx context.Context, name, tenantID string) (string, error) {
	return common.UniqueName(name, entity.DatasetNameLimit, func(candidate string) (bool, error) {
		return d.kbDAO.NameExists(ctx, dao.DB, tenantID, candidate)
	})
}

// GetDataset hides inaccessible datasets and enriches authorized results with size and connector data.
func (d *DatasetService) GetDataset(ctx context.Context, datasetID string) (map[string]interface{}, common.ErrorCode, error) {
	datasetID = strings.TrimSpace(datasetID)
	if datasetID == "" {
		return nil, common.CodeDataError, errors.New("lack of \"Dataset ID\"")
	}

	// Mirror Python's get_dataset: no UUID validation up front — any unknown
	// or malformed id simply fails the permission check.
	normalizedID, err := normalizeDatasetID(datasetID)
	if err != nil {
		code, permissionErr := permissionresponse.NormalizeHidden(permission.ErrResourceNotFound)
		return nil, code, permissionErr
	}
	datasetID = normalizedID

	if err := permission.NewDatabaseChecker(dao.DB).CheckResource(ctx, permission.ResourceRef{Kind: permission.ResourceKindDataset, ID: datasetID}, permission.OperationRead); err != nil {
		code, permissionErr := permissionresponse.NormalizeHidden(err)
		return nil, code, permissionErr
	}

	kb, err := d.kbDAO.GetByID(ctx, dao.DB, datasetID)
	if err != nil || kb == nil {
		code, permissionErr := permissionresponse.NormalizeHidden(permission.ErrResourceNotFound)
		return nil, code, permissionErr
	}

	data := datasetToMap(ctx, kb)
	access, err := permission.NewDatabaseChecker(dao.DB).ResolveAccess(ctx, permission.ResourceRef{
		Kind: permission.ResourceKindDataset,
		ID:   kb.ID,
	})
	if err != nil {
		code, permissionErr := permissionresponse.NormalizeHidden(err)
		return nil, code, permissionErr
	}
	data["operator_permission"] = access.PermissionMask

	size, err := d.documentDAO.SumSizeByDatasetID(ctx, dao.DB, datasetID)
	if err != nil {
		return nil, common.CodeServerError, fmt.Errorf("database operation failed: %w", err)
	}
	data["size"] = size

	connectors, err := d.connectorDAO.ListByDatasetID(ctx, dao.DB, datasetID)
	if err != nil {
		return nil, common.CodeServerError, fmt.Errorf("database operation failed: %w", err)
	}
	data["connectors"] = datasetConnectorsOrEmpty(connectors)

	// A fork-profile dataset also answers its fork config, profile marker and
	// chunk_method in the fork's vocabulary (Gate F F3/F15, G-N2);
	// parser_config stays the upstream column.
	profile, forkConfig, fork, err := forkprofile.Config(ctx, dao.DB, datasetID)
	if err != nil {
		return nil, common.CodeServerError, errors.New("database operation failed")
	}
	if fork {
		forkDatasetKeys(data, kb.ParserID, profile, forkConfig)
	}

	return data, common.CodeSuccess, nil
}

// DeleteDatasets limits deletion to authorized resources; delete-all remains tenant-scoped and owner-only.
func (d *DatasetService) DeleteDatasets(ctx context.Context, ids []string, deleteAll bool) (map[string]interface{}, common.ErrorCode, error) {
	userID := strings.TrimSpace(permission.UserIDFromContext(ctx))
	tenantID := strings.TrimSpace(permission.TenantIDFromContext(ctx))
	if tenantID == "" {
		tenantID = userID
	}
	if userID == "" {
		return nil, common.CodeUnauthorized, errors.New("user id is required")
	}

	normalizedIDs := make([]string, 0, len(ids))
	seenIDs := make(map[string]struct{}, len(ids))
	for _, id := range ids {
		normalizedID, err := normalizeDatasetID(id)
		if err != nil {
			return nil, common.CodeArgumentError, err
		}
		if _, seen := seenIDs[normalizedID]; seen {
			continue
		}
		seenIDs[normalizedID] = struct{}{}
		normalizedIDs = append(normalizedIDs, normalizedID)
	}

	checker := permission.NewDatabaseChecker(dao.DB)
	// Delete-all is tenant-scoped and remains an owner-only operation.
	if len(normalizedIDs) == 0 {
		if !deleteAll {
			return map[string]interface{}{"deleted": []string{}}, common.CodeSuccess, nil
		}
		if tenantID == "" {
			return nil, common.CodeUnauthorized, errors.New("tenant id is required to delete all datasets")
		}
		if err := checker.CheckTenant(ctx, tenantID, permission.TenantOwner); err != nil {
			code, permissionErr := permissionresponse.Normalize(err)
			return nil, code, permissionErr
		}
		kbs, err := d.kbDAO.Query(ctx, dao.DB, map[string]interface{}{"tenant_id": tenantID})
		if err != nil {
			return nil, common.CodeServerError, fmt.Errorf("database operation failed: %w", err)
		}
		for _, kb := range kbs {
			normalizedIDs = append(normalizedIDs, kb.ID)
		}
	}

	refs := make([]permission.ResourceRef, 0, len(normalizedIDs))
	for _, id := range normalizedIDs {
		refs = append(refs, permission.ResourceRef{Kind: permission.ResourceKindDataset, ID: id})
	}
	accessible, err := checker.FilterResources(ctx, refs, permission.OperationDelete)
	if err != nil {
		code, permissionErr := permissionresponse.Normalize(err)
		return nil, code, permissionErr
	}
	accessibleIDs := make(map[string]struct{}, len(accessible))
	for _, ref := range accessible {
		accessibleIDs[ref.ID] = struct{}{}
	}

	accessibleIDsInOrder := make([]string, 0, len(accessibleIDs))
	for _, id := range normalizedIDs {
		if _, ok := accessibleIDs[id]; ok {
			accessibleIDsInOrder = append(accessibleIDsInOrder, id)
		}
	}
	loaded, loadErr := service.LoadKBsInOrder(ctx, dao.DB, d.kbDAO, accessibleIDsInOrder)
	if loadErr != nil {
		return nil, common.CodeServerError, fmt.Errorf("database operation failed: %w", loadErr)
	}

	kbs := make([]*entity.Knowledgebase, 0, len(accessibleIDsInOrder))
	unauthorizedIDs := make([]string, 0)
	for i, kb := range loaded {
		if kb == nil {
			unauthorizedIDs = append(unauthorizedIDs, accessibleIDsInOrder[i])
			continue
		}
		kbs = append(kbs, kb)
	}
	for _, id := range normalizedIDs {
		if _, ok := accessibleIDs[id]; !ok {
			unauthorizedIDs = append(unauthorizedIDs, id)
		}
	}
	if len(unauthorizedIDs) > 0 {
		_, permissionErr := permissionresponse.Normalize(permission.ErrPermissionDenied)
		return nil, common.CodeForbidden, permissionErr
	}

	// A dataset's post-commit cleanup messages go to the success answer's
	// errors, at most five (dataset_api_service.py:727). The batch still
	// stops at the first failed dataset; the messages of datasets deleted
	// before it reach only the log.
	successCount := 0
	cleanupErrors := []string{}
	for _, kb := range kbs {
		messages, err := d.deleteDataset(ctx, kb)
		if err != nil {
			common.Warn("deleteDataset failed", zap.String("dataset", datasetNameAndID(kb)), zap.String("kb_id", kb.ID), zap.Error(err))
			return nil, deleteDatasetErrorCode(err), err
		}
		cleanupErrors = append(cleanupErrors, messages...)
		successCount++
	}
	if len(cleanupErrors) > maxDeleteCleanupErrors {
		cleanupErrors = cleanupErrors[:maxDeleteCleanupErrors]
	}

	return map[string]interface{}{
		"success_count": successCount,
		"errors":        cleanupErrors,
	}, common.CodeSuccess, nil
}

// maxDeleteCleanupErrors bounds the errors of a delete's success answer, as
// prod's errors[:5].
const maxDeleteCleanupErrors = 5

// deleteDataset deletes the dataset. With the rows deleted it returns the
// messages of the cleanup after the commit that failed (the vision
// collections the dataset owned); the dataset stays deleted.
func (d *DatasetService) deleteDataset(ctx context.Context, kb *entity.Knowledgebase) ([]string, error) {
	// The fork profile decides the branch; it is read once and carried past
	// the commit, which deletes the profile row.
	forkProfile, err := forkprofile.Of(ctx, dao.DB, kb.ID)
	if err != nil {
		return nil, fmt.Errorf("fork profile of dataset %s: %w", kb.ID, err)
	}
	// A dataset without a fork profile runs unleased: its in-flight
	// ingestion is stopped before its rows and objects go. This waits, so it
	// stays outside the delete transaction. A fork-profile dataset gets no
	// stop phase: nothing is written before the run-lease guard below, which
	// refuses a live run (rebase invariant L24).
	if forkProfile == nil {
		if err := d.stopDatasetIngestionTasks(ctx, kb, datasetNameAndID(kb)); err != nil {
			return nil, err
		}
	}
	storageImpl := storage.GetStorageFactory().GetStorage()
	if storageImpl == nil {
		return nil, fmt.Errorf("storage not initialized")
	}
	datasetNameID := datasetNameAndID(kb)

	// Collect document IDs first so engine cleanup can run before the
	// transaction (engine ops are not transactional). The read comes after
	// the stop wait, so a document uploaded during the wait is in the
	// snapshot; id order is the order the guard takes the leases in.
	var documents []entity.Document
	if err := dao.DB.Select("id", "name", "location").Where("kb_id = ?", kb.ID).Order("id").Find(&documents).Error; err != nil {
		return nil, fmt.Errorf("delete dataset error for %s", kb.ID)
	}
	// The keeper renews the delete lease taken below and cancels leaseCtx when
	// the lease is lost; every external step runs on leaseCtx or on cleanupCtx
	// derived from it (RC-787).
	keeper, leaseCtx := newDeleteLeaseKeeper(ctx)
	committed := false
	defer func() {
		if !committed {
			_ = keeper.Release(ctx)
		}
	}()
	cleanupCtx, cancel := context.WithTimeout(leaseCtx, 5*time.Minute)
	defer cancel()
	docIDs := extractDocIDs(documents)
	// Fork-profile documents are purged first, under every document's run
	// lease, held until the dataset's rows are gone: a live fork run refuses
	// the delete before any object is removed (rebase invariant L24).
	forkGuard, err := forkrun.GuardForkDocuments(leaseCtx, kb.TenantID, kb.ID, docIDs...)
	if err != nil {
		return nil, leaseStepError(leaseCtx, "guard the fork documents", err)
	}
	defer forkGuard.Release()
	// The compile lease is taken before the first removal: a live restore or
	// delete lease refuses the delete here, and from now on the scheduler and
	// the wiki-dirty worker leave the dataset alone. A dataset that is already
	// gone (the other delete route committed first) answers as deleted. The
	// keeper learns the token at once, so a failure of the revoke still
	// releases the lease.
	leaseToken, err := knowledge_compile.BeginDeleteLease(leaseCtx, kb.ID)
	if errors.Is(err, knowledge_compile.ErrDatasetGone) {
		// The other delete route already deleted the dataset's rows and ran its
		// own cleanup; nothing is registered with the keeper, and the deferred
		// releases run as on any other return.
		return nil, nil
	}
	if err != nil {
		return nil, leaseStepError(leaseCtx, "take the delete lease", err)
	}
	keeper.Add(kb.ID, leaseToken)
	if err := knowledge_compile.RevokeWikiDirtyClaims(leaseCtx, kb.ID); err != nil {
		return nil, leaseStepError(leaseCtx, "revoke the wiki dirty claims", err)
	}
	if err := forkGuard.Purge(); err != nil {
		return nil, leaseStepError(leaseCtx, "purge the fork documents", err)
	}
	// Every document's purge moved the visual-graph token; the dataset's own
	// bump also covers a dataset without documents (VG design R2-5). It is the
	// first change after the purges and is committed under the fence, so an
	// in-flight build's next mutation is refused.
	if forkProfile != nil {
		owner := fmt.Sprintf("dataset-delete:%s:%d", kb.ID, time.Now().UnixNano())
		if err := forkrun.BumpPurgeTokenUnderFence(leaseCtx, dao.DB, kb.ID, "", owner); err != nil {
			return nil, leaseStepError(leaseCtx, "bump the purge token", err)
		}
	}
	for _, document := range documents {
		if document.Location == nil || *document.Location == "" {
			continue
		}
		docNameID := documentNameAndID(document)
		exists, err := storageImpl.ObjectExists(cleanupCtx, kb.ID, *document.Location)
		if err != nil {
			return nil, leaseStepError(leaseCtx, "check a document object", fmt.Errorf("check document %s in dataset %s: %w", document.ID, kb.ID, err))
		}
		if !exists {
			common.Warn("Dataset document object already missing", zap.String("document", docNameID), zap.String("document_id", document.ID), zap.String("dataset", datasetNameID), zap.String("bucket", kb.ID))
			continue
		}
		if err := storageImpl.Remove(cleanupCtx, kb.ID, *document.Location); err != nil {
			return nil, leaseStepError(leaseCtx, "remove a document object", fmt.Errorf("remove document %s from dataset %s: %w", docNameID, kb.ID, err))
		}
		common.Info("Removed dataset document object", zap.String("document", docNameID), zap.String("document_id", document.ID), zap.String("dataset", datasetNameID), zap.String("bucket", kb.ID))
	}
	exists, err := storageImpl.BucketExistsWithError(cleanupCtx, kb.ID)
	if err != nil {
		return nil, leaseStepError(leaseCtx, "check the bucket", fmt.Errorf("check dataset bucket %s: %w", kb.ID, err))
	}
	if !exists {
		common.Warn("Dataset bucket already missing", zap.String("dataset", datasetNameID), zap.String("bucket", kb.ID))
	} else {
		if err := storageImpl.RemoveBucket(cleanupCtx, kb.ID); err != nil {
			return nil, leaseStepError(leaseCtx, "remove the bucket", fmt.Errorf("remove dataset bucket for dataset %s: %w", datasetNameID, err))
		}
		common.Info("Removed dataset bucket", zap.String("dataset", datasetNameID), zap.String("bucket", kb.ID))
	}
	if len(docIDs) > 0 {
		if err := d.deleteDatasetEngineData(leaseCtx, kb, docIDs); err != nil {
			return nil, leaseStepError(leaseCtx, "delete the engine data", err)
		}
	}
	// The dataset's points in the legacy tenant-wide vision collection are
	// removed here (the profile row still exists, and the guard is still
	// held); its own vision collections go after the commit.
	if err := forkrun.DeleteDatasetLegacyVision(cleanupCtx, d.docEngine, kb.TenantID, kb.ID); err != nil {
		return nil, leaseStepError(leaseCtx, "delete the legacy vision points", fmt.Errorf("delete legacy vision points of dataset %s: %w", kb.ID, err))
	}
	// The dataset's visual-graph rows go by dataset scope, also those whose
	// owners are no longer documents (VG design §2 "Dataset delete", r1 M4).
	if wiper, ok := d.docEngine.(visualGraphWiper); ok && forkProfile != nil {
		if err := wiper.WipeVisualGraph(cleanupCtx, "ragflow_"+kb.TenantID, kb.ID); err != nil {
			return nil, leaseStepError(leaseCtx, "wipe the visual graph", fmt.Errorf("wipe visual graph of dataset %s: %w", kb.ID, err))
		}
	}
	// On qdrant every dataset's compile store, its own chunks_ collection,
	// goes with the dataset, a fork dataset's too, documents or not. It is
	// dropped before the row transaction, so a failed drop leaves the
	// knowledgebase and document rows and the delete can be repeated, and
	// again after the commit (dropCompileStoreAfterDelete). The tenant
	// collection a fork dataset's rows live in is never named by these drops.
	compileStore := d.docEngine != nil && d.docEngine.GetType() == "qdrant"
	if compileStore {
		if err := compileStoreOf(d.docEngine).DropChunkStore(cleanupCtx, "ragflow_"+kb.TenantID, kb.ID); err != nil {
			return nil, leaseStepError(leaseCtx, "drop the compile store", fmt.Errorf("drop the store of dataset %s: %w", kb.ID, err))
		}
	}
	// The last renewal: a lease that was lost or lapsed during the cleanup
	// refuses the delete here, before any row is touched. Nothing renews it
	// after this, so the row transaction runs without a touch.
	if err := keeper.Finish(ctx); err != nil {
		return nil, fmt.Errorf("delete dataset %s: confirm the delete lease: %w", kb.ID, err)
	}

	// The dataset's folder rows, by the predicate the row transaction deletes
	// them with; the transaction locks them by id first (RC-172).
	var folderIDs []string
	if err := dao.DB.WithContext(leaseCtx).Model(&entity.File{}).
		Where("source_type = ? AND type = ? AND name = ? AND tenant_id = ?",
			string(entity.FileSourceKnowledgebase), "folder", kb.Name, kb.TenantID).
		Pluck("id", &folderIDs).Error; err != nil {
		return nil, leaseStepError(leaseCtx, "read the dataset folder", fmt.Errorf("read the folder of dataset %s: %w", kb.ID, err))
	}
	if datasetDeleteRowsSeam != nil {
		datasetDeleteRowsSeam(kb.ID)
	}
	snapshot := make(map[string]struct{}, len(docIDs))
	for _, id := range docIDs {
		snapshot[id] = struct{}{}
	}
	stepErr := func(step string, err error) error {
		return fmt.Errorf("delete dataset %s: %s: %w", kb.ID, step, err)
	}

	// Lock order (RC-172, design U3): the dataset folder rows, then the
	// mappings and the dataset's File rows, then the document rows, then the
	// knowledgebase row, the fork rows and the task rows. The folder lock is
	// the first statement, so the mapping read below is the first plain read
	// after it: an upload's File step that committed before the lock is seen
	// there, one that comes later finds its folder gone (LockParentFolder).
	if err := dao.DB.Transaction(func(tx *gorm.DB) error {
		if len(folderIDs) > 0 {
			var locked []string
			if err := tx.Model(&entity.File{}).Clauses(clause.Locking{Strength: "UPDATE"}).
				Where("id IN ?", folderIDs).Pluck("id", &locked).Error; err != nil {
				return stepErr("lock the dataset folder", err)
			}
		}
		if len(docIDs) > 0 {
			var mappings []entity.File2Document
			if err := tx.Where("document_id IN ?", docIDs).Find(&mappings).Error; err != nil {
				return stepErr("read the mappings", err)
			}
			fileIDs := extractUniqueFileIDs(mappings)

			if err := tx.Where("document_id IN ?", docIDs).Delete(&entity.File2Document{}).Error; err != nil {
				return stepErr("delete the mappings", err)
			}
			// A File still mapped to a document of another dataset stays.
			fileIDs, err := dao.NewFile2DocumentDAO().UnmappedFileIDs(ctx, tx, fileIDs)
			if err != nil {
				return stepErr("read the unmapped files", err)
			}
			if len(fileIDs) > 0 {
				if err := tx.Unscoped().Where("id IN ? AND source_type = ?", fileIDs, string(entity.FileSourceKnowledgebase)).Delete(&entity.File{}).Error; err != nil {
					return stepErr("delete the files", err)
				}
			}
		}
		// The dataset's documents, by a locking read: it waits for an insert
		// in flight and holds the kb_id range until the commit, so a later
		// insert finds no knowledgebase row and rolls back. A document the
		// cleanup above did not see refuses the delete.
		var current []string
		if err := tx.Model(&entity.Document{}).Clauses(clause.Locking{Strength: "UPDATE"}).
			Where("kb_id = ?", kb.ID).Pluck("id", &current).Error; err != nil {
			return stepErr("lock the documents", err)
		}
		for _, id := range current {
			if _, ok := snapshot[id]; !ok {
				return fmt.Errorf("%w: dataset %s, document %s", ErrDatasetChanged, kb.ID, id)
			}
		}
		if len(docIDs) > 0 {
			if err := tx.Where("id IN ?", docIDs).Delete(&entity.Document{}).Error; err != nil {
				return stepErr("delete the documents", err)
			}
		}
		// Then the dataset's ingestion tasks (rebase invariant L18: document
		// rows before ingestion tasks, as the run-identity paths take them;
		// the document rows are done with first, so no statement touches them
		// after a task row is locked). Locking the task rows serializes with
		// the event writers, which lock a task row before they insert its log
		// row.
		var ingestionTaskIDs []string
		if err := tx.Model(&entity.IngestionTask{}).
			Clauses(clause.Locking{Strength: "UPDATE"}).
			Where("dataset_id = ?", kb.ID).Order("id").Pluck("id", &ingestionTaskIDs).Error; err != nil {
			return stepErr("lock the ingestion tasks", err)
		}
		if len(ingestionTaskIDs) > 0 {
			if err := tx.Where("task_id IN ?", ingestionTaskIDs).Delete(&entity.IngestionTaskLog{}).Error; err != nil {
				return stepErr("delete the ingestion task logs", err)
			}
			if err := tx.Where("id IN ?", ingestionTaskIDs).Delete(&entity.IngestionTask{}).Error; err != nil {
				return stepErr("delete the ingestion tasks", err)
			}
		}

		// Delete the KB folder file record.
		if err := tx.Unscoped().
			Where("source_type = ? AND type = ? AND name = ? AND tenant_id = ?",
				string(entity.FileSourceKnowledgebase), "folder", kb.Name, kb.TenantID).
			Delete(&entity.File{}).Error; err != nil {
			return stepErr("delete the dataset folder", err)
		}

		// The dataset's page history (RC-792). Ids are read plainly and deleted
		// by primary key only: record locks, no next-key range on the unique
		// commit index, so a page commit inserting an item on another
		// connection is not waited on.
		var commitIDs, itemIDs []string
		if err := tx.Model(&entity.FileCommit{}).Where("folder_id = ?", kb.ID).Order("id").
			Pluck("id", &commitIDs).Error; err != nil {
			return stepErr("read the page commits", err)
		}
		for _, batch := range idBatches(commitIDs) {
			var ids []string
			if err := tx.Model(&entity.FileCommitItem{}).Where("commit_id IN ?", batch).
				Pluck("id", &ids).Error; err != nil {
				return stepErr("read the page commit items", err)
			}
			itemIDs = append(itemIDs, ids...)
		}
		if err := deleteByIDs(tx, &entity.FileCommitItem{}, itemIDs); err != nil {
			return stepErr("delete the page commit items", err)
		}
		if err := deleteByIDs(tx, &entity.FileCommit{}, commitIDs); err != nil {
			return stepErr("delete the page commits", err)
		}
		// The dataset's wiki-dirty rows: locked by primary key, refused while a
		// live claim of the dataset runs, deleted by the locked keys.
		dirtyIDs, err := knowledge_compile.LockWikiDirtyForDeleteTx(tx, []string{kb.ID})
		if err != nil {
			return stepErr("lock the wiki dirty rows", err)
		}
		if err := deleteByColumn(tx, &entity.WikiDocumentDirty{}, "document_id", dirtyIDs); err != nil {
			return stepErr("delete the wiki dirty rows", err)
		}

		// Rebase invariant L18's lock order: the document rows above, then
		// the knowledgebase row, then the fork rows (InsertDocument takes the
		// knowledgebase row before the profile row), then the task rows.
		if err := tx.Where("id = ?", kb.ID).Delete(&entity.Knowledgebase{}).Error; err != nil {
			return stepErr("delete the knowledgebase", err)
		}
		if forkmode.Enabled() {
			if err := dao.NewForkProfileDAO().DeleteByDataset(ctx, tx, kb.ID); err != nil {
				return stepErr("delete the fork profile", err)
			}
		}
		// The task rows come last: the index tasks referencing this KB, the
		// documents' tasks (their purge-open rows with them), then the
		// dataset's visual-graph marker and build row (the fork dataset update
		// writes the marker after the knowledgebase and profile rows).
		if taskIDs := datasetIndexTaskIDs(kb); len(taskIDs) > 0 {
			if err := tx.Where("id IN ?", taskIDs).Delete(&entity.Task{}).Error; err != nil {
				return stepErr("delete the index tasks", err)
			}
		}
		if len(docIDs) > 0 {
			if err := tx.Where("doc_id IN ?", docIDs).Delete(&entity.Task{}).Error; err != nil {
				return stepErr("delete the document tasks", err)
			}
		}
		if err := dao.DeleteDatasetRows(ctx, tx, []string{kb.ID}); err != nil {
			return stepErr("delete the dataset rows", err)
		}
		// The history names a dataset that no longer exists, so nothing can
		// restore it; drop it in the same transaction.
		if err := d.deleteDatasetVersionsTxEE(ctx, tx, kb.ID); err != nil {
			return stepErr("delete the dataset versions", err)
		}
		// The per-chunk history and index state of the removed documents have no
		// other collector: the removed-document cleanup only walks removal rows,
		// and a dataset delete never writes one.
		if err := deleteDatasetChunkRuntimeTxEE(ctx, tx, kb.ID); err != nil {
			return fmt.Errorf("delete dataset content history for %s: %w", kb.ID, err)
		}
		// Last: the scheduling row, the last lock of the transaction. A lease
		// that was lost or lapsed refuses the commit; otherwise the scheduling
		// rows go with the dataset, in the scheduler's order.
		if err := knowledge_compile.CheckDatasetLeaseTx(tx, kb.ID, leaseToken); err != nil {
			return stepErr("check the delete lease", err)
		}
		for _, model := range []any{&entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{}, &entity.KnowledgeCompileInflight{}} {
			if err := tx.Where("dataset_id = ?", kb.ID).Delete(model).Error; err != nil {
				return stepErr("delete the compile scheduling rows", err)
			}
		}
		return nil
	}); err != nil {
		return nil, err
	}
	committed = true
	messages := d.dropVisionCollectionsAfterDelete(ctx, kb)
	if forkProfile != nil {
		d.wipeVisualGraphAfterDelete(ctx, kb)
	}
	if compileStore {
		d.dropCompileStoreAfterDelete(ctx, kb)
	}
	// The metadata values of the removed documents live in the document
	// engine, which the transaction cannot reach: drop them once the rows
	// that named them are committed away.
	metadataCtx, cancelMetadata := context.WithTimeout(context.WithoutCancel(ctx), 5*time.Minute)
	deleteDatasetMetadataStatesEE(metadataCtx, kb.ID)
	cancelMetadata()
	common.Info("Deleted dataset", zap.String("dataset", datasetNameID), zap.String("kb_id", kb.ID))
	return messages, nil
}

// deleteIDBatch bounds the ids of one statement of a dataset delete.
const deleteIDBatch = 1000

// idBatches splits ids into sorted batches of deleteIDBatch.
func idBatches(ids []string) [][]string {
	sorted := append([]string(nil), ids...)
	sort.Strings(sorted)
	var batches [][]string
	for len(sorted) > 0 {
		n := min(deleteIDBatch, len(sorted))
		batches = append(batches, sorted[:n])
		sorted = sorted[n:]
	}
	return batches
}

// deleteByIDs deletes rows by primary key, sorted and in batches; no ids is no
// statement.
func deleteByIDs(tx *gorm.DB, model any, ids []string) error {
	return deleteByColumn(tx, model, "id", ids)
}

// deleteByColumn deletes rows whose key column is in ids, sorted and in
// batches; no ids is no statement.
func deleteByColumn(tx *gorm.DB, model any, column string, ids []string) error {
	for _, batch := range idBatches(ids) {
		if err := tx.Where(column+" IN ?", batch).Delete(model).Error; err != nil {
			return err
		}
	}
	return nil
}

// dropVisionCollectionsAfterDelete drops every vision collection the deleted
// dataset owns, of any generation, once its rows are gone (P-RC267 D7), with
// or without a fork profile before (forkrun.DropDatasetVisionCollections
// gates on the vision store). The guard is still held. The request context
// is detached, so a client disconnect does not leave a collection behind.
// The dataset is already deleted, so a failure is logged and returned as a
// message: the collection stays orphaned.
func (d *DatasetService) dropVisionCollectionsAfterDelete(ctx context.Context, kb *entity.Knowledgebase) []string {
	dropCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 5*time.Minute)
	defer cancel()
	messages := forkrun.DropDatasetVisionCollections(dropCtx, d.docEngine, kb.TenantID, kb.ID)
	for _, message := range messages {
		common.Warn("Deleted dataset's vision collection not dropped after the delete", zap.String("kb_id", kb.ID), zap.String("error", message))
	}
	return messages
}

// dropCompileStoreAfterDelete drops the deleted dataset's compile store once
// more after the commit. Until the commit the knowledgebase row exists, so a
// write in flight (a chunk add, an ingestion insert, a compile) may have
// recreated and filled the collection after the first drop; the store creates
// a collection only for a dataset with its row (ChunkStore.AdmitCreate), so
// once the row is gone this drop undoes that recreate and no later write can
// make another. The dataset is already deleted, so a failure is logged, not
// returned: the collection then stays as an orphan under a dataset id that no
// route can select.
func (d *DatasetService) dropCompileStoreAfterDelete(ctx context.Context, kb *entity.Knowledgebase) {
	dropCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 5*time.Minute)
	defer cancel()
	if err := compileStoreOf(d.docEngine).DropChunkStore(dropCtx, "ragflow_"+kb.TenantID, kb.ID); err != nil {
		common.Warn("Deleted dataset's compile store not dropped after the delete; the collection stays orphaned",
			zap.String("kb_id", kb.ID), zap.Error(err))
	}
}

// wipeVisualGraphAfterDelete wipes the deleted dataset's vg1 rows once more,
// under the fence lock (review r1 A-F4): a build armed on the dataset's new
// token after its bump could write and publish rows before the knowledgebase
// row went. Under the fence no build mutation is in flight, and every later
// one finds the row gone and is refused. The dataset is already deleted, so a
// failure here is logged, not returned.
func (d *DatasetService) wipeVisualGraphAfterDelete(ctx context.Context, kb *entity.Knowledgebase) {
	wiper, ok := d.docEngine.(visualGraphWiper)
	if !ok {
		return
	}
	ctx = context.WithoutCancel(ctx)
	fail := func(err error) {
		common.Warn("Deleted dataset's visual graph not wiped after the delete", zap.String("kb_id", kb.ID), zap.Error(err))
	}
	fence, err := forkrun.VGFenceLocks(kb.ID, fmt.Sprintf("dataset-delete-wipe:%s:%d", kb.ID, time.Now().UnixNano()))
	if err != nil {
		fail(err)
		return
	}
	acquired, err := fence.AcquireWithin(ctx)
	if err != nil {
		fail(err)
		return
	}
	if !acquired {
		fail(forkrun.ErrLeaseUnavailable)
		return
	}
	defer fence.Release(ctx)
	// Bounded like a fenced transaction: inside the fence lock's TTL.
	wipeCtx, cancel := context.WithTimeout(ctx, forkrun.VGFencedTxTimeout)
	defer cancel()
	if err := wiper.WipeVisualGraph(wipeCtx, "ragflow_"+kb.TenantID, kb.ID); err != nil {
		fail(err)
	}
}

// visualGraphWiper is the engine side of a dataset's visual-graph wipe;
// *qdrant.DocEngine implements it.
type visualGraphWiper interface {
	WipeVisualGraph(ctx context.Context, index, kbID string) error
}

var _ visualGraphWiper = (*qdrant.DocEngine)(nil)

func documentNameAndID(document entity.Document) string {
	if document.Name == nil || *document.Name == "" {
		return document.ID
	}
	return fmt.Sprintf("%s (%s)", *document.Name, document.ID)
}

func datasetNameAndID(kb *entity.Knowledgebase) string {
	if kb.Name == "" {
		return kb.ID
	}
	return fmt.Sprintf("%s (%s)", kb.Name, kb.ID)
}

// ListDatasets applies resource permissions before pagination and intersects an optional access user's scope.
func (d *DatasetService) ListDatasets(ctx context.Context, id, name string, page, pageSize int, terms []dao.OrderTerm, keywords string, ownerIDs []string, accessUserID, parserID string, ids []string) ([]map[string]interface{}, int64, common.ErrorCode, error) {
	id = strings.TrimSpace(id)
	accessUserID = strings.TrimSpace(accessUserID)
	if id != "" && len(ids) > 0 {
		return nil, 0, common.CodeDataError, fmt.Errorf("Should not provide both 'id':%s and 'ids'%s", id, pythonStringListRepr(ids))
	}
	if id != "" {
		normalizedID, err := normalizeDatasetID(id)
		if err != nil {
			return nil, 0, common.CodeArgumentError, err
		}
		id = normalizedID
	}

	name = strings.TrimSpace(name)

	if page <= 0 {
		page = common.DefaultPage
	}
	if pageSize <= 0 {
		pageSize = common.DefaultPageSize
	}

	terms = keepDatasetOrderTerms(terms)

	keywords = strings.TrimSpace(keywords)
	parserID = strings.TrimSpace(parserID)

	filteredOwnerIDs := make([]string, 0, len(ownerIDs))
	seenOwnerIDs := make(map[string]struct{}, len(ownerIDs))
	for _, ownerID := range ownerIDs {
		ownerID = strings.TrimSpace(ownerID)
		if ownerID == "" {
			continue
		}
		if _, exists := seenOwnerIDs[ownerID]; exists {
			continue
		}
		seenOwnerIDs[ownerID] = struct{}{}
		filteredOwnerIDs = append(filteredOwnerIDs, ownerID)
	}

	var kbs []*entity.KnowledgebaseListItem
	var total int64
	var deniedIDs []string
	operatorPermissions := make(map[string]int32)
	err := dao.DB.Transaction(func(tx *gorm.DB) error {
		checker := permission.NewDatabaseChecker(tx)
		accessCtx, hasAccessUser := accessUserContext(ctx, accessUserID)
		checkAccessAs := func(checkCtx context.Context, datasetID string) error {
			dependency := permission.ResourceRef{Kind: permission.ResourceKindDataset, ID: datasetID}
			return checker.CheckResource(checkCtx, dependency, permission.OperationRead)
		}
		checkAccess := func(datasetID string) error {
			if err := checkAccessAs(ctx, datasetID); err != nil {
				return err
			}
			if hasAccessUser {
				return checkAccessAs(accessCtx, datasetID)
			}
			return nil
		}
		listQuery := tx.WithContext(ctx).Model(&entity.Knowledgebase{})
		var resourceIDs []string

		switch {
		case id != "":
			checkErr := checkAccess(id)
			if checkErr != nil {
				return checkErr
			}
			listQuery = listQuery.Where("knowledgebase.id = ?", id)
		case len(ids) > 0:
			refs := make([]permission.ResourceRef, 0, len(ids))
			for _, datasetID := range ids {
				refs = append(refs, permission.ResourceRef{Kind: permission.ResourceKindDataset, ID: datasetID})
			}
			filterAs := func(checkCtx context.Context, refs []permission.ResourceRef) ([]permission.ResourceRef, error) {
				return checker.FilterResources(checkCtx, refs, permission.OperationRead)
			}
			visible, err := filterAs(ctx, refs)
			if err == nil && hasAccessUser && len(visible) > 0 {
				visible, err = filterAs(accessCtx, visible)
			}
			var allowed map[permission.ResourceRef]bool
			if err == nil {
				allowed = make(map[permission.ResourceRef]bool, len(visible))
				for _, ref := range visible {
					allowed[ref] = true
				}
			}

			resourceIDs = make([]string, 0, len(ids))
			for _, datasetID := range ids {
				var checkErr error
				if allowed == nil || strings.TrimSpace(datasetID) == "" {
					checkErr = checkAccess(datasetID)
				} else if !allowed[permission.ResourceRef{Kind: permission.ResourceKindDataset, ID: datasetID}] {
					checkErr = permission.ErrPermissionDenied
				}
				if checkErr == nil {
					resourceIDs = append(resourceIDs, datasetID)
					continue
				}
				if errors.Is(checkErr, permission.ErrPermissionDenied) ||
					errors.Is(checkErr, permission.ErrMembershipNotFound) ||
					errors.Is(checkErr, permission.ErrResourceNotFound) {
					deniedIDs = append(deniedIDs, datasetID)
					continue
				}
				return checkErr
			}
			if len(resourceIDs) == 0 {
				listQuery = listQuery.Where("1 = 0")
			} else {
				listQuery = listQuery.Where("knowledgebase.id IN ?", resourceIDs)
			}
		default:
			scopeQuery := permission.ScopeQuery{Kind: permission.ResourceKindDataset, Operation: permission.OperationRead}
			scope, checkErr := checker.QueryScope(ctx, scopeQuery)
			if checkErr != nil {
				return checkErr
			}
			listQuery = scope.Apply(listQuery)
			if hasAccessUser {
				accessScope, checkErr := checker.QueryScope(accessCtx, scopeQuery)
				if checkErr != nil {
					if errors.Is(checkErr, permission.ErrPermissionDenied) || errors.Is(checkErr, permission.ErrMembershipNotFound) || errors.Is(checkErr, permission.ErrResourceNotFound) {
						listQuery = listQuery.Where("1 = 0")
					} else {
						return checkErr
					}
				} else {
					listQuery = accessScope.Apply(listQuery)
				}
			}
		}
		listed, count, err := d.kbDAO.ListByQuery(ctx, listQuery, filteredOwnerIDs, page, pageSize, terms, keywords, parserID, name)
		if err != nil {
			return err
		}
		kbs, total = listed, count
		refs := make([]permission.ResourceRef, 0, len(kbs))
		for _, kb := range kbs {
			if kb != nil {
				refs = append(refs, permission.ResourceRef{Kind: permission.ResourceKindDataset, ID: kb.ID})
			}
		}
		if len(refs) == 0 {
			return nil
		}
		accesses, err := checker.ResolveAccesses(ctx, refs)
		if err != nil {
			return err
		}
		for _, ref := range refs {
			access, ok := accesses[ref]
			if !ok {
				// Preserve the list error when a resource changed after pagination.
				access, err = checker.ResolveAccess(ctx, ref)
				if err != nil {
					return err
				}
			}
			operatorPermissions[ref.ID] = access.PermissionMask
		}
		return nil
	})
	if err != nil {
		if errors.Is(err, permission.ErrUnauthenticated) || errors.Is(err, permission.ErrPermissionDenied) ||
			errors.Is(err, permission.ErrMembershipNotFound) || errors.Is(err, permission.ErrResourceNotFound) {
			code, permissionErr := permissionresponse.Normalize(err)
			return nil, 0, code, permissionErr
		}
		return nil, 0, common.CodeServerError, fmt.Errorf("database operation failed: %w", err)
	}
	if len(deniedIDs) > 0 {
		common.Warn("User lacks permission for datasets",
			zap.String("user_id", permission.UserIDFromContext(ctx)),
			zap.Strings("dataset_ids", common.Deduplicate(deniedIDs)),
		)
	}

	// Fork-profile datasets answer the same fork keys as the detail (one
	// query over the listed, already permitted rows).
	var forkConfigs map[string]dao.ProfileConfig
	if d.ForkSettingsMode() && len(kbs) > 0 {
		listedIDs := make([]string, 0, len(kbs))
		for _, kb := range kbs {
			if kb != nil {
				listedIDs = append(listedIDs, kb.ID)
			}
		}
		forkConfigs, err = dao.NewForkProfileDAO().ProfileConfigs(ctx, dao.DB, listedIDs)
		if err != nil {
			common.Error("failed to read the fork profiles of listed datasets", err, zap.Strings("dataset_ids", listedIDs))
			return nil, 0, common.CodeServerError, errors.New("database operation failed")
		}
	}

	data := make([]map[string]interface{}, 0, len(kbs))
	modelNameCache := make(map[string]string)
	// Resolve the latest version id per canvas once for the whole page so the
	// per-row outdated flag does not issue a GetLatest per dataset (N+1).
	latestVersionByCanvas := latestVersionIDsByCanvas(ctx, kbs)
	for _, kb := range kbs {
		if kb == nil {
			continue
		}
		item := datasetListItemToMap(latestVersionByCanvas, kb)
		item["operator_permission"] = operatorPermissions[kb.ID]
		if fork, ok := forkConfigs[kb.ID]; ok {
			forkDatasetKeys(item, kb.ParserID, fork.Profile, fork.Config)
		}
		// Mirror the memory list: surface the concrete model display name
		// (modelName@instance@provider) instead of a raw tenant_model ID.
		tenantEmbdID := ptrStringValue(kb.TenantEmbdID)
		if tenantEmbdID == "" && isHexID(kb.EmbdID) {
			tenantEmbdID = kb.EmbdID
		}
		item["embedding_model"] = service.ResolveTenantModelDisplayName(ctx, dao.DB, tenantEmbdID, kb.EmbdID, modelNameCache)
		data = append(data, item)
	}
	return data, total, common.CodeSuccess, nil
}

// ListDatasetFilters restricts owner choices to datasets the caller may read.
func (d *DatasetService) ListDatasetFilters(ctx context.Context) (map[string]interface{}, common.ErrorCode, error) {
	owners := make([]*entity.DatasetOwnerFilter, 0)
	err := dao.DB.Transaction(func(tx *gorm.DB) error {
		query := permission.ScopeQuery{Kind: permission.ResourceKindDataset, Operation: permission.OperationRead}
		scope, err := permission.NewDatabaseChecker(tx).QueryScope(ctx, query)
		if err != nil {
			return err
		}
		owners, err = d.kbDAO.GetOwnerFilterByQuery(ctx, scope.Apply(tx.Model(&entity.Knowledgebase{})))
		return err
	})
	if err != nil {
		if errors.Is(err, permission.ErrUnauthenticated) || errors.Is(err, permission.ErrPermissionDenied) ||
			errors.Is(err, permission.ErrMembershipNotFound) || errors.Is(err, permission.ErrResourceNotFound) {
			code, permissionErr := permissionresponse.Normalize(err)
			return nil, code, permissionErr
		}
		return nil, common.CodeServerError, fmt.Errorf("database operation failed: %w", err)
	}

	var total int64
	for _, owner := range owners {
		if owner != nil {
			total += owner.Count
		}
	}

	return map[string]interface{}{
		"filter": map[string]interface{}{
			"owner": owners,
		},
		"total": total,
	}, common.CodeSuccess, nil
}

// ptrStringValue safely dereferences a *string.
func ptrStringValue(s *string) string {
	if s == nil {
		return ""
	}
	return *s
}

// stringPtrIfNotEmpty returns a pointer to s if s is non-empty.
func stringPtrIfNotEmpty(s string) *string {
	if s == "" {
		return nil
	}
	return &s
}

// datasetIndexTaskIDs returns the deduplicated set of dataset-level index task
// ids recorded on the KB (graphrag/raptor/mindmap legacy task fields). It is
// used by deleteDataset to clear residual entity.Task rows when a KB is deleted.
// Kept here because it belongs to the dataset delete lifecycle, not the retired
// RunIndex scheduling path.
func datasetIndexTaskIDs(kb *entity.Knowledgebase) []string {
	taskIDs := make([]string, 0, 3)
	for _, taskID := range []*string{kb.GraphragTaskID, kb.RaptorTaskID, kb.MindmapTaskID} {
		if taskID != nil && *taskID != "" {
			taskIDs = append(taskIDs, *taskID)
		}
	}
	return common.Deduplicate(taskIDs)
}

// extractDocIDs returns the document IDs from a slice of documents.
func extractDocIDs(docs []entity.Document) []string {
	ids := make([]string, 0, len(docs))
	for _, doc := range docs {
		ids = append(ids, doc.ID)
	}
	return ids
}

// deleteDatasetEngineData cleans up engine-level chunks and metadata for all
// documents in a dataset being deleted. Called before the DB transaction
// because engine operations are not transactional.
// deleteDatasetEngineData removes the documents' chunks and metadata before
// their rows go; a failure stops the delete (retryable) instead of orphaning
// indexed data.
func (d *DatasetService) deleteDatasetEngineData(ctx context.Context, kb *entity.Knowledgebase, docIDs []string) error {
	if d.docEngine == nil || len(docIDs) == 0 {
		return nil
	}
	indexName := fmt.Sprintf("ragflow_%s", kb.TenantID)

	if _, err := d.docEngine.DeleteChunks(ctx, map[string]interface{}{"doc_id": docIDs}, indexName, kb.ID); err != nil {
		return fmt.Errorf("delete chunks for dataset %s: %w", kb.ID, err)
	}
	if _, err := d.docEngine.DeleteMetadata(ctx, map[string]interface{}{"id": docIDs}, kb.TenantID); err != nil {
		return fmt.Errorf("delete metadata for dataset %s: %w", kb.ID, err)
	}
	return nil
}

// extractUniqueFileIDs returns deduplicated, non-empty file IDs from
// file2document mappings. The extraction loop skips nil/empty FileIDs; the
// deduplication is delegated to the canonical common.Deduplicate, which preserves
// first-occurrence order and returns a non-nil empty slice for an all-skip input.
func extractUniqueFileIDs(mappings []entity.File2Document) []string {
	ids := make([]string, 0, len(mappings))
	for _, m := range mappings {
		if m.FileID == nil || *m.FileID == "" {
			continue
		}
		ids = append(ids, *m.FileID)
	}
	return common.Deduplicate(ids)
}

// defaultTaskStopWait is how long DeleteDatasets waits for ingestion workers to
// honour a stop request before deleting the dataset anyway.
const defaultTaskStopWait = 30 * time.Second

// stopDatasetIngestionTasks asks every active ingestion task of the dataset to
// stop (the worker polls the cancel flag every 500 ms) and waits up to
// taskStopWait for them to leave RUNNING/STOPPING. Tasks still active after the
// wait are marked STOPPED and a warning is logged; deleteDataset's row
// transaction then removes every task row of the dataset. Only datasets
// without a fork profile take this path (rebase invariant L24).
func (d *DatasetService) stopDatasetIngestionTasks(ctx context.Context, kb *entity.Knowledgebase, datasetNameID string) error {
	db := dao.DB.WithContext(ctx)
	var tasks []entity.IngestionTask
	if err := db.Where("dataset_id = ? AND status IN ?", kb.ID, common.ActiveTaskStatuses).Find(&tasks).Error; err != nil {
		return fmt.Errorf("list active ingestion tasks for dataset %s: %w", kb.ID, err)
	}
	if len(tasks) == 0 {
		return ctx.Err()
	}
	svc := d.ingestionTaskSvc
	if svc == nil {
		svc = service.NewIngestionTaskService()
	}
	for _, task := range tasks {
		if _, err := svc.RequestStop(ctx, task.ID); err != nil {
			common.Warn("Failed to request stop of ingestion task", zap.String("dataset", datasetNameID), zap.String("task", task.ID), zap.Error(err))
		}
	}
	wait := d.taskStopWait
	if wait <= 0 {
		wait = defaultTaskStopWait
	}
	deadline := time.Now().Add(wait)
	for {
		var running int64
		if err := db.Model(&entity.IngestionTask{}).
			Where("dataset_id = ? AND status IN ?", kb.ID, []string{common.RUNNING, common.STOPPING}).
			Count(&running).Error; err != nil {
			return fmt.Errorf("poll ingestion tasks for dataset %s: %w", kb.ID, err)
		}
		if running == 0 {
			return ctx.Err()
		}
		if !time.Now().Before(deadline) {
			common.Warn("Ingestion tasks did not stop in time; marking them stopped before dataset cleanup",
				zap.String("dataset", datasetNameID), zap.Int64("active_tasks", running), zap.Duration("waited", wait))
			if err := db.Model(&entity.IngestionTask{}).
				Where("dataset_id = ? AND status IN ?", kb.ID, []string{common.RUNNING, common.STOPPING}).
				Update("status", common.STOPPED).Error; err != nil {
				return fmt.Errorf("mark ingestion tasks stopped for dataset %s: %w", kb.ID, err)
			}
			return ctx.Err()
		}
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(250 * time.Millisecond):
		}
	}
}
