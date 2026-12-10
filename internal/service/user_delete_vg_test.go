package service

import (
	"context"
	"errors"
	"slices"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"

	"gorm.io/driver/mysql"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// useFreeVGKeys frees the run leases and the purge's visual-graph keys (the
// fence and the detach mutex) for the test.
func useFreeVGKeys(t *testing.T) {
	t.Helper()
	run, raise, lower, fence, detach := forkrun.RunLocks, forkrun.RaiseBumpPending, forkrun.LowerBumpPending, forkrun.VGFenceLocks, forkrun.VGDetachLocks
	t.Cleanup(func() {
		forkrun.RunLocks, forkrun.RaiseBumpPending, forkrun.LowerBumpPending, forkrun.VGFenceLocks, forkrun.VGDetachLocks = run, raise, lower, fence, detach
	})
	free := func(string, string) (forkrun.Lock, error) { return userDeleteRunLock{free: true}, nil }
	forkrun.RaiseBumpPending = func(context.Context, string) error { return nil }
	forkrun.LowerBumpPending = func(context.Context, string) error { return nil }
	forkrun.RunLocks, forkrun.VGFenceLocks, forkrun.VGDetachLocks = free, free, free
}

// vgRowsEngine is the qdrant engine's text side for user deletion with the
// datasets' vg1 rows: DropChunkStore deletes a dataset's points through
// DeleteChunks({"kb_id"}), as qdrant's does (docengine.go DropChunkStore), and
// a kb_id delete removes every point of the dataset, its vg1 rows included.
type vgRowsEngine struct {
	qdrantDeletionEngine
	vg1 map[string]int
}

func (e *vgRowsEngine) DropChunkStore(ctx context.Context, name, datasetID string) error {
	if err := e.qdrantDeletionEngine.DropChunkStore(ctx, name, datasetID); err != nil {
		return err
	}
	_, err := e.DeleteChunks(ctx, map[string]interface{}{"kb_id": datasetID}, name, datasetID)
	return err
}

func (e *vgRowsEngine) DeleteChunks(ctx context.Context, condition map[string]interface{}, index, datasetID string) (int64, error) {
	if kb, ok := condition["kb_id"].(string); ok {
		delete(e.vg1, kb)
	}
	return e.deletionEngine.DeleteChunks(ctx, condition, index, datasetID)
}

func vgRowCount(t *testing.T, db *gorm.DB, kbIDs []string, taskTypes ...string) int64 {
	t.Helper()
	var n int64
	if err := db.Model(&entity.Task{}).Where("doc_id IN ? AND task_type IN ?", kbIDs, taskTypes).Count(&n).Error; err != nil {
		t.Fatal(err)
	}
	return n
}

// TestDeleteUserRemovesTheDeletedDatasetsVisualGraph pins P5 (VG plan D-d):
// after an admin user delete, the deleted datasets have no visual_graph_due
// row (every fork document's purge writes one, U4) and no visual_graph row,
// and no vg1 point: the owned dataset's go with DropChunkStore(index, kb),
// the other-tenant dataset's with DeleteChunks({"kb_id"}), both in
// deleteExternalData.
func TestDeleteUserRemovesTheDeletedDatasetsVisualGraph(t *testing.T) {
	db := setupUserDeletionDB(t)
	for _, q := range [][]interface{}{
		{"INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", "user-1", "user@example.com", "User", "0", "1", "0"},
		{"INSERT INTO tenant (id, parser_ids) VALUES (?, ?)", "user-1", "general"},
		{"INSERT INTO user_tenant (id, user_id, tenant_id, role, invited_by) VALUES (?, ?, ?, ?, ?)", "owner", "user-1", "user-1", "owner", "user-1"},
		{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES (?, ?, ?, ?, ?, ?, ?)", "own-kb", "user-1", "Own", "embd", "me", "user-1", "general"},
		{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES (?, ?, ?, ?, ?, ?, ?)", "made-kb", "team", "Made", "embd", "team", "user-1", "general"},
		{"INSERT INTO document (id, kb_id, parser_id, parser_config, type, created_by, suffix) VALUES (?, ?, ?, ?, ?, ?, ?)", "own-doc", "own-kb", "general", "{}", "pdf", "user-1", "pdf"},
	} {
		if err := db.Exec(q[0].(string), q[1:]...).Error; err != nil {
			t.Fatal(err)
		}
	}
	deleted := []string{"own-kb", "made-kb"}
	for _, kb := range deleted {
		if err := db.Create(&entity.ForkDatasetProfile{KbID: kb, Profile: entity.ForkProfileV1}).Error; err != nil {
			t.Fatal(err)
		}
	}
	// made-kb has a published build and a marker; own-kb gets its marker from
	// own-doc's purge during the delete, and a build row now.
	ctx := t.Context()
	for _, kb := range deleted {
		if err := dao.BumpPurgeToken(ctx, db, kb, ""); err != nil {
			t.Fatal(err)
		}
		token, _, err := dao.ReadFence(ctx, db, kb)
		if err != nil {
			t.Fatal(err)
		}
		if err := dao.ArmBuild(ctx, db, kb, token, 1, "owner", 0); err != nil {
			t.Fatal(err)
		}
	}
	if err := db.Where("doc_id = ? AND task_type = ?", "own-kb", dao.VisualGraphDueTaskType).Delete(&entity.Task{}).Error; err != nil {
		t.Fatal(err)
	}
	if n := vgRowCount(t, db, deleted, dao.VisualGraphDueTaskType, dao.VisualGraphTaskType); n != 3 {
		t.Fatalf("fixture visual-graph rows = %d, want 3", n)
	}
	useFreeVGKeys(t)
	docEngine := &vgRowsEngine{vg1: map[string]int{"own-kb": 3, "made-kb": 2, "kept-kb": 1}}
	service := newUserDelete()
	service.deleteEngine = docEngine
	service.deleteStorage = &deletionStorage{}
	purged := 0
	const name = "test:count-purge-markers"
	if err := db.Callback().Create().After("gorm:create").Register(name, func(tx *gorm.DB) {
		if row, ok := tx.Statement.Dest.(*entity.Task); ok && row.TaskType == dao.VisualGraphPurgingTaskType && row.DocID == "own-doc" {
			purged++
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Create().Remove(name) })

	if _, err := service.DeleteUser(ctx, "user@example.com"); err != nil {
		t.Fatalf("DeleteUser: %v", err)
	}
	if purged != 1 {
		t.Fatalf("own-doc's purge ran %d times; want once (it writes own-kb's marker)", purged)
	}
	if n := vgRowCount(t, db, deleted, dao.VisualGraphDueTaskType, dao.VisualGraphTaskType); n != 0 {
		t.Fatalf("visual-graph rows of the deleted datasets = %d, want 0", n)
	}
	if n := vgRowCount(t, db, []string{"own-doc"}, dao.VisualGraphPurgingTaskType); n != 0 {
		t.Fatalf("own-doc's purge-open rows = %d, want 0", n)
	}
	if docEngine.vg1["own-kb"] != 0 || docEngine.vg1["made-kb"] != 0 || docEngine.vg1["kept-kb"] != 1 {
		t.Fatalf("vg1 rows left = %v; want none of the deleted datasets, kept-kb's kept", docEngine.vg1)
	}
	if !slices.Contains(docEngine.dropped, "ragflow_user-1|own-kb") || !slices.Contains(docEngine.deleted, "kb_id:made-kb") {
		t.Fatalf("dropped %v, deleted %v; want the owned dataset dropped and the other-tenant one deleted by kb_id",
			docEngine.dropped, docEngine.deleted)
	}
}

// p24Fixture: user-1 is a member of user-2's tenant and parsed documents of
// user-2 in user-2's datasets: fork-kb (fork profile, COMPLETED), plain-kb
// (no profile, COMPLETED) and failed-kb (fork profile, FAILED). user-1 owns
// nothing, so every dataset survives the delete.
func p24Fixture(t *testing.T) *gorm.DB {
	t.Helper()
	db := setupUserDeletionDB(t)
	for _, q := range [][]interface{}{
		{"INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", "user-1", "user@example.com", "User", "0", "1", "0"},
		{"INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", "user-2", "owner@example.com", "Owner", "1", "1", "0"},
		{"INSERT INTO user_tenant (id, user_id, tenant_id, role, invited_by) VALUES (?, ?, ?, ?, ?)", "joined", "user-1", "team", "normal", "user-2"},
	} {
		if err := db.Exec(q[0].(string), q[1:]...).Error; err != nil {
			t.Fatal(err)
		}
	}
	for kb, status := range map[string]string{"fork-kb": common.COMPLETED, "plain-kb": common.COMPLETED, "failed-kb": common.FAILED} {
		if err := db.Exec("INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
			kb, "team", kb, "embd", "team", "user-2", "general").Error; err != nil {
			t.Fatal(err)
		}
		if err := db.Exec("INSERT INTO document (id, kb_id, parser_id, parser_config, type, created_by, suffix) VALUES (?, ?, ?, ?, ?, ?, ?)",
			kb+"-doc", kb, "general", "{}", "pdf", "user-2", "pdf").Error; err != nil {
			t.Fatal(err)
		}
		if err := db.Create(&entity.IngestionTask{ID: kb + "-task", UserID: "user-1", DocumentID: kb + "-doc", DatasetID: kb, Status: status}).Error; err != nil {
			t.Fatal(err)
		}
		if kb != "plain-kb" {
			if err := db.Create(&entity.ForkDatasetProfile{KbID: kb, Profile: entity.ForkProfileV1}).Error; err != nil {
				t.Fatal(err)
			}
		}
	}
	return db
}

func p24Service() *userDelete {
	service := newUserDelete()
	service.deleteEngine = &qdrantDeletionEngine{}
	service.deleteStorage = &deletionStorage{}
	return service
}

// TestDeleteUserMarksSurvivingDatasetsDue pins P24 (VG design R3-2): member
// user-1 parsed user-2's document in user-2's fork dataset; deleting user-1
// removes that COMPLETED ingestion task and marks the dataset due in the
// delete's transaction. A FAILED task or a dataset without a fork profile
// gets no marker; a failed marker write keeps the user and the tasks.
func TestDeleteUserMarksSurvivingDatasetsDue(t *testing.T) {
	t.Run("P24", func(t *testing.T) {
		db := p24Fixture(t)
		if _, err := p24Service().DeleteUser(t.Context(), "user@example.com"); err != nil {
			t.Fatalf("DeleteUser: %v", err)
		}
		var tasks int64
		if err := db.Model(&entity.IngestionTask{}).Count(&tasks).Error; err != nil || tasks != 0 {
			t.Fatalf("ingestion tasks = %d, %v; want user-1's removed", tasks, err)
		}
		var marked []string
		if err := db.Model(&entity.Task{}).Where("task_type = ?", dao.VisualGraphDueTaskType).Order("doc_id").Pluck("doc_id", &marked).Error; err != nil {
			t.Fatal(err)
		}
		if !slices.Equal(marked, []string{"fork-kb"}) {
			t.Fatalf("datasets marked due = %v; want [fork-kb]", marked)
		}
		if due, err := dao.Due(t.Context(), db, "fork-kb"); err != nil || !due {
			t.Fatalf("fork-kb due = %v, %v; want due", due, err)
		}
	})
	t.Run("the deleted task rows are locked before their statuses are read", func(t *testing.T) {
		// Review r1 A-F1: the statuses that decide the markers are read under
		// a row lock, before the delete removes the rows.
		db := p24Fixture(t)
		var events []string
		const name = "test:ingestion-task-locks"
		record := func(kind string) func(*gorm.DB) {
			return func(tx *gorm.DB) {
				if tx.Statement.Table != (entity.IngestionTask{}).TableName() {
					return
				}
				if kind == "read" {
					if locking, ok := tx.Statement.Clauses["FOR"].Expression.(clause.Locking); ok && locking.Strength == "UPDATE" {
						kind = "locked read"
					}
				}
				events = append(events, kind)
			}
		}
		for _, err := range []error{
			db.Callback().Query().Before("gorm:query").Register(name, record("read")),
			db.Callback().Delete().Before("gorm:delete").Register(name, record("delete")),
		} {
			if err != nil {
				t.Fatal(err)
			}
		}
		t.Cleanup(func() {
			_ = db.Callback().Query().Remove(name)
			_ = db.Callback().Delete().Remove(name)
		})
		if _, err := p24Service().DeleteUser(t.Context(), "user@example.com"); err != nil {
			t.Fatalf("DeleteUser: %v", err)
		}
		locked, deleted := slices.Index(events, "locked read"), slices.Index(events, "delete")
		if locked < 0 || deleted < 0 || locked > deleted {
			t.Fatalf("ingestion_task statements %v; want a locked read before the delete", events)
		}
	})
	t.Run("a failed marker write rolls the delete back", func(t *testing.T) {
		db := p24Fixture(t)
		const name = "test:fail-visual-graph-marker"
		if err := db.Callback().Create().Before("gorm:create").Register(name, func(tx *gorm.DB) {
			if tx.Statement.Table == (entity.Task{}).TableName() {
				tx.AddError(errors.New("marker write refused"))
			}
		}); err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { _ = db.Callback().Create().Remove(name) })
		if _, err := p24Service().DeleteUser(t.Context(), "user@example.com"); err == nil {
			t.Fatal("DeleteUser succeeded although its marker write failed")
		}
		var users, tasks int64
		if err := db.Model(&entity.User{}).Where("id = ?", "user-1").Count(&users).Error; err != nil || users != 1 {
			t.Fatalf("user rows = %d, %v; want kept", users, err)
		}
		if err := db.Model(&entity.IngestionTask{}).Count(&tasks).Error; err != nil || tasks != 3 {
			t.Fatalf("ingestion tasks = %d, %v; want all 3 kept", tasks, err)
		}
	})
}

// TestLockDeletedTasksLocksOnMySQL pins A-F1's SQL on the MySQL dialect (a
// dry run, no server): every task row the delete removes is read FOR UPDATE,
// whatever its status; the status filters run on the locked rows. The task
// phase's range-ledger read is a locking read too (FOR SHARE, design r2
// R2-3): a plain read would see the transaction's snapshot and miss a range
// that landed since.
func TestLockDeletedTasksLocksOnMySQL(t *testing.T) {
	db, err := gorm.Open(mysql.New(mysql.Config{DSN: "u:p@tcp(127.0.0.1:1)/ragflow", SkipInitializeWithVersion: true}),
		&gorm.Config{DryRun: true, DisableAutomaticPing: true})
	if err != nil {
		t.Fatal(err)
	}
	var statements []string
	if err := db.Callback().Query().After("gorm:query").Register("test:sql", func(tx *gorm.DB) {
		statements = append(statements, tx.Statement.SQL.String())
	}); err != nil {
		t.Fatal(err)
	}
	if _, _, err := (&userDeletionData{}).lockDeletedTasks(context.Background(), db, "user-1", []string{"task-1", "task-2"}, nil); err != nil {
		t.Fatal(err)
	}
	if len(statements) != 1 {
		t.Fatalf("statements %q, want one", statements)
	}
	sql := statements[0]
	if !strings.HasSuffix(sql, "FOR UPDATE") || !strings.Contains(sql, "`id` IN (?,?)") && !strings.Contains(sql, "id IN (?,?)") ||
		strings.Contains(sql, "status =") {
		t.Fatalf("SQL %q; want every listed row read FOR UPDATE, unfiltered by status", sql)
	}

	statements = nil
	candidates := []entity.IngestionTask{{ID: "task-1", DocumentID: "doc-1"}, {ID: "task-2", DocumentID: "doc-2"}}
	if _, err := rangeLedgerDocuments(context.Background(), db, candidates, &clause.Locking{Strength: "SHARE"}); err != nil {
		t.Fatal(err)
	}
	if len(statements) != 1 || !strings.HasSuffix(statements[0], "FOR SHARE") || !strings.Contains(statements[0], "task_type = ?") {
		t.Fatalf("range-ledger SQL %q; want one read FOR SHARE", statements)
	}
}
