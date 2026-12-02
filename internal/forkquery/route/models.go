package route

import (
	"context"
	"errors"
	"math/big"
	"strings"
	"unicode/utf8"

	"ragflow/internal/entity"
	"ragflow/internal/pyvalue"
	"ragflow/internal/visioncanonical"
)

// The fork's LLMType values the route resolves; their tenant_model.model_type
// bits are entity.ModelTypeFromString's.
const (
	typeChat            = "chat"
	typeEmbedding       = "embedding"
	typeRerank          = "rerank"
	typeVisionRetrieval = "vision_retrieval"
)

// Model status values (ActiveStatusEnum).
const (
	statusActive      = "active"
	statusInactive    = "inactive"
	statusUnsupported = "unsupported"
)

// defaultMaxTokens is get_model_config_by_id's fallback.
const defaultMaxTokens = 8192

// Catalog is the fork's factory catalog (settings.FACTORY_LLM_INFOS, the
// vendored conf/llm_factories.json): forkrun.FactoryCatalog.
type Catalog interface {
	// MaxTokens is _resolve_factory_max_tokens: the listed max_tokens of the
	// factory's model, else 8192.
	MaxTokens(factory, model string) int
	// HasFactory reports a factory name of the catalog
	// (split_model_name_and_factory's model_providers).
	HasFactory(name string) bool
}

// ModelConfig is a credential-free text model config in index mode's
// model_config shape (QUERY.md "models"): never api_key, api_key_payload or id.
type ModelConfig struct {
	LLMFactory       string  `json:"llm_factory"`
	LLMName          string  `json:"llm_name"`
	ModelType        string  `json:"model_type"`
	APIBase          string  `json:"api_base"`
	MaxTokens        int64   `json:"max_tokens"`
	Profile          *string `json:"profile"`
	RuntimeModelName string  `json:"runtime_model_name"`
}

// resolved is a model the fork's resolvers would construct.
type resolved struct {
	cfg ModelConfig
	// keyed: the stored credential is not empty (a provider-instance api_key or
	// an api_key_payload).
	keyed bool
	// rawKey is the instance's stored api_key column (the embedding check
	// compares its decoded value with the worker's key).
	rawKey string
}

// resolver reproduces the fork's model resolution (tenant_model_service.py) on
// Go's reads. It returns a *pyExc where the fork raises a LookupError (with the
// fork's text), RefuseModelExtra where the fork raises decoding or reading a
// stored extra, RefuseLegacyModel or RefuseModelConfig where the lab cannot
// serve a config the fork would construct, and any other error for a failed
// read.
type resolver struct {
	ctx     context.Context
	store   Store
	catalog Catalog
}

// storedKey reports whether a provider instance stores a credential, as
// _decode_api_key_config reads its api_key column: a text json.loads rejects
// (it catches every error) or a non-object is the key itself,
// {"api_key": k, "is_tools": t} carries k, any other object is an
// api_key_payload. Only key names and truthiness are read, so a lone
// surrogate is kept. A column that is not UTF-8 (the fork's driver raises
// reading the row) and nesting the lab cannot decode are RefuseModelConfig.
func storedKey(raw string) (bool, error) {
	if raw == "" {
		return false, nil
	}
	if !utf8.ValidString(raw) {
		return false, refusedDecode()
	}
	parsed, err := pyvalue.JSONLoads(raw, maxJSONDepth, pyvalue.SurrogatePass)
	if errors.Is(err, pyvalue.ErrJSONDepth) {
		return false, refusedDecode()
	}
	obj, ok := parsed.(*pyvalue.Dict)
	if err != nil || !ok {
		return true, nil
	}
	for _, key := range obj.Keys() {
		if key != "api_key" && key != "is_tools" {
			return true, nil
		}
	}
	key, _ := obj.Get("api_key")
	return pyvalue.Truthy(key), nil
}

// loadsError classifies a loadsColumn failure at a site where the fork lets
// json.loads raise: RefuseModelExtra where CPython raises too (invalid JSON,
// an integer past 4300 digits), RefuseModelConfig where CPython decodes what
// the lab cannot represent (a lone surrogate, nesting past maxJSONDepth) and
// for a column that is not UTF-8, which the fork fails to read at all (not
// the decode error the vision lookup swallows).
func loadsError(err error) error {
	if errors.Is(err, pyvalue.ErrLoneSurrogate) || errors.Is(err, pyvalue.ErrJSONDepth) || errors.Is(err, errColumnUTF8) {
		return refusedDecode()
	}
	return refused(RefuseModelExtra)
}

// extraObject is json.loads(extra) where the fork uses the result as a dict:
// an error where the fork raises (loadsError, or a non-dict that the following
// .get calls fail on).
func extraObject(raw string) (*pyvalue.Dict, error) {
	if raw == "" {
		return pyvalue.NewDict(), nil
	}
	parsed, err := loadsColumn(raw)
	if err != nil {
		return nil, loadsError(err)
	}
	obj, ok := parsed.(*pyvalue.Dict)
	if !ok {
		return nil, refused(RefuseModelExtra)
	}
	return obj, nil
}

// getOr is d.get(key, fallback).
func getOr(o *pyvalue.Dict, key string, fallback any) any {
	if value, ok := o.Get(key); ok {
		return value
	}
	return fallback
}

// buildConfig assembles the config dict both resolvers build. maxTokens is the
// fork's `model_extra.get("max_tokens") or <fallback>`; only an integer the
// worker can take is served.
func buildConfig(provider string, model *entity.TenantModel, modelType string, instanceExtra, modelExtra *pyvalue.Dict,
	fallbackMax func() int) (ModelConfig, error) {
	apiBase, ok := getOr(instanceExtra, "base_url", "").(string)
	if !ok {
		return ModelConfig{}, refused(RefuseModelConfig)
	}
	if _, _, ok := visioncanonical.ModelEndpoint(apiBase, "http"); !ok {
		// The worker reaches only http endpoints (QUERY.md), as it parses them.
		return ModelConfig{}, refused(RefuseModelConfig)
	}
	maxTokens := int64(fallbackMax())
	if raw, _ := modelExtra.Get("max_tokens"); pyvalue.Truthy(raw) {
		n, isInt := raw.(*big.Int)
		if !isInt || !n.IsInt64() || n.Sign() < 0 {
			return ModelConfig{}, refused(RefuseModelConfig)
		}
		maxTokens = n.Int64()
	}
	runtime := model.ModelName
	for _, source := range []*pyvalue.Dict{modelExtra, instanceExtra} {
		if value, _ := source.Get("runtime_model_name"); pyvalue.Truthy(value) {
			text, isText := value.(string)
			if !isText {
				return ModelConfig{}, refused(RefuseModelConfig)
			}
			runtime = text
			break
		}
	}
	var profile *string
	switch value := getOr(modelExtra, "profile", getOr(instanceExtra, "profile", nil)).(type) {
	case nil:
	case string:
		profile = &value
	default:
		return ModelConfig{}, refused(RefuseModelConfig)
	}
	return ModelConfig{LLMFactory: provider, LLMName: model.ModelName, ModelType: modelType, APIBase: apiBase,
		MaxTokens: maxTokens, Profile: profile, RuntimeModelName: runtime}, nil
}

// byID is get_model_config_by_id (tenant_model_service.py:611-675).
func (r *resolver) byID(tenantID, modelType, modelID string) (*resolved, error) {
	model, err := r.store.TenantModel(r.ctx, modelID)
	if err != nil {
		return nil, err
	}
	if model == nil {
		return nil, r.legacyByID(tenantID, modelType, modelID)
	}
	if model.Status == statusInactive {
		return nil, lookupError("TenantModel id=" + modelID + " is disabled.")
	}
	if model.Status == statusUnsupported || model.ModelType&int(entity.ModelTypeFromString(modelType)) == 0 {
		return nil, lookupError("TenantModel id=" + modelID + " cannot be used as " + modelType + " model.")
	}
	provider, err := r.store.Provider(r.ctx, model.ProviderID)
	if err != nil {
		return nil, err
	}
	if provider == nil {
		return nil, lookupError("Provider id=" + model.ProviderID + " not found for model id=" + modelID + ".")
	}
	if tenantID != provider.TenantID {
		joined, err := r.store.JoinedTenant(r.ctx, tenantID, provider.TenantID)
		if err != nil {
			return nil, err
		}
		if !joined {
			return nil, lookupError("Tenant " + tenantID + " has no access to provider owned by tenant " + provider.TenantID + ".")
		}
	}
	instance, err := r.store.Instance(r.ctx, model.InstanceID)
	if err != nil {
		return nil, err
	}
	if instance == nil {
		return nil, lookupError("Instance id=" + model.InstanceID + " not found for model id=" + modelID + ".")
	}
	keyed, err := storedKey(instance.APIKey)
	if err != nil {
		return nil, err
	}
	instanceExtra, err := extraObject(instance.Extra)
	if err != nil {
		return nil, err
	}
	modelExtra, err := extraObject(model.Extra)
	if err != nil {
		return nil, err
	}
	cfg, err := buildConfig(provider.ProviderName, model, modelType, instanceExtra, modelExtra,
		func() int { return defaultMaxTokens })
	if err != nil {
		return nil, err
	}
	return &resolved{cfg: cfg, keyed: keyed, rawKey: instance.APIKey}, nil
}

// legacyByID is _get_legacy_model_config_by_id with the type check of
// get_model_config_by_id: the fork's errors as they are; a row the fork would
// use is refused (the lab serves provider-instance models only, plan v2.2).
// The id goes to the database as the string the fork passes, so MySQL compares
// it with the integer key as it does for the fork.
func (r *resolver) legacyByID(tenantID, modelType, modelID string) error {
	row, err := r.store.LegacyModel(r.ctx, modelID)
	if err != nil {
		return err
	}
	if row == nil {
		return lookupError("Tenant Model with id " + modelID + " not found")
	}
	if row.TenantID != tenantID {
		return lookupError("Tenant Model with id " + modelID + " not authorized")
	}
	// llm_type is `None or model_type`: a NULL column prints None, "" stays "".
	legacyType := "None"
	if row.ModelType != nil {
		legacyType = *row.ModelType
	}
	if legacyType != modelType {
		return lookupError("Legacy TenantLLM id=" + modelID + " has type " + legacyType + ", expected " + modelType + ".")
	}
	return refused(RefuseLegacyModel)
}

// splitModelName is split_model_name: right-anchored model@instance@provider.
func splitModelName(name string) (model, instance, provider string) {
	parts := strings.Split(name, "@")
	switch n := len(parts); {
	case n >= 3:
		return strings.Join(parts[:n-2], "@"), parts[n-2], parts[n-1]
	case n == 2:
		return parts[0], "default", parts[1]
	}
	return name, "", ""
}

// instanceForModel is _resolve_instance_for_model (tenant_model_service.py:495-515):
// the named instance, else for "default" the provider's only active instance.
func (r *resolver) instanceForModel(provider *entity.TenantModelProvider, instanceName, ref string) (*entity.TenantModelInstance, error) {
	instance, err := r.store.InstanceByProviderAndName(r.ctx, provider.ID, instanceName)
	if err != nil || instance != nil {
		return instance, err
	}
	if instanceName != "default" {
		return nil, lookupError("Instance " + instanceName + " not found for model " + ref + ".")
	}
	all, err := r.store.InstancesOfProvider(r.ctx, provider.ID)
	if err != nil {
		return nil, err
	}
	var active []*entity.TenantModelInstance
	for _, candidate := range all {
		if candidate.Status == statusActive {
			active = append(active, candidate)
		}
	}
	if len(active) != 1 {
		return nil, lookupError("Instance " + instanceName + " not found for model " + ref + ".")
	}
	return active[0], nil
}

// providerInstance is get_model_config_from_provider_instance
// (tenant_model_service.py:525-608), without the TEI builtin-embedding branch
// (COMPOSE_PROFILES carries no tei- profile in the lab).
func (r *resolver) providerInstance(tenantID, modelType, ref string) (*resolved, error) {
	pure, instanceName, providerName := splitModelName(ref)
	provider, err := r.store.ProviderByTenantAndName(r.ctx, tenantID, providerName)
	if err != nil {
		return nil, err
	}
	if provider == nil {
		return nil, lookupError("Provider " + providerName + " not found for model " + ref + ".")
	}
	instance, err := r.instanceForModel(provider, instanceName, ref)
	if err != nil {
		return nil, err
	}
	// The instance row is read here; an api_key column that is not UTF-8
	// fails that read in the fork.
	keyed, err := storedKey(instance.APIKey)
	if err != nil {
		return nil, err
	}
	model, err := r.store.ModelByProviderInstanceTypeName(r.ctx, provider.ID, instance.ID, int(entity.ModelTypeFromString(modelType)), pure)
	if err != nil {
		return nil, err
	}
	// json.loads(instance.extra) raises before the model checks; a decoded
	// non-object fails only at its first .get, once a model was found.
	var instanceExtra any = pyvalue.NewDict()
	if instance.Extra != "" {
		if instanceExtra, err = loadsColumn(instance.Extra); err != nil {
			return nil, loadsError(err)
		}
	}
	if model == nil {
		return nil, lookupError("Model " + ref + " not found for model " + modelType)
	}
	if model.Status == statusInactive {
		return nil, lookupError("Model " + ref + " is disabled.")
	}
	if model.Status == statusUnsupported {
		return nil, lookupError("Model " + ref + " cannot be used as " + modelType + " model.")
	}
	// An undecodable model extra is {} on this path (TypeError/JSONDecodeError are
	// caught); the digit limit's plain ValueError is not.
	modelExtra := pyvalue.NewDict()
	if model.Extra != "" {
		parsed, err := loadsColumn(model.Extra)
		if err != nil && !errors.Is(err, pyvalue.ErrJSONSyntax) {
			return nil, loadsError(err)
		}
		if err == nil {
			obj, isObj := parsed.(*pyvalue.Dict)
			if !isObj {
				return nil, refused(RefuseModelExtra)
			}
			modelExtra = obj
		}
	}
	instanceObj, isObj := instanceExtra.(*pyvalue.Dict)
	if !isObj {
		return nil, refused(RefuseModelExtra)
	}
	cfg, err := buildConfig(provider.ProviderName, model, modelType, instanceObj, modelExtra, func() int {
		if r.catalog == nil {
			return defaultMaxTokens
		}
		// By the reference's spelling of the provider, as the fork looks it up.
		return r.catalog.MaxTokens(providerName, model.ModelName)
	})
	if err != nil {
		return nil, err
	}
	return &resolved{cfg: cfg, keyed: keyed, rawKey: instance.APIKey}, nil
}

// legacySuffix is get_api_key's mangled llm_name suffix per factory.
var legacySuffix = map[string]string{"LocalAI": "___LocalAI", "HuggingFace": "___HuggingFace",
	"OpenAI-API-Compatible": "___OpenAI-API", "VLLM": "___VLLM"}

// splitModelNameAndFactory is TenantLLMService.split_model_name_and_factory.
func (r *resolver) splitModelNameAndFactory(name string) (string, string) {
	arr := strings.Split(name, "@")
	if len(arr) < 2 {
		return name, ""
	}
	last := arr[len(arr)-1]
	known := r.catalog != nil && r.catalog.HasFactory(last)
	if len(arr) > 2 {
		if known {
			return arr[0], last
		}
		return strings.Join(arr[:len(arr)-1], "@"), last
	}
	if !known {
		return name, ""
	}
	return arr[0], last
}

// legacyKnown is TenantLLMService.get_api_key(...) is not None.
func (r *resolver) legacyKnown(tenantID, name, modelType string) (bool, error) {
	model, factory := r.splitModelNameAndFactory(name)
	rows, err := r.store.LegacyModelsByName(r.ctx, tenantID, model, modelType, factory)
	if err != nil || len(rows) > 0 || factory == "" {
		return len(rows) > 0, err
	}
	model += legacySuffix[factory]
	rows, err = r.store.LegacyModelsByName(r.ctx, tenantID, model, modelType, factory)
	return len(rows) > 0, err
}

// byTypeAndName is get_model_config_by_type_and_name for the rerank,
// vision_retrieval and embedding types: the legacy tenant_llm lookup by name. A row the fork
// would use is refused.
func (r *resolver) byTypeAndName(tenantID, modelType, name string) error {
	known, err := r.legacyKnown(tenantID, name, modelType)
	if err != nil {
		return err
	}
	if !known {
		pure, factory := r.splitModelNameAndFactory(name)
		qualified := pure
		if factory != "" {
			qualified = pure + "@" + factory
		}
		if known, err = r.legacyKnown(tenantID, qualified, modelType); err != nil {
			return err
		}
		if !known {
			return lookupError("Tenant Model with name " + name + " and type " + modelType + " not found")
		}
	}
	return refused(RefuseLegacyModel)
}

func isLookupError(err error) bool {
	e, ok := err.(*pyExc)
	return ok && e.Type == "builtins.LookupError"
}

// resolveModelConfig is resolve_model_config: by id, then provider instance,
// then the legacy name; only a LookupError moves to the next.
func (r *resolver) resolveModelConfig(tenantID, modelType, ref string) (*resolved, error) {
	m, err := r.byID(tenantID, modelType, ref)
	if !isLookupError(err) {
		return m, err
	}
	m, err = r.providerInstance(tenantID, modelType, ref)
	if !isLookupError(err) {
		return m, err
	}
	return nil, r.byTypeAndName(tenantID, modelType, ref)
}

// kbEmbedding is chunk_api._resolve_kb_embedding_model_config.
func (r *resolver) kbEmbedding(kb *Knowledgebase) (*resolved, error) {
	if kb.TenantEmbdID != nil && *kb.TenantEmbdID != "" {
		return r.byID(kb.TenantID, typeEmbedding, *kb.TenantEmbdID)
	}
	return r.providerInstance(kb.TenantID, typeEmbedding, kb.EmbdID)
}

// compositeNames is get_composite_model_name_by_ids; the route's caller
// swallows every exception into {} (knowledgebase_service.py:87-90), so a
// failed read answers {} too.
func (r *resolver) compositeNames(ids []string) map[string]string {
	out := map[string]string{}
	if len(ids) == 0 {
		return out
	}
	models, err := r.store.TenantModelsByIDs(r.ctx, ids)
	if err != nil || len(models) == 0 {
		return out
	}
	var instanceIDs, providerIDs []string
	for _, m := range models {
		instanceIDs = append(instanceIDs, m.InstanceID)
		providerIDs = append(providerIDs, m.ProviderID)
	}
	instances, err := r.store.InstancesByIDs(r.ctx, distinctSorted(instanceIDs))
	if err != nil {
		return map[string]string{}
	}
	providers, err := r.store.ProvidersByIDs(r.ctx, distinctSorted(providerIDs))
	if err != nil {
		return map[string]string{}
	}
	instanceNames := map[string]string{}
	for _, i := range instances {
		instanceNames[i.ID] = i.InstanceName
	}
	providerNames := map[string]string{}
	for _, p := range providers {
		providerNames[p.ID] = p.ProviderName
	}
	for _, m := range models {
		instance, iok := instanceNames[m.InstanceID]
		provider, pok := providerNames[m.ProviderID]
		if iok && pok {
			out[m.ID] = m.ModelName + "@" + instance + "@" + provider
		}
	}
	return out
}

// baseModelName is _base_model_name: embd_id.rsplit("@", 2)[0].
func baseModelName(embdID string) string {
	parts := strings.Split(embdID, "@")
	if len(parts) <= 3 {
		return parts[0]
	}
	return strings.Join(parts[:len(parts)-2], "@")
}

func tenantEmbdRef(kb *Knowledgebase) string {
	ref := ""
	if kb.TenantEmbdID != nil {
		ref = pyvalue.Strip(*kb.TenantEmbdID)
	}
	return ref
}

// embeddingBaseName is _kb_embedding_base_name.
func embeddingBaseName(kb *Knowledgebase, names map[string]string) string {
	embdID := pyvalue.Strip(kb.EmbdID)
	ref := tenantEmbdRef(kb)
	if ref == "" && !strings.Contains(embdID, "@") {
		ref = embdID
	}
	if ref == "" {
		return baseModelName(embdID)
	}
	if composite := names[ref]; composite != "" {
		return baseModelName(composite)
	}
	if embdID != "" && embdID != ref {
		return baseModelName(embdID)
	}
	return ref
}

// embeddingAgreement is validate_dataset_embedding_models over the rows in
// get_by_ids order; "" when the datasets agree.
func (r *resolver) embeddingAgreement(kbs []Knowledgebase) string {
	withEmbd := 0
	for i := range kbs {
		if kbs[i].EmbdID != "" {
			withEmbd++
		}
	}
	if withEmbd == 0 {
		return ""
	}
	if withEmbd != len(kbs) {
		return "Cannot search across datasets where some have embedding models and others do not."
	}
	var candidates []string
	for i := range kbs {
		ref := tenantEmbdRef(&kbs[i])
		if ref == "" && !strings.Contains(kbs[i].EmbdID, "@") {
			ref = pyvalue.Strip(kbs[i].EmbdID)
		}
		if ref != "" {
			candidates = append(candidates, ref)
		}
	}
	names := r.compositeNames(candidates)
	distinct := map[string]bool{}
	for i := range kbs {
		distinct[embeddingBaseName(&kbs[i], names)] = true
	}
	if len(distinct) <= 1 {
		return ""
	}
	listed := make([]any, len(kbs))
	for i := range kbs {
		listed[i] = kbs[i].EmbdID
	}
	return "Datasets use different embedding models: " + pyvalue.Repr(listed)
}
