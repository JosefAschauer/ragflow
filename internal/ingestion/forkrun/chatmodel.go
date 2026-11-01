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

// Capability bits of tenant_model.model_type (the fork's ModelTypeBinary).
const (
	chatBit = 1 << 0
	// imageToTextBit is what the fork's calculate_model_type(["image2text"]) maps
	// to: the legacy name normalises to "vision".
	imageToTextBit = 1 << 3
)

// defaultChatMaxTokens is the fork's fallback when neither the model row nor the
// factory catalog sets max_tokens.
const defaultChatMaxTokens = 8192

// Named refusals of a chat model reference.
var (
	// ErrChatLegacyModel is a reference the fork resolves only through the legacy
	// tenant_llm path (resolve_model_config falls through to
	// get_model_config_by_type_and_name): it is no tenant_model id and its
	// provider, instance or model is absent from the provider-instance tables.
	ErrChatLegacyModel = errors.New("fork profile: chat model is not in the provider-instance tables (legacy tenant_llm reference)")
	// ErrChatKeyPayload is a stored key in the fork's api_key_payload form, which
	// the credential-free config cannot carry.
	ErrChatKeyPayload = errors.New("fork profile: chat model instance stores its key as api_key_payload")
	// ErrChatForeignProvider is a tenant_model whose provider belongs to another
	// tenant (the fork also admits joined tenants; the lab does not).
	ErrChatForeignProvider = errors.New("fork profile: chat model provider belongs to another tenant")
	// ErrVLMLegacyModel is a lane model id with no tenant_model row: the fork then
	// resolves it as a legacy tenant_llm id, which Go does not run.
	ErrVLMLegacyModel = errors.New("fork profile: image2text model is no tenant_model id (legacy tenant_llm reference)")
	// ErrVLMModelRefused marks every Image2TextConfig refusal that follows from
	// the stored rows (the fork's get_model_config_by_id raises for them, and its
	// lane then treats the model as unresolvable); a failed store read is not one.
	ErrVLMModelRefused = errors.New("fork profile: the enrichment lane's model is not resolvable")
	// ErrCatalogMaxTokens is a negative factory catalog max_tokens,
	// which the fork would take literally as the model's limit (chat and vision).
	ErrCatalogMaxTokens = errors.New("fork profile: the factory catalog lists max_tokens 0 for the model")
)

// ChatModelResolver resolves the tenant's llm_id the way the fork's
// resolve_model_config(tenant, CHAT, llm_id) does for a TOC build
// (joint_services/tenant_model_service.py): by tenant_model id, else through the
// provider-instance tables (with the chat to image2text fallback), and produces
// the credential-free config the sidecar takes. The stored key is dropped: the
// chat key is a separate secret the sidecar reads. Image2TextConfig resolves the
// enrichment lane's model through the same by-id path.
type ChatModelResolver struct {
	DB *gorm.DB
	// CatalogMaxTokens is the fork's _resolve_factory_max_tokens(model) of the
	// provider named as the reference spells it: the catalog's max_tokens, else
	// 8192. A nil function means 8192.
	CatalogMaxTokens func(provider, model string) int
}

// ChatConfig resolves ref for tenantID. The endpoint is the resolved
// base_url; the chat mode (stub or cloud) is applied by the caller.
func (c ChatModelResolver) ChatConfig(ctx context.Context, tenantID, ref string) (visioncanonical.ChatModelConfig, error) {
	var none visioncanonical.ChatModelConfig
	if strings.TrimSpace(ref) == "" {
		return none, errors.New("fork profile: the tenant has no chat model (llm_id is empty)")
	}
	if !strings.Contains(ref, "@") {
		model, err := dao.NewTenantModelDAO().GetByID(ctx, c.DB, ref)
		if errors.Is(err, gorm.ErrRecordNotFound) {
			return none, fmt.Errorf("%w: %q", ErrChatLegacyModel, ref)
		}
		if err != nil {
			return none, fmt.Errorf("chat model %q: %w", ref, err)
		}
		return c.byID(ctx, tenantID, ref, chatLane, model)
	}
	return c.fromProviderInstance(ctx, tenantID, ref)
}

// Image2TextConfig resolves the dataset's artifact_enrichment_vlm_model the way
// the fork's get_model_config_by_id(tenant, IMAGE2TEXT, id) does
// (joint_services/tenant_model_service.py): a tenant_model id whose capability
// bits include image2text, through the same by-id path as the chat model. The
// stored key is dropped; the chat mode is applied by the caller. A refusal
// that follows from the rows wraps ErrVLMModelRefused; a failed store read
// does not (it is transient).
func (c ChatModelResolver) Image2TextConfig(ctx context.Context, tenantID, id string) (visioncanonical.ChatModelConfig, error) {
	var none visioncanonical.ChatModelConfig
	if strings.TrimSpace(id) == "" {
		return none, fmt.Errorf("%w: the dataset names no image2text model", ErrVLMModelRefused)
	}
	model, err := dao.NewTenantModelDAO().GetByID(ctx, c.DB, id)
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return none, fmt.Errorf("%w: %w: %q", ErrVLMModelRefused, ErrVLMLegacyModel, id)
	}
	if err != nil {
		return none, fmt.Errorf("image2text model %q: %w", id, err)
	}
	config, err := c.byID(ctx, tenantID, id, image2TextLane, model)
	var read storeReadError
	if err != nil && !errors.As(err, &read) {
		return none, fmt.Errorf("%w: %w", ErrVLMModelRefused, err)
	}
	return config, err
}

// storeReadError is a failed read of a model row other than a missing row: the
// error text is the read's own, so the chat model's errors read as before.
type storeReadError struct{ err error }

func (e storeReadError) Error() string { return e.err.Error() }
func (e storeReadError) Unwrap() error { return e.err }

// readFailure wraps err as a storeReadError unless the row is missing.
func readFailure(err error) error {
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return err
	}
	return storeReadError{err}
}

// modelLane is what a by-id resolution requires and produces: the capability
// bit the row must carry, the logical model_type of the config and the noun of
// its errors.
type modelLane struct {
	bit       int
	modelType string
	noun      string
}

var (
	chatLane = modelLane{bit: chatBit, modelType: visioncanonical.ChatModelType, noun: "chat model"}
	// image2TextLane is calculate_model_type("image2text"): the vision bit.
	image2TextLane = modelLane{bit: imageToTextBit, modelType: visioncanonical.VLMModelType, noun: "image2text model"}
)

// byID is get_model_config_by_id for a tenant_model row: the capability bit must
// include the lane's (chat accepts no image2text model here), max_tokens falls
// back to 8192 with no catalog, and is_tools has no instance-extra level.
func (c ChatModelResolver) byID(ctx context.Context, tenantID, ref string, lane modelLane, model *entity.TenantModel) (visioncanonical.ChatModelConfig, error) {
	var none visioncanonical.ChatModelConfig
	if model.Status == "inactive" {
		return none, fmt.Errorf("%s %q is disabled", lane.noun, ref)
	}
	if model.Status == "unsupported" || model.ModelType&lane.bit == 0 {
		return none, fmt.Errorf("%s %q cannot be used as a %s", lane.noun, ref, lane.noun)
	}
	provider, err := dao.NewTenantModelProviderDAO().GetByID(ctx, c.DB, model.ProviderID)
	if err != nil {
		return none, fmt.Errorf("%s %q: provider %q: %w", lane.noun, ref, model.ProviderID, readFailure(err))
	}
	if provider.TenantID != tenantID {
		return none, fmt.Errorf("%w: %q", ErrChatForeignProvider, ref)
	}
	instance, err := dao.NewTenantModelInstanceDAO().GetByID(ctx, c.DB, model.InstanceID)
	if err != nil {
		return none, fmt.Errorf("%s %q: instance %q: %w", lane.noun, ref, model.InstanceID, readFailure(err))
	}
	decodedTools, err := decodeChatKey(instance.APIKey)
	if err != nil {
		return none, fmt.Errorf("%s %q: %w", lane.noun, ref, err)
	}
	instanceExtra, err := decodeExtra(instance.Extra)
	if err != nil {
		return none, fmt.Errorf("%s %q: instance extra: %w", lane.noun, ref, err)
	}
	modelExtra, err := decodeExtra(model.Extra)
	if err != nil {
		return none, fmt.Errorf("%s %q: model extra: %w", lane.noun, ref, err)
	}
	maxTokens, err := chatMaxTokens(modelExtra)
	if err != nil {
		return none, fmt.Errorf("%s %q: %w", lane.noun, ref, err)
	}
	if maxTokens == 0 {
		maxTokens = defaultChatMaxTokens
	}
	// get_model_config_by_id: model_extra.get("is_tools", is_tool).
	tools, err := chatIsTools(modelExtra, nil, decodedTools)
	if err != nil {
		return none, fmt.Errorf("%s %q: %w", lane.noun, ref, err)
	}
	return chatConfig(ref, lane.modelType, provider.ProviderName, model.ModelName, instanceExtra, modelExtra, maxTokens, tools)
}

// fromProviderInstance is get_model_config_from_provider_instance for chat:
// right-anchored split model[@instance]@provider (a missing instance is
// "default"), the model row by capability bit (chat, then the image2text
// fallback of tenant_model_service.py), and the factory catalog for max_tokens.
func (c ChatModelResolver) fromProviderInstance(ctx context.Context, tenantID, ref string) (visioncanonical.ChatModelConfig, error) {
	var none visioncanonical.ChatModelConfig
	parts := strings.Split(ref, "@")
	n := len(parts)
	modelName, instanceName, providerName := parts[0], "default", parts[n-1]
	if n >= 3 {
		modelName, instanceName = strings.Join(parts[:n-2], "@"), parts[n-2]
	}
	provider, err := dao.NewTenantModelProviderDAO().GetByTenantIDAndProviderName(ctx, c.DB, tenantID, providerName)
	if err != nil {
		return none, notFound(ref, "provider "+providerName, err)
	}
	instance, err := resolveInstance(ctx, c.DB, provider.ID, instanceName)
	if err != nil {
		return none, notFound(ref, "instance "+instanceName, err)
	}
	models := dao.NewTenantModelDAO()
	model, err := models.GetByProviderIDAndInstanceIDAndModelTypeAndModelName(ctx, c.DB, provider.ID, instance.ID, chatBit, modelName)
	if errors.Is(err, gorm.ErrRecordNotFound) {
		// VLMs are chat-capable supersets: factories that register multimodal
		// models under image2text only are accepted as chat models.
		model, err = models.GetByProviderIDAndInstanceIDAndModelTypeAndModelName(ctx, c.DB, provider.ID, instance.ID, imageToTextBit, modelName)
	}
	if err != nil {
		return none, notFound(ref, "model "+modelName, err)
	}
	if model.Status == "inactive" {
		return none, fmt.Errorf("chat model %q is disabled", ref)
	}
	if model.Status == "unsupported" {
		return none, fmt.Errorf("chat model %q cannot be used as a chat model", ref)
	}
	decodedTools, err := decodeChatKey(instance.APIKey)
	if err != nil {
		return none, fmt.Errorf("chat model %q: %w", ref, err)
	}
	instanceExtra, err := decodeExtra(instance.Extra)
	if err != nil {
		return none, fmt.Errorf("chat model %q: instance extra: %w", ref, err)
	}
	// An undecodable model extra is the fork's empty one on this path only.
	modelExtra := map[string]any{}
	if json.Valid([]byte(model.Extra)) {
		if modelExtra, err = decodeExtra(model.Extra); err != nil {
			return none, fmt.Errorf("chat model %q: model extra: %w", ref, err)
		}
	}
	maxTokens, err := chatMaxTokens(modelExtra)
	if err != nil {
		return none, fmt.Errorf("chat model %q: %w", ref, err)
	}
	if maxTokens == 0 {
		if c.CatalogMaxTokens != nil {
			// The fork looks the factory up by the reference's spelling of the provider,
			// not by the stored name, and takes the catalog's value as is (a listed 0
			// stays 0: the fork applies no further default).
			maxTokens = c.CatalogMaxTokens(providerName, model.ModelName)
		} else {
			maxTokens = defaultChatMaxTokens
		}
	}
	tools, err := chatIsTools(modelExtra, instanceExtra, decodedTools)
	if err != nil {
		return none, fmt.Errorf("chat model %q: %w", ref, err)
	}
	return chatConfig(ref, visioncanonical.ChatModelType, provider.ProviderName, model.ModelName, instanceExtra, modelExtra, maxTokens, tools)
}

// notFound wraps a missing provider, instance or model: the fork then falls
// through to the legacy tenant_llm resolver, which Go does not run.
func notFound(ref, what string, err error) error {
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return fmt.Errorf("%w: %q has no %s", ErrChatLegacyModel, ref, what)
	}
	return fmt.Errorf("chat model %q: %s: %w", ref, what, err)
}

func chatConfig(ref, modelType, provider, modelName string, instanceExtra, modelExtra map[string]any, maxTokens int, tools *bool) (visioncanonical.ChatModelConfig, error) {
	var none visioncanonical.ChatModelConfig
	apiBase := ""
	if value, present := instanceExtra["base_url"]; present {
		base, ok := value.(string)
		if !ok {
			return none, fmt.Errorf("chat model %q: instance base_url is not a string", ref)
		}
		apiBase = base
	}
	profile, err := modelProfile(modelExtra, instanceExtra)
	if err != nil {
		return none, fmt.Errorf("chat model %q: %w", ref, err)
	}
	runtime := runtimeModelName(modelName, modelExtra, instanceExtra)
	return visioncanonical.ChatModelConfig{Ref: ref, LLMFactory: provider, LLMName: modelName,
		ModelType: modelType, APIBase: apiBase, MaxTokens: maxTokens, Profile: profile,
		RuntimeModelName: &runtime, IsTools: tools}, nil
}

// decodeChatKey is _decode_api_key_config for a chat instance: the key itself is
// dropped (the sidecar reads its own secret) and only is_tools survives; the
// api_key_payload form (a JSON object beyond api_key and is_tools) is refused.
func decodeChatKey(raw string) (*bool, error) {
	if raw == "" {
		return nil, nil
	}
	var parsed map[string]any
	if json.Unmarshal([]byte(raw), &parsed) != nil || parsed == nil {
		return nil, nil
	}
	var tools *bool
	if value, present := parsed["is_tools"]; present {
		flag := truthy(value)
		tools = &flag
	}
	for key := range parsed {
		if key != "api_key" && key != "is_tools" {
			return nil, ErrChatKeyPayload
		}
	}
	return tools, nil
}

// truthy is Python's bool() of a decoded JSON value.
func truthy(value any) bool {
	switch typed := value.(type) {
	case nil:
		return false
	case bool:
		return typed
	case float64:
		return typed != 0
	case string:
		return typed != ""
	case []any:
		return len(typed) > 0
	case map[string]any:
		return len(typed) > 0
	}
	return true
}

// chatIsTools is model_extra.get("is_tools", extra.get("is_tools", is_tool)): the
// model's own key wins when present, then the instance's (nil on the by-id path),
// then the decoded key's. Only a boolean or null survives into the config.
func chatIsTools(modelExtra, instanceExtra map[string]any, decoded *bool) (*bool, error) {
	value, present := modelExtra["is_tools"]
	if !present && instanceExtra != nil {
		value, present = instanceExtra["is_tools"]
	}
	if !present {
		return decoded, nil
	}
	switch typed := value.(type) {
	case nil:
		return nil, nil
	case bool:
		return &typed, nil
	}
	return nil, errors.New("is_tools is not a boolean")
}

// chatMaxTokens is the row's `max_tokens` when it is set: a positive whole
// number; an unset, zero or false value is the fork's `or` fallback (0 here).
func chatMaxTokens(modelExtra map[string]any) (int, error) {
	value, present := modelExtra["max_tokens"]
	if !present || !truthy(value) {
		return 0, nil
	}
	if number := positiveInt(value); number > 0 {
		return number, nil
	}
	return 0, errors.New("model max_tokens is not a positive integer")
}

// ChatEndpoint applies the lab's chat mode to a resolved config. In stub mode the
// api_base becomes the configured local stub (the model name stays the tenant's,
// so request bodies and cache keys match the real model); in cloud mode the
// resolved api_base is kept and must be an http or https endpoint. Only the chat
// model may be https.
func ChatEndpoint(config visioncanonical.ChatModelConfig, mode, stubURL string) (visioncanonical.ChatModelConfig, error) {
	switch mode {
	case "stub":
		parsed, err := url.Parse(stubURL)
		if err != nil || parsed.Scheme != "http" || parsed.Hostname() == "" {
			return config, fmt.Errorf("fork profile: fork_sidecar.chat_stub_url %q is not an http URL", stubURL)
		}
		config.APIBase, config.Mode = stubURL, visioncanonical.ChatModeStub
	case "cloud":
		parsed, err := url.Parse(config.APIBase)
		if err != nil || (parsed.Scheme != "http" && parsed.Scheme != "https") || parsed.Hostname() == "" {
			return config, fmt.Errorf("fork profile: chat model %q base_url %q is not an http(s) endpoint", config.Ref, config.APIBase)
		}
		config.Mode = visioncanonical.ChatModeCloud
	default:
		return config, fmt.Errorf("fork profile: fork_sidecar.chat_model %q is neither stub nor cloud", mode)
	}
	return config, nil
}
