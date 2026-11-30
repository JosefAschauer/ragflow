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

	"ragflow/internal/common"
	"ragflow/internal/engine"
	modelModule "ragflow/internal/entity/models"
)

// fixedEmbedDriver embeds every text as vec.
type fixedEmbedDriver struct {
	modelModule.ModelDriver
	vec []float64
}

func (d *fixedEmbedDriver) Embed(_ context.Context, _ *string, req modelModule.EmbedRequest, _ *modelModule.APIConfig, _ *modelModule.EmbeddingConfig, _ *common.ModelUsage) ([]modelModule.EmbeddingData, error) {
	out := make([]modelModule.EmbeddingData, len(req.Texts))
	for i := range out {
		out[i] = modelModule.EmbeddingData{Embedding: append([]float64(nil), d.vec...), Index: i}
	}
	return out, nil
}

// chatDecorate runs decorateAnswer with citations on over chunks for the
// datasets kb-1 (tenant t1), with the given vector_similarity_weight.
func chatDecorate(t *testing.T, eng engine.DocEngine, answer string, chunks []map[string]interface{}, vsw float64) AsyncChatResult {
	t.Helper()
	sc := testCitationScorer()
	s := &ChatPipelineService{citationScorer: &sc, vectorEngine: eng}
	timer, _ := newTimerAndPrompt()
	embModel := &modelModule.EmbeddingModel{ModelDriver: &fixedEmbedDriver{vec: []float64{1, 0}}}
	kbinfos := map[string]interface{}{"chunks": chunks, "doc_aggs": []interface{}{}}
	return s.decorateAnswer(t.Context(), answer, kbinfos, "system prompt", []string{"q"}, 0, timer,
		embModel, vsw, true, nil, "", nil, "t1", []string{"t1"}, []string{"kb-1"}, true)
}

// Chunks with no `vector` key and a vector read that fails: the verbatim
// sentence is still cited, on its tokens (F1: no gate on a chunk dimension).
func TestChatCitesWithoutChunkVectors(t *testing.T) {
	eng := &vectorFetchEngine{engineType: string(engine.EngineElasticsearch), err: errors.New("engine refused the read")}
	chunks := []map[string]interface{}{askChunk("c-sleep", "d-sleep", sleepCalm), askChunk("c-cold", "d-cold", coldWinds)}
	if got := chatDecorate(t, eng, coldWinds, chunks, 0.3).Answer; got != coldWinds+" [ID:1]" {
		t.Fatalf("answer = %q, want the quoted chunk cited", got)
	}
	if len(eng.requests) != 1 {
		t.Fatalf("vector reads = %d, want the failing read attempted once", len(eng.requests))
	}
}

// The vector read names the chat's datasets (fork: dialog.kb_ids).
func TestChatVectorReadNamesTheDatasets(t *testing.T) {
	eng := &vectorFetchEngine{engineType: string(engine.EngineElasticsearch)}
	chatDecorate(t, eng, coldWinds, []map[string]interface{}{askChunk("c-cold", "d-cold", coldWinds)}, 0.3)
	if len(eng.requests) != 1 || !reflect.DeepEqual(eng.requests[0].KbIDs, []string{"kb-1"}) {
		t.Fatalf("vector reads = %d, KbIDs = %v; want one read over [kb-1]", len(eng.requests), eng.requests)
	}
}

// vector_similarity_weight decides between a token match (chunk 0, orthogonal
// vector) and a vector match (chunk 1, no shared tokens): weights 1-vsw / vsw.
func TestChatCitationWeightsFollowTheChat(t *testing.T) {
	newChunks := func() []map[string]interface{} {
		cold := askChunk("c-cold", "d-cold", coldWinds)
		cold["vector"] = []float64{0, 1}
		sleep := askChunk("c-sleep", "d-sleep", sleepCalm)
		sleep["vector"] = []float64{1, 0}
		return []map[string]interface{}{cold, sleep}
	}
	for _, tc := range []struct {
		vsw  float64
		want string
	}{
		{0.1, coldWinds + " [ID:0]"},
		{0.9, coldWinds + " [ID:1]"},
	} {
		eng := &vectorFetchEngine{engineType: string(engine.EngineElasticsearch)}
		if got := chatDecorate(t, eng, coldWinds, newChunks(), tc.vsw).Answer; got != tc.want {
			t.Errorf("vsw %v: answer = %q, want %q", tc.vsw, got, tc.want)
		}
	}
}

// Chat keeps the answer as the model wrote it when nothing is cited (the
// rebuilt text would add a "\n" after the ``` block).
func TestChatKeepsTheAnswerWhenNothingIsCited(t *testing.T) {
	answer := "Unrelated words about rivers." + fencedTail
	eng := &vectorFetchEngine{engineType: string(engine.EngineElasticsearch)}
	if got := chatDecorate(t, eng, answer, []map[string]interface{}{askChunk("c-sleep", "d-sleep", sleepCalm)}, 0.3).Answer; got != answer {
		t.Fatalf("answer = %q, want it unchanged", got)
	}
}
