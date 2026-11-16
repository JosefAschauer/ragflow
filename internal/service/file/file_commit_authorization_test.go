package file

import (
	"context"
	"errors"
	"strings"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/permission"
	"ragflow/internal/permission/testsupport"

	"gorm.io/gorm"
)

// newCommitAuthTestDB reuses the page-commit harness and adds the file table
// plus the tables the permission checker reads for File and folder rows:
// user_tenant (membership and tenant owners), file2document and document
// (dataset links) and knowledgebase (the linked datasets).
func newCommitAuthTestDB(t *testing.T) *gorm.DB {
	t.Helper()
	db := newPageCommitTestDB(t)
	if err := db.AutoMigrate(
		&entity.File{},
		&entity.File2Document{},
		&entity.Document{},
		&entity.Knowledgebase{},
		&entity.UserTenant{},
	); err != nil {
		t.Fatalf("auto migrate commit authorization tables: %v", err)
	}
	return db
}

// seedTenantMembership adds an active membership row for userID in tenantID.
func seedTenantMembership(t *testing.T, db *gorm.DB, userID, tenantID string, role permission.TenantRole) {
	t.Helper()
	valid := string(entity.StatusValid)
	row := &entity.UserTenant{
		ID:       "ut-" + userID + "-" + tenantID,
		UserID:   userID,
		TenantID: tenantID,
		Role:     string(role),
		Status:   &valid,
	}
	if err := db.Create(row).Error; err != nil {
		t.Fatalf("seed membership %s in %s: %v", userID, tenantID, err)
	}
}

// commitAuthOwnerContext is the request identity of the tenant-a owner, who
// created every tenant-a row of the fixture below.
func commitAuthOwnerContext(t *testing.T) context.Context {
	t.Helper()
	return permission.WithIdentity(t.Context(), "tenant-a", "tenant-a")
}

type commitAuthFixture struct {
	db      *gorm.DB
	fileSub *entity.File
}

func newCommitAuthFixture(t *testing.T) *commitAuthFixture {
	t.Helper()
	f := &commitAuthFixture{db: newCommitAuthTestDB(t)}
	seedTenantMembership(t, f.db, "tenant-a", "tenant-a", permission.RoleOwner)
	seedTenantMembership(t, f.db, "tenant-b", "tenant-b", permission.RoleOwner)
	if err := testsupport.PrepareEnterprisePermissionFixture(f.db, "tenant-a", "tenant-a"); err != nil {
		t.Fatalf("prepare permission fixture: %v", err)
	}
	mk := func(id, parentID, tenantID, name, fileType, location string, size int64) *entity.File {
		row := &entity.File{
			ID:        id,
			ParentID:  parentID,
			TenantID:  tenantID,
			CreatedBy: tenantID,
			Name:      name,
			Type:      fileType,
			Size:      size,
		}
		if location != "" {
			row.Location = &location
		}
		if err := f.db.Create(row).Error; err != nil {
			t.Fatalf("create %s: %v", id, err)
		}
		return row
	}
	// tenant-a owns two sibling workspaces; tenant-b owns a third one.
	mk("folder-a", "folder-a", "tenant-a", "workspace-a", "folder", "", 0)
	mk("file-a", "folder-a", "tenant-a", "a.txt", "txt", "live/a.txt", 3)
	mk("sub-a", "folder-a", "tenant-a", "sub", "folder", "", 0)
	f.fileSub = mk("file-sub", "sub-a", "tenant-a", "nested.txt", "txt", "live/nested.txt", 3)
	mk("folder-b", "folder-b", "tenant-a", "workspace-b", "folder", "", 0)
	mk("file-b", "folder-b", "tenant-a", "b.txt", "txt", "live/b.txt", 3)
	mk("folder-c", "folder-c", "tenant-b", "workspace-c", "folder", "", 0)
	mk("file-c", "folder-c", "tenant-b", "c.txt", "txt", "live/c.txt", 3)
	return f
}

func (f *commitAuthFixture) assertUntouched(t *testing.T, id, wantName, wantLocation string) {
	t.Helper()
	var row entity.File
	if err := f.db.Where("id = ?", id).First(&row).Error; err != nil {
		t.Fatalf("reload %s: %v", id, err)
	}
	if row.Name != wantName {
		t.Fatalf("file %s name = %q, want %q", id, row.Name, wantName)
	}
	if row.Location == nil || *row.Location != wantLocation {
		t.Fatalf("file %s location = %v, want %q", id, row.Location, wantLocation)
	}
	if row.Size != 3 {
		t.Fatalf("file %s size = %d, want 3", id, row.Size)
	}
	var commits int64
	if err := f.db.Model(&entity.FileCommit{}).Count(&commits).Error; err != nil {
		t.Fatalf("count commits: %v", err)
	}
	if commits != 0 {
		t.Fatalf("rejected commit was persisted: %d rows", commits)
	}
}

// A commit only proves the caller may use the target folder; every
// files[].file_id is independent input, so the service must reject IDs that
// live outside that folder tree instead of writing those rows (IDOR/CWE-639).
func TestCreateCommitRejectsFilesOutsideFolder(t *testing.T) {
	f := newCommitAuthFixture(t)
	svc := NewFileCommitService()
	ctx := commitAuthOwnerContext(t)

	cases := []struct {
		name         string
		change       entity.FileChange
		victim       string
		wantName     string
		wantLocation string
	}{
		{
			name:         "modify file of another tenant",
			change:       entity.FileChange{FileID: "file-c", Operation: "modify", FileName: "c.txt", Content: "pwned"},
			victim:       "file-c",
			wantName:     "c.txt",
			wantLocation: "live/c.txt",
		},
		{
			name:         "modify file of a sibling workspace",
			change:       entity.FileChange{FileID: "file-b", Operation: "modify", FileName: "b.txt", Content: "pwned"},
			victim:       "file-b",
			wantName:     "b.txt",
			wantLocation: "live/b.txt",
		},
		{
			name:         "rename file of a sibling workspace",
			change:       entity.FileChange{FileID: "file-b", Operation: "rename", OldName: "b.txt", NewName: "pwned.txt"},
			victim:       "file-b",
			wantName:     "b.txt",
			wantLocation: "live/b.txt",
		},
		{
			name:         "add an unknown file id",
			change:       entity.FileChange{FileID: "no-such-file", Operation: "add", FileName: "ghost.txt", Content: "pwned"},
			victim:       "file-a",
			wantName:     "a.txt",
			wantLocation: "live/a.txt",
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if _, err := svc.CreateCommit(ctx, "folder-a", "tenant-a", "attempt", []entity.FileChange{tc.change}); !errors.Is(err, permission.ErrPermissionDenied) {
				t.Fatalf("CreateCommit(%s) error = %v, want permission.ErrPermissionDenied", tc.change.FileID, err)
			}
			f.assertUntouched(t, tc.victim, tc.wantName, tc.wantLocation)
		})
	}
}

func TestCreateCommitAcceptsFilesInsideFolderTree(t *testing.T) {
	f := newCommitAuthFixture(t)
	svc := NewFileCommitService()
	ctx := commitAuthOwnerContext(t)

	commit, err := svc.CreateCommit(ctx, "folder-a", "tenant-a", "edit", []entity.FileChange{
		{FileID: "file-a", Operation: "modify", FileName: "a.txt", Content: "hello"},
		{FileID: "file-sub", Operation: "modify", FileName: "nested.txt", Content: "nested hello"},
	})
	if err != nil {
		t.Fatalf("CreateCommit: %v", err)
	}
	if commit.FileCount != 2 {
		t.Fatalf("expected 2 changed files, got %d", commit.FileCount)
	}
	for id, content := range map[string]string{"file-a": "hello", "file-sub": "nested hello"} {
		var row entity.File
		if err := f.db.Where("id = ?", id).First(&row).Error; err != nil {
			t.Fatalf("reload %s: %v", id, err)
		}
		if row.Size != int64(len(content)) {
			t.Fatalf("file %s size = %d, want %d", id, row.Size, len(content))
		}
		if row.Location == nil || *row.Location == "" {
			t.Fatalf("file %s location was not updated", id)
		}
	}
}

func TestCreateCommitRejectsInvalidRenameTarget(t *testing.T) {
	f := newCommitAuthFixture(t)
	svc := NewFileCommitService()

	for _, name := range []string{"", "   ", strings.Repeat("a", 256)} {
		t.Run(name, func(t *testing.T) {
			_, err := svc.CreateCommit(commitAuthOwnerContext(t), "folder-a", "tenant-a", "rename", []entity.FileChange{
				{FileID: "file-a", Operation: "rename", OldName: "a.txt", NewName: name},
			})
			if !errors.Is(err, ErrInvalidRenameTarget) {
				t.Fatalf("CreateCommit error = %v, want ErrInvalidRenameTarget", err)
			}
		})
	}

	var row entity.File
	if err := f.db.Where("id = ?", "file-a").First(&row).Error; err != nil {
		t.Fatalf("reload file-a: %v", err)
	}
	if row.Name != "a.txt" {
		t.Fatalf("file-a name = %q, want a.txt", row.Name)
	}
}

func TestCreateCommitRejectsMissingFolder(t *testing.T) {
	f := newCommitAuthFixture(t)
	svc := NewFileCommitService()

	if _, err := svc.CreateCommit(commitAuthOwnerContext(t), "no-such-folder", "tenant-a", "edit", []entity.FileChange{
		{FileID: "file-a", Operation: "modify", FileName: "a.txt", Content: "hello"},
	}); !errors.Is(err, gorm.ErrRecordNotFound) {
		t.Fatalf("CreateCommit error = %v, want the unknown folder to be reported as not found", err)
	}
	var commits int64
	if err := f.db.Model(&entity.FileCommit{}).Count(&commits).Error; err != nil {
		t.Fatalf("count commits: %v", err)
	}
	if commits != 0 {
		t.Fatalf("commit was persisted for an unknown folder: %d rows", commits)
	}
}
