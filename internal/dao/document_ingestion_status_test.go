package dao

import (
	"errors"
	"strings"
	"testing"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/entity"
)

// DocumentIngestionStatus applies the document list's status expression and
// newest-task join to one document (WP9 U11f, D30): the task's status and
// pipeline_log_id (a reparse's RUNNING task wins over run '3'); the legacy run
// column only without a task; a document without a file link still has a
// status (existence is the row's); an absent row is ErrRecordNotFound.
func TestDocumentIngestionStatus(t *testing.T) {
	db := setupDocumentTestDB(t)
	if err := db.AutoMigrate(&entity.File{}, &entity.File2Document{}, &entity.IngestionTask{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("ALTER TABLE document ADD COLUMN run TEXT").Error; err != nil {
		t.Fatal(err)
	}
	logID := func(s string) *string { return &s }
	for _, doc := range []struct {
		id, run string
		tasks   []entity.IngestionTask
	}{
		{id: "doc-done", tasks: []entity.IngestionTask{{ID: "t-done", Status: common.COMPLETED, PipelineLogID: logID("log-1")}}},
		{id: "doc-reparsing", run: "3", tasks: []entity.IngestionTask{{ID: "t-new", Status: common.RUNNING, PipelineLogID: logID("log-new")}}},
		{id: "doc-legacy-done", run: "3"},
		{id: "doc-legacy-running", run: "1"},
		{id: "doc-no-log", tasks: []entity.IngestionTask{{ID: "t-nolog", Status: common.COMPLETED}}},
		{id: "doc-task-wins", run: "3", tasks: []entity.IngestionTask{{ID: "t-wins", Status: common.FAILED, PipelineLogID: logID("log-f")}}},
	} {
		if err := db.Create(&entity.Document{ID: doc.id, KbID: "kb1", ParserConfig: entity.JSONMap{}}).Error; err != nil {
			t.Fatal(err)
		}
		if doc.run != "" {
			if err := db.Table("document").Where("id = ?", doc.id).UpdateColumn("run", doc.run).Error; err != nil {
				t.Fatal(err)
			}
		}
		for _, task := range doc.tasks {
			task.DocumentID = doc.id
			if err := db.Create(&task).Error; err != nil {
				t.Fatal(err)
			}
		}
	}
	dao := NewDocumentDAO()
	for _, want := range []struct {
		id, status string
		log        *string
	}{
		{"doc-done", common.COMPLETED, logID("log-1")},
		{"doc-reparsing", common.RUNNING, logID("log-new")},
		{"doc-legacy-done", common.COMPLETED, nil},
		{"doc-legacy-running", common.RUNNING, nil},
		{"doc-no-log", common.COMPLETED, nil},
		{"doc-task-wins", common.FAILED, logID("log-f")},
	} {
		status, log, err := dao.DocumentIngestionStatus(t.Context(), db, want.id)
		if err != nil || status != want.status || (log == nil) != (want.log == nil) || (log != nil && *log != *want.log) {
			t.Errorf("%s: %q %v %v, want %q %v", want.id, status, derefLog(log), err, want.status, derefLog(want.log))
		}
	}
	if _, _, err := dao.DocumentIngestionStatus(t.Context(), db, "doc-absent"); !errors.Is(err, gorm.ErrRecordNotFound) {
		t.Errorf("absent document: %v", err)
	}
	// The SQL the helper runs binds the id (never a raw condition) and joins
	// only the newest task.
	var sql string
	var vars []any
	if err := db.Callback().Row().After("gorm:row").Register("capture_status_sql", func(tx *gorm.DB) {
		sql, vars = tx.Statement.SQL.String(), tx.Statement.Vars
	}); err != nil {
		t.Fatal(err)
	}
	if _, _, err := dao.DocumentIngestionStatus(t.Context(), db, "doc-done"); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(sql, "WHERE document.id = ?") || len(vars) == 0 || vars[0] != "doc-done" ||
		!strings.Contains(sql, "newer_ingestion_task") {
		t.Errorf("sql %s %v", sql, vars)
	}
	t.Log(sql, vars)
}

func derefLog(s *string) string {
	if s == nil {
		return "<nil>"
	}
	return *s
}
