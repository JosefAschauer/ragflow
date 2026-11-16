package service

import (
	"errors"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/permission"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// TestCreateSpaceRequiresTheSkillsFolder pins the space-folder insert under
// the parent lock (RC-153 unit 3 U8, design review r2 F5 item 1): with the
// cached skills folder deleted, CreateSpace writes no folder and no space,
// answers parent-gone and drops the cached id so the next request resolves
// the folder again.
func TestCreateSpaceRequiresTheSkillsFolder(t *testing.T) {
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{TranslateError: true})
	if err != nil {
		t.Fatal(err)
	}
	if sqlDB, err := db.DB(); err == nil {
		sqlDB.SetMaxOpenConns(1)
	}
	if err := db.AutoMigrate(&entity.File{}, &entity.SkillSpace{}, &entity.UserTenant{}, &entity.Tenant{}); err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	createServiceTestMembershipWith(t, db, "user-1", "tenant-1", "owner", "1")

	svc := NewSkillSpaceService(nil)
	svc.skillsFolderCache["tenant-1"] = "deleted-skills-folder"
	ctx := permission.WithIdentity(t.Context(), "user-1", "tenant-1")
	_, _, err = svc.CreateSpace(ctx, &CreateSpaceRequest{Name: "space", EmbdID: "embd"})
	if !errors.Is(err, dao.ErrParentFolderGone) {
		t.Fatalf("CreateSpace err %v, want ErrParentFolderGone", err)
	}
	var folders, spaces int64
	db.Model(&entity.File{}).Where("parent_id = ?", "deleted-skills-folder").Count(&folders)
	db.Model(&entity.SkillSpace{}).Count(&spaces)
	if folders != 0 || spaces != 0 {
		t.Fatalf("folders %d, spaces %d; want none", folders, spaces)
	}
	if _, cached := svc.skillsFolderCache["tenant-1"]; cached {
		t.Fatal("the deleted skills folder stays cached")
	}
}
