package admin

import (
	"fmt"
	"strings"
	"testing"

	"ragflow/internal/dao/locktest"
	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// TestDeleteUserRowsFollowTheL18LockOrder pins rebase invariant L18's lock
// order in admin user delete (review_f_d finding 1): the user's document
// rows, then the knowledgebase rows (the owned dataset deleted, the joined
// dataset's counters updated), then the fork rows (profile, inventory,
// document configs). Taking a fork row before the knowledgebase row inverts
// with InsertDocument (knowledgebase row, then profile row).
func TestDeleteUserRowsFollowTheL18LockOrder(t *testing.T) {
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
		{"INSERT INTO fork_object_inventory (doc_id, kb_id, bucket, object_key, task_id) VALUES (?, ?, ?, ?, ?)", "own-doc", "own-kb", "own-kb", "k", "t"},
		// user-1's COMPLETED parse of another member's document in team-kb: its
		// removal marks team-kb's visual graph due (VG design R3-2).
		{"INSERT INTO ingestion_task (id, user_id, document_id, dataset_id, status) VALUES (?, ?, ?, ?, ?)", "joined-task", "user-1", "team-other-doc", "team-kb", "COMPLETED"},
	} {
		if err := db.Exec(q[0].(string), q[1:]...).Error; err != nil {
			t.Fatal(err)
		}
	}
	data := &userDeletionData{
		ownedTenantID: "user-1",
		datasetIDs:    []string{"own-kb"},
		documentIDs:   []string{"own-doc", "joined-doc"},
		documents:     []entity.Document{{ID: "own-doc", KbID: "own-kb"}, {ID: "joined-doc", KbID: "team-kb"}},
	}
	locks := locktest.Record(t, db)
	// The visual-graph task writes (the deleted dataset's rows, the surviving
	// dataset's marker) come after every ranked row, as in the fork dataset
	// update, whose marker follows the knowledgebase and profile rows.
	var writes []string
	record := func(tx *gorm.DB) {
		table := tx.Statement.Table
		if table == "task" && strings.Contains(fmt.Sprint(tx.Statement.Vars...), "visual_graph") {
			table = "visual_graph task"
		}
		writes = append(writes, table)
	}
	for _, err := range []error{
		db.Callback().Create().After("gorm:create").Register("test:vg-writes", record),
		db.Callback().Update().After("gorm:update").Register("test:vg-writes", record),
		db.Callback().Delete().After("gorm:delete").Register("test:vg-writes", record),
	} {
		if err != nil {
			t.Fatal(err)
		}
	}
	t.Cleanup(func() {
		_ = db.Callback().Create().Remove("test:vg-writes")
		_ = db.Callback().Update().Remove("test:vg-writes")
		_ = db.Callback().Delete().Remove("test:vg-writes")
	})
	if err := db.Transaction(func(tx *gorm.DB) error {
		return data.deleteDatabaseRows(t.Context(), tx, "user-1", &DeleteUserResult{})
	}); err != nil {
		t.Fatal(err)
	}
	locks.AssertSequence(t, "document", "knowledgebase", "fork_dataset_profile", "fork_object_inventory", "fork_document_config")
	firstVG, lastRanked := -1, -1
	for i, table := range writes {
		switch table {
		case "visual_graph task":
			if firstVG < 0 {
				firstVG = i
			}
		case "document", "knowledgebase", "fork_dataset_profile", "fork_object_inventory", "fork_document_config":
			lastRanked = i
		}
	}
	if firstVG < 0 || firstVG < lastRanked {
		t.Fatalf("writes in order %v; want the visual-graph task writes after every ranked row", writes)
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
