package document

import (
	"fmt"
	"slices"
	"sync"
	"sync/atomic"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"

	"gorm.io/gorm"
)

// txStatement is one statement run on an explicit transaction: its kind
// ("lock" for a locking read, "insert", "update", "delete"), its table and the
// transaction's connection.
type txStatement struct {
	what string
	pool gorm.ConnPool
}

var txStatementSeq atomic.Int64

// recordTxStatements records, until the test ends, every locking read, insert,
// update and delete db runs inside an explicit transaction. GORM's implicit
// transaction around a single write outside one is autocommit and is not
// recorded, nor is a plain read.
func recordTxStatements(t *testing.T, db *gorm.DB) func() []txStatement {
	t.Helper()
	var mu sync.Mutex
	var statements []txStatement
	record := func(kind string) func(*gorm.DB) {
		return func(tx *gorm.DB) {
			if kind == "lock" {
				if _, locking := tx.Statement.Clauses["FOR"]; !locking {
					return
				}
			}
			if _, inTx := tx.Statement.ConnPool.(gorm.TxCommitter); !inTx {
				return
			}
			if _, implicit := tx.InstanceGet("gorm:started_transaction"); implicit {
				return
			}
			mu.Lock()
			defer mu.Unlock()
			statements = append(statements, txStatement{what: kind + " " + tx.Statement.Table, pool: tx.Statement.ConnPool})
		}
	}
	name := fmt.Sprintf("test:tx-statements-%d", txStatementSeq.Add(1))
	callbacks := db.Callback()
	for _, err := range []error{
		callbacks.Query().Before("gorm:query").Register(name, record("lock")),
		callbacks.Create().Before("gorm:create").Register(name, record("insert")),
		callbacks.Update().Before("gorm:update").Register(name, record("update")),
		callbacks.Delete().Before("gorm:delete").Register(name, record("delete")),
	} {
		if err != nil {
			t.Fatal(err)
		}
	}
	t.Cleanup(func() {
		_ = callbacks.Query().Remove(name)
		_ = callbacks.Create().Remove(name)
		_ = callbacks.Update().Remove(name)
		_ = callbacks.Delete().Remove(name)
	})
	return func() []txStatement {
		mu.Lock()
		defer mu.Unlock()
		return slices.Clone(statements)
	}
}

// whats lists the statements' descriptions in order.
func whats(statements []txStatement) []string {
	out := make([]string, 0, len(statements))
	for _, s := range statements {
		out = append(out, s.what)
	}
	return out
}

// TestDeleteDocRecordDropsTheMappingsFirst pins PLAN §1 DA: with dropMappings
// the document's file2document rows are deleted before the document row, then
// the knowledgebase counters, then the fork config, all in one transaction
// (RebuildConnector's, dataset delete's and user delete's order, so the two
// cannot deadlock on one document). The mappings still go when the row is
// already gone; without dropMappings nothing touches file2document.
func TestDeleteDocRecordDropsTheMappingsFirst(t *testing.T) {
	for _, c := range []struct {
		name         string
		dropMappings bool
		alreadyGone  bool
		want         []string
	}{
		{"drop mappings", true, false,
			[]string{"delete file2document", "delete document", "update knowledgebase", "delete fork_document_config"}},
		{"drop mappings, row already gone", true, true,
			[]string{"delete file2document", "delete document", "delete fork_document_config"}},
		{"keep mappings", false, false,
			[]string{"delete document", "update knowledgebase", "delete fork_document_config"}},
	} {
		t.Run(c.name, func(t *testing.T) {
			forkmodetest.On(t)
			db := setupServiceTestDB(t)
			pushServiceDB(t, db)
			insertTestKB(t, "kb-1", "tenant-1", 1, 10, 5)
			insertTestDoc(t, "doc-1", "kb-1", 10, 5)
			loc := "blob/path"
			insertTestFile(t, "file-1", "kb-1", "test.pdf", &loc)
			insertTestFile2Document(t, "f2d-1", "file-1", "doc-1")
			doc, err := dao.NewDocumentDAO().GetByID(t.Context(), db, "doc-1")
			if err != nil {
				t.Fatal(err)
			}
			if c.alreadyGone {
				if err := db.Where("id = ?", "doc-1").Delete(&entity.Document{}).Error; err != nil {
					t.Fatal(err)
				}
			}
			statements := recordTxStatements(t, db)
			if _, err := testDocumentService(t).deleteDocRecordWithCounters(t.Context(), doc, "kb-1", c.dropMappings, nil); err != nil {
				t.Fatal(err)
			}
			writes := statements()
			if !slices.Equal(whats(writes), c.want) {
				t.Fatalf("delete statements %v, want %v", whats(writes), c.want)
			}
			for _, s := range writes[1:] {
				if s.pool != writes[0].pool {
					t.Fatalf("statements %v: %q ran outside the first statement's transaction", whats(writes), s.what)
				}
			}
			var mappings int64
			if err := db.Model(&entity.File2Document{}).Where("document_id = ?", "doc-1").Count(&mappings).Error; err != nil {
				t.Fatal(err)
			}
			if want := map[bool]int64{true: 0, false: 1}[c.dropMappings]; mappings != want {
				t.Fatalf("mappings left %d, want %d", mappings, want)
			}
		})
	}
}
