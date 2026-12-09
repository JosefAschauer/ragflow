package document

import (
	"errors"
	"slices"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
)

// TestEnsureKBFolderWritesNoFolderRowUnderTheDatasetLock pins PLAN §1 DK
// (Astra A5, ruling Q2a): no existing folder row is updated inside the
// transaction that holds the knowledgebase row FOR UPDATE. The root
// normalisation (a requester's manual .knowledgebase root becomes the shared
// one) and the dataset folder's owner change are applied together in one
// transaction of their own, after the knowledgebase transaction committed.
func TestEnsureKBFolderWritesNoFolderRowUnderTheDatasetLock(t *testing.T) {
	for _, c := range []struct {
		name string
		// manualRoot: the .knowledgebase root is the requester's own folder;
		// legacyOwner: the dataset folder is the legacy tenant-owned row.
		manualRoot, legacyOwner bool
	}{
		{"root normalisation", true, false},
		{"dataset folder owner", false, true},
		{"both", true, true},
		{"no change", false, false},
	} {
		t.Run(c.name, func(t *testing.T) {
			db := setupServiceTestDB(t)
			pushServiceDB(t, db)
			insertTestKB(t, "kb-1", "tenant-1", 0, 0, 0)
			root := &entity.File{ID: "root", ParentID: "root", TenantID: "tenant-1", UserID: "tenant-1", CreatedBy: "tenant-1", Name: "/", Type: "folder"}
			kbRoot := &entity.File{ID: "kb-root", ParentID: "root", TenantID: "tenant-1", CreatedBy: "user-1", Name: knowledgebaseFolderName,
				Type: "folder", SourceType: string(entity.FileSourceKnowledgebase)}
			if c.manualRoot {
				kbRoot.UserID, kbRoot.SourceType = "user-1", ""
			}
			folder := &entity.File{ID: "ds-folder", ParentID: "kb-root", TenantID: "tenant-1", UserID: "user-1", CreatedBy: "user-1", Name: "test-kb",
				Type: "folder", SourceType: string(entity.FileSourceKnowledgebase)}
			if c.legacyOwner {
				folder.UserID = "tenant-1"
			}
			for _, row := range []*entity.File{root, kbRoot, folder} {
				if err := db.Create(row).Error; err != nil {
					t.Fatal(err)
				}
			}
			kb := &entity.Knowledgebase{ID: "kb-1", TenantID: "tenant-1", Name: "test-kb"}
			statements := recordTxStatements(t, db)
			got, err := testDocumentService(t).ensureKBFolder(documentTestContext(t.Context()), kb, "tenant-1")
			if err != nil || got.ID != "ds-folder" {
				t.Fatalf("ensureKBFolder = %+v, %v; want ds-folder", got, err)
			}
			recorded := statements()
			lock := slices.IndexFunc(recorded, func(s txStatement) bool { return s.what == "lock knowledgebase" })
			if lock < 0 {
				t.Fatalf("statements %v: the knowledgebase row was never locked", whats(recorded))
			}
			var folderUpdates []txStatement
			for _, s := range recorded {
				if s.what != "update file" {
					continue
				}
				if s.pool == recorded[lock].pool {
					t.Fatalf("statements %v: a folder row was updated inside the transaction holding the knowledgebase row", whats(recorded))
				}
				folderUpdates = append(folderUpdates, s)
			}
			want := 0
			if c.manualRoot {
				want++
			}
			if c.legacyOwner {
				want++
			}
			if len(folderUpdates) != want {
				t.Fatalf("statements %v: %d folder row updates, want %d", whats(recorded), len(folderUpdates), want)
			}
			for _, s := range folderUpdates[min(1, len(folderUpdates)):] {
				if s.pool != folderUpdates[0].pool {
					t.Fatalf("statements %v: the folder row changes ran in more than one transaction", whats(recorded))
				}
			}
			var stored []entity.File
			if err := db.Where("id IN ?", []string{"kb-root", "ds-folder"}).Order("id").Find(&stored).Error; err != nil || len(stored) != 2 {
				t.Fatalf("folders = %+v, %v", stored, err)
			}
			if stored[0].UserID != "user-1" || stored[1].UserID != "" || stored[1].SourceType != string(entity.FileSourceKnowledgebase) {
				t.Fatalf("dataset folder owner %q, root owner %q source %q; want user-1 and the shared knowledgebase root",
					stored[0].UserID, stored[1].UserID, stored[1].SourceType)
			}
		})
	}
}

// TestServiceAddFileFromKBMovesAMappedFileUnderTheFolderLock pins WP17 Must-keep 2,
// the service half, on the mapped branch of DocumentService.addFileFromKB
// (PLAN §1 DK): the dataset folder is locked with LockParentFolder and the
// mapped File row is moved under it on that same transaction; a gone folder
// refuses with ErrParentFolderGone and leaves the File row where it was.
func TestServiceAddFileFromKBMovesAMappedFileUnderTheFolderLock(t *testing.T) {
	for _, present := range []bool{true, false} {
		t.Run(map[bool]string{true: "folder present", false: "folder gone"}[present], func(t *testing.T) {
			db := setupServiceTestDB(t)
			pushServiceDB(t, db)
			if present {
				if err := db.Create(&entity.File{ID: "kb-folder", ParentID: "root", TenantID: "tenant-1", CreatedBy: "tenant-1",
					Name: "kb", Type: "folder", SourceType: string(entity.FileSourceKnowledgebase)}).Error; err != nil {
					t.Fatal(err)
				}
			}
			loc := "doc.pdf"
			if err := db.Create(&entity.File{ID: "file-1", ParentID: "elsewhere", TenantID: "tenant-1", UserID: "old-owner", CreatedBy: "tenant-1",
				Name: "doc.pdf", Type: "pdf", Location: &loc, SourceType: string(entity.FileSourceKnowledgebase)}).Error; err != nil {
				t.Fatal(err)
			}
			insertTestFile2Document(t, "f2d-1", "file-1", "doc-1")
			name := "doc.pdf"
			doc := &entity.Document{ID: "doc-1", KbID: "kb-1", Name: &name, Type: "pdf", CreatedBy: "tenant-1"}
			statements := recordTxStatements(t, db)
			err := testDocumentService(t).addFileFromKB(t.Context(), doc, "kb-folder", "tenant-1", "owner-1")
			recorded := statements()
			var file entity.File
			if readErr := db.Where("id = ?", "file-1").Take(&file).Error; readErr != nil {
				t.Fatal(readErr)
			}
			if !present {
				if !errors.Is(err, dao.ErrParentFolderGone) || file.ParentID != "elsewhere" || file.UserID != "old-owner" ||
					slices.Contains(whats(recorded), "update file") {
					t.Fatalf("err %v, file at %q owned by %q, statements %v; want ErrParentFolderGone and the row untouched",
						err, file.ParentID, file.UserID, whats(recorded))
				}
				return
			}
			if err != nil || file.ParentID != "kb-folder" || file.UserID != "owner-1" {
				t.Fatalf("err %v, file at %q owned by %q; want it moved under kb-folder, owned by owner-1", err, file.ParentID, file.UserID)
			}
			if want := []string{"lock file", "update file"}; !slices.Equal(whats(recorded), want) {
				t.Fatalf("statements %v, want %v", whats(recorded), want)
			}
			if recorded[1].pool != recorded[0].pool {
				t.Fatal("the mapped File row was moved outside the folder lock's transaction")
			}
		})
	}
}
