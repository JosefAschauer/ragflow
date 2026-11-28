//go:build integration

package dataset

import (
	"bytes"
	"mime/multipart"
	"net/http/httptest"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/forksettings/validate"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/service/document"
	"ragflow/internal/storage"
)

// TestForkRenameUploadDeleteLeavesNoDatasetFolderOnMySQL pins RC-126 on
// MySQL through the services a fork-profile dataset's routes call: a fork
// create, an upload, the fork update's rename, a second upload and the
// dataset delete. The dataset has one folder under .knowledgebase the whole
// time, carrying the dataset's current name, and the delete leaves none: no
// File row of the tenant survives outside the root and .knowledgebase. A
// case-only rename is its own cell because MySQL's collation finds the folder
// by either spelling, so only the stored name tells whether it was renamed.
// The fork route's request model runs in a fake validator (the real one is
// the sidecar's worker); the run lease, the visual-graph keys and the
// store purge are faked. It runs on the MySQL server of
// FORKQUERY_TEST_MYSQL_DSN (mysqltest.Open), never the lab's database.
func TestForkRenameUploadDeleteLeavesNoDatasetFolderOnMySQL(t *testing.T) {
	for _, test := range []struct{ name, newName string }{
		{name: "I1 rename", newName: "Renamed"},
		{name: "I2 case only", newName: "ORIGINAL"},
	} {
		t.Run(test.name, func(t *testing.T) {
			db := mysqltest.Open(t, "fork_rename_folder_it", "")
			if err := db.AutoMigrate(serviceTestModels()...); err != nil {
				t.Fatal(err)
			}
			pushServiceDB(t, db)
			insertCreateDatasetTenant(t, "tenant-1")
			factory := storage.GetStorageFactory()
			previous := factory.GetStorage()
			factory.SetStorage(storage.NewMemoryStorage())
			t.Cleanup(func() { factory.SetStorage(previous) })
			// The delete of a fork dataset takes the run lease and the
			// visual-graph keys (Kvrocks) and purges the dataset's stores: all
			// outside MySQL.
			previousLocks, previousPurgers := forkrun.RunLocks, forkrun.Purgers
			forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return freeRunLock{}, nil }
			forkrun.Purgers = func() (forkrun.Purger, error) { return noopForkPurger{}, nil }
			t.Cleanup(func() { forkrun.RunLocks, forkrun.Purgers = previousLocks, previousPurgers })
			useDatasetVGKeys(t, db, true)
			svc := testDatasetCreateService(t)
			svc.docEngine = qdrantTypedDocEngine{}
			forkmodetest.On(t)
			ctx := withDatasetTestContext(t.Context(), "tenant-1", "tenant-1")
			documents := document.NewDocumentService()

			useForkValidator(t, &fakeValidator{answers: []*validate.Answer{
				createAnswer(t, `{"name":"Original"}`, `{}`),
				updateAnswer(`{"name":"`+test.newName+`"}`, `{}`),
			}})
			created, err := svc.CreateForkDataset(ctx, "tenant-1", nil, []byte(`{"name":"Original"}`))
			if err != nil {
				t.Fatalf("fork create = %v", err)
			}
			id := created["id"].(string)
			if fork, err := svc.ForkDataset(ctx, id); err != nil || !fork {
				t.Fatalf("ForkDataset = %v, %v; want a fork-profile dataset", fork, err)
			}
			upload := func(name string) string {
				t.Helper()
				kb, err := dao.NewKnowledgebaseDAO().GetByID(ctx, db, id)
				if err != nil {
					t.Fatal(err)
				}
				var body bytes.Buffer
				writer := multipart.NewWriter(&body)
				part, err := writer.CreateFormFile("file", name)
				if err != nil {
					t.Fatal(err)
				}
				if _, err = part.Write([]byte("content for " + name)); err != nil {
					t.Fatal(err)
				}
				if err = writer.Close(); err != nil {
					t.Fatal(err)
				}
				req := httptest.NewRequest("POST", "/", &body)
				req.Header.Set("Content-Type", writer.FormDataContentType())
				if err = req.ParseMultipartForm(1 << 20); err != nil {
					t.Fatal(err)
				}
				t.Cleanup(func() { _ = req.MultipartForm.RemoveAll() })
				results, errs := documents.UploadLocalDocuments(ctx, kb, req.MultipartForm.File["file"], "", nil)
				if len(errs) != 0 || len(results) != 1 {
					t.Fatalf("upload %s: results=%v errors=%v", name, results, errs)
				}
				var file entity.File
				if err = db.Table("file").Select("file.*").Joins("JOIN file2document ON file2document.file_id = file.id").
					Where("file2document.document_id = ?", results[0]["id"]).Take(&file).Error; err != nil {
					t.Fatal(err)
				}
				return file.ParentID
			}
			// datasetFolders are the entries of the tenant's .knowledgebase,
			// whatever their names.
			datasetFolders := func() []entity.File {
				t.Helper()
				var kbRoot entity.File
				if err := db.Where("tenant_id = ? AND name = ? AND parent_id <> id", "tenant-1", dao.DatasetFolderName).Take(&kbRoot).Error; err != nil {
					t.Fatalf(".knowledgebase: %v", err)
				}
				var folders []entity.File
				if err := db.Where("tenant_id = ? AND parent_id = ?", "tenant-1", kbRoot.ID).Find(&folders).Error; err != nil {
					t.Fatal(err)
				}
				return folders
			}

			// Each step is checked without stopping: the end state after the
			// delete is the pin of the orphan.
			oldFolder := upload("old.txt")
			if _, err := svc.UpdateForkDataset(ctx, id, "tenant-1", nil, []byte(`{}`)); err != nil {
				t.Fatalf("fork rename = %v", err)
			}
			if kb, err := dao.NewKnowledgebaseDAO().GetByID(ctx, db, id); err != nil {
				t.Fatalf("after the rename the dataset lookup failed: %v", err)
			} else if kb.Name != test.newName {
				t.Errorf("after the rename the dataset is named %q, want %q", kb.Name, test.newName)
			}
			if folders := datasetFolders(); len(folders) != 1 || folders[0].ID != oldFolder || folders[0].Name != test.newName {
				t.Errorf("after the rename .knowledgebase holds %+v, want the one folder %s named %q", folders, oldFolder, test.newName)
			}
			if newFolder := upload("new.txt"); newFolder != oldFolder {
				t.Errorf("the upload after the rename went to folder %s, want the dataset's folder %s", newFolder, oldFolder)
			}
			if folders := datasetFolders(); len(folders) != 1 {
				t.Errorf("after the second upload .knowledgebase holds %d entries, want 1: %+v", len(folders), folders)
			}
			if _, code, err := svc.DeleteDatasets(ctx, []string{id}, false); err != nil || code != common.CodeSuccess {
				t.Fatalf("delete = %d, %v", code, err)
			}
			if folders := datasetFolders(); len(folders) != 0 {
				t.Fatalf("after the delete .knowledgebase still holds %+v", folders)
			}
			var left int64
			if err := db.Model(&entity.File{}).Where("tenant_id = ? AND parent_id <> id AND name <> ?", "tenant-1", dao.DatasetFolderName).
				Count(&left).Error; err != nil || left != 0 {
				t.Fatalf("File rows left besides the root and .knowledgebase = %d, %v", left, err)
			}
		})
	}
}
