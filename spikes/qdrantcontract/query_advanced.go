package qdrantcontract

import (
	"context"
	"reflect"
	"strings"
)

func maxInt(values ...int) int {
	max := 0
	for _, v := range values {
		if v > max {
			max = v
		}
	}
	return max
}

// QueryHybrid emits the same Qdrant dense+sparse RRF primitive as Python.
// Product-level candidate fusion, reranking and citations remain Python-owned.
func (c *Client) QueryHybrid(ctx context.Context, collection string, dense, sparse Query) ([]Hit, error) {
	if strings.HasSuffix(collection, "_vision") || dense.Using != DenseVector || len(dense.Dense) == 0 || sparse.Sparse == nil || sparse.Using != SparseVectorName || len(sparse.Sparse.Indices) != len(sparse.Sparse.Values) {
		return nil, ErrUnsupported
	}
	if !reflect.DeepEqual(dense.DatasetIDs, sparse.DatasetIDs) || dense.DocID != sparse.DocID || !reflect.DeepEqual(dense.AdditionalFilter, sparse.AdditionalFilter) || !validDatasetIDs(dense.DatasetIDs) || dense.Limit <= 0 || dense.Offset < 0 {
		return nil, ErrScope
	}
	filter := queryFilter(collection, dense)
	prefetch := []any{
		map[string]any{"query": wireVector(dense.Dense), "using": DenseVector, "filter": filter, "limit": maxInt(dense.Limit+dense.Offset, dense.TopN, 1)},
		map[string]any{"query": sparse.Sparse, "using": sparse.Using, "filter": filter, "limit": maxInt(dense.Limit+dense.Offset, sparse.TopN, 1)},
	}
	if dense.PrefetchScoreThreshold != nil {
		prefetch[0].(map[string]any)["score_threshold"] = *dense.PrefetchScoreThreshold
	}
	body := map[string]any{"prefetch": prefetch, "query": map[string]any{"fusion": "rrf"}, "limit": dense.Limit, "filter": filter, "with_payload": true, "with_vector": vectorSelectorIf(dense.WithVectors, DenseVector)}
	if dense.Offset > 0 {
		body["offset"] = dense.Offset
	}
	return c.runQuery(ctx, collection, dense, body)
}

// QueryVisionCascade sends Python's optional global -> pooled -> MaxSim
// prefetch and optional sparse candidate branch to Qdrant. It does not fuse
// text and vision results or change application ranking weights.
func (c *Client) QueryVisionCascade(ctx context.Context, collection string, q Query) ([]Hit, error) {
	if !strings.HasSuffix(collection, "_vision") || (q.Using != VisionLateVector && q.Using != VisionDenseVector) || len(q.Multi) == 0 {
		return nil, ErrUnsupported
	}
	if !validDatasetIDs(q.DatasetIDs) || q.Limit <= 0 || q.Offset < 0 {
		return nil, ErrScope
	}
	if (len(q.PrefetchDense) > 0 && len(q.PrefetchMulti) > 0) || (len(q.GlobalVector) > 0 && len(q.PrefetchMulti) == 0) {
		return nil, ErrUnsupported
	}
	filter := queryFilter(collection, q)
	stageLimit := maxInt(q.Limit+q.Offset, q.PrefetchTopN, 1)
	prefetch := []any{}
	if len(q.PrefetchDense) > 0 {
		if q.PrefetchUsing != "" && q.PrefetchUsing != VisionGlobalVector {
			return nil, ErrUnsupported
		}
		stage := map[string]any{"query": wireVector(q.PrefetchDense), "using": VisionGlobalVector, "filter": filter, "limit": stageLimit}
		if q.PrefetchScoreThreshold != nil {
			stage["score_threshold"] = *q.PrefetchScoreThreshold
		}
		prefetch = append(prefetch, stage)
	} else if len(q.PrefetchMulti) > 0 {
		if q.PrefetchUsing != VisionDenseVector && q.PrefetchUsing != VisionLateVector {
			return nil, ErrUnsupported
		}
		stage := map[string]any{"query": wireVector(q.PrefetchMulti), "using": q.PrefetchUsing, "filter": filter, "limit": stageLimit}
		if len(q.GlobalVector) > 0 {
			globalK := q.GlobalPrefetchK
			if globalK <= 0 {
				globalK = 512
			}
			stage["prefetch"] = map[string]any{"query": wireVector(q.GlobalVector), "using": VisionGlobalVector, "filter": filter, "limit": maxInt(globalK, stageLimit)}
		}
		prefetch = append(prefetch, stage)
	}
	if q.SparsePrefetch != nil {
		if len(q.SparsePrefetch.Indices) != len(q.SparsePrefetch.Values) || (q.SparseUsing != "" && q.SparseUsing != SparseVectorName) {
			return nil, ErrUnsupported
		}
		prefetch = append(prefetch, map[string]any{"query": q.SparsePrefetch, "using": SparseVectorName, "filter": filter, "limit": maxInt(q.Limit+q.Offset, q.SparsePrefetchTopN, 1)})
	}
	body := map[string]any{"query": wireVector(q.Multi), "using": q.Using, "filter": filter, "limit": q.Limit, "with_payload": true, "with_vector": vectorSelectorIf(q.WithVectors, q.Using)}
	if len(prefetch) > 0 {
		body["prefetch"] = prefetch
	}
	if q.Offset > 0 {
		body["offset"] = q.Offset
	}
	if q.ScoreThreshold != nil && *q.ScoreThreshold > 0 {
		body["score_threshold"] = *q.ScoreThreshold
	}
	if q.Rescore {
		oversampling := q.Oversampling
		if oversampling <= 0 {
			oversampling = 2
		}
		body["params"] = map[string]any{"quantization": map[string]any{"rescore": true, "oversampling": oversampling}}
	}
	return c.runQuery(ctx, collection, q, body)
}
