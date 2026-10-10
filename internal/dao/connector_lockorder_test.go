package dao

import (
	"testing"

	"ragflow/internal/dao/locktest"
	"ragflow/internal/entity"
)

// TestRebuildConnectorFollowsTheL18LockOrder pins rebase invariant L18's lock
// order in a connector rebuild (review_f_d_fix finding 1): the old documents'
// rows, the knowledgebase counters, then their fork configs. With the configs
// first, a rebuild racing a single document delete (document, knowledgebase,
// config) or a dataset delete waits on each other in a cycle on MySQL.
func TestRebuildConnectorFollowsTheL18LockOrder(t *testing.T) {
	db := setupForkSettingsDB(t)
	if err := db.AutoMigrate(&entity.Connector{}, &entity.SyncLogs{}, &entity.File{}, &entity.File2Document{}); err != nil {
		t.Fatal(err)
	}
	f := backfillFixture{db: db}
	f.kb(t, "kb-1", "general", "tenant-1", `{}`)
	f.doc(t, "doc-1", "kb-1")
	f.doc(t, "doc-2", "kb-1")
	for _, id := range []string{"doc-1", "doc-2"} {
		if err := db.Create(&entity.ForkDocumentConfig{DocID: id, KbID: "kb-1", ParserConfig: entity.JSONMap{}}).Error; err != nil {
			t.Fatal(err)
		}
	}
	connector := &entity.Connector{ID: "conn-1", TenantID: "tenant-1", Name: "c", Source: "rest_api", InputType: "poll",
		Config: entity.JSONMap{}, Status: string(entity.TaskStatusDone)}
	if err := db.Create(connector).Error; err != nil {
		t.Fatal(err)
	}
	var documents []*entity.Document
	if err := db.Where("kb_id = ?", "kb-1").Order("id").Find(&documents).Error; err != nil || len(documents) != 2 {
		t.Fatalf("documents = %d, %v", len(documents), err)
	}

	locks := locktest.Record(t, db)
	if _, _, err := NewConnectorDAO().RebuildConnector(t.Context(), db, connector, "kb-1", documents); err != nil {
		t.Fatal(err)
	}
	locks.AssertSequence(t, "document", "knowledgebase", "fork_document_config")
	for _, table := range []string{"document", "fork_document_config"} {
		var left int64
		if err := db.Table(table).Where("kb_id = ?", "kb-1").Count(&left).Error; err != nil || left != 0 {
			t.Fatalf("%s rows of the rebuilt documents = %d, %v; want 0", table, left, err)
		}
	}
}
