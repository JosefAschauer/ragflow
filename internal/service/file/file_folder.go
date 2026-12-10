package file

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/permission"
	"ragflow/internal/storage"
	"ragflow/internal/utility"

	"go.uber.org/zap"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// GetRootFolder gets or creates root folder for the active tenant.
func (s *FileService) GetRootFolder(ctx context.Context) (map[string]interface{}, error) {
	userID := permission.UserIDFromContext(ctx)
	if userID == "" {
		return nil, permission.ErrUnauthenticated
	}
	tenantID := permission.TenantIDFromContext(ctx)
	if tenantID == "" {
		tenantID = userID
	}
	file, err := s.fileDAO.GetRootFolder(ctx, dao.DB, tenantID)
	if err != nil {
		return nil, err
	}
	if err = checkFileAccess(ctx, file, permission.OperationRead); err != nil {
		return nil, err
	}
	return s.toFileResponse(file), nil
}

// lookupError classifies a file lookup failure: a missing row is a client-facing
// not-found (CodeNotFound), while any other error (connection loss, timeout,
// etc.) is returned unchanged so handlers keep reporting it as a server error.
func lookupError(err error, message string) error {
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return common.NewCodedError(common.CodeNotFound, message)
	}
	return err
}

// ListFilesForTenant allows active tenant members to browse files owned by an active member.
func (s *FileService) ListFilesForTenant(ctx context.Context, tenantID, accessUserID, pfID string, page, pageSize int, terms []dao.OrderTerm, keywords string) (*ListFilesResponse, error) {
	userID := permission.UserIDFromContext(ctx)
	if userID == "" {
		return nil, permission.ErrUnauthenticated
	}
	if accessUserID == "" {
		accessUserID = userID
	}
	if tenantID != currentFileTenantID(ctx) {
		return nil, permission.ErrResourceNotFound
	}
	if userID != tenantID {
		if err := permission.NewDatabaseChecker(dao.DB).CheckTenant(ctx, tenantID, permission.TenantMember); err != nil {
			return nil, err
		}
	}
	if err := validateFileAccessOwner(ctx, tenantID, userID, accessUserID); err != nil {
		return nil, err
	}
	return s.listFiles(ctx, tenantID, accessUserID, pfID, page, pageSize, terms, keywords)
}

func (s *FileService) listFiles(ctx context.Context, tenantID, accessUserID, pfID string, page, pageSize int, terms []dao.OrderTerm, keywords string) (*ListFilesResponse, error) {
	if tenantID == "" {
		return nil, permission.ErrInvalidPermission
	}
	// If pfID is empty, get root folder and initialize dataset docs
	if pfID == "" {
		rootFolder, err := s.fileDAO.GetRootFolder(ctx, dao.DB, tenantID)
		if err != nil {
			return nil, fmt.Errorf("failed to get root folder: %w", err)
		}
		if err := checkFileAccessForOwner(ctx, rootFolder, permission.OperationRead, accessUserID); err != nil {
			return nil, err
		}
		pfID = rootFolder.ID

		// Dataset document entries are attributed to their dataset owner, then
		// filtered below by accessUserID.
		if tenantID == accessUserID {
			// Initialize skills folder (matching Python init_skills_folder logic)
			if err = s.initSkillsFolder(ctx, pfID, tenantID); err != nil {
				return nil, fmt.Errorf("failed to initialize skills folder: %w", err)
			}
		}
		if err = s.initDatasetDocs(ctx, pfID, tenantID); err != nil {
			return nil, fmt.Errorf("failed to initialize dataset docs: %w", err)
		}
	}

	// Check if parent folder exists
	folder, err := s.fileDAO.GetByID(ctx, dao.DB, pfID)
	if err != nil {
		return nil, lookupError(err, "folder not found")
	}
	if folder.Type != FileTypeFolder {
		return nil, permission.ErrResourceNotFound
	}
	if folder.TenantID != tenantID {
		return nil, permission.ErrResourceNotFound
	}
	if err := s.checkFilePathAccessForOwner(ctx, tenantID, folder.ID, accessUserID); err != nil {
		return nil, err
	}

	// Filter by file owner in SQL before counting and paginating.
	excludeSkills := folder.ID == folder.ParentID
	files, total, err := s.fileDAO.GetByPfIDForOwner(ctx, dao.DB, tenantID, accessUserID, pfID, page, pageSize, terms, keywords, excludeSkills)
	if err != nil {
		return nil, err
	}

	// Get parent folder
	parentFolder, err := s.fileDAO.GetParentFolder(ctx, dao.DB, pfID)
	if err != nil {
		return nil, fmt.Errorf("folder not found")
	}
	if parentFolder.TenantID != tenantID {
		return nil, permission.ErrResourceNotFound
	}

	// Process files to add additional info, deduplicating by ID as a safety net
	// against any leftover duplicate rows (e.g. duplicate 'skills' or '.knowledgebase' folders).
	fileResponses := make([]map[string]interface{}, 0, len(files))
	seenIDs := make(map[string]struct{})
	for _, file := range files {
		if _, ok := seenIDs[file.ID]; ok {
			continue
		}
		seenIDs[file.ID] = struct{}{}
		fileInfo := s.toFileInfo(file)

		// If folder, calculate size and check for child folders
		if file.Type == FileTypeFolder {
			folderSize, err := s.fileDAO.GetFolderSize(ctx, dao.DB, file.ID)
			if err == nil {
				fileInfo.Size = folderSize
			}
			hasChild, err := s.fileDAO.HasChildFolder(ctx, dao.DB, file.ID)
			if err == nil {
				fileInfo.HasChildFolder = hasChild
			}
			fileInfo.KbsInfo = []map[string]interface{}{}
		} else {
			// Get KB info for non-folder files
			kbsInfo, err := s.file2DocumentDAO.GetKBInfoByFileID(ctx, dao.DB, file.ID)
			if err != nil {
				kbsInfo = []map[string]interface{}{}
			}
			fileInfo.KbsInfo = kbsInfo
		}

		fileResponses = append(fileResponses, s.fileInfoToResponse(fileInfo))
	}

	return &ListFilesResponse{
		Total:        total,
		Files:        fileResponses,
		ParentFolder: s.toFileResponse(parentFolder),
	}, nil
}

// initDatasetDocs initializes dataset documents for tenant
// This matches Python's FileService.init_dataset_docs method
func (s *FileService) initDatasetDocs(ctx context.Context, rootID, tenantID string) error {
	return s.fileDAO.InitDatasetDocs(ctx, dao.DB, rootID, tenantID, s.file2DocumentDAO)
}

// initSkillsFolder initializes the skills folder under the root folder.
// Deduplicates duplicate entries that may have been created by
// concurrent race conditions (TOCTOU).
func (s *FileService) initSkillsFolder(ctx context.Context, rootID, tenantID string) error {
	existing, err := s.fileDAO.Query(ctx, dao.DB, SkillsFolderName, rootID, tenantID)
	if err != nil {
		return err
	}
	if len(existing) > 0 {
		// Only folder-typed rows are merged: a regular file named "skills" is
		// neither kept in place of the folder nor merged into it (RC-594).
		var folders []*entity.File
		for _, row := range existing {
			if row.Type == FileTypeFolder {
				folders = append(folders, row)
			}
		}
		if len(folders) > 1 {
			common.Warn("Found duplicate folders under root, keeping only the first",
				zap.Int("duplicates", len(folders)), zap.String("name", SkillsFolderName), zap.String("root_id", rootID))
			dupIDs := make([]string, 0, len(folders)-1)
			for _, dup := range folders[1:] {
				dupIDs = append(dupIDs, dup.ID)
			}
			dao.LogDedupResult(dao.MergeDuplicateFolders(ctx, dao.DB, tenantID, rootID, folders[0].ID, dupIDs), SkillsFolderName, folders[0].ID)
		}
		return nil
	}

	folder := &entity.File{
		ID:         common.GenerateToken(),
		ParentID:   rootID,
		UserID:     tenantID,
		TenantID:   tenantID,
		CreatedBy:  tenantID,
		Name:       SkillsFolderName,
		Type:       FileTypeFolder,
		Size:       0,
		SourceType: "",
	}
	return s.fileDAO.Insert(ctx, dao.DB, folder)
}

// toFileResponse converts file model to response format
func (s *FileService) toFileResponse(file *entity.File) map[string]interface{} {
	result := map[string]interface{}{
		"id":          file.ID,
		"parent_id":   file.ParentID,
		"tenant_id":   file.TenantID,
		"created_by":  file.CreatedBy,
		"name":        file.Name,
		"size":        file.Size,
		"type":        file.Type,
		"create_time": file.CreateTime,
		"update_time": file.UpdateTime,
	}

	if file.Location != nil {
		result["location"] = *file.Location
	}
	result["source_type"] = file.SourceType

	return result
}

// toFileInfo converts file model to FileInfo
func (s *FileService) toFileInfo(file *entity.File) *FileInfo {
	return &FileInfo{
		File:           file,
		Size:           file.Size,
		KbsInfo:        []map[string]interface{}{},
		HasChildFolder: false,
	}
}

// fileInfoToResponse converts FileInfo to response map
func (s *FileService) fileInfoToResponse(info *FileInfo) map[string]interface{} {
	result := map[string]interface{}{
		"id":          info.File.ID,
		"parent_id":   info.File.ParentID,
		"tenant_id":   info.File.TenantID,
		"created_by":  info.File.CreatedBy,
		"name":        info.File.Name,
		"size":        info.Size,
		"type":        info.File.Type,
		"create_time": info.File.CreateTime,
		"update_time": info.File.UpdateTime,
		"kbs_info":    info.KbsInfo,
	}

	if info.File.Location != nil {
		result["location"] = *info.File.Location
	}
	result["source_type"] = info.File.SourceType

	if info.File.Type == "folder" {
		result["has_child_folder"] = info.HasChildFolder
	}

	return result
}

// GetParentFolder gets parent folder of a file with permission check
func (s *FileService) GetParentFolder(ctx context.Context, fileID string) (map[string]interface{}, error) {
	// Get file
	file, err := s.fileDAO.GetByID(ctx, dao.DB, fileID)
	if err != nil {
		return nil, lookupError(err, "file or folder not found")
	}

	// Permission check
	if err := checkFileAccess(ctx, file, permission.OperationRead); err != nil {
		return nil, err
	}

	// Get parent folder
	parentFolder, err := s.fileDAO.GetParentFolder(ctx, dao.DB, fileID)
	if err != nil {
		return nil, err
	}
	if err := checkFileAccess(ctx, parentFolder, permission.OperationRead); err != nil {
		return nil, err
	}

	return s.toFileResponse(parentFolder), nil
}

// GetAllParentFolders gets all parent folders in path with permission check
func (s *FileService) GetAllParentFolders(ctx context.Context, fileID string) ([]map[string]interface{}, error) {
	return s.getAllParentFolders(ctx, "", permission.UserIDFromContext(ctx), fileID)
}

// GetAllParentFoldersForTenant allows active tenant members to resolve file paths owned by an active member.
func (s *FileService) GetAllParentFoldersForTenant(ctx context.Context, tenantID, accessUserID, fileID string) ([]map[string]interface{}, error) {
	if tenantID == "" {
		return nil, permission.ErrInvalidPermission
	}
	userID := permission.UserIDFromContext(ctx)
	if userID == "" {
		return nil, permission.ErrUnauthenticated
	}
	if accessUserID == "" {
		accessUserID = userID
	}
	if tenantID != currentFileTenantID(ctx) {
		return nil, permission.ErrResourceNotFound
	}
	if userID != tenantID {
		if err := permission.NewDatabaseChecker(dao.DB).CheckTenant(ctx, tenantID, permission.TenantMember); err != nil {
			return nil, err
		}
	}
	if err := validateFileAccessOwner(ctx, tenantID, userID, accessUserID); err != nil {
		return nil, err
	}
	return s.getAllParentFolders(ctx, tenantID, accessUserID, fileID)
}

func (s *FileService) getAllParentFolders(ctx context.Context, tenantID, accessUserID, fileID string) ([]map[string]interface{}, error) {
	// Get file
	file, err := s.fileDAO.GetByID(ctx, dao.DB, fileID)
	if err != nil {
		return nil, lookupError(err, "file or folder not found")
	}
	if tenantID != "" && file.TenantID != tenantID {
		return nil, permission.ErrResourceNotFound
	}

	// Permission check
	if err := checkFileAccessForOwner(ctx, file, permission.OperationRead, accessUserID); err != nil {
		return nil, err
	}

	// Get all parent folders
	parentFolders, err := s.fileDAO.GetAllParentFolders(ctx, dao.DB, fileID)
	if err != nil {
		return nil, err
	}
	for _, folder := range parentFolders {
		if tenantID != "" && folder.TenantID != tenantID {
			return nil, permission.ErrResourceNotFound
		}
		if err := checkFileAccessForOwner(ctx, folder, permission.OperationRead, accessUserID); err != nil {
			return nil, err
		}
	}

	// Convert to response format
	result := make([]map[string]interface{}, len(parentFolders))
	for i, folder := range parentFolders {
		result[i] = s.toFileResponse(folder)
	}

	return result, nil
}

func (s *FileService) checkFilePathAccessForOwner(ctx context.Context, tenantID, fileID, accessUserID string) error {
	folders, err := s.fileDAO.GetAllParentFolders(ctx, dao.DB, fileID)
	if err != nil {
		return err
	}
	for _, folder := range folders {
		if folder.TenantID != tenantID {
			return permission.ErrResourceNotFound
		}
		if err := checkFileAccessForOwner(ctx, folder, permission.OperationRead, accessUserID); err != nil {
			return err
		}
	}
	return nil
}

func validateFileAccessOwner(ctx context.Context, tenantID, userID, accessUserID string) error {
	if accessUserID == userID {
		return nil
	}
	if tenantID == userID {
		return permission.ErrResourceNotFound
	}
	if _, err := dao.NewUserTenantDAO().FilterByUserIDAndTenantID(ctx, dao.DB, accessUserID, tenantID); err != nil {
		if errors.Is(err, gorm.ErrRecordNotFound) {
			return permission.ErrResourceNotFound
		}
		return err
	}
	return nil
}

// GetDocCount gets document count for a tenant
func (s *FileService) GetDocCount(ctx context.Context, tenantID string) (int64, error) {
	documentDAO := dao.NewDocumentDAO()
	return documentDAO.CountByTenantID(ctx, dao.DB, tenantID)
}

func (s *FileService) createFolderRecursive(ctx context.Context, parentFolder *entity.File, names []string, count int, tenantID string) (*entity.File, error) {
	if count > len(names)-2 {
		return parentFolder, nil
	}

	if parentPrecheckSeam != nil {
		parentPrecheckSeam()
	}
	var newFolder *entity.File
	err := dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		if _, err := dao.LockParentFolder(ctx, tx, parentFolder.ID); err != nil {
			return err
		}
		var createErr error
		newFolder, createErr = s.fileDAO.CreateFolder(ctx, tx, parentFolder.ID, tenantID, permission.UserIDFromContext(ctx), names[count], FileTypeFolder)
		return createErr
	})
	if err != nil {
		return nil, err
	}

	return s.createFolderRecursive(ctx, newFolder, names, count+1, tenantID)
}

// CreateFolder creates a new folder or virtual file
func (s *FileService) CreateFolder(ctx context.Context, name, parentID, fileType string) (map[string]interface{}, error) {
	userID := permission.UserIDFromContext(ctx)
	if userID == "" {
		return nil, permission.ErrUnauthenticated
	}
	tenantID := permission.TenantIDFromContext(ctx)
	if tenantID == "" {
		tenantID = userID
	}
	var err error
	// "/" is the root folder name and the path separator used by recursive
	// folder creation, so names containing it collide with the root folder
	// and break path-based lookups.
	if strings.Contains(name, "/") {
		return nil, errors.New(`folder name cannot contain "/"`)
	}

	if parentID == "" {
		rootFolder, err := s.fileDAO.GetRootFolder(ctx, dao.DB, tenantID)
		if err != nil {
			return nil, fmt.Errorf("failed to get root folder: %w", err)
		}
		parentID = rootFolder.ID
	}

	parentFolder, err := s.fileDAO.GetByID(ctx, dao.DB, parentID)
	if err != nil || parentFolder == nil || parentFolder.Type != FileTypeFolder {
		return nil, fmt.Errorf("parent folder not found")
	}
	if parentFolder.TenantID != tenantID {
		return nil, permission.ErrResourceNotFound
	}
	if err = checkFileAccess(ctx, parentFolder, permission.OperationCreate); err != nil {
		return nil, err
	}

	if fileType == "" {
		fileType = FileTypeVirtual
	}
	if fileType != FileTypeFolder {
		fileType = FileTypeVirtual
	}

	existsInParent := func(candidate string) (bool, error) {
		return s.fileDAO.NameExists(ctx, dao.DB, candidate, parentID, tenantID, "")
	}
	var uniqueName string
	if fileType == FileTypeFolder {
		// A folder is not a file: append the counter to the whole name.
		uniqueName, err = common.UniqueName(name, common.NameLimit255, existsInParent)
	} else {
		uniqueName, err = common.UniqueFileName(name, common.NameLimit255, existsInParent)
	}
	if err != nil {
		return nil, err
	}
	name = uniqueName

	if parentPrecheckSeam != nil {
		parentPrecheckSeam()
	}
	var folder *entity.File
	err = dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		// The row goes under the parent with the parent's row lock held: a
		// folder delete that got there first leaves no parent to write to.
		if _, err := dao.LockParentFolder(ctx, tx, parentID); err != nil {
			return err
		}
		var createErr error
		folder, createErr = s.fileDAO.CreateFolder(ctx, tx, parentID, tenantID, userID, name, fileType)
		return createErr
	})
	if err != nil {
		return nil, fmt.Errorf("failed to create folder: %w", err)
	}

	return s.toFileResponse(folder), nil
}

// MoveFiles moves and/or renames files
// Follows Linux mv semantics:
// - new_name only: rename in place (no storage operation)
// - dest_file_id only: move to new folder (keep names)
// - both: move and rename simultaneously
func (s *FileService) MoveFiles(ctx context.Context, srcFileIDs []string, destFileID string, newName string) error {
	userID := permission.UserIDFromContext(ctx)
	if userID == "" {
		return permission.ErrUnauthenticated
	}
	files, err := s.fileDAO.GetByIDs(ctx, dao.DB, srcFileIDs)
	if err != nil {
		return err
	}
	if len(files) == 0 {
		return errors.New("source files not found")
	}
	filesByID := make(map[string]*entity.File, len(files))
	for _, file := range files {
		filesByID[file.ID] = file
	}

	for _, fileID := range srcFileIDs {
		file, ok := filesByID[fileID]
		if !ok {
			return errors.New("file or folder not found")
		}
		if file.TenantID == "" {
			return errors.New("tenant not found")
		}
		if err := s.checkFileTreeAccess(ctx, file, permission.OperationUpdate); err != nil {
			return err
		}
	}

	if ok, msg := s.checkSourcesDisjoint(ctx, files); !ok {
		return errors.New(msg)
	}

	var destFolder *entity.File
	if destFileID != "" {
		destFolder, err = s.fileDAO.GetByID(ctx, dao.DB, destFileID)
		if err != nil || destFolder == nil || destFolder.Type != FileTypeFolder {
			return errors.New("parent folder not found")
		}
		if err := checkFileAccess(ctx, destFolder, permission.OperationCreate); err != nil {
			return err
		}

		destAncestors, err := s.fileDAO.GetAllParentFolders(ctx, dao.DB, destFolder.ID)
		if err != nil {
			return errors.New("parent folder not found")
		}
		destAncestorIDs := make(map[string]struct{}, len(destAncestors))
		for _, folder := range destAncestors {
			destAncestorIDs[folder.ID] = struct{}{}
		}
		for _, file := range files {
			if file.Type != FileTypeFolder {
				continue
			}
			if file.ID == destFolder.ID {
				return errors.New("cannot move a folder to itself")
			}
			if _, ok := destAncestorIDs[file.ID]; ok {
				return errors.New("cannot move a folder into its own subfolder")
			}
		}
	}

	trimmedName := strings.TrimSpace(newName)
	if newName != "" && trimmedName == "" {
		return errors.New("new_name must not be blank")
	}
	newName = trimmedName
	if newName != "" {
		if err := common.ValidateNameRunes(newName, common.NameLimit255); err != nil {
			return err
		}
		if len(srcFileIDs) > 1 {
			return errors.New("new name can only be used with a single file")
		}
		if strings.Contains(newName, "/") {
			return errors.New(`Name cannot contain "/"`)
		}

		file := filesByID[srcFileIDs[0]]
		if file.Type != FileTypeFolder && utility.GetFileExtension(file.Name) != utility.GetFileExtension(newName) {
			return errors.New("The extension of file can't be changed")
		}

		targetParentID := file.ParentID
		if destFolder != nil {
			targetParentID = destFolder.ID
		}
		existsInTarget := func(candidate string) (bool, error) {
			return s.fileDAO.NameExists(ctx, dao.DB, candidate, targetParentID, file.TenantID, file.ID)
		}
		if targetParentID == file.ParentID {
			available, err := common.NameAvailable(file.Name, newName, existsInTarget)
			if err != nil {
				return fmt.Errorf("failed to query existing files: %w", err)
			}
			if !available {
				return errors.New("duplicated file name in the same folder")
			}
		} else {
			taken, err := existsInTarget(newName)
			if err != nil {
				return fmt.Errorf("failed to query existing files: %w", err)
			}
			if taken {
				return errors.New("duplicated file name in the same folder")
			}
		}
	} else if destFolder != nil {
		for _, file := range files {
			exists, err := s.fileDAO.NameExists(ctx, dao.DB, file.Name, destFolder.ID, file.TenantID, file.ID)
			if err != nil {
				return fmt.Errorf("failed to query existing files: %w", err)
			}
			if exists {
				return errors.New("Duplicated file name in the same folder.")
			}
		}
	}

	if destFolder != nil {
		return s.moveIntoFolder(ctx, srcFileIDs, filesByID, destFolder, newName)
	}
	if newName == "" {
		return errors.New("new_name is required for rename")
	}
	if len(srcFileIDs) == 0 {
		return errors.New("Source files not found!")
	}
	file := filesByID[srcFileIDs[0]]
	if err := s.fileDAO.UpdateByID(ctx, dao.DB, file.ID, map[string]interface{}{"name": newName}); err != nil {
		return fmt.Errorf("Database error (File rename)!: %w", err)
	}
	if err := s.renameLinkedDocuments(ctx, dao.DB, file.ID, newName); err != nil {
		return fmt.Errorf("Database error (Document rename)!: %w", err)
	}
	return nil
}

// moveFilesSeam runs between MoveFiles' unlocked pre-checks and its
// transaction. Tests only.
var moveFilesSeam func()

// fileObject is one object of a folder bucket.
type fileObject struct{ bucket, key string }

// releaseFileObjects releases objects under a context detached from the
// request; a failure keeps the object and is logged.
func releaseFileObjects(ctx context.Context, store dao.FileObjectStore, objects []fileObject, what string) {
	if len(objects) == 0 {
		return
	}
	releaseCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 30*time.Second)
	defer cancel()
	for _, object := range objects {
		if _, _, err := dao.ReleaseFileObject(releaseCtx, dao.DB, store, object.bucket, object.key); err != nil {
			common.Warn("Failed to release "+what+"; it stays as an unnamed object",
				zap.String("bucket", object.bucket), zap.String("key", object.key), zap.Error(err))
		}
	}
}

// moveIntoFolder moves the sources into destFolder in one transaction. A
// folder is re-parented (it keeps its id, and no object of its subtree moves:
// each child's bucket is its own parent). A File with a new parent is copied
// to a fresh key of the destination, its row re-pointed, and its source
// released after the commit, so content another row names stays. A failed
// transaction releases its copies and leaves every row and source as before.
func (s *FileService) moveIntoFolder(ctx context.Context, srcFileIDs []string, filesByID map[string]*entity.File, destFolder *entity.File, newName string) error {
	// Fork-profile documents made from a File whose source object moves are
	// guarded first, as delete does (rebase invariant L24): a live fork run
	// refuses the move with nothing changed.
	var docIDs []string
	hasFolder := false
	for _, id := range srcFileIDs {
		file := filesByID[id]
		if file.Type == FileTypeFolder {
			hasFolder = true
			continue
		}
		if file.ParentID == destFolder.ID {
			continue
		}
		ids, err := s.fileDocumentIDs(ctx, file.ID)
		if err != nil {
			return err
		}
		docIDs = append(docIDs, ids...)
	}
	forkGuard, err := forkrun.GuardDocumentsByID(ctx, docIDs)
	if err != nil {
		return err
	}
	defer forkGuard.Release()

	// Folder re-parents are serialised per tenant on the tenant root row. Root
	// rows never move, so their ids are read before the transaction: a plain
	// read inside it would fix its snapshot before the locks.
	var rootIDs []string
	if hasFolder {
		tenants := map[string]struct{}{destFolder.TenantID: {}}
		for _, id := range srcFileIDs {
			tenants[filesByID[id].TenantID] = struct{}{}
		}
		tenantIDs := make([]string, 0, len(tenants))
		for tenantID := range tenants {
			tenantIDs = append(tenantIDs, tenantID)
		}
		if err := dao.DB.WithContext(ctx).Model(&entity.File{}).Where("tenant_id IN ? AND parent_id = id", tenantIDs).
			Order("id").Pluck("id", &rootIDs).Error; err != nil {
			return fmt.Errorf("resolve tenant root: %w", err)
		}
		if len(rootIDs) != len(tenantIDs) {
			return errors.New("tenant root folder not found")
		}
	}

	if moveFilesSeam != nil {
		moveFilesSeam()
	}

	storageImpl := storage.GetStorageFactory().GetStorage()
	var copies, sources []fileObject
	err = dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		locked, err := lockMoveRows(tx, rootIDs, srcFileIDs, filesByID, destFolder.ID)
		if err != nil {
			return err
		}
		dest, ok := locked[destFolder.ID]
		if !ok || dest.Type != FileTypeFolder {
			return errors.New("parent folder not found")
		}
		for _, id := range srcFileIDs {
			row, ok := locked[id]
			if !ok || row.ParentID != filesByID[id].ParentID || row.Type != filesByID[id].Type {
				return fmt.Errorf("file %s changed while it was being moved; try again", id)
			}
		}
		// The first plain read of the transaction comes after every lock.
		if hasFolder {
			if err := refuseMoveIntoOwnSubtree(ctx, tx, srcFileIDs, locked, dest.ID); err != nil {
				return err
			}
		}
		for _, id := range srcFileIDs {
			row := locked[id]
			name := row.Name
			if newName != "" {
				name = newName
			}
			exists, err := s.fileDAO.NameExists(ctx, tx, name, dest.ID, row.TenantID, row.ID)
			if err != nil {
				return fmt.Errorf("failed to query existing files: %w", err)
			}
			if exists {
				return errors.New("Duplicated file name in the same folder.")
			}
		}

		for _, id := range srcFileIDs {
			row := locked[id]
			updates := map[string]interface{}{}
			if newName != "" {
				updates["name"] = newName
			}
			if row.ParentID != dest.ID {
				updates["parent_id"] = dest.ID
				if row.Type != FileTypeFolder {
					if row.Location == nil || *row.Location == "" {
						return fmt.Errorf("file location is empty")
					}
					if storageImpl == nil {
						return fmt.Errorf("storage not initialized")
					}
					name, _ := updates["name"].(string)
					if name == "" {
						name = row.Name
					}
					key, err := folderObjectKey(ctx, tx, storageImpl, dest.ID, name, row.ID)
					if err != nil {
						return err
					}
					if !storageImpl.Copy(ctx, row.ParentID, *row.Location, dest.ID, key) {
						return fmt.Errorf("move file failed at storage layer")
					}
					copies = append(copies, fileObject{bucket: dest.ID, key: key})
					sources = append(sources, fileObject{bucket: row.ParentID, key: *row.Location})
					updates["location"] = key
				}
			}
			if len(updates) == 0 {
				continue
			}
			if err := s.fileDAO.UpdateByID(ctx, tx, row.ID, updates); err != nil {
				return fmt.Errorf("database error (File update): %w", err)
			}
			if newName != "" && row.Type != FileTypeFolder {
				if err := s.renameLinkedDocuments(ctx, tx, row.ID, newName); err != nil {
					return fmt.Errorf("database error (Document rename): %w", err)
				}
			}
		}
		return nil
	})
	if err != nil {
		releaseFileObjects(ctx, storageImpl, copies, "the copy of a failed move")
		return err
	}
	releaseFileObjects(ctx, storageImpl, sources, "the source object of a move")
	return nil
}

// lockMoveRows locks, FOR UPDATE, the tenant root rows first in their own
// statement (a folder move: every writer of a folder's parent_id takes it
// first), then the sources, their parents and the destination in one
// statement ordered by id.
func lockMoveRows(tx *gorm.DB, rootIDs, srcFileIDs []string, filesByID map[string]*entity.File, destID string) (map[string]*entity.File, error) {
	if len(rootIDs) > 0 {
		var roots []*entity.File
		if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).Where("id IN ?", rootIDs).Order("id").Find(&roots).Error; err != nil {
			return nil, fmt.Errorf("lock tenant root: %w", err)
		}
		for _, root := range roots {
			if root.ParentID != root.ID {
				return nil, errors.New("tenant root folder not found")
			}
		}
		if len(roots) != len(rootIDs) {
			return nil, errors.New("tenant root folder not found")
		}
	}
	ids := map[string]struct{}{destID: {}}
	for _, id := range srcFileIDs {
		ids[id] = struct{}{}
		ids[filesByID[id].ParentID] = struct{}{}
	}
	lockIDs := make([]string, 0, len(ids))
	for id := range ids {
		lockIDs = append(lockIDs, id)
	}
	var rows []*entity.File
	if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).Where("id IN ?", lockIDs).Order("id").Find(&rows).Error; err != nil {
		return nil, fmt.Errorf("lock moved files: %w", err)
	}
	locked := make(map[string]*entity.File, len(rows))
	for _, row := range rows {
		locked[row.ID] = row
	}
	return locked, nil
}

// refuseMoveIntoOwnSubtree walks the destination's ancestors on the
// transaction and refuses a folder source among them. The walk is bounded and
// stops at a repeated id.
func refuseMoveIntoOwnSubtree(ctx context.Context, tx *gorm.DB, srcFileIDs []string, locked map[string]*entity.File, destID string) error {
	folders := make(map[string]struct{})
	for _, id := range srcFileIDs {
		if locked[id].Type == FileTypeFolder {
			folders[id] = struct{}{}
		}
	}
	seen := make(map[string]struct{})
	for current := destID; current != ""; {
		if _, ok := folders[current]; ok {
			if current == destID {
				return errors.New("cannot move a folder to itself")
			}
			return errors.New("cannot move a folder into its own subfolder")
		}
		if _, ok := seen[current]; ok || len(seen) >= maxCommitFolderDepth {
			return errors.New("cannot resolve the destination folder's ancestors")
		}
		seen[current] = struct{}{}
		var row entity.File
		if err := tx.WithContext(ctx).Select("id", "parent_id").Where("id = ?", current).Take(&row).Error; err != nil {
			return fmt.Errorf("resolve destination ancestor %s: %w", current, err)
		}
		if row.ParentID == row.ID {
			return nil
		}
		current = row.ParentID
	}
	return nil
}

// parentPrecheckSeam runs between the unlocked parent check of an upload or a
// folder create and its locked write. Tests only.
var parentPrecheckSeam func()

// folderObjectKey chooses the key of a new object in a folder bucket, for an
// upload and for a moved File: the last "/"-segment of the name, made unique
// with the attempt suffix, and the File id when that segment is empty. A key
// is free when no object and no File row of the folder has it. The caller
// holds the folder's row lock, so the choice stays valid until its row
// commits.
func folderObjectKey(ctx context.Context, tx *gorm.DB, store storage.Storage, folderID, name, fileID string) (string, error) {
	base := name
	if i := strings.LastIndex(base, "/"); i >= 0 {
		base = base[i+1:]
	}
	if base == "" {
		base = fileID
	}
	for attempt := 0; attempt < maxObjectKeyAttempts; attempt++ {
		key := utility.StorageObjectName(base, attempt, utility.StorageKeyMaxBytes)
		exists, err := store.ObjectExists(ctx, folderID, key)
		if err != nil {
			return "", fmt.Errorf("check object key %s: %w", key, err)
		}
		if exists {
			continue
		}
		var named int64
		if err := tx.WithContext(ctx).Model(&entity.File{}).Where("parent_id = ? AND location = ?", folderID, key).Count(&named).Error; err != nil {
			return "", fmt.Errorf("check object key %s: %w", key, err)
		}
		if named == 0 {
			return key, nil
		}
	}
	return "", fmt.Errorf("no free object key for %q", name)
}

// maxObjectKeyAttempts bounds the key search of one new object.
const maxObjectKeyAttempts = 1000

// checkSourcesDisjoint reports false with a message when a selected source
// entry is an ancestor or descendant of another selected source entry.
// A folder moves with its whole subtree, so a descendant selected alongside
// its ancestor would be moved twice.
func (s *FileService) checkSourcesDisjoint(ctx context.Context, files []*entity.File) (bool, string) {
	if len(files) < 2 {
		return true, ""
	}

	srcIDs := make(map[string]struct{}, len(files))
	for _, f := range files {
		srcIDs[f.ID] = struct{}{}
	}

	for _, file := range files {
		ancestors, err := s.fileDAO.GetAllParentFolders(ctx, dao.DB, file.ID)
		if err != nil {
			return false, "failed to check source folder hierarchy: " + err.Error()
		}
		for _, ancestor := range ancestors {
			if ancestor.ID == file.ID {
				// GetAllParentFolders includes the entry itself.
				continue
			}
			if _, ok := srcIDs[ancestor.ID]; ok {
				return false, "cannot move a folder together with its descendant"
			}
		}
	}

	return true, ""
}

// renameLinkedDocuments renames every knowledgebase document linked to the
// given file so the new name is reflected in all linked datasets. Only the
// document name is synced; no other denormalized field is updated on rename.
func (s *FileService) renameLinkedDocuments(ctx context.Context, db *gorm.DB, fileID, newName string) error {
	informs, err := s.file2DocumentDAO.GetByFileID(ctx, db, fileID)
	if err != nil {
		return err
	}
	documentDAO := dao.NewDocumentDAO()
	for _, inform := range informs {
		if inform.DocumentID == nil {
			continue
		}
		if err := documentDAO.UpdateByID(ctx, db, *inform.DocumentID, map[string]interface{}{"name": newName}); err != nil {
			return err
		}
	}
	return nil
}
