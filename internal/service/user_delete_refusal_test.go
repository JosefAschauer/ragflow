package service

import (
	"slices"
	"strings"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// refusalFixture: user-1 created own-doc in own-kb (no fork profile, so the
// delete takes no run lease) and joined-doc in team-kb; team-kb (a fork
// profile, so it can be marked due) is user-2's dataset, with team-doc
// created by user-2. The tasks named by the caller are user-1's.
func refusalFixture(t *testing.T, tasks ...entity.IngestionTask) *gorm.DB {
	t.Helper()
	db := setupUserDeletionDB(t)
	for _, q := range [][]interface{}{
		{"INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", "user-1", "user@example.com", "User", "0", "1", "0"},
		{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES (?, ?, ?, ?, ?, ?, ?)", "own-kb", "other", "Own", "embd", "me", "user-1", "general"},
		{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES (?, ?, ?, ?, ?, ?, ?)", "team-kb", "team", "Team", "embd", "team", "user-2", "general"},
		{"INSERT INTO fork_dataset_profile (kb_id, profile) VALUES (?, ?)", "team-kb", entity.ForkProfileV1},
		{"INSERT INTO document (id, kb_id, parser_id, parser_config, type, created_by, suffix, location) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", "own-doc", "own-kb", "general", "{}", "pdf", "user-1", "pdf", "own.pdf"},
		{"INSERT INTO document (id, kb_id, parser_id, parser_config, type, created_by, suffix) VALUES (?, ?, ?, ?, ?, ?, ?)", "joined-doc", "team-kb", "general", "{}", "pdf", "user-1", "pdf"},
		{"INSERT INTO document (id, kb_id, parser_id, parser_config, type, created_by, suffix) VALUES (?, ?, ?, ?, ?, ?, ?)", "team-doc", "team-kb", "general", "{}", "pdf", "user-2", "pdf"},
	} {
		if err := db.Exec(q[0].(string), q[1:]...).Error; err != nil {
			t.Fatal(err)
		}
	}
	for i := range tasks {
		tasks[i].UserID = "user-1"
		if err := db.Create(&tasks[i]).Error; err != nil {
			t.Fatal(err)
		}
	}
	return db
}

// addRangeRow gives docID a range-ledger row (an empty task_type), the trace
// of a run's landed range that only a purge removes.
func addRangeRow(t *testing.T, db *gorm.DB, docID string) {
	t.Helper()
	if err := db.Exec("INSERT INTO task (id, doc_id, task_type) VALUES (?, ?, ?)", "range-"+docID, docID, "").Error; err != nil {
		t.Fatal(err)
	}
}

// refusalData is the deletion data loadUserDeletionData builds for the
// fixture's user-1: no tenant, own-kb, and both of user-1's documents.
func refusalData(t *testing.T) *userDeletionData {
	t.Helper()
	data, err := loadUserDeletionData(t.Context(), dao.DB, "user-1")
	if err != nil {
		t.Fatal(err)
	}
	return data
}

// rowCounts counts the rows of every table the delete writes that the
// fixture fills.
func rowCounts(t *testing.T, db *gorm.DB) map[string]int64 {
	t.Helper()
	counts := map[string]int64{}
	for _, table := range []string{"user", "knowledgebase", "fork_dataset_profile", "document", "ingestion_task", "task"} {
		var n int64
		if err := db.Table(table).Count(&n).Error; err != nil {
			t.Fatal(err)
		}
		counts[table] = n
	}
	return counts
}

func deleteRowsInTx(t *testing.T, db *gorm.DB, data *userDeletionData) error {
	t.Helper()
	return db.Transaction(func(tx *gorm.DB) error {
		return data.deleteDatabaseRows(t.Context(), tx, "user-1", &DeleteUserResult{Username: "user@example.com"})
	})
}

func markedDue(t *testing.T, db *gorm.DB) []string {
	t.Helper()
	var marked []string
	if err := db.Model(&entity.Task{}).Where("task_type = ?", dao.VisualGraphDueTaskType).Order("doc_id").Pluck("doc_id", &marked).Error; err != nil {
		t.Fatal(err)
	}
	return marked
}

// TestDeleteUserRefusesWhileAMemberParseIsRunning pins P6a (design B.3 rule
// (a)): a RUNNING or STOPPING task the delete would remove refuses it, under
// the row lock in the transaction (which rolls back) and in the pre-check
// before any external change. The own-document cell is the r2 R2-6
// behaviour change: a RUNNING task on the user's own document in a dataset
// without a fork profile refuses the delete too.
func TestDeleteUserRefusesWhileAMemberParseIsRunning(t *testing.T) {
	for _, cell := range []struct {
		name, docID, kbID, status, dataset string
	}{
		{"member RUNNING", "team-doc", "team-kb", common.RUNNING, "Team (team-kb)"},
		{"member STOPPING", "team-doc", "team-kb", common.STOPPING, "Team (team-kb)"},
		{"own document RUNNING", "own-doc", "own-kb", common.RUNNING, "Own (own-kb)"},
	} {
		t.Run(cell.name+" in the transaction", func(t *testing.T) {
			db := refusalFixture(t, entity.IngestionTask{ID: "joined-task", DocumentID: cell.docID, DatasetID: cell.kbID, Status: cell.status})
			data := refusalData(t)
			before := rowCounts(t, db)
			err := deleteRowsInTx(t, db, data)
			if err == nil || !strings.Contains(err.Error(), "joined-task") || !strings.Contains(err.Error(), cell.dataset) ||
				!strings.Contains(err.Error(), "status "+cell.status) {
				t.Fatalf("deleteDatabaseRows = %v; want a refusal naming joined-task, %s and %s", err, cell.dataset, cell.status)
			}
			if after := rowCounts(t, db); !mapsEqual(before, after) {
				t.Fatalf("row counts %v after the refusal, %v before; want the transaction rolled back", after, before)
			}
		})
		t.Run(cell.name+" in the pre-check", func(t *testing.T) {
			db := refusalFixture(t, entity.IngestionTask{ID: "joined-task", DocumentID: cell.docID, DatasetID: cell.kbID, Status: cell.status})
			// No fork profile here: the delete takes no run lease, so without the
			// pre-check it would reach the external deletes.
			if err := db.Exec("DELETE FROM fork_dataset_profile").Error; err != nil {
				t.Fatal(err)
			}
			before := rowCounts(t, db)
			docEngine, store := &deletionEngine{}, &deletionStorage{}
			service := newUserDelete()
			service.deleteEngine, service.deleteStorage = docEngine, store
			_, err := service.DeleteUser(t.Context(), "user@example.com")
			if err == nil || !strings.HasPrefix(err.Error(), "failed to delete user data: user user@example.com has 1 ingestion task(s)") ||
				!strings.Contains(err.Error(), "POST /datasets/:dataset_id/documents/stop") || !strings.Contains(err.Error(), cell.dataset) {
				t.Fatalf("DeleteUser = %v; want the refusal naming the stop route and %s", err, cell.dataset)
			}
			if len(docEngine.dropped) != 0 || len(docEngine.deleted) != 0 || len(store.buckets) != 0 || len(store.files) != 0 || len(store.emptyBuckets) != 0 {
				t.Fatalf("external deletes %v %v %v %v %v; want none before the refusal", docEngine.dropped, docEngine.deleted, store.buckets, store.files, store.emptyBuckets)
			}
			if after := rowCounts(t, db); !mapsEqual(before, after) {
				t.Fatalf("row counts %v, before %v; want unchanged", after, before)
			}
		})
	}
}

func mapsEqual(a, b map[string]int64) bool {
	if len(a) != len(b) {
		return false
	}
	for k, v := range a {
		if b[k] != v {
			return false
		}
	}
	return true
}

// TestDeleteUserDeletesQueuedAndTerminalMemberTasks pins P6b (design B.3
// rule (b) as r2 R2-1 widens it): a COMPLETED member task is deleted and its
// dataset marked due; a CREATED, SCHEDULED, FAILED or STOPPED one is deleted
// unmarked while its document has no range-ledger row, and refuses the delete
// while it has one (the earlier run's output waits for the purge sweep,
// whose trigger is the task row). The same row on the user's own document, or
// in a dataset the delete removes, is deleted: the delete purges that output
// itself.
func TestDeleteUserDeletesQueuedAndTerminalMemberTasks(t *testing.T) {
	for _, cell := range []struct {
		name, docID, kbID, status string
		ranges, refused           bool
		marked                    []string
	}{
		{name: "COMPLETED", docID: "team-doc", status: common.COMPLETED, marked: []string{"team-kb"}},
		{name: "CREATED", docID: "team-doc", status: common.CREATED},
		{name: "SCHEDULED", docID: "team-doc", status: common.SCHEDULED},
		{name: "FAILED", docID: "team-doc", status: common.FAILED},
		{name: "STOPPED", docID: "team-doc", status: common.STOPPED},
		{name: "CREATED with ranges", docID: "team-doc", status: common.CREATED, ranges: true, refused: true},
		{name: "SCHEDULED with ranges", docID: "team-doc", status: common.SCHEDULED, ranges: true, refused: true},
		{name: "FAILED with ranges", docID: "team-doc", status: common.FAILED, ranges: true, refused: true},
		{name: "STOPPED with ranges", docID: "team-doc", status: common.STOPPED, ranges: true, refused: true},
		{name: "FAILED with ranges on the own document", docID: "joined-doc", status: common.FAILED, ranges: true},
		// A task of the deleted own-kb naming a document row that is gone: the
		// dataset's chunks and vision go with it.
		{name: "FAILED with ranges in a deleted dataset", docID: "gone-doc", kbID: "own-kb", status: common.FAILED, ranges: true},
	} {
		t.Run(cell.name, func(t *testing.T) {
			kbID := cell.kbID
			if kbID == "" {
				kbID = "team-kb"
			}
			db := refusalFixture(t, entity.IngestionTask{ID: "joined-task", DocumentID: cell.docID, DatasetID: kbID, Status: cell.status})
			if cell.ranges {
				addRangeRow(t, db, cell.docID)
			}
			data := refusalData(t)
			before := rowCounts(t, db)
			err := deleteRowsInTx(t, db, data)
			if cell.refused {
				if err == nil || !strings.Contains(err.Error(), "task joined-task (dataset Team (team-kb), status "+cell.status+", output not yet purged)") {
					t.Fatalf("deleteDatabaseRows = %v; want the refusal naming joined-task with its output not yet purged", err)
				}
				if after := rowCounts(t, db); !mapsEqual(before, after) {
					t.Fatalf("row counts %v after the refusal, %v before; want the transaction rolled back", after, before)
				}
				if err := data.refuseBlockedTasks(t.Context(), db, "user-1", "user@example.com"); err == nil || !strings.Contains(err.Error(), "output not yet purged") {
					t.Fatalf("pre-check = %v; want the same refusal", err)
				}
				return
			}
			if err != nil {
				t.Fatalf("deleteDatabaseRows: %v", err)
			}
			var left int64
			if err := db.Model(&entity.IngestionTask{}).Count(&left).Error; err != nil || left != 0 {
				t.Fatalf("ingestion tasks = %d, %v; want joined-task deleted", left, err)
			}
			if marked := markedDue(t, db); !slices.Equal(marked, cell.marked) {
				t.Fatalf("datasets marked due = %v; want %v", marked, cell.marked)
			}
		})
	}
}

// TestRefusedDeleteKeepsTheParseAsVisualGraphEvidence pins P6c: a member's
// RUNNING parse in team-kb, whose visual graph was built before it, refuses
// the delete; the sweep's gate still sees the parse (an ingestion task of the
// dataset in an active status, as visualGraphGateSQL reads it), so no build
// consumes a marker; the parse completes on its row; and team-kb is due by
// that completion. Deleting the task and marking the dataset due instead
// (design v1) loses all three: the gate sees no parse, a build consumes the
// marker, the completion updates no row and nothing is due.
func TestRefusedDeleteKeepsTheParseAsVisualGraphEvidence(t *testing.T) {
	db := refusalFixture(t, entity.IngestionTask{ID: "joined-task", DocumentID: "team-doc", DatasetID: "team-kb", Status: common.RUNNING})
	ctx := t.Context()
	build := func(snapshotMs int64) {
		t.Helper()
		if err := db.Transaction(func(tx *gorm.DB) error {
			if err := dao.ArmBuild(ctx, tx, "team-kb", "", snapshotMs, "builder", 0); err != nil {
				return err
			}
			_, err := dao.EndBuild(ctx, tx, "team-kb", "builder", dao.VisualGraphEndedSuccess, 1)
			return err
		}); err != nil {
			t.Fatal(err)
		}
	}
	build(time.Now().Add(-time.Minute).UnixMilli())
	if due, err := dao.Due(ctx, db, "team-kb"); err != nil || due {
		t.Fatalf("team-kb due = %v, %v before the delete; want built and not due", due, err)
	}

	if err := deleteRowsInTx(t, db, refusalData(t)); err == nil {
		t.Errorf("deleteDatabaseRows succeeded; want it refused while joined-task is RUNNING")
	}
	var parsing int64
	if err := db.Model(&entity.IngestionTask{}).Where("dataset_id = ? AND status IN ?", "team-kb", common.ActiveTaskStatuses).Count(&parsing).Error; err != nil {
		t.Fatal(err)
	}
	if parsing == 0 {
		t.Errorf("the gate sees no parse of team-kb after the delete; want parsing")
		// The sweep would build now: the build consumes the marker revision
		// it armed.
		build(time.Now().UnixMilli())
	}
	completed, err := dao.NewIngestionTaskDAO().UpdateStatusIfCurrent(ctx, db, "joined-task", []string{common.RUNNING}, common.COMPLETED)
	if err != nil {
		t.Fatal(err)
	}
	if !completed {
		t.Errorf("the parse's completion updated no row; want joined-task COMPLETED")
	}
	if due, err := dao.Due(ctx, db, "team-kb"); err != nil || !due {
		t.Errorf("team-kb due = %v, %v after the parse completed; want due by the completion", due, err)
	}
}

// TestDeleteUserLocksRowsInIdOrder pins P9 (design B.2 item 7, r2 R2-5): the
// document delete and the ingestion-task lock walk primary-key order, though
// the loader appends the user's created documents before the dataset's
// (no ORDER BY) and the rows were inserted in reverse id order.
func TestDeleteUserLocksRowsInIdOrder(t *testing.T) {
	db := setupUserDeletionDB(t)
	for _, q := range [][]interface{}{
		{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES (?, ?, ?, ?, ?, ?, ?)", "own-kb", "other", "Own", "embd", "me", "user-1", "general"},
		{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES (?, ?, ?, ?, ?, ?, ?)", "team-kb", "team", "Team", "embd", "team", "user-2", "general"},
		// Loaded first (created by user-1), sorts last.
		{"INSERT INTO document (id, kb_id, parser_id, parser_config, type, created_by, suffix) VALUES (?, ?, ?, ?, ?, ?, ?)", "doc-z", "team-kb", "general", "{}", "pdf", "user-1", "pdf"},
		// The dataset's documents, inserted in reverse id order.
		{"INSERT INTO document (id, kb_id, parser_id, parser_config, type, created_by, suffix) VALUES (?, ?, ?, ?, ?, ?, ?)", "doc-m", "own-kb", "general", "{}", "pdf", "user-2", "pdf"},
		{"INSERT INTO document (id, kb_id, parser_id, parser_config, type, created_by, suffix) VALUES (?, ?, ?, ?, ?, ?, ?)", "doc-a", "own-kb", "general", "{}", "pdf", "user-2", "pdf"},
	} {
		if err := db.Exec(q[0].(string), q[1:]...).Error; err != nil {
			t.Fatal(err)
		}
	}
	for _, task := range []entity.IngestionTask{
		{ID: "task-c", DocumentID: "doc-a", DatasetID: "own-kb"},
		{ID: "task-b", DocumentID: "doc-z", DatasetID: "team-kb"},
		{ID: "task-a", DocumentID: "doc-m", DatasetID: "own-kb"},
	} {
		task.UserID, task.Status = "user-1", common.COMPLETED
		if err := db.Create(&task).Error; err != nil {
			t.Fatal(err)
		}
	}
	data := refusalData(t)
	var documentVars, taskVars []string
	capture := func(tx *gorm.DB) {
		var into *[]string
		switch _, locking := tx.Statement.Clauses["FOR"]; {
		case tx.Statement.Table == "document" && tx.Statement.SQL.Len() > 0 && strings.HasPrefix(tx.Statement.SQL.String(), "DELETE"):
			into = &documentVars
		case tx.Statement.Table == "ingestion_task" && locking:
			into = &taskVars
		default:
			return
		}
		for _, v := range tx.Statement.Vars {
			if s, ok := v.(string); ok {
				*into = append(*into, s)
			}
		}
	}
	for _, err := range []error{
		db.Callback().Delete().After("gorm:delete").Register("test:id-order", capture),
		db.Callback().Query().After("gorm:query").Register("test:id-order", capture),
	} {
		if err != nil {
			t.Fatal(err)
		}
	}
	t.Cleanup(func() {
		_ = db.Callback().Delete().Remove("test:id-order")
		_ = db.Callback().Query().Remove("test:id-order")
	})
	if err := deleteRowsInTx(t, db, data); err != nil {
		t.Fatal(err)
	}
	if want := []string{"doc-a", "doc-m", "doc-z"}; !slices.Equal(documentVars, want) {
		t.Fatalf("document delete ids %v; want %v", documentVars, want)
	}
	if want := []string{"task-a", "task-b", "task-c"}; !slices.Equal(taskVars, want) {
		t.Fatalf("ingestion task lock ids %v; want %v", taskVars, want)
	}
}
