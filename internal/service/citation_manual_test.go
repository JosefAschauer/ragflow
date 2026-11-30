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

//go:build manual

package service

import (
	"reflect"
	"testing"
	"time"

	"ragflow/internal/service/nlp"
	"ragflow/internal/tokenizer"
)

// TestInsertCitationsRealTokensMatchFork is the real-token parity pin (manual
// tier: it needs the analyzer dictionaries). Expected outputs were recorded
// from the fork's insert_citations (vendor rag/nlp/search.py, python3 -B -I in
// the lab api container's fork environment) with its real rag_tokenizer and
// term-weight dealer, zero vectors and weights 0.7 / 0.3: the token term alone.
func TestInsertCitationsRealTokensMatchFork(t *testing.T) {
	if err := tokenizer.Init(&tokenizer.PoolConfig{MinSize: 1, MaxSize: 1, IdleTimeout: 5 * time.Second, AcquireTimeout: 5 * time.Second}); err != nil {
		t.Fatalf("tokenizer.Init: %v", err)
	}
	defer tokenizer.Close()
	// The term-weight dealer reads internal/rag/res (ner.json) relative to the
	// working directory, as the server does from the repository root.
	t.Chdir("../..")
	scorer := citationScorer{qb: nlp.NewQueryBuilder(), tokenize: tokenizer.Tokenize}

	for _, tc := range []struct {
		answer string
		chunks []string
		want   string
		cited  []int
	}{
		{
			answer: "Cold winds bring a fever and a stiff neck in early spring. Sound sleep needs a calm mind.",
			chunks: []string{
				"Sound sleep depends on a calm mind and a regular evening routine.",
				"Cold winds bring a fever and a stiff neck in early spring.",
				"Rivers flood the valley when the snow melts in the mountains.",
			},
			want:  "Cold winds bring a fever and a stiff neck in early spring [ID:1]. Sound sleep needs a calm mind. [ID:0]",
			cited: []int{1, 0},
		},
		{
			answer: "春天的寒风会带来发热和颈部僵硬。安稳的睡眠需要平静的心。",
			chunks: []string{
				"安稳的睡眠取决于平静的心和规律的作息。",
				"春天的寒风会带来发热和颈部僵硬。",
				"山上的雪融化时河水会淹没山谷。",
			},
			want:  "春天的寒风会带来发热和颈部僵硬 [ID:1]。安稳的睡眠需要平静的心 [ID:0]。",
			cited: []int{1, 0},
		},
	} {
		vectors := make([][]float64, len(tc.chunks))
		for i := range vectors {
			vectors[i] = make([]float64, 4)
		}
		got, cited := InsertCitations(t.Context(), scorer, tc.answer, tc.chunks, &fakeEmbedder{vec: make([]float64, 4)}, vectors, 0.7, 0.3)
		if got != tc.want || !reflect.DeepEqual(cited, tc.cited) {
			t.Errorf("InsertCitations(%q) = %q %v, want %q %v", tc.answer, got, cited, tc.want, tc.cited)
		}
	}
}
