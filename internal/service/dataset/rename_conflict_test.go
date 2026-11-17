package dataset

import (
	"testing"

	mysqldriver "github.com/go-sql-driver/mysql"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/service"
)

// A rename whose folder update meets a lock conflict (MySQL 1213 or 1205: a
// dataset-file link holds the folder row before the knowledgebase row) rolls
// back and answers a conflict the caller can repeat, not a server error
// (handover unit 5, design note "Lock order").
func TestDatasetRenameAnswersConflictOnALockConflict(t *testing.T) {
	for _, number := range []uint16{1213, 1205} {
		t.Run(map[uint16]string{1213: "deadlock", 1205: "lock wait timeout"}[number], func(t *testing.T) {
			db := setupDatasetUpdateTestDB(t)
			pushServiceDB(t, db)
			insertDatasetUpdateKB(t, "kb-1", "tenant-1", "Original")
			insertRenameTestFolder(t, "root", "root", "tenant-1", "/", "")
			insertRenameTestFolder(t, "kb-root", "root", "tenant-1", ".knowledgebase", "knowledgebase")
			insertRenameTestFolder(t, "original", "kb-root", "tenant-1", "Original", "knowledgebase")
			conflict := func(tx *gorm.DB) {
				if tx.Statement.Table == "file" {
					_ = tx.AddError(&mysqldriver.MySQLError{Number: number, Message: "injected lock conflict"})
				}
			}
			if err := db.Callback().Update().Before("gorm:update").Register("test:lock-conflict", conflict); err != nil {
				t.Fatal(err)
			}
			t.Cleanup(func() { _ = db.Callback().Update().Remove("test:lock-conflict") })
			name := "Renamed"
			ctx := withDatasetTestContext(t.Context(), "tenant-1", "tenant-1")
			_, code, err := testDatasetUpdateService(t).UpdateDataset(ctx, "kb-1", service.UpdateDatasetRequest{Name: &name})
			if code != common.CodeConflict || err == nil {
				t.Fatalf("rename: code=%v err=%v; want a conflict", code, err)
			}
			kb, err := dao.NewKnowledgebaseDAO().GetByID(ctx, db, "kb-1")
			if err != nil || kb.Name != "Original" {
				t.Fatalf("knowledgebase did not roll back: %+v err=%v", kb, err)
			}
			var folder entity.File
			if err := db.Where("id = ?", "original").Take(&folder).Error; err != nil || folder.Name != "Original" {
				t.Fatalf("folder did not roll back: %+v err=%v", folder, err)
			}
		})
	}
}
