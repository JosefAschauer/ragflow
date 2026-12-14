package engine

import (
	"context"
	"errors"
	"fmt"
	"strings"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/engine/types"
	"ragflow/internal/forkmode"
	"ragflow/internal/forkprofile"

	"gorm.io/gorm"
)

// upstreamChunkStore is the upstream dataset surface on qdrant
// (qdrant.ChunkStore): one collection per dataset without a fork profile.
type upstreamChunkStore interface {
	CreateChunkStore(ctx context.Context, baseName, datasetID string, vectorSize int, parserID, language string) error
	InsertChunks(ctx context.Context, chunks []map[string]interface{}, baseName string, datasetID string, language string) ([]string, error)
	UpdateChunks(ctx context.Context, condition map[string]interface{}, newValue map[string]interface{}, baseName string, datasetID string) error
	DeleteChunks(ctx context.Context, condition map[string]interface{}, baseName string, datasetID string) (int64, error)
	Search(ctx context.Context, req *types.SearchRequest) (*types.SearchResult, error)
	GetChunk(ctx context.Context, baseName, chunkID string, datasetIDs []string) (interface{}, error)
	DropChunkStore(ctx context.Context, baseName, datasetID string) error
	ChunkStoreExists(ctx context.Context, baseName, datasetID string) (bool, error)
	KNNScores(ctx context.Context, chunks []map[string]interface{}, queryVector []float64, topK int) (map[string]interface{}, error)
}

// forkQdrantRouter is the qdrant engine of the lab: per call it asks the fork
// predicate (forkprofile) which surface owns the dataset. A fork-profile
// dataset keeps the bounded engine (*qdrant.DocEngine, its collections written
// by the vision sidecar); a dataset without one is served by the upstream
// chunk store. Both are named fields and every method is written out, so a
// DocEngine method without a routing rule does not compile and no optional
// interface of the bounded engine is promoted without its gate.
type forkQdrantRouter struct {
	bounded *qdrant.DocEngine
	store   upstreamChunkStore
	// db returns the database the predicate and the knowledgebase-row check
	// read; it is read per call, as dao.DB is set after the engine starts.
	db func() *gorm.DB
}

var (
	_ DocEngine          = (*forkQdrantRouter)(nil)
	_ forkReader         = (*forkQdrantRouter)(nil)
	_ upstreamChunkStore = (*qdrant.ChunkStore)(nil)
)

func newForkQdrantRouter(bounded *qdrant.DocEngine, store upstreamChunkStore) *forkQdrantRouter {
	return &forkQdrantRouter{bounded: bounded, store: store, db: func() *gorm.DB { return dao.DB }}
}

// newQdrantEngine builds the lab's qdrant engine: the bounded engine behind
// the text-write fence, the upstream chunk store, and the router in front of
// both. The store creates a collection only for a dataset with its
// knowledgebase row (admitCreate).
func newQdrantEngine(client *qdrant.Client, fence qdrant.TextWriteFence) *forkQdrantRouter {
	store := qdrant.NewChunkStore(client)
	router := newForkQdrantRouter(qdrant.NewDocEngine(client, fence), store)
	store.AdmitCreate = router.admitCreate
	return router
}

// ErrNotForkDataset refuses a fork-only engine capability for a dataset
// without a fork profile.
var ErrNotForkDataset = errors.New("the capability serves fork-profile datasets only")

// ErrUpstreamDatasetMissing refuses creating a dataset store for an id with no
// knowledgebase row.
var ErrUpstreamDatasetMissing = errors.New("the dataset's knowledgebase row does not exist; its store is not created")

// ErrSearchWithoutDatasets refuses a search on a dataset index that names no
// dataset: either surface would answer it with a silent empty read for the
// other kind.
var ErrSearchWithoutDatasets = errors.New("a search on a dataset index must name its datasets (kb_ids) on the qdrant document engine")

// ErrForkReadWithoutDataset refuses a named fork read that names no dataset:
// either surface would answer it with a silent empty read for the other kind.
var ErrForkReadWithoutDataset = errors.New("a named fork read must name its dataset")

type datasetSurface int

const (
	surfaceBounded datasetSurface = iota
	surfaceUpstream
)

func (r *forkQdrantRouter) database() (*gorm.DB, error) {
	db := r.db()
	if db == nil && forkmode.Enabled() {
		return nil, errors.New("qdrant engine router: no database for the fork-profile predicate")
	}
	return db, nil
}

// surfaceOf picks the surface of one dataset. An empty dataset id or an index
// that is not a tenant text collection (memory, skill) skips the predicate and
// stays on the bounded engine, which refuses those shapes as before. A
// predicate read error fails the call.
func (r *forkQdrantRouter) surfaceOf(ctx context.Context, baseName, datasetID string) (datasetSurface, error) {
	if strings.TrimSpace(datasetID) == "" || !qdrant.TextCollection(baseName) {
		return surfaceBounded, nil
	}
	return r.surfaceOfDataset(ctx, datasetID)
}

func (r *forkQdrantRouter) surfaceOfDataset(ctx context.Context, datasetID string) (datasetSurface, error) {
	db, err := r.database()
	if err != nil {
		return surfaceBounded, err
	}
	profile, err := forkprofile.Of(ctx, db, datasetID)
	if err != nil {
		return surfaceBounded, fmt.Errorf("fork profile of dataset %s: %w", datasetID, err)
	}
	if profile != nil {
		return surfaceBounded, nil
	}
	return surfaceUpstream, nil
}

// admitCreate admits creating an upstream store (ChunkStore.AdmitCreate)
// only for a dataset that has its knowledgebase row: a profile-less id is
// otherwise anything, from an unknown id to a fork dataset whose delete just
// committed.
func (r *forkQdrantRouter) admitCreate(ctx context.Context, _, datasetID string) error {
	db := r.db()
	if db == nil {
		return errors.New("qdrant engine router: no database for the knowledgebase-row check")
	}
	if _, err := dao.NewKnowledgebaseDAO().GetByID(ctx, db, datasetID); err != nil {
		if errors.Is(err, gorm.ErrRecordNotFound) {
			return fmt.Errorf("%w: dataset %s", ErrUpstreamDatasetMissing, datasetID)
		}
		return fmt.Errorf("knowledgebase row of dataset %s: %w", datasetID, err)
	}
	return nil
}

// forkOnly answers nil for a fork-profile dataset and the named refusal for
// any other.
func (r *forkQdrantRouter) forkOnly(ctx context.Context, capability, datasetID string) error {
	surface, err := r.surfaceOfDataset(ctx, datasetID)
	if err != nil {
		return err
	}
	if surface != surfaceBounded {
		return fmt.Errorf("%w: %s, dataset %s", ErrNotForkDataset, capability, datasetID)
	}
	return nil
}

func (r *forkQdrantRouter) CreateChunkStore(ctx context.Context, baseName, datasetID string, vectorSize int, parserID, language string) error {
	surface, err := r.surfaceOf(ctx, baseName, datasetID)
	if err != nil {
		return err
	}
	if surface == surfaceBounded {
		return r.bounded.CreateChunkStore(ctx, baseName, datasetID, vectorSize, parserID, language)
	}
	return r.store.CreateChunkStore(ctx, baseName, datasetID, vectorSize, parserID, language)
}

func (r *forkQdrantRouter) InsertChunks(ctx context.Context, chunks []map[string]interface{}, baseName string, datasetID string, language string) ([]string, error) {
	surface, err := r.surfaceOf(ctx, baseName, datasetID)
	if err != nil {
		return nil, err
	}
	if surface == surfaceBounded {
		return r.bounded.InsertChunks(ctx, chunks, baseName, datasetID, language)
	}
	return r.store.InsertChunks(ctx, chunks, baseName, datasetID, language)
}

func (r *forkQdrantRouter) UpdateChunks(ctx context.Context, condition map[string]interface{}, newValue map[string]interface{}, baseName string, datasetID string) error {
	surface, err := r.surfaceOf(ctx, baseName, datasetID)
	if err != nil {
		return err
	}
	if surface == surfaceBounded {
		return r.bounded.UpdateChunks(ctx, condition, newValue, baseName, datasetID)
	}
	return r.store.UpdateChunks(ctx, condition, newValue, baseName, datasetID)
}

func (r *forkQdrantRouter) DeleteChunks(ctx context.Context, condition map[string]interface{}, baseName string, datasetID string) (int64, error) {
	surface, err := r.surfaceOf(ctx, baseName, datasetID)
	if err != nil {
		return 0, err
	}
	if surface == surfaceBounded {
		return r.bounded.DeleteChunks(ctx, condition, baseName, datasetID)
	}
	return r.store.DeleteChunks(ctx, condition, baseName, datasetID)
}

func (r *forkQdrantRouter) DropChunkStore(ctx context.Context, baseName, datasetID string) error {
	surface, err := r.surfaceOf(ctx, baseName, datasetID)
	if err != nil {
		return err
	}
	if surface == surfaceBounded {
		return r.bounded.DropChunkStore(ctx, baseName, datasetID)
	}
	return r.store.DropChunkStore(ctx, baseName, datasetID)
}

func (r *forkQdrantRouter) ChunkStoreExists(ctx context.Context, baseName, datasetID string) (bool, error) {
	surface, err := r.surfaceOf(ctx, baseName, datasetID)
	if err != nil {
		return false, err
	}
	if surface == surfaceBounded {
		return r.bounded.ChunkStoreExists(ctx, baseName, datasetID)
	}
	return r.store.ChunkStoreExists(ctx, baseName, datasetID)
}

// surfaceOfScope classifies a multi-dataset read: every dataset profiled goes
// to the bounded engine, none to the upstream store; a mix is refused.
func (r *forkQdrantRouter) surfaceOfScope(ctx context.Context, datasetIDs []string) (datasetSurface, error) {
	db, err := r.database()
	if err != nil {
		return surfaceBounded, err
	}
	scope, err := forkprofile.Scope(ctx, db, datasetIDs)
	if err != nil {
		return surfaceBounded, err
	}
	switch scope {
	case dao.ForkAll:
		return surfaceBounded, nil
	case dao.ForkNone:
		return surfaceUpstream, nil
	default:
		return surfaceBounded, dao.ErrForkMixedRetrieval
	}
}

func (r *forkQdrantRouter) GetChunk(ctx context.Context, baseName, chunkID string, datasetIDs []string) (interface{}, error) {
	if len(datasetIDs) == 0 || !qdrant.TextCollection(baseName) {
		return r.bounded.GetChunk(ctx, baseName, chunkID, datasetIDs)
	}
	surface, err := r.surfaceOfScope(ctx, datasetIDs)
	if err != nil {
		return nil, err
	}
	if surface == surfaceBounded {
		return r.bounded.GetChunk(ctx, baseName, chunkID, datasetIDs)
	}
	return r.store.GetChunk(ctx, baseName, chunkID, datasetIDs)
}

// Search routes by the request's datasets. A request on no tenant text
// collection (memory, skill) stays on the bounded engine, which refuses it as
// before; one on a dataset index without datasets is refused by name.
func (r *forkQdrantRouter) Search(ctx context.Context, req *types.SearchRequest) (*types.SearchResult, error) {
	if req == nil || !searchesDatasetIndex(req.IndexNames) {
		return r.bounded.Search(ctx, req)
	}
	if len(req.KbIDs) == 0 {
		return nil, ErrSearchWithoutDatasets
	}
	surface, err := r.surfaceOfScope(ctx, req.KbIDs)
	if err != nil {
		return nil, err
	}
	if surface == surfaceBounded {
		return r.bounded.Search(ctx, req)
	}
	return r.store.Search(ctx, req)
}

// forkReadSurface classifies the one dataset of a named fork read with the
// classifier Search uses (surfaceOfScope guards the exact spelling of the
// dataset id; surfaceOfDataset does not).
func (r *forkQdrantRouter) forkReadSurface(ctx context.Context, datasetID string) (datasetSurface, error) {
	if strings.TrimSpace(datasetID) == "" {
		return surfaceBounded, ErrForkReadWithoutDataset
	}
	return r.surfaceOfScope(ctx, []string{datasetID})
}

// ListDocumentChunks is the fork document's chunk list (forkReader).
// A dataset without a fork profile answers served=false, and the caller's
// Search runs on the upstream store as before.
func (r *forkQdrantRouter) ListDocumentChunks(ctx context.Context, q types.DocumentChunkList) (*types.SearchResult, bool, error) {
	surface, err := r.forkReadSurface(ctx, q.DatasetID)
	if err != nil {
		return nil, false, err
	}
	if surface != surfaceBounded {
		return nil, false, nil
	}
	return r.bounded.ListDocumentChunks(ctx, q)
}

// FindDocumentImageOwner is the fork image owner proof (forkReader).
// The router resolves the vision generations to read, so the bounded engine
// stays free of the database: the document's own generations on the document
// route, and every generation of the dataset's documents on the legacy route,
// which does not know the owner. A failed read is the call's error.
func (r *forkQdrantRouter) FindDocumentImageOwner(ctx context.Context, q types.DocumentImageOwner) (string, bool, error) {
	surface, err := r.forkReadSurface(ctx, q.DatasetID)
	if err != nil {
		return "", false, err
	}
	if surface != surfaceBounded {
		return "", false, nil
	}
	db, err := r.database()
	if err != nil {
		return "", true, err
	}
	current, err := dao.DatasetVisionGeneration(ctx, db, q.DatasetID)
	if err != nil {
		return "", true, err
	}
	if q.DocID != "" {
		q.Generations, err = dao.DocumentVisionGenerations(ctx, db, q.DocID, current)
	} else {
		q.Generations, err = dao.DatasetVisionGenerations(ctx, db, q.DatasetID, current)
	}
	if err != nil {
		return "", true, err
	}
	return r.bounded.FindDocumentImageOwner(ctx, q)
}

// DatasetGraph is the fork dataset's graph row (forkReader).
func (r *forkQdrantRouter) DatasetGraph(ctx context.Context, q types.DatasetGraphRow) (*types.SearchResult, bool, error) {
	surface, err := r.forkReadSurface(ctx, q.DatasetID)
	if err != nil {
		return nil, false, err
	}
	if surface != surfaceBounded {
		return nil, false, nil
	}
	return r.bounded.DatasetGraph(ctx, q)
}

func searchesDatasetIndex(indexNames []string) bool {
	for _, name := range indexNames {
		if qdrant.TextCollection(name) {
			return true
		}
	}
	return false
}

// KNNScores is reached only by upstream retrieval, whose hits come from the
// upstream store.
func (r *forkQdrantRouter) KNNScores(ctx context.Context, chunks []map[string]interface{}, queryVector []float64, topK int) (map[string]interface{}, error) {
	return r.store.KNNScores(ctx, chunks, queryVector, topK)
}

// Metadata methods, pure helpers and engine facts are kind-neutral.

func (r *forkQdrantRouter) CreateMetadataStore(ctx context.Context, tenantID string) error {
	return r.bounded.CreateMetadataStore(ctx, tenantID)
}

func (r *forkQdrantRouter) InsertMetadata(ctx context.Context, metadata []map[string]interface{}, tenantID string) ([]string, error) {
	return r.bounded.InsertMetadata(ctx, metadata, tenantID)
}

func (r *forkQdrantRouter) UpdateMetadata(ctx context.Context, docID string, datasetID string, metaFields map[string]interface{}, tenantID string) error {
	return r.bounded.UpdateMetadata(ctx, docID, datasetID, metaFields, tenantID)
}

func (r *forkQdrantRouter) DeleteMetadata(ctx context.Context, condition map[string]interface{}, tenantID string) (int64, error) {
	return r.bounded.DeleteMetadata(ctx, condition, tenantID)
}

func (r *forkQdrantRouter) DeleteMetadataKeys(ctx context.Context, docID string, datasetID string, keys []string, tenantID string) error {
	return r.bounded.DeleteMetadataKeys(ctx, docID, datasetID, keys, tenantID)
}

func (r *forkQdrantRouter) DropMetadataStore(ctx context.Context, tenantID string) error {
	return r.bounded.DropMetadataStore(ctx, tenantID)
}

func (r *forkQdrantRouter) MetadataStoreExists(ctx context.Context, tenantID string) (bool, error) {
	return r.bounded.MetadataStoreExists(ctx, tenantID)
}

func (r *forkQdrantRouter) SearchMetadata(ctx context.Context, req *types.SearchMetadataRequest) (*types.SearchMetadataResult, error) {
	return r.bounded.SearchMetadata(ctx, req)
}

// IndexDocument, DeleteDocument, BulkIndex and RunSQL get the bounded engine's
// refusal for every dataset.

func (r *forkQdrantRouter) IndexDocument(ctx context.Context, indexName, docID string, doc interface{}) error {
	return r.bounded.IndexDocument(ctx, indexName, docID, doc)
}

func (r *forkQdrantRouter) DeleteDocument(ctx context.Context, indexName, docID string) error {
	return r.bounded.DeleteDocument(ctx, indexName, docID)
}

func (r *forkQdrantRouter) BulkIndex(ctx context.Context, indexName string, docs []interface{}) (interface{}, error) {
	return r.bounded.BulkIndex(ctx, indexName, docs)
}

func (r *forkQdrantRouter) RunSQL(ctx context.Context, sqlText string, format string) ([]map[string]interface{}, error) {
	return r.bounded.RunSQL(ctx, sqlText, format)
}

func (r *forkQdrantRouter) GetFields(chunks []map[string]interface{}, fields []string) map[string]map[string]interface{} {
	return r.bounded.GetFields(chunks, fields)
}

func (r *forkQdrantRouter) GetAggregation(chunks []map[string]interface{}, fieldName string) []map[string]interface{} {
	return r.bounded.GetAggregation(chunks, fieldName)
}

func (r *forkQdrantRouter) GetHighlight(chunks []map[string]interface{}, keywords []string, fieldName string) map[string]string {
	return r.bounded.GetHighlight(chunks, keywords, fieldName)
}

func (r *forkQdrantRouter) GetChunkIDs(chunks []map[string]interface{}) []string {
	return r.bounded.GetChunkIDs(chunks)
}

func (r *forkQdrantRouter) GetScores(searchResult map[string]interface{}) map[string]float64 {
	return r.bounded.GetScores(searchResult)
}

func (r *forkQdrantRouter) Ping(ctx context.Context) error { return r.bounded.Ping(ctx) }

func (r *forkQdrantRouter) Close() error { return r.bounded.Close() }

func (r *forkQdrantRouter) GetType() string { return r.bounded.GetType() }

func (r *forkQdrantRouter) SupportsPageRank() bool { return r.bounded.SupportsPageRank() }

func (r *forkQdrantRouter) FilterDocIdsByMetaPushdown(ctx context.Context, sqlDB *gorm.DB, kbIDs []string, conditions []map[string]interface{}, logic string) []string {
	return r.bounded.FilterDocIdsByMetaPushdown(ctx, sqlDB, kbIDs, conditions, logic)
}

// Optional interfaces of the bounded engine. Each one that names a dataset
// serves fork-profile datasets only.

// DocumentChunksIndexed is the rename probe (indexedChunkProbe).
func (r *forkQdrantRouter) DocumentChunksIndexed(ctx context.Context, baseName, datasetID, docID string) (bool, error) {
	if err := r.forkOnly(ctx, "DocumentChunksIndexed", datasetID); err != nil {
		return false, err
	}
	return r.bounded.DocumentChunksIndexed(ctx, baseName, datasetID, docID)
}

// ScrollAvailableIDs is the fork embedding check's sampler (forkEmbeddingStore).
func (r *forkQdrantRouter) ScrollAvailableIDs(ctx context.Context, collection, kbID string) ([]any, error) {
	if err := r.forkOnly(ctx, "ScrollAvailableIDs", kbID); err != nil {
		return nil, err
	}
	return r.bounded.ScrollAvailableIDs(ctx, collection, kbID)
}

// DetachDocumentOwner is the fork document purge's visual-graph detach
// (ownerDetacher).
func (r *forkQdrantRouter) DetachDocumentOwner(ctx context.Context, index, kbID, docID string) error {
	if err := r.forkOnly(ctx, "DetachDocumentOwner", kbID); err != nil {
		return err
	}
	return r.bounded.DetachDocumentOwner(ctx, index, kbID, docID)
}

// WipeVisualGraph (visualGraphWiper) is passed on without the predicate: its
// callers wipe a dataset's visual-graph rows also after the dataset's rows,
// its profile row with them, are gone (the dataset delete's second wipe, the
// superseded build of a deleted dataset). It addresses only the fork's tenant
// text collection by dataset scope, where an upstream dataset holds no rows.
func (r *forkQdrantRouter) WipeVisualGraph(ctx context.Context, index, kbID string) error {
	return r.bounded.WipeVisualGraph(ctx, index, kbID)
}

// VisionStore is the shared vision client, kind-neutral; its consumers gate
// by profile and by fork mode.
func (r *forkQdrantRouter) VisionStore() *qdrant.Client { return r.bounded.VisionStore() }

// RefuseDatasetFeature (datasetFeatureGate) refuses a feature the upstream
// store does not serve when any of the datasets has no fork profile.
func (r *forkQdrantRouter) RefuseDatasetFeature(ctx context.Context, feature DatasetFeature, kbIDs []string) error {
	for _, id := range kbIDs {
		if strings.TrimSpace(id) == "" {
			continue
		}
		surface, err := r.surfaceOfDataset(ctx, id)
		if err != nil {
			return err
		}
		if surface == surfaceUpstream {
			return &DatasetFeatureRefusal{Feature: feature, DatasetID: id, Engine: r.GetType()}
		}
	}
	return nil
}

// DatasetFeature names a feature an engine may refuse per dataset.
type DatasetFeature string

const (
	FeatureTextToSQL              DatasetFeature = "text_to_sql"
	FeatureGraphSearch            DatasetFeature = "graph_search"
	FeatureWikiSearch             DatasetFeature = "wiki_search"
	FeatureNavKeywordSearch       DatasetFeature = "nav_keyword_search"
	FeatureWikiGraphKeywordSearch DatasetFeature = "wiki_graph_keyword_search"
)

// DatasetFeatureRefusal is the refusal of a feature for one dataset. It
// unwraps to a coded error, so every entry's error channel renders it.
type DatasetFeatureRefusal struct {
	Feature   DatasetFeature
	DatasetID string
	Engine    string
}

func (e *DatasetFeatureRefusal) Error() string {
	return fmt.Sprintf("%s is not available for dataset %s on the %s document engine", e.Feature, e.DatasetID, e.Engine)
}

func (e *DatasetFeatureRefusal) Unwrap() error {
	return common.NewCodedError(common.CodeDataError, e.Error())
}

// datasetFeatureGate is implemented by engines that serve some features only
// for some datasets.
type datasetFeatureGate interface {
	RefuseDatasetFeature(ctx context.Context, feature DatasetFeature, kbIDs []string) error
}

// RefuseDatasetFeature asks the engine whether feature may run over the
// datasets: nil, or the engine's named refusal. Engines without the gate
// refuse nothing; a nil engine refuses nothing.
func RefuseDatasetFeature(ctx context.Context, docEngine DocEngine, feature DatasetFeature, kbIDs []string) error {
	gate, ok := docEngine.(datasetFeatureGate)
	if !ok {
		return nil
	}
	return gate.RefuseDatasetFeature(ctx, feature, kbIDs)
}
