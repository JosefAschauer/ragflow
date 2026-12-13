package engine

// The compile store of a dataset is its own upstream ChunkStore collection, for every dataset kind. The view
// below is how compile-side code reaches it on the lab router: the dataset chunk verbs address that collection
// whatever the dataset's profile, with no profile read on the store path. Retrieval routes never use it.

import (
	"context"
	"strings"

	"ragflow/internal/engine/qdrant"
	"ragflow/internal/engine/types"

	"gorm.io/gorm"
)

// CompileStore returns the engine compile-side code uses: on the lab's qdrant router, a view whose dataset chunk
// verbs address the dataset's own ChunkStore collection whatever its profile; any other engine (and nil) as is.
func CompileStore(e DocEngine) DocEngine {
	switch v := e.(type) {
	case *forkQdrantRouter:
		return &compileStoreView{r: v}
	case *compileStoreView:
		return v
	}
	return e
}

// compileStoreView implements no optional interface of the router: it is a plain DocEngine.
type compileStoreView struct{ r *forkQdrantRouter }

var _ DocEngine = (*compileStoreView)(nil)

// onStore reports whether a dataset verb addresses the dataset's ChunkStore collection.
func onStore(baseName, datasetID string) bool {
	return strings.TrimSpace(datasetID) != "" && qdrant.TextCollection(baseName)
}

func (v *compileStoreView) CreateChunkStore(ctx context.Context, baseName, datasetID string, vectorSize int, parserID, language string) error {
	if onStore(baseName, datasetID) {
		return v.r.store.CreateChunkStore(ctx, baseName, datasetID, vectorSize, parserID, language)
	}
	return v.r.CreateChunkStore(ctx, baseName, datasetID, vectorSize, parserID, language)
}

func (v *compileStoreView) InsertChunks(ctx context.Context, chunks []map[string]interface{}, baseName string, datasetID string, language string) ([]string, error) {
	if onStore(baseName, datasetID) {
		return v.r.store.InsertChunks(ctx, chunks, baseName, datasetID, language)
	}
	return v.r.InsertChunks(ctx, chunks, baseName, datasetID, language)
}

func (v *compileStoreView) UpdateChunks(ctx context.Context, condition map[string]interface{}, newValue map[string]interface{}, baseName string, datasetID string) error {
	if onStore(baseName, datasetID) {
		return v.r.store.UpdateChunks(ctx, condition, newValue, baseName, datasetID)
	}
	return v.r.UpdateChunks(ctx, condition, newValue, baseName, datasetID)
}

func (v *compileStoreView) DeleteChunks(ctx context.Context, condition map[string]interface{}, baseName string, datasetID string) (int64, error) {
	if onStore(baseName, datasetID) {
		return v.r.store.DeleteChunks(ctx, condition, baseName, datasetID)
	}
	return v.r.DeleteChunks(ctx, condition, baseName, datasetID)
}

func (v *compileStoreView) DropChunkStore(ctx context.Context, baseName, datasetID string) error {
	if onStore(baseName, datasetID) {
		return v.r.store.DropChunkStore(ctx, baseName, datasetID)
	}
	return v.r.DropChunkStore(ctx, baseName, datasetID)
}

func (v *compileStoreView) ChunkStoreExists(ctx context.Context, baseName, datasetID string) (bool, error) {
	if onStore(baseName, datasetID) {
		return v.r.store.ChunkStoreExists(ctx, baseName, datasetID)
	}
	return v.r.ChunkStoreExists(ctx, baseName, datasetID)
}

// Search reads the store for any scope of a dataset index (fork, upstream or mixed); a request on no dataset
// index stays on the router path.
func (v *compileStoreView) Search(ctx context.Context, req *types.SearchRequest) (*types.SearchResult, error) {
	if req == nil || !searchesDatasetIndex(req.IndexNames) {
		return v.r.Search(ctx, req)
	}
	if len(req.KbIDs) == 0 {
		return nil, ErrSearchWithoutDatasets
	}
	return v.r.store.Search(ctx, req)
}

func (v *compileStoreView) GetChunk(ctx context.Context, baseName, chunkID string, datasetIDs []string) (interface{}, error) {
	if len(datasetIDs) == 0 || !qdrant.TextCollection(baseName) {
		return v.r.GetChunk(ctx, baseName, chunkID, datasetIDs)
	}
	return v.r.store.GetChunk(ctx, baseName, chunkID, datasetIDs)
}

func (v *compileStoreView) KNNScores(ctx context.Context, chunks []map[string]interface{}, queryVector []float64, topK int) (map[string]interface{}, error) {
	return v.r.store.KNNScores(ctx, chunks, queryVector, topK)
}

// RefuseDatasetFeature refuses a feature for the first named dataset: the compile store does not serve the
// keyword-search field set of any dataset kind.
func (v *compileStoreView) RefuseDatasetFeature(_ context.Context, feature DatasetFeature, kbIDs []string) error {
	for _, id := range kbIDs {
		if strings.TrimSpace(id) == "" {
			continue
		}
		return &DatasetFeatureRefusal{Feature: feature, DatasetID: id, Engine: v.r.GetType()}
	}
	return nil
}

// Every other method is the router's.

func (v *compileStoreView) CreateMetadataStore(ctx context.Context, tenantID string) error {
	return v.r.CreateMetadataStore(ctx, tenantID)
}

func (v *compileStoreView) InsertMetadata(ctx context.Context, metadata []map[string]interface{}, tenantID string) ([]string, error) {
	return v.r.InsertMetadata(ctx, metadata, tenantID)
}

func (v *compileStoreView) UpdateMetadata(ctx context.Context, docID string, datasetID string, metaFields map[string]interface{}, tenantID string) error {
	return v.r.UpdateMetadata(ctx, docID, datasetID, metaFields, tenantID)
}

func (v *compileStoreView) DeleteMetadata(ctx context.Context, condition map[string]interface{}, tenantID string) (int64, error) {
	return v.r.DeleteMetadata(ctx, condition, tenantID)
}

func (v *compileStoreView) DeleteMetadataKeys(ctx context.Context, docID string, datasetID string, keys []string, tenantID string) error {
	return v.r.DeleteMetadataKeys(ctx, docID, datasetID, keys, tenantID)
}

func (v *compileStoreView) DropMetadataStore(ctx context.Context, tenantID string) error {
	return v.r.DropMetadataStore(ctx, tenantID)
}

func (v *compileStoreView) MetadataStoreExists(ctx context.Context, tenantID string) (bool, error) {
	return v.r.MetadataStoreExists(ctx, tenantID)
}

func (v *compileStoreView) SearchMetadata(ctx context.Context, req *types.SearchMetadataRequest) (*types.SearchMetadataResult, error) {
	return v.r.SearchMetadata(ctx, req)
}

func (v *compileStoreView) IndexDocument(ctx context.Context, indexName, docID string, doc interface{}) error {
	return v.r.IndexDocument(ctx, indexName, docID, doc)
}

func (v *compileStoreView) DeleteDocument(ctx context.Context, indexName, docID string) error {
	return v.r.DeleteDocument(ctx, indexName, docID)
}

func (v *compileStoreView) BulkIndex(ctx context.Context, indexName string, docs []interface{}) (interface{}, error) {
	return v.r.BulkIndex(ctx, indexName, docs)
}

func (v *compileStoreView) RunSQL(ctx context.Context, sqlText string, format string) ([]map[string]interface{}, error) {
	return v.r.RunSQL(ctx, sqlText, format)
}

func (v *compileStoreView) GetFields(chunks []map[string]interface{}, fields []string) map[string]map[string]interface{} {
	return v.r.GetFields(chunks, fields)
}

func (v *compileStoreView) GetAggregation(chunks []map[string]interface{}, fieldName string) []map[string]interface{} {
	return v.r.GetAggregation(chunks, fieldName)
}

func (v *compileStoreView) GetHighlight(chunks []map[string]interface{}, keywords []string, fieldName string) map[string]string {
	return v.r.GetHighlight(chunks, keywords, fieldName)
}

func (v *compileStoreView) GetChunkIDs(chunks []map[string]interface{}) []string {
	return v.r.GetChunkIDs(chunks)
}

func (v *compileStoreView) GetScores(searchResult map[string]interface{}) map[string]float64 {
	return v.r.GetScores(searchResult)
}

func (v *compileStoreView) Ping(ctx context.Context) error { return v.r.Ping(ctx) }

func (v *compileStoreView) Close() error { return v.r.Close() }

func (v *compileStoreView) GetType() string { return v.r.GetType() }

func (v *compileStoreView) SupportsPageRank() bool { return v.r.SupportsPageRank() }

func (v *compileStoreView) FilterDocIdsByMetaPushdown(ctx context.Context, sqlDB *gorm.DB, kbIDs []string, conditions []map[string]interface{}, logic string) []string {
	return v.r.FilterDocIdsByMetaPushdown(ctx, sqlDB, kbIDs, conditions, logic)
}
