package dataset

import (
	"context"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/engine"
	forkretrieval "ragflow/internal/forkquery/retrieval"
	"ragflow/internal/service"
	"ragflow/internal/service/ingestprogress"
	"ragflow/internal/utility"
)

// DatasetService implements the RESTful dataset APIs.
type DatasetService struct {
	kbDAO            *dao.KnowledgebaseDAO
	documentDAO      *dao.DocumentDAO
	connectorDAO     *dao.ConnectorDAO
	tenantDAO        *dao.TenantDAO
	pipelineLogDAO   *dao.PipelineOperationLogDAO
	userTenantDAO    *dao.UserTenantDAO
	taskDAO          *dao.TaskDAO
	syncTaskDAO      *dao.SyncTaskDAO
	searchService    *service.SearchService
	ingestionTaskSvc *service.IngestionTaskService
	// taskStopWait bounds how long DeleteDatasets waits for active ingestion
	// workers to observe the stop request. Zero means defaultTaskStopWait.
	taskStopWait     time.Duration
	docEngine        engine.DocEngine
	embeddingCache   *utility.EmbeddingLRU
	checkpointLoader syncCheckpointLoader
	// forkRetrieval serves an all-fork-profile dataset search through the
	// fork route (L42) before any model call; nil when the query workers are
	// off.
	forkRetrieval forkretrieval.Retriever
	// forkModels is the fork's model resolver for the fork settings routes
	// (SetForkModels; nil without the sidecar).
	forkModels *forkModels
	// forkCheck is the query worker side of the fork's embedding check
	// (SetForkEmbeddingCheck; nil without fork_sidecar.query).
	forkCheck *forkCheck
	// progressReader reads the running-state snapshot. Tests inject a fake.
	progressReader progressReader
	// tagVocabularyLoader resolves the selectable-tag vocabulary for a tag
	// source file (parser_config.tags.tag_file_id). It is a field so tests can
	// inject a fake; in production it defaults to
	// component.TagVocabularyFromTagFileID (see AggregateTags). The ownerTenantID
	// it receives is the dataset's tenant: the loader must prove the file belongs
	// to it, since tag_file_id is user-writable (IDOR, CWE-639).
	tagVocabularyLoader func(ctx context.Context, tagFileID, ownerTenantID string) (map[string]int, error)
}

// NewDatasetService creates a new datasets service.
func NewDatasetService() *DatasetService {
	datasetService := &DatasetService{
		kbDAO:            dao.NewKnowledgebaseDAO(),
		documentDAO:      dao.NewDocumentDAO(),
		connectorDAO:     dao.NewConnectorDAO(),
		tenantDAO:        dao.NewTenantDAO(),
		pipelineLogDAO:   dao.NewPipelineOperationLogDAO(),
		userTenantDAO:    dao.NewUserTenantDAO(),
		taskDAO:          dao.NewTaskDAO(),
		syncTaskDAO:      dao.NewSyncTaskDAO(nil),
		searchService:    service.NewSearchService(),
		ingestionTaskSvc: service.NewIngestionTaskService(),
		docEngine:        engine.Get(),
		embeddingCache:   utility.NewEmbeddingLRU(1000),
		progressReader:   ingestprogress.Default(),
	}
	if loader, ok := engine.GetMessageQueueEngine().(syncCheckpointLoader); ok {
		datasetService.checkpointLoader = loader
	}
	return datasetService
}

// SetForkRetrieval installs the fork retrieval of all-fork-profile dataset
// sets (the query workers' adapter).
func (d *DatasetService) SetForkRetrieval(r forkretrieval.Retriever) {
	d.forkRetrieval = r
}
