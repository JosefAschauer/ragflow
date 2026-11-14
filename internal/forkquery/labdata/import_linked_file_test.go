package labdata

import (
	"strings"
	"testing"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/permission"
	"ragflow/internal/service/document"
	"ragflow/internal/storage"
)

const (
	fixtureFileID = "fc083aea7c5211f1a9fdf76463b3a55a"
	fixtureKBRoot = "5c17e91c25c911f0ad880242ac140007"
	fixtureKBFold = "a6b56930b2a511f181271de208d4ec14"
	foreignFolder = "b0b0b0b0b2a511f181271de208d4ec14"
	fixtureDocLoc = "Fromm, Erich/Das Unbewusste (1197)/Das Unbewusste.epub"
)

// foreignFileExport is the export of a document linked to another dataset's
// file: the document's one mapping names a File older than the document,
// under the other dataset's folder, and the document's own dataset folder is
// not exported.
func foreignFileExport(t *testing.T) exportFixture {
	t.Helper()
	return buildExportTables(t, nil, nil, func(tables map[string][]Row) {
		var files []Row
		for _, r := range tables["file"] {
			switch r.Val("id") {
			case fixtureKBFold:
				r["id"], r["name"] = strPtr(foreignFolder), strPtr("Other dataset")
			case fixtureFileID:
				r["parent_id"], r["create_time"] = strPtr(foreignFolder), strPtr("1")
			}
			files = append(files, r)
		}
		tables["file"] = files
	})
}

// fileRowOf returns the File row the document maps to (one mapping).
func fileRowOf(t *testing.T, lab *labFixture, docID string) entity.File {
	t.Helper()
	var mappings []entity.File2Document
	if err := lab.db.Where("document_id = ?", docID).Find(&mappings).Error; err != nil || len(mappings) != 1 {
		t.Fatalf("mappings of %s = %d, %v; want one", docID, len(mappings), err)
	}
	var file entity.File
	if err := lab.db.Where("id = ?", *mappings[0].FileID).Take(&file).Error; err != nil {
		t.Fatal(err)
	}
	return file
}

func fileCount(t *testing.T, lab *labFixture, id string) int64 {
	t.Helper()
	var count int64
	if err := lab.db.Model(&entity.File{}).Where("id = ?", id).Count(&count).Error; err != nil {
		t.Fatal(err)
	}
	return count
}

// An exported document whose File it owns keeps that File, its folder chain
// and its mapping.
func TestImportKeepsTheDocumentsOwnFile(t *testing.T) {
	lab := newLabFixture(t)
	if err := lab.run(t, ModeImport); err != nil {
		t.Fatal(err)
	}
	if file := fileRowOf(t, lab, fixtureDoc); file.ID != fixtureFileID || file.ParentID != fixtureKBFold {
		t.Fatalf("document File = %+v, want the exported one", file)
	}
}

// R7: a document linked to another dataset's File gets its own File row in
// its dataset's folder (planned when the export lacks it), with a current
// create time; the foreign File and the folder only it needed are not
// written. Rollback removes the planned rows too.
func TestImportGivesALinkedDocumentItsOwnFile(t *testing.T) {
	lab := newLabFixture(t)
	lab.export = foreignFileExport(t)
	start := time.Now().UnixMilli()
	if err := lab.run(t, ModeImport); err != nil {
		t.Fatal(err)
	}
	file := fileRowOf(t, lab, fixtureDoc)
	if file.ID == fixtureFileID || file.SourceType != string(entity.FileSourceKnowledgebase) || deref(file.Location) != fixtureDocLoc ||
		file.CreateTime == nil || *file.CreateTime < start {
		t.Fatalf("document File = %+v, want its own row created now", file)
	}
	var folder entity.File
	if err := lab.db.Where("id = ?", file.ParentID).Take(&folder).Error; err != nil || folder.Name != "Psychology" || folder.ParentID != fixtureKBRoot {
		t.Fatalf("own File parent = %+v, %v; want the dataset folder under .knowledgebase", folder, err)
	}
	for _, id := range []string{fixtureFileID, foreignFolder} {
		if fileCount(t, lab, id) != 0 {
			t.Fatalf("file row %s was written", id)
		}
	}
	if err := lab.run(t, ModeRollback); err != nil {
		t.Fatal(err)
	}
	var left int64
	if err := lab.db.Model(&entity.File{}).Count(&left).Error; err != nil || left != 0 {
		t.Fatalf("file rows after rollback = %d, %v", left, err)
	}
}

// P30: the linked-file copy accepts the imported pair as its source: the
// document is copied into another dataset with its object.
func TestImportedLinkedDocumentIsACopySource(t *testing.T) {
	lab := newLabFixture(t)
	lab.export = foreignFileExport(t)
	if err := lab.run(t, ModeImport); err != nil {
		t.Fatal(err)
	}
	db := lab.db
	if err := db.AutoMigrate(&entity.UserCanvas{}, &entity.UserCanvasVersion{}, &entity.TenantLangfuse{}); err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	store := storage.NewMemoryStorage()
	factory := storage.GetStorageFactory()
	previousStore := factory.GetStorage()
	factory.SetStorage(store)
	t.Cleanup(func() { factory.SetStorage(previousStore) })
	if err := store.Put(t.Context(), fixtureKB, fixtureDocLoc, []byte("epub-bytes")); err != nil {
		t.Fatal(err)
	}
	status := "1"
	target := &entity.Knowledgebase{ID: "kb-target", TenantID: fixtureTenant, Name: "Target", EmbdID: "embd", CreatedBy: fixtureTenant,
		Permission: string(entity.TenantPermissionMe), ParserID: "naive", ParserConfig: entity.JSONMap{}, Status: &status}
	if err := db.Create(target).Error; err != nil {
		t.Fatal(err)
	}
	ctx := permission.WithIdentity(t.Context(), fixtureTenant, fixtureTenant)
	source := fileRowOf(t, lab, fixtureDoc)
	if err := document.NewFile2DocumentService().LinkToDatasets(ctx, &document.LinkToDatasetsRequest{
		FileIDs: []string{source.ID}, KbIDs: []string{target.ID}}, "add"); err != nil {
		t.Fatal(err)
	}
	deadline := time.Now().Add(10 * time.Second)
	for {
		var docs []entity.Document
		if err := db.Where("kb_id = ?", target.ID).Find(&docs).Error; err != nil {
			t.Fatal(err)
		}
		if len(docs) == 1 {
			data, err := store.Get(t.Context(), target.ID, deref(docs[0].Location))
			if err != nil || string(data) != "epub-bytes" {
				t.Fatalf("copy reads %q, %v", data, err)
			}
			if copied := fileRowOf(t, lab, docs[0].ID); copied.ID == source.ID {
				t.Fatal("the copy maps to the source File")
			}
			return
		}
		if time.Now().After(deadline) {
			t.Fatalf("no copy in the target dataset: %d documents", len(docs))
		}
		time.Sleep(20 * time.Millisecond)
	}
}

// The export refuses two selected documents sharing one File, naming it.
func TestExportRefusesASharedFileByName(t *testing.T) {
	second := fixtureDocumentRow()
	second["id"], second["location"] = strPtr("591a391cb32c11f181271de208d4ec99"), strPtr("second.epub")
	shared := fixtureFile2DocumentRow()
	shared["id"], shared["document_id"] = strPtr("f2d0000000000000000000000000000b"), second["id"]
	prod, _ := prodSQLite(t, map[string][]Row{"knowledgebase": {fixtureKnowledgebaseRow()}, "document": {fixtureDocumentRow(), second},
		"file2document": {fixtureFile2DocumentRow(), shared}, "file": fixtureFileRows()})
	e := newExporter(ExportConfig{Dir: fastTempDir(t), TenantID: fixtureTenant, DatasetNames: []string{"Psychology"}})
	e.mysql = prod
	if err := e.selectScope(t.Context()); err != nil {
		t.Fatal(err)
	}
	if got := e.manifest.Selection.AllDocIDs(); len(got) != 2 {
		t.Fatalf("selection %v, want both documents", got)
	}
	err := e.exportTables(t.Context())
	if err == nil || !strings.Contains(err.Error(), "share file "+fixtureFileID) {
		t.Fatalf("export of a shared File: %v", err)
	}
}

// The export refuses two selected documents of one dataset naming one key,
// naming both.
func TestExportRefusesTwoDocumentsOfOneKey(t *testing.T) {
	second := fixtureDocumentRow()
	second["id"] = strPtr("591a391cb32c11f181271de208d4ec99")
	prod, _ := prodSQLite(t, map[string][]Row{"knowledgebase": {fixtureKnowledgebaseRow()}, "document": {fixtureDocumentRow(), second}})
	e := newExporter(ExportConfig{Dir: fastTempDir(t), TenantID: fixtureTenant, DatasetNames: []string{"Psychology"}})
	e.mysql = prod
	if err := e.selectScope(t.Context()); err != nil {
		t.Fatal(err)
	}
	err := e.exportTables(t.Context())
	if err == nil || !strings.Contains(err.Error(), fixtureDoc) || !strings.Contains(err.Error(), "591a391cb32c11f181271de208d4ec99") ||
		!strings.Contains(err.Error(), "name the same key") {
		t.Fatalf("export of two documents of one key: %v", err)
	}
}
