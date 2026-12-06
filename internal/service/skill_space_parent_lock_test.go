package service

import (
	"context"
	"errors"
	"fmt"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/permission"
	"ragflow/internal/service/file"
	"ragflow/internal/storage"

	"github.com/glebarez/sqlite"
	mysqldriver "github.com/go-sql-driver/mysql"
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
	_, _, err = svc.CreateSpace(ctx, &CreateSpaceRequest{Name: "space", EmbdID: "embd"}, nil)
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

// TestCreateSpacePurgeGoesThroughTheFolderDelete pins the same-name purge of
// CreateSpace (RC-153 unit 3 U5, design review r2 F5 item 2): a leftover
// space folder is deleted through DeleteFiles, as its creator, so its File
// rows go and the objects they named are released; the new space folder is
// created. The second cell's caller is a member without Delete on the
// leftover folder: the purge still runs, as the folder's creator.
func TestCreateSpacePurgeGoesThroughTheFolderDelete(t *testing.T) {
	for _, caller := range []string{"user-1", "user-2"} {
		t.Run("caller "+caller, func(t *testing.T) {
			testCreateSpacePurge(t, caller)
		})
	}
}

func testCreateSpacePurge(t *testing.T, caller string) {
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{TranslateError: true})
	if err != nil {
		t.Fatal(err)
	}
	if sqlDB, err := db.DB(); err == nil {
		sqlDB.SetMaxOpenConns(1)
	}
	if err := db.AutoMigrate(&entity.File{}, &entity.SkillSpace{}, &entity.UserTenant{}, &entity.Tenant{},
		&entity.File2Document{}, &entity.Document{}, &entity.Knowledgebase{}, &entity.FileCommit{}, &entity.FileCommitItem{}); err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	createServiceTestMembershipWith(t, db, "user-1", "tenant-1", "owner", "1")
	createServiceTestMembershipWith(t, db, "user-2", "tenant-1", "normal", "1")
	store := storage.NewMemoryStorage()
	factory := storage.GetStorageFactory()
	previousStore := factory.GetStorage()
	factory.SetStorage(store)
	t.Cleanup(func() { factory.SetStorage(previousStore) })

	svc := NewSkillSpaceService(nil)
	ownerCtx := permission.WithIdentity(t.Context(), "user-1", "tenant-1")
	skillsID, err := svc.getSkillsFolderID(ownerCtx, "tenant-1")
	if err != nil {
		t.Fatal(err)
	}
	location := "skill.md"
	for _, row := range []entity.File{
		{ID: "stale-space", ParentID: skillsID, TenantID: "tenant-1", CreatedBy: "user-1", Name: "space", Type: "folder", SourceType: "skill_space"},
		{ID: "stale-file", ParentID: "stale-space", TenantID: "tenant-1", CreatedBy: "user-1", Name: "skill.md", Type: "md", Location: &location},
	} {
		if err := db.Create(&row).Error; err != nil {
			t.Fatal(err)
		}
	}
	if err := store.Put(ownerCtx, "stale-space", location, []byte("stale")); err != nil {
		t.Fatal(err)
	}
	ctx := permission.WithIdentity(t.Context(), caller, "tenant-1")
	if caller != "user-1" {
		if err := permission.NewDatabaseChecker(db).CheckResource(ctx, permission.ResourceRef{Kind: permission.ResourceKindFolder, ID: "stale-space"},
			permission.OperationDelete); !errors.Is(err, permission.ErrPermissionDenied) {
			t.Fatalf("precondition: %s holds Delete on the leftover folder (%v); the cell would not tell the identities apart", caller, err)
		}
	}
	if _, _, err := svc.CreateSpace(ctx, &CreateSpaceRequest{Name: "space", EmbdID: "embd"}, nil); err != nil {
		t.Fatal(err)
	}
	var stale int64
	db.Model(&entity.File{}).Where("id IN ?", []string{"stale-space", "stale-file"}).Count(&stale)
	if stale != 0 {
		t.Fatalf("%d stale rows stay", stale)
	}
	if objectPresent(t, store, "stale-space", location) {
		t.Fatal("the stale File's object stays")
	}
	var spaces int64
	db.Model(&entity.File{}).Where("parent_id = ? AND name = ?", skillsID, "space").Count(&spaces)
	if spaces != 1 {
		t.Fatalf("space folders named space: %d, want the new one", spaces)
	}
}

// createSpaceConflictFixture seeds tenant-1 (user-1 owner) with its skills
// folder and a leftover space folder "space" of user-1 holding a File, on a
// fresh SQLite database with memory storage.
func createSpaceConflictFixture(t *testing.T) (*gorm.DB, *SkillSpaceService, context.Context, string) {
	t.Helper()
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{TranslateError: true})
	if err != nil {
		t.Fatal(err)
	}
	if sqlDB, err := db.DB(); err == nil {
		sqlDB.SetMaxOpenConns(1)
	}
	if err := db.AutoMigrate(&entity.File{}, &entity.SkillSpace{}, &entity.UserTenant{}, &entity.Tenant{},
		&entity.File2Document{}, &entity.Document{}, &entity.Knowledgebase{}, &entity.FileCommit{}, &entity.FileCommitItem{}); err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	createServiceTestMembershipWith(t, db, "user-1", "tenant-1", "owner", "1")
	factory := storage.GetStorageFactory()
	previousStore := factory.GetStorage()
	factory.SetStorage(storage.NewMemoryStorage())
	t.Cleanup(func() { factory.SetStorage(previousStore) })
	svc := NewSkillSpaceService(nil)
	ctx := permission.WithIdentity(t.Context(), "user-1", "tenant-1")
	skillsID, err := svc.getSkillsFolderID(ctx, "tenant-1")
	if err != nil {
		t.Fatal(err)
	}
	location := "skill.md"
	for _, row := range []entity.File{
		{ID: "stale-space", ParentID: skillsID, TenantID: "tenant-1", CreatedBy: "user-1", Name: "space", Type: "folder", SourceType: "skill_space"},
		{ID: "stale-file", ParentID: "stale-space", TenantID: "tenant-1", CreatedBy: "user-1", Name: "skill.md", Type: "md", Location: &location},
	} {
		if err := db.Create(&row).Error; err != nil {
			t.Fatal(err)
		}
	}
	return db, svc, ctx, skillsID
}

func failOn(t *testing.T, db *gorm.DB, kind, table string, number uint16) {
	t.Helper()
	fail := func(tx *gorm.DB) {
		if tx.Statement.Table == table {
			_ = tx.AddError(&mysqldriver.MySQLError{Number: number, Message: "injected"})
		}
	}
	var err error
	switch kind {
	case "delete":
		err = db.Callback().Delete().Before("gorm:delete").Register("test:fail-"+table, fail)
	case "create":
		err = db.Callback().Create().Before("gorm:create").Register("test:fail-"+table, fail)
	}
	if err != nil {
		t.Fatal(err)
	}
}

// TestCreateSpaceRefusesWhenItsPurgeFails pins code review r1 F2: a purge of
// the leftover same-name folder that fails (here a deadlock) refuses the
// create with CodeConflict; no second space folder is created.
func TestCreateSpaceRefusesWhenItsPurgeFails(t *testing.T) {
	db, svc, ctx, skillsID := createSpaceConflictFixture(t)
	failOn(t, db, "delete", "file", 1213)
	_, code, err := svc.CreateSpace(ctx, &CreateSpaceRequest{Name: "space", EmbdID: "embd"}, nil)
	if err == nil || code != common.CodeConflict || !dao.IsLockConflict(err) {
		t.Fatalf("CreateSpace = %d, %v; want CodeConflict with the purge's lock conflict", code, err)
	}
	var folders, spaces int64
	db.Model(&entity.File{}).Where("parent_id = ? AND name = ?", skillsID, "space").Count(&folders)
	db.Model(&entity.SkillSpace{}).Count(&spaces)
	if folders != 1 || spaces != 0 {
		t.Fatalf("space folders %d, spaces %d; want only the leftover folder and no space", folders, spaces)
	}
}

// TestCreateSpaceAnswersConflictOnItsInsert pins code review r1 F2: a lock
// wait timeout on the space insert answers CodeConflict.
func TestCreateSpaceAnswersConflictOnItsInsert(t *testing.T) {
	db, svc, ctx, _ := createSpaceConflictFixture(t)
	failOn(t, db, "create", "skill_spaces", 1205)
	if _, code, err := svc.CreateSpace(ctx, &CreateSpaceRequest{Name: "space", EmbdID: "embd"}, nil); err == nil || code != common.CodeConflict {
		t.Fatalf("CreateSpace = %d, %v; want CodeConflict", code, err)
	}
}

// TestSpaceWriteErrorCode pins the mapping: a lock conflict and a folder that
// got a new entry during its delete are conflicts; anything else is an
// operating error.
func TestSpaceWriteErrorCode(t *testing.T) {
	cases := map[string]struct {
		err  error
		want common.ErrorCode
	}{
		"deadlock":         {fmt.Errorf("x: %w", &mysqldriver.MySQLError{Number: 1213}), common.CodeConflict},
		"lock wait":        {fmt.Errorf("x: %w", &mysqldriver.MySQLError{Number: 1205}), common.CodeConflict},
		"folder not empty": {fmt.Errorf("failed to delete folder: %w", file.ErrFolderNotEmpty), common.CodeConflict},
		"file got a link":  {fmt.Errorf("failed to delete file: %w", file.ErrFileLinked), common.CodeConflict},
		"other":            {errors.New("boom"), common.CodeOperatingError},
	}
	for name, tc := range cases {
		if got := spaceWriteErrorCode(tc.err); got != tc.want {
			t.Errorf("%s: %d, want %d", name, got, tc.want)
		}
	}
}

// objectPresent probes (bucket, key) with ObjectExists and fails the test on a
// probe error, so an assertion never reads a storage fault as "absent".
func objectPresent(t *testing.T, s storage.Storage, bucket, key string) bool {
	t.Helper()
	exists, err := s.ObjectExists(t.Context(), bucket, key)
	if err != nil {
		t.Fatalf("ObjectExists(%s/%s): %v", bucket, key, err)
	}
	return exists
}
