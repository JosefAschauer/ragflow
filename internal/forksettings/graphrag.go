package forksettings

import (
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"math/big"

	"ragflow/internal/pyvalue"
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
// read-only GraphRAG diagnostics for the owner tenant. Integers are
// unbounded, as Python's are, and are answered as json.Number tokens. A
// failed lookup, a model without a positive context or a resolver error is
// `available: false` with the 8192 fallback. A parser_config or graphrag
// value that is not an object is ErrNotObject; a graphrag value whose int()
// overflows (an infinite float) is ErrOverflow (the fork raises both).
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
		// The fork's try block also holds the resolver call.
		if out, err := resolveGraphragLimits(graphrag, context, chats, extract); err == nil {
			out["available"] = true
			return out, nil
		}
	}
	out, err := resolveGraphragLimits(graphrag, nil, chats, extract)
	if err != nil {
		return nil, fmt.Errorf("parser_config.graphrag: %w", err)
	}
	out["available"] = false
	out["reason"] = "model_metadata_unavailable"
	return out, nil
}

// registeredContext is the try block's lookups: the indexing model's
// context, false where the fork raises into its except branch.
func registeredContext(config map[string]any, lookups GraphragLookups) (*big.Int, bool) {
	llmID := ""
	if v := config["llm_id"]; truthy(v) {
		s, ok := pyStr(v)
		if !ok {
			return nil, false
		}
		llmID = pyvalue.Strip(s)
	}
	if llmID == "" {
		if id, found := lookups.TenantLLMID(); found {
			llmID = pyvalue.Strip(id)
		}
	}
	if llmID == "" {
		return nil, false
	}
	model, err := lookups.ModelConfig(llmID)
	if err != nil {
		return nil, false
	}
	maxTokens := model["max_tokens"]
	if !truthy(maxTokens) {
		maxTokens = int64(0)
	}
	context, err := pyInt(maxTokens)
	if err != nil || context.Sign() <= 0 {
		return nil, false
	}
	return context, true
}

// deploymentLimit ports _deployment_limit: max(1, int(env value)), the
// default when unset or not an integer.
func deploymentLimit(env Env, name string, def int64) *big.Int {
	raw, ok := env[name]
	if !ok {
		return bigMax(big.NewInt(1), big.NewInt(def))
	}
	v, ok := pyvalue.ParseInt(raw)
	if !ok {
		return big.NewInt(def)
	}
	return bigMax(big.NewInt(1), v)
}

// positiveIntOrOne is `_positive_int(value) or 1` for a value that is
// already an int.
func positiveIntOrOne(v *big.Int) *big.Int {
	if v.Sign() > 0 {
		return v
	}
	return big.NewInt(1)
}

// nonnegativeInt ports _nonnegative_int: int(value) when it is >= 0, else
// def; int()'s TypeError and ValueError are def, its OverflowError is
// returned.
func nonnegativeInt(v any, def int64) (*big.Int, error) {
	i, err := pyInt(v)
	if errors.Is(err, errPyValue) || (err == nil && i.Sign() < 0) {
		return big.NewInt(def), nil
	}
	return i, err
}

func tokenSetting(config map[string]any, key string, legacy int64) (*big.Int, string, error) {
	v, ok := config[key]
	if !ok || v == nil {
		return big.NewInt(legacy), "legacy", nil
	}
	value, err := nonnegativeInt(v, legacy)
	if err != nil {
		return nil, "", err
	}
	if value.Sign() == 0 {
		return value, "auto", nil
	}
	return value, "manual", nil
}

func bigMin(first *big.Int, rest ...*big.Int) *big.Int {
	m := first
	for _, v := range rest {
		if v.Cmp(m) < 0 {
			m = v
		}
	}
	return m
}

func bigMax(first *big.Int, rest ...*big.Int) *big.Int {
	m := first
	for _, v := range rest {
		if v.Cmp(m) > 0 {
			m = v
		}
	}
	return m
}

// usableContext is max(1, math.floor(effective * USABLE_CONTEXT_FRACTION)):
// the int is converted to a double (rounded to nearest, ErrOverflow beyond
// the double range, as Python raises) and the floored product is exact.
func usableContext(effective *big.Int) (*big.Int, error) {
	f, _ := new(big.Float).SetInt(effective).Float64()
	if math.IsInf(f, 0) {
		return nil, fmt.Errorf("%w: int too large to convert to float", ErrOverflow)
	}
	floored, _ := new(big.Float).SetFloat64(math.Floor(f * usableContextFraction)).Int(nil)
	return bigMax(big.NewInt(1), floored), nil
}

func token(v *big.Int) json.Number { return json.Number(v.String()) }

// resolveGraphragLimits ports resolve_graphrag_limits; actualContext nil is
// the fork's actual_model_context=None. An error is an exception the fork
// raises (ErrOverflow).
func resolveGraphragLimits(config map[string]any, actualContext, maxChats, maxExtract *big.Int) (map[string]any, error) {
	one := big.NewInt(1)
	registered := big.NewInt(llmBundleFallbackContext)
	if actualContext != nil && actualContext.Sign() > 0 {
		registered = actualContext
	}
	configuredContext, err := nonnegativeInt(config["entity_extract_context_window_tokens"], 0)
	if err != nil {
		return nil, err
	}
	effectiveContext, contextMode := registered, "model"
	if configuredContext.Sign() > 0 {
		effectiveContext, contextMode = bigMin(configuredContext, registered), "manual"
	}
	usable, err := usableContext(effectiveContext)
	if err != nil {
		return nil, err
	}

	completionConfigured, completionMode, err := tokenSetting(config, "entity_extract_max_completion_tokens", legacyMaxCompletionTokens)
	if err != nil {
		return nil, err
	}
	completionBudget := bigMax(one, new(big.Int).Sub(usable, big.NewInt(promptReserveTokens)))
	var effectiveCompletion *big.Int
	if completionMode == "auto" {
		quarter := new(big.Int).Quo(effectiveContext, big.NewInt(4))
		effectiveCompletion = bigMax(one, bigMin(bigMax(big.NewInt(512), quarter), big.NewInt(autoMaxCompletionTokens), completionBudget))
	} else {
		effectiveCompletion = bigMax(one, bigMin(completionConfigured, completionBudget))
	}

	promptConfigured, promptMode, err := tokenSetting(config, "entity_extract_max_prompt_tokens", legacyMaxPromptTokens)
	if err != nil {
		return nil, err
	}
	promptBudget := bigMax(one, new(big.Int).Sub(usable, effectiveCompletion))
	var effectivePrompt *big.Int
	if promptMode == "auto" {
		effectivePrompt = bigMax(one, bigMin(big.NewInt(autoMaxPromptTokens), promptBudget))
	} else {
		effectivePrompt = bigMax(one, bigMin(promptConfigured, promptBudget))
	}

	chatCeiling := positiveIntOrOne(maxChats)
	configuredRequests, requestMode, err := tokenSetting(config, "entity_extract_max_concurrent_requests", legacyMaxConcurrentRequests)
	if err != nil {
		return nil, err
	}
	var effectiveRequests *big.Int
	if requestMode == "auto" {
		requestMode, effectiveRequests = "deployment", chatCeiling
	} else {
		effectiveRequests = bigMin(configuredRequests, chatCeiling)
	}

	configuredDocuments, err := nonnegativeInt(config["entity_extract_max_parallel_documents"], 0)
	if err != nil {
		return nil, err
	}
	documentMode, effectiveDocuments := "auto", bigMin(big.NewInt(legacyAutoMaxParallelDocument), effectiveRequests)
	if configuredDocuments.Sign() != 0 {
		documentMode, effectiveDocuments = "manual", bigMin(configuredDocuments, effectiveRequests)
	}

	return map[string]any{
		"context": map[string]any{
			"configured": token(configuredContext),
			"mode":       contextMode,
			"registered": token(registered),
			"effective":  token(effectiveContext),
			"usable":     token(usable),
		},
		"completion_tokens": map[string]any{
			"configured": token(completionConfigured),
			"mode":       completionMode,
			"effective":  token(effectiveCompletion),
		},
		"prompt_tokens": map[string]any{
			"configured": token(promptConfigured),
			"mode":       promptMode,
			"effective":  token(effectivePrompt),
		},
		"request_concurrency": map[string]any{
			"configured": token(configuredRequests),
			"mode":       requestMode,
			"effective":  token(bigMax(one, effectiveRequests)),
		},
		"parallel_documents": map[string]any{
			"configured": token(configuredDocuments),
			"mode":       documentMode,
			"effective":  token(bigMax(one, effectiveDocuments)),
		},
		"deployment_ceilings": map[string]any{
			"MAX_CONCURRENT_CHATS":                     token(chatCeiling),
			"MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK": token(positiveIntOrOne(maxExtract)),
		},
		"deployment_ceilings_scope": "per_executor_process",
	}, nil
}
