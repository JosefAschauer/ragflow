package document

import (
	"context"
	"errors"
	"fmt"
	"ragflow/internal/service"
	"strconv"
	"strings"
	"sync"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	enginetypes "ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/knowledge_compile"
	ingestionpipeline "ragflow/internal/ingestion/pipeline"
	"ragflow/internal/storage"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

type documentParseLock struct {
	mu   sync.Mutex
	refs int
}

var documentParseLocks = struct {
	sync.Mutex
	locks map[string]*documentParseLock
}{locks: make(map[string]*documentParseLock)}

const (
	cleanupBatchTimeout = 30 * time.Second
)

func lockDocumentParse(docID string) func() {
	documentParseLocks.Lock()
	lock := documentParseLocks.locks[docID]
	if lock == nil {
		lock = &documentParseLock{}
		documentParseLocks.locks[docID] = lock
	}
	lock.refs++
	documentParseLocks.Unlock()

	lock.mu.Lock()
	return func() {
		lock.mu.Unlock()
		documentParseLocks.Lock()
		lock.refs--
		if lock.refs == 0 {
			delete(documentParseLocks.locks, docID)
		}
		documentParseLocks.Unlock()
	}
}

// purgeTaskStateForCleanup removes the per-chunk cache state for a task before
// its row is deleted. The bounded context makes Redis outages and hung clients
// observable to the caller instead of allowing a destructive task/document
// delete to proceed with stale cache state.
func (s *DocumentService) purgeTaskStateForCleanup(ctx context.Context, taskID string) error {
	purgeTaskState := s.purgeTaskState
	if purgeTaskState == nil {
		purgeTaskState = ingestionpipeline.PurgeTaskState
	}
	batchCtx, cancel := context.WithTimeout(ctx, cleanupBatchTimeout)
	defer cancel()
	return purgeTaskState(batchCtx, taskID)
}

// StartParseDocuments starts parsing a document via the DSL ingestion
// pipeline. It optionally clears prior results (RerunWithDelete), applies
// KB config (ApplyKB), validates storage, and enqueues an ingestion task.
// Extracted from Ingest so other entry points (e.g. ChunkService.Parse)
// can reuse the same start-parse flow.
func (s *DocumentService) StartParseDocuments(ctx context.Context, doc *entity.Document, kb *entity.Knowledgebase, userID string, opts StartParseOptions) error {
	// Validate storage first so we don't clear prior results and then fail
	// because the document can't be read, leaving the document with neither
	// old nor new parse results.
	if _, _, err := s.GetDocumentStorageAddress(ctx, doc); err != nil {
		return err
	}
	unlock := lockDocumentParse(doc.ID)
	defer unlock()

	// apply_kb's lab refusal (a fork document without its fork row) comes
	// before the clear, so a refused request leaves the prior output.
	if opts.ApplyKB {
		if err := checkForkKB(ctx, doc); err != nil {
			return err
		}
	}
	// The fork writes enable_vision_rag with the run fields before it deletes
	// the prior output (_run_sync: update_by_id, then
	// _delete_document_indexes_for_reparse); the request's admission already
	// judged the document with it (PrepareForkReparse's overlay).
	if opts.EnableVisionRAG != nil {
		if err := applyForkVisionToggle(ctx, doc, *opts.EnableVisionRAG); err != nil {
			return err
		}
	}
	if opts.RerunWithDelete {
		if err := s.clearParseResults(ctx, doc, kb.TenantID, &reparseClear{admission: opts.Admission, beforePurge: opts.BeforePurge}); err != nil {
			return err
		}
	}
	// The caller's publish (the connector sync's new source fields) runs after
	// the clear passed and before the enqueue, so a refused or failed clear
	// leaves the row as it was.
	if opts.Publish != nil {
		if err := opts.Publish(ctx); err != nil {
			return err
		}
	}
	if opts.ApplyKB {
		if err := applyForkKB(ctx, doc); err != nil {
			return err
		}
	}

	responses, err := s.IngestDocuments(ctx, doc.KbID, userID, []string{doc.ID})
	if err != nil {
		return err
	}
	if len(responses) == 0 {
		return fmt.Errorf("failed to enqueue document %s: empty ingestion response", doc.ID)
	}
	if !strings.HasPrefix(responses[0].Result, "task_id:") {
		return fmt.Errorf("failed to enqueue document %s: %s", doc.ID, responses[0].Result)
	}
	if opts.AfterEnqueue != nil {
		return opts.AfterEnqueue(ctx)
	}
	return nil
}

// AssertIngestionTasksTerminal verifies none of the documents has an
// in-flight (RUNNING/STOPPING) ingestion task. Used as a batch pre-check
// before re-parsing so a single non-terminal doc rejects the whole request
// up front instead of partially cleaning some docs then failing.
func (s *DocumentService) AssertIngestionTasksTerminal(ctx context.Context, docIDs []string) error {
	for _, docID := range docIDs {
		task, err := s.ingestionTaskDAO.GetByDocumentID(ctx, dao.DB, docID)
		if err != nil {
			return fmt.Errorf("check ingestion task for %s: %w", docID, err)
		}
		if task == nil {
			continue
		}
		if common.IsRunningOrStopping(task.Status) {
			return fmt.Errorf("document %s ingestion task is %s; stop it and wait for a terminal state before re-parsing", docID, task.Status)
		}
	}
	return nil
}

// reparseClear marks a clear that precedes a re-parse (StartParseDocuments
// with RerunWithDelete). admission is the request's token (nil when the caller
// admitted nothing, e.g. the connector sync); beforePurge is the caller's
// pre-purge hook, nil for every caller but the connector sync.
type reparseClear struct {
	admission   *forkrun.Admission
	beforePurge func(context.Context) error
}

// clearDocumentParseResults clears a document's parse results without a
// re-parse (delete-only ingest): nothing is admitted.
func (s *DocumentService) clearDocumentParseResults(ctx context.Context, doc *entity.Document, tenantID string) error {
	return s.clearParseResults(ctx, doc, tenantID, nil)
}

// admitForkReparse admits one fork-profile document for a re-parse under the
// lease its clear holds, with its own admission deadline: the slot of a caller
// whose token does not admit it (the connector sync, a token gap).
func (s *DocumentService) admitForkReparse(ctx context.Context, doc *entity.Document) error {
	return s.admitForkDocument(ctx, doc, func(actx context.Context, kb *entity.Knowledgebase, tenant *entity.Tenant) error {
		_, err := forkrun.AdmitDocuments(actx, kb, tenant, []*entity.Document{doc})
		return err
	})
}

// admitForkReparseAs is admitForkReparse judging doc with parserConfig in
// place of its stored fork row (forkrun.AdmitDocumentAs): the document PATCH
// admits the document as it will be after its writes (Gate F F-g).
func (s *DocumentService) admitForkReparseAs(ctx context.Context, doc *entity.Document, parserConfig map[string]any) error {
	return s.admitForkDocument(ctx, doc, func(actx context.Context, kb *entity.Knowledgebase, tenant *entity.Tenant) error {
		_, err := forkrun.AdmitDocumentAs(actx, kb, tenant, doc, parserConfig)
		return err
	})
}

// admitForkDocument runs admit for doc's dataset and tenant within one
// admission deadline.
func (s *DocumentService) admitForkDocument(ctx context.Context, doc *entity.Document,
	admit func(context.Context, *entity.Knowledgebase, *entity.Tenant) error) error {
	actx, cancel := context.WithTimeout(ctx, forkrun.AdmitBudget)
	defer cancel()
	kb, err := s.kbDAO.GetByID(actx, dao.DB, doc.KbID)
	if err != nil || kb == nil {
		return fmt.Errorf("dataset of document %s: %v", doc.ID, err)
	}
	tenant, err := dao.NewTenantDAO().GetByID(actx, dao.DB, kb.TenantID)
	if err != nil || tenant == nil {
		return fmt.Errorf("tenant of document %s: %v", doc.ID, err)
	}
	if err := admit(actx, kb, tenant); err != nil {
		return err
	}
	return actx.Err()
}

func (s *DocumentService) clearParseResults(ctx context.Context, doc *entity.Document, tenantID string, reparse *reparseClear) error {
	if doc == nil {
		return fmt.Errorf("document is nil")
	}

	// Refuse to clear a non-terminal ingestion task. An in-flight worker
	// (RUNNING) or one mid-stop (STOPPING) would keep writing chunks and
	// corrupt the new run's results. The caller must stop the task first
	// and wait for a terminal state (COMPLETED/STOPPED/FAILED), CREATED, or
	// SCHEDULED.
	task, err := s.ingestionTaskDAO.GetByDocumentID(ctx, dao.DB, doc.ID)
	if err != nil {
		return fmt.Errorf("get ingestion task for document %s: %w", doc.ID, err)
	}
	if task != nil && (task.Status == common.RUNNING || task.Status == common.STOPPING) {
		return fmt.Errorf("document %s ingestion task is %s; stop it and wait for a terminal state before re-parsing", doc.ID, task.Status)
	}
	// A fork-profile document's fork output (objects, ledger, metadata) goes
	// with its parse results. Its run lease is taken before anything changes
	// and held until the results are cleared (rebase invariants L23, L24).
	forkGuard, err := forkrun.GuardForkDocuments(ctx, tenantID, doc.KbID, doc.ID)
	if err != nil {
		return err
	}
	defer forkGuard.Release()
	if reparse != nil {
		// A re-parse of a fork-profile document is admitted under its lease
		// before anything is purged or superseded (rebase invariant L32): by the
		// request's token, or here for this one document. A refusal changes
		// nothing.
		if forkGuard.Holds(doc.ID) && !reparse.admission.Admits(doc.ID) {
			if err := s.admitForkReparse(ctx, doc); err != nil {
				return err
			}
		}
		// The caller's pre-purge hook runs after every refusal and before the
		// first destructive step; its error also changes nothing.
		if reparse.beforePurge != nil {
			if err := reparse.beforePurge(ctx); err != nil {
				return err
			}
		}
	}
	if err := forkGuard.Purge(); err != nil {
		return err
	}
	// The rest runs on the guard's lease context: a lost lease stops it
	// (a fork document's run may start once the lease is gone).
	leaseCtx := forkGuard.Context(ctx)
	if err := s.resetDocumentTasks(leaseCtx, doc.ID); err != nil {
		return err
	}
	if err := s.clearDocumentAndKBCountersForRerun(leaseCtx, doc.ID, doc.KbID); err != nil {
		return err
	}

	if s.docEngine == nil {
		return nil
	}

	indexName := fmt.Sprintf("ragflow_%s", tenantID)
	exists, err := s.docEngine.ChunkStoreExists(ctx, indexName, doc.KbID)
	if err != nil {
		return err
	}
	if !exists {
		return nil
	}
	variants, taskTypes, err := s.documentKnowledgeCompileTypes(ctx, tenantID, doc.KbID, doc.ID)
	if err != nil {
		return fmt.Errorf("resolve generated products for document %s: %w", doc.ID, err)
	}
	if err := s.deleteDocumentGeneratedChunks(ctx, tenantID, doc.KbID, doc.ID); err != nil {
		return fmt.Errorf("delete generated products for document %s: %w", doc.ID, err)
	}
	if err := s.deleteDocumentChunkImages(ctx, indexName, doc.KbID, doc.ID); err != nil {
		return fmt.Errorf("delete chunk images for document %s: %w", doc.ID, err)
	}
	if err = s.deleteSourceChunks(ctx, tenantID, doc.KbID, doc.ID); err != nil {
		return err
	}
	if len(variants) == 0 {
		common.Warn(fmt.Sprintf("skip document cleanup event for %s: existing knowledge products have no routing metadata", doc.ID))
		return nil
	}
	publishCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 15*time.Second)
	defer cancel()
	if err := knowledge_compile.PublishDeleted(publishCtx, tenantID, doc.KbID, doc.ID, variants, taskTypes); err != nil {
		return fmt.Errorf("publish document cleanup for %s: %w", doc.ID, err)
	}
	return nil
}

func (s *DocumentService) clearDocumentAndKBCountersForRerun(ctx context.Context, docID, kbID string) error {
	return dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		return releaseDocumentCounters(tx, docID, kbID)
	})
}

// maxTaskResetRounds bounds resetDocumentTasks' re-reads: each round follows
// a concurrent change of the document's task row.
const maxTaskResetRounds = 8

// resetDocumentTasks resets a document's ingestion task rows so its run
// derives UNSTART, never deleting a row it has not seen settle: it reads the
// latest row; a CREATED or SCHEDULED row is superseded first (its run log
// cancelled; a status conflict re-reads); a COMPLETED, FAILED or STOPPED row
// has its cached state purged and is deleted only while it still has that
// status (a row re-queued in between is read again); it stops when no row is
// left. A RUNNING or STOPPING row fails it (the task started running).
func (s *DocumentService) resetDocumentTasks(ctx context.Context, docID string) error {
	for round := 0; round < maxTaskResetRounds; round++ {
		task, err := s.ingestionTaskDAO.GetByDocumentID(ctx, dao.DB, docID)
		if err != nil {
			return fmt.Errorf("get ingestion task for document %s: %w", docID, err)
		}
		if task == nil {
			return nil
		}
		switch task.Status {
		case common.CREATED, common.SCHEDULED:
			if err := s.ingestionTaskSvc.SupersedeUnstartedTask(ctx, task.ID); err != nil {
				current, readErr := s.ingestionTaskDAO.GetByDocumentID(ctx, dao.DB, docID)
				if readErr == nil && (current == nil || current.ID != task.ID || current.Status != task.Status) {
					continue
				}
				return fmt.Errorf("supersede queued ingestion task for document %s: %w", docID, err)
			}
		case common.COMPLETED, common.FAILED, common.STOPPED:
			if err := s.purgeTaskStateForCleanup(ctx, task.ID); err != nil {
				return fmt.Errorf("purge task state for document %s: %w", docID, err)
			}
			if err := dao.DB.WithContext(ctx).Where("id = ? AND status = ?", task.ID, task.Status).
				Delete(&entity.IngestionTask{}).Error; err != nil {
				return fmt.Errorf("reset ingestion task of document %s: %w", docID, err)
			}
		default:
			return fmt.Errorf("document %s ingestion task started running (%s); stop it before re-parsing", docID, task.Status)
		}
	}
	return fmt.Errorf("document %s ingestion task keeps changing; retry", docID)
}

// releaseDocumentCounters is release_reparse_counters
// (document_counter_service.py) inside tx: the document row is re-read
// FOR UPDATE and its token, chunk and duration counters are released whatever
// their values (nothing when all are zero), the dataset's totals lowered by the
// row's committed token and chunk counts.
func releaseDocumentCounters(tx *gorm.DB, docID, kbID string) error {
	var current entity.Document
	if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).
		Where("id = ? AND kb_id = ?", docID, kbID).
		First(&current).Error; err != nil {
		return err
	}

	if current.TokenNum == 0 && current.ChunkNum == 0 && current.ProcessDuration == 0 {
		return nil
	}

	result := tx.Model(&entity.Document{}).
		Where("id = ? AND kb_id = ?", docID, kbID).
		Updates(map[string]interface{}{
			"token_num":        0,
			"chunk_num":        0,
			"process_duration": 0,
		})
	if result.Error != nil {
		return result.Error
	}
	if current.TokenNum == 0 && current.ChunkNum == 0 {
		return nil
	}

	result = tx.Model(&entity.Knowledgebase{}).
		Where("id = ?", kbID).
		Updates(map[string]interface{}{
			"token_num": gorm.Expr("token_num - ?", current.TokenNum),
			"chunk_num": gorm.Expr("chunk_num - ?", current.ChunkNum),
		})
	if result.Error != nil {
		return result.Error
	}
	if result.RowsAffected == 0 {
		return fmt.Errorf("knowledgebase not found")
	}
	return nil
}

func (s *DocumentService) clearKBChunkNumWhenRerun(doc *entity.Document) error {
	if doc == nil {
		return fmt.Errorf("document is nil")
	}
	return dao.GetDB().Model(&entity.Knowledgebase{}).Where("id = ?", doc.KbID).Updates(map[string]interface{}{
		"token_num": gorm.Expr("token_num - ?", doc.TokenNum),
		"chunk_num": gorm.Expr("chunk_num - ?", doc.ChunkNum),
	}).Error
}

func (s *DocumentService) ParseDocuments(ctx context.Context, datasetID, userID string, docIDs []string) ([]*service.ParseDocumentResponse, error) {
	// deduplicate the document id
	uniqueDocIDs := common.Deduplicate(docIDs)
	if uniqueDocIDs == nil || len(uniqueDocIDs) == 0 {
		return nil, fmt.Errorf("no documents to parse")
	}

	var responses []*service.ParseDocumentResponse

	// query database, if the document ids are valid
	for _, docID := range uniqueDocIDs {
		doc, err := s.documentDAO.GetByID(ctx, dao.DB, docID)
		if err != nil {
			errorMessage := err.Error()
			responses = append(responses, &service.ParseDocumentResponse{
				DocumentID: docID,
				Result:     errorMessage,
			})
			continue
		}
		if doc == nil {
			errorMessage := "no such document"
			responses = append(responses, &service.ParseDocumentResponse{
				DocumentID: docID,
				Result:     errorMessage,
			})
			continue
		}

		if doc.Status != nil && *doc.Status != "0" {
			errorMessage := fmt.Sprintf("document %s is already parsed", docID)
			responses = append(responses, &service.ParseDocumentResponse{
				DocumentID: docID,
				Result:     errorMessage,
			})
			continue
		}

	}

	common.Info(fmt.Sprintf("parse documents, dataset: %s, documents: %v", datasetID, docIDs))
	return responses, nil
}

// StopParseDocuments stops parsing for the given documents in a dataset.
// It requests stop for the associated ingestion tasks.
// Returns a map with success_count and optionally errors.
func (s *DocumentService) StopParseDocuments(ctx context.Context, datasetID string, docIDs []string) (map[string]interface{}, error) {
	deduped := common.Deduplicate(docIDs)
	if len(deduped) == 0 {
		return nil, fmt.Errorf("no document IDs provided")
	}

	docs, err := s.validateDocsInDataset(ctx, deduped, datasetID)
	if err != nil {
		// Mirror the Python parse/stop endpoint's "Documents not found" message.
		var notInDataset *documentsNotInDatasetError
		if errors.As(err, &notInDataset) {
			quoted := make([]string, len(notInDataset.ids))
			for i, id := range notInDataset.ids {
				quoted[i] = "'" + id + "'"
			}
			return nil, fmt.Errorf("Documents not found: [%s]", strings.Join(quoted, ", "))
		}
		return nil, err
	}

	var errs []string
	successCount := 0
	for _, doc := range docs {
		if cancelErr := s.CancelDocParse(ctx, doc); cancelErr != nil {
			if errors.Is(cancelErr, errParseNotRunning) {
				// Mirror the Python /documents/stop endpoint's message.
				errs = append(errs, "Can't stop parsing document that has not started or already completed")
			} else {
				errs = append(errs, cancelErr.Error())
			}
			continue
		}
		successCount++
	}

	result := map[string]interface{}{"success_count": successCount}
	if len(errs) > 0 {
		result["errors"] = errs
	}
	return result, nil
}

// documentsNotInDatasetError carries the ids that are missing from (or do not
// belong to) a dataset so each endpoint can format its own contract message.
type documentsNotInDatasetError struct {
	datasetID string
	ids       []string
}

// Error mirrors the Python delete endpoint's message.
func (e *documentsNotInDatasetError) Error() string {
	return fmt.Sprintf("These documents do not belong to dataset %s or Document not found: %s", e.datasetID, strings.Join(e.ids, ", "))
}

// validateDocsInDataset deduplicates IDs, fetches the documents, and ensures
// every document exists and belongs to the given dataset. Returns the resolved
// documents.
func (s *DocumentService) validateDocsInDataset(ctx context.Context, docIDs []string, datasetID string) ([]*entity.Document, error) {
	docs, err := s.documentDAO.GetByIDs(ctx, dao.DB, docIDs)
	if err != nil {
		return nil, fmt.Errorf("failed to fetch documents: %w", err)
	}
	invalid := make([]string, 0)
	if len(docs) != len(docIDs) {
		found := make(map[string]struct{}, len(docs))
		for _, d := range docs {
			found[d.ID] = struct{}{}
		}
		for _, id := range docIDs {
			if _, ok := found[id]; !ok {
				invalid = append(invalid, id)
			}
		}
	} else {
		for _, d := range docs {
			if d.KbID != datasetID {
				invalid = append(invalid, d.ID)
			}
		}
	}
	if len(invalid) > 0 {
		return nil, &documentsNotInDatasetError{datasetID: datasetID, ids: invalid}
	}
	return docs, nil
}

// errParseNotRunning is returned by CancelDocParse when the document has no
// in-flight ingestion task and is not already stopped. Callers map it to their
// endpoint-specific message (the Python /documents/ingest and /documents/stop messages differ).
var errParseNotRunning = errors.New("parse task is not in running status")

// CancelDocParse stops the ingestion task for the document by calling
// RequestStop (STOPPING).
// It returns errParseNotRunning if the document has neither an in-flight
// ingestion task (CREATED/SCHEDULED/RUNNING/STOPPING) nor an already stopped
// task (STOPPED).
func (s *DocumentService) CancelDocParse(ctx context.Context, doc *entity.Document) error {
	task, err := s.ingestionTaskDAO.GetByDocumentID(ctx, dao.DB, doc.ID)
	if err != nil {
		return fmt.Errorf("failed to get ingestion task for %s: %w", doc.ID, err)
	}

	inFlight := task != nil && common.IsActiveTaskStatus(task.Status)
	isStopped := task != nil && task.Status == common.STOPPED
	if !inFlight && !isStopped {
		return errParseNotRunning
	}

	if inFlight {
		if _, err = s.ingestionTaskSvc.RequestStop(ctx, task.ID); err != nil {
			return fmt.Errorf("failed to stop ingestion task %s: %w", task.ID, err)
		}
	}

	return nil
}

func (s *DocumentService) resetDocumentForReparse(ctx context.Context, doc *entity.Document, tenantID string, parserID *string, pipelineID *string) error {
	updates := map[string]interface{}{
		"progress": 0,
	}
	if parserID != nil {
		updates["parser_id"] = *parserID
	}
	if pipelineID != nil {
		updates["pipeline_id"] = *pipelineID
	}

	if err := s.documentDAO.UpdateByID(ctx, dao.DB, doc.ID, updates); err != nil {
		return errors.New("document not found")
	}

	if doc.TokenNum > 0 {
		decremented, err := s.decrementDocumentAndKBCountersForReparse(doc)
		if err != nil {
			return errors.New("document not found")
		}
		if !decremented {
			return nil
		}
		if s.docEngine != nil {
			indexName := fmt.Sprintf("ragflow_%s", tenantID)
			s.deleteChunkImages(ctx, doc, indexName)
			if err = s.deleteSourceChunks(ctx, tenantID, doc.KbID, doc.ID); err != nil {
				return err
			}
		}
	}

	return nil
}

func (s *DocumentService) deleteChunkImages(ctx context.Context, doc *entity.Document, indexName string) {
	if doc == nil {
		return
	}
	_ = s.deleteDocumentChunkImages(ctx, indexName, doc.KbID, doc.ID)
}

// deleteDocumentChunkImages removes source chunk image objects in bounded
// search batches. Repeating the operation is safe because deleting an absent
// object is a no-op.
func (s *DocumentService) deleteDocumentChunkImages(ctx context.Context, indexName, datasetID, documentID string) error {
	if s.docEngine == nil {
		return nil
	}
	storageImpl := storage.GetStorageFactory().GetStorage()
	if storageImpl == nil {
		return nil
	}

	const pageSize = 1000
	for offset := 0; ; offset += pageSize {
		batchCtx, cancel := context.WithTimeout(ctx, cleanupBatchTimeout)
		result, err := s.docEngine.Search(batchCtx, &enginetypes.SearchRequest{
			IndexNames:   []string{indexName},
			KbIDs:        []string{datasetID},
			Offset:       offset,
			Limit:        pageSize,
			SelectFields: []string{"id", "img_id", "compile_kwd"},
			Filter:       map[string]interface{}{"doc_id": documentID},
		})
		if err != nil {
			cancel()
			return err
		}
		if result == nil || len(result.Chunks) == 0 {
			cancel()
			return nil
		}
		for _, chunk := range result.Chunks {
			if strings.TrimSpace(documentStoreString(chunk["compile_kwd"])) != "" {
				continue
			}
			imageKey, ok := chunkImageStorageKey(datasetID, chunk)
			if !ok || !storageImpl.ObjExist(batchCtx, datasetID, imageKey) {
				continue
			}
			if err := storageImpl.Remove(batchCtx, datasetID, imageKey); err != nil {
				cancel()
				return err
			}
		}
		cancel()
		if int64(offset+len(result.Chunks)) >= result.Total {
			return nil
		}
	}
}

func chunkImageStorageKey(defaultBucket string, chunk map[string]interface{}) (string, bool) {
	imgID := firstStringField(chunk, "img_id")
	if imgID != "" {
		prefix := defaultBucket + "-"
		if strings.HasPrefix(imgID, prefix) && len(imgID) > len(prefix) {
			return strings.TrimPrefix(imgID, prefix), true
		}
		return imgID, true
	}

	chunkID := firstStringField(chunk, "id", "_id")
	if chunkID == "" {
		return "", false
	}
	return chunkID, true
}

func firstStringField(m map[string]interface{}, keys ...string) string {
	for _, key := range keys {
		if value, ok := m[key]; ok {
			if s, ok := value.(string); ok {
				return s
			}
		}
	}
	return ""
}

func (s *DocumentService) decrementDocumentAndKBCountersForReparse(doc *entity.Document) (bool, error) {
	decremented := false
	err := dao.DB.Transaction(func(tx *gorm.DB) error {
		result := tx.Model(&entity.Document{}).
			Where("id = ? AND kb_id = ? AND token_num = ? AND chunk_num = ?", doc.ID, doc.KbID, doc.TokenNum, doc.ChunkNum).
			Updates(map[string]interface{}{
				"token_num":        gorm.Expr("token_num - ?", doc.TokenNum),
				"chunk_num":        gorm.Expr("chunk_num - ?", doc.ChunkNum),
				"process_duration": gorm.Expr("process_duration - ?", doc.ProcessDuration),
			})
		if result.Error != nil {
			return result.Error
		}
		if result.RowsAffected == 0 {
			return nil
		}
		decremented = true

		return tx.Model(&entity.Knowledgebase{}).
			Where("id = ?", doc.KbID).
			Updates(map[string]interface{}{
				"token_num": gorm.Expr("token_num - ?", doc.TokenNum),
				"chunk_num": gorm.Expr("chunk_num - ?", doc.ChunkNum),
			}).Error
	})
	return decremented, err
}

func (s *DocumentService) updateDocumentStatusOnly(ctx context.Context, doc *entity.Document, kb *entity.Knowledgebase, status int) error {
	statusStr := strconv.Itoa(status)
	if doc.Status != nil && *doc.Status == statusStr {
		return nil
	}

	previousStatus := interface{}(nil)
	if doc.Status != nil {
		previousStatus = *doc.Status
	}
	if err := s.documentDAO.UpdateByID(ctx, dao.DB, doc.ID, map[string]interface{}{"status": statusStr}); err != nil {
		return errors.New("database error (Document update)")
	}

	if s.docEngine != nil {
		if err := s.updateDocumentChunkAvailability(ctx, kb.TenantID, doc.KbID, doc.ID, status); err != nil {
			// Earlier 1,000-id batches may already carry the new availability.
			return errors.Join(err, s.revertStatusToggle(ctx, kb.TenantID, doc.KbID, doc.ID, statusStr, previousStatus, true, false))
		}
		// The single-document path updates the vision points unconditionally
		// (document_api_service.py:208); a failure restores what was written so
		// a retry is not answered by the equal-status early return.
		if err := forkrun.SetVisionDocAvailability(ctx, s.docEngine, kb.TenantID, doc.KbID, doc.ID, status); err != nil {
			return errors.Join(fmt.Errorf("vision availability update failed: %w", err),
				s.revertStatusToggle(ctx, kb.TenantID, doc.KbID, doc.ID, statusStr, previousStatus, true, true))
		}
	}
	// A status transition changes document availability, not its parsed
	// content. The status event handles dataset-level retraction/re-enable;
	// scheduling a delayed Wiki recompilation here creates duplicate events
	// and a visible 20-second oscillation.
	s.publishKnowledgeCompileStatusChange(ctx, kb.TenantID, doc.KbID, doc.ID, status)
	return nil
}
