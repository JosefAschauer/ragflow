package visioncanonical

import (
	"bytes"
	"context"
	"encoding/json"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"unicode/utf8"

	"ragflow/internal/forkquery/worker"
)

// IndexSchema selects the sidecar's index mode: the fork's embed, create_idx
// and insert_chunks, with every Qdrant mutation sent through the Go gateway.
const IndexSchema = "fork-index.v1"

// IndexModelConfig is the fork's model_config for the dataset's embedding
// model. It never carries a credential.
type IndexModelConfig struct {
	LLMFactory string `json:"llm_factory"`
	LLMName    string `json:"llm_name"`
	ModelType  string `json:"model_type"`
	APIBase    string `json:"api_base"`
	MaxTokens  int    `json:"max_tokens"`
}

// VisionModelType is the model_type of the vision model's config.
const VisionModelType = "vision_retrieval"

// VisionModelConfig is the credential-free config of the dataset's
// vision_retrieval model (canonical_index.py VISION_MODEL_FIELDS): Ref is the
// resolved vision_retrieval_id, and there is no id and no key. Profile and
// RuntimeModelName are required keys; nil is JSON null.
type VisionModelConfig struct {
	Ref              string  `json:"ref"`
	LLMFactory       string  `json:"llm_factory"`
	LLMName          string  `json:"llm_name"`
	ModelType        string  `json:"model_type"`
	APIBase          string  `json:"api_base"`
	MaxTokens        int     `json:"max_tokens"`
	Profile          *string `json:"profile"`
	RuntimeModelName *string `json:"runtime_model_name"`
}

// ChatModelType is the model_type of the tenant chat model's config.
const ChatModelType = "chat"

// ChatModelConfig is the credential-free config of the tenant's chat model, the
// model the fork's TOC step builds (canonical_index.py CHAT_MODEL_FIELDS): Ref is
// the task's llm_id as Go resolved it and LLMName the bare model name the LLM
// cache key binds. There is no id, no key and no key payload; the chat key is a
// separate secret the sidecar reads. Profile, RuntimeModelName and IsTools are
// the optional keys of the fork's resolved dict, omitted when unset.
type ChatModelConfig struct {
	Ref              string  `json:"ref"`
	LLMFactory       string  `json:"llm_factory"`
	LLMName          string  `json:"llm_name"`
	ModelType        string  `json:"model_type"`
	APIBase          string  `json:"api_base"`
	MaxTokens        int     `json:"max_tokens"`
	Profile          *string `json:"profile,omitempty"`
	RuntimeModelName *string `json:"runtime_model_name,omitempty"`
	IsTools          *bool   `json:"is_tools,omitempty"`
	// Mode is the lab's chat mode: ChatModeStub or ChatModeCloud. The sidecar
	// never reads the chat key in stub mode and requires it in cloud mode.
	Mode string `json:"mode"`
}

// The lab's chat modes (fork_sidecar.chat_model).
const (
	ChatModeStub  = "stub"
	ChatModeCloud = "cloud"
)

// maxChatOptionalRunes is the sidecar's bound on profile and runtime_model_name.
const maxChatOptionalRunes = 512

// IndexRequest is one range's index-mode request. Chunks are the range's
// Go-validated canonical rows, unchanged. Source, ObjectKeys and
// VisionModelConfig are all set for a range with vision and all null
// otherwise (the sidecar refuses a mix): Source is the PDF exactly as a
// canonical request carries it ({name, sha256, bytes_b64}), ObjectKeys
// the range's canonical objects the sidecar may read (non-nil, possibly empty).
// Settings carry the fork's text sparse triple (fork_sidecar.qdrant_text_sparse),
// which index mode sets for the whole call.
type IndexRequest struct {
	Schema             string             `json:"schema"`
	RequestID          string             `json:"request_id"`
	Scope              Scope              `json:"scope"`
	Profile            string             `json:"profile"`
	Task               json.RawMessage    `json:"task"`
	Chunks             []json.RawMessage  `json:"chunks"`
	Collection         string             `json:"collection"`
	ModelConfig        IndexModelConfig   `json:"model_config"`
	EmbeddingBatchSize int                `json:"embedding_batch_size"`
	DocBulkSize        int                `json:"doc_bulk_size"`
	GatewayURL         string             `json:"gateway_url"`
	Settings           worker.Settings    `json:"settings"`
	Source             *Source            `json:"source"`
	ObjectKeys         [][2]string        `json:"object_keys"`
	VisionModelConfig  *VisionModelConfig `json:"vision_model_config"`
	ChatModelConfig    *ChatModelConfig   `json:"chat_model_config"`
}

// IndexAccounting is what the fork's handler tail applies for the range.
type IndexAccounting struct {
	TokenCount int64 `json:"token_count"`
	ChunkCount int64 `json:"chunk_count"`
	Duration   int64 `json:"duration"`
}

// EmbeddingEvent records one encode call of the range.
type EmbeddingEvent struct {
	Texts   int64  `json:"texts"`
	Outcome string `json:"outcome"`
}

// CreditPhases are the phases the fork's DocumentService.credit_task_chunks is
// called with on the path index mode runs: insert_toc_chunk credits "toc".
var CreditPhases = []string{"toc"}

// CreditTotals is the chunks and tokens the fork credited for one phase of the
// range's task (the phase's final total, not a delta).
type CreditTotals struct {
	ChunkNum int64 `json:"chunk_num"`
	TokenNum int64 `json:"token_num"`
}

// IndexTOC is the TOC chunk the fork's insert_toc_chunk inserted and credited:
// its id and the credited deltas (+1 chunk, 0 tokens). Go checks the id against
// the one TOC point its gateway admitted; ChunkCount stays the canonical rows'.
type IndexTOC struct {
	ID       string `json:"id"`
	ChunkNum int64  `json:"chunk_num"`
	TokenNum int64  `json:"token_num"`
}

// The fork credits a TOC chunk as one chunk and no tokens (insert_toc_chunk:
// credit_task_chunks(..., "toc", 1, 0)); any other credit is refused.
const (
	TOCChunkCredit = 1
	TOCTokenCredit = 0
)

// IndexResult is the validated index-mode result.
type IndexResult struct {
	Schema          string           `json:"schema"`
	RequestID       string           `json:"request_id"`
	Scope           Scope            `json:"scope"`
	Profile         string           `json:"profile"`
	TokenCount      int64            `json:"token_count"`
	VectorSize      int64            `json:"vector_size"`
	ChunkCount      int64            `json:"chunk_count"`
	EmbeddingEvents []EmbeddingEvent `json:"embedding_events"`
	Accounting      IndexAccounting  `json:"accounting"`
	Executed        []Execution      `json:"executed,omitempty"`
	// Credit is the final credited total per phase. Go does not store it: it
	// applies absolute counts per run (there is no chunk_credit column).
	Credit map[string]CreditTotals `json:"credit,omitempty"`
	// TOC is present exactly when the fork inserted and credited a TOC chunk, and
	// only for a request with a chat model.
	TOC *IndexTOC `json:"toc,omitempty"`
	// CacheErrors counts the LLM cache transport or gateway errors the sidecar
	// swallowed (the fork's Redis wrapper swallows them too). It is present
	// exactly for a request with a chat model; acceptance runs require 0.
	CacheErrors *int64 `json:"cache_errors,omitempty"`
	// VisionRegionSkips is the fork's count of the range's region images whose
	// stored image could not be read. It is present exactly for a range that
	// ran the vision step (a vision model config and at least one chunk).
	VisionRegionSkips *RegionSkips `json:"vision_region_skips,omitempty"`
	// CacheRefusals counts the gateway's LLM cache failures of the attempt by
	// reason. The caller of the sidecar fills it from the gateway; it is not part
	// of the sidecar's output.
	CacheRefusals map[string]int `json:"-"`
}

// CallIndex runs index mode for one range. Its Qdrant writes happen through
// the gateway at request.GatewayURL; the result only reports accounting.
func CallIndex(ctx context.Context, command Command, request IndexRequest, limits Limits) (*IndexResult, error) {
	if ctx == nil || !filepath.IsAbs(command.Executable) || (command.Dir != "" && !filepath.IsAbs(command.Dir)) || !limits.valid() {
		return nil, ErrConfig
	}
	if request.Schema != IndexSchema || !identifier(request.RequestID, limits) || !validScope(request.Scope, limits) ||
		request.Collection != "ragflow_"+request.Scope.TenantID {
		return nil, ErrRequest
	}
	ids, err := chunkIDs(request.Chunks)
	if err != nil || !validVisionFields(request, limits) || !validChatField(request.ChatModelConfig, limits) {
		return nil, ErrRequest
	}
	data, err := json.Marshal(request)
	if err != nil || len(data) > limits.MaxRequestBytes {
		return nil, ErrLimit
	}
	output, err := runProcess(ctx, command, data, limits.MaxResultBytes, limits.MaxStderrBytes, limits.Timeout)
	if err != nil {
		return nil, err
	}
	result, err := validateIndexResult(output, request, int64(len(ids)), limits)
	if err != nil {
		return nil, err
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	return result, nil
}

// validVisionFields admits all three vision fields or none, as the sidecar
// does: a model config without a credential and without an id, a canonical
// vision_retrieval_id reference, a source within the cap, and object keys of
// the dataset's bucket without repeats.
func validVisionFields(r IndexRequest, l Limits) bool {
	if r.Source == nil && r.ObjectKeys == nil && r.VisionModelConfig == nil {
		return true
	}
	m := r.VisionModelConfig
	if r.Source == nil || r.ObjectKeys == nil || m == nil || len(r.ObjectKeys) > l.MaxObjects {
		return false
	}
	if len(r.Source.BytesB64) > (l.MaxSourceBytes+2)/3*4 || r.Source.BytesB64 == "" || r.Source.Name == "" || r.Source.SHA256 == "" {
		return false
	}
	if m.ModelType != VisionModelType || !identifier(m.LLMFactory, l) || !identifier(m.LLMName, l) || !identifier(m.APIBase, l) ||
		!identifier(m.Ref, l) || strings.Count(m.Ref, "@") < 2 || m.MaxTokens < 0 {
		return false
	}
	seen := make(map[[2]string]bool, len(r.ObjectKeys))
	for _, key := range r.ObjectKeys {
		if key[0] != r.Scope.KBID || !identifier(key[0], l) || !identifier(key[1], l) || seen[key] {
			return false
		}
		seen[key] = true
	}
	return true
}

// validChatField admits no chat model or one without a credential, an id or a
// key payload (the struct has no field for them), of model type chat and a known
// mode, with the sidecar's own string rules: ref a non-empty string of at most
// 512 characters; factory and model name non-empty strings of any content (a
// name with surrounding spaces is a fork-valid name); profile and runtime name
// any string of at most 512 characters, the empty string included.
func validChatField(m *ChatModelConfig, l Limits) bool {
	if m == nil {
		return true
	}
	if m.ModelType != ChatModelType || (m.Mode != ChatModeStub && m.Mode != ChatModeCloud) ||
		m.Ref == "" || utf8.RuneCountInString(m.Ref) > maxChatOptionalRunes ||
		m.LLMFactory == "" || m.LLMName == "" || !identifier(m.APIBase, l) || m.MaxTokens < 0 {
		return false
	}
	for _, optional := range []*string{m.Profile, m.RuntimeModelName} {
		if optional != nil && utf8.RuneCountInString(*optional) > maxChatOptionalRunes {
			return false
		}
	}
	return true
}

// RegionSkips is run_vision_sidecar's report: the region image candidates,
// those skipped because their image could not be read, and the skipped ones
// without text (unretrievable).
type RegionSkips struct {
	Candidates         int64 `json:"candidates"`
	Skipped            int64 `json:"skipped"`
	SkippedWithoutText int64 `json:"skipped_without_text"`
}

// chunkIDs returns the distinct ids of the rows, as the fork counts them.
func chunkIDs(chunks []json.RawMessage) (map[string]bool, error) {
	ids := make(map[string]bool, len(chunks))
	for _, raw := range chunks {
		var row struct {
			ID string `json:"id"`
		}
		if json.Unmarshal(raw, &row) != nil || row.ID == "" {
			return nil, ErrRequest
		}
		ids[row.ID] = true
	}
	return ids, nil
}

func validateIndexResult(data []byte, request IndexRequest, distinct int64, limits Limits) (*IndexResult, error) {
	if err := inspectJSON(data, limits); err != nil {
		return nil, ErrResult
	}
	fields := []string{"schema", "request_id", "scope", "profile", "token_count", "vector_size", "chunk_count",
		"embedding_events", "accounting"}
	if raw := rawField(data, "executed"); raw != nil {
		fields = append(fields, "executed")
		if !validExecuted(raw) {
			return nil, ErrResult
		}
	}
	if raw := rawField(data, "credit"); raw != nil {
		fields = append(fields, "credit")
		if !validCredit(raw) {
			return nil, ErrResult
		}
	}
	if raw := rawField(data, "toc"); raw != nil {
		fields = append(fields, "toc")
		if request.ChatModelConfig == nil || !exactObject(raw, "id", "chunk_num", "token_num") {
			return nil, ErrResult
		}
	}
	if request.ChatModelConfig != nil {
		fields = append(fields, "cache_errors")
	}
	// Present exactly when the vision step ran: an empty range returns before it.
	if request.VisionModelConfig != nil && distinct > 0 {
		fields = append(fields, "vision_region_skips")
		if !exactObject(rawField(data, "vision_region_skips"), "candidates", "skipped", "skipped_without_text") {
			return nil, ErrResult
		}
	}
	if !exactObject(data, fields...) || !exactObject(rawField(data, "scope"), "tenant_id", "kb_id", "doc_id", "generation") ||
		!exactObject(rawField(data, "accounting"), "token_count", "chunk_count", "duration") {
		return nil, ErrResult
	}
	var events []json.RawMessage
	if json.Unmarshal(rawField(data, "embedding_events"), &events) != nil || events == nil {
		return nil, ErrResult
	}
	for _, e := range events {
		if !exactObject(e, "texts", "outcome") {
			return nil, ErrResult
		}
	}
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.DisallowUnknownFields()
	var result IndexResult
	if decoder.Decode(&result) != nil {
		return nil, ErrResult
	}
	if result.Schema != IndexSchema || result.RequestID != request.RequestID || result.Scope != request.Scope ||
		result.Profile != request.Profile || result.TokenCount < 0 || result.VectorSize < 0 {
		return nil, ErrResult
	}
	// chunk_count is len(set(ids)) of the rows sent; zero rows mean no embedding.
	if result.ChunkCount != distinct || (distinct > 0) != (result.VectorSize > 0) {
		return nil, ErrResult
	}
	if result.Accounting != (IndexAccounting{TokenCount: result.TokenCount, ChunkCount: result.ChunkCount}) {
		return nil, ErrResult
	}
	if err := validateTOC(&result); err != nil {
		return nil, err
	}
	// Presence follows the request (the envelope check above); the count is never negative.
	if result.CacheErrors != nil && *result.CacheErrors < 0 {
		return nil, ErrResult
	}
	if s := result.VisionRegionSkips; s != nil && (s.SkippedWithoutText < 0 || s.SkippedWithoutText > s.Skipped || s.Skipped > s.Candidates) {
		return nil, ErrResult
	}
	for _, e := range result.EmbeddingEvents {
		if e.Texts <= 0 || !identifier(e.Outcome, limits) {
			return nil, ErrResult
		}
	}
	return &result, nil
}

// validCredit accepts a nonempty object of fork phases, each exactly
// {chunk_num, token_num} as non-negative integers.
func validCredit(raw json.RawMessage) bool {
	var phases map[string]json.RawMessage
	if json.Unmarshal(raw, &phases) != nil || len(phases) == 0 {
		return false
	}
	for phase, totals := range phases {
		if !slices.Contains(CreditPhases, phase) || !exactObject(totals, "chunk_num", "token_num") {
			return false
		}
		var parsed CreditTotals
		if json.Unmarshal(totals, &parsed) != nil || parsed.ChunkNum < 0 || parsed.TokenNum < 0 {
			return false
		}
	}
	return true
}

// validateTOC checks the result's toc field: a 16-hex chunk id, the fork's credit
// of one chunk and no tokens, and the credit field carrying the same totals (the
// fork credits through DocumentService.credit_task_chunks, which is where both
// come from). Neither may appear without the other.
func validateTOC(result *IndexResult) error {
	toc := result.TOC
	if toc == nil {
		if len(result.Credit) != 0 {
			return ErrResult
		}
		return nil
	}
	if !tocID.MatchString(toc.ID) || toc.ChunkNum != TOCChunkCredit || toc.TokenNum != TOCTokenCredit {
		return ErrResult
	}
	if result.Credit["toc"] != (CreditTotals{ChunkNum: toc.ChunkNum, TokenNum: toc.TokenNum}) {
		return ErrResult
	}
	return nil
}

// tocID is the fork's TOC chunk id: xxh64 as 16 lowercase hex digits.
var tocID = regexp.MustCompile(`^[0-9a-f]{16}$`)
