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

const cacheInputFields = 4

// ChatModel is the attempt's chat model, set exactly when the range builds a TOC.
// Name is the bare model name the fork's cache key binds (chat_mdl.llm_name),
// Mode is ChatModeStub or ChatModeCloud, and InputLimit bounds the four cache
// inputs together in bytes: the fork hashes the raw prompts, which come from the
// document the index request carries, so the index request cap bounds them.
type ChatModel struct {
	Name       string `json:"name"`
	Mode       string `json:"mode"`
	InputLimit int    `json:"input_limit"`
}

// The route never declines a cache write the fork would make. An answer is
// stored up to the gateway's transport limit (maxRequestBytes, the limit of every
// other gateway body); a larger one is refused with 413 and counted (a cache
// error the sidecar sees), never a silent non-write. cacheFramePrefix is the
// length prefix of one frame part.
const cacheFramePrefix = 4

// Reasons a cache request is refused or fails, counted per attempt by
// CacheRefusals. They are kept apart from the attempt's first refusal: a cache
// problem never masks the refusal the task reports.
const (
	CacheNoRoute     = "no_cache"
	CacheMethod      = "method"
	CacheTooLarge    = "inputs_too_large"
	CacheValueLarge  = "value_too_large"
	CacheFrame       = "frame"
	CacheModel       = "model_name"
	CacheNoMiss      = "write_without_miss"
	CacheStopping    = "stopping"
	CacheStoreFailed = "store_failed"
)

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

// refuseCache answers a cache request with an error and counts it under reason.
// It never reaches record: a cache refusal is not the attempt's first refusal.
func (g *Gateway) refuseCache(w http.ResponseWriter, status int, reason, text string) {
	g.mu.Lock()
	g.cacheRefusals[reason]++
	g.mu.Unlock()
	http.Error(w, "forkindex: "+text, status)
}

// CacheRefusals returns how often each cache failure happened in this attempt,
// by reason (the Cache* constants). The map is a copy; empty means none.
func (g *Gateway) CacheRefusals() map[string]int {
	g.mu.Lock()
	defer g.mu.Unlock()
	out := make(map[string]int, len(g.cacheRefusals))
	for reason, count := range g.cacheRefusals {
		out[reason] = count
	}
	return out
}

// serveLLMCache answers the sidecar's cache adapters. GET carries the four
// inputs and answers {"hit", "value"}; a stored empty value is a miss (the
// fork's `if not bin`), and every miss is remembered for this attempt. PUT
// carries the inputs and the value and answers {"stored": true}; it is admitted
// only for a key that missed on a GET of this attempt, under the mutation fence.
// The inputs travel in the body, never in the URL. Every refusal is counted by
// reason and none becomes the attempt's first refusal.
func (g *Gateway) serveLLMCache(w http.ResponseWriter, r *http.Request) {
	chat := g.attempt.Chat
	if chat == nil || g.LLMCacheGet == nil || g.LLMCacheSet == nil {
		g.refuseCache(w, http.StatusForbidden, CacheNoRoute, "this attempt has no LLM cache")
		return
	}
	if r.Method != http.MethodGet && r.Method != http.MethodPut {
		g.refuseCache(w, http.StatusMethodNotAllowed, CacheMethod, "LLM cache method not admitted")
		return
	}
	// The body holds the inputs and, for a write, the answer, each with a length
	// prefix. The answer is bounded by the transport limit, the inputs together by
	// the index request cap.
	count, limit := cacheInputFields, chat.InputLimit+cacheInputFields*cacheFramePrefix
	if r.Method == http.MethodPut {
		count, limit = count+1, limit+cacheFramePrefix+g.cacheValueLimit
	}
	body, err := io.ReadAll(io.LimitReader(r.Body, int64(limit)+1))
	if err != nil || len(body) > limit {
		g.refuseCache(w, http.StatusRequestEntityTooLarge, CacheTooLarge, "LLM cache request too large")
		return
	}
	parts, err := splitCacheFrame(body, count)
	if err != nil {
		g.refuseCache(w, http.StatusForbidden, CacheFrame, err.Error())
		return
	}
	if inputs := len(parts[0]) + len(parts[1]) + len(parts[2]) + len(parts[3]); inputs > chat.InputLimit {
		g.refuseCache(w, http.StatusRequestEntityTooLarge, CacheTooLarge, "LLM cache inputs too large")
		return
	}
	if parts[0] != chat.Name {
		g.refuseCache(w, http.StatusForbidden, CacheModel, "LLM cache model is not the attempt's chat model")
		return
	}
	key := LLMCacheKey(parts[0], parts[1], parts[2], parts[3])
	stored := g.cacheNamespace + key
	if r.Method == http.MethodGet {
		value, err := g.LLMCacheGet(r.Context(), stored)
		if err != nil {
			g.refuseCache(w, http.StatusInternalServerError, CacheStoreFailed, "LLM cache read failed")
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
		g.refuseCache(w, http.StatusForbidden, CacheNoMiss, "LLM cache write without a miss of this attempt")
		return
	}
	value := parts[4]
	if len(value) > g.cacheValueLimit {
		g.refuseCache(w, http.StatusRequestEntityTooLarge, CacheValueLarge, "LLM cache answer exceeds the transport limit")
		return
	}
	if !g.beginMutation() {
		g.refuseCache(w, http.StatusConflict, CacheStopping, "attempt cancelled or stopping")
		return
	}
	defer g.endMutation()
	if err := g.LLMCacheSet(r.Context(), stored, value, LLMCacheTTL); err != nil {
		g.refuseCache(w, http.StatusInternalServerError, CacheStoreFailed, "LLM cache write failed")
		return
	}
	writeJSON(w, map[string]any{"stored": true})
}
