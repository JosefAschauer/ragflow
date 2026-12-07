package dataset

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math/big"
	"net/http"
	"ragflow/internal/permission"
	permissionresponse "ragflow/internal/permission/response"
	"strings"
	"time"
	"unicode/utf8"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	"ragflow/internal/forkprofile"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/forksettings"
	"ragflow/internal/forksettings/validate"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/service"

	"go.uber.org/zap"
	"gorm.io/gorm"
)

// The fork's settings routes on fork-profile datasets (Gate F slice F-e,
// rebase invariant L31): POST /datasets and PUT /datasets/<id> run the fork's
// request models in the validator worker on the raw body, then the Go ports
// of create_dataset / update_dataset (internal/forksettings) in the fork's
// order, with the lab's refusals before any write; the fork config lives in
// fork_dataset_profile and is written through ForkProfileDAO.UpdateConfig.

// ForkSettingsMode reports whether fork mode is on: a create without
// dataset_kind is then a fork create, the dataset list reads the fork keys and
// the fork's model resolver is wired.
func (d *DatasetService) ForkSettingsMode() bool {
	return d != nil && forkmode.Enabled()
}

// ForkDataset reports whether the dataset carries a fork profile
// (forkprofile.Config); off fork mode it reads nothing and answers false.
func (d *DatasetService) ForkDataset(ctx context.Context, datasetID string) (bool, error) {
	_, _, found, err := forkprofile.Config(ctx, dao.DB, datasetID)
	if err != nil {
		return false, fmt.Errorf("fork profile of dataset %s: %w", datasetID, err)
	}
	return found, nil
}

// ErrForkPipeline is the lab's write-time refusal of a pipeline on a
// fork-profile dataset or document (plan v2 F20): the text the run's
// admission answers (forkrun refuseCustomPipeline), before anything is
// stored.
var ErrForkPipeline = errors.New("custom pipelines are refused in fork-profile datasets")

// forkVisionModelID resolves a vision_retrieval_id for the dataset owner's
// tenant the way the lab's run does and returns its tenant_model id (Gate F
// F13). Tests replace it.
var forkVisionModelID = func(ctx context.Context, tenantID, ref string) (string, error) {
	return forkrun.VisionModelResolver{DB: dao.DB}.VisionModelID(ctx, tenantID, ref)
}

// forkModels is the fork's model resolution for the settings routes: the
// query route's store and the sidecar's factory catalog (SetForkModels).
type forkModels struct {
	store   route.Store
	catalog route.Catalog
}

// SetForkModels gives the fork settings routes the fork's model resolver.
func (d *DatasetService) SetForkModels(store route.Store, catalog route.Catalog) {
	d.forkModels = &forkModels{store: store, catalog: catalog}
}

// refusalForkModels answers an embedding change on the fork profile when the
// sidecar's catalog is not loaded (fork_sidecar.python or fork_sidecar.dir
// unset); the fork routes' validator needs the same keys, so in a running API
// only tests reach it.
const refusalForkModels = "the fork's model resolution is not available (fork_sidecar.python and fork_sidecar.dir are required) (lab refusal fork_models)"

// forkEmbeddingAvailability is verify_embedding_availability for the
// requester's tenant (api_utils.py:654-699), answered as the fork routes do:
// 102 with its message.
func (d *DatasetService) forkEmbeddingAvailability(ctx context.Context, tenantID, embdID string) *validate.RouteError {
	if d.forkModels == nil {
		return forkRefusal(common.CodeDataError, refusalForkModels)
	}
	if ok, message := route.EmbeddingAvailability(ctx, d.forkModels.store, d.forkModels.catalog, tenantID, embdID); !ok {
		return forkRefusal(common.CodeDataError, message)
	}
	return nil
}

func forkRefusal(code common.ErrorCode, message string) *validate.RouteError {
	return &validate.RouteError{Status: http.StatusOK, Code: code, Message: message}
}

// validateForkRequest runs the fork's request model and answers the route's
// refusal, or the decoded dump and validated top-level ext values.
func validateForkRequest(ctx context.Context, req validate.Request) (dump, ext map[string]any, refusal *validate.RouteError) {
	validator, err := validate.Validators()
	if err != nil {
		return nil, nil, validate.Failure(err)
	}
	answer, err := validator.Validate(ctx, req)
	if err != nil {
		return nil, nil, validate.Failure(err)
	}
	if refusal := validate.DatasetRouteError(answer); refusal != nil {
		return nil, nil, refusal
	}
	if dump, err = forksettings.DecodeConfig(answer.Dump); err != nil {
		return nil, nil, validate.Failure(err)
	}
	if ext, err = forksettings.DecodeConfig(answer.Ext); err != nil {
		return nil, nil, validate.Failure(err)
	}
	return dump, ext, nil
}

// forkTruthy is Python's truth value of a decoded JSON value (a validator
// dump's json.Number, a store payload's float64 or int64).
func forkTruthy(v any) bool {
	switch x := v.(type) {
	case nil:
		return false
	case bool:
		return x
	case string:
		return x != ""
	case json.Number:
		f, ok := new(big.Float).SetString(string(x))
		return !ok || f.Sign() != 0
	case float64:
		return x != 0
	case int64:
		return x != 0
	case []any:
		return len(x) > 0
	case map[string]any:
		return len(x) > 0
	}
	return true
}

// forkString is a decoded JSON string value ("" for any other value).
func forkString(v any) string {
	s, _ := v.(string)
	return s
}

// verifyForkVisionSelection ports _verify_vision_retrieval_selection
// (dataset_api_service.py:237-283) on a dataset config, in place, with the
// lab's rule for references it cannot run (Gate F F13, recorded deviation):
// a tenant model id without a reference, a UUID or a legacy model name are
// refused by name instead of being resolved and rewritten; a
// model@instance@provider reference must resolve through the lab's resolver
// for the owner tenant, and then the fork's rewrite stores the reference and
// its tenant_model id. The resolver's error text stands for the fork's
// exception text. "" admits the config.
func verifyForkVisionSelection(ctx context.Context, tenantID string, parserConfig map[string]any) (string, error) {
	if !forkTruthy(parserConfig["enable_vision_rag"]) {
		return "", nil
	}
	modelName := ""
	if v := parserConfig["vision_retrieval_id"]; forkTruthy(v) {
		modelName = strings.TrimSpace(fmt.Sprint(v))
		if s, ok := v.(string); ok {
			modelName = strings.TrimSpace(s)
		}
	}
	tenantModelID := parserConfig["tenant_vision_retrieval_id"]
	if modelName == "" && !forkTruthy(tenantModelID) {
		return "Vision RAG requires a vision model.", nil
	}
	if modelName == "" {
		return fmt.Sprintf("Vision retrieval model '%v' is not available: the lab runs only model@instance@provider references, not a tenant model id (Gate F F13)", tenantModelID), nil
	}
	if strings.Count(modelName, "@") < 2 {
		return fmt.Sprintf("Vision retrieval model '%s' is not available: the lab runs only model@instance@provider references, not a model id or legacy name (Gate F F13)", modelName), nil
	}
	id, err := forkVisionModelID(ctx, tenantID, modelName)
	if err != nil {
		return fmt.Sprintf("Vision retrieval model '%s' is not available: %v", modelName, err), nil
	}
	parserConfig["vision_retrieval_id"] = modelName
	parserConfig["tenant_vision_retrieval_id"] = id
	return "", nil
}

// forkDatasetKeys adds the fork-facing keys of a fork-profile dataset's
// response: the profile marker, the fork config, and chunk_method in the
// fork's vocabulary (plan v2.1 G-N2); parser_config stays the upstream column
// (F15).
func forkDatasetKeys(data map[string]interface{}, parserID, profile string, config map[string]any) {
	data["fork_profile"] = profile
	data["fork_parser_config"] = config
	data["chunk_method"] = entity.LegacyParserID(parserID)
}

// datasetCreateChecker is the part of the permission checker a dataset create
// asks.
type datasetCreateChecker interface {
	CheckTenant(ctx context.Context, tenantID string, requirement permission.TenantRequirement) error
	CheckFeature(ctx context.Context, feature permission.Feature, action permission.Action) error
	GrantResourceOwner(ctx context.Context, resource permission.ResourceRef) error
}

// forkCreateChecker returns the fork create's checker on db. Tests replace it:
// the community policy grants nothing and checks no feature beyond the
// identity, so its calls are otherwise unobservable.
var forkCreateChecker = func(db *gorm.DB) datasetCreateChecker { return permission.NewDatabaseChecker(db) }

// CreateForkDataset is POST /datasets on the fork-profile engine: the
// validator's create dump (CreateDatasetReq, defaults filled), then
// create_dataset's order (dataset_api_service.py:310-381): the request block
// (forksettings.CreateDatasetBlock), create_with_name (name dedupe, parser id,
// get_parser_config with the owner tenant's llm_id), the embedding model, the
// vision selection; the knowledgebase row and its fork profile are written in
// one transaction after every refusal. Not ported: ensure_tenant_model_id_for_params
// (legacy tenant_llm ids; recorded in the F-e report). A refusal is a
// *validate.RouteError.
func (d *DatasetService) CreateForkDataset(ctx context.Context, tenantID string, contentType *string, body []byte) (map[string]interface{}, error) {
	req, ext, refusal := validateForkRequest(ctx, validate.Request{Kind: validate.DatasetCreate, ContentType: contentType, Body: body})
	if refusal != nil {
		return nil, refusal
	}
	if message, err := forksettings.CreateDatasetBlock(req, ext); err != nil {
		return nil, validate.Failure(err)
	} else if message != "" {
		return nil, forkRefusal(common.CodeDataError, message)
	}
	if forkTruthy(req["pipeline_id"]) {
		return nil, forkRefusal(common.CodeDataError, ErrForkPipeline.Error())
	}

	// create_with_name (knowledgebase_service.py:456-503).
	name := strings.TrimSpace(forkString(req["name"]))
	if name == "" {
		return nil, forkRefusal(common.CodeDataError, "dataset name can't be empty")
	}
	if len(name) > entity.DatasetNameLimit {
		return nil, forkRefusal(common.CodeDataError, fmt.Sprintf("Dataset name length is %d which is large than %d",
			utf8.RuneCountInString(name), entity.DatasetNameLimit))
	}
	tenant, err := d.tenantDAO.GetByID(ctx, dao.DB, tenantID)
	if err != nil || tenant == nil {
		return nil, forkRefusal(common.CodeDataError, "Tenant not found.")
	}
	// Upstream create's checks, in its order (CreateDataset): tenant
	// membership, then the dataset write feature (register RC-169).
	checker := forkCreateChecker(dao.DB)
	if err := checker.CheckTenant(ctx, tenantID, permission.TenantMember); err != nil {
		code, permissionErr := permissionresponse.Normalize(err)
		return nil, forkRefusal(code, permissionErr.Error())
	}
	if err := checker.CheckFeature(ctx, "dataset", permission.ActionWrite); err != nil {
		code, permissionErr := permissionresponse.Normalize(err)
		return nil, forkRefusal(code, permissionErr.Error())
	}
	defaults, err := dao.TenantDefaultModels(ctx, dao.DB, tenantID)
	if err != nil {
		return nil, err
	}
	forkParserID := forkString(req["parser_id"])
	if forkParserID == "" {
		forkParserID = string(entity.ParserTypeNaive)
	}
	requested, _ := req["parser_config"].(map[string]any)
	forkConfig, err := forksettings.DatasetParserConfig(forkParserID, requested, defaults.LLMID, forksettings.ProductionEnv())
	if err != nil {
		return nil, forkConfigError(err, forkParserID)
	}

	embdID, tenantEmbdID := defaults.EmbdID, ptrStringValue(defaults.TenantEmbdID)
	if requestedEmbd := forkString(req["embd_id"]); requestedEmbd != "" {
		if refusal := d.forkEmbeddingAvailability(ctx, tenantID, requestedEmbd); refusal != nil {
			return nil, refusal
		}
		// The fork stores ensure_tenant_model_id_for_params' id here (the ref, a
		// legacy id or the sentinel 0, tenant_utils.py:32-58); the lab stores the
		// resolved tenant_model id (fset4a_builtin_design.md r2 amendment 1).
		id, err := route.EmbeddingModelID(ctx, d.forkModels.store, tenantID, requestedEmbd)
		if err != nil {
			return nil, forkRefusal(common.CodeDataError, route.EmbeddingModelIDFailure(err))
		}
		embdID, tenantEmbdID = requestedEmbd, id
	}
	if embdID != "" && tenantEmbdID == "" {
		target, err := service.NewModelFactory().ResolveInfo(permission.WithTenantID(ctx, tenantID), entity.ModelTypeEmbedding, embdID)
		if err != nil {
			return nil, forkRefusal(common.CodeDataError, err.Error())
		}
		tenantEmbdID = target.ID
	}

	if message, err := verifyForkVisionSelection(ctx, tenantID, forkConfig); err != nil {
		return nil, err
	} else if message != "" {
		return nil, forkRefusal(common.CodeDataError, message)
	}

	parserID := entity.GoParserID(forkParserID)
	name, err = d.dedupeDatasetName(ctx, name, tenantID)
	if err != nil {
		return nil, err
	}
	upstreamConfig, err := UpstreamParserConfig(ctx, parserID, nil, nil, map[string]interface{}{}, defaults.LLMID)
	if err != nil {
		return nil, err
	}
	status := string(entity.StatusValid)
	kb := &entity.Knowledgebase{
		ID:           common.GenerateToken(),
		Name:         name,
		TenantID:     tenantID,
		CreatedBy:    tenantID,
		UserID:       tenantID,
		ParserID:     parserID,
		ParserConfig: upstreamConfig,
		Permission:   forkString(req["permission"]),
		EmbdID:       embdID,
		TenantEmbdID: stringPtrIfNotEmpty(tenantEmbdID),
		Status:       &status,
	}
	if kb.Permission == "" {
		kb.Permission = string(entity.TenantPermissionMe)
	}
	for column, target := range map[string]**string{"language": &kb.Language, "avatar": &kb.Avatar, "description": &kb.Description} {
		if s, ok := req[column].(string); ok {
			*target = &s
		}
	}
	extColumns, err := forkExtColumns(req)
	if err != nil {
		return nil, validate.Failure(err)
	}
	err = dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		if err := d.kbDAO.Create(ctx, tx, kb); err != nil {
			return err
		}
		if err := forkCreateChecker(tx).GrantResourceOwner(ctx, permission.ResourceRef{Kind: permission.ResourceKindDataset, ID: kb.ID}); err != nil {
			return err
		}
		// An update after the insert: GORM leaves a zero value of a column
		// with a database default out of the INSERT.
		if len(extColumns) > 0 {
			if err := tx.Model(&entity.Knowledgebase{}).Where("id = ?", kb.ID).Updates(extColumns).Error; err != nil {
				return err
			}
		}
		return dao.NewForkProfileDAO().Create(ctx, tx, &entity.ForkDatasetProfile{
			KbID: kb.ID, Profile: entity.ForkProfileV1, ParserConfig: entity.JSONMap(forkConfig),
		})
	})
	if err != nil {
		if dao.IsDuplicateKeyErr(err) {
			return nil, forkRefusal(common.CodeDataError, fmt.Sprintf("dataset name '%s' already exists", name))
		}
		return nil, forkRefusal(common.CodeDataError, "Failed to save dataset")
	}
	created, err := d.kbDAO.GetByID(ctx, dao.DB, kb.ID)
	if err != nil || created == nil {
		return nil, forkRefusal(common.CodeDataError, "Dataset created failed")
	}
	return d.forkDatasetResponse(ctx, created)
}

// forkConfigError answers a get_parser_config failure: the fork's
// ValueError for an unknown method as its route's ValueError handler answers
// it (code 101, str(e)).
func forkConfigError(err error, method string) *validate.RouteError {
	if errors.Is(err, forksettings.ErrUnknownChunkMethod) {
		return forkRefusal(common.CodeArgumentError, "Unknown chunk method '"+method+"'.")
	}
	return validate.Failure(err)
}

// forkExtColumns are the knowledgebase columns an accepted top-level `ext`
// envelope sets (forksettings.DatasetExtFields, inv-176): the request's
// similarity_threshold and vector_similarity_weight, which no request field
// carries.
func forkExtColumns(req map[string]any) (map[string]any, error) {
	columns := map[string]any{}
	for _, column := range []string{"similarity_threshold", "vector_similarity_weight"} {
		value, present := req[column]
		if !present {
			continue
		}
		number, ok := value.(json.Number)
		if !ok {
			return nil, fmt.Errorf("%s: unexpected %T from the ext envelope", column, value)
		}
		f, err := number.Float64()
		if err != nil {
			return nil, fmt.Errorf("%s: %w", column, err)
		}
		columns[column] = f
	}
	return columns, nil
}

// forkDatasetResponse is a fork-profile dataset's create/update answer:
// datasetToMap plus the fork keys.
func (d *DatasetService) forkDatasetResponse(ctx context.Context, kb *entity.Knowledgebase) (map[string]interface{}, error) {
	data := datasetToMap(ctx, kb)
	profile, config, fork, err := dao.NewForkProfileDAO().ProfileConfig(ctx, dao.DB, kb.ID)
	if err != nil {
		return nil, forkRefusal(common.CodeServerError, "database operation failed")
	}
	if fork {
		forkDatasetKeys(data, kb.ParserID, profile, config)
	}
	return data, nil
}

// errForkSettingsPage is the interim refusal of the lab's Go settings page on
// fork datasets (plan v2.1 "Interim settings page", F15): it sends
// component-scoped parser_config keys, which a fork dataset never reads.
const errForkSettingsPage = "fork dataset settings use the fork's parser_config: component-scoped keys (containing ':') are not stored on fork-profile datasets until the frontend gate serves the fork's settings page"

// componentScopedSettings reports whether a PUT body's parser_config holds a
// component-scoped key (one containing ':'). A body that is not a JSON object
// is left to the validator.
func componentScopedSettings(body []byte) bool {
	var top map[string]json.RawMessage
	if json.Unmarshal(body, &top) != nil {
		return false
	}
	var parserConfig map[string]json.RawMessage
	if json.Unmarshal(top["parser_config"], &parserConfig) != nil {
		return false
	}
	for key := range parserConfig {
		if strings.Contains(key, ":") {
			return true
		}
	}
	return false
}

// UpdateForkDataset is PUT /datasets/<id> on the fork-profile engine: the
// interim settings-page refusal, the validator's partial dump
// (UpdateDatasetReq, path id injected), then update_dataset's order
// (dataset_api_service.py:564-813) with every refusal before any write (lab
// F-SET-9): ext and auto_metadata_config, the pipeline refusal (F20), the
// parent_child flattening and merge, the fork's vision guard, the
// chunk-method block, the vision selection (F13), the lab's run-parity
// vision refusal; then the knowledgebase row (locked first), the fork config
// (UpdateConfig) and the columns in one transaction (rebase invariant L18
// lock order). A change of a VISION_PARSER_CONFIG_KEYS key takes the vision
// write-time rules (Gate F F-f, updateForkDatasetVision): the first pass
// answers every refusal and rolls back, the tenant index lock is
// try-acquired, the vision change is planned under it, and a second pass
// re-plans on the locked rows and commits the config with the vision record,
// a vision generation bump when the plan decided one, the new settings
// generation and the propagation to unparsed documents. A committed save
// submits the vision quantization converge (RC-357); the answer joins it
// once, here, outside every lock (P-RC267 U8 R2).
func (d *DatasetService) UpdateForkDataset(ctx context.Context, datasetID, tenantID string, contentType *string, body []byte) (map[string]interface{}, error) {
	save := &forkSave{}
	data, err := d.updateForkDataset(ctx, datasetID, tenantID, contentType, body, save)
	return save.answer(data, err)
}

// forkSave records an update's committed pass: the converge it submitted
// (nil without a vision store) and the parser_config it committed. A pass
// that rolls back leaves it empty.
type forkSave struct {
	converge *forkVisionConvergeHandle
	config   map[string]any
}

// answer waits for the save's converge until forkVisionConvergeDeadline
// after the submit, reads "finished" once, and applies prod's
// _converge_response_text and _post_commit_result to the route's result: a
// converge that did not end CONVERGED (or has not finished) turns a success
// into a refusal (code 102) with its text and follows a failure's own
// message, whose code is kept. No converge leaves the result as it is.
func (s *forkSave) answer(data map[string]interface{}, err error) (map[string]interface{}, error) {
	var outcome *forksettings.ConvergeOutcome
	if s.converge != nil {
		outcome = s.converge.wait(forkVisionConvergeDeadline)
	}
	text := forksettings.ConvergeResponseText(s.converge != nil, outcome, s.config, forkVisionConvergeDeadline)
	var failure *validate.RouteError
	message := ""
	if err != nil {
		if !errors.As(err, &failure) {
			// Not a route answer: no post-commit exit returns one.
			return data, err
		}
		message = failure.Message
	}
	ok, message := forksettings.PostCommitMessage(err == nil, message, text)
	switch {
	case ok:
		return data, nil
	case failure == nil:
		return nil, forkRefusal(common.CodeDataError, message)
	default:
		kept := *failure
		kept.Message = message
		return nil, &kept
	}
}

func (d *DatasetService) updateForkDataset(ctx context.Context, datasetID, tenantID string, contentType *string, body []byte,
	save *forkSave) (map[string]interface{}, error) {
	if componentScopedSettings(body) {
		return nil, forkRefusal(common.CodeDataError, errForkSettingsPage)
	}
	req, ext, refusal := validateForkRequest(ctx, validate.Request{Kind: validate.DatasetUpdate, ContentType: contentType,
		Body: body, DatasetID: datasetID})
	if refusal != nil {
		return nil, refusal
	}
	if len(req) == 0 && len(ext) == 0 {
		return nil, forkRefusal(common.CodeDataError, "no properties were modified")
	}
	// The embedding guard (F-SET-4 v2 §5): a pass that changes the embedding
	// model of a dataset with chunks stops at the guard; the check runs once
	// per pending pair, outside any transaction and outside the tenant index
	// lock, and the update re-runs with its verdict.
	var verdict *forkEmbeddingVerdict
	for checks := 0; ; checks++ {
		data, err := d.updateForkDatasetPass(ctx, datasetID, tenantID, req, ext, nil, verdict, save)
		var pending *forkVisionPending
		if errors.As(err, &pending) {
			data, err = d.updateForkDatasetVision(ctx, datasetID, tenantID, req, ext, pending, verdict, save)
		}
		var embedding *forkEmbeddingPending
		if !errors.As(err, &embedding) {
			return data, err
		}
		if checks == forkEmbeddingChecks {
			// The rows changed after each check: the verdict is keyed, Go
			// computes none itself (review r1 F15).
			return nil, forkRefusal(common.CodeDataError, route.MessageDatabaseFailed)
		}
		if r := d.forkEmbeddingGuard(ctx, datasetID, tenantID, embedding); r != nil {
			return nil, r
		}
		verdict = &forkEmbeddingVerdict{embdID: embedding.embdID, tenantEmbdID: embedding.tenantEmbdID}
	}
}

// forkEmbeddingChecks bounds the embedding checks of one update.
const forkEmbeddingChecks = 2

// updateForkDatasetPass runs the update in one transaction. Without held it
// is the update of a dataset whose vision settings do not change; when the
// request changes one it rolls back after every refusal has answered and
// returns *forkVisionPending. With held (the tenant index lock, the vision
// plan decided) the vision change is re-planned on the locked config and
// must equal the one the plan was decided for. An embedding change of a
// dataset with chunks rolls back with *forkEmbeddingPending unless verdict
// passed the check for the same pair. A pass that commits submits the
// converge and records it, with the committed parser_config, in save.
func (d *DatasetService) updateForkDatasetPass(ctx context.Context, datasetID, tenantID string, req, ext map[string]any,
	held *forkVisionHeld, verdict *forkEmbeddingVerdict, save *forkSave) (map[string]interface{}, error) {
	var updated *entity.Knowledgebase
	var committed map[string]any
	var linked []*dao.ConnectorDatasetListItem
	var scheduledTaskIDs []string
	var pagerank *datasetPagerankUpdate
	// pagerankOld is the locked row's PageRank, written back when the store
	// call fails.
	var pagerankOld int64
	var routeErr *validate.RouteError
	var pending *forkVisionPending
	refuse := func(r *validate.RouteError) error {
		routeErr = r
		return r
	}
	err := dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		kb, code, err := d.lockAccessibleDatasetForUpdate(ctx, tx, datasetID)
		if err != nil {
			if code == common.CodeServerError {
				return refuse(forkRefusal(common.CodeDataError, "Database operation failed"))
			}
			return refuse(forkRefusal(common.CodeDataError, fmt.Sprintf("User '%s' lacks permission for dataset '%s'", tenantID, datasetID)))
		}
		work := forksettings.CopyConfig(req)
		if message, err := forksettings.ApplyDatasetExt(work, ext); err != nil {
			return refuse(validate.Failure(err))
		} else if message != "" {
			return refuse(forkRefusal(common.CodeDataError, message))
		}
		delete(work, "parse_type")
		connectors, connectorsProvided := work["connectors"]
		delete(work, "connectors")
		if forkTruthy(work["pipeline_id"]) {
			return refuse(forkRefusal(common.CodeDataError, ErrForkPipeline.Error()))
		}
		configErr := dao.NewForkProfileDAO().UpdateConfig(ctx, tx, kb.ID, func(tx *gorm.DB, stored map[string]any) (map[string]any, error) {
			if r := planForkDatasetConfig(ctx, work, stored, kb); r != nil {
				return nil, refuse(r)
			}
			next := stored
			if config, ok := work["parser_config"].(map[string]any); ok {
				next = config
			}
			change, r := decideForkVision(stored, next)
			if r != nil {
				return nil, refuse(r)
			}
			switch {
			case change == nil:
			case held == nil:
				pending = &forkVisionPending{kbID: kb.ID, tenantID: kb.TenantID, change: change}
			default:
				if r := held.applyInTx(ctx, tx, kb, stored, next, change); r != nil {
					return nil, refuse(r)
				}
			}
			// A visual_graph_* change marks the dataset's visual graph due in
			// this transaction (VG design §1 writer (c)), after the
			// knowledgebase and profile rows and the vision change's document
			// configs (the lock order of rebase invariant L18 ends on the task
			// rows); it takes no tenant settings lock.
			if len(forksettings.VisualGraphKeysChanged(stored, next)) > 0 {
				if err := dao.MarkVisualGraphDue(ctx, tx, []string{kb.ID}); err != nil {
					return nil, err
				}
			}
			committed = next
			return next, nil
		})
		if configErr != nil {
			if routeErr != nil {
				return routeErr
			}
			return refuse(forkRefusal(common.CodeServerError, "fork settings: "+configErr.Error()))
		}

		updates := map[string]interface{}{}
		if name, ok := work["name"].(string); ok {
			if strings.ToLower(name) != strings.ToLower(kb.Name) {
				var existing int64
				if err := tx.Model(&entity.Knowledgebase{}).Where("LOWER(name) = LOWER(?) AND tenant_id = ? AND status = ?", name, kb.TenantID,
					string(entity.StatusValid)).Count(&existing).Error; err != nil {
					return refuse(forkRefusal(common.CodeDataError, "Database operation failed"))
				}
				if existing > 0 {
					return refuse(forkRefusal(common.CodeDataError, fmt.Sprintf("Dataset name '%s' already exists", name)))
				}
			}
			// The dataset folder takes the new name in this transaction,
			// after the knowledgebase row, as upstream's rename does
			// (UpdateDataset); ensureKBFolder finds the folder by name.
			if name != kb.Name {
				code, renameErr := renameDatasetFolder(ctx, tx, kb, name)
				switch {
				case renameErr == nil:
				case dao.IsLockConflict(renameErr):
					return refuse(forkRefusal(common.CodeConflict, datasetChangedMessage))
				case code == common.CodeServerError:
					common.Warn("dataset folder rename failed", zap.String("dataset_id", kb.ID), zap.Error(renameErr))
					return refuse(forkRefusal(common.CodeDataError, "Database operation failed"))
				default:
					return refuse(forkRefusal(code, renameErr.Error()))
				}
			}
			updates["name"] = name
		}
		// UpdateDatasetReq declares these `str | None` and dumps with
		// exclude_unset, so an explicit null reaches update_by_id and clears
		// the column (key presence decides, as in the fork).
		for _, column := range []string{"avatar", "description", "language"} {
			value, present := work[column]
			if !present {
				continue
			}
			switch v := value.(type) {
			case nil:
				updates[column] = nil
			case string:
				updates[column] = v
			default:
				return refuse(validate.Failure(fmt.Errorf("%s: unexpected %T from the validator", column, value)))
			}
		}
		extColumns, err := forkExtColumns(work)
		if err != nil {
			return refuse(validate.Failure(err))
		}
		for column, value := range extColumns {
			updates[column] = value
		}
		if permission, ok := work["permission"].(string); ok {
			// The lab keeps upstream Go's owner rule (the fork lets any member
			// with access change it; recorded in the F-e report).
			if permission != kb.Permission && kb.TenantID != tenantID {
				return refuse(forkRefusal(common.CodeDataError, "only dataset owner can change permission"))
			}
			updates["permission"] = permission
		}
		// A falsy pipeline_id clears the pipeline, and a method switch on a
		// pipeline dataset clears it too (dataset_api_service.py:733-735).
		if _, ok := work["pipeline_id"]; ok {
			updates["pipeline_id"] = nil
		}
		if forkParserID := forkString(work["parser_id"]); forkParserID != "" {
			updates["parser_id"] = entity.GoParserID(forkParserID)
			if kb.PipelineID != nil && *kb.PipelineID != "" {
				updates["pipeline_id"] = nil
			}
		}
		if embd, ok := work["embd_id"]; ok {
			// Go's embedding resolution, as the upstream update path does it.
			embdID, tenantEmbdID := forkString(embd), ptrStringValue(kb.TenantEmbdID)
			if embdID == "" {
				embdID = kb.EmbdID
			} else {
				tenantEmbdID = ""
			}
			if r := d.forkEmbeddingAvailability(ctx, tenantID, embdID); r != nil {
				return refuse(r)
			}
			if embdID != "" && tenantEmbdID == "" {
				// update_dataset (dataset_api_service.py:806-810): get_by_id, else
				// resolve_model_id, whose LookupError reaches the route's except.
				id, err := route.EmbeddingModelID(ctx, d.forkModels.store, tenantID, embdID)
				if err != nil {
					return refuse(forkRefusal(common.CodeDataError, route.EmbeddingModelIDFailure(err)))
				}
				tenantEmbdID = id
			}
			// update_dataset's guard (dataset_api_service.py:816-822): a model
			// change on a dataset with chunks needs a passing check_embedding.
			modelChanged := embdID != kb.EmbdID && tenantEmbdID != pyStrPtr(kb.TenantEmbdID)
			if modelChanged && kb.ChunkNum > 0 && (verdict == nil || *verdict != forkEmbeddingVerdict{embdID: embdID, tenantEmbdID: tenantEmbdID}) {
				return &forkEmbeddingPending{embdID: embdID, tenantEmbdID: tenantEmbdID, chunkNum: kb.ChunkNum}
			}
			updates["embd_id"] = embdID
			updates["tenant_embd_id"] = stringPtrIfNotEmpty(tenantEmbdID)
		}
		if value, ok := work["pagerank"].(json.Number); ok {
			n, err := value.Int64()
			if err != nil {
				return refuse(validate.Failure(err))
			}
			if n != kb.Pagerank {
				if d.docEngine == nil || !d.docEngine.SupportsPageRank() {
					return refuse(forkRefusal(common.CodeDataError, "'pagerank' can only be set when doc_engine is elasticsearch"))
				}
				pagerank = &datasetPagerankUpdate{value: n, index: fmt.Sprintf("ragflow_%s", kb.TenantID), datasetID: kb.ID}
				pagerankOld = kb.Pagerank
				updates["pagerank"] = n
			}
		}
		if len(updates) > 0 {
			if err := tx.Model(&entity.Knowledgebase{}).Where("id = ?", kb.ID).Updates(updates).Error; err != nil {
				if dao.IsDuplicateKeyErr(err) {
					return refuse(forkRefusal(common.CodeDataError, fmt.Sprintf("Dataset name '%v' already exists", updates["name"])))
				}
				return refuse(forkRefusal(common.CodeDataError, "Update dataset error.(Database error)"))
			}
		}
		if connectorsProvided {
			links, r := forkConnectorLinks(connectors)
			if r != nil {
				return refuse(r)
			}
			if scheduledTaskIDs, err = d.connectorDAO.LinkDatasetConnectorsTx(ctx, tx, kb.ID, kb.TenantID, links); err != nil {
				if dao.IsConnectorNotAccessibleErr(err) {
					return refuse(forkRefusal(common.CodeDataError, err.Error()))
				}
				return refuse(forkRefusal(common.CodeDataError, "Database operation failed"))
			}
		}
		if pending != nil {
			// Every refusal has answered; nothing of this pass is kept.
			return pending
		}
		updated = &entity.Knowledgebase{}
		if err := tx.Where("id = ?", kb.ID).First(updated).Error; err != nil {
			return refuse(forkRefusal(common.CodeDataError, "Dataset updated failed"))
		}
		if linked, err = d.connectorDAO.ListByDatasetIDTx(ctx, tx, kb.ID); err != nil {
			return refuse(forkRefusal(common.CodeDataError, "Database operation failed"))
		}
		return nil
	})
	if err != nil {
		if routeErr != nil {
			return nil, routeErr
		}
		if signal := (*forkVisionPending)(nil); errors.As(err, &signal) {
			return nil, signal
		}
		if signal := (*forkEmbeddingPending)(nil); errors.As(err, &signal) {
			return nil, signal
		}
		return nil, forkRefusal(common.CodeDataError, "Database operation failed")
	}
	// The one commit point (P-RC267 U8 R2, R3): every committed save submits
	// the converge when the engine has a vision store, with nothing between
	// the commit and the submit that could skip it.
	save.config = committed
	if store := forkVisionStoreOf(d.docEngine); store != nil {
		save.converge = submitForkVisionConverge(ctx, store, updated.ID)
	}
	publishDatasetSyncerTasks(scheduledTaskIDs)
	if pagerank != nil {
		// The fork's strict PageRank step (RC-377, P-RC267 U8 R9): every
		// store error fails, a missing text index included.
		if err := d.writeDatasetPagerankChunks(ctx, *pagerank); err != nil {
			return nil, forkPagerankNotApplied(ctx, *pagerank, pagerankOld, err)
		}
	}
	data, err := d.forkDatasetResponse(ctx, updated)
	if err != nil {
		// After the commit (P-RC267 U8 A9): prod's handler answer for a
		// raising tail, which the join follows with the converge's text.
		return nil, forkRefusal(common.CodeDataError, route.MessageDatabaseFailed)
	}
	data["connectors"] = datasetConnectorsOrEmpty(linked)
	return data, nil
}

// forkPagerankWriteBackTimeout bounds the PageRank write-back, which runs
// detached from the request (P-RC267 U8 §6 "Post-commit time"). Tests shorten
// it.
var forkPagerankWriteBackTimeout = 5 * time.Second

// forkPagerankNotApplied answers a failed PageRank store call after the
// commit: the locked row's old value goes back where the row still holds
// the saved value (P-RC267 U8 A8: a compare-and-set, so a save that
// committed another value since keeps it), so the same request sent again
// reaches the chunks. A write-back that finds another value is logged and
// answered like a done one; a write-back that fails answers "Database
// operation failed" and leaves the saved value with the chunks unchanged.
func forkPagerankNotApplied(ctx context.Context, update datasetPagerankUpdate, old int64, storeErr error) *validate.RouteError {
	backCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), forkPagerankWriteBackTimeout)
	defer cancel()
	result := writeBackForkPagerank(dao.DB.WithContext(backCtx), update, old)
	if result.Error != nil {
		common.Error("RC-377: writing the dataset's PageRank back failed; the row keeps the value the chunks did not get", result.Error,
			zap.String("dataset", update.datasetID), zap.Int64("pagerank", update.value), zap.Int64("old", old))
		return forkRefusal(common.CodeDataError, route.MessageDatabaseFailed)
	}
	if result.RowsAffected == 0 {
		common.Warn("RC-377: the dataset's PageRank changed before the write-back; the newer value stays",
			zap.String("dataset", update.datasetID), zap.Int64("pagerank", update.value), zap.Int64("old", old))
	}
	return forkRefusal(common.CodeDataError, forksettings.PageRankNotAppliedText(update.value, storeErr.Error()))
}

// writeBackForkPagerank is the write-back statement: UPDATE knowledgebase SET
// pagerank = old WHERE id = ? AND pagerank = the saved value, every value
// bound.
func writeBackForkPagerank(db *gorm.DB, update datasetPagerankUpdate, old int64) *gorm.DB {
	return db.Model(&entity.Knowledgebase{}).Where("id = ? AND pagerank = ?", update.datasetID, update.value).UpdateColumn("pagerank", old)
}

// planForkDatasetConfig runs update_dataset's config blocks on work (the
// validated request after ext) against the stored fork config, in place, and
// answers the first refusal: the parent_child flattening and merge, the
// fork's vision guard (its own messages), the chunk-method block (the echoed
// fork id of the stored Go id is no change, G-N2), then the vision selection
// on the resulting config (F13, the owner tenant's models).
func planForkDatasetConfig(ctx context.Context, work, stored map[string]any, kb *entity.Knowledgebase) *validate.RouteError {
	if err := forksettings.DatasetParserConfigBlock(work, stored); err != nil {
		return validate.Failure(err)
	}
	refusal, err := forksettings.PlanVisionGuard(work, stored, kb.ChunkNum)
	if err != nil {
		return validate.Failure(err)
	}
	if refusal != "" {
		return forkRefusal(common.CodeDataError, refusal)
	}
	storedParserID := entity.LegacyParserID(kb.ParserID)
	if err := forksettings.DatasetChunkMethodBlock(work, storedParserID, stored, forksettings.ProductionEnv()); err != nil {
		return forkConfigError(err, forkString(work["parser_id"]))
	}
	next, ok := work["parser_config"].(map[string]any)
	if !ok {
		return nil
	}
	message, err := verifyForkVisionSelection(ctx, kb.TenantID, next)
	if err != nil {
		return validate.Failure(err)
	}
	if message != "" {
		return forkRefusal(common.CodeDataError, message)
	}
	return nil
}

// forkConnectorLinks reads the validated connectors list (a list of objects,
// UpdateDatasetReq) into the links Connector2KbService.link_connectors takes.
func forkConnectorLinks(raw any) ([]dao.DatasetConnectorLink, *validate.RouteError) {
	list, _ := raw.([]any)
	links := make([]dao.DatasetConnectorLink, 0, len(list))
	for _, item := range list {
		conn, _ := item.(map[string]any)
		id := strings.TrimSpace(forkString(conn["id"]))
		if id == "" {
			return nil, forkRefusal(common.CodeDataError, "connector id is required")
		}
		links = append(links, dao.DatasetConnectorLink{ID: id, AutoParse: forkString(conn["auto_parse"])})
	}
	return links, nil
}

// errForkMetadataConfig refuses the metadata configuration routes on
// fork-profile datasets (plan v2.2 Responses, v2.3 V22-2): they write the
// upstream parser_config columns, which a fork run never reads; the metadata
// gate serves them.
var errForkMetadataConfig = errors.New("fork-profile datasets keep their metadata configuration in the fork's parser_config; this route is served from the metadata gate (lab refusal fork_metadata_config)")

// refuseForkMetadataConfig answers errForkMetadataConfig for a fork-profile
// dataset, nil for any other.
func refuseForkMetadataConfig(ctx context.Context, datasetID string) (common.ErrorCode, error) {
	_, _, fork, err := forkprofile.Config(ctx, dao.DB, datasetID)
	if err != nil {
		return common.CodeServerError, errors.New("database operation failed")
	}
	if fork {
		return common.CodeDataError, errForkMetadataConfig
	}
	return common.CodeSuccess, nil
}
