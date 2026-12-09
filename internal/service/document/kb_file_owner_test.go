package document

import (
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
)

// documentFileOwner reads the user_id of the File row mapped to docID.
func documentFileOwner(t *testing.T, docID string) string {
	t.Helper()
	var file entity.File
	if err := dao.DB.Table("file").Select("file.*").Joins("JOIN file2document ON file2document.file_id = file.id").
		Where("file2document.document_id = ?", docID).Take(&file).Error; err != nil {
		t.Fatalf("File row of %s: %v", docID, err)
	}
	return file.UserID
}

// C12: the File row a dataset document owns carries the dataset folder's
// owner on both writers of kbFileRows: addFileFromKB's insert and
// copyDocumentToDataset's transaction.
func TestDatasetDocumentFileCarriesTheFolderOwner(t *testing.T) {
	t.Run("addFileFromKB", func(t *testing.T) {
		db := setupServiceTestDB(t)
		pushServiceDB(t, db)
		if err := db.Create(&entity.File{ID: "kb-folder", ParentID: "root", UserID: "owner-1", TenantID: "tenant-1", CreatedBy: "tenant-1",
			Name: "kb", Type: "folder", SourceType: string(entity.FileSourceKnowledgebase)}).Error; err != nil {
			t.Fatal(err)
		}
		name := "doc.pdf"
		doc := &entity.Document{ID: "doc-1", KbID: "kb-1", Name: &name, Type: "pdf", CreatedBy: "tenant-1"}
		if err := testDocumentService(t).addFileFromKB(t.Context(), doc, "kb-folder", "tenant-1", "owner-1"); err != nil {
			t.Fatal(err)
		}
		if owner := documentFileOwner(t, "doc-1"); owner != "owner-1" {
			t.Fatalf("File.UserID = %q, want the folder owner owner-1", owner)
		}
	})
	t.Run("copyDocumentToDataset", func(t *testing.T) {
		f := newLinkFixture(t, "kb-a", "kb-b")
		f.source()
		if err := f.db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-b").Update("user_id", "owner-b").Error; err != nil {
			t.Fatal(err)
		}
		source, err := dao.NewDocumentDAO().GetByID(f.ctx, f.db, "src-doc")
		if err != nil {
			t.Fatal(err)
		}
		kb, err := dao.NewKnowledgebaseDAO().GetByID(f.ctx, f.db, "kb-b")
		if err != nil {
			t.Fatal(err)
		}
		name := "a.pdf"
		doc := &entity.Document{ID: "copy-doc", KbID: "kb-b", Name: &name, Type: "pdf", Suffix: "pdf",
			ParserID: "naive", ParserConfig: entity.JSONMap{}, CreatedBy: "tenant-1"}
		if state, err := f.svc.documentSvc.copyDocumentToDataset(f.ctx, source, doc, kb, "tenant-1", nil); err != nil {
			t.Fatalf("copy = %s, %v", state, err)
		}
		if owner := documentFileOwner(t, "copy-doc"); owner != "owner-b" {
			t.Fatalf("File.UserID = %q, want the dataset folder's owner owner-b", owner)
		}
	})
}
