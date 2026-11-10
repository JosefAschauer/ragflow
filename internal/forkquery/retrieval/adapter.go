// Package forkretrieval serves the upstream retrieval entries (the agent
// tools, RetrievalTest, SearchDatasets, dify) over fork-profile datasets
// through the fork route's pipeline (route.Shell.Retrieve): an entry that
// classifies its datasets as all fork-profile maps its request here instead of
// running Go retrieval (rebase invariant L42). Values the fork route refuses
// are forwarded so that it refuses them by name; modes the route has no key
// for are refused here, in the same form.
package forkretrieval

import (
	"context"
	"encoding/json"
	"errors"
	"math/big"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/pyvalue"
)

// Retriever is what an entry holds: the Adapter, or nil when the query
// workers are off (the entry then answers dao.ErrForkRetrieval).
type Retriever interface {
	Retrieve(ctx context.Context, req Request) (*Result, error)
}

// Adapter maps an entry's request onto the route's request body and answers
// the route's chunks.
type Adapter struct {
	shell *route.Shell
}

// New is the adapter over the fork route's shell; nil without one.
func New(shell *route.Shell) *Adapter {
	if shell == nil {
		return nil
	}
	return &Adapter{shell: shell}
}

// Request is an entry's retrieval in the fork route's terms. A nil pointer or
// a zero count is not sent, so the route's default applies.
type Request struct {
	// UserID is the identity under which the entry authorized the datasets;
	// the route checks access again under it.
	UserID     string
	DatasetIDs []string
	Question   string
	Page       int
	PageSize   int
	// DocumentIDs are the caller's explicit documents only.
	DocumentIDs        []string
	TopK               int
	KNNNumCandidates   *int
	Similarity         *float64
	VectorWeight       *float64
	RerankCandidates   *int
	RerankID           string
	IncludeCompilation *bool
	Highlight          *bool

	// Refused here: the agent's keyword-only mode (no embedding), a
	// tenant_rerank_id and a knowledge-compilation scope have no route key.
	LexicalOnly      bool
	TenantRerankID   string
	CompilationScope string

	// Forwarded only when set, for the route's named refusal.
	CrossLanguages    []string
	Keyword           bool
	UseKG             bool
	MetaDataFilter    map[string]any
	MetadataCondition map[string]any
}

// Result is the route's success with the engine's key names (chunk_id,
// content_with_weight, doc_id, docnm_kwd, kb_id, ...), the shape of
// nlp.RetrievalResult.
type Result struct {
	Chunks  []map[string]any
	DocAggs []map[string]any
	Total   int64
}

// Error is a refusal or failure of a fork retrieval. Code names an adapter
// refusal ("" for an answer of the route); ForkCode is the route envelope's
// code (102 for every refusal).
type Error struct {
	Refusal  bool
	Code     string
	ForkCode int
	Message  string
}

func (e *Error) Error() string { return e.Message }

// The adapter's refusal names.
const (
	RefuseLexicalOnly      = "lexical_only"
	RefuseTenantRerankID   = "tenant_rerank_id"
	RefuseCompilationScope = "knowledge_compilation_scope"
	RefusePageSize         = "page_size"
)

var refusalReasons = map[string]string{
	RefuseLexicalOnly:      "keyword-only retrieval without an embedding is not served by the query workers",
	RefuseTenantRerankID:   "the rerank model is named by rerank_id in a fork retrieval",
	RefuseCompilationScope: "the knowledge-compilation scope filter is not served by the query workers",
	RefusePageSize:         "the query workers answer at most 100 chunks per page",
}

// maxPageSize is the route's and the worker frame's page bound.
const maxPageSize = 100

func refused(code string) *Error {
	return &Error{Refusal: true, Code: code, ForkCode: 102, Message: "lab refused " + code + ": " + refusalReasons[code]}
}

// Retrieve runs one fork retrieval: an adapter refusal, the route's answer as
// an *Error, or the chunks. The deadline is the earlier of the context's and
// the shell's.
func (a *Adapter) Retrieve(ctx context.Context, req Request) (*Result, error) {
	if a == nil || a.shell == nil {
		return nil, dao.ErrForkRetrieval
	}
	switch {
	case req.LexicalOnly:
		return nil, refused(RefuseLexicalOnly)
	case req.TenantRerankID != "":
		return nil, refused(RefuseTenantRerankID)
	case req.CompilationScope != "":
		return nil, refused(RefuseCompilationScope)
	case req.PageSize > maxPageSize:
		return nil, refused(RefusePageSize)
	}
	payload, err := req.payload()
	if err != nil {
		return nil, err
	}
	deadline := a.shell.Deadline(time.Now())
	if d, ok := ctx.Deadline(); ok && d.Before(deadline) {
		deadline = d
	}
	answer, err := a.shell.Retrieve(ctx, req.UserID, deadline, payload)
	if err != nil {
		var routeErr *route.Error
		if errors.As(err, &routeErr) {
			return nil, &Error{Refusal: routeErr.Refusal, ForkCode: routeErr.Code, Message: routeErr.Message}
		}
		return nil, err
	}
	return &Result{Chunks: answer.Chunks, DocAggs: answer.DocAggs, Total: answer.Total}, nil
}

// payload is the route's request body in decodeBody's value domain: an int is
// a *big.Int (a Go int would be the route's type error, and its silent
// default where it reads a page), lists are []any, objects *pyvalue.Dict.
func (req Request) payload() (*pyvalue.Dict, error) {
	p := pyvalue.NewDict()
	p.Set("dataset_ids", list(req.DatasetIDs))
	p.Set("question", req.Question)
	setInt := func(key string, n int) {
		if n != 0 {
			p.Set(key, big.NewInt(int64(n)))
		}
	}
	setInt("page", req.Page)
	setInt("page_size", req.PageSize)
	if len(req.DocumentIDs) > 0 {
		p.Set("document_ids", list(req.DocumentIDs))
	}
	setInt("knn_top_k", req.TopK)
	if req.KNNNumCandidates != nil {
		p.Set("knn_num_candidates", big.NewInt(int64(*req.KNNNumCandidates)))
	}
	if req.Similarity != nil {
		p.Set("similarity_threshold", *req.Similarity)
	}
	if req.VectorWeight != nil {
		p.Set("vector_similarity_weight", *req.VectorWeight)
	}
	if req.RerankCandidates != nil {
		p.Set("rerank_candidates_count", big.NewInt(int64(*req.RerankCandidates)))
	}
	if req.RerankID != "" {
		p.Set("rerank_id", req.RerankID)
	}
	if req.IncludeCompilation != nil {
		p.Set("include_knowledge_compilation", *req.IncludeCompilation)
	}
	if req.Highlight != nil {
		p.Set("highlight", *req.Highlight)
	}
	if len(req.CrossLanguages) > 0 {
		p.Set("cross_languages", list(req.CrossLanguages))
	}
	if req.Keyword {
		p.Set("keyword", true)
	}
	if req.UseKG {
		p.Set("use_kg", true)
	}
	if method, _ := req.MetaDataFilter["method"].(string); len(req.MetaDataFilter) > 0 && method != "disabled" {
		value, err := pyJSON(req.MetaDataFilter)
		if err != nil {
			return nil, err
		}
		p.Set("meta_data_filter", value)
	}
	// An empty conditions list filters nothing.
	if conditions, _ := req.MetadataCondition["conditions"].([]any); len(conditions) > 0 {
		value, err := pyJSON(req.MetadataCondition)
		if err != nil {
			return nil, err
		}
		p.Set("metadata_condition", value)
	}
	return p, nil
}

func list(values []string) []any {
	out := make([]any, len(values))
	for i, v := range values {
		out[i] = v
	}
	return out
}

// pyJSON is a Go JSON value as the route decodes it.
func pyJSON(v any) (any, error) {
	raw, err := json.Marshal(v)
	if err != nil {
		return nil, err
	}
	return pyvalue.JSONLoads(string(raw), 256, pyvalue.SurrogateRefuse)
}
