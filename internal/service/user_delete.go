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
	"fmt"
	"reflect"
	"slices"
	"sort"
	"strings"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/knowledge_compile"
	"ragflow/internal/storage"

	"go.uber.org/zap"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// DeleteUserResult result of delete user operation
type DeleteUserResult struct {
	Username        string   `json:"username"`
	LangfuseCount   int      `json:"langfuse_count"`
	MetadataTable   string   `json:"metadata_table"`
	TenantCount     int      `json:"tenant_count"`
	UserTenantCount int      `json:"user_tenant_count"`
	UserCount       int      `json:"user_count"`
	DeletedDetails  []string `json:"deleted_details"`
}

// compileStoreOf is the user delete's compile-store handle: on the lab's qdrant
// router the view of each dataset's own chunks_ collection, any other engine as
// is. Unit pins replace it.
var compileStoreOf = func(e engine.DocEngine) engine.DocEngine { return engine.CompileStore(e) }

// sameEngine reports whether two engine handles are one store. Handles that
// cannot be compared count as the same: engine.CompileStore returns a new handle
// only for the router, which is a pointer, so an uncomparable handle was
// returned unchanged. reflect.Value.Comparable checks the dynamic types, where
// a == on an interface holding an uncomparable value panics.
func sameEngine(a, b engine.DocEngine) bool {
	if !reflect.ValueOf(a).Comparable() || !reflect.ValueOf(b).Comparable() {
		return true
	}
	return a == b
}

// UserDeletionService removes a user and their associated data. Its zero value uses configured backends.
type UserDeletionService struct {
	engine  engine.DocEngine
	storage storage.Storage
}

type userDeletionData struct {
	ownedTenantID string
	datasets      []entity.Knowledgebase
	documents     []entity.Document
	files         []entity.File
	memories      []entity.Memory
	datasetIDs    []string
	documentIDs   []string
	fileIDs       []string
	docTenants    map[string]string
	datasetNames  map[string]string
	// releasePairs are the objects the committed row transaction's File and
	// commit item rows named; removedFolders the folder rows it deleted.
	// Both are replaced by each attempt of the row transaction.
	releasePairs   []fileObjectPair
	removedFolders []string
	// keptFiles is the set of the user's Files that a surviving document
	// maps, read by the pre-stage before the row transaction; the row
	// transaction keeps it together with its own read.
	keptFiles map[string]string
	// keptLog is the kept Files of the last row-transaction attempt, logged
	// after it commits.
	keptLog []keptFile
	// leases is the keeper of the delete leases the pre-stage took, and
	// leaseTokens their tokens by dataset id: the row transaction checks each
	// before the kc rows go. Both are empty until preStage ran.
	leases      *knowledge_compile.DeleteLeaseKeeper
	leaseTokens map[string]string
}

// newDeleteLeaseKeeper builds the keeper and the context the pre-stage's
// external steps run on. A test wraps it to cancel the parent.
var newDeleteLeaseKeeper = knowledge_compile.NewDeleteLeaseKeeper

// userDeleteLeasedSeam, when a test sets it, runs once the delete leases are
// taken and their dirty claims revoked, before the external pre-stage; its
// error fails the pre-stage. It is nil in production.
var userDeleteLeasedSeam func() error

// userDeleteAttemptSeam, when a test sets it, runs at the top of every attempt of
// the row transaction; its error is the attempt's error. It is nil in production.
var userDeleteAttemptSeam func(attempt int) error

// leaseStepError is the error of a failed pre-stage step: when the keeper
// cancelled leaseCtx because a lease was lost, that cause wrapped with the
// step, otherwise err unchanged. A cancel of the parent leaves the cause
// context.Canceled, which is not a lost lease.
func leaseStepError(leaseCtx context.Context, step string, err error) error {
	if cause := context.Cause(leaseCtx); errors.Is(cause, knowledge_compile.ErrDatasetLeaseLost) {
		return fmt.Errorf("%s: %w", step, cause)
	}
	return err
}

// leasedDatasetIDs returns the ids of the datasets this delete holds a lease on,
// sorted.
func (data *userDeletionData) leasedDatasetIDs() []string {
	ids := make([]string, 0, len(data.leaseTokens))
	for id := range data.leaseTokens {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	return ids
}

// keptFile is one File the delete kept: documentID is a surviving document
// the transaction found mapping it, empty when only the earlier read did.
type keptFile struct {
	name, id, documentID string
}

// logKeptFiles logs the Files the committed delete kept.
func (data *userDeletionData) logKeptFiles() {
	for _, file := range data.keptLog {
		if file.documentID != "" {
			common.Info("File kept: another user's document still links it", zap.String("file", file.name), zap.String("file_id", file.id), zap.String("document_id", file.documentID))
		} else {
			common.Info("File kept; its linking document was deleted during the user delete; released by the repair's owner-gone", zap.String("file", file.name), zap.String("file_id", file.id))
		}
	}
}

// survivingFileLinks returns, for each of fileIDs that a surviving document
// maps, one such document (the smallest id): a surviving document is a
// Document row that exists and is not in deleting. A mapping whose document
// row is missing keeps nothing. The read takes no lock (rebase invariant L18
// does not rank file2document).
func survivingFileLinks(ctx context.Context, db *gorm.DB, fileIDs []string, deleting map[string]struct{}) (map[string]string, error) {
	kept := map[string]string{}
	for start := 0; start < len(fileIDs); start += 1000 {
		var pairs []struct {
			FileID     string
			DocumentID string
		}
		if err := db.WithContext(ctx).Table("file2document").
			Select("file2document.file_id AS file_id, file2document.document_id AS document_id").
			Joins("JOIN document ON document.id = file2document.document_id").
			Where("file2document.file_id IN ?", fileIDs[start:min(start+1000, len(fileIDs))]).
			Order("file2document.file_id, file2document.document_id").Find(&pairs).Error; err != nil {
			return nil, fmt.Errorf("load files other users' documents link: %w", err)
		}
		for _, pair := range pairs {
			if _, deleted := deleting[pair.DocumentID]; deleted {
				continue
			}
			if _, seen := kept[pair.FileID]; !seen {
				kept[pair.FileID] = pair.DocumentID
			}
		}
	}
	return kept, nil
}

func namedID(name, id string) string {
	if name == "" {
		return id
	}
	return fmt.Sprintf("%s (%s)", name, id)
}

func namedDocument(document entity.Document) string {
	if document.Name == nil {
		return document.ID
	}
	return namedID(*document.Name, document.ID)
}

// DeleteTx deletes a user's database rows through the caller-supplied db handle
// and returns a snapshot of the external resources to clean up. Past preStage it
// performs DB mutations only — storage objects, engine data and deletion events are left to
// CleanupUserExternal, which the caller must invoke after db has really committed.
// Pass dao.DB, as the CE caller (admin Service.DeleteUser) does: the row
// transaction commits on return. An outer transaction handle is not supported:
// the pre-stage's fork purge and lease release would run before the outer
// commit, and the lock-conflict retry cannot retry inside it.
func (s UserDeletionService) DeleteTx(ctx context.Context, db *gorm.DB, user *entity.User) (*userDeletionData, *DeleteUserResult, error) {
	data, err := loadUserDeletionData(ctx, db, user.ID)
	if err != nil {
		return nil, nil, err
	}
	// The pre-stage runs before the row transaction while the rows it reads
	// still exist; on its error nothing is committed, so a retry finds the
	// user intact. The fork run leases it takes are held until the row
	// transaction returns (rebase invariant L24).
	docEngine, store := s.backends()
	forkGuard, err := data.preStage(ctx, db, user, docEngine, store)
	if err != nil {
		return nil, nil, err
	}
	defer forkGuard.Release()
	// The delete leases are released on any exit before the commit; after the
	// commit the kc rows are gone with the datasets.
	committed := false
	defer func() {
		if !committed {
			_ = data.leases.Release(ctx)
		}
	}()
	// Finish confirms every lease once and ends the renewal: no touch runs
	// during the row transaction, whose commit-time checks decide from there on.
	if err := data.leases.Finish(ctx); err != nil {
		return nil, nil, fmt.Errorf("failed to delete user data: %w", err)
	}
	// The row transaction alone is retried on a lock conflict: the pre-stage
	// above is done and idempotent. Every attempt repeats the lease checks.
	var result *DeleteUserResult
	attempt := 0
	if err := dao.RetryLockConflicts(ctx, "user delete", func() error {
		attempt++
		if userDeleteAttemptSeam != nil {
			if err := userDeleteAttemptSeam(attempt); err != nil {
				return err
			}
		}
		result = &DeleteUserResult{
			Username:       user.Email,
			DeletedDetails: []string{fmt.Sprintf("Drop user: %s", user.Email)},
		}
		return db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
			return data.deleteDatabaseRows(ctx, tx, user.ID, result)
		})
	}); err != nil {
		return nil, nil, fmt.Errorf("failed to delete user data: %w", err)
	}
	committed = true
	result.DeletedDetails = append(result.DeletedDetails, "Delete done!")
	common.Info("Delete user success with all related data")
	return data, result, nil
}

// backends returns the document engine and storage the delete uses: the
// service's own, or the configured ones.
func (s UserDeletionService) backends() (engine.DocEngine, storage.Storage) {
	docEngine := s.engine
	if docEngine == nil {
		docEngine = engine.Get()
	}
	store := s.storage
	if store == nil {
		store = storage.GetStorageFactory().GetStorage()
	}
	return docEngine, store
}

// preStage is the part of the delete that needs the rows the transaction
// removes, or must refuse with nothing touched: the blocked-task refusal
// (rebase invariant L18), the qdrant memory refusal (L17), the fork run
// leases (L24) and purge (L23), the legacy vision point deletes (L27), and
// on qdrant every per-dataset store drop, while the profile rows still route
// a fork dataset to the bounded engine. It also reads the Files a surviving
// document maps; the row transaction reads them again under its locks
// (RC-153). The returned guard is released by the caller.
func (data *userDeletionData) preStage(ctx context.Context, db *gorm.DB, user *entity.User, docEngine engine.DocEngine, store storage.Storage) (*forkrun.Guard, error) {
	if err := data.refuseBlockedTasks(ctx, db.WithContext(ctx), user.ID, user.Email); err != nil {
		return nil, fmt.Errorf("failed to delete user data: %w", err)
	}
	// The qdrant engine refuses memory messages (rebase invariant L17).
	if docEngine != nil && docEngine.GetType() == "qdrant" && data.ownedTenantID != "" && len(data.memories) > 0 {
		return nil, fmt.Errorf("user owns memories, which the qdrant document engine does not support")
	}
	// The keeper context comes first: the fork guard's purge and the engine
	// drops stop when a lease is lost. DeleteTx installs its own releases only
	// once this returns the guard, so until then any exit, a panic included,
	// releases the guard and the leases here (RC-809).
	keeper, leaseCtx := newDeleteLeaseKeeper(ctx)
	var forkGuard *forkrun.Guard
	staged := false
	defer func() {
		if staged {
			return
		}
		if forkGuard != nil {
			forkGuard.Release()
		}
		_ = keeper.Release(ctx)
	}()
	forkGuard, err := data.guardForkDocuments(leaseCtx, db, docEngine, store)
	if err != nil {
		return nil, leaseStepError(leaseCtx, "hold the fork run leases", err)
	}
	fail := func(step string, err error) (*forkrun.Guard, error) {
		return nil, leaseStepError(leaseCtx, step, err)
	}
	data.leases = keeper
	data.leaseTokens = make(map[string]string, len(data.datasetIDs))
	// Leases are taken in sorted id order: loadUserDeletionData does not sort.
	// The keeper registers each as soon as it is taken, so a later failure
	// releases it. A dataset the dataset route already deleted answers
	// ErrDatasetGone: it is skipped, holds no lease, and the row deletes by its
	// id match nothing.
	ids := slices.Clone(data.datasetIDs)
	sort.Strings(ids)
	for _, id := range ids {
		token, err := knowledge_compile.BeginDeleteLease(leaseCtx, id)
		if errors.Is(err, knowledge_compile.ErrDatasetGone) {
			common.Info("user delete: dataset already deleted, no delete lease taken", zap.String("dataset_id", id))
			continue
		}
		if err != nil {
			return fail("take the delete lease of "+id, err)
		}
		keeper.Add(id, token)
		data.leaseTokens[id] = token
		if err := knowledge_compile.RevokeWikiDirtyClaims(leaseCtx, id); err != nil {
			return fail("revoke the wiki dirty claims of "+id, err)
		}
	}
	if userDeleteLeasedSeam != nil {
		if err := userDeleteLeasedSeam(); err != nil {
			return fail("delete lease seam", err)
		}
	}
	if err := data.preStageExternal(leaseCtx, db, docEngine, forkGuard); err != nil {
		return fail("external pre-stage", err)
	}
	staged = true
	return forkGuard, nil
}

// preStageExternal is the pre-stage's external work, under the leases.
func (data *userDeletionData) preStageExternal(ctx context.Context, db *gorm.DB, docEngine engine.DocEngine, forkGuard *forkrun.Guard) error {
	if err := forkGuard.Purge(); err != nil {
		return err
	}
	if docEngine != nil {
		for _, dataset := range data.datasets {
			// A fork-profile dataset's points leave the legacy vision
			// collection, as on dataset delete; its own vision collections
			// go after the commit.
			if err := forkrun.DeleteDatasetLegacyVision(ctx, docEngine, dataset.TenantID, dataset.ID); err != nil {
				return fmt.Errorf("remove dataset legacy vision points %s: %w", dataset.ID, err)
			}
			// On qdrant the dataset's store is dropped per dataset: a fork
			// dataset's points leave the tenant collection, an upstream
			// dataset's own collection goes. The compile store, the dataset's
			// own chunks_ collection, goes on the view too, whatever the
			// dataset's profile; dropDatasetStoresAfterDelete drops it once
			// more after the commit.
			if docEngine.GetType() == "qdrant" {
				if err := docEngine.DropChunkStore(ctx, IndexName(dataset.TenantID), dataset.ID); err != nil {
					return fmt.Errorf("remove dataset chunks %s: %w", dataset.ID, err)
				}
				if view := compileStoreOf(docEngine); !sameEngine(view, docEngine) {
					if err := view.DropChunkStore(ctx, IndexName(dataset.TenantID), dataset.ID); err != nil {
						return fmt.Errorf("remove dataset compile store %s: %w", dataset.ID, err)
					}
				}
			}
		}
	}
	kept, err := survivingFileLinks(ctx, db, data.fileIDs, data.scope().documents)
	if err != nil {
		return err
	}
	data.keptFiles = kept
	return nil
}

// CleanupUserExternal removes the non-transactional resources of a deleted
// user: storage objects and buckets, engine chunks/metadata, and deletion
// events. The snapshot comes from DeleteTx. Call this only after the handle
// behind the snapshot has really committed. The operation is idempotent —
// already-missing objects and buckets are tolerated — so a caller may replay it.
// Failures are logged and returned as warnings rather than errors: the DB delete
// is already committed and cannot be undone.
func (s UserDeletionService) CleanupUserExternal(ctx context.Context, data *userDeletionData) []string {
	var warnings []string
	docEngine, store := s.backends()
	if err := data.deleteExternalData(ctx, docEngine, store); err != nil {
		common.Warn("user external cleanup failed", zap.Error(err))
		warnings = append(warnings, fmt.Sprintf("- Warning: external data cleanup failed: %v", err))
	}
	if docEngine != nil {
		if docEngine.GetType() == "qdrant" {
			data.dropDatasetStoresAfterDelete(ctx, docEngine)
		}
		if messages := data.dropDatasetVisionAfterDelete(ctx, docEngine); len(messages) > 0 {
			warnings = append(warnings, "- Warning: "+strings.Join(messages, "; "))
		}
	}
	data.logKeptFiles()
	warnings = append(warnings, data.releaseFileObjects(ctx, store)...)

	datasetIDs := make(map[string]struct{}, len(data.datasetIDs))
	for _, id := range data.datasetIDs {
		datasetIDs[id] = struct{}{}
	}
	publishCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 15*time.Second)
	defer cancel()
	publishWarning := false
	for _, document := range data.documents {
		if _, deletingDataset := datasetIDs[document.KbID]; deletingDataset {
			continue
		}
		if err := publishCtx.Err(); err != nil {
			common.Warn("stopped publishing document deletions", zap.Error(err))
			publishWarning = true
			break
		}
		if err := knowledge_compile.PublishDeleted(publishCtx, data.docTenants[document.KbID], document.KbID, document.ID, nil, nil); err != nil {
			common.Warn("failed to publish document deletion", zap.String("document", namedDocument(document)), zap.String("document_id", document.ID), zap.String("dataset", namedID(data.datasetNames[document.KbID], document.KbID)), zap.Error(err))
			publishWarning = true
		}
	}
	if publishWarning {
		warnings = append(warnings, "- Warning: dataset artifact refresh could not be scheduled for some deleted documents.")
	}
	return warnings
}

func loadUserDeletionData(ctx context.Context, db *gorm.DB, userID string) (*userDeletionData, error) {
	db = db.WithContext(ctx)
	var tenants []entity.UserTenant
	if err := db.Where("user_id = ? AND role = ?", userID, "owner").Find(&tenants).Error; err != nil {
		return nil, fmt.Errorf("load owned tenant: %w", err)
	}
	if len(tenants) > 1 {
		return nil, fmt.Errorf("user %s owns more than one tenant", userID)
	}
	data := &userDeletionData{}
	if len(tenants) == 1 {
		data.ownedTenantID = tenants[0].TenantID
	}
	datasetQuery := db.Model(&entity.Knowledgebase{}).Select("id", "tenant_id", "created_by", "name").Where("created_by = ?", userID)
	if data.ownedTenantID != "" {
		datasetQuery = datasetQuery.Or("tenant_id = ?", data.ownedTenantID)
	}
	if err := datasetQuery.Find(&data.datasets).Error; err != nil {
		return nil, fmt.Errorf("load datasets: %w", err)
	}
	data.datasetNames = make(map[string]string, len(data.datasets))
	for _, dataset := range data.datasets {
		data.datasetIDs = append(data.datasetIDs, dataset.ID)
		data.datasetNames[dataset.ID] = dataset.Name
	}
	if err := db.Model(&entity.Document{}).Select("id", "kb_id", "name", "location", "token_num", "chunk_num").Where("created_by = ?", userID).Find(&data.documents).Error; err != nil {
		return nil, fmt.Errorf("load documents: %w", err)
	}
	seenDocuments := make(map[string]struct{}, len(data.documents))
	for _, document := range data.documents {
		seenDocuments[document.ID] = struct{}{}
	}
	for start := 0; start < len(data.datasetIDs); start += 1000 {
		end := min(start+1000, len(data.datasetIDs))
		var documents []entity.Document
		if err := db.Model(&entity.Document{}).Select("id", "kb_id", "name", "location", "token_num", "chunk_num").Where("kb_id IN ?", data.datasetIDs[start:end]).Find(&documents).Error; err != nil {
			return nil, fmt.Errorf("load dataset documents: %w", err)
		}
		for _, document := range documents {
			if _, seen := seenDocuments[document.ID]; !seen {
				data.documents = append(data.documents, document)
				seenDocuments[document.ID] = struct{}{}
			}
		}
	}
	for _, document := range data.documents {
		data.documentIDs = append(data.documentIDs, document.ID)
	}
	// The chunked document deletes walk primary-key order, as every other
	// bulk writer of the lock order does.
	sort.Strings(data.documentIDs)
	data.docTenants = make(map[string]string)
	if len(data.documents) > 0 {
		deletingDatasets := make(map[string]struct{}, len(data.datasetIDs))
		for _, id := range data.datasetIDs {
			deletingDatasets[id] = struct{}{}
		}
		remainingDatasetIDs := make(map[string]struct{})
		for _, document := range data.documents {
			if _, deleting := deletingDatasets[document.KbID]; !deleting {
				remainingDatasetIDs[document.KbID] = struct{}{}
			}
		}
		if len(remainingDatasetIDs) > 0 {
			ids := make([]string, 0, len(remainingDatasetIDs))
			for id := range remainingDatasetIDs {
				ids = append(ids, id)
			}
			for start := 0; start < len(ids); start += 1000 {
				end := min(start+1000, len(ids))
				var datasets []entity.Knowledgebase
				if err := db.Select("id", "tenant_id", "name").Where("id IN ?", ids[start:end]).Find(&datasets).Error; err != nil {
					return nil, fmt.Errorf("load document tenants: %w", err)
				}
				for _, dataset := range datasets {
					data.docTenants[dataset.ID] = dataset.TenantID
					data.datasetNames[dataset.ID] = dataset.Name
				}
			}
			if len(data.docTenants) != len(ids) {
				return nil, fmt.Errorf("some documents refer to missing datasets")
			}
		}
	}
	fileQuery := db.Model(&entity.File{}).Select("id", "parent_id", "tenant_id", "name", "location", "type", "source_type").Where("created_by = ?", userID)
	if data.ownedTenantID != "" {
		fileQuery = fileQuery.Or("tenant_id = ?", data.ownedTenantID)
	}
	if err := fileQuery.Find(&data.files).Error; err != nil {
		return nil, fmt.Errorf("load files: %w", err)
	}
	for _, file := range data.files {
		data.fileIDs = append(data.fileIDs, file.ID)
	}
	if data.ownedTenantID != "" {
		if err := db.Select("id", "tenant_id").Where("tenant_id = ?", data.ownedTenantID).Find(&data.memories).Error; err != nil {
			return nil, fmt.Errorf("load memories: %w", err)
		}
	}
	return data, nil
}

// datasetKeys is the set of storage keys the remaining documents of a
// surviving dataset name, or the error reading it.
type datasetKeys struct {
	named map[string]struct{}
	err   error
}

// remainingDocumentKeys returns the storage keys named by the documents of
// the dataset that are not being deleted.
func remainingDocumentKeys(ctx context.Context, kbID string, deleting map[string]struct{}) (map[string]struct{}, error) {
	var documents []entity.Document
	if err := dao.DB.WithContext(ctx).Model(&entity.Document{}).Select("id", "location").
		Where("kb_id = ? AND location <> ?", kbID, "").Find(&documents).Error; err != nil {
		return nil, err
	}
	keys := make(map[string]struct{}, len(documents))
	for _, document := range documents {
		if _, deleted := deleting[document.ID]; deleted || document.Location == nil {
			continue
		}
		keys[*document.Location] = struct{}{}
	}
	return keys, nil
}

func (data *userDeletionData) deleteExternalData(ctx context.Context, docEngine engine.DocEngine, store storage.Storage) error {
	// External stores cannot join the SQL transaction. The user row is already committed before external cleanup
	// runs, so a failure is reported as a warning rather than reverting the deletion.
	if docEngine == nil && (data.ownedTenantID != "" || len(data.datasets) > 0 || len(data.documents) > 0) {
		return fmt.Errorf("document engine is unavailable for user data cleanup")
	}
	if store == nil && (data.ownedTenantID != "" || len(data.datasets) > 0 || len(data.documents) > 0 || len(data.files) > 0) {
		return fmt.Errorf("storage is unavailable for user data cleanup")
	}
	datasetIDs := make(map[string]struct{}, len(data.datasetIDs))
	for _, id := range data.datasetIDs {
		datasetIDs[id] = struct{}{}
	}
	// In a dataset that survives, a remaining document may name the same key;
	// the object stays for it. Each surviving dataset is read once for the keys
	// its remaining documents name. A deleted dataset's documents are all being
	// deleted with its bucket.
	deletingDocIDs := make(map[string]struct{}, len(data.documents))
	for _, document := range data.documents {
		deletingDocIDs[document.ID] = struct{}{}
	}
	remainingKeys := make(map[string]datasetKeys)
	for _, document := range data.documents {
		if _, deleting := datasetIDs[document.KbID]; deleting {
			continue
		}
		if _, read := remainingKeys[document.KbID]; !read {
			keys, err := remainingDocumentKeys(ctx, document.KbID, deletingDocIDs)
			remainingKeys[document.KbID] = datasetKeys{named: keys, err: err}
		}
	}
	for _, document := range data.documents {
		if document.Location == nil || *document.Location == "" {
			continue
		}
		docNameID := namedDocument(document)
		if keys, surviving := remainingKeys[document.KbID]; surviving {
			if keys.err != nil {
				common.Warn("Document object kept: key lookup failed", zap.String("document", docNameID), zap.String("document_id", document.ID), zap.String("bucket", document.KbID), zap.Error(keys.err))
				continue
			}
			if _, named := keys.named[*document.Location]; named {
				common.Warn("Document object kept: another document names its key", zap.String("document", docNameID), zap.String("document_id", document.ID), zap.String("bucket", document.KbID))
				continue
			}
		}
		if err := store.Remove(ctx, document.KbID, *document.Location); err != nil {
			return fmt.Errorf("remove document %s: %w", docNameID, err)
		}
		common.Info("Removed document object", zap.String("document", docNameID), zap.String("document_id", document.ID), zap.String("dataset", namedID(data.datasetNames[document.KbID], document.KbID)), zap.String("bucket", document.KbID))
	}
	for _, dataset := range data.datasets {
		datasetNameID := namedID(dataset.Name, dataset.ID)
		// Some backends refuse to remove a logical bucket outright. Skip the
		// call when the physical bucket is already gone, as the caller did
		// before bucket removal was made unconditional.
		exists, err := store.BucketExistsWithError(ctx, dataset.ID)
		if err != nil {
			return fmt.Errorf("check dataset bucket %s: %w", dataset.ID, err)
		}
		if !exists {
			continue
		}
		if err := store.RemoveBucket(ctx, dataset.ID); err != nil {
			return fmt.Errorf("remove dataset bucket %s: %w", datasetNameID, err)
		}
		common.Info("Removed dataset bucket", zap.String("dataset", datasetNameID), zap.String("bucket", dataset.ID))
	}
	if data.ownedTenantID != "" {
		downloadBucket := fmt.Sprintf("%s-downloads", data.ownedTenantID)
		exists, err := store.BucketExistsWithError(ctx, downloadBucket)
		if err != nil {
			return fmt.Errorf("check downloads bucket %s: %w", downloadBucket, err)
		}
		if !exists {
			common.Warn("Downloads bucket already missing", zap.String("bucket", downloadBucket))
		} else {
			if err := store.RemoveBucket(ctx, downloadBucket); err != nil {
				return fmt.Errorf("remove downloads bucket %s: %w", downloadBucket, err)
			}
			common.Info("Removed downloads bucket", zap.String("bucket", downloadBucket))
		}
	}
	// The user's File objects and folder buckets are released by
	// releaseFileObjects, from the set the row transaction locked (RC-153):
	// a File another user's surviving document maps keeps its row and its
	// object.
	if docEngine == nil {
		return nil
	}
	if data.ownedTenantID != "" {
		ownedDatasetIDs := make([]string, 0)
		for _, dataset := range data.datasets {
			if dataset.TenantID == data.ownedTenantID {
				ownedDatasetIDs = append(ownedDatasetIDs, dataset.ID)
			}
		}
		// On qdrant the pre-stage dropped each owned dataset's store.
		if docEngine.GetType() != "qdrant" {
			if err := dropUserChunkStore(ctx, docEngine, IndexName(data.ownedTenantID), ownedDatasetIDs); err != nil {
				return fmt.Errorf("remove tenant chunks: %w", err)
			}
		}
		if err := dropUserChunkStore(ctx, docEngine, MemoryIndexName(data.ownedTenantID), memoryIDs(data.memories)); err != nil {
			return fmt.Errorf("remove memory messages: %w", err)
		}
		if err := docEngine.DropMetadataStore(ctx, data.ownedTenantID); err != nil {
			return fmt.Errorf("remove tenant metadata: %w", err)
		}
	}
	for _, dataset := range data.datasets {
		if dataset.TenantID != data.ownedTenantID {
			indexName := IndexName(dataset.TenantID)
			// On qdrant the pre-stage dropped the dataset's store per dataset.
			if docEngine.GetType() == "qdrant" {
				continue
			}
			exists, err := docEngine.ChunkStoreExists(ctx, indexName, dataset.ID)
			if err != nil {
				return fmt.Errorf("check dataset chunks %s: %w", dataset.ID, err)
			}
			if !exists {
				continue
			}
			if _, err := docEngine.DeleteChunks(ctx, map[string]interface{}{"kb_id": dataset.ID}, indexName, dataset.ID); err != nil {
				return fmt.Errorf("remove dataset chunks %s: %w", dataset.ID, err)
			}
		}
	}
	documentsByDataset := make(map[string][]string)
	for _, document := range data.documents {
		if _, deletingDataset := datasetIDs[document.KbID]; !deletingDataset {
			documentsByDataset[document.KbID] = append(documentsByDataset[document.KbID], document.ID)
		}
	}
	for kbID, docIDs := range documentsByDataset {
		tenantID := data.docTenants[kbID]
		if tenantID == "" {
			return fmt.Errorf("dataset %s for documents not found", kbID)
		}
		indexName := IndexName(tenantID)
		// On qdrant the dataset's compile store holds rows of these documents
		// whatever the router's existence answer, which is about the tenant
		// collection of a fork dataset; the view needs no existence gate.
		if docEngine.GetType() == "qdrant" {
			if view := compileStoreOf(docEngine); !sameEngine(view, docEngine) {
				for start := 0; start < len(docIDs); start += 1000 {
					end := min(start+1000, len(docIDs))
					if _, err := view.DeleteChunks(ctx, map[string]interface{}{"doc_id": docIDs[start:end]}, indexName, kbID); err != nil {
						return fmt.Errorf("remove document compile rows for dataset %s: %w", kbID, err)
					}
				}
			}
		}
		exists, err := docEngine.ChunkStoreExists(ctx, indexName, kbID)
		if err != nil {
			return fmt.Errorf("check document chunks for dataset %s: %w", kbID, err)
		}
		if exists {
			for start := 0; start < len(docIDs); start += 1000 {
				end := min(start+1000, len(docIDs))
				if _, err := docEngine.DeleteChunks(ctx, map[string]interface{}{"doc_id": docIDs[start:end]}, indexName, kbID); err != nil {
					return fmt.Errorf("remove document chunks for dataset %s: %w", kbID, err)
				}
			}
		}
		metadataExists, err := docEngine.MetadataStoreExists(ctx, tenantID)
		if err != nil {
			return fmt.Errorf("check document metadata for dataset %s: %w", kbID, err)
		}
		if metadataExists {
			for start := 0; start < len(docIDs); start += 1000 {
				end := min(start+1000, len(docIDs))
				if _, err := docEngine.DeleteMetadata(ctx, map[string]interface{}{"id": docIDs[start:end]}, tenantID); err != nil {
					return fmt.Errorf("remove document metadata for dataset %s: %w", kbID, err)
				}
			}
		}
	}
	return nil
}

// guardForkDocuments holds the run leases of the user's documents in
// fork-profile datasets, whose purge removes the run images: they live
// outside the dataset buckets, named only by the object inventory and the
// chunks' image references. The profiles are read through the caller's db,
// so a delete inside the caller's transaction sees its rows and takes no
// second connection. The purge itself writes through dao.DB: an outer
// transaction with fork targets (EE callers only) would block on a
// one-connection pool (recorded residual of U2 decision 2).
func (data *userDeletionData) guardForkDocuments(ctx context.Context, db *gorm.DB, docEngine engine.DocEngine, store storage.Storage) (*forkrun.Guard, error) {
	if len(data.documents) == 0 || !forkmode.Enabled() {
		return &forkrun.Guard{}, nil
	}
	tenants := make(map[string]string, len(data.datasets)+len(data.docTenants))
	for _, dataset := range data.datasets {
		tenants[dataset.ID] = dataset.TenantID
	}
	for kbID, tenantID := range data.docTenants {
		tenants[kbID] = tenantID
	}
	kbIDs := make([]string, 0, len(tenants))
	for kbID := range tenants {
		kbIDs = append(kbIDs, kbID)
	}
	profiled := make(map[string]bool)
	for start := 0; start < len(kbIDs); start += 1000 {
		end := min(start+1000, len(kbIDs))
		var ids []string
		if err := db.WithContext(ctx).Model(&entity.ForkDatasetProfile{}).Where("kb_id IN ?", kbIDs[start:end]).Pluck("kb_id", &ids).Error; err != nil {
			return nil, fmt.Errorf("load fork dataset profiles: %w", err)
		}
		for _, id := range ids {
			profiled[id] = true
		}
	}
	var targets []forkrun.Target
	for _, document := range data.documents {
		if profiled[document.KbID] {
			targets = append(targets, forkrun.Target{TenantID: tenants[document.KbID], KbID: document.KbID, DocID: document.ID})
		}
	}
	if len(targets) == 0 {
		return &forkrun.Guard{}, nil
	}
	if docEngine == nil || store == nil {
		return nil, fmt.Errorf("document engine and storage are required for fork document cleanup")
	}
	return forkrun.HoldGuard(ctx, forkrun.EnginePurger{DB: dao.DB, Engine: docEngine, Objects: store}, targets)
}

// dropDatasetStoresAfterDelete drops every deleted dataset's store once more
// after the commit, as the dataset delete does (unit 7 review r1 finding 2):
// until the commit the knowledgebase rows exist, so a write in flight may have
// recreated and filled an upstream dataset's collection after the first drop;
// once the rows are gone ChunkStore.AdmitCreate refuses any recreate. With the
// profile rows gone every dataset routes to the upstream store here, which
// names only chunks_ collections: the dataset's own collection, its compile
// store, which the pre-stage already dropped (on the router through the
// compile view) and a write in flight may have recreated. A fork dataset's
// tenant collection is never touched. The user is already deleted, so a
// failure is logged, not returned: the collection stays as an orphan no route
// selects.
func (data *userDeletionData) dropDatasetStoresAfterDelete(ctx context.Context, docEngine engine.DocEngine) {
	dropCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 5*time.Minute)
	defer cancel()
	for _, dataset := range data.datasets {
		if err := docEngine.DropChunkStore(dropCtx, IndexName(dataset.TenantID), dataset.ID); err != nil {
			common.Warn("Deleted user's dataset store not dropped after the delete; the collection stays orphaned",
				zap.String("kb_id", dataset.ID), zap.Error(err))
		}
	}
}

// dropDatasetVisionAfterDelete drops every vision collection each deleted
// dataset owns, of any generation, once the rows are gone (P-RC267 D7), under
// a context detached from the request. The user is already deleted, so a
// failure is logged and returned as a message: the collection stays
// orphaned. A document inserted after the deletion read is not leased, so its
// run can still create a collection after the listing (recorded residual).
func (data *userDeletionData) dropDatasetVisionAfterDelete(ctx context.Context, docEngine engine.DocEngine) []string {
	dropCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 5*time.Minute)
	defer cancel()
	var messages []string
	for _, dataset := range data.datasets {
		for _, message := range forkrun.DropDatasetVisionCollections(dropCtx, docEngine, dataset.TenantID, dataset.ID) {
			common.Warn("Deleted user's vision collection not dropped after the delete", zap.String("kb_id", dataset.ID), zap.String("error", message))
			messages = append(messages, message)
		}
	}
	return messages
}

func dropUserChunkStore(ctx context.Context, docEngine engine.DocEngine, indexName string, ids []string) error {
	// Infinity and qdrant drop per dataset; qdrant never drops a whole tenant
	// text collection, whose lexical-migration state the fork maintains.
	if t := docEngine.GetType(); t == string(engine.EngineInfinity) || t == "qdrant" {
		for _, id := range ids {
			if err := docEngine.DropChunkStore(ctx, indexName, id); err != nil {
				return err
			}
		}
		return nil
	}
	return docEngine.DropChunkStore(ctx, indexName, "")
}

// ingestionTasks is the query of the ingestion tasks the delete removes: the
// user's own, and every task of the user's documents and datasets.
func (data *userDeletionData) ingestionTasks(db *gorm.DB, userID string) *gorm.DB {
	query := db.Model(&entity.IngestionTask{}).Where("user_id = ?", userID)
	if len(data.documentIDs) > 0 {
		query = query.Or("document_id IN ?", data.documentIDs)
	}
	if len(data.datasetIDs) > 0 {
		query = query.Or("dataset_id IN ?", data.datasetIDs)
	}
	return query
}

// blockedTask is an ingestion task the delete must not remove yet.
type blockedTask struct {
	id, datasetID, status string
	unpurged              bool
}

// blockedTasksError is the refusal of both checks: the stop route first (any
// member allowed to run parses in the dataset can stop the task, whoever
// started it), then waiting for the run to end or its output to be purged.
func (data *userDeletionData) blockedTasksError(ctx context.Context, db *gorm.DB, user string, blocked []blockedTask) error {
	names := make(map[string]string, len(blocked))
	var unknown []string
	for _, task := range blocked {
		if name, ok := data.datasetNames[task.datasetID]; ok {
			names[task.datasetID] = name
		} else if _, listed := names[task.datasetID]; !listed {
			names[task.datasetID] = ""
			unknown = append(unknown, task.datasetID)
		}
	}
	if len(unknown) > 0 {
		var datasets []entity.Knowledgebase
		if err := db.WithContext(ctx).Select("id", "name").Where("id IN ?", unknown).Find(&datasets).Error; err == nil {
			for _, dataset := range datasets {
				names[dataset.ID] = dataset.Name
			}
		}
	}
	parts := make([]string, 0, len(blocked))
	for _, task := range blocked {
		detail := fmt.Sprintf("task %s (dataset %s, status %s", task.id, namedID(names[task.datasetID], task.datasetID), task.status)
		if task.unpurged {
			detail += ", output not yet purged"
		}
		parts = append(parts, detail+")")
	}
	return fmt.Errorf("user %s has %d ingestion task(s) that cannot be removed yet: %s; "+
		"stop a running parse with POST /datasets/:dataset_id/documents/stop (any member allowed to run parses in the dataset), "+
		"or wait for the parses to finish and their output to be purged, then retry the delete",
		user, len(blocked), strings.Join(parts, ", "))
}

// unpurgedCandidate reports whether the task's document may still hold the
// output of an earlier run that only the purge sweep removes: a task not
// COMPLETED on a document outside the delete (the fork guard purges the
// user's own documents first) and in a dataset that survives it (a deleted
// dataset's chunks and vision go with it, whatever its task rows name).
func (scope deletionScope) unpurgedCandidate(task entity.IngestionTask) bool {
	_, deletingDocument := scope.documents[task.DocumentID]
	_, deletingDataset := scope.datasets[task.DatasetID]
	return task.Status != common.COMPLETED && !deletingDocument && !deletingDataset
}

// deletionScope is the documents and datasets the delete removes.
type deletionScope struct {
	documents, datasets map[string]struct{}
}

func (data *userDeletionData) scope() deletionScope {
	scope := deletionScope{documents: make(map[string]struct{}, len(data.documentIDs)), datasets: make(map[string]struct{}, len(data.datasetIDs))}
	for _, id := range data.documentIDs {
		scope.documents[id] = struct{}{}
	}
	for _, id := range data.datasetIDs {
		scope.datasets[id] = struct{}{}
	}
	return scope
}

// rangeLedgerDocuments returns the documents of candidates that still have
// range-ledger rows (task rows with an empty task_type), read with locking
// when it is set.
func rangeLedgerDocuments(ctx context.Context, db *gorm.DB, candidates []entity.IngestionTask, locking *clause.Locking) (map[string]struct{}, error) {
	docIDs := make([]string, 0, len(candidates))
	for _, task := range candidates {
		docIDs = append(docIDs, task.DocumentID)
	}
	sort.Strings(docIDs)
	docIDs = slices.Compact(docIDs)
	found := map[string]struct{}{}
	for start := 0; start < len(docIDs); start += 1000 {
		query := db.WithContext(ctx).Model(&entity.Task{})
		if locking != nil {
			query = query.Clauses(*locking)
		}
		var ids []string
		if err := query.Where("task_type = ? AND doc_id IN ?", "", docIDs[start:min(start+1000, len(docIDs))]).
			Order("id").Pluck("doc_id", &ids).Error; err != nil {
			return nil, fmt.Errorf("read range ledger rows: %w", err)
		}
		for _, id := range ids {
			found[id] = struct{}{}
		}
	}
	return found, nil
}

// unpurged returns the candidates whose documents still have range-ledger
// rows, as refusals.
func unpurged(candidates []entity.IngestionTask, ledger map[string]struct{}) []blockedTask {
	var blocked []blockedTask
	for _, task := range candidates {
		if _, held := ledger[task.DocumentID]; held {
			blocked = append(blocked, blockedTask{id: task.ID, datasetID: task.DatasetID, status: task.Status, unpurged: true})
		}
	}
	return blocked
}

// refuseBlockedTasks is the pre-check of the delete (a plain read, before any
// external change): it refuses while a task the delete removes is RUNNING or
// STOPPING, or is not COMPLETED on a document outside the delete, in a dataset
// that survives the delete, that still has range-ledger rows (the purge
// sweep's trigger is that task row; a retry
// moves it back to CREATED and SCHEDULED while the earlier output stays).
func (data *userDeletionData) refuseBlockedTasks(ctx context.Context, db *gorm.DB, userID, user string) error {
	var tasks []entity.IngestionTask
	if err := data.ingestionTasks(db.WithContext(ctx), userID).Select("id", "document_id", "dataset_id", "status").
		Order("id").Find(&tasks).Error; err != nil {
		return fmt.Errorf("load ingestion tasks: %w", err)
	}
	scope := data.scope()
	var blocked []blockedTask
	var candidates []entity.IngestionTask
	for _, task := range tasks {
		switch {
		case common.IsRunningOrStopping(task.Status):
			blocked = append(blocked, blockedTask{id: task.ID, datasetID: task.DatasetID, status: task.Status})
		case scope.unpurgedCandidate(task):
			candidates = append(candidates, task)
		}
	}
	ledger, err := rangeLedgerDocuments(ctx, db, candidates, nil)
	if err != nil {
		return err
	}
	if blocked = append(blocked, unpurged(candidates, ledger)...); len(blocked) > 0 {
		return data.blockedTasksError(ctx, db, user, blocked)
	}
	return nil
}

// lockDeletedTasks locks the ingestion tasks taskIDs (the rows the delete
// removes, sorted) and refuses while one of them is RUNNING or STOPPING: its
// completion would update a deleted row, and nothing marks the dataset due.
// It returns, sorted, the surviving datasets (not in deleted) of the COMPLETED
// ones, which the delete marks due, and the rows whose documents' range-ledger
// rows the task phase checks (unpurgedCandidate). The row lock holds every
// status until the delete commits, so a parse that completes meanwhile waits
// for it and none is deleted unmarked (review r1 A-F1).
func (data *userDeletionData) lockDeletedTasks(ctx context.Context, tx *gorm.DB, user string, taskIDs, deleted []string) ([]string, []entity.IngestionTask, error) {
	gone := make(map[string]struct{}, len(deleted))
	for _, id := range deleted {
		gone[id] = struct{}{}
	}
	scope := data.scope()
	found := map[string]struct{}{}
	var blocked []blockedTask
	var candidates []entity.IngestionTask
	for start := 0; start < len(taskIDs); start += 1000 {
		var rows []entity.IngestionTask
		if err := tx.WithContext(ctx).Clauses(clause.Locking{Strength: "UPDATE"}).Select("id", "document_id", "dataset_id", "status").
			Where("id IN ?", taskIDs[start:min(start+1000, len(taskIDs))]).Order("id").Find(&rows).Error; err != nil {
			return nil, nil, fmt.Errorf("lock ingestion tasks: %w", err)
		}
		for _, row := range rows {
			switch {
			case common.IsRunningOrStopping(row.Status):
				blocked = append(blocked, blockedTask{id: row.ID, datasetID: row.DatasetID, status: row.Status})
			case row.Status == common.COMPLETED:
				if _, deleting := gone[row.DatasetID]; !deleting {
					found[row.DatasetID] = struct{}{}
				}
			case scope.unpurgedCandidate(row):
				candidates = append(candidates, row)
			}
		}
	}
	if len(blocked) > 0 {
		return nil, nil, data.blockedTasksError(ctx, tx, user, blocked)
	}
	out := make([]string, 0, len(found))
	for id := range found {
		out = append(out, id)
	}
	sort.Strings(out)
	return out, candidates, nil
}

func memoryIDs(memories []entity.Memory) []string {
	ids := make([]string, 0, len(memories))
	for _, memory := range memories {
		ids = append(ids, memory.ID)
	}
	return ids
}

func (data *userDeletionData) deleteDatabaseRows(ctx context.Context, tx *gorm.DB, userID string, result *DeleteUserResult) error {
	selectIDs := func(model interface{}, condition string, args ...interface{}) ([]string, error) {
		var ids []string
		err := tx.WithContext(ctx).Model(model).Where(condition, args...).Pluck("id", &ids).Error
		return ids, err
	}
	remove := func(label string, model interface{}, condition string, args ...interface{}) (int64, error) {
		deleted := tx.WithContext(ctx).Unscoped().Where(condition, args...).Delete(model)
		if deleted.Error != nil {
			return 0, fmt.Errorf("delete %s: %w", label, deleted.Error)
		}
		if deleted.RowsAffected > 0 {
			result.DeletedDetails = append(result.DeletedDetails, fmt.Sprintf("- Deleted %d %s records.", deleted.RowsAffected, label))
		}
		return deleted.RowsAffected, nil
	}
	removeIDs := func(label string, model interface{}, column string, ids []string) error {
		var total int64
		for start := 0; start < len(ids); start += 1000 {
			end := min(start+1000, len(ids))
			deleted := tx.WithContext(ctx).Unscoped().Where(column+" IN ?", ids[start:end]).Delete(model)
			if deleted.Error != nil {
				return fmt.Errorf("delete %s: %w", label, deleted.Error)
			}
			total += deleted.RowsAffected
		}
		if total > 0 {
			result.DeletedDetails = append(result.DeletedDetails, fmt.Sprintf("- Deleted %d %s records.", total, label))
		}
		return nil
	}
	if err := deleteEvaluationsEE(ctx, tx, userID, data.ownedTenantID, result); err != nil {
		return err
	}
	user := result.Username
	if user == "" {
		user = userID
	}
	owner := data.ownedTenantID
	var chatIDs, canvasIDs, conversationIDs, apiConversationIDs []string
	var connectorIDs, providerIDs, instanceIDs, modelIDs []string
	var ingestionTaskIDs, pipelineLogIDs, memoryTaskIDs, commitIDs, ownerCompileIDs []string
	var err error
	if owner != "" {
		if chatIDs, err = selectIDs(&entity.Chat{}, "tenant_id = ?", owner); err != nil {
			return err
		}
		if connectorIDs, err = selectIDs(&entity.Connector{}, "tenant_id = ?", owner); err != nil {
			return err
		}
		if providerIDs, err = selectIDs(&entity.TenantModelProvider{}, "tenant_id = ?", owner); err != nil {
			return err
		}
		if err = tx.WithContext(ctx).Model(&entity.KnowledgeCompileDataset{}).Where("tenant_id = ?", owner).Pluck("dataset_id", &ownerCompileIDs).Error; err != nil {
			return err
		}
	}
	if canvasIDs, err = selectIDs(&entity.UserCanvas{}, "user_id = ?", userID); err != nil {
		return err
	}
	if len(chatIDs) > 0 {
		conversationIDs, err = selectIDs(&entity.ChatSession{}, "dialog_id IN ? OR user_id = ?", chatIDs, userID)
		if err != nil {
			return err
		}
	} else {
		conversationIDs, err = selectIDs(&entity.ChatSession{}, "user_id = ?", userID)
		if err != nil {
			return err
		}
	}
	apiDialogIDs := append(append([]string{}, chatIDs...), canvasIDs...)
	if len(apiDialogIDs) > 0 {
		apiConversationIDs, err = selectIDs(&entity.API4Conversation{}, "dialog_id IN ? OR user_id = ?", apiDialogIDs, userID)
	} else {
		apiConversationIDs, err = selectIDs(&entity.API4Conversation{}, "user_id = ?", userID)
	}
	if err != nil {
		return err
	}
	if len(providerIDs) > 0 {
		if instanceIDs, err = selectIDs(&entity.TenantModelInstance{}, "provider_id IN ?", providerIDs); err != nil {
			return err
		}
		if modelIDs, err = selectIDs(&entity.TenantModel{}, "provider_id IN ?", providerIDs); err != nil {
			return err
		}
	}
	if err = data.ingestionTasks(tx.WithContext(ctx), userID).Pluck("id", &ingestionTaskIDs).Error; err != nil {
		return err
	}
	sort.Strings(ingestionTaskIDs)
	if owner != "" || len(data.documentIDs) > 0 || len(data.datasetIDs) > 0 {
		pipelineLogQuery := tx.Model(&entity.PipelineOperationLog{})
		switch {
		case owner != "":
			pipelineLogQuery = pipelineLogQuery.Where("tenant_id = ?", owner)
			if len(data.documentIDs) > 0 {
				pipelineLogQuery = pipelineLogQuery.Or("document_id IN ?", data.documentIDs)
			}
			if len(data.datasetIDs) > 0 {
				pipelineLogQuery = pipelineLogQuery.Or("kb_id IN ?", data.datasetIDs)
			}
		case len(data.documentIDs) > 0:
			pipelineLogQuery = pipelineLogQuery.Where("document_id IN ?", data.documentIDs)
			if len(data.datasetIDs) > 0 {
				pipelineLogQuery = pipelineLogQuery.Or("kb_id IN ?", data.datasetIDs)
			}
		default:
			pipelineLogQuery = pipelineLogQuery.Where("kb_id IN ?", data.datasetIDs)
		}
		if err = pipelineLogQuery.Pluck("id", &pipelineLogIDs).Error; err != nil {
			return err
		}
	}
	if len(data.memories) > 0 {
		if err = tx.Model(&entity.MemoryTask{}).Where("memory_id IN ?", memoryIDs(data.memories)).Pluck("task_id", &memoryTaskIDs).Error; err != nil {
			return err
		}
	}
	commitQuery := tx.Model(&entity.FileCommit{}).Where("author_id = ?", userID)
	commitFolderIDs := append(append([]string{}, data.fileIDs...), data.datasetIDs...)
	if len(commitFolderIDs) > 0 {
		commitQuery = commitQuery.Or("folder_id IN ?", commitFolderIDs)
	}
	if err = commitQuery.Pluck("id", &commitIDs).Error; err != nil {
		return err
	}

	for _, child := range []struct {
		label string
		model interface{}
		ids   []string
	}{
		{"conversation messages", &entity.ConversationMessage{}, conversationIDs},
		{"conversation references", &entity.ConversationReference{}, conversationIDs},
		{"API conversation messages", &entity.API4ConversationMessage{}, apiConversationIDs},
		{"API conversation references", &entity.API4ConversationReference{}, apiConversationIDs},
	} {
		if err := removeIDs(child.label, child.model, "conversation_id", child.ids); err != nil {
			return err
		}
	}
	if err := removeIDs("conversations", &entity.ChatSession{}, "id", conversationIDs); err != nil {
		return err
	}
	if err := removeIDs("API conversations", &entity.API4Conversation{}, "id", apiConversationIDs); err != nil {
		return err
	}
	if err := removeIDs("chat channels", &entity.ChatChannel{}, "chat_id", chatIDs); err != nil {
		return err
	}
	if err := removeIDs("chats", &entity.Chat{}, "id", chatIDs); err != nil {
		return err
	}
	if err := removeIDs("agent versions", &entity.UserCanvasVersion{}, "user_canvas_id", canvasIDs); err != nil {
		return err
	}
	if err := removeIDs("agents", &entity.UserCanvas{}, "id", canvasIDs); err != nil {
		return err
	}
	if err := removeIDs("memory tasks", &entity.MemoryTask{}, "memory_id", memoryIDs(data.memories)); err != nil {
		return err
	}
	// The Files a surviving document maps keep their rows and those
	// documents' mappings: the set the pre-stage read,
	// with the one read here (before any mapping is removed). A File kept by
	// the first read alone lost its last link meanwhile; its object is still
	// there, and the repair's owner-gone state releases row and object
	// together.
	linked, err := survivingFileLinks(ctx, tx, data.fileIDs, data.scope().documents)
	if err != nil {
		return err
	}
	keptFileIDs := make(map[string]struct{}, len(linked)+len(data.keptFiles))
	for id := range linked {
		keptFileIDs[id] = struct{}{}
	}
	for id := range data.keptFiles {
		keptFileIDs[id] = struct{}{}
	}
	removedFileIDs := make([]string, 0, len(data.fileIDs))
	for _, id := range data.fileIDs {
		if _, keep := keptFileIDs[id]; !keep {
			removedFileIDs = append(removedFileIDs, id)
		}
	}
	if err := removeIDs("document file links", &entity.File2Document{}, "document_id", data.documentIDs); err != nil {
		return err
	}
	if err := removeIDs("file document links", &entity.File2Document{}, "file_id", removedFileIDs); err != nil {
		return err
	}
	if err := removeIDs("documents", &entity.Document{}, "id", data.documentIDs); err != nil {
		return err
	}
	// The lock order (rebase invariant L18): the document rows above, then
	// the ingestion tasks, the knowledgebase rows, the fork rows and the task
	// rows last, each table in id order. A run request locks its document
	// before its task (ensureRunIdentity), so locking the tasks first would
	// deadlock against it. The datasets that survive the delete and lose a
	// COMPLETED ingestion task (a member's parse in another user's dataset)
	// get their visual graph marked due below (VG design R3-2): the removed
	// task can no longer make them due by itself. A task that is RUNNING or
	// STOPPING refuses the delete here, under its row lock.
	markDue, ledgerCandidates, err := data.lockDeletedTasks(ctx, tx, user, ingestionTaskIDs, data.datasetIDs)
	if err != nil {
		return err
	}
	if err := removeIDs("ingestion task logs", &entity.IngestionTaskLog{}, "task_id", ingestionTaskIDs); err != nil {
		return err
	}
	if err := removeIDs("ingestion task logs", &entity.IngestionTaskLog{}, "pipeline_log_id", pipelineLogIDs); err != nil {
		return err
	}
	if err := removeIDs("ingestion tasks", &entity.IngestionTask{}, "id", ingestionTaskIDs); err != nil {
		return err
	}
	// The objects the removed Files and items name are released after the
	// transaction commits (rows first, design O5); their pairs are read here,
	// under the locks the deletes below take anyway, so a row committed after
	// the snapshot is not deleted without its pair.
	if err := data.lockReleasedObjects(ctx, tx, commitIDs, removedFileIDs, keptFileIDs); err != nil {
		return err
	}
	if err := removeIDs("file commit items", &entity.FileCommitItem{}, "commit_id", commitIDs); err != nil {
		return err
	}
	if err := removeIDs("file commit items", &entity.FileCommitItem{}, "file_id", data.fileIDs); err != nil {
		return err
	}
	if err := removeIDs("file commits", &entity.FileCommit{}, "id", commitIDs); err != nil {
		return err
	}
	if err := removeIDs("files", &entity.File{}, "id", removedFileIDs); err != nil {
		return err
	}
	// The kept Files are logged once the transaction commits (logKeptFiles);
	// each attempt replaces the list, so a retried attempt logs nothing twice.
	data.keptLog = nil
	if len(keptFileIDs) > 0 {
		names := make(map[string]string, len(data.files))
		for _, file := range data.files {
			names[file.ID] = file.Name
		}
		ids := make([]string, 0, len(keptFileIDs))
		for id := range keptFileIDs {
			ids = append(ids, id)
		}
		sort.Strings(ids)
		for _, id := range ids {
			data.keptLog = append(data.keptLog, keptFile{name: namedID(names[id], id), id: id, documentID: linked[id]})
		}
		result.DeletedDetails = append(result.DeletedDetails, fmt.Sprintf("- Kept %d files still linked by other users' documents.", len(keptFileIDs)))
	}
	if err := removeIDs("connector dataset links", &entity.Connector2Kb{}, "connector_id", connectorIDs); err != nil {
		return err
	}
	if err := removeIDs("connector dataset links", &entity.Connector2Kb{}, "kb_id", data.datasetIDs); err != nil {
		return err
	}
	if err := removeIDs("sync logs", &entity.SyncLogs{}, "connector_id", connectorIDs); err != nil {
		return err
	}
	if err := removeIDs("sync logs", &entity.SyncLogs{}, "kb_id", data.datasetIDs); err != nil {
		return err
	}
	if err := removeIDs("connectors", &entity.Connector{}, "id", connectorIDs); err != nil {
		return err
	}
	// A dirty claim running under a live claim in a leased dataset means the
	// lease no longer fences the wiki worker: refuse. Datasets this delete
	// holds no lease on are not its to fence.
	if leased := data.leasedDatasetIDs(); len(leased) > 0 {
		if _, err := knowledge_compile.LockWikiDirtyForDeleteTx(tx.WithContext(ctx), leased); err != nil {
			return fmt.Errorf("check the wiki document records of the leased datasets: %w", err)
		}
	}
	if err := removeIDs("wiki document records", &entity.WikiDocumentDirty{}, "document_id", data.documentIDs); err != nil {
		return err
	}
	if err := removeIDs("wiki document records", &entity.WikiDocumentDirty{}, "dataset_id", data.datasetIDs); err != nil {
		return err
	}
	if err := removeIDs("pipeline logs", &entity.PipelineOperationLog{}, "document_id", data.documentIDs); err != nil {
		return err
	}
	if err := removeIDs("pipeline logs", &entity.PipelineOperationLog{}, "kb_id", data.datasetIDs); err != nil {
		return err
	}
	// The knowledgebase rows (deleted, or their counters updated, in id
	// order), then the fork rows: profile, inventory, document configs.
	if err := removeIDs("datasets", &entity.Knowledgebase{}, "id", data.datasetIDs); err != nil {
		return err
	}
	datasetIDs := make(map[string]struct{}, len(data.datasetIDs))
	for _, id := range data.datasetIDs {
		datasetIDs[id] = struct{}{}
	}
	counts := make(map[string]struct{ documents, chunks, tokens int64 })
	for _, document := range data.documents {
		if _, deletingDataset := datasetIDs[document.KbID]; deletingDataset {
			continue
		}
		count := counts[document.KbID]
		count.documents++
		count.chunks += document.ChunkNum
		count.tokens += document.TokenNum
		counts[document.KbID] = count
	}
	counterKBIDs := make([]string, 0, len(counts))
	for kbID := range counts {
		counterKBIDs = append(counterKBIDs, kbID)
	}
	sort.Strings(counterKBIDs)
	for _, kbID := range counterKBIDs {
		count := counts[kbID]
		if err := tx.Model(&entity.Knowledgebase{}).Where("id = ?", kbID).Updates(map[string]interface{}{
			"doc_num":   gorm.Expr("CASE WHEN doc_num >= ? THEN doc_num - ? ELSE 0 END", count.documents, count.documents),
			"chunk_num": gorm.Expr("CASE WHEN chunk_num >= ? THEN chunk_num - ? ELSE 0 END", count.chunks, count.chunks),
			"token_num": gorm.Expr("CASE WHEN token_num >= ? THEN token_num - ? ELSE 0 END", count.tokens, count.tokens),
		}).Error; err != nil {
			return fmt.Errorf("update dataset counters: %w", err)
		}
	}
	// The fork rows exist only in fork mode.
	if forkmode.Enabled() {
		if err := removeIDs("fork dataset profiles", &entity.ForkDatasetProfile{}, "kb_id", data.datasetIDs); err != nil {
			return err
		}
		if err := removeIDs("fork object inventory", &entity.ForkObjectInventory{}, "kb_id", data.datasetIDs); err != nil {
			return err
		}
		if err := removeIDs("fork object inventory", &entity.ForkObjectInventory{}, "doc_id", data.documentIDs); err != nil {
			return err
		}
		if err := removeIDs("fork document configs", &entity.ForkDocumentConfig{}, "doc_id", data.documentIDs); err != nil {
			return err
		}
		if err := removeIDs("fork document configs", &entity.ForkDocumentConfig{}, "kb_id", data.datasetIDs); err != nil {
			return err
		}
	}
	// The task rows come last. A task not COMPLETED on a document outside
	// the delete, in a dataset that survives the delete, refuses it while
	// that document still has range-ledger rows:
	// the earlier run's output stays in the index until the purge sweep,
	// whose trigger is the task row. The read locks the rows (FOR SHARE), so
	// it sees a purge or a range that landed since the transaction's
	// snapshot.
	ledger, err := rangeLedgerDocuments(ctx, tx, ledgerCandidates, &clause.Locking{Strength: "SHARE"})
	if err != nil {
		return err
	}
	if blocked := unpurged(ledgerCandidates, ledger); len(blocked) > 0 {
		return data.blockedTasksError(ctx, tx, user, blocked)
	}
	if err := removeIDs("memory task records", &entity.Task{}, "id", memoryTaskIDs); err != nil {
		return err
	}
	if err := removeIDs("document tasks", &entity.Task{}, "doc_id", data.documentIDs); err != nil {
		return err
	}
	// The visual-graph rows: the deleted datasets lose their marker (every
	// purge above wrote one) and build row; their vg1 points go with their
	// chunks: on qdrant in the pre-stage's per-dataset store drop, on the
	// other engines after the commit in deleteExternalData, by kb_id.
	for start := 0; start < len(data.datasetIDs); start += 1000 {
		if err := dao.DeleteDatasetRows(ctx, tx, data.datasetIDs[start:min(start+1000, len(data.datasetIDs))]); err != nil {
			return fmt.Errorf("delete visual graph rows: %w", err)
		}
	}
	if forkmode.Enabled() {
		if err := dao.MarkVisualGraphDue(ctx, tx, markDue); err != nil {
			return err
		}
	}
	if err := removeIDs("models", &entity.TenantModel{}, "id", modelIDs); err != nil {
		return err
	}
	if err := removeIDs("model instances", &entity.TenantModelInstance{}, "id", instanceIDs); err != nil {
		return err
	}
	if err := removeIDs("model providers", &entity.TenantModelProvider{}, "id", providerIDs); err != nil {
		return err
	}
	if owner != "" {
		for _, item := range []struct {
			label string
			model interface{}
		}{
			{"chat channels", &entity.ChatChannel{}},
			{"searches", &entity.Search{}},
			{"memories", &entity.Memory{}},
			{"MCP servers", &entity.MCPServer{}},
			{"skill search configurations", &entity.SkillSearchConfig{}},
			{"compilation templates", &entity.CompilationTemplate{}},
			{"compilation template groups", &entity.CompilationTemplateGroup{}},
			{"pipeline logs", &entity.PipelineOperationLog{}},
			{"wiki document records", &entity.WikiDocumentDirty{}},
			{"API tokens", &entity.APIToken{}},
		} {
			if _, err := remove(item.label, item.model, "tenant_id = ?", owner); err != nil {
				return err
			}
		}
		langfuseCount, err := remove("Langfuse credentials", &entity.TenantLangfuse{}, "tenant_id = ?", owner)
		if err != nil {
			return err
		}
		result.LangfuseCount = int(langfuseCount)
		result.MetadataTable = BuildMetadataIndexName(owner)
		ownerMemberships, err := remove("tenant memberships", &entity.UserTenant{}, "tenant_id = ?", owner)
		if err != nil {
			return err
		}
		result.UserTenantCount += int(ownerMemberships)
		count, err := remove("tenants", &entity.Tenant{}, "id = ?", owner)
		if err != nil {
			return err
		}
		result.TenantCount = int(count)
	}
	if _, err := remove("searches", &entity.Search{}, "created_by = ?", userID); err != nil {
		return err
	}
	invitationCondition := "user_id = ?"
	invitationArgs := []interface{}{userID}
	if owner != "" {
		invitationCondition += " OR tenant_id = ?"
		invitationArgs = append(invitationArgs, owner)
	}
	if _, err := remove("invitations", &entity.InvitationCode{}, invitationCondition, invitationArgs...); err != nil {
		return err
	}
	count, err := remove("user tenant memberships", &entity.UserTenant{}, "user_id = ?", userID)
	if err != nil {
		return err
	}
	result.UserTenantCount += int(count)
	count, err = remove("users", &entity.User{}, "id = ?", userID)
	if err != nil {
		return err
	}
	result.UserCount = int(count)
	// The knowledge-compile rows go last: the kc row is the last lock of every
	// transaction that takes it with other rows (RC-649 U7e1, design A4). The
	// owner's rows are deleted by primary key, because tenant_id leads no index
	// and a delete by tenant would next-key lock every kc row of every tenant. A
	// kc row committed after the read belongs to a dataset this delete has
	// already removed: an orphan that nothing reads. The queue rows follow in
	// the scheduler's own order (kc, backlog, inflight); a kc row of these
	// datasets recreated by a late publish then starts over an empty queue.
	compileIDs := slices.Concat(data.datasetIDs, ownerCompileIDs)
	slices.Sort(compileIDs)
	compileIDs = slices.Compact(compileIDs)
	if len(compileIDs) == 0 {
		return nil
	}
	// The kc row of every leased dataset must still carry this delete's token
	// and a live expiry; locked in sorted order, ahead of the deletes below.
	for _, id := range data.leasedDatasetIDs() {
		if err := knowledge_compile.CheckDatasetLeaseTx(tx.WithContext(ctx), id, data.leaseTokens[id]); err != nil {
			return err
		}
	}
	if err := removeIDs("knowledge compile records", &entity.KnowledgeCompileDataset{}, "dataset_id", compileIDs); err != nil {
		return err
	}
	if err := removeIDs("knowledge compile queue entries", &entity.KnowledgeCompileBacklog{}, "dataset_id", compileIDs); err != nil {
		return err
	}
	return removeIDs("knowledge compile in-flight entries", &entity.KnowledgeCompileInflight{}, "dataset_id", compileIDs)
}

// fileObjectPair is one object of a folder bucket.
type fileObjectPair struct{ bucket, key string }

// lockReleasedObjects reads, FOR UPDATE, the rows the transaction is about to
// delete that name folder-bucket objects: the removed Files (LOCAL, not
// folders, with a location) and both sides of the commit items removed by
// commit and by File. Their pairs are released after the commit.
func (data *userDeletionData) lockReleasedObjects(ctx context.Context, tx *gorm.DB, commitIDs, removedFileIDs []string, keptFileIDs map[string]struct{}) error {
	data.releasePairs = nil
	data.removedFolders = nil
	// A folder holding a kept File keeps its bucket: the kept row names an
	// object in it.
	keptParents := make(map[string]struct{})
	for _, file := range data.files {
		if _, kept := keptFileIDs[file.ID]; kept {
			keptParents[file.ParentID] = struct{}{}
		}
	}
	seen := make(map[fileObjectPair]struct{})
	add := func(bucket, key string) {
		pair := fileObjectPair{bucket: bucket, key: key}
		if _, dup := seen[pair]; dup {
			return
		}
		seen[pair] = struct{}{}
		data.releasePairs = append(data.releasePairs, pair)
	}
	for start := 0; start < len(removedFileIDs); start += 1000 {
		var files []entity.File
		if err := tx.WithContext(ctx).Clauses(clause.Locking{Strength: "UPDATE"}).Select("id", "parent_id", "tenant_id", "location", "type", "source_type").
			Where("id IN ?", removedFileIDs[start:min(start+1000, len(removedFileIDs))]).Order("id").Find(&files).Error; err != nil {
			return fmt.Errorf("lock removed files: %w", err)
		}
		for _, file := range files {
			if file.SourceType == string(entity.FileSourceKnowledgebase) {
				continue
			}
			if file.Type == "folder" {
				if _, holdsKept := keptParents[file.ID]; !holdsKept && file.TenantID == data.ownedTenantID {
					data.removedFolders = append(data.removedFolders, file.ID)
				}
				continue
			}
			if file.Location != nil && *file.Location != "" {
				add(file.ParentID, *file.Location)
			}
		}
	}
	for _, scope := range []struct {
		column string
		ids    []string
	}{{"commit_id", commitIDs}, {"file_id", data.fileIDs}} {
		for start := 0; start < len(scope.ids); start += 1000 {
			var items []entity.FileCommitItem
			if err := tx.WithContext(ctx).Clauses(clause.Locking{Strength: "UPDATE"}).Select("id", "new_hash", "new_bucket", "old_hash", "old_bucket").
				Where(scope.column+" IN ?", scope.ids[start:min(start+1000, len(scope.ids))]).Order("id").Find(&items).Error; err != nil {
				return fmt.Errorf("lock removed commit items: %w", err)
			}
			for _, item := range items {
				if item.NewHash != nil && item.NewBucket != nil {
					add(*item.NewBucket, dao.FileObjectKeyPrefix+*item.NewHash)
				}
				if item.OldHash != nil && item.OldBucket != nil {
					add(*item.OldBucket, dao.FileObjectKeyPrefix+*item.OldHash)
				}
			}
		}
	}
	return nil
}

// releaseFileObjects runs after the row transaction committed: it releases
// every pair the deleted rows named (an object a surviving File or item still
// names stays), then removes the emptied buckets of the deleted folders. A
// release that fails keeps the object; the pair is logged and reported, and
// nothing re-drives it (the user is gone).
func (data *userDeletionData) releaseFileObjects(ctx context.Context, store storage.Storage) []string {
	if store == nil {
		return nil
	}
	releaseCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 60*time.Second)
	defer cancel()
	retained := 0
	for _, pair := range data.releasePairs {
		if _, _, err := dao.ReleaseFileObject(releaseCtx, dao.DB, store, pair.bucket, pair.key); err != nil {
			retained++
			common.Warn("File object retained: its release failed after its rows were deleted",
				zap.String("bucket", pair.bucket), zap.String("key", pair.key), zap.Error(err))
		}
	}
	var warnings []string
	if retained > 0 {
		warnings = append(warnings,
			fmt.Sprintf("- Warning: %d file objects were kept after a failed release (logged with their bucket and key).", retained))
	}
	for _, folderID := range data.removedFolders {
		exists, err := store.BucketExistsWithError(releaseCtx, folderID)
		if err != nil {
			common.Warn("Folder bucket kept: its check failed", zap.String("bucket", folderID), zap.Error(err))
			continue
		}
		if !exists {
			continue
		}
		if err := store.RemoveEmptyBucket(releaseCtx, folderID); err != nil {
			common.Info("Folder bucket kept: rows still name objects in it", zap.String("bucket", folderID), zap.Error(err))
		} else {
			common.Info("Removed empty folder bucket", zap.String("bucket", folderID))
		}
	}
	return warnings
}
