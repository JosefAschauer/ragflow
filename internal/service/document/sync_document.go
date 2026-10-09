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
	"ragflow/internal/service"
	"ragflow/internal/storage"
	"ragflow/internal/utility"

	"gorm.io/gorm"
)

var syncFilenameUnsafeRE = regexp.MustCompile(`[\\/:*?"<>|]+`)

// Upsert stores one normalized source document.
func (s *DocumentService) Upsert(ctx context.Context, input service.DocumentUpsertInput) (service.DocumentUpsertResult, error) {
	if input.DocumentID == "" {
		return service.DocumentUpsertResult{}, fmt.Errorf("document id is empty")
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
		if err := s.ensureSyncDocumentPostWrite(ctx, input, existing); err != nil {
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
// failed attempt is retried by the next sync, through the update path.
func (s *DocumentService) insertSyncDocument(ctx context.Context, input service.DocumentUpsertInput, filename, filetype, contentHash, tenantID string, staged *syncStagedObject) (service.DocumentUpsertResult, error) {
	kb := &input.TaskContext.Knowledgebase
	kbFolder, err := s.ensureKBFolder(ctx, kb, tenantID)
	if err != nil {
		return service.DocumentUpsertResult{}, err
	}

	parserID, parserConfig := resolveDocumentParser(ctx, kb, filename, utility.FileType(filetype), copyJSONMap(kb.ParserConfig))
	doc := s.newDatasetDocument(kb, tenantID, filename, "", filetype, parserID, parserConfig, input.SourceType, int64(len(input.SourceDocument.Blob)), input.SourceDocument.Blob)
	doc.ID = input.DocumentID
	// The insert stores the column default, never the blob's hash; the
	// location write below stores NULL explicitly.
	doc.ContentHash = nil
	if err = s.InsertDocument(doc); err != nil {
		return service.DocumentUpsertResult{}, err
	}
	if err = s.documentDAO.UpdateByID(ctx, dao.DB, doc.ID, map[string]any{"location": staged.key, "content_hash": nil}); err != nil {
		return service.DocumentUpsertResult{}, s.rollbackSyncInsert(ctx, doc, kb.ID, staged, err)
	}
	doc.Location = &staged.key
	staged.armed = false
	if err = s.addFileFromKB(ctx, doc, kbFolder.ID, kb.TenantID); err != nil {
		return service.DocumentUpsertResult{}, s.rollbackSyncInsert(ctx, doc, kb.ID, staged, err)
	}
	if err = s.writeSyncMetadata(ctx, input, doc); err != nil {
		return service.DocumentUpsertResult{}, err
	}
	// A new document has no prior output: it is queued without delete.
	if input.AutoParse {
		if err = s.StartParseDocuments(ctx, doc, kb, input.TaskContext.Connector.TenantID, StartParseOptions{}); err != nil {
			return service.DocumentUpsertResult{}, err
		}
	}
	if err = s.commitSyncDocument(ctx, doc.ID, contentHash); err != nil {
		return service.DocumentUpsertResult{}, err
	}
	return service.DocumentUpsertResult{DocID: doc.ID, Action: service.DocumentActionAdded}, nil
}

// rollbackSyncInsert deletes the row of a failed insert. Once the row is gone
// no row names the staged object, so its removal is re-armed; a failed
// rollback keeps the object the row still names.
func (s *DocumentService) rollbackSyncInsert(ctx context.Context, doc *entity.Document, kbID string, staged *syncStagedObject, err error) error {
	if cleanupErr := s.deleteDocRecordWithCounters(ctx, doc, kbID); cleanupErr != nil {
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
// without auto_parse it is published directly. Once the publish write was
// made, the objects the row named before are retired, whether or not the rest
// of the attempt succeeds; the hash is committed last.
func (s *DocumentService) updateSyncDocument(ctx context.Context, storageImpl storage.Storage, input service.DocumentUpsertInput, existing *entity.Document, filename, filetype, contentHash string, staged *syncStagedObject) (service.DocumentUpsertResult, error) {
	kb := &input.TaskContext.Knowledgebase
	prevFileLocation, err := s.syncDocumentFileLocation(ctx, existing.ID)
	if err != nil {
		return service.DocumentUpsertResult{}, err
	}
	prev := []string{stringValue(existing.Location), prevFileLocation}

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

	published := false
	publish := func(ctx context.Context) error {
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
		published = true
		staged.armed = false
		if err := s.updateSyncDocumentFile(ctx, input, &next); err != nil {
			return err
		}
		return s.writeSyncMetadata(ctx, input, &next)
	}
	if input.AutoParse {
		err = s.StartParseDocuments(ctx, &next, kb, input.TaskContext.Connector.TenantID, StartParseOptions{
			RerunWithDelete: true,
			BeforePurge: func(ctx context.Context) error {
				return s.documentDAO.UpdateByID(ctx, dao.DB, next.ID, map[string]any{"content_hash": nil})
			},
			Publish: publish,
		})
	} else {
		err = publish(ctx)
	}
	if published {
		s.retireSyncObjects(ctx, storageImpl, kb.ID, next.ID, staged.key, prev, !input.AutoParse)
	}
	if err != nil {
		return service.DocumentUpsertResult{}, err
	}
	if err = s.commitSyncDocument(ctx, next.ID, contentHash); err != nil {
		return service.DocumentUpsertResult{}, err
	}
	return service.DocumentUpsertResult{DocID: next.ID, Action: service.DocumentActionUpdated}, nil
}

// commitSyncDocument stores the synced source's hash: the attempt's commit
// marker, written last.
func (s *DocumentService) commitSyncDocument(ctx context.Context, docID, contentHash string) error {
	return s.documentDAO.UpdateByID(ctx, dao.DB, docID, map[string]any{"content_hash": contentHash})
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
		if err := removeObjectBestEffort(ctx, storageImpl, kbID, key); err != nil {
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

// ensureSyncDocumentPostWrite retries dependent work before an unchanged document is skipped.
func (s *DocumentService) ensureSyncDocumentPostWrite(ctx context.Context, input service.DocumentUpsertInput, doc *entity.Document) error {
	if err := s.updateSyncDocumentFile(ctx, input, doc); err != nil {
		return err
	}
	if err := s.writeSyncMetadata(ctx, input, doc); err != nil {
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
	return s.StartParseDocuments(ctx, doc, &input.TaskContext.Knowledgebase, input.TaskContext.Connector.TenantID, StartParseOptions{})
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
		return s.addFileFromKB(ctx, doc, kbFolder.ID, input.TaskContext.Knowledgebase.TenantID)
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

	if len(name) <= 255 {
		return name
	}

	ext := filepath.Ext(name)
	baseLimit := 255 - len(ext)
	if baseLimit < 1 {
		return name[:255]
	}

	return name[:baseLimit] + ext
}

// syncDocumentStagedLocation returns a unique object-storage key for unpublished synced content.
func syncDocumentStagedLocation(sourceType, docID, filename string) string {
	ext := filepath.Ext(filename)
	sourceType = strings.Trim(strings.ReplaceAll(sourceType, "/", "_"), "_")
	if sourceType == "" {
		sourceType = "sync"
	}
	return fmt.Sprintf("sync/%s/.staged/%s/%s%s", sourceType, utility.GenerateToken(), docID, ext)
}

// copyJSONMap returns a shallow copy of a JSON map.
func copyJSONMap(value entity.JSONMap) entity.JSONMap {
	out := entity.JSONMap{}
	for k, v := range value {
		out[k] = v
	}
	return out
}

// errorsIsRecordNotFound reports whether an error is GORM's not-found error.
func errorsIsRecordNotFound(err error) bool {
	return errors.Is(err, gorm.ErrRecordNotFound)
}
