//
//  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
//  Licensed under the Apache License, Version 2.0 (the "License");
//  you may not use this file except in compliance with the License.
//  You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
//  Unless required by applicable law or agreed to in writing, software
//  distributed under the License is distributed on an "AS IS" BASIS,
//  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
//  See the License for the specific language governing permissions and
//  limitations under the License.
//

package service

import (
	"context"
	"errors"
	"strings"

	"ragflow/internal/common"
	"ragflow/internal/compliance"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	modelModule "ragflow/internal/entity/models"
	forkretrieval "ragflow/internal/forkquery/retrieval"
	"ragflow/internal/rag/prompts"

	"go.uber.org/zap"
)

// Defaults for the Ask pipeline.
const (
	DefaultAskPage                   = 1
	DefaultAskPageSize               = 12
	DefaultAskRerankCandidatesCount  = 100
	DefaultAskTopK                   = 1024
	DefaultAskSimilarityThreshold    = 0.1
	DefaultAskVectorSimilarityWeight = 0.3
	DefaultAskTokenBudget            = 4096
	DefaultAskStreamMinTokens        = 16
	// DefaultAskTemperature and DefaultAskTopP are the default LLM settings.
	DefaultAskTemperature = 0.1
	DefaultAskTopP        = 0.3
)

// AskDeltaKind classifies a streaming event emitted by AskService.
type AskDeltaKind int

const (
	AskDeltaAnswer AskDeltaKind = iota // visible answer text delta
	AskDeltaMarker                     // <think> or </think> boundary
	AskDeltaError                      // non-fatal error message / early stop
	AskDeltaFinal                      // final event with references
)

// AskDelta is a single streaming event from AskService.Stream.
type AskDelta struct {
	Kind    AskDeltaKind
	Value   string
	Message string
	Refs    interface{} // populated on AskDeltaFinal: {chunks, doc_aggs}
}

// AskStreamOptions carries optional retrieval settings supplied by saved
// search_config. Zero values keep the same defaults as Stream.
type AskStreamOptions struct {
	SearchID               string
	DocIDs                 []string
	UseKG                  *bool
	TopK                   *int
	RerankCandidatesCount  *int
	CrossLanguages         []string
	Filter                 map[string]interface{}
	TenantRerankID         *string
	RerankID               *string
	Keyword                *bool
	SimilarityThreshold    *float64
	VectorSimilarityWeight *float64
	Temperature            *float64
	TopP                   *float64
}

// Retriever abstracts chunk retrieval for AskService.
type Retriever interface {
	RetrievalTest(ctx context.Context, req *RetrievalTestRequest) (*RetrievalTestResponse, error)
}

// StreamingLLM abstracts streaming chat for AskService. The first channel
// carries answer deltas; the second delivers the driver error when the stream
// terminates abnormally (nil when it completes cleanly). The trailing error is
// non-nil only for synchronous setup failures.
type StreamingLLM interface {
	ChatStream(ctx context.Context, messages []modelModule.Message, config *modelModule.ChatConfig) (<-chan string, <-chan error, error)
}

// llmErrorMessage converts a raw LLM driver error into a user-facing message,
// mirroring Python's completion error handling which appends an API-Key hint
// when the provider rejects the credentials.
func llmErrorMessage(err error) string {
	if err == nil {
		return "LLM call failed"
	}
	msg := err.Error()
	if strings.Contains(msg, "invalid key") || strings.Contains(msg, "invalid api") {
		return msg + apiKeyHint
	}
	return msg
}

// apiKeyHint follows an answer or error that reports a rejected API key.
const apiKeyHint = " Please set LLM API-Key in 'User Setting -> Model Providers -> API-Key'"

// Ask's citation weights, the fork's async_ask insert_citations call
// (dialog_service.py:5216-5217).
const (
	askCitationTokenWeight  = 0.7
	askCitationVectorWeight = 0.3
)

// AskService performs retrieval-augmented Q&A with streaming output.
type AskService struct {
	retriever Retriever
	// resolveEmbedding binds the datasets' embedding model before retrieval;
	// nil skips citation insertion.
	resolveEmbedding AskEmbeddingResolver
	tokenBudget      int
	minStreamTokens  int
	// scorer and docEngine score citations and read chunk vectors; nil is the
	// process-wide query builder and tokenizer, and engine.Get().
	scorer    *citationScorer
	docEngine engine.DocEngine
}

// NewAskService creates an AskService.
func NewAskService(retriever Retriever, resolveEmbedding AskEmbeddingResolver, tokenBudget, minStreamTokens int) *AskService {
	if tokenBudget <= 0 {
		tokenBudget = DefaultAskTokenBudget
	}
	if minStreamTokens <= 0 {
		minStreamTokens = DefaultAskStreamMinTokens
	}
	return &AskService{
		retriever:        retriever,
		resolveEmbedding: resolveEmbedding,
		tokenBudget:      tokenBudget,
		minStreamTokens:  minStreamTokens,
	}
}

// Stream runs the full ask pipeline.  llm must not be nil.  The returned
// channel is closed when the pipeline completes or ctx is cancelled.
func (s *AskService) Stream(ctx context.Context, llm StreamingLLM, question string, kbIDs []string) <-chan AskDelta {
	return s.StreamWithOptions(ctx, llm, question, kbIDs, AskStreamOptions{})
}

// StreamWithOptions runs Stream while allowing callers such as saved Search
// apps to pass search_config retrieval options through to RetrievalTest.
func (s *AskService) StreamWithOptions(ctx context.Context, llm StreamingLLM, question string, datasetIDs []string, opts AskStreamOptions) <-chan AskDelta {
	out := make(chan AskDelta, 32)
	ctx, err := compliance.WithOutputFilter(ctx)
	if err != nil {
		out <- AskDelta{Kind: AskDeltaError, Value: err.Error()}
		close(out)
		return out
	}
	go func() {
		defer close(out)
		s.run(ctx, llm, question, datasetIDs, opts, out)
	}()
	return filterAskOutput(ctx, out)
}

func (s *AskService) run(ctx context.Context, llm StreamingLLM, question string, datasetIDs []string, opts AskStreamOptions, out chan<- AskDelta) {
	if err := compliance.ValidateQuestion(ctx, question); err != nil {
		s.sendOrCancel(out, AskDelta{Kind: AskDeltaFinal, Message: err.Error(), Refs: map[string]interface{}{"chunks": []map[string]interface{}{}, "doc_aggs": []map[string]interface{}{}}}, ctx)
		return
	}

	// Phase 0: the datasets' embedding binding, refused before anything
	// streams (fork async_ask, dialog_service.py:5104-5128).
	var embedding *AskEmbedding
	if s.resolveEmbedding != nil {
		var err error
		if embedding, err = s.resolveEmbedding(ctx, datasetIDs); err != nil {
			s.sendOrCancel(out, AskDelta{Kind: AskDeltaError, Value: err.Error()}, ctx)
			return
		}
	}

	// Phase 1: Retrieval.
	topK := DefaultAskTopK
	if opts.TopK != nil {
		topK = *opts.TopK
	}
	similarityThreshold := DefaultAskSimilarityThreshold
	if opts.SimilarityThreshold != nil {
		similarityThreshold = *opts.SimilarityThreshold
	}
	vectorSimilarityWeight := DefaultAskVectorSimilarityWeight
	if opts.VectorSimilarityWeight != nil {
		vectorSimilarityWeight = *opts.VectorSimilarityWeight
	}
	rerankCandidatesCount := DefaultAskRerankCandidatesCount
	if opts.RerankCandidatesCount != nil {
		rerankCandidatesCount = *opts.RerankCandidatesCount
	}

	req := &RetrievalTestRequest{
		Datasets:               common.StringSlice(datasetIDs),
		Question:               question,
		DocIDs:                 opts.DocIDs,
		UseKG:                  opts.UseKG,
		TopK:                   ptrInt(topK),
		RerankCandidatesCount:  ptrInt(rerankCandidatesCount),
		CrossLanguages:         opts.CrossLanguages,
		Filter:                 opts.Filter,
		TenantRerankID:         opts.TenantRerankID,
		RerankID:               opts.RerankID,
		Keyword:                opts.Keyword,
		SimilarityThreshold:    ptrFloat64(similarityThreshold),
		VectorSimilarityWeight: ptrFloat64(vectorSimilarityWeight),
	}
	if opts.SearchID != "" {
		req.SearchID = &opts.SearchID
	}
	page := DefaultAskPage
	ps := DefaultAskPageSize
	req.Page = &page
	req.Size = &ps

	result, err := s.retriever.RetrievalTest(ctx, req)
	if err != nil {
		common.Warn("AskService retrieval failed", zap.Error(err))
		text := errAskRetrievalFailed.Error()
		// A fork retrieval's refusal or failure carries its message verbatim.
		var forkErr *forkretrieval.Error
		if errors.Is(err, dao.ErrForkRetrieval) || errors.Is(err, dao.ErrForkMixedRetrieval) || errors.As(err, &forkErr) {
			text = err.Error()
		}
		s.sendOrCancel(out, AskDelta{Kind: AskDeltaError, Value: text}, ctx)
		return
	}
	var raw []map[string]interface{}
	if result != nil {
		for _, ck := range result.Chunks {
			if ck != nil {
				raw = append(raw, ck)
			}
		}
	}
	if len(raw) == 0 {
		s.sendOrCancel(out, AskDelta{Kind: AskDeltaError, Value: "Sorry, no relevant information provided."}, ctx)
		return
	}

	// raw and chunks come from one nil-free slice, so position k is the same
	// chunk in both.
	chunks := NewSourcedChunks(raw)

	// Phase 2: Build system prompt. Only the chunks the prompt keeps are
	// citable and referenced (the fork's prompt_chunks).
	knowledge, kept := KbPrompt(chunks, s.tokenBudget)
	keptRaw, keptChunks := raw[:kept], chunks[:kept]
	prompt, err := (prompts.EmbeddedPromptLoader{}).Load("ask_summary")
	if err != nil {
		common.Warn("AskService failed to load prompt", zap.Error(err))
		s.sendOrCancel(out, AskDelta{Kind: AskDeltaError, Value: "prompt configuration error"}, ctx)
		return
	}
	sysPrompt := RenderPrompt(prompt, map[string]interface{}{"knowledge": knowledge})

	messages := []modelModule.Message{
		{Role: "system", Content: sysPrompt},
		{Role: "user", Content: question},
	}
	// Thinking is disabled: summarization does not need reasoning. With
	// thinking enabled, the reasoning (which drafts the summary) streams
	// first, then collapses into a hidden think block, and the provider may
	// emit only a fragment as the visible answer once the reasoning has
	// consumed the output budget.
	genConf := &modelModule.ChatConfig{Temperature: ptrFloat64(DefaultAskTemperature), Thinking: ptrBool(false)}
	if opts.Temperature != nil {
		genConf.Temperature = opts.Temperature
	}
	if opts.TopP != nil {
		genConf.TopP = opts.TopP
	}

	ch, llmErrs, err := llm.ChatStream(ctx, messages, genConf)
	if err != nil {
		common.Warn("AskService LLM stream failed", zap.Error(err))
		s.sendOrCancel(out, AskDelta{Kind: AskDeltaError, Value: llmErrorMessage(err)}, ctx)
		return
	}

	// Phase 3: Stream LLM output with think-tag processing.
	deltas, rawText := StreamThinkTagDelta(ctx, ch, s.minStreamTokens)
	for delta := range deltas {
		switch delta.Kind {
		case ThinkDeltaMarker:
			s.sendOrCancel(out, AskDelta{Kind: AskDeltaMarker, Value: delta.Value}, ctx)
		case ThinkDeltaText:
			s.sendOrCancel(out, AskDelta{Kind: AskDeltaAnswer, Value: delta.Value}, ctx)
		}
	}

	// Surface the real driver error (e.g. a provider 400/401) instead of a
	// generic message when the stream terminated abnormally.
	var llmErr error
	select {
	case llmErr = <-llmErrs:
	case <-ctx.Done():
		return
	}
	if llmErr != nil {
		common.Warn("AskService LLM stream failed", zap.Error(llmErr))
		s.sendOrCancel(out, AskDelta{Kind: AskDeltaError, Value: llmErrorMessage(llmErr)}, ctx)
		return
	}

	// Phase 4: Finalize — citation insertion + reference formatting. The final
	// is the fork form of the raw text (dialog_service.py:5253, last_state.full_text):
	// a reasoning-only answer keeps its think block instead of failing.
	visible := ForkVisibleAnswer(rawText())
	if strings.TrimSpace(visible) == "" {
		common.Warn("AskService LLM stream completed without visible answer")
		s.sendOrCancel(out, AskDelta{Kind: AskDeltaError, Value: "LLM call failed"}, ctx)
		return
	}
	// The fork's decorate_answer (dialog_service.py:5209-5235): citations over
	// the kept chunks, the rebuilt text adopted as it comes back, doc_aggs
	// narrowed to the cited documents, then the API-key hint.
	var cited []int
	if embedding != nil {
		visible, cited = s.insertCitations(ctx, embedding, datasetIDs, visible, keptRaw)
	}
	refs := map[string]interface{}{
		"chunks":   ChunksFormat(keptChunks),
		"doc_aggs": citedDocAggs(result.DocAggs, keptChunks, cited),
	}
	lower := strings.ToLower(visible)
	if strings.Contains(lower, "invalid key") || strings.Contains(lower, "invalid api") {
		visible += apiKeyHint
	}
	s.sendOrCancel(out, AskDelta{Kind: AskDeltaFinal, Value: visible, Message: "success", Refs: refs}, ctx)
}

// insertCitations scores answer against the kept chunks (fork insert_citations
// at 0.7 token / 0.3 vector). The model is loaded, and the chunk vectors
// hydrated, only when a kept chunk carries a vector: retrieval gives
// fork-profile chunks none, and then the score is the token term alone (as the
// fork's, whose retrieval ships empty vectors).
func (s *AskService) insertCitations(ctx context.Context, embedding *AskEmbedding, datasetIDs []string, answer string, kept []map[string]interface{}) (string, []int) {
	var embedder Embedder
	for _, ck := range kept {
		if len(chunkVector(ck)) > 0 {
			embedder = s.hydrateChunkVectors(ctx, embedding, datasetIDs, kept)
			break
		}
	}
	texts := make([]string, len(kept))
	vectors := make([][]float64, len(kept))
	for i, ck := range kept {
		texts[i] = citationTextForChunk(ck)
		vectors[i] = chunkVector(ck)
	}
	return InsertCitations(ctx, scorerOrProcess(s.scorer), answer, texts, embedder, vectors, askCitationTokenWeight, askCitationVectorWeight)
}

// hydrateChunkVectors loads the embedding model and fills the kept chunks'
// vectors from the engine (fork _hydrate_chunk_vectors). The vector field's
// dimension is the model's, measured with one probe encode: a chunk's own
// vector may be a placeholder of another width. Returns nil, and the citations
// score on tokens alone, when the model cannot be loaded or encode.
func (s *AskService) hydrateChunkVectors(ctx context.Context, embedding *AskEmbedding, datasetIDs []string, kept []map[string]interface{}) Embedder {
	embedder, err := embedding.Load(ctx)
	if err != nil {
		common.Warn("Ask citations: embedding model unavailable; scoring on tokens only", zap.Error(err))
		return nil
	}
	probe, err := embedder.Encode(ctx, []string{"x"})
	if err != nil || len(probe) == 0 || len(probe[0]) == 0 {
		common.Warn("Ask citations: embedding probe failed; scoring on tokens only", zap.Error(err))
		return nil
	}
	// HydrateChunkVectors logs its own failure; the citations then score the
	// vectors the chunks already carry.
	_, _ = HydrateChunkVectors(ctx, map[string]interface{}{"chunks": kept}, embedding.TenantIDs, datasetIDs, len(probe[0]), s.docEngine)
	return embedder
}

// citedDocAggs is the fork's recall_docs: the aggregations of the cited
// chunks' documents, or all of them when that leaves none.
func citedDocAggs(aggs []map[string]interface{}, kept []SourcedChunk, cited []int) []map[string]interface{} {
	docs := make(map[string]struct{}, len(cited))
	for _, ci := range cited {
		if ci >= 0 && ci < len(kept) {
			docs[kept[ci].DocID] = struct{}{}
		}
	}
	var out []map[string]interface{}
	for _, agg := range aggs {
		if id, ok := agg["doc_id"].(string); ok {
			if _, hit := docs[id]; hit {
				out = append(out, agg)
			}
		}
	}
	if len(out) == 0 {
		return aggs
	}
	return out
}

func (s *AskService) sendOrCancel(out chan<- AskDelta, d AskDelta, ctx context.Context) {
	select {
	case out <- d:
	case <-ctx.Done():
	}
}

func ptrInt(v int) *int             { return &v }
func ptrFloat64(v float64) *float64 { return &v }
func ptrBool(v bool) *bool          { return &v }
