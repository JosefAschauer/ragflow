package dataset

import (
	"errors"
	"fmt"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/storage"

	mysqldriver "github.com/go-sql-driver/mysql"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// Pins of RC-172 (docs/develop/audits/rc158_171_172_tx_20261127/design.md U3):
// the dataset delete locks its folder rows first, then refuses a document its
// cleanup did not see, and keeps the cause of a row-transaction error.

func lateDocumentFixture(t *testing.T, withDocument bool) (*gorm.DB, *entity.Knowledgebase) {
	t.Helper()
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, "kb-1", "tenant-1", "Dataset")
	folder := entity.File{ID: "kb-folder", ParentID: "kb-root", TenantID: "tenant-1", CreatedBy: "tenant-1",
		Name: "Dataset", Type: "folder", SourceType: string(entity.FileSourceKnowledgebase)}
	if err := db.Create(&folder).Error; err != nil {
		t.Fatal(err)
	}
	if withDocument {
		if err := db.Exec("INSERT INTO document (id, kb_id, name, parser_id, parser_config, type, created_by, suffix) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
			"doc-1", "kb-1", "Document", "general", "{}", "pdf", "tenant-1", "pdf").Error; err != nil {
			t.Fatal(err)
		}
		file := entity.File{ID: "kb-file", ParentID: "kb-folder", TenantID: "tenant-1", CreatedBy: "tenant-1",
			Name: "Document", Type: "pdf", SourceType: string(entity.FileSourceKnowledgebase)}
		if err := db.Create(&file).Error; err != nil {
			t.Fatal(err)
		}
		fileID, docID := "kb-file", "doc-1"
		if err := db.Create(&entity.File2Document{ID: "map-1", FileID: &fileID, DocumentID: &docID}).Error; err != nil {
			t.Fatal(err)
		}
	}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(storage.NewMemoryStorage())
	t.Cleanup(func() { factory.SetStorage(previous) })
	kb, err := dao.NewKnowledgebaseDAO().GetByID(t.Context(), db, "kb-1")
	if err != nil {
		t.Fatal(err)
	}
	return db, kb
}

func insertLateDocument(t *testing.T, db *gorm.DB) {
	t.Helper()
	datasetDeleteRowsSeam = func(kbID string) {
		if err := db.Exec("INSERT INTO document (id, kb_id, name, parser_id, parser_config, type, created_by, suffix) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
			"doc-late", kbID, "Late", "general", "{}", "pdf", "tenant-1", "pdf").Error; err != nil {
			t.Fatal(err)
		}
	}
	t.Cleanup(func() { datasetDeleteRowsSeam = nil })
}

func tableRows(t *testing.T, db *gorm.DB, table, where string, args ...interface{}) int64 {
	t.Helper()
	var n int64
	if err := db.Table(table).Where(where, args...).Count(&n).Error; err != nil {
		t.Fatal(err)
	}
	return n
}

// T1: a document inserted after the snapshot refuses the delete; every row
// stays.
func TestDeleteDatasetRefusesALateDocument(t *testing.T) {
	for _, withDocument := range []bool{true, false} {
		t.Run(fmt.Sprintf("populated=%v", withDocument), func(t *testing.T) {
			db, kb := lateDocumentFixture(t, withDocument)
			insertLateDocument(t, db)
			_, err := testDatasetUpdateService(t).deleteDataset(t.Context(), kb)
			if !errors.Is(err, ErrDatasetChanged) {
				t.Fatalf("delete err %v, want ErrDatasetChanged", err)
			}
			if deleteDatasetErrorCode(err) != common.CodeConflict {
				t.Fatalf("code %d, want CodeConflict", deleteDatasetErrorCode(err))
			}
			if tableRows(t, db, "knowledgebase", "id = ?", "kb-1") != 1 || tableRows(t, db, "document", "id = ?", "doc-late") != 1 ||
				tableRows(t, db, "file", "id = ?", "kb-folder") != 1 {
				t.Fatal("the refused delete removed rows")
			}
			if withDocument && (tableRows(t, db, "document", "id = ?", "doc-1") != 1 || tableRows(t, db, "file2document", "id = ?", "map-1") != 1) {
				t.Fatal("the refused delete removed the snapshot document or its mapping")
			}
		})
	}
}

// T2 (control): without a late document the delete removes the folder, the
// File row, the mapping, the document and the knowledgebase.
func TestDeleteDatasetWithoutALateDocumentDeletesEverything(t *testing.T) {
	db, kb := lateDocumentFixture(t, true)
	if _, err := testDatasetUpdateService(t).deleteDataset(t.Context(), kb); err != nil {
		t.Fatal(err)
	}
	for _, c := range []struct{ table, id string }{{"knowledgebase", "kb-1"}, {"document", "doc-1"}, {"file", "kb-folder"}, {"file", "kb-file"}, {"file2document", "map-1"}} {
		if tableRows(t, db, c.table, "id = ?", c.id) != 0 {
			t.Fatalf("%s %s stays", c.table, c.id)
		}
	}
}

type statement struct {
	table, op, lock string
}

// recordStatements records every Query and Delete with its table and its
// FOR strength (the SQLite dialect drops the clause from the SQL text).
func recordStatements(t *testing.T, db *gorm.DB) *[]statement {
	t.Helper()
	var got []statement
	record := func(op string) func(*gorm.DB) {
		return func(tx *gorm.DB) {
			lock := ""
			if c, ok := tx.Statement.Clauses["FOR"]; ok {
				if l, ok := c.Expression.(clause.Locking); ok {
					lock = l.Strength
				}
			}
			got = append(got, statement{table: tx.Statement.Table, op: op, lock: lock})
		}
	}
	if err := db.Callback().Query().Before("gorm:query").Register("test:rc172-query", record("query")); err != nil {
		t.Fatal(err)
	}
	if err := db.Callback().Delete().Before("gorm:delete").Register("test:rc172-delete", record("delete")); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_ = db.Callback().Query().Remove("test:rc172-query")
		_ = db.Callback().Delete().Remove("test:rc172-delete")
	})
	return &got
}

func indexOf(stmts []statement, from int, want statement) int {
	for i := from; i < len(stmts); i++ {
		if stmts[i] == want {
			return i
		}
	}
	return -1
}

// T3: statement order inside the row transaction: the folder rows FOR UPDATE,
// then the mapping read and the mapping and File deletes, then the documents
// FOR UPDATE, then the document delete.
func TestDeleteDatasetLocksTheFolderThenTheDocuments(t *testing.T) {
	db, kb := lateDocumentFixture(t, true)
	stmts := recordStatements(t, db)
	if _, err := testDatasetUpdateService(t).deleteDataset(t.Context(), kb); err != nil {
		t.Fatal(err)
	}
	s := *stmts
	folderLock := indexOf(s, 0, statement{"file", "query", "UPDATE"})
	mappingRead := indexOf(s, folderLock+1, statement{"file2document", "query", ""})
	mappingDelete := indexOf(s, folderLock+1, statement{"file2document", "delete", ""})
	fileDelete := indexOf(s, mappingDelete+1, statement{"file", "delete", ""})
	documentLock := indexOf(s, 0, statement{"document", "query", "UPDATE"})
	documentDelete := indexOf(s, 0, statement{"document", "delete", ""})
	if folderLock < 0 || mappingRead < 0 || mappingDelete < 0 || fileDelete < 0 || documentLock < 0 || documentDelete < 0 {
		t.Fatalf("missing statements: %+v", s)
	}
	if !(folderLock < mappingRead && mappingRead < mappingDelete && mappingDelete < fileDelete && fileDelete < documentLock && documentLock < documentDelete) {
		t.Fatalf("order folder lock %d, mapping read %d, mapping delete %d, file delete %d, document lock %d, document delete %d: %+v",
			folderLock, mappingRead, mappingDelete, fileDelete, documentLock, documentDelete, s)
	}
}

// T4: a lock conflict inside the row transaction keeps its cause, answers
// CodeConflict and rolls the rows back.
func TestDeleteDatasetKeepsALockConflict(t *testing.T) {
	db, kb := lateDocumentFixture(t, true)
	if err := db.Callback().Delete().Before("gorm:delete").Register("test:rc172-deadlock", func(tx *gorm.DB) {
		if tx.Statement.Table == "document" {
			_ = tx.AddError(&mysqldriver.MySQLError{Number: 1213, Message: "Deadlock found"})
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Delete().Remove("test:rc172-deadlock") })
	_, err := testDatasetUpdateService(t).deleteDataset(t.Context(), kb)
	if !dao.IsLockConflict(err) {
		t.Fatalf("delete err %v, want a lock conflict", err)
	}
	if deleteDatasetErrorCode(err) != common.CodeConflict {
		t.Fatalf("code %d, want CodeConflict", deleteDatasetErrorCode(err))
	}
	if tableRows(t, db, "knowledgebase", "id = ?", "kb-1") != 1 || tableRows(t, db, "file2document", "id = ?", "map-1") != 1 {
		t.Fatal("the failed transaction kept its deletes")
	}
	if deleteDatasetErrorCode(errors.New("boom")) != common.CodeServerError {
		t.Fatal("another error is not a server error")
	}
}
