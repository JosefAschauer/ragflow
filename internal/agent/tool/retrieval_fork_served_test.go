package tool

import (
	"context"
	"errors"
	"reflect"
	"testing"

	"ragflow/internal/agent/runtime"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	modelModule "ragflow/internal/entity/models"
	forkretrieval "ragflow/internal/forkquery/retrieval"
	"ragflow/internal/permission"

	"gorm.io/gorm"
)

// recordingForkRetrieval answers res (or err) and records the requests.
type recordingForkRetrieval struct {
	reqs []forkretrieval.Request
	res  *forkretrieval.Result
	err  error
}

func (r *recordingForkRetrieval) Retrieve(_ context.Context, req forkretrieval.Request) (*forkretrieval.Result, error) {
	r.reqs = append(r.reqs, req)
	if r.err != nil {
		return nil, r.err
	}
	return r.res, nil
}

// recordingEngine counts the document engine's searches; any other engine
// call panics.
type recordingEngine struct {
	engine.DocEngine
	searches int
}

func (e *recordingEngine) Search(context.Context, *types.SearchRequest) (*types.SearchResult, error) {
	e.searches++
	return &types.SearchResult{}, nil
}

// spyEnhancer counts every enhancement call.
type spyEnhancer struct{ calls int }

func (s *spyEnhancer) CrossLanguages(context.Context, string, string, []string) (string, error) {
	s.calls++
	return "", nil
}

func (s *spyEnhancer) FilterDocuments(context.Context, map[string]any, string, *modelModule.ChatModel, []string, []string) ([]string, error) {
	s.calls++
	return nil, nil
}

func (s *spyEnhancer) LabelQuestion(context.Context, string, []*entity.Knowledgebase) map[string]float64 {
	s.calls++
	return nil
}

func (s *spyEnhancer) RetrieveByChildren(_ context.Context, chunks []map[string]any, _ []string) []map[string]any {
	s.calls++
	return chunks
}

// forkChunk is a worker chunk with a parent (mom_id) and a document, the shape
// on which parent promotion would read the engine (C-6).
var forkChunk = map[string]any{"chunk_id": "c1", "content_with_weight": "page text",
	"cited_content_with_weight": "cited text", "doc_id": "d1", "docnm_kwd": "doc one", "kb_id": "kb-fork",
	"mom_id": "m1", "similarity": 0.5, "term_similarity": 0.25, "vector_similarity": 0.75}

var errModelReached = errors.New("a model was resolved")

// servedAdapter is an adapter over a recording engine and enhancer whose model
// constructors answer errModelReached.
func servedAdapter(t *testing.T) (*NLPRetrievalAdapter, *recordingEngine, *spyEnhancer, *recordingForkRetrieval) {
	t.Helper()
	eng, enh := &recordingEngine{}, &spyEnhancer{}
	fail := func() error { return errModelReached }
	adapter := NewNLPRetrievalAdapterFromDeps(eng, nil, RetrievalModelConstructors{
		Embedding: func(context.Context, string, string) (*modelModule.EmbeddingModel, error) { return nil, fail() },
		Chat:      func(context.Context, string, string) (*modelModule.ChatModel, error) { return nil, fail() },
		Rerank:    func(context.Context, string, string) (*modelModule.RerankModel, error) { return nil, fail() },
	}, enh)
	fork := &recordingForkRetrieval{res: &forkretrieval.Result{Chunks: []map[string]any{forkChunk}, Total: 1}}
	adapter.SetForkRetrieval(fork)
	return adapter, eng, enh, fork
}

func addPlainDataset(t *testing.T, db *gorm.DB, id string) {
	t.Helper()
	valid := string(entity.StatusValid)
	if err := db.Create(&entity.Knowledgebase{ID: id, TenantID: "tenant-1", Name: id, EmbdID: "embed@x",
		Permission: string(entity.TenantPermissionMe), CreatedBy: "tenant-1", ParserID: string(entity.ParserTypeNaive),
		ParserConfig: entity.JSONMap{}, Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
}

// P1a: a dataset set without a fork profile takes the upstream path; the fork
// retrieval is not called.
func TestAgentPlainSetTakesTheUpstreamPath(t *testing.T) {
	db, _ := forkWorld(t)
	addPlainDataset(t, db, "kb-plain")
	adapter, _, _, fork := servedAdapter(t)
	_, err := adapter.Search(forkCanvasContext(t), db, RetrievalRequest{Query: "q", DatasetIDs: []string{"kb-plain"},
		TenantID: "tenant-1"})
	if !errors.Is(err, errModelReached) || len(fork.reqs) != 0 {
		t.Fatalf("error %v, fork calls %d; want the upstream embedding resolution", err, len(fork.reqs))
	}
}

// P2a: an all-fork set is served by the fork retrieval: the chunks are
// translated from the engine names, no model is resolved, the engine sees no
// search and no enhancement (parent promotion included) runs.
func TestAgentForkSetIsServed(t *testing.T) {
	db, _ := forkWorld(t)
	adapter, eng, enh, fork := servedAdapter(t)
	got, err := adapter.Search(forkCanvasContext(t), db, RetrievalRequest{Query: "q", DatasetIDs: []string{"kb-fork"},
		TenantID: "tenant-1"})
	if err != nil {
		t.Fatal(err)
	}
	want := []RetrievalChunk{{ID: "c1", Content: "page text", CitedContent: "cited text", DocumentID: "d1",
		DocumentName: "doc one", DatasetID: "kb-fork", MomID: "m1", Score: 0.5, TermSimilarity: 0.25, VectorSimilarity: 0.75}}
	if !reflect.DeepEqual(got, want) {
		t.Errorf("chunks %+v\nwant %+v", got, want)
	}
	if len(fork.reqs) != 1 || eng.searches != 0 || enh.calls != 0 {
		t.Errorf("fork calls %d, engine searches %d, enhancer calls %d", len(fork.reqs), eng.searches, enh.calls)
	}
	// The adapter's error is the tool's error, never a fallback to Go retrieval.
	fork.err = &forkretrieval.Error{Refusal: true, Code: forkretrieval.RefuseLexicalOnly, Message: "lab refused lexical_only: x"}
	if _, err := adapter.Search(forkCanvasContext(t), db, RetrievalRequest{Query: "q", DatasetIDs: []string{"kb-fork"},
		TenantID: "tenant-1"}); !errors.Is(err, fork.err) || eng.searches != 0 {
		t.Errorf("error %v, engine searches %d", err, eng.searches)
	}
}

// P3a: without the query workers an all-fork set answers ErrForkRetrieval.
// P4a: a mixed set answers ErrForkMixedRetrieval and is not sent.
func TestAgentForkSetRefusals(t *testing.T) {
	db, adapter := forkWorld(t)
	addPlainDataset(t, db, "kb-plain")
	ctx := forkCanvasContext(t)
	if _, err := adapter.Search(ctx, db, RetrievalRequest{Query: "q", DatasetIDs: []string{"kb-fork"}, TenantID: "tenant-1"}); !errors.Is(err, dao.ErrForkRetrieval) {
		t.Errorf("no adapter: %v", err)
	}
	served, eng, _, fork := servedAdapter(t)
	if _, err := served.Search(ctx, db, RetrievalRequest{Query: "q", DatasetIDs: []string{"kb-fork", "kb-plain"}, TenantID: "tenant-1"}); !errors.Is(err, dao.ErrForkMixedRetrieval) {
		t.Errorf("mixed: %v", err)
	}
	if len(fork.reqs) != 0 || eng.searches != 0 {
		t.Errorf("mixed: fork calls %d, engine searches %d", len(fork.reqs), eng.searches)
	}
}

func f64(v float64) *float64 { return &v }

// P8: the agent's request maps onto the fork request: the keyword weight k is
// sent as the vector weight 1-k (nil sends none), past 0.99 it is the
// keyword-only mode refused by name; TopK defaults to 4*TopN; compiled
// products are excluded by ExcludeCompiled and OnlyOriginalText; DocScope and
// RerankID are forwarded.
func TestAgentForkRequestMapping(t *testing.T) {
	db, _ := forkWorld(t)
	// 1-k in float64 arithmetic, as the adapter computes it.
	weight := func(k float64) *float64 { v := 1 - k; return &v }
	for _, tc := range []struct {
		name    string
		req     RetrievalRequest
		weight  *float64
		lexical bool
	}{
		{"k nil", RetrievalRequest{}, nil, false},
		{"k 0", RetrievalRequest{KeywordsSimilarityWeight: f64(0)}, weight(0), false},
		{"k 0.005", RetrievalRequest{KeywordsSimilarityWeight: f64(0.005)}, weight(0.005), false},
		{"k 0.3", RetrievalRequest{KeywordsSimilarityWeight: f64(0.3)}, weight(0.3), false},
		{"k 0.99", RetrievalRequest{KeywordsSimilarityWeight: f64(0.99)}, weight(0.99), false},
		{"k 0.995", RetrievalRequest{KeywordsSimilarityWeight: f64(0.995)}, nil, true},
		{"k 1", RetrievalRequest{KeywordsSimilarityWeight: f64(1)}, nil, true},
	} {
		adapter, _, _, fork := servedAdapter(t)
		tc.req.Query, tc.req.DatasetIDs, tc.req.TenantID = "q", []string{"kb-fork"}, "tenant-1"
		if _, err := adapter.Search(forkCanvasContext(t), db, tc.req); err != nil {
			t.Fatalf("%s: %v", tc.name, err)
		}
		got := fork.reqs[0]
		if !reflect.DeepEqual(got.VectorWeight, tc.weight) || got.LexicalOnly != tc.lexical {
			t.Errorf("%s: vector weight %v lexical %v, want %v %v", tc.name, deref(got.VectorWeight), got.LexicalOnly,
				deref(tc.weight), tc.lexical)
		}
	}

	adapter, _, _, fork := servedAdapter(t)
	threshold := 0.2
	base := RetrievalRequest{Query: "USER: q", DatasetIDs: []string{"kb-fork"}, TenantID: "tenant-1", TopN: 5,
		SimilarityThreshold: &threshold, RerankID: "tm-rerank", RerankCandidatesCount: 40, DocScope: []string{" d1 ", ""}}
	for _, req := range []RetrievalRequest{base, withTopK(base, 7), withExclude(base), withOriginal(base)} {
		if _, err := adapter.Search(forkCanvasContext(t), db, req); err != nil {
			t.Fatal(err)
		}
	}
	excluded := false
	want := forkretrieval.Request{UserID: "tenant-1", DatasetIDs: []string{"kb-fork"}, Question: "q", Page: 1, PageSize: 5,
		DocumentIDs: []string{"d1"}, TopK: 20, Similarity: &threshold, RerankID: "tm-rerank", RerankCandidates: intPtr(40),
		Highlight: boolPtr(false)}
	if !reflect.DeepEqual(fork.reqs[0], want) {
		t.Errorf("request %+v\nwant %+v", fork.reqs[0], want)
	}
	if fork.reqs[1].TopK != 7 {
		t.Errorf("TopK %d, want the request's 7", fork.reqs[1].TopK)
	}
	for i, name := range map[int]string{2: "ExcludeCompiled", 3: "OnlyOriginalText"} {
		if !reflect.DeepEqual(fork.reqs[i].IncludeCompilation, &excluded) {
			t.Errorf("%s: include_knowledge_compilation %v", name, fork.reqs[i].IncludeCompilation)
		}
	}
	if fork.reqs[0].IncludeCompilation != nil {
		t.Errorf("include_knowledge_compilation sent without a filter")
	}
}

func deref(f *float64) any {
	if f == nil {
		return nil
	}
	return *f
}

func intPtr(n int) *int { return &n }

func withTopK(r RetrievalRequest, k int) RetrievalRequest { r.TopK = k; return r }
func withExclude(r RetrievalRequest) RetrievalRequest     { r.ExcludeCompiled = true; return r }
func withOriginal(r RetrievalRequest) RetrievalRequest    { r.OnlyOriginalText = true; return r }

// P12: the fork request carries the identity the datasets were authorized
// under: the canvas run's sys.user_id (a team member here, not the tenant),
// or the request's user outside a canvas.
func TestAgentForkIdentity(t *testing.T) {
	db, _ := forkWorld(t)
	valid := string(entity.StatusValid)
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-fork").
		Update("permission", string(entity.TenantPermissionTeam)).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.UserTenant{ID: "member", UserID: "member-1", TenantID: "tenant-1", Role: "normal",
		InvitedBy: "tenant-1", Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
	adapter, _, _, fork := servedAdapter(t)
	state := runtime.NewCanvasState("run-fork", "session-fork")
	state.Sys["tenant_id"] = "tenant-1"
	state.Sys["user_id"] = "member-1"
	canvas := runtime.WithState(t.Context(), state)
	plain := permission.WithIdentity(t.Context(), "member-1", "tenant-1")
	for _, ctx := range []context.Context{canvas, plain} {
		if _, err := adapter.Search(ctx, db, RetrievalRequest{Query: "q", DatasetIDs: []string{"kb-fork"}, TenantID: "tenant-1"}); err != nil {
			t.Fatal(err)
		}
	}
	if len(fork.reqs) != 2 || fork.reqs[0].UserID != "member-1" || fork.reqs[1].UserID != "member-1" {
		t.Errorf("requests %+v", fork.reqs)
	}
}

// P14: a reference shows the fork's citation text where the chunk carries one;
// the prompt reads the page text.
func TestAgentReferencesShowTheCitedText(t *testing.T) {
	chunks := []RetrievalChunk{{ID: "c1", Content: "page text", CitedContent: "cited text"}, {ID: "c2", Content: "plain"}}
	refs := referenceChunksFromRetrieval(chunks)
	for i, want := range []string{"cited text", "plain"} {
		if refs[i]["content"] != want || refs[i]["content_with_weight"] != want {
			t.Errorf("reference %d content %v / %v, want %q", i, refs[i]["content"], refs[i]["content_with_weight"], want)
		}
	}
	if prompt := renderChunks(chunks, "q"); prompt != "[ID:c1] page text\n[ID:c2] plain\n" {
		t.Errorf("prompt %q", prompt)
	}
	if got := translateChunk(map[string]any{"cited_content_with_weight": "cited", "content_with_weight": "page"}); got.CitedContent != "cited" || got.Content != "page" {
		t.Errorf("translateChunk %+v", got)
	}
}

// This pin records upstream's inverted agentic modes: agentic_search.go:74-79
// passes the mode weight as the keyword weight, which retrieval_nlp.go maps
// to the vector weight 1-k (and k > 0.99 to no embedding, :464-473), so the
// Go path inverts vector_search and bm25_search too. When agentic_search.go is
// fixed, this pin flips: vector_search served with weight 1.0, bm25_search
// refused lexical_only.
//
// The agentic search tools over a fork set: hybrid_search is served with the
// vector weight 0.7. The tools pass their mode weight as the keyword weight
// (agentic_search.go: vector_search 1.0, bm25_search 0.0), so vector_search
// is the keyword-only mode refused by name and bm25_search is served with the
// vector weight 1.0.
func TestAgenticSearchToolsOverAForkSet(t *testing.T) {
	forkWorld(t)
	adapter, eng, _, fork := servedAdapter(t)
	previous := GetRetrievalService()
	SetRetrievalService(adapter)
	t.Cleanup(func() { SetRetrievalService(previous) })
	for _, mode := range []string{toolHybridSearch, toolVectorSearch, toolBM25Search} {
		if _, err := NewAgenticSearchTool(mode).InvokableRun(forkCanvasContext(t), `{"query":"hello","kb_ids":["kb-fork"]}`); err != nil {
			t.Fatalf("%s: %v", mode, err)
		}
	}
	if len(fork.reqs) != 3 || eng.searches != 0 {
		t.Fatalf("fork calls %d, engine searches %d", len(fork.reqs), eng.searches)
	}
	hybrid := 0.3
	for i, want := range []struct {
		weight  any
		lexical bool
	}{{1 - hybrid, false}, {nil, true}, {1.0, false}} {
		got := fork.reqs[i]
		if deref(got.VectorWeight) != want.weight || got.LexicalOnly != want.lexical ||
			!reflect.DeepEqual(got.IncludeCompilation, boolPtr(false)) {
			t.Errorf("request %d: vector weight %v lexical %v include %v", i, deref(got.VectorWeight), got.LexicalOnly,
				got.IncludeCompilation)
		}
	}
}
