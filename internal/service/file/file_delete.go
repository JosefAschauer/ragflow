package file

import (
	"context"
	"errors"
	"fmt"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/permission"
	"ragflow/internal/storage"

	"go.uber.org/zap"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// DeleteFiles deletes files and folders by ID after authorizing every entry in
// each selected folder tree.
func (s *FileService) DeleteFiles(ctx context.Context, fileIDs []string) error {
	files, err := s.fileDAO.GetByIDs(ctx, dao.DB, fileIDs)
	if err != nil {
		return err
	}
	filesByID := make(map[string]*entity.File, len(files))
	for _, file := range files {
		filesByID[file.ID] = file
	}

	for _, fileID := range fileIDs {
		file, ok := filesByID[fileID]
		if !ok {
			return errors.New("file or Folder not found")
		}
		if file.TenantID == "" {
			return errors.New("tenant not found")
		}
		if file.ParentID == file.ID {
			return errors.New("root folder cannot be deleted")
		}
		if err = s.checkFileTreeAccess(ctx, file, permission.OperationDelete); err != nil {
			return err
		}
	}

	if deleteFilesSeam != nil {
		deleteFilesSeam()
	}
	for _, fileID := range fileIDs {
		file := filesByID[fileID]
		if file.SourceType == FileSourceDataset {
			continue
		}
		if file.Type == FileTypeFolder {
			if err = s.deleteFolderRecursive(ctx, file); err != nil {
				return fmt.Errorf("failed to delete folder: %w", err)
			}
		} else if err = s.deleteSingleFile(ctx, file); err != nil {
			return fmt.Errorf("failed to delete file: %w", err)
		}
	}
	return nil
}

// ErrFolderNotEmpty refuses a folder delete when a row arrived under the
// folder after its children were deleted: the folder and that row stay, and
// the request can be repeated.
var ErrFolderNotEmpty = errors.New("the folder got a new entry while it was being deleted; try again")

// ErrFileLinked refuses a file delete when a dataset link to the file
// committed after the delete read the file's links (RC-171): the file, the
// new link and its document stay, and the request can be repeated.
var ErrFileLinked = errors.New("the file got a new link while it was being deleted; try again")

// fileLinksReadSeam runs after a file delete read the file's links and before
// it removes them. Tests only.
var fileLinksReadSeam func(fileID string)

// deleteFilesSeam runs between DeleteFiles' first read and its row steps.
// Tests only.
var deleteFilesSeam func()

// folderDrainSeam runs after a folder's children are deleted and before the
// folder's own row transaction. Tests only.
var folderDrainSeam func(folderID string)

// deletion collects what a delete's committed row transactions named: the
// objects to release and the folders whose buckets go when empty, deepest
// first.
type deletion struct {
	objects []fileObject
	folders []string
}

// deleteSingleFile deletes a single file (not folder): its documents, its
// mapping and its row first, then the object the row named, released only
// when no other row names it.
func (s *FileService) deleteSingleFile(ctx context.Context, file *entity.File) error {
	// Documents of fork-profile datasets made from this file are guarded
	// before their source goes: a live fork run refuses the delete with the
	// file intact, and the document removal below reuses the leases (rebase
	// invariant L24).
	docIDs, err := s.fileDocumentIDs(ctx, file.ID)
	if err != nil {
		return err
	}
	forkGuard, err := forkrun.GuardDocumentsByID(ctx, docIDs)
	if err != nil {
		return err
	}
	defer forkGuard.Release()
	ctx = forkrun.WithGuard(ctx, forkGuard)
	storageImpl := storage.GetStorageFactory().GetStorage()
	if storageImpl == nil && file.Location != nil && *file.Location != "" {
		return fmt.Errorf("storage is not configured for file %s", file.ID)
	}
	var d deletion
	err = s.deleteSingleFileRecords(ctx, file, &d)
	releaseDeletion(ctx, storageImpl, &d)
	return err
}

// deleteFileRow deletes the File row in one transaction that locks it and
// reads the (parent_id, location) it names, and returns that pair. A row
// already gone deletes and names nothing. A row that a link names is kept
// (ErrFileLinked): the link writer locks the File row before it writes the
// mapping, so the count, the first plain read after the lock, sees every link
// committed before the lock, and a later one finds the row gone.
func deleteFileRow(ctx context.Context, fileID string) (*fileObject, bool, error) {
	var named *fileObject
	deleted := false
	err := dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var rows []entity.File
		if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).Where("id = ?", fileID).Find(&rows).Error; err != nil {
			return err
		}
		if len(rows) == 0 {
			return nil
		}
		links, err := dao.NewFile2DocumentDAO().CountByFileID(ctx, tx, fileID)
		if err != nil {
			return fmt.Errorf("count the links of file %s: %w", fileID, err)
		}
		if links > 0 {
			return fmt.Errorf("%w: file %s", ErrFileLinked, fileID)
		}
		row := rows[0]
		if err := tx.Unscoped().Where("id = ?", fileID).Delete(&entity.File{}).Error; err != nil {
			return err
		}
		deleted = true
		if row.Type != FileTypeFolder && row.Location != nil && *row.Location != "" {
			named = &fileObject{bucket: row.ParentID, key: *row.Location}
		}
		return nil
	})
	return named, deleted, err
}

func (s *FileService) deleteSingleFileRecords(ctx context.Context, file *entity.File, d *deletion) error {
	// Handle associated documents
	informs, err := s.file2DocumentDAO.GetByFileID(ctx, dao.DB, file.ID)
	if err != nil {
		return fmt.Errorf("failed to get file2document mappings: %w", err)
	}
	if fileLinksReadSeam != nil {
		fileLinksReadSeam(file.ID)
	}
	if len(informs) > 0 {
		ids := make([]string, 0, len(informs))
		for _, inform := range informs {
			ids = append(ids, inform.ID)
			if inform.DocumentID == nil {
				continue
			}
			docID := *inform.DocumentID
			if s.documentService != nil {
				if err = s.documentService.RemoveDocumentKeepFile(ctx, docID); err != nil {
					return fmt.Errorf("remove document %s: %w", docID, err)
				}
			}
		}

		// Only the mappings read above go; a link that committed since stays,
		// and the row step below refuses the delete for it.
		if err = s.file2DocumentDAO.DeleteByIDs(ctx, dao.DB, ids); err != nil {
			return fmt.Errorf("failed to delete file2document mapping: %w", err)
		}
	}

	named, deleted, err := deleteFileRow(ctx, file.ID)
	if err != nil {
		return err
	}
	if deleted {
		common.Info("Deleted file", zap.String("file", fileNameAndID(file)), zap.String("file_id", file.ID))
	}
	if named != nil {
		d.objects = append(d.objects, *named)
	}
	return nil
}

// deleteFolderRecursive deletes a folder and its contents: every row first
// (descendants, then the folder with its commit history), then the objects
// those rows named, then the emptied buckets.
func (s *FileService) deleteFolderRecursive(ctx context.Context, folder *entity.File) error {
	storageImpl := storage.GetStorageFactory().GetStorage()
	if storageImpl == nil {
		return fmt.Errorf("storage is not configured for folder %s", folder.ID)
	}
	// As in deleteSingleFile: fork-profile documents made from the folder's
	// files are guarded before any source goes (rebase invariant L24).
	docIDs, err := s.folderDocumentIDs(ctx, folder.ID)
	if err != nil {
		return err
	}
	forkGuard, err := forkrun.GuardDocumentsByID(ctx, docIDs)
	if err != nil {
		return err
	}
	defer forkGuard.Release()
	ctx = forkrun.WithGuard(ctx, forkGuard)
	var d deletion
	err = s.deleteFolderRecordsRecursive(ctx, folder, &d)
	// Rows that went are gone whatever failed later: their objects are
	// released either way.
	releaseDeletion(ctx, storageImpl, &d)
	return err
}

// fileDocumentIDs returns the documents made from a file.
func (s *FileService) fileDocumentIDs(ctx context.Context, fileID string) ([]string, error) {
	informs, err := s.file2DocumentDAO.GetByFileID(ctx, dao.DB, fileID)
	if err != nil {
		return nil, fmt.Errorf("failed to get file2document mappings: %w", err)
	}
	var docIDs []string
	for _, inform := range informs {
		if inform.DocumentID != nil {
			docIDs = append(docIDs, *inform.DocumentID)
		}
	}
	return docIDs, nil
}

// folderDocumentIDs returns the documents made from the files under a folder.
func (s *FileService) folderDocumentIDs(ctx context.Context, folderID string) ([]string, error) {
	subFiles, err := s.fileDAO.ListByParentID(ctx, dao.DB, folderID)
	if err != nil {
		return nil, err
	}
	var docIDs []string
	for _, subFile := range subFiles {
		var ids []string
		if subFile.Type == FileTypeFolder {
			ids, err = s.folderDocumentIDs(ctx, subFile.ID)
		} else {
			ids, err = s.fileDocumentIDs(ctx, subFile.ID)
		}
		if err != nil {
			return nil, err
		}
		docIDs = append(docIDs, ids...)
	}
	return docIDs, nil
}

// deleteFolderRecordsRecursive deletes the descendants' rows (each sub-folder
// by this same rule), then, in one transaction: locks the folder row,
// re-checks for children as the first read after the lock (a writer that put
// a row under the folder holds the same lock: ErrFolderNotEmpty), deletes the
// folder row, and deletes the commits of the folder with their items. The
// folder row goes before its commits, so a commit waiting on the folder's
// lock finds no folder and writes nothing.
func (s *FileService) deleteFolderRecordsRecursive(ctx context.Context, folder *entity.File, d *deletion) error {
	subFiles, err := s.fileDAO.ListByParentID(ctx, dao.DB, folder.ID)
	if err != nil {
		return err
	}
	for _, subFile := range subFiles {
		if subFile.Type == FileTypeFolder {
			if err = s.deleteFolderRecordsRecursive(ctx, subFile, d); err != nil {
				return err
			}
		} else if err = s.deleteSingleFileRecords(ctx, subFile, d); err != nil {
			return err
		}
	}
	if folderDrainSeam != nil {
		folderDrainSeam(folder.ID)
	}
	var history []fileObject
	deleted := false
	err = dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		history = nil
		var rows []entity.File
		if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).Where("id = ?", folder.ID).Find(&rows).Error; err != nil {
			return err
		}
		if len(rows) == 0 {
			return nil
		}
		var children int64
		if err := tx.Model(&entity.File{}).Where("parent_id = ? AND id <> ?", folder.ID, folder.ID).Count(&children).Error; err != nil {
			return err
		}
		if children > 0 {
			return fmt.Errorf("%w: folder %s", ErrFolderNotEmpty, folder.ID)
		}
		if err := tx.Unscoped().Where("id = ?", folder.ID).Delete(&entity.File{}).Error; err != nil {
			return err
		}
		deleted = true
		var commitIDs []string
		if err := tx.Model(&entity.FileCommit{}).Where("folder_id = ?", folder.ID).Pluck("id", &commitIDs).Error; err != nil {
			return err
		}
		if len(commitIDs) == 0 {
			return nil
		}
		var items []entity.FileCommitItem
		if err := tx.Select("id", "new_hash", "new_bucket", "old_hash", "old_bucket").Where("commit_id IN ?", commitIDs).Find(&items).Error; err != nil {
			return err
		}
		for _, item := range items {
			if item.NewHash != nil && item.NewBucket != nil {
				history = append(history, fileObject{bucket: *item.NewBucket, key: dao.FileObjectKeyPrefix + *item.NewHash})
			}
			if item.OldHash != nil && item.OldBucket != nil {
				history = append(history, fileObject{bucket: *item.OldBucket, key: dao.FileObjectKeyPrefix + *item.OldHash})
			}
		}
		if err := tx.Where("commit_id IN ?", commitIDs).Delete(&entity.FileCommitItem{}).Error; err != nil {
			return err
		}
		return tx.Where("id IN ?", commitIDs).Delete(&entity.FileCommit{}).Error
	})
	if err != nil {
		return err
	}
	if deleted {
		common.Info("Deleted folder", zap.String("folder", fileNameAndID(folder)), zap.String("folder_id", folder.ID))
		d.objects = append(d.objects, history...)
		d.folders = append(d.folders, folder.ID)
	}
	return nil
}

// releaseDeletion releases every object the deleted rows named (an object
// another row still names stays; a failed release keeps the object and is
// logged with its pair), then removes the deleted folders' buckets, and the
// buckets of released history objects whose folder row is gone, when empty.
// A bucket some history still names objects in stays; that is logged at Info.
func releaseDeletion(ctx context.Context, store storage.Storage, d *deletion) {
	if store == nil || (len(d.objects) == 0 && len(d.folders) == 0) {
		return
	}
	releaseCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 60*time.Second)
	defer cancel()
	seen := make(map[fileObject]struct{}, len(d.objects))
	buckets := append([]string(nil), d.folders...)
	known := make(map[string]struct{}, len(d.folders))
	for _, id := range d.folders {
		known[id] = struct{}{}
	}
	for _, object := range d.objects {
		if _, dup := seen[object]; dup {
			continue
		}
		seen[object] = struct{}{}
		if _, _, err := dao.ReleaseFileObject(releaseCtx, dao.DB, store, object.bucket, object.key); err != nil {
			common.Warn("File object retained: its release failed after its rows were deleted",
				zap.String("bucket", object.bucket), zap.String("key", object.key), zap.Error(err))
		}
		if _, ok := known[object.bucket]; !ok {
			known[object.bucket] = struct{}{}
			var live int64
			if err := dao.DB.WithContext(releaseCtx).Model(&entity.File{}).Where("id = ?", object.bucket).Count(&live).Error; err == nil && live == 0 {
				buckets = append(buckets, object.bucket)
			}
		}
	}
	for _, bucket := range buckets {
		exists, err := store.BucketExistsWithError(releaseCtx, bucket)
		if err != nil {
			common.Warn("Folder bucket kept: its check failed", zap.String("bucket", bucket), zap.Error(err))
			continue
		}
		if !exists {
			continue
		}
		if err := store.RemoveEmptyBucket(releaseCtx, bucket); err != nil {
			common.Info("Folder bucket kept: history still names objects in it", zap.String("bucket", bucket), zap.Error(err))
		} else {
			common.Info("Removed empty folder bucket", zap.String("bucket", bucket))
		}
	}
}

func fileNameAndID(file *entity.File) string {
	if file.Name == "" {
		return file.ID
	}
	return fmt.Sprintf("%s (%s)", file.Name, file.ID)
}
