package forkrun

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"strings"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/visioncanonical"

	"gorm.io/gorm"
)

// The vision_retrieval capability bit of tenant_model.model_type (the fork's
// ModelTypeBinary.VISION_RETRIEVAL, common/constants.py).
const visionRetrievalBit = 1 << 7

// Named refusals of a vision model reference or its provider instance.
var (
	// ErrVisionLegacyModel is a vision_retrieval_id the fork resolves through
	// the legacy tenant_llm path (fewer than two '@').
	ErrVisionLegacyModel = errors.New("fork profile: vision model reference is legacy (not model@instance@provider)")
	// ErrVisionAPIKey is a provider instance that stores an API key: the sidecar
	// takes no credential for the vision runtime.
	ErrVisionAPIKey = errors.New("fork profile: vision model instance has an API key; the fork sidecar takes none")
	// ErrVisionKeyPayload is a stored key in the fork's api_key_payload form (a
	// JSON object beyond api_key and is_tools), which the credential-free config
	// cannot carry.
	ErrVisionKeyPayload = errors.New("fork profile: vision model instance stores its key as api_key_payload")
)

// defaultVisionMaxTokens is the fork's fallback when neither the model row nor
// the factory catalog sets max_tokens (_resolve_factory_max_tokens).
const defaultVisionMaxTokens = 8192

// VisionModelResolver resolves a vision_retrieval_id through the
// provider-instance tables the way the fork's get_vision_model_config_by_name
// does (joint_services/tenant_model_service.py get_model_config_from_provider_instance),
// and produces the credential-free config the sidecar takes.
type VisionModelResolver struct {
	DB *gorm.DB
	// CatalogMaxTokens is the fork's _resolve_factory_max_tokens(model) of the
	// provider named as the reference spells it: the catalog's max_tokens, else
	// 8192. A nil function means 8192.
	CatalogMaxTokens func(provider, model string) int
}

// VisionConfig resolves ref for tenantID.
func (v VisionModelResolver) VisionConfig(ctx context.Context, tenantID, ref string) (visioncanonical.VisionModelConfig, error) {
	config, _, err := v.resolve(ctx, tenantID, ref)
	return config, err
}

// VisionModelID checks that the lab can run ref for tenantID (the resolution
// VisionConfig makes) and returns the tenant_model id it resolves to: the
// value the fork's _verify_vision_retrieval_selection stores as
// tenant_vision_retrieval_id for a provider-instance reference (Gate F F13).
func (v VisionModelResolver) VisionModelID(ctx context.Context, tenantID, ref string) (string, error) {
	_, id, err := v.resolve(ctx, tenantID, ref)
	return id, err
}

func (v VisionModelResolver) resolve(ctx context.Context, tenantID, ref string) (visioncanonical.VisionModelConfig, string, error) {
	config, model, err := v.resolveModel(ctx, tenantID, ref)
	if err != nil {
		return config, "", err
	}
	return config, model.ID, nil
}

func (v VisionModelResolver) resolveModel(ctx context.Context, tenantID, ref string) (visioncanonical.VisionModelConfig, *entity.TenantModel, error) {
	var none visioncanonical.VisionModelConfig
	if strings.Count(ref, "@") < 2 {
		return none, nil, fmt.Errorf("%w: %q", ErrVisionLegacyModel, ref)
	}
	// Right-anchored split, as split_model_name: '@' inside the model name stays there.
	parts := strings.Split(ref, "@")
	n := len(parts)
	modelName, instanceName, providerName := strings.Join(parts[:n-2], "@"), parts[n-2], parts[n-1]

	provider, err := dao.NewTenantModelProviderDAO().GetByTenantIDAndProviderName(ctx, v.DB, tenantID, providerName)
	if err != nil {
		return none, nil, fmt.Errorf("vision model %q: provider %q: %w", ref, providerName, err)
	}
	instance, err := resolveInstance(ctx, v.DB, provider.ID, instanceName)
	if err != nil {
		return none, nil, fmt.Errorf("vision model %q: instance %q: %w", ref, instanceName, err)
	}
	model, err := dao.NewTenantModelDAO().GetByProviderIDAndInstanceIDAndModelTypeAndModelName(ctx, v.DB, provider.ID, instance.ID, visionRetrievalBit, modelName)
	if err != nil {
		return none, nil, fmt.Errorf("vision model %q is not a vision_retrieval model of that instance: %w", ref, err)
	}
	if model.Status == "inactive" {
		return none, nil, fmt.Errorf("vision model %q is disabled", ref)
	}
	if model.Status == "unsupported" {
		return none, nil, fmt.Errorf("vision model %q cannot be used as a vision_retrieval model", ref)
	}
	if err := checkInstanceKey(instance.APIKey); err != nil {
		return none, nil, fmt.Errorf("vision model %q: %w", ref, err)
	}
	instanceExtra, err := decodeExtra(instance.Extra)
	if err != nil {
		return none, nil, fmt.Errorf("vision model %q: instance extra: %w", ref, err)
	}
	modelExtra, err := decodeExtra(model.Extra)
	if err != nil {
		return none, nil, fmt.Errorf("vision model %q: model extra: %w", ref, err)
	}
	apiBase, _ := instanceExtra["base_url"].(string)
	if parsed, err := url.Parse(apiBase); err != nil || parsed.Scheme != "http" || parsed.Hostname() == "" {
		return none, nil, fmt.Errorf("vision model %q: instance base_url %q is not an http endpoint", ref, apiBase)
	}
	maxTokens := positiveInt(modelExtra["max_tokens"])
	if maxTokens == 0 && v.CatalogMaxTokens == nil {
		maxTokens = defaultVisionMaxTokens
	} else if maxTokens == 0 {
		// By the reference's spelling of the provider, as the fork looks it up; the
		// catalog's value as is (a listed 0 stays 0, as in the fork).
		if maxTokens = v.CatalogMaxTokens(providerName, model.ModelName); maxTokens < 0 {
			return none, nil, fmt.Errorf("vision model %q: %w", ref, ErrCatalogMaxTokens)
		}
	}
	runtimeName := runtimeModelName(model.ModelName, modelExtra, instanceExtra)
	profile, err := modelProfile(modelExtra, instanceExtra)
	if err != nil {
		return none, nil, fmt.Errorf("vision model %q: %w", ref, err)
	}
	return visioncanonical.VisionModelConfig{Ref: ref, LLMFactory: provider.ProviderName, LLMName: model.ModelName,
		ModelType: visioncanonical.VisionModelType, APIBase: apiBase, MaxTokens: maxTokens, Profile: profile,
		RuntimeModelName: &runtimeName}, model, nil
}

// resolveInstance is _resolve_instance_for_model: the named instance, or for the
// legacy name "default" the provider's only active instance.
func resolveInstance(ctx context.Context, db *gorm.DB, providerID, name string) (*entity.TenantModelInstance, error) {
	instances := dao.NewTenantModelInstanceDAO()
	instance, err := instances.GetByProviderIDAndInstanceName(ctx, db, providerID, name)
	if err == nil {
		return instance, nil
	}
	if !errors.Is(err, gorm.ErrRecordNotFound) || name != "default" {
		return nil, err
	}
	all, err := instances.GetAllInstancesByProviderID(ctx, db, providerID)
	if err != nil {
		return nil, err
	}
	var active []*entity.TenantModelInstance
	for _, candidate := range all {
		if candidate.Status == "active" {
			active = append(active, candidate)
		}
	}
	if len(active) != 1 {
		return nil, gorm.ErrRecordNotFound
	}
	return active[0], nil
}

// checkInstanceKey refuses a stored key (_decode_api_key_config): an empty key
// is the lab runtime's; a plain key or one in api_key_payload form is refused,
// the latter by its own name.
func checkInstanceKey(raw string) error {
	if raw == "" {
		return nil
	}
	var parsed map[string]any
	if json.Unmarshal([]byte(raw), &parsed) == nil && parsed != nil {
		plain := true
		for key := range parsed {
			if key != "api_key" && key != "is_tools" {
				plain = false
			}
		}
		if !plain {
			return ErrVisionKeyPayload
		}
		if key, _ := parsed["api_key"].(string); key == "" {
			return nil
		}
	}
	return ErrVisionAPIKey
}

// runtimeModelName is `model_extra.get("runtime_model_name") or
// instance_extra.get("runtime_model_name") or model_name`.
func runtimeModelName(modelName string, modelExtra, instanceExtra map[string]any) string {
	for _, source := range []map[string]any{modelExtra, instanceExtra} {
		if name, ok := source["runtime_model_name"].(string); ok && name != "" {
			return name
		}
	}
	return modelName
}

// modelProfile is model_extra.get("profile", instance_extra.get("profile")):
// the model's own key wins when present, even as null.
func modelProfile(modelExtra, instanceExtra map[string]any) (*string, error) {
	value, present := modelExtra["profile"]
	if !present {
		value = instanceExtra["profile"]
	}
	switch typed := value.(type) {
	case nil:
		return nil, nil
	case string:
		return &typed, nil
	}
	return nil, errors.New("profile is not a string")
}

func decodeExtra(raw string) (map[string]any, error) {
	if strings.TrimSpace(raw) == "" {
		return map[string]any{}, nil
	}
	var extra map[string]any
	if err := json.Unmarshal([]byte(raw), &extra); err != nil {
		return nil, err
	}
	if extra == nil {
		extra = map[string]any{}
	}
	return extra, nil
}

// positiveInt reads a JSON number that is a positive whole number, else 0.
func positiveInt(value any) int {
	number, ok := value.(float64)
	if !ok || number < 1 || number != float64(int(number)) {
		return 0
	}
	return int(number)
}
