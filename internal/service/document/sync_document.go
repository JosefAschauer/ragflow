//
// Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.
//

package document

import (
	"context"
	"errors"
	"fmt"
	"path/filepath"
	"regexp"
	"strings"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/permission"
	"ragflow/internal/service"
	"ragflow/internal/service/datasetversion"
	"ragflow/internal/storage"
	"ragflow/internal/utility"

	"gorm.io/gorm"
)

var syncFilenameUnsafeRE = regexp.MustCompile(`[\\/:*?"<>|]+`)

func syncDocumentParseContext(ctx context.Context, taskContext service.SyncTaskContext) (context.Context, error) {
	userID := strings.TrimSpace(taskContext.Connector.UserID)
	if userID == "" {
		return nil, fmt.Errorf("connector %s has no owner user_id", taskContext.Connector.ID)
	}
	tenantID := strings.TrimSpace(taskContext.Connector.TenantID)
	if tenantID == "" {
		return nil, fmt.Errorf("connector %s has no tenant_id", taskContext.Connector.ID)
	}
	return permission.WithIdentity(ctx, userID, tenantID), nil
}

// Upsert stores one normalized source document.
func (s *DocumentService) Upsert(ctx context.Context, input service.DocumentUpsertInput) (service.DocumentUpsertResult, error) {
	if input.DocumentID == "" {
		return service.DocumentUpsertResult{}, fmt.Errorf("document id is empty")
	}
	// An auto-parse runs as the connector's owner. A connector without one is
	// refused before anything is staged or written (rebase invariant L32: a
	// refused sync changes nothing); every later step of this attempt runs
	// with that identity.
	if input.AutoParse {
		parseCtx, err := syncDocumentParseContext(ctx, input.TaskContext)
		if err != nil {
			return service.DocumentUpsertResult{}, err
		}
		ctx = parseCtx
	}

	// get base info
	kb := &input.TaskContext.Knowledgebase
	tenantID := input.TaskContext.Connector.TenantID
	// return normalized filename
	filename := syncDocumentFilename(input.SourceDocument.SemanticIdentifier, input.SourceDocument.Extension, input.SourceDocument.SourceID)
	filetype := utility.FilenameType(filename)
	if filetype == utility.FileTypeOTHER {
		return service.DocumentUpsertResult{}, fmt.Errorf("document type %q is not supported", filename)
	}

	// get storage
	storageImpl := storage.GetStorageFactory().GetStorage()
	if storageImpl == nil {
		return service.DocumentUpsertResult{}, fmt.Errorf("storage not initialized")
	}

	// get content hash
	contentHash := input.SourceDocument.Fingerprint
	if contentHash == "" {
		contentHash = contentHashHex(input.SourceDocument.Blob)
	}

	// if the 'file' is existing
	existing, err := s.documentDAO.GetByID(ctx, dao.DB, input.DocumentID)
	if err != nil && !errorsIsRecordNotFound(err) {
		return service.DocumentUpsertResult{}, err
	}
	if existing != nil && existing.ContentHash != nil && *existing.ContentHash == contentHash {
		if err := s.ensureSyncDocumentPostWrite(ctx, input, existing.ID, filename, contentHash, existing.Location); err != nil {
			return service.DocumentUpsertResult{}, err
		}
		return service.DocumentUpsertResult{DocID: input.DocumentID, Action: service.DocumentActionSkipped}, nil
	}

	// Stage the new source at a fresh key. The staged object is removed when
	// the attempt ends while no row names it (rebase invariant L32): the write
	// that stores its key in the document row disarms the removal, and a
	// rollback that deletes that row re-arms it.
	staged := &syncStagedObject{key: syncDocumentStagedLocation(input.SourceType, input.DocumentID, filename), armed: true}
	defer func() {
		if staged.armed {
			_ = storageImpl.Remove(context.WithoutCancel(ctx), kb.ID, staged.key)
		}
	}()
	if err = storageImpl.Put(ctx, kb.ID, staged.key, input.SourceDocument.Blob); err != nil {
		staged.armed = false
		return service.DocumentUpsertResult{}, err
	}

	if existing == nil {
		return s.insertSyncDocument(ctx, input, filename, string(filetype), contentHash, tenantID, staged)
	}
	return s.updateSyncDocument(ctx, storageImpl, input, existing, filename, string(filetype), contentHash, staged)
}

// syncStagedObject is one Upsert attempt's staged source object: removed when
// the attempt ends while armed.
type syncStagedObject struct {
	key   string
	armed bool
}

// insertSyncDocument inserts a new synced document and its file-manager link.
// The row carries no content_hash until the commit, its last write (rebase
// invariant L32): until then every skip layer of the syncer misses it, so a
// failed attempt is retried by the next sync, through the update path. The
// row and its link are written under the parse lock, like every publish; the
// commit runs under the lock of the enqueue (without auto_parse, of the
// publish).
func (s *DocumentService) insertSyncDocument(ctx context.Context, input service.DocumentUpsertInput, filename, filetype, contentHash, tenantID string, staged *syncStagedObject) (service.DocumentUpsertResult, error) {
	// The settings and values the document is created with are recorded under
	// the upload version this insert allocates once its commit added it (see
	// InsertDocument): the sink holds them until the number exists.
	ctx = datasetversion.WithStateSink(ctx)
	kb := &input.TaskContext.Knowledgebase
	kbFolder, err := s.ensureKBFolder(ctx, kb, tenantID)
	if err != nil {
		return service.DocumentUpsertResult{}, err
	}

	selection, parserConfig := resolveDocumentParser(ctx, kb, filename, utility.FileType(filetype), kb.ParserConfig)
	doc := s.newDatasetDocument(kb, tenantID, filename, "", filetype, selection, parserConfig, input.SourceType, int64(len(input.SourceDocument.Blob)), input.SourceDocument.Blob)
	if ownerID := strings.TrimSpace(kb.CreatedBy); ownerID != "" {
		doc.CreatedBy = ownerID
	}
	doc.ID = input.DocumentID
	// The insert stores the column default, never the blob's hash; the
	// location write below stores NULL explicitly.
	doc.ContentHash = nil
	var result service.DocumentUpsertResult
	commit := func(ctx context.Context) (err error) {
		result, err = s.commitSyncDocument(ctx, doc.ID, staged.key, contentHash, service.DocumentActionAdded)
		return err
	}
	publish := func() error {
		defer lockDocumentParse(doc.ID)()
		if _, err := s.InsertDocument(ctx, doc, nil); err != nil {
			return err
		}
		if err := s.documentDAO.UpdateByID(ctx, dao.DB, doc.ID, map[string]any{"location": staged.key, "content_hash": nil}); err != nil {
			return s.rollbackSyncInsert(ctx, doc, kb.ID, staged, err)
		}
		doc.Location = &staged.key
		staged.armed = false
		if err := s.addFileFromKB(ctx, doc, kbFolder.ID, kb.TenantID, kbFolder.UserID); err != nil {
			return s.rollbackSyncInsert(ctx, doc, kb.ID, staged, err)
		}
		if err := s.writeSyncMetadata(ctx, input, doc); err != nil {
			return err
		}
		if input.AutoParse {
			return nil
		}
		return commit(ctx)
	}
	if err = publish(); err != nil {
		return service.DocumentUpsertResult{}, err
	}
	// A new document has no prior output: it is queued without delete, and
	// committed after the enqueue under the same parse lock.
	if input.AutoParse {
		if err = s.StartParseDocuments(ctx, doc, kb, StartParseOptions{AfterEnqueue: commit}); err != nil {
			return service.DocumentUpsertResult{}, err
		}
	}
	// A synced document is an added document: the dataset's history should show
	// that its content grew even when nobody uploaded it by hand. An attempt
	// whose commit was skipped added nothing.
	if result.Action == service.DocumentActionAdded {
		version, verr := datasetversion.RecordContentVersionChangesOwnTx(ctx, kb.ID, entity.DatasetVersionKindUpload,
			[]entity.DatasetVersionChange{documentVersionChange(entity.DatasetVersionChangeActionAdd, doc)})
		if verr != nil {
			return service.DocumentUpsertResult{}, verr
		}
		if verr := datasetversion.FlushStates(ctx, dao.DB, kb.ID, version); verr != nil {
			return service.DocumentUpsertResult{}, verr
		}
	}
	return result, nil
}

// rollbackSyncInsert deletes the row of a failed insert. Once the row is gone
// no row names the staged object, so its removal is re-armed; a failed
// rollback keeps the object the row still names.
func (s *DocumentService) rollbackSyncInsert(ctx context.Context, doc *entity.Document, kbID string, staged *syncStagedObject, err error) error {
	if _, cleanupErr := s.deleteDocRecordWithCounters(ctx, doc, kbID, false, nil); cleanupErr != nil {
		return fmt.Errorf("%w; rollback cleanup failed: %w", err, cleanupErr)
	}
	staged.armed = true
	return err
}

// updateSyncDocument re-syncs a changed source into an existing document
// (rebase invariant L32). Nothing of the new source is written before the
// parse start has passed every refusal: with auto_parse, the row's hash is
// invalidated inside the clear right before the purge (BeforePurge) and the
// new source is published after the clear and before the enqueue (Publish);
// without auto_parse it is published directly. Either way the publish runs
// under the document's parse lock, which serializes every write of a synced
// document's location in the process, and first re-reads the locations the
// row and its file row name: those it replaces. The hash is the attempt's
// last row write, committed under the same parse lock right after the enqueue
// (without auto_parse, after the publish): no other attempt's clear runs
// between this attempt's enqueue and its commit, so a clear that supersedes
// this attempt's task always invalidates the hash after the commit. Once the
// publish write was made, the replaced objects are retired, whether or not
// the rest of the attempt succeeds.
func (s *DocumentService) updateSyncDocument(ctx context.Context, storageImpl storage.Storage, input service.DocumentUpsertInput, existing *entity.Document, filename, filetype, contentHash string, staged *syncStagedObject) (service.DocumentUpsertResult, error) {
	kb := &input.TaskContext.Knowledgebase

	// next is the row as the publish writes it; nothing is written yet. The
	// clear admits it (new name, type, source object and size).
	suffix := strings.TrimPrefix(strings.ToLower(filepath.Ext(filename)), ".")
	size := int64(len(input.SourceDocument.Blob))
	next := *existing
	next.Name = &filename
	next.Size = size
	next.Type = filetype
	next.Suffix = suffix
	next.SourceType = input.SourceType
	next.Location = &staged.key
	next.ContentHash = nil

	var replaced []string
	published := false
	publish := func(ctx context.Context) error {
		current, err := s.documentDAO.GetByID(ctx, dao.DB, next.ID)
		if err != nil {
			return err
		}
		fileLocation, err := s.syncDocumentFileLocation(ctx, next.ID)
		if err != nil {
			return err
		}
		if err := s.documentDAO.UpdateByID(ctx, dao.DB, next.ID, map[string]any{
			"name":         filename,
			"size":         size,
			"type":         filetype,
			"suffix":       suffix,
			"source_type":  input.SourceType,
			"location":     staged.key,
			"content_hash": nil,
		}); err != nil {
			return err
		}
		replaced = []string{stringValue(current.Location), fileLocation}
		published = true
		staged.armed = false
		// The previews were rendered from the replaced source.
		cleanupPreviewArtifacts(ctx, current)
		if err := s.updateSyncDocumentFile(ctx, input, &next); err != nil {
			return err
		}
		return s.writeSyncMetadata(ctx, input, &next)
	}
	var result service.DocumentUpsertResult
	commit := func(ctx context.Context) (err error) {
		result, err = s.commitSyncDocument(ctx, next.ID, staged.key, contentHash, service.DocumentActionUpdated)
		return err
	}
	var err error
	if input.AutoParse {
		err = s.StartParseDocuments(ctx, &next, kb, StartParseOptions{
			RerunWithDelete: true,
			BeforePurge: func(ctx context.Context) error {
				return s.documentDAO.UpdateByID(ctx, dao.DB, next.ID, map[string]any{"content_hash": nil})
			},
			Publish:      publish,
			AfterEnqueue: commit,
		})
	} else {
		unlock := lockDocumentParse(next.ID)
		if err = publish(ctx); err == nil {
			err = commit(ctx)
		}
		unlock()
	}
	if published {
		s.retireSyncObjects(ctx, storageImpl, kb.ID, next.ID, staged.key, replaced, !input.AutoParse)
	}
	if err != nil {
		return service.DocumentUpsertResult{}, err
	}
	return result, nil
}

// commitSyncDocument stores the synced source's hash: the attempt's commit
// marker, its last row write, run under the parse lock of its enqueue or
// publish and fenced on the attempt's own staged key, so the row never pairs
// one attempt's location with another's hash (rebase invariant L32). The row
// no longer names the key when the document was deleted or another attempt
// published over this one (between an insert's publish and its enqueue, or
// from a second syncer process): the sync is not failed, and the result is
// Skipped instead of the attempt's action.
func (s *DocumentService) commitSyncDocument(ctx context.Context, docID, key, contentHash, action string) (service.DocumentUpsertResult, error) {
	res := dao.DB.WithContext(ctx).Model(&entity.Document{}).Where("id = ? AND location = ?", docID, key).
		Updates(map[string]any{"content_hash": contentHash})
	if res.Error != nil {
		return service.DocumentUpsertResult{}, res.Error
	}
	if res.RowsAffected == 0 {
		common.Warn(fmt.Sprintf("sync: document %s no longer names %s (a later attempt published over this one); hash %s not committed", docID, key, contentHash))
		action = service.DocumentActionSkipped
	}
	return service.DocumentUpsertResult{DocID: docID, Action: action}, nil
}

// syncDocumentFileLocation returns the location of the file row linked to
// docID, or "" when there is none.
func (s *DocumentService) syncDocumentFileLocation(ctx context.Context, docID string) (string, error) {
	mappings, err := s.file2DocumentDAO.GetByDocumentID(ctx, dao.DB, docID)
	if err != nil || len(mappings) == 0 || mappings[0].FileID == nil {
		return "", err
	}
	file, err := s.fileDAO.GetByID(ctx, dao.DB, *mappings[0].FileID)
	if err != nil {
		if errorsIsRecordNotFound(err) {
			return "", nil
		}
		return "", err
	}
	return stringValue(file.Location), nil
}

// retireSyncObjects removes the objects a synced document named before its
// publish write (prev: the row's and its file row's previous locations). A
// key is removed only when it is not the new key, has the staged shape this
// document's syncs write (other keys are never removed), and no document or
// file row of any dataset names it (on OSS with a configured bucket another
// dataset's row can address the same object); with checkRun (no auto_parse,
// so no clear refused a running task) not while the document's ingestion task
// is RUNNING or STOPPING. A key kept or a removal error is logged; the object
// then stays.
func (s *DocumentService) retireSyncObjects(ctx context.Context, storageImpl storage.Storage, kbID, docID, newKey string, prev []string, checkRun bool) {
	ctx = context.WithoutCancel(ctx)
	if checkRun {
		task, err := s.ingestionTaskDAO.GetByDocumentID(ctx, dao.DB, docID)
		if err != nil || (task != nil && common.IsRunningOrStopping(task.Status)) {
			common.Warn(fmt.Sprintf("sync: keep the superseded objects of document %s: its ingestion task may still read them (%v)", docID, err))
			return
		}
	}
	seen := map[string]bool{}
	for _, key := range prev {
		if key == "" || key == newKey || seen[key] || !isSyncStagedKey(key, docID) {
			continue
		}
		seen[key] = true
		named, err := syncObjectNamed(ctx, key)
		if err != nil || named {
			common.Warn(fmt.Sprintf("sync: keep superseded object %s of document %s: still named by a row (%v)", key, docID, err))
			continue
		}
		if err := storage.RemoveBlob(ctx, storageImpl, kbID, key); err != nil {
			common.Warn(fmt.Sprintf("sync: remove superseded object %s of document %s: %v", key, docID, err))
		}
	}
}

// isSyncStagedKey reports whether key has the shape syncDocumentStagedLocation
// writes for docID: sync/<source>/.staged/<token>/<doc_id><ext>.
func isSyncStagedKey(key, docID string) bool {
	parts := strings.Split(key, "/")
	if len(parts) != 5 || parts[0] != "sync" || parts[1] == "" || parts[2] != ".staged" || parts[3] == "" {
		return false
	}
	rest, ok := strings.CutPrefix(parts[4], docID)
	return ok && docID != "" && (rest == "" || rest == filepath.Ext(parts[4]))
}

// stringValue returns *s, or "" for nil.
func stringValue(s *string) string {
	if s == nil {
		return ""
	}
	return *s
}

// syncObjectNamed reports whether any document or file row names key as its
// location (both columns are indexed).
func syncObjectNamed(ctx context.Context, key string) (bool, error) {
	for _, model := range []any{&entity.Document{}, &entity.File{}} {
		var n int64
		if err := dao.DB.WithContext(ctx).Model(model).Where("location = ?", key).Count(&n).Error; err != nil {
			return false, err
		}
		if n > 0 {
			return true, nil
		}
	}
	return false, nil
}

// writeSyncMetadata stores the source's metadata, when it has any.
func (s *DocumentService) writeSyncMetadata(ctx context.Context, input service.DocumentUpsertInput, doc *entity.Document) error {
	if len(input.SourceDocument.Metadata) == 0 || s.docEngine == nil {
		return nil
	}
	return s.SetDocumentMetadata(ctx, doc.ID, input.SourceDocument.Metadata)
}

// ensureSyncDocumentPostWrite retries dependent work before an unchanged
// document is skipped. The file row is written from the document row re-read
// under the parse lock, so it never names a location a concurrent attempt
// replaced and retired (rebase invariant L32). contentHash is the attempt's,
// readLocation the location of the row Upsert read without the lock: the
// rename, the file row, the metadata and auto-parse run only while the
// re-read row still holds this attempt's content (syncSkipOwnsRow, RC-593);
// otherwise a newer revision owns the row and nothing is written.
func (s *DocumentService) ensureSyncDocumentPostWrite(ctx context.Context, input service.DocumentUpsertInput, docID, filename, contentHash string, readLocation *string) error {
	unlock := lockDocumentParse(docID)
	doc, err := s.documentDAO.GetByID(ctx, dao.DB, docID)
	if err == nil && !syncSkipOwnsRow(doc, contentHash, readLocation) {
		unlock()
		return nil
	}
	// Content is unchanged but the source may have renamed the document (a
	// moved node, or a name that only now resolves), so re-align the name,
	// under the parse lock like every other write of a synced document.
	if err == nil && (doc.Name == nil || *doc.Name != filename) {
		if err = s.documentDAO.UpdateByID(ctx, dao.DB, docID, map[string]any{"name": filename}); err == nil {
			doc.Name = &filename
		}
	}
	if err == nil {
		err = s.updateSyncDocumentFile(ctx, input, doc)
	}
	if err == nil {
		err = s.writeSyncMetadata(ctx, input, doc)
	}
	unlock()
	if err != nil {
		return err
	}
	if !input.AutoParse {
		return nil
	}
	task, err := s.ingestionTaskDAO.GetByDocumentID(ctx, dao.DB, doc.ID)
	if err != nil {
		return err
	}
	if task != nil {
		return nil
	}
	// Upsert put the connector owner's identity into ctx (auto-parse only).
	return s.StartParseDocuments(ctx, doc, &input.TaskContext.Knowledgebase, StartParseOptions{})
}

// syncSkipOwnsRow reports whether doc, re-read under the parse lock, still
// holds the content of an unchanged-content skip (L32, one syncer process):
// its hash is contentHash, or its hash is NULL while it still names
// readLocation, the location the skip's unlocked read saw (a failed update
// cleared the hash before its publish, so the row holds this content; the skip
// re-starts its parse). A different hash, or a NULL hash at another location
// (a later attempt published its object), is a newer revision's row.
func syncSkipOwnsRow(doc *entity.Document, contentHash string, readLocation *string) bool {
	if doc.ContentHash != nil {
		return *doc.ContentHash == contentHash
	}
	return stringValue(doc.Location) == stringValue(readLocation)
}

// updateSyncDocumentFile updates the file-manager row linked to a synced document.
func (s *DocumentService) updateSyncDocumentFile(ctx context.Context, input service.DocumentUpsertInput, doc *entity.Document) error {
	mappings, err := s.file2DocumentDAO.GetByDocumentID(ctx, dao.DB, doc.ID)
	if err != nil {
		return err
	}

	// no updates
	if len(mappings) == 0 || mappings[0].FileID == nil {
		kbFolder, folderErr := s.ensureKBFolder(ctx, &input.TaskContext.Knowledgebase, input.TaskContext.Connector.TenantID)
		if folderErr != nil {
			return folderErr
		}
		return s.addFileFromKB(ctx, doc, kbFolder.ID, input.TaskContext.Knowledgebase.TenantID, kbFolder.UserID)
	}

	name := ""
	if doc.Name != nil {
		name = *doc.Name
	}

	location := ""
	if doc.Location != nil {
		location = *doc.Location
	}

	return s.fileDAO.UpdateByID(ctx, dao.DB, *mappings[0].FileID, map[string]interface{}{
		"name":     name,
		"location": location,
		"size":     doc.Size,
		"type":     doc.Type,
	})
}

// syncDocumentFilename returns a bounded filename for a synced source document.
func syncDocumentFilename(name, extension, fallback string) string {
	name = strings.TrimSpace(syncFilenameUnsafeRE.ReplaceAllString(name, "_"))
	if name == "" {
		name = strings.TrimSpace(syncFilenameUnsafeRE.ReplaceAllString(fallback, "_"))
	}
	if name == "" {
		name = "document"
	}

	extension = strings.TrimSpace(extension)
	if extension == "" {
		extension = ".txt"
	}

	if !strings.HasPrefix(extension, ".") {
		extension = "." + extension
	}
	if !strings.HasSuffix(strings.ToLower(name), strings.ToLower(extension)) {
		name += extension
	}

	return utility.TruncateFilename(name, 255)
}

// syncDocumentStagedLocation returns a unique object-storage key for unpublished synced content.
func syncDocumentStagedLocation(sourceType, docID, filename string) string {
	ext := filepath.Ext(filename)
	sourceType = strings.Trim(strings.ReplaceAll(sourceType, "/", "_"), "_")
	if sourceType == "" {
		sourceType = "sync"
	}
	return fmt.Sprintf("sync/%s/.staged/%s/%s%s", sourceType, common.GenerateToken(), docID, ext)
}

// errorsIsRecordNotFound reports whether an error is GORM's not-found error.
func errorsIsRecordNotFound(err error) bool {
	return errors.Is(err, gorm.ErrRecordNotFound)
}
