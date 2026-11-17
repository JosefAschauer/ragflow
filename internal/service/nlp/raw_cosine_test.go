package nlp

import (
	"context"
	"math"
	"testing"

	"ragflow/internal/engine/qdrant"
)

// U6 (nlp half): the G3 fixture vectors give the same raw cosines through the
// repository's own cosineSimilarity and RerankStandard as the upstream chunk
// store's KNNScores (pinned by TestChunkStoreKNNScoresRawCosine on the same
// vectors: 1/n, 0.76/n, 0 with n = sqrt(1.04)), and RerankWithKNN passes a
// KNNScores value through as the vector similarity unchanged. One scale on
// both rerank paths.
func TestRawCosineScaleAgreesAcrossRerankPaths(t *testing.T) {
	oldQueryBuilder := globalQueryBuilder
	globalQueryBuilder = NewQueryBuilder()
	defer func() { globalQueryBuilder = oldQueryBuilder }()
	query := []float64{1, 0.2, 0, 0}
	n := math.Sqrt(1.04)
	fixture := []struct {
		id   string
		vec  []float64
		want float64
	}{
		{"g1", []float64{1, 0, 0, 0}, 1 / n},
		{"g3", []float64{0.6, 0.8, 0, 0}, 0.76 / n},
		{"g4", []float64{0, 0, 1, 0}, 0},
	}
	chunks := make([]map[string]interface{}, len(fixture))
	ids := make([]string, len(fixture))
	field := map[string]map[string]interface{}{}
	knn := map[string]float64{}
	for i, f := range fixture {
		if got := cosineSimilarity(query, f.vec); math.Abs(got-f.want) > 1e-12 {
			t.Errorf("cosineSimilarity(%s) = %v; want %v", f.id, got, f.want)
		}
		chunks[i] = map[string]interface{}{"id": f.id, "content_ltks": "x", "q_4_vec": f.vec}
		ids[i] = f.id
		field[f.id] = map[string]interface{}{"content_ltks": "x"}
		knn[f.id] = f.want
	}
	_, _, vsim := RerankStandard(chunks, []string{"x"}, query, "x", 0.3, 0.7, "content_ltks", globalQueryBuilder, nil, "")
	_, _, knnVsim := RerankWithKNN(context.Background(), chunks, ids, field, knn, "x", 0.3, 0.7, "content_ltks", globalQueryBuilder, nil, "")
	for i, f := range fixture {
		if math.Abs(vsim[i]-f.want) > 1e-12 || math.Abs(knnVsim[i]-f.want) > 1e-12 {
			t.Errorf("%s: RerankStandard %v, RerankWithKNN %v; want both %v", f.id, vsim[i], knnVsim[i], f.want)
		}
	}
}

// F1 through the reranker: a qdrant hit whose tag_feas is an object reaches
// the rank-feature score through the engine's GetFields (JSON-encoded), so a
// matching query tag adds a non-zero tag score.
func TestQdrantTagFeasReachTheRerankTagScore(t *testing.T) {
	oldQueryBuilder := globalQueryBuilder
	globalQueryBuilder = NewQueryBuilder()
	defer func() { globalQueryBuilder = oldQueryBuilder }()
	hits := []map[string]interface{}{
		{"id": "a", "content_ltks": "x", "tag_feas": map[string]interface{}{"topic": 3.0}},
		{"id": "b", "content_ltks": "x"},
	}
	field := qdrant.NewDocEngine(nil, nil).GetFields(hits, []string{"content_ltks", "tag_feas"})
	ids := []string{"a", "b"}
	knn := map[string]float64{"a": 0.5, "b": 0.5}
	sim, _, _ := RerankWithKNN(context.Background(), hits, ids, field, knn, "x", 0.3, 0.7, "content_ltks", globalQueryBuilder, map[string]float64{"topic": 1}, "")
	if !(sim[0] > sim[1]) {
		t.Fatalf("sim %v; want the tagged hit scored above the untagged one (tag_feas field %v)", sim, field["a"]["tag_feas"])
	}
}
