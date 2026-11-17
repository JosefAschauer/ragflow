package engine

import (
	"context"
	"errors"
	"fmt"

	"ragflow/internal/engine/types"
)

// ErrChunkStoreNotBuilt refuses every upstream-dataset call in a build that
// does not carry qdrant.ChunkStore.
var ErrChunkStoreNotBuilt = errors.New("upstream datasets are not served by this build's qdrant engine (qdrant.ChunkStore is not built in)")

// pendingChunkStore is the router's upstream surface in a build without
// qdrant.ChunkStore: it refuses every call by name and creates nothing.
type pendingChunkStore struct{}

var _ upstreamChunkStore = pendingChunkStore{}

func refusePending(method, datasetID string) error {
	return fmt.Errorf("%w: %s, dataset %s", ErrChunkStoreNotBuilt, method, datasetID)
}

func (pendingChunkStore) CreateChunkStore(_ context.Context, _, datasetID string, _ int, _, _ string) error {
	return refusePending("CreateChunkStore", datasetID)
}

func (pendingChunkStore) InsertChunks(_ context.Context, _ []map[string]interface{}, _ string, datasetID string, _ string) ([]string, error) {
	return nil, refusePending("InsertChunks", datasetID)
}

func (pendingChunkStore) UpdateChunks(_ context.Context, _, _ map[string]interface{}, _ string, datasetID string) error {
	return refusePending("UpdateChunks", datasetID)
}

func (pendingChunkStore) DeleteChunks(_ context.Context, _ map[string]interface{}, _ string, datasetID string) (int64, error) {
	return 0, refusePending("DeleteChunks", datasetID)
}

func (pendingChunkStore) Search(_ context.Context, req *types.SearchRequest) (*types.SearchResult, error) {
	return nil, refusePending("Search", fmt.Sprint(req.KbIDs))
}

func (pendingChunkStore) GetChunk(_ context.Context, _, _ string, datasetIDs []string) (interface{}, error) {
	return nil, refusePending("GetChunk", fmt.Sprint(datasetIDs))
}

func (pendingChunkStore) DropChunkStore(_ context.Context, _, datasetID string) error {
	return refusePending("DropChunkStore", datasetID)
}

func (pendingChunkStore) ChunkStoreExists(_ context.Context, _, datasetID string) (bool, error) {
	return false, refusePending("ChunkStoreExists", datasetID)
}

func (pendingChunkStore) KNNScores(context.Context, []map[string]interface{}, []float64, int) (map[string]interface{}, error) {
	return nil, refusePending("KNNScores", "")
}
