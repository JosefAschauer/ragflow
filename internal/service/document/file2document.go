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

package document

import (
	"context"
	"errors"
	"fmt"
	"path/filepath"
	"strings"
	"time"

	"go.uber.org/zap"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	"ragflow/internal/forksettings"
	"ragflow/internal/permission"
	permissionresponse "ragflow/internal/permission/response"
	"ragflow/internal/service/datasetversion"

	"ragflow/internal/utility"
)

// Sentinel errors returned by File2DocumentService for missing resources.
var (
	// ErrLinkFileNotFound mirrors Python "File not found!".
	ErrLinkFileNotFound = errors.New("File not found!")
	// ErrLinkDatasetNotFound mirrors Python "Can't find this dataset!".
	ErrLinkDatasetNotFound = errors.New("Can't find this dataset!")
)

// File2DocumentService handles linking files to datasets.
type File2DocumentService struct {
	fileDAO          *dao.FileDAO
	file2DocumentDAO *dao.File2DocumentDAO
	kbDAO            *dao.KnowledgebaseDAO
	userTenantDAO    *dao.UserTenantDAO
	documentSvc      *DocumentService
	documentDAO      *dao.DocumentDAO
}

// NewFile2DocumentService creates a File2DocumentService.
func NewFile2DocumentService() *File2DocumentService {
	return &File2DocumentService{
		fileDAO:          dao.NewFileDAO(),
		file2DocumentDAO: dao.NewFile2DocumentDAO(),
		kbDAO:            dao.NewKnowledgebaseDAO(),
		userTenantDAO:    dao.NewUserTenantDAO(),
		documentSvc:      NewDocumentService(),
		documentDAO:      dao.NewDocumentDAO(),
	}
}

// LinkToDatasetsRequest is the body for POST /files/link-to-datasets.
type LinkToDatasetsRequest struct {
	FileIDs []string `json:"file_ids"`
	KbIDs   []string `json:"kb_ids"`
}

// LinkToDatasets validates inputs, expands folders, checks permissions, and
// schedules convertFiles in a goroutine — mirroring Python convert().
//
// Missing resources return sentinel errors; runtime failures retain their cause.
func (s *File2DocumentService) LinkToDatasets(ctx context.Context, req *LinkToDatasetsRequest, mode string) error {
	// ── 1. Validate files exist ───────────────────────────────────────────────
	files, err := s.fileDAO.GetByIDs(ctx, dao.DB, req.FileIDs)
	if err != nil {
		common.Warn("LinkToDatasets: GetByIDs failed", zap.Error(err))
		return fmt.Errorf("load files: %w", err)
	}
	filesSet := make(map[string]*entity.File, len(files))
	for _, f := range files {
		filesSet[f.ID] = f
	}
	for _, id := range req.FileIDs {
		if filesSet[id] == nil {
			return ErrLinkFileNotFound
		}
	}

	// ── 2. Validate KBs exist ────────────────────────────────────────────────
	kbMap := make(map[string]*entity.Knowledgebase, len(req.KbIDs))
	for _, kbID := range req.KbIDs {
		kb, err := s.kbDAO.GetByID(ctx, dao.DB, kbID)
		if err != nil || kb == nil {
			return ErrLinkDatasetNotFound
		}
		kbMap[kbID] = kb
	}

	// ── 3. Expand folders to leaf files, then deduplicate ─────────────────────
	userID := permission.UserIDFromContext(ctx)
	tenantID := permission.TenantIDFromContext(ctx)
	if tenantID == "" {
		tenantID = userID
	}
	checkFileRead := func(file *entity.File) error {
		if userID == "" {
			return permission.ErrUnauthenticated
		}
		if file == nil || file.TenantID != tenantID {
			return permission.ErrResourceNotFound
		}
		if file.ParentID == file.ID || (file.SourceType == string(entity.FileSourceKnowledgebase) && file.UserID == "") {
			return nil
		}
		if file.UserID != userID {
			return permission.ErrPermissionDenied
		}
		return nil
	}
	// Mixed folder + direct file inputs (or overlapping folders) can yield the
	// same leaf file more than once; dedupe so each file is converted exactly
	// once.
	expanded := make([]string, 0, len(req.FileIDs))
	for _, id := range req.FileIDs {
		file := filesSet[id]
		if file.Type == "folder" {
			if err := checkFileRead(file); err != nil {
				_, permissionErr := permissionresponse.Normalize(err)
				return permissionErr
			}
			inner, err := s.getAllInnermostFileIDs(ctx, id)
			if err != nil {
				common.Warn("LinkToDatasets: folder expansion failed", zap.String("fileID", id), zap.Error(err))
				return fmt.Errorf("expand folder: %w", err)
			}
			expanded = append(expanded, inner...)
		} else {
			expanded = append(expanded, id)
		}
	}
	allFileIDs := dedupeStrings(expanded)

	// ── 4. Validate expanded file permissions ─────────────────────────────────
	for _, id := range allFileIDs {
		file, err := s.fileDAO.GetByID(ctx, dao.DB, id)
		if err != nil || file == nil {
			return ErrLinkFileNotFound
		}
		if err := checkFileRead(file); err != nil {
			_, permissionErr := permissionresponse.Normalize(err)
			return permissionErr
		}
	}

	// ── 5. Validate KB permissions ────────────────────────────────────────────
	for _, kb := range kbMap {
		if err := permission.NewDatabaseChecker(dao.DB).CheckResource(ctx, permission.ResourceRef{Kind: permission.ResourceKindDataset, ID: kb.ID}, permission.OperationUpdate); err != nil {
			_, permissionErr := permissionresponse.Normalize(err)
			return permissionErr
		}
	}

	// ── 6. Run conversion in background (fire-and-forget) ────────────────────
	kbIDs := req.KbIDs
	go func() {
		newCtx := context.WithoutCancel(ctx)
		if err := s.convertFiles(newCtx, allFileIDs, kbIDs, mode); err != nil {
			common.Warn("file2document.convertFiles failed",
				zap.Strings("file_ids", allFileIDs),
				zap.Strings("kb_ids", kbIDs),
				zap.Error(err))
		}
	}()

	return nil
}

// convertFiles mirrors Python _convert_files: keep existing links, remove links
// outside the requested KBs in replace mode, then add any missing links. A
// dataset file is copied into each target instead (linkDatasetFile).
func (s *File2DocumentService) convertFiles(ctx context.Context, fileIDs, kbIDs []string, mode string) error {
	// The settings the created documents run under are recorded under the upload
	// version each dataset allocates at the end: the sink holds them until then.
	ctx = datasetversion.WithStateSink(ctx)
	userID := permission.UserIDFromContext(ctx)
	replaceExisting := mode != "add"
	kbIDs = dedupeStrings(kbIDs)
	requestedKBIDs := make(map[string]struct{}, len(kbIDs))
	for _, kbID := range kbIDs {
		requestedKBIDs[kbID] = struct{}{}
	}
	// Datasets this request actually added documents to. The version is
	// recorded per dataset at the end: one request is one change, however many
	// files it carried.
	touchedKBIDs := make(map[string]struct{})
	// One version per dataset per request, so the change set is collected per
	// dataset while the files are converted and written with that version.
	changesByKB := make(map[string][]entity.DatasetVersionChange)
	for _, fileID := range fileIDs {
		// Decided before the replace loop, which would remove the document a
		// dataset file belongs to.
		source, err := s.fileDAO.GetByID(ctx, dao.DB, fileID)
		if err != nil && !dao.IsNotFoundErr(err) {
			common.Warn("convertFiles: GetByID failed", zap.String("fileID", fileID), zap.Error(err))
			continue
		}
		if source != nil && source.SourceType == string(entity.FileSourceKnowledgebase) {
			s.linkDatasetFile(ctx, source, kbIDs, userID)
			continue
		}

		mappings, err := s.file2DocumentDAO.GetByFileID(ctx, dao.DB, fileID)
		if err != nil {
			common.Warn("convertFiles: GetByFileID failed", zap.String("fileID", fileID), zap.Error(err))
		}

		existingKBIDs := make(map[string]struct{})
		for _, m := range mappings {
			if m.DocumentID == nil {
				continue
			}
			doc, getErr := s.documentDAO.GetByID(ctx, dao.DB, *m.DocumentID)
			if getErr != nil || doc == nil {
				continue
			}
			existingKBIDs[doc.KbID] = struct{}{}
			if replaceExisting {
				if _, exists := requestedKBIDs[doc.KbID]; exists {
					continue
				}
				if err = s.documentSvc.RemoveDocumentKeepFile(ctx, doc.ID); err != nil {
					common.Warn("convertFiles: RemoveDocumentKeepFile failed", zap.String("docID", doc.ID), zap.Error(err))
					continue
				}
				if err = s.file2DocumentDAO.DeleteByDocumentID(ctx, dao.DB, doc.ID); err != nil {
					common.Warn("convertFiles: DeleteByDocumentID failed", zap.String("docID", doc.ID), zap.Error(err))
				}
			}
		}

		// Reload the source file.
		file, err := s.fileDAO.GetByID(ctx, dao.DB, fileID)
		if err != nil || file == nil {
			continue
		}

		// Create a document + mapping in each target KB.
		for _, kbID := range kbIDs {
			if _, exists := existingKBIDs[kbID]; exists {
				continue
			}
			kb, err := s.kbDAO.GetByID(ctx, dao.DB, kbID)
			if err != nil || kb == nil {
				continue
			}

			doc, err := s.newLinkedDocument(ctx, kb, file, userID)
			if err != nil {
				common.Warn("convertFiles: UniqueDocumentName failed",
					zap.String("kbID", kbID), zap.String("fileID", fileID), zap.Error(err))
				continue
			}
			if file.Location != nil {
				doc.Location = file.Location
			}

			if state, err := s.insertLinkedDocument(ctx, fileID, doc); err != nil {
				logLinkFailure(ctx, "convertFiles: file not linked", state, fileID, kbID, err)
			} else {
				touchedKBIDs[kbID] = struct{}{}
				changesByKB[kbID] = append(changesByKB[kbID],
					documentVersionChange(entity.DatasetVersionChangeActionAdd, doc))
			}
		}
	}
	for kbID := range touchedKBIDs {
		// One version per dataset: the states the sink holds for that dataset go
		// in with it, and the states of the other datasets wait for their own.
		version, verr := datasetversion.RecordContentVersionChangesOwnTx(ctx, kbID, entity.DatasetVersionKindUpload, changesByKB[kbID])
		if verr != nil {
			return verr
		}
		if verr := datasetversion.FlushStates(ctx, dao.DB, kbID, version); verr != nil {
			return verr
		}
	}
	return nil
}

// errLinkedFileGone: the file a link names was deleted before the link's
// transaction locked it.
var errLinkedFileGone = errors.New("linked file no longer exists")

// insertLinkedDocument writes doc, a link of the file fileID, and its mapping
// in one transaction: the file's row lock first (file rows before document
// and knowledgebase rows, the order of the dataset-file link and of the
// deletes), then the Document as InsertDocument writes it, then the mapping.
// A failure at any step leaves neither row; a file gone by the lock refuses
// the link. A lock conflict is retried (the link runs after its request was
// answered). It returns the failure state.
func (s *File2DocumentService) insertLinkedDocument(ctx context.Context, fileID string, doc *entity.Document) (string, error) {
	var state string
	err := dao.RetryLockConflicts(ctx, "file link", func() error {
		state = "file-lock-failed"
		return dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
			var rows []entity.File
			if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).Select("id").Where("id = ?", fileID).Find(&rows).Error; err != nil {
				return err
			}
			if len(rows) == 0 {
				state = "file-gone"
				return errLinkedFileGone
			}
			state = "insert-failed"
			if _, err := s.documentSvc.insertDocumentTx(ctx, tx, doc, nil); err != nil {
				return err
			}
			state = "mapping-failed"
			return s.file2DocumentDAO.Create(ctx, tx, &entity.File2Document{
				ID:         common.GenerateUUID(),
				FileID:     &fileID,
				DocumentID: &doc.ID,
			})
		})
	})
	if dao.IsLockConflict(err) {
		state = linkStateLockConflict
	}
	return state, err
}

// logLinkFailure records a link that wrote nothing. The request was answered
// before the link ran, so a link that lost every retry to a lock conflict is
// logged at error level and audited as a failed link_file_to_dataset
// operation (the enterprise audit log; the OSS audit sink is a no-op); every
// other state is a warning, as before.
func logLinkFailure(ctx context.Context, message, state, fileID, kbID string, err error, fields ...zap.Field) {
	fields = append([]zap.Field{zap.String("state", state), zap.String("fileID", fileID), zap.String("kbID", kbID)}, fields...)
	if state != linkStateLockConflict {
		common.Warn(message, append(fields, zap.Error(err))...)
		return
	}
	common.Error(message, err, fields...)
	common.Audit(&common.OperationLog{
		EventTime: time.Now(),
		UserID:    permission.UserIDFromContext(ctx),
		Operation: "link_file_to_dataset",
		Resources: map[string]any{"file_id": fileID, "kb_id": kbID, "state": state},
		Code:      int(common.CodeConflict),
		Error:     err,
	})
}

// newLinkedDocument builds the Document a link writes into kb for file. Like
// Python duplicate_name it takes a document name not used in the dataset, so
// that linking does not create duplicate-name documents in the same KB. The
// document belongs to the dataset owner; the caller is its creator.
func (s *File2DocumentService) newLinkedDocument(ctx context.Context, kb *entity.Knowledgebase, file *entity.File, userID string) (*entity.Document, error) {
	docName, err := s.documentSvc.UniqueDocumentName(ctx, kb.ID, file.Name)
	if err != nil {
		return nil, err
	}
	selection, parserConfig := resolveDocumentParser(ctx, kb, docName, utility.FileType(file.Type), cloneParserConfigForDocument(kb.ParserConfig))
	parserID, pipelineID := parserSelectionColumns(selection)
	return &entity.Document{
		ID:                common.GenerateUUID(),
		KbID:              kb.ID,
		UserID:            datasetOwnerUserID(kb),
		ParserID:          parserID,
		PipelineID:        pipelineID,
		PipelineVersionID: kb.PipelineVersionID,
		ParserConfig:      parserConfig,
		CreatedBy:         userID,
		Type:              file.Type,
		Name:              &docName,
		Suffix:            strings.TrimPrefix(filepath.Ext(docName), "."),
		Size:              file.Size,
	}, nil
}

// linkDatasetFile links a dataset file (source_type knowledgebase) into each
// target dataset as a copy written the way an upload writes: its own object in
// the target bucket and its own File row in the target's dataset folder. The
// source File keeps its single mapping, which the dataset and document delete
// paths rely on. Replace mode does not apply: the source document belongs to
// its own dataset, which is never a copy target. A copy carries the source's
// active ocr_override (forksettings.ActiveOCROverride), whole, over each fork
// target's config; every other key comes from the target, as for an upload.
func (s *File2DocumentService) linkDatasetFile(ctx context.Context, file *entity.File, kbIDs []string, userID string) {
	source, err := s.datasetFileOwner(ctx, file)
	if err != nil {
		state := "source-lookup-failed"
		if errors.Is(err, errNotSingleOwner) {
			state = "source-not-single-owner"
		}
		common.Warn("convertFiles: dataset file not linked", zap.String("state", state),
			zap.String("fileID", file.ID), zap.Strings("kbIDs", kbIDs), zap.Error(err))
		return
	}
	var sourceConfig *entity.ForkDocumentConfig
	if forkmode.Enabled() {
		sourceConfig, err = dao.NewForkProfileDAO().GetDocumentConfig(ctx, dao.DB, source.ID)
		if err != nil {
			common.Warn("convertFiles: dataset file not linked", zap.String("state", "source-config-failed"),
				zap.String("fileID", file.ID), zap.String("sourceDocID", source.ID), zap.Strings("kbIDs", kbIDs), zap.Error(err))
			return
		}
	}
	var forkOverride map[string]any
	if sourceConfig != nil {
		if override, ok := forksettings.ActiveOCROverride(sourceConfig.ParserConfig); ok {
			forkOverride = map[string]any{"ocr_override": override}
		}
	}
	for _, kbID := range kbIDs {
		if kbID == source.KbID {
			continue
		}
		kb, err := s.kbDAO.GetByID(ctx, dao.DB, kbID)
		if err != nil || kb == nil {
			continue
		}
		doc, err := s.newLinkedDocument(ctx, kb, file, userID)
		if err != nil {
			common.Warn("convertFiles: UniqueDocumentName failed",
				zap.String("kbID", kbID), zap.String("fileID", file.ID), zap.Error(err))
			continue
		}
		if state, err := s.documentSvc.copyDocumentToDataset(ctx, source, doc, kb, userID, forkOverride); err != nil {
			logLinkFailure(ctx, "convertFiles: dataset file not linked", state, file.ID, kbID, err, zap.String("sourceDocID", source.ID))
		}
	}
}

// errNotSingleOwner marks a dataset file whose rows name no single owning
// document with an object of its own; a lookup error is not one.
var errNotSingleOwner = errors.New("dataset file has no single owning document")

// datasetFileOwner returns the document a dataset file was created for: its
// only mapping, to a document created no later than the file (every writer
// inserts the document before its File row). Any other shape, or a source key
// that another document of the source dataset names, has no object of its own
// to copy and is refused.
func (s *File2DocumentService) datasetFileOwner(ctx context.Context, file *entity.File) (*entity.Document, error) {
	mappings, err := s.file2DocumentDAO.GetByFileID(ctx, dao.DB, file.ID)
	if err != nil {
		return nil, err
	}
	if len(mappings) != 1 || mappings[0].DocumentID == nil {
		return nil, fmt.Errorf("%w: file has %d document mappings, want one", errNotSingleOwner, len(mappings))
	}
	owner, err := s.documentDAO.GetByID(ctx, dao.DB, *mappings[0].DocumentID)
	if dao.IsNotFoundErr(err) {
		return nil, fmt.Errorf("%w: mapped document %s is missing", errNotSingleOwner, *mappings[0].DocumentID)
	}
	if err != nil {
		return nil, err
	}
	if owner.CreateTime == nil || file.CreateTime == nil || *owner.CreateTime > *file.CreateTime {
		return nil, fmt.Errorf("%w: document %s was not created before the file", errNotSingleOwner, owner.ID)
	}
	location := ""
	if owner.Location != nil {
		location = *owner.Location
	}
	named, err := s.documentDAO.LocationNamedInKB(ctx, dao.DB, owner.KbID, location, owner.ID)
	if err != nil {
		return nil, err
	}
	if named {
		return nil, fmt.Errorf("%w: another document of dataset %s names key %q", errNotSingleOwner, owner.KbID, location)
	}
	return owner, nil
}

// getAllInnermostFileIDs recursively collects all non-folder file IDs under a folder.
// Mirrors Python FileService.get_all_innermost_file_ids.
func (s *File2DocumentService) getAllInnermostFileIDs(ctx context.Context, folderID string) ([]string, error) {
	children, err := s.fileDAO.ListByParentID(ctx, dao.DB, folderID)
	if err != nil {
		return nil, err
	}
	var ids []string
	for _, child := range children {
		if child.Type == "folder" {
			sub, err := s.getAllInnermostFileIDs(ctx, child.ID)
			if err != nil {
				return nil, err
			}
			ids = append(ids, sub...)
		} else {
			ids = append(ids, child.ID)
		}
	}
	return ids, nil
}

// dedupeStrings returns the input slice with duplicates removed, preserving the
// first-seen order.
func dedupeStrings(in []string) []string {
	if in == nil {
		return []string{}
	}
	return common.Deduplicate(in)
}
