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
	"strings"
	"sync"
	"time"

	"go.uber.org/zap"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/entity"
	"ragflow/internal/permission"
	permissionresponse "ragflow/internal/permission/response"
	"ragflow/internal/service/file"
)

func resolveSkillSpaceTenantID(ctx context.Context, spaceID string, operation permission.Operation) (string, error) {
	spaceID = normalizeSpaceID(spaceID)
	if spaceID == defaultSkillSpaceID {
		return requireCurrentTenantID(ctx)
	}

	access, err := permission.NewDatabaseChecker(dao.DB).ResolveAccess(ctx, permission.ResourceRef{
		Kind: permission.ResourceKindSkillSpace,
		ID:   spaceID,
	})
	if err != nil {
		return "", err
	}
	if !access.Allows(operation) {
		return "", permission.ErrPermissionDenied
	}
	return access.TenantID, nil
}

// SkillSpaceService handles business logic for skills space operations
type SkillSpaceService struct {
	spaceDAO             *dao.SkillSpaceDAO
	fileDAO              *dao.FileDAO
	fileService          *file.FileService
	configDAO            *dao.SkillSearchConfigDAO
	tenantDAO            *dao.TenantDAO
	skillsFolderCache    map[string]string // tenant-keyed cache for skills folder ID
	skillsFolderMu       sync.RWMutex      // protects skillsFolderCache
	skillsFolderCreateMu sync.Map          // tenant-scoped locks for folder creation
	spaceCreateMu        sync.Map          // tenant-scoped locks for space creation (prevents TOCTOU races)
}

// NewSkillSpaceService creates a new SkillSpaceService instance.
// dr is the document remover used when deleting files; it must be non-nil.
func NewSkillSpaceService(dr file.DocRemover) *SkillSpaceService {
	return &SkillSpaceService{
		spaceDAO:          dao.NewSkillSpaceDAO(),
		fileDAO:           dao.NewFileDAO(),
		fileService:       file.NewFileService(dr),
		configDAO:         dao.NewSkillSearchConfigDAO(),
		tenantDAO:         dao.NewTenantDAO(),
		skillsFolderCache: make(map[string]string),
	}
}

// CreateSpaceRequest represents the request to create a skills space
type CreateSpaceRequest struct {
	Name        string `json:"name" binding:"required"`
	Description string `json:"description"`
	EmbdID      string `json:"embd_id"`
	RerankID    string `json:"rerank_id"`
}

// UpdateSpaceRequest represents the request to update a skills space
type UpdateSpaceRequest struct {
	Name        *string `json:"name"`
	Description string  `json:"description"`
	EmbdID      string  `json:"embd_id"`
	RerankID    string  `json:"rerank_id"`
	TopK        int     `json:"top_k"`
}

// getSkillsFolderID gets or creates the skills folder for a tenant
// Uses tenant-scoped locking to prevent duplicate folder creation
func (s *SkillSpaceService) getSkillsFolderID(ctx context.Context, tenantID string) (string, error) {
	// Return cached value if available (read lock)
	s.skillsFolderMu.RLock()
	if cachedID, ok := s.skillsFolderCache[tenantID]; ok && cachedID != "" {
		s.skillsFolderMu.RUnlock()
		return cachedID, nil
	}
	s.skillsFolderMu.RUnlock()

	// Acquire tenant-scoped creation lock
	lock, _ := s.skillsFolderCreateMu.LoadOrStore(tenantID, &sync.Mutex{})
	lock.(*sync.Mutex).Lock()
	defer lock.(*sync.Mutex).Unlock()

	// Double-check cache after acquiring lock
	s.skillsFolderMu.RLock()
	if cachedID, ok := s.skillsFolderCache[tenantID]; ok && cachedID != "" {
		s.skillsFolderMu.RUnlock()
		return cachedID, nil
	}
	s.skillsFolderMu.RUnlock()

	// Get root folder
	rootFolder, err := s.fileDAO.GetRootFolder(ctx, dao.DB, tenantID)
	if err != nil {
		return "", fmt.Errorf("failed to get root folder: %w", err)
	}

	// Look for skills folder under root
	files, _, err := s.fileDAO.GetByPfID(ctx, dao.DB, tenantID, rootFolder.ID, 0, 0, []dao.OrderTerm{{Column: "name"}}, "", false)
	if err != nil {
		return "", fmt.Errorf("failed to list root folder contents: %w", err)
	}

	for _, file := range files {
		if file.Type == "folder" && file.Name == "skills" {
			// Cache the result (write lock)
			s.skillsFolderMu.Lock()
			s.skillsFolderCache[tenantID] = file.ID
			s.skillsFolderMu.Unlock()
			return file.ID, nil
		}
	}

	// Skills folder not found, create it
	common.Info("Creating skills folder", zap.String("tenant_id", tenantID))
	folderID := common.GenerateUUID()
	folder := &entity.File{
		ID:         folderID,
		ParentID:   rootFolder.ID,
		UserID:     tenantID,
		TenantID:   tenantID,
		CreatedBy:  tenantID,
		Name:       "skills",
		Type:       "folder",
		Size:       0,
		SourceType: "system",
	}

	if err = s.fileDAO.Create(ctx, dao.DB, folder); err != nil {
		return "", fmt.Errorf("failed to create skills folder: %w", err)
	}

	// Cache the result (write lock)
	s.skillsFolderMu.Lock()
	s.skillsFolderCache[tenantID] = folderID
	s.skillsFolderMu.Unlock()

	return folderID, nil
}

// CreateSpace creates a new skills space with associated folder. docEngine
// serves the cleanup that a create restarts for a same-name space left in the
// deleting state.
func (s *SkillSpaceService) CreateSpace(ctx context.Context, req *CreateSpaceRequest, docEngine engine.DocEngine) (map[string]interface{}, common.ErrorCode, error) {
	userID := permission.UserIDFromContext(ctx)
	// Validate name
	if req.Name == "" {
		return nil, common.CodeDataError, fmt.Errorf("space name is required")
	}
	tenantID, err := requireCurrentTenantID(ctx)
	if err != nil {
		code, normalized := permissionresponse.NormalizeHidden(err)
		return nil, code, normalized
	}
	defaultEmbdID := req.EmbdID
	if defaultEmbdID == "" {
		// A gp- embedding-group default must stay un-picked: the space then
		// runs on the whole group (embedding flip included) instead of being
		// pinned to whichever member was first at creation time.
		if groupRef, gerr := NewModelFactory().DefaultModelReference(permission.WithTenantID(ctx, tenantID), entity.ModelTypeEmbedding); gerr == nil {
			if _, isGroup := common.ParseGroupModelRef(groupRef); isGroup {
				defaultEmbdID = groupRef
			}
		}
		if defaultEmbdID == "" {
			info, modelErr := NewModelFactory().ResolveDefaultInfo(permission.WithTenantID(ctx, tenantID), entity.ModelTypeEmbedding)
			if modelErr == nil {
				defaultEmbdID = ModelReference(info)
			} else if !errors.Is(modelErr, ErrNoDefaultModel) {
				common.Error("Failed to resolve default embedding model for skill space", modelErr,
					zap.String("tenantID", tenantID), zap.String("userID", userID))
				return nil, common.CodeOperatingError, fmt.Errorf("failed to resolve default embedding model: %w", modelErr)
			}
		}
	}

	// Tenant-scoped serialization to prevent concurrent create/delete races
	tenantKey := tenantID + ":" + req.Name
	mu, _ := s.spaceCreateMu.LoadOrStore(tenantKey, &sync.Mutex{})
	tenantMu := mu.(*sync.Mutex)
	tenantMu.Lock()
	defer func() {
		tenantMu.Unlock()
		s.spaceCreateMu.Delete(tenantKey)
	}()

	// Fall back to a numbered name when an active space already uses the
	// requested one, mirroring the dataset create rule.
	// skill_space.name is a 128-character column; keep generated names within it.
	spaceName, err := common.UniqueName(req.Name, common.NameLimit128, func(candidate string) (bool, error) {
		existing, lookupErr := s.spaceDAO.GetByTenantAndName(ctx, dao.DB, tenantID, candidate)
		if lookupErr != nil {
			if dao.IsNotFoundErr(lookupErr) {
				return false, nil
			}
			return false, lookupErr
		}
		return existing != nil, nil
	})
	if err != nil {
		return nil, common.CodeOperatingError, err
	}

	// Check if there's a space with the same name that is currently being deleted
	existingSpaceAny, err := s.spaceDAO.GetByTenantAndNameAnyStatus(ctx, dao.DB, tenantID, spaceName)
	if err == nil && existingSpaceAny != nil && existingSpaceAny.Status == entity.SpaceStatusDeleting {
		// A space at "2" is in no list, so its name is all a user has left of
		// it: a cleanup that could not finish would refuse the name for good.
		// A caller who may delete the space restarts the cleanup, as a repeat
		// DeleteSpace does, and learns the id; any other caller gets neither.
		deleteTenantID, deleteErr := resolveSkillSpaceTenantID(ctx, existingSpaceAny.ID, permission.OperationDelete)
		if deleteErr != nil {
			return nil, common.CodeDataError, fmt.Errorf("space with name '%s' is being deleted, please try again later", spaceName)
		}
		common.Info("Space of the requested name is still deleting, restarting the cleanup", zap.String("spaceID", existingSpaceAny.ID))
		go s.asyncDeleteSpace(ctx, existingSpaceAny.ID, existingSpaceAny.FolderID, deleteTenantID, docEngine)
		return nil, common.CodeDataError, fmt.Errorf("space with name '%s' (id %s) is being deleted, please try again later", spaceName, existingSpaceAny.ID)
	}

	// Check if there's a deleted/non-active space with the same name and permanently delete it
	// This handles the case where a previous creation failed partially
	// Only delete non-active spaces (status != '1') to prevent TOCTOU race
	if err = s.spaceDAO.DeletePermanentByName(ctx, dao.DB, tenantID, spaceName); err != nil {
		common.Warn("Failed to delete permanent space by name", zap.Error(err))
	}

	// Get skills folder ID
	skillsFolderID, err := s.getSkillsFolderID(ctx, tenantID)
	if err != nil {
		common.Error("Failed to get skills folder ID", err)
		return nil, common.CodeOperatingError, err
	}

	// Check if there's an existing folder with the same name under skills folder
	// If exists, delete it to prevent duplicate folder names
	existingFolders, err := s.fileDAO.Query(ctx, dao.DB, spaceName, skillsFolderID, tenantID)
	if err != nil {
		return nil, common.CodeOperatingError, fmt.Errorf("failed to query existing folders: %w", err)
	}
	for _, f := range existingFolders {
		if f.Type == "folder" && f.Name == spaceName {
			common.Info("Deleting existing space folder with same name", zap.String("folderID", f.ID), zap.String("name", spaceName))
			// The folder delete path releases the objects and the commit
			// history of the folder and refuses a folder that got a new
			// entry; it authorizes against the folder creator, who owns it,
			// as asyncDeleteSpace does.
			// A purge that fails refuses the create: creating anyway would
			// leave two space folders of one name.
			actingUserID, gone, ownerErr := s.resolveSpaceFolderOwner(ctx, f.ID)
			switch {
			case gone:
			case actingUserID == "":
				common.Warn("Failed to resolve the creator of the existing space folder", zap.String("folderID", f.ID), zap.Error(ownerErr))
				return nil, common.CodeOperatingError, fmt.Errorf("failed to resolve the creator of the existing space folder %s: %w", f.ID, ownerErr)
			default:
				if err = s.fileService.DeleteFiles(permission.WithIdentity(ctx, actingUserID, tenantID), []string{f.ID}); err != nil {
					common.Warn("Failed to delete existing folder", zap.String("folderID", f.ID), zap.Error(err))
					return nil, spaceWriteErrorCode(err), fmt.Errorf("failed to delete the existing space folder %s: %w", f.ID, err)
				}
			}
			break
		}
	}

	// Generate space ID and folder ID
	spaceID := common.GenerateUUID()
	folderID := common.GenerateUUID()

	// Create folder for the space under skills folder
	folder := &entity.File{
		ID:         folderID,
		ParentID:   skillsFolderID,
		UserID:     userID,
		TenantID:   tenantID,
		CreatedBy:  userID,
		Name:       spaceName,
		Type:       "folder",
		Size:       0,
		SourceType: "skill_space",
	}

	// Create the space
	space := &entity.SkillSpace{
		ID:          spaceID,
		UserID:      userID,
		TenantID:    tenantID,
		Name:        spaceName,
		FolderID:    folderID,
		Description: req.Description,
		EmbdID:      req.EmbdID,
		RerankID:    req.RerankID,
		TopK:        10,
		Status:      "1",
	}

	if err = dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		// The space folder goes under the skills folder with that folder's
		// row lock held, like every other writer of a row under a folder; the
		// skills folder id may come from the cache and the row be gone.
		if _, err := dao.LockParentFolder(ctx, tx, skillsFolderID); err != nil {
			return err
		}
		if err := s.fileDAO.Create(ctx, tx, folder); err != nil {
			return fmt.Errorf("failed to create space folder: %w", err)
		}
		if err := s.spaceDAO.Create(ctx, tx, space); err != nil {
			return fmt.Errorf("failed to create space: %w", err)
		}
		return permission.NewDatabaseChecker(tx).GrantResourceOwner(ctx, permission.ResourceRef{Kind: permission.ResourceKindSkillSpace, ID: spaceID})
	}); err != nil {
		if errors.Is(err, dao.ErrParentFolderGone) {
			// The cached skills folder was deleted: the next request
			// resolves (or recreates) it.
			s.skillsFolderMu.Lock()
			delete(s.skillsFolderCache, tenantID)
			s.skillsFolderMu.Unlock()
		}
		common.Error("Failed to create skill space", err)
		return nil, spaceWriteErrorCode(err), err
	}

	// Create default search config for this space
	if req.EmbdID == "" && defaultEmbdID != "" {
		common.Info("Using tenant member default embedding model", zap.String("tenantID", tenantID), zap.String("embdID", defaultEmbdID))
	} else if defaultEmbdID == "" {
		common.Warn("Tenant has no default embedding model, skill search will not work until configured", zap.String("tenantID", tenantID))
	}
	if defaultEmbdID != "" {
		if _, err := s.configDAO.GetOrCreate(ctx, dao.DB, tenantID, spaceID, defaultEmbdID); err != nil {
			common.Warn("Failed to create skill search config for new space",
				zap.String("tenantID", tenantID),
				zap.String("spaceID", spaceID),
				zap.String("embdID", defaultEmbdID),
				zap.Error(err))
		}
	}

	return space.ToMap(), common.CodeSuccess, nil
}

// ListSpaces lists skill spaces the caller can read.
func (s *SkillSpaceService) ListSpaces(ctx context.Context) (map[string]interface{}, common.ErrorCode, error) {
	spaceScope, err := permission.NewDatabaseChecker(dao.DB).Scope(ctx, permission.ScopeQuery{
		Kind:      permission.ResourceKindSkillSpace,
		Operation: permission.OperationRead,
	})
	if err != nil {
		code, normalized := permissionresponse.NormalizeHidden(err)
		return nil, code, normalized
	}
	spaceIDs := spaceScope.ResourceIDs
	if spaceScope.Mode != permission.ScopeIDs {
		spaceIDs = []string{}
	}
	spaces, err := s.spaceDAO.GetByIDs(ctx, dao.DB, spaceIDs)
	if err != nil {
		return nil, common.CodeOperatingError, fmt.Errorf("failed to list spaces: %w", err)
	}

	// Convert to maps
	spaceList := make([]map[string]interface{}, len(spaces))
	for i, space := range spaces {
		spaceList[i] = space.ToMap()
	}

	return map[string]interface{}{
		"spaces": spaceList,
		"total":  len(spaceList),
	}, common.CodeSuccess, nil
}

// GetSpace retrieves a skills space by ID (includes deleting status for visibility)
func (s *SkillSpaceService) GetSpace(ctx context.Context, spaceID string) (map[string]interface{}, common.ErrorCode, error) {
	if _, err := resolveSkillSpaceTenantID(ctx, spaceID, permission.OperationRead); err != nil {
		code, normalized := permissionresponse.NormalizeHidden(err)
		return nil, code, normalized
	}
	space, err := s.spaceDAO.GetByIDAnyStatus(ctx, dao.DB, spaceID)
	if err != nil {
		code, normalized := permissionresponse.NormalizeHidden(permission.ErrResourceNotFound)
		return nil, code, normalized
	}

	// Return deleted spaces as not found
	if space.Status == entity.SpaceStatusDeleted {
		code, normalized := permissionresponse.NormalizeHidden(permission.ErrResourceNotFound)
		return nil, code, normalized
	}

	return space.ToMap(), common.CodeSuccess, nil
}

// UpdateSpace updates a skills space
func (s *SkillSpaceService) UpdateSpace(ctx context.Context, spaceID string, req *UpdateSpaceRequest) (map[string]interface{}, common.ErrorCode, error) {
	tenantID, err := resolveSkillSpaceTenantID(ctx, spaceID, permission.OperationUpdate)
	if err != nil {
		code, normalized := permissionresponse.NormalizeHidden(err)
		return nil, code, normalized
	}
	space, err := s.spaceDAO.GetByID(ctx, dao.DB, spaceID)
	if err != nil {
		code, normalized := permissionresponse.NormalizeHidden(permission.ErrResourceNotFound)
		return nil, code, normalized
	}

	// Build updates
	updates := make(map[string]interface{})

	newName := ""
	if req.Name != nil {
		newName = strings.TrimSpace(*req.Name)
		if newName == "" {
			return nil, common.CodeDataError, errors.New("name cannot be empty or whitespace")
		}
		if err := common.ValidateNameRunes(newName, common.NameLimit128); err != nil {
			return nil, common.CodeDataError, err
		}
	}

	if newName != "" && newName != space.Name {
		// Reject a rename onto another space's name; case-only changes are
		// allowed, matching the dataset rename rule.
		available, err := common.NameAvailable(space.Name, newName, func(candidate string) (bool, error) {
			existing, lookupErr := s.spaceDAO.GetByTenantAndName(ctx, dao.DB, tenantID, candidate)
			if lookupErr != nil {
				if dao.IsNotFoundErr(lookupErr) {
					return false, nil
				}
				return false, lookupErr
			}
			return existing != nil && existing.ID != spaceID, nil
		})
		if err != nil {
			return nil, common.CodeOperatingError, err
		}
		if !available {
			return nil, common.CodeDataError, fmt.Errorf("space with name '%s' already exists", newName)
		}

		originalName := space.Name
		updates["name"] = newName

		// Update space first, then folder (atomic-like behavior with rollback on failure)
		if err = s.spaceDAO.UpdateByID(ctx, dao.DB, spaceID, updates); err != nil {
			return nil, common.CodeOperatingError, fmt.Errorf("failed to update space name: %w", err)
		}

		// Update folder name as well - if this fails, rollback space name
		if err = s.fileDAO.UpdateByID(ctx, dao.DB, space.FolderID, map[string]interface{}{"name": newName}); err != nil {
			common.Error("Failed to update folder name, rolling back space name", err)
			// Rollback space name
			if rollbackErr := s.spaceDAO.UpdateByID(ctx, dao.DB, spaceID, map[string]interface{}{"name": originalName}); rollbackErr != nil {
				common.Error("Failed to rollback space name after folder rename failure", rollbackErr)
			}
			return nil, common.CodeOperatingError, fmt.Errorf("failed to update folder name: %w", err)
		}

		// Clear updates map since we've already applied name change
		delete(updates, "name")
	}

	if req.Description != space.Description {
		updates["description"] = req.Description
	}
	if req.EmbdID != "" && req.EmbdID != space.EmbdID {
		updates["embd_id"] = req.EmbdID
	}
	if req.RerankID != space.RerankID {
		updates["rerank_id"] = req.RerankID
	}
	if req.TopK > 0 && req.TopK != space.TopK {
		updates["top_k"] = req.TopK
	}

	if len(updates) > 0 {
		if err = s.spaceDAO.UpdateByID(ctx, dao.DB, spaceID, updates); err != nil {
			return nil, common.CodeOperatingError, fmt.Errorf("failed to update space: %w", err)
		}
	}

	// Refresh space data
	space, _ = s.spaceDAO.GetByID(ctx, dao.DB, spaceID)
	return space.ToMap(), common.CodeSuccess, nil
}

// DeleteSpace starts asynchronous deletion of a skills space and returns immediately.
// The space status is set to "deleting" and the actual cleanup runs in a background goroutine.
func (s *SkillSpaceService) DeleteSpace(ctx context.Context, spaceID string, docEngine engine.DocEngine) (common.ErrorCode, error) {
	tenantID, err := resolveSkillSpaceTenantID(ctx, spaceID, permission.OperationDelete)
	if err != nil {
		code, normalized := permissionresponse.NormalizeHidden(err)
		return code, normalized
	}
	// Get space regardless of status (could be retrying a failed delete)
	space, err := s.spaceDAO.GetByIDAnyStatus(ctx, dao.DB, spaceID)
	if err != nil {
		code, normalized := permissionresponse.NormalizeHidden(permission.ErrResourceNotFound)
		return code, normalized
	}

	// A space still at "2" was left behind by an earlier cleanup that could not
	// finish, so a repeat delete is how it gets retried: re-drive the cleanup
	// instead of answering with a no-op success that would strand it for good.
	if space.Status == entity.SpaceStatusDeleting {
		common.Info("Space is already deleting, restarting the cleanup", zap.String("spaceID", spaceID))
		go s.asyncDeleteSpace(ctx, spaceID, space.FolderID, tenantID, docEngine)
		return common.CodeSuccess, nil
	}

	// If already deleted, return success (idempotent)
	if space.Status == entity.SpaceStatusDeleted {
		common.Info("Space is already deleted", zap.String("spaceID", spaceID))
		return common.CodeSuccess, nil
	}

	// CAS: status must be "1" (active) → "2" (deleting) to prevent concurrent deletes
	swapped, err := s.spaceDAO.CASStatus(ctx, dao.DB, spaceID, entity.SpaceStatusActive, entity.SpaceStatusDeleting)
	if err != nil {
		return common.CodeOperatingError, fmt.Errorf("failed to update space status: %w", err)
	}
	if !swapped {
		// Another request already changed the status
		return common.CodeOperatingError, fmt.Errorf("space is being modified by another request")
	}

	common.Info("Space marked as deleting, starting async cleanup", zap.String("spaceID", spaceID), zap.String("tenantID", tenantID))

	// Launch async deletion in background goroutine
	go s.asyncDeleteSpace(ctx, spaceID, space.FolderID, tenantID, docEngine)

	return common.CodeSuccess, nil
}

// spaceFolderRetryWait is the pause between the two folder delete attempts of
// asyncDeleteSpace. Tests replace it.
var spaceFolderRetryWait = func() { time.Sleep(5 * time.Second) }

// spaceCleanupRunning holds the ids of the spaces whose cleanup runs in this
// process. DeleteSpace and CreateSpace start a cleanup on every request for a
// space in the deleting state; a second cleanup of one space would delete the
// same folder again and, in its last step, the row the first one just marked
// deleted.
var spaceCleanupRunning sync.Map

// asyncDeleteSpace performs the actual deletion work in the background.
// It deletes the search index, removes files via Go FileService, and soft-deletes the space record.
// The space is marked deleted only when its folder is gone: a folder delete
// that fails twice leaves the space in the deleting state.
// One cleanup per space runs at a time in this process: a call made while
// another one runs returns at once and leaves the status alone.
func (s *SkillSpaceService) asyncDeleteSpace(ctx context.Context, spaceID, folderID, tenantID string, docEngine engine.DocEngine) {
	// Detach from the caller's cancellation: the request context is canceled once
	// the handler returns, which is before this goroutine reaches the database.
	ctx = context.WithoutCancel(ctx)

	if _, running := spaceCleanupRunning.LoadOrStore(spaceID, struct{}{}); running {
		common.Info("Space cleanup is already running, not starting another", zap.String("spaceID", spaceID))
		return
	}
	defer spaceCleanupRunning.Delete(spaceID)

	defer func() {
		if r := recover(); r != nil {
			// The folder may survive a panic, so the space stays at "2" for a
			// repeat delete, as after a folder delete that failed twice.
			common.Warn("Panic in asyncDeleteSpace, keeping the space in the deleting state", zap.Any("recover", r), zap.String("spaceID", spaceID))
		}
	}()

	// Step 1: Delete the search index
	if docEngine != nil {
		indexName := SkillIndexName(tenantID, spaceID)
		common.Info("Async deleting space index", zap.String("index", indexName), zap.String("spaceID", spaceID))
		deleteCtx, cancel := context.WithTimeout(ctx, 60*time.Second)
		if err := docEngine.DropChunkStore(deleteCtx, indexName, "skill"); err != nil {
			common.Warn("Failed to delete space index during async delete", zap.String("index", indexName), zap.Error(err))
			// Continue with other cleanup steps
		} else {
			common.Info("Successfully deleted space index", zap.String("index", indexName))
		}
		cancel()
	}

	// Step 2: Delete folder and storage via Go FileService
	common.Info("Async deleting space folder via Go FileService", zap.String("folderID", folderID), zap.String("spaceID", spaceID))
	// DeleteFiles authorizes the whole tree against the folder creator's grant,
	// and a tenant member can create the space while only the tenant owner may
	// delete it, so tenantID is not the principal that owns the folder.
	actingUserID, folderGone, ownerErr := s.resolveSpaceFolderOwner(ctx, folderID)
	switch {
	case folderGone:
		common.Info("Space folder is already gone, skipping the folder cleanup", zap.String("folderID", folderID))
	case actingUserID == "":
		// Any attempt now would be authorized against a principal that does not
		// own the folder, so DeleteFiles would refuse it and the space would be
		// reported deleted while its folder rows and objects survive. Keep the
		// space at "2"; a repeat delete request re-drives this cleanup.
		common.Error(fmt.Sprintf("Failed to resolve the space folder creator, keeping the space in the deleting state, spaceID=%s, folderID=%s, error=%v", spaceID, folderID, ownerErr), nil)
		return
	default:
		ctxFS, cancelFS := context.WithTimeout(ctx, 60*time.Second)
		defer cancelFS()
		ctxFS = permission.WithIdentity(ctxFS, actingUserID, tenantID)
		err := s.fileService.DeleteFiles(ctxFS, []string{folderID})
		if err != nil {
			common.Error(fmt.Sprintf("Failed to delete space folder via Go FileService during async delete, spaceID=%s, error=%v", spaceID, err), nil)
			// Retry once with a delay (same ctxFS, still valid)
			spaceFolderRetryWait()
			if retryErr := s.fileService.DeleteFiles(ctxFS, []string{folderID}); retryErr != nil {
				// The folder rows or objects survive, whatever the error: a
				// lock conflict, a folder that got a new entry, a held fork
				// lease and an expired budget pass; a refused grant does not,
				// but a space at "0" has no request that reaches its folder
				// again, and CreateSpace's same-name purge runs this same
				// delete as the same principal. Keep the space at "2"; a
				// repeat delete request re-drives this cleanup.
				common.Error(fmt.Sprintf("Retry failed to delete space folder, keeping the space in the deleting state, spaceID=%s, folderID=%s, error=%v", spaceID, folderID, retryErr), nil)
				return
			}
			common.Info("Successfully deleted space folder on retry via Go FileService", zap.String("folderID", folderID))
		} else {
			common.Info("Successfully deleted space folder via Go FileService", zap.String("folderID", folderID))
		}
	}

	// Step 3: Soft delete the space record (status "2" → "0")
	// First, permanently remove any previously deleted spaces with the same tenant+name
	// to avoid UNIQUE INDEX constraint violation when changing status from "2" to "0"
	// The index and folder steps can outlast one cleanup window, so the final status
	// update gets its own budget; an expired context would strand the space at "2".
	finalCtx, finalCancel := context.WithTimeout(ctx, 30*time.Second)
	defer finalCancel()
	space, err := s.spaceDAO.GetByIDAnyStatus(finalCtx, dao.DB, spaceID)
	if err == nil && space != nil {
		_ = s.spaceDAO.DeletePermanentByName(finalCtx, dao.DB, space.TenantID, space.Name)
	}

	swapped, err := s.spaceDAO.CASStatus(finalCtx, dao.DB, spaceID, entity.SpaceStatusDeleting, entity.SpaceStatusDeleted)
	if err != nil {
		common.Error(fmt.Sprintf("Failed to update space status to deleted, spaceID=%s", spaceID), err)
		return
	}
	if !swapped {
		common.Warn("Space status was not 'deleting' when trying to mark as deleted", zap.String("spaceID", spaceID))
		return
	}

	common.Info("Successfully completed async space deletion", zap.String("spaceID", spaceID))
}

// resolveSpaceFolderOwner returns the user whose grant authorizes deleting the
// space folder. folderGone reports a row that no longer exists, which is not a
// failure. An empty user without an error means the row carries no creator, so
// the principal cannot be derived from it.
//
// The detached cleanup context has no deadline, so every attempt bounds its own
// read; a stalled lookup would otherwise block the cleanup before the bounded
// delete. Transient lookup errors are retried because guessing the principal
// makes the guarded delete fail every attempt.
func (s *SkillSpaceService) resolveSpaceFolderOwner(ctx context.Context, folderID string) (string, bool, error) {
	const attempts = 2
	var lastErr error
	for attempt := 0; attempt < attempts; attempt++ {
		lookupCtx, cancel := context.WithTimeout(ctx, 30*time.Second)
		folder, err := s.fileDAO.GetByID(lookupCtx, dao.DB, folderID)
		cancel()
		if err == nil {
			return folder.CreatedBy, false, nil
		}
		if errors.Is(err, gorm.ErrRecordNotFound) {
			return "", true, nil
		}
		lastErr = err
	}
	return "", false, lastErr
}

// spaceWriteErrorCode answers a failed folder write of CreateSpace: a lock
// conflict (MySQL 1213 or 1205: the transaction rolled back), a folder that got
// a new entry or a file that got a new link while it was being deleted is a
// conflict the caller can repeat; anything else is an operating error.
func spaceWriteErrorCode(err error) common.ErrorCode {
	if dao.IsLockConflict(err) || errors.Is(err, file.ErrFolderNotEmpty) || errors.Is(err, file.ErrFileLinked) {
		return common.CodeConflict
	}
	return common.CodeOperatingError
}

// GetSpaceByFolderID retrieves a skills space by its folder ID
func (s *SkillSpaceService) GetSpaceByFolderID(ctx context.Context, folderID string) (map[string]interface{}, common.ErrorCode, error) {
	space, err := s.spaceDAO.GetByFolderID(ctx, dao.DB, folderID)
	if err != nil {
		code, normalized := permissionresponse.NormalizeHidden(permission.ErrResourceNotFound)
		return nil, code, normalized
	}
	if _, err := resolveSkillSpaceTenantID(ctx, space.ID, permission.OperationRead); err != nil {
		code, normalized := permissionresponse.NormalizeHidden(err)
		return nil, code, normalized
	}

	return space.ToMap(), common.CodeSuccess, nil
}
