package service

import (
	"testing"

	"ragflow/internal/dao/locktest"
	"ragflow/internal/entity"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// TestDeleteUserRowsFollowTheLockOrder pins the lock order of rebase
// invariant L18 in admin user delete (review_f_d finding 1, lock-order design
// P1): the user's document rows, then the ingestion tasks (a run request locks
// its document before its task), the knowledgebase rows (the owned dataset
// deleted, the joined dataset's counters updated), the fork rows (profile,
// inventory, document configs), and the task rows last: the range-ledger
// check of the member's FAILED task (FOR SHARE), the document tasks, the
// visual-graph rows and the marker, and the knowledge-compile rows after the
// user row (RC-649 U7e1).
func TestDeleteUserRowsFollowTheLockOrder(t *testing.T) {
	db := setupUserDeletionDB(t)
	for _, q := range [][]interface{}{
		{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id, doc_num) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", "own-kb", "user-1", "Own", "embd", "me", "user-1", "general", 1},
		{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id, doc_num) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", "team-kb", "team", "Team", "embd", "team", "user-2", "general", 2},
		{"INSERT INTO fork_dataset_profile (kb_id, profile) VALUES (?, ?)", "own-kb", entity.ForkProfileV1},
		{"INSERT INTO fork_dataset_profile (kb_id, profile) VALUES (?, ?)", "team-kb", entity.ForkProfileV1},
		{"INSERT INTO document (id, kb_id, parser_id, parser_config, type, created_by, suffix) VALUES (?, ?, ?, ?, ?, ?, ?)", "own-doc", "own-kb", "general", "{}", "pdf", "user-1", "pdf"},
		{"INSERT INTO document (id, kb_id, parser_id, parser_config, type, created_by, suffix) VALUES (?, ?, ?, ?, ?, ?, ?)", "joined-doc", "team-kb", "general", "{}", "pdf", "user-1", "pdf"},
		{"INSERT INTO fork_document_config (doc_id, kb_id, parser_config) VALUES (?, ?, ?)", "own-doc", "own-kb", "{}"},
		{"INSERT INTO fork_document_config (doc_id, kb_id, parser_config) VALUES (?, ?, ?)", "joined-doc", "team-kb", "{}"},
		{"INSERT INTO knowledge_compile_docs (dataset_id, tenant_id, error_msg, progress_msg) VALUES (?, ?, ?, ?)", "own-kb", "user-1", "", ""},
		{"INSERT INTO fork_object_inventory (doc_id, kb_id, bucket, object_key, task_id) VALUES (?, ?, ?, ?, ?)", "own-doc", "own-kb", "own-kb", "k", "t"},
		// user-1's COMPLETED parse of another member's document in team-kb: its
		// removal marks team-kb's visual graph due (VG design R3-2).
		{"INSERT INTO ingestion_task (id, user_id, document_id, dataset_id, status) VALUES (?, ?, ?, ?, ?)", "joined-task", "user-1", "team-other-doc", "team-kb", "COMPLETED"},
		// user-1's FAILED parse of another member's document, without range
		// rows: deleted after the task phase's range-ledger check.
		{"INSERT INTO ingestion_task (id, user_id, document_id, dataset_id, status) VALUES (?, ?, ?, ?, ?)", "failed-task", "user-1", "team-failed-doc", "team-kb", "FAILED"},
	} {
		if err := db.Exec(q[0].(string), q[1:]...).Error; err != nil {
			t.Fatal(err)
		}
	}
	data := &userDeletionData{
		ownedTenantID: "user-1",
		datasetIDs:    []string{"own-kb"},
		documentIDs:   []string{"joined-doc", "own-doc"},
		documents:     []entity.Document{{ID: "own-doc", KbID: "own-kb"}, {ID: "joined-doc", KbID: "team-kb"}},
	}
	locks := locktest.Record(t, db)
	// The range-ledger check is a locking read (design r2 R2-3).
	sharedTaskReads := 0
	if err := db.Callback().Query().Before("gorm:query").Register("test:shared-task-reads", func(tx *gorm.DB) {
		if locking, ok := tx.Statement.Clauses["FOR"].Expression.(clause.Locking); ok && locking.Strength == "SHARE" && tx.Statement.Table == "task" {
			sharedTaskReads++
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Query().Remove("test:shared-task-reads") })
	if err := db.Transaction(func(tx *gorm.DB) error {
		return data.deleteDatabaseRows(t.Context(), tx, "user-1", &DeleteUserResult{})
	}); err != nil {
		t.Fatal(err)
	}
	locks.AssertSequence(t, "document", "ingestion_task", "knowledgebase", "fork_dataset_profile", "fork_object_inventory", "fork_document_config", "task", "knowledge_compile_docs")
	if sharedTaskReads != 1 {
		t.Fatalf("range-ledger reads FOR SHARE = %d; want 1", sharedTaskReads)
	}
	var marked int64
	if err := db.Table("task").Where("doc_id = ? AND task_type = ?", "team-kb", "visual_graph_due").Count(&marked).Error; err != nil || marked != 1 {
		t.Fatalf("team-kb markers = %d, %v; want 1", marked, err)
	}

	var left int64
	for _, table := range []string{"fork_dataset_profile", "fork_document_config", "fork_object_inventory"} {
		if err := db.Table(table).Where("kb_id = ?", "own-kb").Count(&left).Error; err != nil || left != 0 {
			t.Fatalf("%s rows of the owned dataset = %d, %v; want 0", table, left, err)
		}
	}
	if err := db.Table("fork_document_config").Where("doc_id = ?", "joined-doc").Count(&left).Error; err != nil || left != 0 {
		t.Fatalf("the joined document's fork row = %d, %v; want deleted", left, err)
	}
	if err := db.Table("fork_dataset_profile").Where("kb_id = ?", "team-kb").Count(&left).Error; err != nil || left != 1 {
		t.Fatalf("the joined dataset's profile = %d, %v; want kept", left, err)
	}
}
