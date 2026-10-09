package forksettings

import (
	"fmt"
	"math"
)

// rag/graphrag/config.py constants.
const (
	legacyMaxCompletionTokens     = 4096
	legacyMaxPromptTokens         = 24576
	legacyMaxConcurrentRequests   = 4
	legacyAutoMaxParallelDocument = 4
	llmBundleFallbackContext      = 8192
	usableContextFraction         = 0.92
	promptReserveTokens           = 1024
	autoMaxCompletionTokens       = 32768
	autoMaxPromptTokens           = 262144
)

// GraphragLookups are the reads _graphrag_effective_limits makes.
type GraphragLookups struct {
	// TenantLLMID is TenantService.get_by_id(owner).llm_id; found false when
	// the tenant row is gone.
	TenantLLMID func() (llmID string, found bool)
	// ModelConfig is get_model_config_from_provider_instance(owner, chat,
	// llmID); an error is a lookup failure.
	ModelConfig func(llmID string) (map[string]any, error)
}

// GraphragEffectiveLimits ports _graphrag_effective_limits
// (dataset_api_service.py) with _deployment_limit and
// resolve_graphrag_limits (rag/graphrag/config.py): the dataset GET's
// read-only GraphRAG diagnostics for the owner tenant. A failed lookup or a
// model without a positive context is `available: false` with the 8192
// fallback. A parser_config or graphrag value that is not an object is
// ErrNotObject (the fork raises).
func GraphragEffectiveLimits(parserConfig any, lookups GraphragLookups, env Env) (map[string]any, error) {
	config, err := object(parserConfig)
	if err != nil {
		return nil, fmt.Errorf("%w: parser_config", err)
	}
	graphrag, err := object(config["graphrag"])
	if err != nil {
		return nil, fmt.Errorf("%w: parser_config.graphrag", err)
	}
	chats := deploymentLimit(env, "MAX_CONCURRENT_CHATS", 10)
	extract := deploymentLimit(env, "MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK", 10)
	if context, ok := registeredContext(config, lookups); ok {
		out := resolveGraphragLimits(graphrag, &context, chats, extract)
		out["available"] = true
		return out, nil
	}
	out := resolveGraphragLimits(graphrag, nil, chats, extract)
	out["available"] = false
	out["reason"] = "model_metadata_unavailable"
	return out, nil
}

// registeredContext is the try block: the indexing model's context, false
// where the fork raises into its except branch.
func registeredContext(config map[string]any, lookups GraphragLookups) (int64, bool) {
	llmID := ""
	if v := config["llm_id"]; truthy(v) {
		s, ok := pyStr(v)
		if !ok {
			return 0, false
		}
		llmID = pyStrip(s)
	}
	if llmID == "" {
		if id, found := lookups.TenantLLMID(); found {
			llmID = pyStrip(id)
		}
	}
	if llmID == "" {
		return 0, false
	}
	model, err := lookups.ModelConfig(llmID)
	if err != nil {
		return 0, false
	}
	maxTokens := model["max_tokens"]
	if !truthy(maxTokens) {
		maxTokens = int64(0)
	}
	context, ok := pyInt(maxTokens)
	if !ok || context <= 0 {
		return 0, false
	}
	return context, true
}

// deploymentLimit ports _deployment_limit: max(1, int(env value)), the
// default when unset or not an integer.
func deploymentLimit(env Env, name string, def int64) int64 {
	raw, ok := env[name]
	if !ok {
		return max(1, def)
	}
	v, ok := parsePyIntLiteral(raw)
	if !ok {
		return def
	}
	return max(1, v)
}

func positiveInt(v any) (int64, bool) {
	i, ok := pyInt(v)
	if !ok || i <= 0 {
		return 0, false
	}
	return i, true
}

func nonnegativeInt(v any, def int64) int64 {
	i, ok := pyInt(v)
	if !ok || i < 0 {
		return def
	}
	return i
}

func tokenSetting(config map[string]any, key string, legacy int64) (int64, string) {
	v, ok := config[key]
	if !ok || v == nil {
		return legacy, "legacy"
	}
	value := nonnegativeInt(v, legacy)
	if value == 0 {
		return 0, "auto"
	}
	return value, "manual"
}

// resolveGraphragLimits ports resolve_graphrag_limits; actualContext nil is
// the fork's actual_model_context=None.
func resolveGraphragLimits(config map[string]any, actualContext *int64, maxChats, maxExtract int64) map[string]any {
	registered := int64(llmBundleFallbackContext)
	if actualContext != nil && *actualContext > 0 {
		registered = *actualContext
	}
	configuredContext := nonnegativeInt(config["entity_extract_context_window_tokens"], 0)
	effectiveContext, contextMode := registered, "model"
	if configuredContext > 0 {
		effectiveContext, contextMode = min(configuredContext, registered), "manual"
	}
	usable := max(1, int64(math.Floor(float64(effectiveContext)*usableContextFraction)))

	completionConfigured, completionMode := tokenSetting(config, "entity_extract_max_completion_tokens", legacyMaxCompletionTokens)
	completionBudget := max(1, usable-promptReserveTokens)
	var effectiveCompletion int64
	if completionMode == "auto" {
		effectiveCompletion = max(1, min(max(512, effectiveContext/4), autoMaxCompletionTokens, completionBudget))
	} else {
		effectiveCompletion = max(1, min(completionConfigured, completionBudget))
	}

	promptConfigured, promptMode := tokenSetting(config, "entity_extract_max_prompt_tokens", legacyMaxPromptTokens)
	promptBudget := max(1, usable-effectiveCompletion)
	var effectivePrompt int64
	if promptMode == "auto" {
		effectivePrompt = max(1, min(autoMaxPromptTokens, promptBudget))
	} else {
		effectivePrompt = max(1, min(promptConfigured, promptBudget))
	}

	chatCeiling, ok := positiveInt(maxChats)
	if !ok {
		chatCeiling = 1
	}
	configuredRequests, requestMode := tokenSetting(config, "entity_extract_max_concurrent_requests", legacyMaxConcurrentRequests)
	var effectiveRequests int64
	if requestMode == "auto" {
		requestMode, effectiveRequests = "deployment", chatCeiling
	} else {
		effectiveRequests = min(configuredRequests, chatCeiling)
	}

	configuredDocuments := nonnegativeInt(config["entity_extract_max_parallel_documents"], 0)
	documentMode, effectiveDocuments := "auto", min(int64(legacyAutoMaxParallelDocument), effectiveRequests)
	if configuredDocuments != 0 {
		documentMode, effectiveDocuments = "manual", min(configuredDocuments, effectiveRequests)
	}

	extractCeiling, ok := positiveInt(maxExtract)
	if !ok {
		extractCeiling = 1
	}
	return map[string]any{
		"context": map[string]any{
			"configured": configuredContext,
			"mode":       contextMode,
			"registered": registered,
			"effective":  effectiveContext,
			"usable":     usable,
		},
		"completion_tokens": map[string]any{
			"configured": completionConfigured,
			"mode":       completionMode,
			"effective":  effectiveCompletion,
		},
		"prompt_tokens": map[string]any{
			"configured": promptConfigured,
			"mode":       promptMode,
			"effective":  effectivePrompt,
		},
		"request_concurrency": map[string]any{
			"configured": configuredRequests,
			"mode":       requestMode,
			"effective":  max(1, effectiveRequests),
		},
		"parallel_documents": map[string]any{
			"configured": configuredDocuments,
			"mode":       documentMode,
			"effective":  max(1, effectiveDocuments),
		},
		"deployment_ceilings": map[string]any{
			"MAX_CONCURRENT_CHATS":                     chatCeiling,
			"MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK": extractCeiling,
		},
		"deployment_ceilings_scope": "per_executor_process",
	}
}
