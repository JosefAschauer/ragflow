package document

import (
	"context"
	"errors"
	"fmt"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	"ragflow/internal/forkprofile"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/knowledge_compile"
	"ragflow/internal/permission"
	permissionresponse "ragflow/internal/permission/response"
	"ragflow/internal/service"
	"ragflow/internal/service/billing"
	"ragflow/internal/service/datasetversion"
	"ragflow/internal/storage"

	"go.uber.org/zap"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

func (s *DocumentService) GetDocumentStorageAddress(ctx context.Context, doc *entity.Document) (string, string, error) {
	if doc == nil {
		return "", "", fmt.Errorf("document is nil")
	}

	file2DocumentDAO := dao.NewFile2DocumentDAO()
	fileDAO := dao.NewFileDAO()

	mappings, err := file2DocumentDAO.GetByDocumentID(ctx, dao.DB, doc.ID)
	if err != nil {
		return "", "", err
	}

	if len(mappings) > 0 && mappings[0].FileID != nil {
		file, err := fileDAO.GetByID(ctx, dao.DB, *mappings[0].FileID)
		if err != nil {
			return "", "", err
		}

		if file.SourceType == "" || entity.FileSource(file.SourceType) == entity.FileSourceLocal {
			if file.Location == nil || *file.Location == "" {
				return "", "", fmt.Errorf("file location is empty")
			}
			return file.ParentID, *file.Location, nil
		}
	}

	if doc.Location == nil || *doc.Location == "" {
		return "", "", fmt.Errorf("document location is empty")
	}
	return doc.KbID, *doc.Location, nil
}

func (s *DocumentService) DownloadDocument(ctx context.Context, datasetID, docID string) (*DownloadDocumentResp, error) {
	if docID == "" {
		return nil, fmt.Errorf("specify document_id please")
	}
	doc, err := s.documentDAO.GetByID(ctx, dao.DB, docID)
	if err != nil {
		if dao.IsNotFoundErr(err) {
			return nil, ErrDocumentNotFound
		}
		return nil, fmt.Errorf("failed to get document %s: %w", docID, err)
	}
	if doc == nil || doc.KbID != datasetID {
		return nil, ErrDocumentNotFound
	}
	bucket, name, err := s.GetDocumentStorageAddress(ctx, doc)
	if err != nil {
		return nil, err
	}

	storageImpl := storage.GetStorageFactory().GetStorage()
	if storageImpl == nil {
		return nil, fmt.Errorf("storage not initialized")
	}

	data, err := storageImpl.Get(ctx, bucket, name)
	if err != nil {
		return nil, err
	}

	fileName := ""
	if doc.Name != nil {
		fileName = *doc.Name
	}

	return &DownloadDocumentResp{
		Data:        data,
		FileName:    fileName,
		ContentType: "application/octet-stream",
	}, nil
}

// GetDocumentByID get document by ID
func (s *DocumentService) GetDocumentByID(ctx context.Context, id string) (*DocumentResponse, error) {
	document, err := s.documentDAO.GetByID(ctx, dao.DB, id)
	if err != nil {
		return nil, err
	}

	return s.toResponse(ctx, document)
}

// UpdateDocument update document
func (s *DocumentService) UpdateDocument(ctx context.Context, id string, req *UpdateDocumentRequest) (common.ErrorCode, error) {
	if req == nil {
		return common.CodeDataError, errors.New("invalid request payload")
	}

	document, err := s.documentDAO.GetByID(ctx, dao.DB, id)
	if err != nil {
		if dao.IsNotFoundErr(err) {
			return common.CodeDataError, errors.New("document not found")
		}
		return common.CodeServerError, err
	}

	if err = validateImmutableDocumentFields(document, immutableDocumentFields{
		chunkNum:            req.ChunkNum,
		chunkNumRequestName: "chunk_num",
		tokenNum:            req.TokenNum,
		tokenNumRequestName: "token_num",
		progress:            req.Progress,
		progressMsg:         req.ProgressMsg,
	}); err != nil {
		return common.CodeDataError, err
	}

	if req.Name == nil {
		return common.CodeSuccess, nil
	}
	if code, err := s.validateDocumentName(ctx, document, *req.Name); err != nil {
		return code, err
	}
	kb, err := s.kbDAO.GetByID(ctx, dao.DB, document.KbID)
	if err != nil {
		return common.CodeServerError, err
	}
	if err = s.updateDocumentNameOnly(ctx, document, kb, *req.Name); err != nil {
		return common.CodeServerError, err
	}
	return common.CodeSuccess, nil
}

// ApplyDocCounts records a pipeline run's chunk/token/duration counts on the
// document and rolls the change into its knowledge base aggregate. It is
// idempotent per document: the document row holds this document's own counts, so
// re-applying the same run - e.g. an at-least-once task redelivery that re-runs
// the pipeline - sets the same document values and adjusts the knowledge base by
// a zero delta. It also carries a changed count (a re-parse producing a
// different result) correctly, since only the delta reaches the aggregate. The
// document row is locked so the read-modify-write of its current counts is
// atomic against a concurrent apply, and the aggregate is clamped at zero.
func (s *DocumentService) ApplyDocCounts(ctx context.Context, docID, kbID string, chunkNum, tokenNum int, duration float64) error {
	return dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var doc entity.Document
		if err := tx.WithContext(ctx).Clauses(clause.Locking{Strength: "UPDATE"}).
			Where("id = ? AND kb_id = ?", docID, kbID).
			First(&doc).Error; err != nil {
			return err
		}

		chunkDelta := int64(chunkNum) - doc.ChunkNum
		tokenDelta := int64(tokenNum) - doc.TokenNum

		// Set the document to this run's absolute counts.
		if err := tx.WithContext(ctx).Model(&entity.Document{}).
			Where("id = ? AND kb_id = ?", docID, kbID).
			Updates(map[string]interface{}{
				"chunk_num":        int64(chunkNum),
				"token_num":        int64(tokenNum),
				"process_duration": duration,
			}).Error; err != nil {
			return err
		}

		// Roll only the delta into the knowledge base aggregate; a re-applied run
		// contributes zero. Clamp at zero so a stale aggregate cannot go negative.
		if chunkDelta == 0 && tokenDelta == 0 {
			return nil
		}
		return tx.WithContext(ctx).Model(&entity.Knowledgebase{}).
			Where("id = ?", kbID).
			Updates(map[string]interface{}{
				"chunk_num": gorm.Expr("CASE WHEN chunk_num + ? >= 0 THEN chunk_num + ? ELSE 0 END", chunkDelta, chunkDelta),
				"token_num": gorm.Expr("CASE WHEN token_num + ? >= 0 THEN token_num + ? ELSE 0 END", tokenDelta, tokenDelta),
			}).Error
	})
}

// UpdateRunState mirrors live progress into the document row when
// the existing progress log cannot be read. It intentionally leaves the log
// untouched so a later event can retry seeding and append it safely.
func (s *DocumentService) UpdateRunState(ctx context.Context, docID string, progress float64) error {
	updates := map[string]interface{}{
		"progress": progress,
	}
	if doc, err := s.documentDAO.GetByID(ctx, dao.DB, docID); err != nil {
		return err
	} else if doc != nil && doc.ProcessBeginAt != nil {
		duration := time.Since(*doc.ProcessBeginAt).Seconds()
		if duration < 0 {
			duration = 0
		}
		updates["process_duration"] = duration
	}
	return s.documentDAO.UpdateByID(ctx, dao.DB, docID, updates)
}

// DeleteDocument delete document — delegates to full cleanup logic.
func (s *DocumentService) DeleteDocument(ctx context.Context, id string) error {
	// The dataset is resolved before the delete: once the document row is gone
	// there is nothing left to read the owning dataset from, and the version
	// would have nowhere to attach. Its name is captured here for the same
	// reason.
	doc, kb, err := s.resolveDocAndKB(ctx, id)
	if err != nil {
		return err
	}
	change := documentVersionChange(entity.DatasetVersionChangeActionDelete, doc)
	// The number is reserved before the document goes. The row itself has to be
	// written after the removal - there is nothing to describe until it lands - so
	// pinning the number first is what keeps the two apart from another writer's
	// version, and what lets a failed write be retried onto the number the
	// removal belongs to instead of taking a later one.
	version, err := datasetversion.ReserveVersion(ctx, dao.DB, kb.ID)
	if err != nil {
		return err
	}
	if err = s.deleteDocumentFull(ctx, id); err != nil {
		return err
	}
	// The history is part of the delete: a version that cannot be stored fails
	// the request, so a removal is never silent to a restore.
	return recordDeleteVersion(ctx, kb.ID, version, []entity.DatasetVersionChange{change})
}

// DeleteDocuments deletes multiple documents under a dataset.
//
//	ids: specific document IDs; deleteAll: delete all docs in the dataset.
//	Returns the number of successfully deleted documents.
func (s *DocumentService) DeleteDocuments(ctx context.Context, ids []string, deleteAll bool, datasetID string) (int, error) {
	return s.deleteDocuments(ctx, ids, deleteAll, datasetID, true)
}

// DeleteDocumentsForRestore removes documents as part of a content restore
// rather than because the user asked to. The restore records the whole
// transition in its own version, so a delete version here would put a
// "documents deleted" entry in the history that no one requested, describing an
// intermediate state that never existed outside the restore. The documents are
// still removed, so the checkpoint the restore wrote can bring them back.
func (s *DocumentService) DeleteDocumentsForRestore(ctx context.Context, ids []string, datasetID string) (int, error) {
	return s.deleteDocuments(ctx, ids, false, datasetID, false)
}

func (s *DocumentService) deleteDocuments(ctx context.Context, ids []string, deleteAll bool, datasetID string, recordVersion bool) (int, error) {
	// Deleting the entire dataset requires dataset-level access; deleting
	// explicit documents also accepts direct document grants.
	if deleteAll {
		if err := permission.NewDatabaseChecker(dao.DB).CheckResource(ctx, permission.ResourceRef{Kind: permission.ResourceKindDataset, ID: datasetID}, permission.OperationDeleteContent); err != nil {
			_, permissionErr := permissionresponse.Normalize(err)
			return 0, permissionErr
		}
		if err := dao.DB.Model(&entity.Document{}).
			Where("kb_id = ?", datasetID).
			Pluck("id", &ids).Error; err != nil {
			return 0, fmt.Errorf("failed to query documents: %w", err)
		}
	}
	if len(ids) == 0 {
		return 0, nil
	}
	if err := permission.NewDatabaseChecker(dao.DB).CheckResource(ctx, permission.ResourceRef{Kind: permission.ResourceKindDataset, ID: datasetID}, permission.OperationDeleteContent); err != nil &&
		!errors.Is(err, permission.ErrPermissionDenied) && !errors.Is(err, permission.ErrMembershipNotFound) {
		_, permissionErr := permissionresponse.Normalize(err)
		return 0, permissionErr
	}

	// 3. Deduplicate (before validation so dup count doesn't matter)
	ids = common.Deduplicate(ids)

	// Validate IDs and permissions before mutating any document.
	if !deleteAll {
		documents, err := s.validateDocsInDataset(ctx, ids, datasetID)
		if err != nil {
			return 0, err
		}
		for _, doc := range documents {
			if err := service.CheckDocumentAccess(ctx, doc.ID, datasetID, permission.OperationDeleteContent); err != nil {
				_, permissionErr := permissionresponse.Normalize(err)
				return 0, permissionErr
			}
		}
	}

	// 5. Delete each document (non-critical failures are tolerated per doc)
	// The names are read before the rows go: the version's change set shows
	// which documents were removed, and a removed row has no name left to read.
	// The open-source build keeps no history, so it reads no names either.
	var names map[string]string
	if documentHistoryEnabled {
		names = documentNamesByID(ctx, dao.DB, ids)
	}
	deleted := 0
	var changes []entity.DatasetVersionChange
	if documentHistoryEnabled {
		changes = make([]entity.DatasetVersionChange, 0, len(ids))
	}
	// The number is reserved just before the first removal, for the same reason a
	// single delete reserves it: the row is written after the removals and has to
	// carry the number they were made under. A request whose deletions all fail
	// therefore leaves the number unrecorded, which ReserveVersion documents as
	// harmless - nothing selects a gap as an anchor.
	var deleteVersion int64
	versionReserved := false
	for _, docID := range ids {
		if !versionReserved && documentHistoryEnabled && recordVersion {
			reserved, verr := datasetversion.ReserveVersion(ctx, dao.DB, datasetID)
			if verr != nil {
				return deleted, verr
			}
			deleteVersion = reserved
			versionReserved = true
		}
		if err := s.deleteDocumentFull(ctx, docID); err != nil {
			common.Warn(fmt.Sprintf("DeleteDocuments: failed to delete %s: %v", docID, err))
			continue
		}
		deleted++
		if documentHistoryEnabled {
			changes = append(changes, entity.DatasetVersionChange{
				Entity: entity.DatasetVersionChangeEntityDocument,
				Action: entity.DatasetVersionChangeActionDelete,
				DocID:  docID,
				Name:   names[docID],
			})
		}
	}

	// One version per request: the caller asked for one deletion, and the
	// history records that the dataset's content changed; the change set names
	// the documents it took with it. A restore-driven removal is skipped: the
	// restore's own version already describes where the dataset ended up.
	if documentHistoryEnabled && recordVersion && deleted > 0 {
		if err := recordDeleteVersion(ctx, datasetID, deleteVersion, changes); err != nil {
			return deleted, err
		}
	}

	return deleted, nil
}

// deleteDocumentFull performs full document cleanup. Non-critical failures
// are tolerated (logged and continue). Critical failures (e.g. document or
// KB not found) return an error immediately.
func (s *DocumentService) deleteDocumentFull(ctx context.Context, docID string) error {
	doc, kb, err := s.resolveDocAndKB(ctx, docID)
	if err != nil {
		return err
	}
	unlock := lockDocumentParse(docID)
	defer unlock()

	// A fork-profile document's output goes first, under its run lease, which
	// is held until the document's rows are gone: a live fork run refuses the
	// delete before anything is removed (rebase invariant L24).
	forkGuard, err := forkrun.GuardForkDocuments(ctx, kb.TenantID, doc.KbID, docID)
	if err != nil {
		return err
	}
	defer forkGuard.Release()
	// Keep the row and its files restorable before anything irreversible runs.
	// A failure aborts the delete: the content history promises this document
	// can be put back, and it cannot be if its row was never copied.
	if err := recordDocumentRemovalEE(ctx, doc, kb); err != nil {
		return err
	}
	if err := forkGuard.Purge(); err != nil {
		return err
	}

	// Settle and delete the task before purging its cache state. A conditional
	// delete failure leaves the document and the newly active run intact.
	if err := s.cleanupDocumentTask(ctx, docID, taskTerminalMessageDocumentDeleted); err != nil {
		return err
	}

	// Release an uncommitted parse hold before the document disappears.
	if billingService := billing.Get(); billingService != nil && billingService.Enabled() {
		if releaseErr := billingService.ReleaseDocumentHold(ctx, docID); releaseErr != nil {
			common.Warn(fmt.Sprintf("failed to release billing hold for doc %s: %v", docID, releaseErr))
		}
	}

	variants, taskTypes, typeErr := s.documentKnowledgeCompileTypes(ctx, kb.TenantID, kb.ID, docID)
	if typeErr != nil {
		return fmt.Errorf("resolve knowledge compile types for document %s: %w", docID, typeErr)
	}
	if err := s.deleteDocEngineData(ctx, docID, kb.TenantID, doc.KbID, variants, taskTypes); err != nil {
		return err
	}
	// The doc_deleted commits with the row delete. An error here keeps the row
	// and every compiled row is gone already, so the retraction is enqueued on
	// its own transaction before the error returns.
	ev := deletedEvent{tenantID: kb.TenantID, variants: variants, taskTypes: taskTypes}
	fileIDs, err := s.deleteDocRecordWithCounters(ctx, doc, kb.ID, true, &ev)
	if err != nil {
		s.enqueueDeletedBestEffort(ctx, kb.ID, docID, ev)
		return err
	}

	fileCleanupCtx := context.WithoutCancel(ctx)
	// Preview artifacts are independent of the source-file cleanup. Remove them
	// before the fallible file cleanup so a file cleanup failure cannot orphan
	// them after the document row is gone.
	cleanupPreviewArtifacts(fileCleanupCtx, doc)

	// The mappings went with the document row, so what is left is best-effort:
	// removing the file rows and blobs no mapping references any more. A failure
	// here leaves an unreferenced file behind, which is recoverable; reporting an
	// error would not be, because the document is already gone and the retry
	// cannot reach it. EE keeps the blob for restore via keepFileBlobForDocumentRestore.
	s.cleanupDocumentFiles(fileCleanupCtx, docID, doc.KbID, fileIDs)

	return nil
}

// RemoveDocumentKeepFile removes a document's chunks/metadata and the document
// row, decrementing the KB counters (doc_num/chunk_num/token_num), WITHOUT
// deleting the underlying file record, its storage blob, or its file2document
// mappings. Mirrors Python DocumentService.remove_document — the caller is
// responsible for cleaning up the file2document mappings separately.
//
// Chunk + metadata cleanup is delegated to deleteDocEngineData so the keep-
// file path matches deleteDocumentFull. The doc_deleted event commits with the
// row delete (deleteDocRecordWithCounters); no separate PublishDeleted is
// needed here.
func (s *DocumentService) RemoveDocumentKeepFile(ctx context.Context, docID string) error {
	doc, kb, err := s.resolveDocAndKB(ctx, docID)
	if err != nil {
		return err
	}
	unlock := lockDocumentParse(docID)
	defer unlock()

	// Reserved before the cleanup runs, for the same reason DeleteDocument does:
	// the row is written after the removal, so the number has to be pinned first.
	version, err := datasetversion.ReserveVersion(ctx, dao.DB, kb.ID)
	if err != nil {
		return err
	}

	variants, taskTypes, typeErr := s.documentKnowledgeCompileTypes(ctx, kb.TenantID, kb.ID, docID)
	if typeErr != nil {
		return fmt.Errorf("resolve knowledge compile types for document %s: %w", docID, typeErr)
	}
	// The fork output (and its ledger, which the task delete below would drop)
	// goes first, under the run lease held until the rows are gone, so nothing
	// a fork run wrote is orphaned (rebase invariant L24).
	forkGuard, err := forkrun.GuardForkDocuments(ctx, kb.TenantID, kb.ID, docID)
	if err != nil {
		return err
	}
	defer forkGuard.Release()
	if err := forkGuard.Purge(); err != nil {
		return err
	}

	// Settle and delete the task before purging its cache state. Active workers
	// must be stopped before this path can run.
	if err := s.cleanupDocumentTask(ctx, docID, taskTerminalMessageDocumentRemoved); err != nil {
		return err
	}
	if _, delErr := s.taskDAO.DeleteByDocIDs(ctx, dao.DB, []string{docID}); delErr != nil {
		if errors.Is(delErr, context.Canceled) || errors.Is(delErr, context.DeadlineExceeded) {
			return fmt.Errorf("RemoveDocumentKeepFile: failed to delete tasks for %s: %w", docID, delErr)
		}
		common.Warn(fmt.Sprintf("RemoveDocumentKeepFile: failed to delete tasks for %s: %v", docID, delErr))
	}
	if err := s.deleteDocEngineData(ctx, docID, kb.TenantID, doc.KbID, variants, taskTypes); err != nil {
		return err
	}
	// The mappings stay: the caller is expected to remove them separately, and
	// this path keeps the file row and blob alive.
	ev := deletedEvent{tenantID: kb.TenantID, variants: variants, taskTypes: taskTypes}
	if _, err := s.deleteDocRecordWithCounters(ctx, doc, kb.ID, false, &ev); err != nil {
		s.enqueueDeletedBestEffort(ctx, kb.ID, docID, ev)
		return err
	}
	if err := recordDeleteVersion(ctx, kb.ID, version,
		[]entity.DatasetVersionChange{documentVersionChange(entity.DatasetVersionChangeActionDelete, doc)}); err != nil {
		return err
	}
	cleanupPreviewArtifacts(context.WithoutCancel(ctx), doc)
	return nil
}

// InsertDocument creates a document row and increments the owning KB's doc_num
// counter in a single transaction. Mirrors Python DocumentService.insert, which
// updates dataset/document counters on insert. The document's ID and timestamps
// are populated by the caller / model hooks before insertion.
//
// For a fork-profile dataset the same transaction writes the document's
// fork_document_config: a full snapshot of the dataset's fork config with
// forkOverride over it (the local upload's admitted form keys, or a
// dataset-file link's carried source ocr_override; nil on every other
// path), as every fork insert path stores a copy of the dataset's
// config (rebase invariant L18). The snapshot is returned (nil for other
// datasets); doc.ParserConfig stays the upstream column. Lock order (L18):
// the new document row, the knowledgebase row (doc_num), the profile row, the
// new fork_document_config row.
func (s *DocumentService) InsertDocument(ctx context.Context, doc *entity.Document, forkOverride map[string]any) (map[string]any, error) {
	var forkConfig map[string]any
	err := dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var err error
		forkConfig, err = s.insertDocumentTx(ctx, tx, doc, forkOverride)
		return err
	})
	if err != nil {
		return nil, err
	}
	return forkConfig, nil
}

// insertDocumentTx is InsertDocument's body on the caller's transaction.
func (s *DocumentService) insertDocumentTx(ctx context.Context, tx *gorm.DB, doc *entity.Document, forkOverride map[string]any) (map[string]any, error) {
	if doc.UserID == "" {
		doc.UserID = doc.CreatedBy
	}
	if err := tx.Create(doc).Error; err != nil {
		return nil, fmt.Errorf("failed to create document: %w", err)
	}
	// Guard the counter bump with RowsAffected: documents.kb_id has no DB-level
	// FK, so Create can succeed against a non-existent KB and the Update would
	// then report a nil error with 0 rows touched, silently desyncing doc_num.
	// Roll the whole transaction back in that case (mirrors the counter checks
	// in deleteDocRecordWithCounters).
	result := tx.Model(&entity.Knowledgebase{}).
		Where("id = ?", doc.KbID).
		Update("doc_num", gorm.Expr("doc_num + 1"))
	if result.Error != nil {
		return nil, fmt.Errorf("failed to increment doc_num for KB %s: %w", doc.KbID, result.Error)
	}
	if result.RowsAffected == 0 {
		return nil, fmt.Errorf("knowledgebase %s not found", doc.KbID)
	}
	if err := grantDocumentOwnerEE(ctx, tx, doc); err != nil {
		return nil, fmt.Errorf("grant document owner: %w", err)
	}
	// The settings the document is created with are its first recorded state:
	// without them a restore to a version that predates the next edit would
	// have nothing to put back. They are parked for the upload version this
	// flow records at the end - written here, inside the insert transaction,
	// they would have no number to carry.
	parkDocumentParserSettingStates(ctx, tx, []*entity.Document{doc})
	// The metadata is the other half of that first state, and it is empty: a
	// document is created without values, so a restore to the version that
	// added it has to put an empty map back instead of leaving whatever a
	// later edit wrote.
	parkDocumentMetadataState(ctx, []*entity.Document{doc})
	if !forkmode.Enabled() {
		return nil, nil
	}
	return dao.NewForkProfileDAO().SnapshotDocumentConfig(ctx, tx, doc.ID, doc.KbID, forkOverride)
}

// ForkDocumentConfigs returns the fork configs of documents of one dataset for
// a response (Gate F F14): fork is false when the dataset has no fork
// profile. A document of a fork dataset without a row (none exists after the
// one-time backfill; InsertDocument writes the row with the document) maps to
// an empty config.
func (s *DocumentService) ForkDocumentConfigs(ctx context.Context, kbID string, docIDs []string) (map[string]map[string]any, bool, error) {
	fork, err := forkprofile.Any(ctx, dao.DB, []string{kbID})
	if err != nil || !fork {
		return nil, false, err
	}
	configs, err := dao.NewForkProfileDAO().DocumentConfigs(ctx, dao.DB, kbID, docIDs)
	if err != nil {
		return nil, true, err
	}
	for _, id := range docIDs {
		if _, ok := configs[id]; !ok {
			configs[id] = map[string]any{}
		}
	}
	return configs, true, nil
}

// UniqueDocumentName returns a non-colliding document name within the dataset,
// mirroring Python duplicate_name(DocumentService.query, name=..., kb_id=...).
// Returns an error when the existing-name lookup fails so callers never write
// blind and risk duplicated document names.
func (s *DocumentService) UniqueDocumentName(ctx context.Context, kbID, name string) (string, error) {
	return common.UniqueFileName(name, common.NameLimit255, func(candidate string) (bool, error) {
		return s.documentDAO.NameExistsInKB(ctx, dao.DB, kbID, candidate)
	})
}

// resolveDocAndKB loads the document and its knowledgebase, returning both or
// an error.
func (s *DocumentService) resolveDocAndKB(ctx context.Context, docID string) (*entity.Document, *entity.Knowledgebase, error) {
	doc, err := s.documentDAO.GetByID(ctx, dao.DB, docID)
	if err != nil {
		return nil, nil, fmt.Errorf("document not found: %w", err)
	}
	kb, err := s.kbDAO.GetByID(ctx, dao.DB, doc.KbID)
	if err != nil {
		return nil, nil, fmt.Errorf("knowledgebase not found: %w", err)
	}
	return doc, kb, nil
}

// deletedEvent is the doc_deleted a document-row delete enqueues: the tenant
// of the dataset and the variant snapshot taken before the sweeps. Empty
// variants are allowed: the consumer retracts an unscoped event the same way
// (RC-670, RC-671).
type deletedEvent struct {
	tenantID  string
	variants  []string
	taskTypes []string
}

// deleteRetractTimeout bounds the best-effort doc_deleted enqueue; a variable
// so tests can shorten it.
var deleteRetractTimeout = 10 * time.Second

// entries is the backlog entry of the doc_deleted of docID.
func (ev deletedEvent) entries(docID string) []knowledge_compile.BacklogEntry {
	return []knowledge_compile.BacklogEntry{{
		DocID: docID, EventType: string(knowledge_compile.EventTypeDeleted), Variants: ev.variants, TaskTypes: ev.taskTypes,
	}}
}

// enqueueDeletedBestEffort enqueues the document's doc_deleted on its own
// transaction, for an exit that keeps the document row after the first sweep
// removed the document's rows: the compiled products stay in the dataset-level
// output until the retraction runs, and a retry's variant snapshot would find
// nothing. It runs detached from the request under deleteRetractTimeout and
// returns nothing: the caller returns its own original error. A failure is
// logged (DELETE-RETRACT-PENDING). The event is only enqueued for a dataset
// that is already scheduled.
func (s *DocumentService) enqueueDeletedBestEffort(ctx context.Context, datasetID, docID string, ev deletedEvent) {
	ectx, cancel := context.WithTimeout(context.WithoutCancel(ctx), deleteRetractTimeout)
	defer cancel()
	var after func()
	err := dao.DB.WithContext(ectx).Transaction(func(tx *gorm.DB) error {
		enqueued, err := knowledge_compile.EnqueueTx(tx, ev.tenantID, datasetID, ev.entries(docID),
			knowledge_compile.EnqueueOptions{OnlyIfScheduled: true})
		if err != nil {
			return err
		}
		after = enqueued
		return nil
	})
	if err != nil {
		common.Warn("document delete: DELETE-RETRACT-PENDING",
			zap.String("document_id", docID), zap.Error(err))
		return
	}
	after()
}

// deleteDocEngineData removes chunks and metadata from the document engine.
// No-op when the engine is nil. Callers pass the resolved compile variants and
// task types so the file-delete hot path does not search for them twice.
//
// The document's rows are fenced against a dirty Wiki compile the way the
// re-parse cleanup fences them (RC-649): bump 1 (B1), the {doc_id} sweep (S),
// bump 2 (B2), the final sweep (S2), then the metadata delete. A compile that
// claimed before B1 has its product write refused, or its write lands before
// B1 commits and S removes it; one that claimed between the bumps is refused
// after B2, or its write lands before and S2 removes it. B1 failing changes
// nothing in the engine. After S the rows are gone, so B2 and S2 run detached
// from the request under their own bounds.
//
// The doc_deleted (D) is not published here on success: it commits with the
// document row delete (deleteDocRecordWithCounters), after S2, so every
// accepted write's doc_completed is either ahead of D in the backlog (D's
// retraction strips what it merged) or finds no row. The two exits after S that
// keep the document row (a failed B2 or S2, and the metadata delete) enqueue D
// best effort on its own transaction (enqueueDeletedBestEffort) before they
// return: the rows are gone and the retry's variant snapshot would find none.
// An exit before S (no engine, the store set, B1, the first sweep) enqueues
// nothing: the row and the compiled rows stay, and the retry's snapshot still
// finds them.
func (s *DocumentService) deleteDocEngineData(ctx context.Context, docID, tenantID, kbID string, variants, taskTypes []string) error {
	if s.docEngine == nil {
		return nil
	}
	indexName := fmt.Sprintf("ragflow_%s", tenantID)
	// The stores the sweeps run on are read before bump 1, so a failed read
	// changes nothing (STORE-SET-FAILED).
	stores, err := s.documentRowStores(ctx, kbID)
	if err != nil {
		return err
	}
	if err := bumpDocumentWikiDirty(ctx, docID); err != nil {
		return fmt.Errorf("bump the Wiki dirty revision of document %s before its delete: %w", docID, err)
	}
	if err := s.sweepDocumentStores(ctx, stores, docID, indexName, kbID); err != nil {
		return err
	}
	fenceCtx := context.WithoutCancel(ctx)
	fenceErr := bumpDocumentWikiDirty(fenceCtx, docID)
	if fenceErr != nil {
		fenceErr = fmt.Errorf("bump the Wiki dirty revision of document %s after its delete: %w", docID, fenceErr)
	} else if err := s.sweepDocumentStores(fenceCtx, stores, docID, indexName, kbID); err != nil {
		fenceErr = fmt.Errorf("final sweep: %w", err)
	}
	// The chunk history is deliberately kept: a content version recorded before
	// this delete can put the document back, and the chunks it restores are read
	// from that history. The removed-document cleanup drops both when the owner
	// deletes the removal row.
	ev := deletedEvent{tenantID: tenantID, variants: variants, taskTypes: taskTypes}
	if fenceErr != nil {
		s.enqueueDeletedBestEffort(ctx, kbID, docID, ev)
		return fenceErr
	}
	if s.metadataSvc != nil {
		if err := s.DeleteDocumentAllMetadata(ctx, docID); err != nil {
			s.enqueueDeletedBestEffort(ctx, kbID, docID, ev)
			return err
		}
	}
	return nil
}

// sweepDocumentStores sweeps the document's rows from each store in order, the
// router first and the compile store last (RC-650 K4): the callers read the
// variant snapshot from the compile store before the first sweep, and a failed
// router sweep leaves the compile rows, and so the retry's snapshot, intact.
// The first failing store ends the sweep.
func (s *DocumentService) sweepDocumentStores(ctx context.Context, stores []engine.DocEngine, docID, indexName, kbID string) error {
	for _, de := range stores {
		if err := s.sweepDocumentChunks(ctx, de, docID, indexName, kbID); err != nil {
			return err
		}
	}
	return nil
}

// sweepDocumentChunks deletes every row of the document ({doc_id}) from de,
// retrying once under a fresh deadline.
func (s *DocumentService) sweepDocumentChunks(ctx context.Context, de engine.DocEngine, docID, indexName, kbID string) error {
	deleteCtx, cancel := context.WithTimeout(ctx, cleanupBatchTimeout)
	_, delErr := de.DeleteChunks(deleteCtx, map[string]interface{}{"doc_id": docID}, indexName, kbID)
	if delErr != nil && deleteCtx.Err() == nil {
		// Retry once under a fresh deadline: reusing deleteCtx would start the
		// second attempt with whatever time the first attempt left over.
		retryCtx, retryCancel := context.WithTimeout(ctx, cleanupBatchTimeout)
		_, delErr = de.DeleteChunks(retryCtx, map[string]interface{}{"doc_id": docID}, indexName, kbID)
		retryCancel()
	}
	cancel()
	if delErr != nil {
		common.Warn(fmt.Sprintf("deleteDocEngineData: failed to delete chunks for %s: %v", docID, delErr))
		return fmt.Errorf("delete chunks for document %s: %w", docID, delErr)
	}
	return nil
}

// deleteDocRecordWithCounters hard-deletes the document row and decrements the
// KB counters in a single transaction. Counters are only decremented when a
// document row was actually removed (RowsAffected > 0), guarding against
// double-decrement on retries or concurrent deletes.
//
// When dropMappings is set, the document's file2document rows are deleted in
// the same transaction and the referenced file ids are returned for the
// caller's best-effort cleanup. The mappings belong in this transaction because
// they are the only thing that keeps the file rows and their blobs reachable:
// deleting them after the document row has already committed turned a mapping
// failure into "the delete reports an error although the document is gone",
// and the retry cannot do anything about it because the row is gone.
//
// With a non-nil deleted event the transaction ends with the document's
// doc_deleted (RC-649 U7d): EnqueueTx with OnlyIfScheduled, so a dataset
// without a scheduling row gets no event and no row. The event is appended only
// when this call removed the row (RowsAffected > 0), so a retry or a concurrent
// delete appends nothing. The knowledge_compile_docs row is locked last, after
// the document, knowledgebase and fork config rows (L18); a failed enqueue
// rolls the whole delete back (DELETE-ENQUEUE-FAILED). The wake-up runs after
// the commit.
func (s *DocumentService) deleteDocRecordWithCounters(ctx context.Context, doc *entity.Document, kbID string, dropMappings bool, deleted *deletedEvent) ([]string, error) {
	var fileIDs []string
	var after func()
	err := dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		fileIDs = nil
		after = nil
		if dropMappings {
			mappings, mapErr := s.file2DocumentDAO.GetByDocumentID(ctx, tx, doc.ID)
			if mapErr != nil {
				return fmt.Errorf("load the file mappings of document %s: %w", doc.ID, mapErr)
			}
			fileIDs = uniqueFileIDs(mappings)
			// Idempotent, and still right when the row was already gone: the
			// mappings have to go either way, otherwise nothing references the
			// file rows and nothing can find them again. They go before the
			// document row, in RebuildConnector's order (file2document,
			// document), so the two transactions cannot deadlock on one
			// document.
			if delErr := s.file2DocumentDAO.DeleteByDocumentID(ctx, tx, doc.ID); delErr != nil {
				return fmt.Errorf("delete the file mappings of document %s: %w", doc.ID, delErr)
			}
		}

		result := tx.Where("id = ?", doc.ID).Delete(&entity.Document{})
		if result.Error != nil {
			return fmt.Errorf("failed to delete document %s: %w", doc.ID, result.Error)
		}

		removed := result.RowsAffected > 0
		if removed {
			// Rebase invariant L18's lock order: document row, knowledgebase
			// row, then the document's fork config row.
			result = tx.Model(&entity.Knowledgebase{}).
				Where("id = ?", kbID).
				Updates(map[string]interface{}{
					"doc_num":   gorm.Expr("doc_num - 1"),
					"chunk_num": gorm.Expr("chunk_num - ?", doc.ChunkNum),
					"token_num": gorm.Expr("token_num - ?", doc.TokenNum),
				})
			if result.Error != nil {
				return fmt.Errorf("failed to decrement counters for KB %s: %w", kbID, result.Error)
			}
			if result.RowsAffected == 0 {
				return fmt.Errorf("knowledgebase %s not found", kbID)
			}
		}
		if forkmode.Enabled() {
			if err := dao.NewForkProfileDAO().DeleteDocumentConfigs(ctx, tx, []string{doc.ID}); err != nil {
				return fmt.Errorf("failed to delete fork config of document %s: %w", doc.ID, err)
			}
		}
		if deleted != nil && removed {
			enqueued, err := knowledge_compile.EnqueueTx(tx, deleted.tenantID, kbID, deleted.entries(doc.ID),
				knowledge_compile.EnqueueOptions{OnlyIfScheduled: true})
			if err != nil {
				return fmt.Errorf("DELETE-ENQUEUE-FAILED: %w", err)
			}
			after = enqueued
		}
		return nil
	})
	if err != nil {
		return nil, err
	}
	if after != nil {
		after()
	}
	return fileIDs, nil
}

func (s *DocumentService) rollbackAddFileFromKBError(ctx context.Context, doc *entity.Document, kbID string, err error) error {
	// The rollback runs before the mapping is created, so there is nothing to
	// drop beyond the document row and its counters.
	if _, cleanupErr := s.deleteDocRecordWithCounters(ctx, doc, kbID, false, nil); cleanupErr != nil {
		return fmt.Errorf("%w; rollback cleanup failed: %w", err, cleanupErr)
	}
	return err
}

// uniqueFileIDs lists the distinct file ids a document's mappings point at.
func uniqueFileIDs(mappings []*entity.File2Document) []string {
	seen := make(map[string]bool, len(mappings))
	fileIDs := make([]string, 0, len(mappings))
	for _, m := range mappings {
		if m == nil || m.FileID == nil || seen[*m.FileID] {
			continue
		}
		seen[*m.FileID] = true
		fileIDs = append(fileIDs, *m.FileID)
	}
	return fileIDs
}

// cleanupDocumentFiles drops the file rows and storage blobs of files no
// document references any more. It receives the ids read while the document's
// mappings were deleted inside the delete transaction, so the mappings are
// already gone and every step here is best-effort: a failure leaves an
// unreferenced file behind, which a later sweep can collect, instead of a
// document that reports a failed delete while being gone.
//
// A file is only hard-deleted when it is a knowledgebase-owned upload
// (source_type == knowledgebase); files linked from file management keep their
// row and blob, only the mapping is removed.
func (s *DocumentService) cleanupDocumentFiles(ctx context.Context, docID, kbID string, fileIDs []string) {
	// For each file, only delete the record and blob when it is a
	// knowledgebase-owned upload and no other doc references it
	for _, fileID := range fileIDs {
		remaining, remErr := s.file2DocumentDAO.GetByFileID(ctx, dao.DB, fileID)
		if remErr != nil {
			common.Warn(fmt.Sprintf("Document file cleanup: failed to check remaining f2d for %s: %v", fileID, remErr))
			continue
		}
		if len(remaining) > 0 {
			continue
		}

		fileDAO := dao.NewFileDAO()
		file, fErr := fileDAO.GetByID(ctx, dao.DB, fileID)
		if fErr != nil || file == nil {
			common.Warn(fmt.Sprintf("Document file cleanup: file not found %s: %v", fileID, fErr))
			continue
		}
		if entity.FileSource(file.SourceType) != entity.FileSourceKnowledgebase {
			continue // linked from file management — unlink only, keep the file
		}
		if _, delErr := fileDAO.DeleteByIDs(ctx, dao.DB, []string{fileID}); delErr != nil {
			common.Warn(fmt.Sprintf("Document file cleanup: failed to delete file %s: %v", fileID, delErr))
			continue // keep the blob so the live file row still has its object
		}
		// An edition that keeps content history leaves the blob in storage: the
		// removal row records where it lives, and removing the removed document
		// deletes it.
		if file.Location != nil && *file.Location != "" && !keepFileBlobForDocumentRestore() {
			storageImpl := storage.GetStorageFactory().GetStorage()
			if storageImpl != nil {
				// The object stays while another document of the dataset names
				// its key, and when that cannot be read.
				named, nameErr := s.documentDAO.LocationNamedInKB(ctx, dao.DB, kbID, *file.Location, docID)
				if nameErr != nil {
					common.Warn(fmt.Sprintf("Document file cleanup: kept blob %s/%s, key lookup failed: %v", kbID, *file.Location, nameErr))
					continue
				}
				if named {
					common.Warn(fmt.Sprintf("Document file cleanup: kept blob %s/%s, another document names it", kbID, *file.Location))
					continue
				}
				// Dataset uploads use the KB ID; ParentID is the file-manager folder.
				rmErr := storage.RemoveBlob(ctx, storageImpl, kbID, *file.Location)
				if rmErr != nil {
					common.Warn(fmt.Sprintf("Document file cleanup: failed to remove blob %s/%s: %v", kbID, *file.Location, rmErr))
				}
			}
		}
	}
}
