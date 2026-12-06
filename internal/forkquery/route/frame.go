package route

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"

	"ragflow/internal/forkquery"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/pyvalue"
)

// Worker runs the fork's retrieval core (vision_sidecar/QUERY.md,
// fork-query.v1): one retrieve frame in, its result frame out. An error is the
// lab's transport failure (deadline, crash, protocol error), never a fork answer.
type Worker interface {
	Retrieve(ctx context.Context, frame *RetrieveFrame) (*WorkerResult, error)
}

// ErrMalformedResult reports a worker answer that is not a result frame.
var ErrMalformedResult = errors.New("route: malformed worker answer")

// Caller sends one frame to a query worker and returns its answer frame
// (*worker.Pool).
type Caller interface {
	Call(ctx context.Context, request []byte) ([]byte, error)
}

// PoolWorker is the Worker over the query worker pool.
type PoolWorker struct{ Pool Caller }

var _ Caller = (*worker.Pool)(nil)

func (w PoolWorker) Retrieve(ctx context.Context, frame *RetrieveFrame) (*WorkerResult, error) {
	body, err := json.Marshal(frame)
	if err != nil {
		return nil, err
	}
	answer, err := w.Pool.Call(ctx, body)
	if err != nil {
		return nil, err
	}
	return decodeResult(answer)
}

func decodeResult(answer []byte) (*WorkerResult, error) {
	decoder := json.NewDecoder(bytes.NewReader(answer))
	decoder.DisallowUnknownFields()
	var result WorkerResult
	if err := decoder.Decode(&result); err != nil {
		return nil, ErrMalformedResult
	}
	if _, err := decoder.Token(); err != io.EOF {
		return nil, ErrMalformedResult // trailing data (More misses a leading } or ])
	}
	return &result, nil
}

// Delegations is the read gateway's delegation registry (*forkquery.Registry).
type Delegations interface {
	Register(d forkquery.Delegation) (string, error)
	Refused(token string) []string
	Recheck(ctx context.Context, token string) error
	Release(token string)
}

var _ Delegations = (*forkquery.Registry)(nil)

// RetrieveFrame is the retrieve frame (QUERY.md "retrieve").
type RetrieveFrame struct {
	Type      string      `json:"type"`
	RequestID string      `json:"request_id"`
	Token     string      `json:"token"`
	TenantIDs []string    `json:"tenant_ids"`
	KBs       []FrameKB   `json:"kbs"`
	Documents []string    `json:"documents"`
	Models    FrameModels `json:"models"`
	Params    FrameParams `json:"params"`
	// Legs are the fork evaluation's symbol legs: only on the probe shell
	// (PROBE.md), never on the interactive route.
	Legs *FrameLegs `json:"legs,omitempty"`
}

// FrameLegs is a probe retrieve frame's legs (PROBE.md "retrieve"):
// SymbolDomains nil (null) runs no symbol leg; a list expands the question and
// passes the domains to the alias leg. RetrievalByChildren false skips
// retrieval_by_children, as the fork's job retrievals do.
type FrameLegs struct {
	SymbolDomains       []string `json:"symbol_domains"`
	RetrievalByChildren bool     `json:"retrieval_by_children"`
}

// FrameKB is one delegated dataset row: exactly the columns the core reads.
type FrameKB struct {
	ID           string          `json:"id"`
	TenantID     string          `json:"tenant_id"`
	Status       string          `json:"status"`
	EmbdID       string          `json:"embd_id"`
	TenantEmbdID *string         `json:"tenant_embd_id"`
	Permission   string          `json:"permission"`
	ParserConfig json.RawMessage `json:"parser_config"`
	Name         string          `json:"name"`
	Language     string          `json:"language"`
	Pagerank     int64           `json:"pagerank"`
	// VisionGeneration is the row's vision generation: the core names the
	// dataset's vision collection with it (search.annotate_group_displays and
	// KnowledgebaseService.get_vision_generations).
	VisionGeneration int32 `json:"vision_generation"`
}

// FrameModels are the resolved, credential-free models.
type FrameModels struct {
	Embedding ModelConfig   `json:"embedding"`
	Vision    any           `json:"vision"` // nil, *VisionConfig or VisionLookupError
	Sparse    *SparseConfig `json:"sparse"`
	Rerank    *RerankConfig `json:"rerank"`
}

// VisionConfig is index mode's vision_model_config shape.
type VisionConfig struct {
	Ref              string  `json:"ref"`
	LLMFactory       string  `json:"llm_factory"`
	LLMName          string  `json:"llm_name"`
	ModelType        string  `json:"model_type"`
	APIBase          string  `json:"api_base"`
	MaxTokens        int64   `json:"max_tokens"`
	Profile          *string `json:"profile"`
	RuntimeModelName string  `json:"runtime_model_name"`
}

// VisionLookupError is the fork's vision model lookup failing: the worker
// raises LookupError(text), which the fork swallows into a text-only answer.
type VisionLookupError struct {
	LookupError string `json:"lookup_error"`
}

// SparseConfig is the vision SPLADE model of the first vision dataset.
type SparseConfig struct {
	Mode    string  `json:"mode"`
	ModelID *string `json:"model_id"`
}

// RerankConfig is the rerank model plus Go's declaration that it takes a key.
type RerankConfig struct {
	ModelConfig
	NeedsKey bool `json:"needs_key"`
}

// FrameParams are the route's values after its validation and defaults.
// Integers are Python ints (unbounded) and floats travel in Python's repr.
type FrameParams struct {
	Question                    string       `json:"question"`
	Page                        json.Number  `json:"page"`
	Size                        json.Number  `json:"size"`
	SimilarityThreshold         json.Number  `json:"similarity_threshold"`
	VectorSimilarityWeight      json.Number  `json:"vector_similarity_weight"`
	DocIDs                      []string     `json:"doc_ids"`
	KnnTopK                     json.Number  `json:"knn_top_k"`
	KnnNumCandidates            json.Number  `json:"knn_num_candidates"`
	Highlight                   bool         `json:"highlight"`
	RerankCandidatesCount       *json.Number `json:"rerank_candidates_count"`
	IncludeKnowledgeCompilation bool         `json:"include_knowledge_compilation"`
}

// WorkerResult is the result frame (QUERY.md "result").
type WorkerResult struct {
	Type           string           `json:"type"`
	RequestID      string           `json:"request_id"`
	OK             bool             `json:"ok"`
	Ranks          json.RawMessage  `json:"ranks,omitempty"`
	Error          *ErrorFrame      `json:"error,omitempty"`
	Refused        bool             `json:"refused,omitempty"`
	Boundary       string           `json:"boundary,omitempty"`
	RerankFallback []RerankFallback `json:"rerank_fallback,omitempty"`
}

// RerankFallback is one of the fork's post-fusion rerank fallback WARNINGs of
// the request (RC-21): the rerank failed and the answer kept the fused order.
type RerankFallback struct {
	Kind  string `json:"kind"` // "multimodal" or "cross_encoder"
	Error string `json:"error"`
}

// ErrorFrame is an exception inside the computation: {type, repr, str, code},
// code with its JSON type.
type ErrorFrame struct {
	Type string          `json:"type"`
	Repr string          `json:"repr"`
	Str  string          `json:"str"`
	Code json.RawMessage `json:"code"`
}

// exception is the frame as the route's handlers inspect it.
func (f *ErrorFrame) exception() (*pyExc, error) {
	e := &pyExc{Type: f.Type, Repr: f.Repr, Str: f.Str}
	if len(f.Code) > 0 {
		code, err := pyvalue.JSONLoads(string(f.Code), maxJSONDepth, pyvalue.SurrogateRefuse)
		if err != nil {
			return nil, err
		}
		e.Code = code
	}
	return e, nil
}
