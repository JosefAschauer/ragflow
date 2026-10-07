package forkindex

import (
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"net/http"
	"time"
	"unicode/utf8"

	"github.com/cespare/xxhash/v2"
)

// The fork's LLM cache (rag/graphrag/utils.py get_llm_cache/set_llm_cache) keeps
// a model's answer under xxh64(llm_name + system + user + gen_conf) for 24 hours,
// shared by every tenant. The attempt's TOC step reaches it only through this
// route: the sidecar names no key, Go derives it from the inputs, binds the
// model name to the attempt's chat model and admits a write only for a key that
// missed on a read of this attempt.

// LLMCacheTTL is the fork's cache lifetime (24 * 3600 seconds), set by Go on
// every write.
const LLMCacheTTL = 24 * time.Hour

// Cache namespaces by chat mode: stub answers never serve a cloud run.
const (
	ChatModeStub  = "stub"
	ChatModeCloud = "cloud"
)

const (
	// cacheBytesPerToken bounds the UTF-8 bytes of one model token: a token spans
	// at most eight characters, each at most four bytes.
	cacheBytesPerToken = 32
	// cacheSlackBytes covers JSON syntax and whitespace around an answer.
	cacheSlackBytes = 1024
	// defaultChatMaxTokens is the fork's fallback when a model sets no max_tokens
	// (LLM4Tenant: model_config.get("max_tokens") or 8192).
	defaultChatMaxTokens = 8192
	cacheInputFields     = 4
)

// ChatModel is the attempt's chat model, set exactly when the range builds a TOC.
// Name is the bare model name the fork's cache key binds (chat_mdl.llm_name) and
// MaxTokens the model's limit; Mode is ChatModeStub or ChatModeCloud.
type ChatModel struct {
	Name      string `json:"name"`
	MaxTokens int    `json:"max_tokens"`
	Mode      string `json:"mode"`
}

// LLMCacheValueCap is the largest answer the route stores: an answer cannot
// exceed the model's token limit, at cacheBytesPerToken bytes per token plus
// cacheSlackBytes. A larger value is a silent non-write, as a failed Redis set
// is in the fork. A model without max_tokens uses the fork's 8192.
func LLMCacheValueCap(maxTokens int) int {
	if maxTokens <= 0 {
		maxTokens = defaultChatMaxTokens
	}
	return maxTokens*cacheBytesPerToken + cacheSlackBytes
}

// llmCacheBodyCap bounds a request body: the four inputs and the value, each at
// most the value cap, plus their length prefixes.
func llmCacheBodyCap(maxTokens int) int {
	return (cacheInputFields + 1) * (LLMCacheValueCap(maxTokens) + 4)
}

// LLMCacheKey is the fork's cache key for the inputs: xxh64 (seed 0) of the
// UTF-8 concatenation, as 16 lowercase hex digits.
func LLMCacheKey(llmName, system, user, genConf string) string {
	h := xxhash.New()
	_, _ = io.WriteString(h, llmName)
	_, _ = io.WriteString(h, system)
	_, _ = io.WriteString(h, user)
	_, _ = io.WriteString(h, genConf)
	return fmt.Sprintf("%016x", h.Sum64())
}

// llmCacheNamespace is the Kvrocks key prefix of a chat mode.
func llmCacheNamespace(mode string) (string, bool) {
	switch mode {
	case ChatModeStub, ChatModeCloud:
		return "forkllm:" + mode + ":", true
	}
	return "", false
}

// splitCacheFrame reads count length-prefixed parts (4-byte big-endian length,
// then the bytes) that fill the body exactly, each valid UTF-8.
func splitCacheFrame(body []byte, count int) ([]string, error) {
	parts := make([]string, 0, count)
	for len(parts) < count {
		if len(body) < 4 {
			return nil, errors.New("truncated cache frame")
		}
		size := int(binary.BigEndian.Uint32(body))
		body = body[4:]
		if size < 0 || size > len(body) {
			return nil, errors.New("cache frame part exceeds the body")
		}
		part := body[:size]
		if !utf8.Valid(part) {
			return nil, errors.New("cache frame part is not UTF-8")
		}
		parts = append(parts, string(part))
		body = body[size:]
	}
	if len(body) != 0 {
		return nil, errors.New("cache frame has trailing bytes")
	}
	return parts, nil
}

// serveLLMCache answers the sidecar's cache adapters. GET carries the four
// inputs and answers {"hit", "value"}; a stored empty value is a miss (the
// fork's `if not bin`), and every miss is remembered for this attempt. PUT
// carries the inputs and the value and answers {"stored"}; it is admitted only
// for a key that missed on a GET of this attempt, under the mutation fence. The
// inputs travel in the body, never in the URL.
func (g *Gateway) serveLLMCache(w http.ResponseWriter, r *http.Request) {
	chat := g.attempt.Chat
	if chat == nil || g.LLMCacheGet == nil || g.LLMCacheSet == nil {
		g.refuse(w, http.StatusForbidden, "this attempt has no LLM cache")
		return
	}
	if r.Method != http.MethodGet && r.Method != http.MethodPut {
		g.refuse(w, http.StatusMethodNotAllowed, "LLM cache method not admitted")
		return
	}
	limit := llmCacheBodyCap(chat.MaxTokens)
	body, err := io.ReadAll(io.LimitReader(r.Body, int64(limit)+1))
	if err != nil || len(body) > limit {
		g.refuse(w, http.StatusRequestEntityTooLarge, "LLM cache request too large")
		return
	}
	count := cacheInputFields
	if r.Method == http.MethodPut {
		count++
	}
	parts, err := splitCacheFrame(body, count)
	if err != nil {
		g.refuseErr(w, http.StatusForbidden, err)
		return
	}
	if parts[0] != chat.Name {
		g.refuse(w, http.StatusForbidden, "LLM cache model is not the attempt's chat model")
		return
	}
	key := LLMCacheKey(parts[0], parts[1], parts[2], parts[3])
	stored := g.cacheNamespace + key
	if r.Method == http.MethodGet {
		value, err := g.LLMCacheGet(r.Context(), stored)
		if err != nil {
			g.refuse(w, http.StatusInternalServerError, "LLM cache read failed")
			return
		}
		hit := value != ""
		if !hit {
			g.mu.Lock()
			g.cacheMisses[key] = struct{}{}
			g.mu.Unlock()
		}
		writeJSON(w, map[string]any{"hit": hit, "value": value})
		return
	}
	g.mu.Lock()
	_, missed := g.cacheMisses[key]
	g.mu.Unlock()
	if !missed {
		g.refuse(w, http.StatusForbidden, "LLM cache write without a miss of this attempt")
		return
	}
	value := parts[4]
	if len(value) > LLMCacheValueCap(chat.MaxTokens) {
		writeJSON(w, map[string]any{"stored": false})
		return
	}
	if !g.beginMutation() {
		g.refuse(w, http.StatusConflict, "attempt cancelled or stopping")
		return
	}
	defer g.endMutation()
	if err := g.LLMCacheSet(r.Context(), stored, value, LLMCacheTTL); err != nil {
		g.refuse(w, http.StatusInternalServerError, "LLM cache write failed")
		return
	}
	writeJSON(w, map[string]any{"stored": true})
}
