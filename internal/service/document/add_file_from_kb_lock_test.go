package document

import (
	"errors"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
)

// TestAddFileFromKBRequiresTheDatasetFolder pins the document service's
// knowledgebase File writer under the parent lock (RC-153 unit 3 U8, design
// review r2 F5): a missing dataset folder refuses the insert and writes
// neither the File nor the mapping; with the folder present both are written
// (control). Every caller rolls the document back on this error.
func TestAddFileFromKBRequiresTheDatasetFolder(t *testing.T) {
	for _, present := range []bool{false, true} {
		t.Run(map[bool]string{false: "folder gone", true: "folder present"}[present], func(t *testing.T) {
			db := setupServiceTestDB(t)
			pushServiceDB(t, db)
			if present {
				if err := db.Create(&entity.File{ID: "kb-folder", ParentID: "root", TenantID: "tenant-1", CreatedBy: "tenant-1",
					Name: "kb", Type: "folder", SourceType: string(entity.FileSourceKnowledgebase)}).Error; err != nil {
					t.Fatal(err)
				}
			}
			name := "doc.pdf"
			doc := &entity.Document{ID: "doc-1", KbID: "kb-1", Name: &name, Type: "pdf"}
			err := testDocumentService(t).addFileFromKB(t.Context(), doc, "kb-folder", "tenant-1", "tenant-1")
			var files, mappings int64
			dao.DB.Model(&entity.File{}).Where("parent_id = ?", "kb-folder").Count(&files)
			dao.DB.Model(&entity.File2Document{}).Where("document_id = ?", "doc-1").Count(&mappings)
			if present {
				if err != nil || files != 1 || mappings != 1 {
					t.Fatalf("err %v, files %d, mappings %d; want one of each", err, files, mappings)
				}
				return
			}
			if !errors.Is(err, dao.ErrParentFolderGone) || files != 0 || mappings != 0 {
				t.Fatalf("err %v, files %d, mappings %d; want ErrParentFolderGone and nothing written", err, files, mappings)
			}
		})
	}
}
