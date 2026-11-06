package dao

import (
	"testing"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/entity"
)

// vgPublished gives kb a published build whose snapshot is 1, so only a
// marker or a later completion makes it due.
func vgPublished(t *testing.T, db *gorm.DB, kb string) {
	t.Helper()
	vgArmEnd(t, db, kb, 1, VisualGraphEndedSuccess)
	if vgDue(t, db, kb) {
		t.Fatalf("%s is due right after a published build", kb)
	}
}

// TestIngestionTaskDeleteMarksTheVisualGraphDue pins VG design R2-2 (P22):
// the removal of a COMPLETED ingestion task writes its fork-profile
// dataset's due marker in the delete's transaction, so a completion removed
// before the sweep still makes the dataset due. kb-1 has a fork profile,
// kb-2 has none.
func TestIngestionTaskDeleteMarksTheVisualGraphDue(t *testing.T) {
	ctx := t.Context()
	t.Run("P22: a COMPLETED task removed before the sweep leaves the dataset due", func(t *testing.T) {
		db := vgLedgerDB(t)
		vgPublished(t, db, "kb-1")
		vgCompleted(t, db, "it-1", "kb-1", common.COMPLETED, 2)
		if !vgDue(t, db, "kb-1") {
			t.Fatal("the completion after the build does not make kb-1 due")
		}
		if _, err := NewIngestionTaskDAO().Delete(ctx, db, "it-1", nil); err != nil {
			t.Fatal(err)
		}
		if vgMarker(t, db, "kb-1") == nil || !vgDue(t, db, "kb-1") {
			t.Fatal("the removed completion took the dataset's due state with it")
		}
	})
	t.Run("a non-COMPLETED task writes no marker", func(t *testing.T) {
		for _, status := range []string{common.CREATED, common.SCHEDULED, common.STOPPED, common.FAILED} {
			t.Run(status, func(t *testing.T) {
				db := vgLedgerDB(t)
				vgPublished(t, db, "kb-1")
				vgCompleted(t, db, "it-1", "kb-1", status, 2)
				if _, err := NewIngestionTaskDAO().Delete(ctx, db, "it-1", nil); err != nil {
					t.Fatal(err)
				}
				if vgMarker(t, db, "kb-1") != nil {
					t.Fatalf("removing a %s task wrote the marker", status)
				}
			})
		}
	})
	t.Run("a dataset without a fork profile gets no marker", func(t *testing.T) {
		db := vgLedgerDB(t)
		vgCompleted(t, db, "it-2", "kb-2", common.COMPLETED, 2)
		if _, err := NewIngestionTaskDAO().Delete(ctx, db, "it-2", nil); err != nil {
			t.Fatal(err)
		}
		var n int64
		if err := db.Model(&entity.Task{}).Where("task_type = ?", VisualGraphDueTaskType).Count(&n).Error; err != nil || n != 0 {
			t.Fatalf("markers = %d, %v; want none", n, err)
		}
	})
	t.Run("a task that completes between the read and the delete is not removed", func(t *testing.T) {
		db := vgLedgerDB(t)
		vgCompleted(t, db, "it-1", "kb-1", common.SCHEDULED, 2)
		const name = "test:complete-ingestion-task-before-delete"
		if err := db.Callback().Delete().Before("gorm:delete").Register(name, func(tx *gorm.DB) {
			if tx.Statement.Table != (entity.IngestionTask{}).TableName() {
				return
			}
			if err := tx.Session(&gorm.Session{NewDB: true}).Model(&entity.IngestionTask{}).Where("id = ?", "it-1").
				Update("status", common.COMPLETED).Error; err != nil {
				tx.AddError(err)
			}
		}); err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { _ = db.Callback().Delete().Remove(name) })
		if _, err := NewIngestionTaskDAO().Delete(ctx, db, "it-1", nil); err == nil {
			t.Fatal("a task that completed during the delete was removed without its marker")
		}
		var n int64
		if err := db.Model(&entity.IngestionTask{}).Where("id = ?", "it-1").Count(&n).Error; err != nil || n != 1 {
			t.Fatalf("ingestion task rows = %d, %v; want kept", n, err)
		}
	})
	t.Run("a failed marker write keeps the task", func(t *testing.T) {
		db := vgLedgerDB(t)
		vgCompleted(t, db, "it-1", "kb-1", common.COMPLETED, 2)
		if err := db.Migrator().DropTable(&entity.ForkDatasetProfile{}); err != nil {
			t.Fatal(err)
		}
		if _, err := NewIngestionTaskDAO().Delete(ctx, db, "it-1", nil); err == nil {
			t.Fatal("the delete succeeded although its marker write failed")
		}
		var n int64
		if err := db.Model(&entity.IngestionTask{}).Where("id = ?", "it-1").Count(&n).Error; err != nil || n != 1 {
			t.Fatalf("ingestion task rows = %d, %v; want the delete rolled back", n, err)
		}
	})
}
