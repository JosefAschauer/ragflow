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
	"reflect"
	"testing"

	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/tokenizer"
)

// ---- U2: embedding binding (fork _resolve_shared_kb_model_config) ----

func kbRow(id, tenant, embdID string, tenantEmbdID *string) *entity.Knowledgebase {
	return &entity.Knowledgebase{ID: id, TenantID: tenant, EmbdID: embdID, TenantEmbdID: tenantEmbdID}
}

func TestBindAskEmbedding(t *testing.T) {
	tm := func(s string) *string { return &s }
	for _, tc := range []struct {
		name    string
		ids     []string
		kbs     []*entity.Knowledgebase
		want    *askEmbeddingBinding
		wantErr error
	}{
		{name: "no dataset selected", ids: nil, wantErr: errAskNoDataset},
		{name: "selected datasets do not exist", ids: []string{"kb-x"}, wantErr: errAskInvalidDataset},
		{
			name:    "two tenant model ids, same base model",
			ids:     []string{"kb-1", "kb-2"},
			kbs:     []*entity.Knowledgebase{kbRow("kb-1", "t1", "bge@a", tm("tm-1")), kbRow("kb-2", "t1", "bge@a", tm("tm-2"))},
			wantErr: errAskMixedEmbedding,
		},
		{
			name: "one tenant model id wins over differing names",
			ids:  []string{"kb-1", "kb-2"},
			kbs:  []*entity.Knowledgebase{kbRow("kb-1", "t1", "bge@a", tm("tm-1")), kbRow("kb-2", "t1", "other@b", nil)},
			want: &askEmbeddingBinding{ownerTenantID: "t1", modelRef: "tm-1", tenantIDs: []string{"t1"}},
		},
		{
			name:    "no tenant model id, two names",
			ids:     []string{"kb-1", "kb-2"},
			kbs:     []*entity.Knowledgebase{kbRow("kb-1", "t1", "bge@a", nil), kbRow("kb-2", "t1", "other@b", tm(""))},
			wantErr: errAskMixedEmbedding,
		},
		{
			name: "legacy name only",
			ids:  []string{"kb-1"},
			kbs:  []*entity.Knowledgebase{kbRow("kb-1", "t1", "bge@a", nil)},
			want: &askEmbeddingBinding{ownerTenantID: "t1", modelRef: "bge@a", tenantIDs: []string{"t1"}},
		},
		{
			name:    "nothing set",
			ids:     []string{"kb-1"},
			kbs:     []*entity.Knowledgebase{kbRow("kb-1", "t1", "", nil)},
			wantErr: errAskEmbeddingAbsent,
		},
		{
			// Rows come back in any order; the request order names the owner
			// and the tenant order.
			name: "request order decides",
			ids:  []string{"kb-2", "kb-1"},
			kbs:  []*entity.Knowledgebase{kbRow("kb-1", "t1", "bge@a", nil), kbRow("kb-2", "t2", "bge@a", nil)},
			want: &askEmbeddingBinding{ownerTenantID: "t2", modelRef: "bge@a", tenantIDs: []string{"t2", "t1"}},
		},
	} {
		t.Run(tc.name, func(t *testing.T) {
			got, err := bindAskEmbedding(tc.ids, tc.kbs)
			if !errors.Is(err, tc.wantErr) || !reflect.DeepEqual(got, tc.want) {
				t.Fatalf("bindAskEmbedding = %+v, %v; want %+v, %v", got, err, tc.want, tc.wantErr)
			}
		})
	}
}

// ---- U2: Ask finalisation ----

// countingRetriever records the retrieval calls.
type countingRetriever struct {
	result *RetrievalTestResponse
	calls  int
}

func (r *countingRetriever) RetrievalTest(context.Context, *RetrievalTestRequest) (*RetrievalTestResponse, error) {
	r.calls++
	return r.result, nil
}

// vectorFetchEngine answers FetchChunkVectors' id search with the vectors it
// holds and records the requests.
type vectorFetchEngine struct {
	engine.DocEngine
	engineType string
	vectors    map[string][]float64
	err        error
	requests   []*types.SearchRequest
}

func (e *vectorFetchEngine) GetType() string { return e.engineType }

func (e *vectorFetchEngine) Search(_ context.Context, req *types.SearchRequest) (*types.SearchResult, error) {
	e.requests = append(e.requests, req)
	if e.err != nil {
		return nil, e.err
	}
	field := req.SelectFields[len(req.SelectFields)-1]
	var chunks []map[string]interface{}
	for id, v := range e.vectors {
		chunks = append(chunks, map[string]interface{}{"id": id, field: v})
	}
	return &types.SearchResult{Chunks: chunks}, nil
}

// askChunk is a retrieved chunk of doc docID with page text text.
func askChunk(id, docID, text string) map[string]interface{} {
	return map[string]interface{}{"chunk_id": id, "doc_id": docID, "docnm_kwd": docID + ".txt", "content_with_weight": text}
}

func askAggs(docIDs ...string) []map[string]interface{} {
	out := make([]map[string]interface{}, len(docIDs))
	for i, id := range docIDs {
		out[i] = map[string]interface{}{"doc_id": id, "doc_name": id + ".txt", "count": 1}
	}
	return out
}

// askBinding is a resolver over datasets with tenant t1 whose model is emb; it
// counts the model loads.
type askBinding struct {
	emb   Embedder
	err   error
	loads int
}

func (b *askBinding) resolve(context.Context, []string) (*AskEmbedding, error) {
	return &AskEmbedding{TenantIDs: []string{"t1"}, Load: func(context.Context) (Embedder, error) {
		b.loads++
		return b.emb, b.err
	}}, nil
}

// askFinal runs Ask over chunks with the LLM replying answer and returns the
// final delta.
func askFinal(t *testing.T, svc *AskService, answer string) AskDelta {
	t.Helper()
	sc := testCitationScorer()
	svc.scorer = &sc
	deltas := collect(svc.Stream(t.Context(), &fakeStreamLLM{chunks: []string{answer}}, "q", []string{"kb-1"}))
	last := deltas[len(deltas)-1]
	if last.Kind != AskDeltaFinal {
		t.Fatalf("last delta = %+v, want the final", last)
	}
	return last
}

func refChunkIDs(t *testing.T, d AskDelta) []string {
	t.Helper()
	refs := d.Refs.(map[string]interface{})
	var ids []string
	for _, ck := range refs["chunks"].([]map[string]interface{}) {
		ids = append(ids, ck["id"].(string))
	}
	return ids
}

func refDocIDs(t *testing.T, d AskDelta) []string {
	t.Helper()
	refs := d.Refs.(map[string]interface{})
	var ids []string
	for _, agg := range refs["doc_aggs"].([]map[string]interface{}) {
		ids = append(ids, agg["doc_id"].(string))
	}
	return ids
}

// The fork-profile shape: chunks carry no vector. The quoted chunk is cited on
// tokens, the model is never loaded, and doc_aggs narrows to the cited document.
func TestAskCitesTheQuotedChunk(t *testing.T) {
	ret := &countingRetriever{result: &RetrievalTestResponse{
		Chunks:  []map[string]interface{}{askChunk("c-sleep", "d-sleep", sleepCalm), askChunk("c-cold", "d-cold", coldWinds)},
		DocAggs: askAggs("d-sleep", "d-cold"),
	}}
	binding := &askBinding{emb: &fakeEmbedder{vec: []float64{1, 0}}}
	svc := NewAskService(ret, binding.resolve, 0, 0)
	svc.docEngine = &vectorFetchEngine{engineType: string(engine.EngineElasticsearch)}
	final := askFinal(t, svc, coldWinds)
	if final.Value != coldWinds+" [ID:1]" {
		t.Fatalf("final = %q, want the quoted chunk cited", final.Value)
	}
	if binding.loads != 0 {
		t.Errorf("model loaded %d times; chunks without vectors score on tokens", binding.loads)
	}
	if docs := refDocIDs(t, final); !reflect.DeepEqual(docs, []string{"d-cold"}) {
		t.Errorf("doc_aggs = %v, want the cited document", docs)
	}
}

// A budget that keeps one of two chunks: the dropped chunk is the quoted one,
// so nothing is cited, the reference is the kept chunk, doc_aggs stays whole.
func TestAskCitesOnlyKeptChunks(t *testing.T) {
	kept := askChunk("c-sleep", "d-sleep", sleepCalm)
	ret := &countingRetriever{result: &RetrievalTestResponse{
		Chunks:  []map[string]interface{}{kept, askChunk("c-cold", "d-cold", coldWinds)},
		DocAggs: askAggs("d-sleep", "d-cold"),
	}}
	entry := tokenizer.NumTokensFromString(formatChunkEntry(NewSourcedChunks([]map[string]interface{}{kept})[0], 0))
	budget := int(float64(entry+1) / 0.97)
	final := askFinal(t, NewAskService(ret, (&askBinding{}).resolve, budget, 0), coldWinds)
	if final.Value != coldWinds {
		t.Fatalf("final = %q, want no marker for a chunk the prompt dropped", final.Value)
	}
	if ids := refChunkIDs(t, final); !reflect.DeepEqual(ids, []string{"c-sleep"}) {
		t.Errorf("reference chunks = %v, want the kept chunk only", ids)
	}
	if docs := refDocIDs(t, final); !reflect.DeepEqual(docs, []string{"d-sleep", "d-cold"}) {
		t.Errorf("doc_aggs = %v, want all when none is cited", docs)
	}
}

// A nil map in the retrieval keeps marker k and reference k on the same chunk.
func TestAskNilChunkKeepsPositions(t *testing.T) {
	ret := &countingRetriever{result: &RetrievalTestResponse{
		Chunks:  []map[string]interface{}{nil, askChunk("c-sleep", "d-sleep", sleepCalm), askChunk("c-cold", "d-cold", coldWinds)},
		DocAggs: askAggs("d-sleep", "d-cold"),
	}}
	final := askFinal(t, NewAskService(ret, (&askBinding{}).resolve, 0, 0), coldWinds)
	if final.Value != coldWinds+" [ID:1]" {
		t.Fatalf("final = %q, want [ID:1]", final.Value)
	}
	if ids := refChunkIDs(t, final); len(ids) != 2 || ids[1] != "c-cold" {
		t.Errorf("reference chunks = %v, want c-cold at position 1", ids)
	}
}

// Ask adopts the rebuilt text even when nothing is cited (fork: the "\n" after
// a ``` block).
func TestAskAdoptsTheRebuiltText(t *testing.T) {
	ret := &countingRetriever{result: &RetrievalTestResponse{
		Chunks: []map[string]interface{}{askChunk("c-sleep", "d-sleep", sleepCalm)},
	}}
	answer := "Unrelated words about rivers." + fencedTail
	final := askFinal(t, NewAskService(ret, (&askBinding{}).resolve, 0, 0), answer)
	if final.Value != answer+"\n" {
		t.Fatalf("final = %q, want the rebuilt text", final.Value)
	}
}

// Without a resolver (no embedding binding) Ask inserts no markers.
func TestAskWithoutResolverInsertsNoMarkers(t *testing.T) {
	ret := &countingRetriever{result: &RetrievalTestResponse{
		Chunks: []map[string]interface{}{askChunk("c-cold", "d-cold", coldWinds)},
	}}
	if final := askFinal(t, NewAskService(ret, nil, 0, 0), coldWinds); final.Value != coldWinds {
		t.Fatalf("final = %q, want the answer as given", final.Value)
	}
}

// The final answer reporting a rejected key carries the hint (fork :5233,
// case-insensitive).
func TestAskAppendsTheAPIKeyHint(t *testing.T) {
	ret := &countingRetriever{result: &RetrievalTestResponse{
		Chunks: []map[string]interface{}{askChunk("c-sleep", "d-sleep", sleepCalm)},
	}}
	answer := "The provider said: Invalid API key"
	if final := askFinal(t, NewAskService(ret, nil, 0, 0), answer); final.Value != answer+apiKeyHint {
		t.Fatalf("final = %q, want the API-key hint appended", final.Value)
	}
}

// A binding refusal is one error delta, sent before retrieval, without the
// "**ERROR**: " prefix the SSE frame adds.
func TestAskRefusesTheBindingBeforeRetrieval(t *testing.T) {
	ret := &countingRetriever{result: &RetrievalTestResponse{Chunks: []map[string]interface{}{askChunk("c", "d", coldWinds)}}}
	refuse := func(context.Context, []string) (*AskEmbedding, error) { return nil, errAskMixedEmbedding }
	deltas := collect(NewAskService(ret, refuse, 0, 0).Stream(t.Context(), &fakeStreamLLM{chunks: []string{"x"}}, "q", []string{"kb-1", "kb-2"}))
	if len(deltas) != 1 || deltas[0].Kind != AskDeltaError || deltas[0].Value != "Knowledge bases use different embedding models." {
		t.Fatalf("deltas = %+v, want one unprefixed error", deltas)
	}
	if ret.calls != 0 {
		t.Errorf("retrieval ran %d times before the refusal", ret.calls)
	}
}

// A kept chunk carrying a vector loads the model and hydrates the kept chunks
// from the datasets' indexes, with the vector field named by the model's
// dimension, not by the chunk's placeholder width (N8).
func TestAskHydratesWhenAChunkCarriesAVector(t *testing.T) {
	cold := askChunk("c-cold", "d-cold", coldWinds)
	cold["vector"] = []float64{0, 0, 0, 0}
	ret := &countingRetriever{result: &RetrievalTestResponse{
		Chunks: []map[string]interface{}{askChunk("c-sleep", "d-sleep", sleepCalm), cold},
	}}
	binding := &askBinding{emb: &fakeEmbedder{vec: []float64{1, 0}}}
	eng := &vectorFetchEngine{engineType: string(engine.EngineElasticsearch), vectors: map[string][]float64{"c-cold": {1, 0}}}
	svc := NewAskService(ret, binding.resolve, 0, 0)
	svc.docEngine = eng
	final := askFinal(t, svc, coldWinds)
	if binding.loads != 1 || len(eng.requests) != 1 {
		t.Fatalf("loads=%d searches=%d, want one model load and one vector read", binding.loads, len(eng.requests))
	}
	req := eng.requests[0]
	if !reflect.DeepEqual(req.KbIDs, []string{"kb-1"}) || !reflect.DeepEqual(req.SelectFields, []string{"id", "q_2_vec"}) {
		t.Errorf("vector read KbIDs=%v fields=%v, want [kb-1] and q_2_vec", req.KbIDs, req.SelectFields)
	}
	if !reflect.DeepEqual(req.Filter["id"], []string{"c-sleep", "c-cold"}) {
		t.Errorf("vector read ids = %v, want the kept chunks", req.Filter["id"])
	}
	if final.Value != coldWinds+" [ID:1]" {
		t.Errorf("final = %q, want [ID:1]", final.Value)
	}
}

// Ask scores at the fork's 0.7 token / 0.3 vector: a token match (chunk 0,
// orthogonal vector) beats a vector match (chunk 1, no shared tokens).
func TestAskScoresAtTheForkWeights(t *testing.T) {
	cold := askChunk("c-cold", "d-cold", coldWinds)
	cold["vector"] = []float64{0, 1}
	sleep := askChunk("c-sleep", "d-sleep", sleepCalm)
	sleep["vector"] = []float64{1, 0}
	ret := &countingRetriever{result: &RetrievalTestResponse{Chunks: []map[string]interface{}{cold, sleep}}}
	svc := NewAskService(ret, (&askBinding{emb: &fakeEmbedder{vec: []float64{1, 0}}}).resolve, 0, 0)
	svc.docEngine = &vectorFetchEngine{engineType: string(engine.EngineElasticsearch)}
	if final := askFinal(t, svc, coldWinds); final.Value != coldWinds+" [ID:0]" {
		t.Fatalf("final = %q, want the token match cited", final.Value)
	}
}

// A model that cannot be loaded leaves the token term: the quote is still cited.
func TestAskModelFailureScoresTokens(t *testing.T) {
	cold := askChunk("c-cold", "d-cold", coldWinds)
	cold["vector"] = []float64{0.5, 0.5}
	ret := &countingRetriever{result: &RetrievalTestResponse{
		Chunks: []map[string]interface{}{askChunk("c-sleep", "d-sleep", sleepCalm), cold},
	}}
	binding := &askBinding{err: errors.New("model not found")}
	final := askFinal(t, NewAskService(ret, binding.resolve, 0, 0), coldWinds)
	if binding.loads != 1 || final.Value != coldWinds+" [ID:1]" {
		t.Fatalf("loads=%d final=%q, want one load attempt and the quote cited on tokens", binding.loads, final.Value)
	}
}

// doc_aggs: the cited documents' aggregations, all of them when that is empty.
func TestCitedDocAggs(t *testing.T) {
	kept := NewSourcedChunks([]map[string]interface{}{askChunk("c0", "d0", "a"), askChunk("c1", "d-gone", "b")})
	aggs := askAggs("d0", "d1")
	for name, tc := range map[string]struct {
		cited []int
		want  []string
	}{
		"cited document":        {[]int{0}, []string{"d0"}},
		"none cited":            {nil, []string{"d0", "d1"}},
		"cited but not in aggs": {[]int{1}, []string{"d0", "d1"}},
	} {
		var got []string
		for _, agg := range citedDocAggs(aggs, kept, tc.cited) {
			got = append(got, agg["doc_id"].(string))
		}
		if !reflect.DeepEqual(got, tc.want) {
			t.Errorf("%s: doc_aggs = %v, want %v", name, got, tc.want)
		}
	}
}

// HydrateChunkVectors reads the vectors of the chunks that carry none with
// signal, on every engine: Go retrieval leaves zero vectors on Infinity,
// OceanBase and SereneDB too (nlp/retrieval.go:410-415). A chunk whose vector
// has signal is never re-read, so hydration costs nothing where vectors arrive.
func TestHydrateChunkVectorsReadsOnlyChunksWithoutSignal(t *testing.T) {
	for _, engineType := range []engine.EngineType{engine.EngineInfinity, engine.EngineOceanBase, engine.EngineSereneDB, engine.EngineElasticsearch} {
		withSignal := askChunk("c-signal", "d0", "a")
		withSignal["vector"] = []float64{1, 0}
		placeholder := askChunk("c-zero", "d0", "b")
		placeholder["vector"] = []float64{0, 0}
		eng := &vectorFetchEngine{engineType: string(engineType)}
		kbinfos := map[string]interface{}{"chunks": []map[string]interface{}{withSignal, placeholder, askChunk("c-none", "d0", "c")}}
		if _, err := HydrateChunkVectors(t.Context(), kbinfos, []string{"t1"}, []string{"kb-1"}, 2, eng); err != nil {
			t.Fatalf("%s: %v", engineType, err)
		}
		if len(eng.requests) != 1 || !reflect.DeepEqual(eng.requests[0].Filter["id"], []string{"c-zero", "c-none"}) {
			t.Errorf("%s: vector reads %+v, want one read of c-zero and c-none", engineType, eng.requests)
		}

		eng = &vectorFetchEngine{engineType: string(engineType)}
		allSignal := map[string]interface{}{"chunks": []map[string]interface{}{withSignal}}
		if _, err := HydrateChunkVectors(t.Context(), allSignal, []string{"t1"}, []string{"kb-1"}, 2, eng); err != nil || len(eng.requests) != 0 {
			t.Errorf("%s: %d vector reads (err %v), want none when every chunk has a vector", engineType, len(eng.requests), err)
		}
	}
}

// Two chunks with the same text tie on tokens; only the hydrated vectors pick
// the winner, so the citation follows the vector read.
func TestAskCitesByTheHydratedVector(t *testing.T) {
	a := askChunk("c-a", "d-a", coldWinds)
	a["vector"] = []float64{0, 0, 0, 0}
	b := askChunk("c-b", "d-b", coldWinds)
	b["vector"] = []float64{0, 0, 0, 0}
	ret := &countingRetriever{result: &RetrievalTestResponse{Chunks: []map[string]interface{}{a, b}}}
	svc := NewAskService(ret, (&askBinding{emb: &fakeEmbedder{vec: []float64{1, 0}}}).resolve, 0, 0)
	svc.docEngine = &vectorFetchEngine{engineType: string(engine.EngineElasticsearch),
		vectors: map[string][]float64{"c-a": {0, 1}, "c-b": {1, 0}}}
	if final := askFinal(t, svc, coldWinds); final.Value != coldWinds+" [ID:1]" {
		t.Fatalf("final = %q, want the chunk whose hydrated vector matches", final.Value)
	}
}
