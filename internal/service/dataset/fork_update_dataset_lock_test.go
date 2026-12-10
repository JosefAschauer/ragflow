package dataset

import (
	"fmt"
	"testing"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"

	"ragflow/internal/common"
	"ragflow/internal/service"
)

// kbLockEvent is one statement on the knowledgebase table: a read (with its
// row-lock strength, "" for a plain read) or an update, and the connection
// pool it ran on.
type kbLockEvent struct {
	kind     string
	strength string
	pool     gorm.ConnPool
}

func (e kbLockEvent) String() string {
	if e.kind == "read" {
		return fmt.Sprintf("read(for=%q)", e.strength)
	}
	return e.kind
}

// recordKnowledgebaseStatements records every read and update of the
// knowledgebase table on db until the test ends.
func recordKnowledgebaseStatements(t *testing.T, db *gorm.DB) *[]kbLockEvent {
	t.Helper()
	events := &[]kbLockEvent{}
	read := func(tx *gorm.DB) {
		if tx.Statement.Table != "knowledgebase" {
			return
		}
		strength := ""
		if c, ok := tx.Statement.Clauses["FOR"]; ok {
			if locking, ok := c.Expression.(clause.Locking); ok {
				// A NOWAIT / SKIP LOCKED option (or an OF table) changes the
				// lock's waiting semantics: it is recorded and fails the
				// "UPDATE" match below.
				strength = locking.Strength
				if locking.Options != "" {
					strength += " " + locking.Options
				}
				if locking.Table.Name != "" {
					strength += " OF " + locking.Table.Name
				}
			} else {
				strength = "?"
			}
		}
		*events = append(*events, kbLockEvent{kind: "read", strength: strength, pool: tx.Statement.ConnPool})
	}
	update := func(tx *gorm.DB) {
		if tx.Statement.Table == "knowledgebase" {
			*events = append(*events, kbLockEvent{kind: "update", pool: tx.Statement.ConnPool})
		}
	}
	if err := db.Callback().Query().Before("gorm:query").Register("test:wp17-kb-read", read); err != nil {
		t.Fatal(err)
	}
	if err := db.Callback().Update().Before("gorm:update").Register("test:wp17-kb-update", update); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_ = db.Callback().Query().Remove("test:wp17-kb-read")
		_ = db.Callback().Update().Remove("test:wp17-kb-update")
	})
	return events
}

// requireLockBeforeKnowledgebaseUpdate checks the events of one update route:
// the knowledgebase update runs in a transaction, and the first statement on
// knowledgebase in that transaction is a FOR UPDATE read that precedes it.
func requireLockBeforeKnowledgebaseUpdate(t *testing.T, events []kbLockEvent) {
	t.Helper()
	updateAt := -1
	for i, e := range events {
		if e.kind == "update" {
			updateAt = i
			break
		}
	}
	if updateAt < 0 {
		t.Fatalf("knowledgebase statements %v: no knowledgebase update", events)
	}
	txPool := events[updateAt].pool
	if _, inTx := txPool.(gorm.TxCommitter); !inTx {
		t.Fatalf("knowledgebase statements %v: the update runs outside a transaction", events)
	}
	var inTx []kbLockEvent
	for _, e := range events {
		if e.pool == txPool {
			inTx = append(inTx, e)
		}
	}
	if first := inTx[0]; first.kind != "read" || first.strength != "UPDATE" {
		t.Fatalf("knowledgebase statements of the update's transaction %v: want a FOR UPDATE read first, before the update", inTx)
	}
}

// TestUpdateDatasetLocksTheDatasetBeforeItsUpdate pins WP17 Must-keep 5 at
// upstream's UpdateDataset (update.go, lockAccessibleDatasetForUpdate): the
// dataset row is read FOR UPDATE in the update's transaction, as the first
// knowledgebase statement there, before the knowledgebase update. A
// description change keeps the request free of the rename, permission and
// pipeline paths.
func TestUpdateDatasetLocksTheDatasetBeforeItsUpdate(t *testing.T) {
	db := setupDatasetUpdateTestDB(t)
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, "kb-1", "tenant-1", "Original")
	events := recordKnowledgebaseStatements(t, db)

	description := "locked description"
	_, code, err := testDatasetUpdateService(t).UpdateDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-1",
		service.UpdateDatasetRequest{Description: &description})
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("UpdateDataset = %d %v, want success", code, err)
	}
	requireLockBeforeKnowledgebaseUpdate(t, *events)
}

// TestUpdateForkDatasetLocksTheDatasetBeforeItsUpdate is the fork route's
// twin (fork_routes.go, updateForkDatasetPass): the first knowledgebase
// statement of the update's transaction is the FOR UPDATE read. U0 found that
// TestUpdateForkDatasetRenamesTheFolderAfterTheDatasetLock stays green when
// the helper drops its own lock, because the locking permission checker reads
// the row FOR UPDATE after the helper's plain read; this pin goes red then.
func TestUpdateForkDatasetLocksTheDatasetBeforeItsUpdate(t *testing.T) {
	svc, db := forkUpdateFixture(t, `{}`, 0)
	forkRenameFolders(t, true)
	events := recordKnowledgebaseStatements(t, db)
	if err := forkRename(t, svc, "Renamed"); err != nil {
		t.Fatalf("UpdateForkDataset = %v", err)
	}
	requireLockBeforeKnowledgebaseUpdate(t, *events)
}
