package dao

import (
	"testing"

	"ragflow/internal/dao/locktest"
	"ragflow/internal/entity"
)

// TestRebuildConnectorFollowsTheLockOrder pins rebase invariant L18's lock
// order in a connector rebuild (review_f_d_fix finding 1, lock-order design
// P4): the old documents' rows, the knowledgebase counters, their fork
// configs, then their task rows. With the configs first, a rebuild racing a
// single document delete (document, knowledgebase, config) or a dataset
// delete waits on each other in a cycle on MySQL.
func TestRebuildConnectorFollowsTheLockOrder(t *testing.T) {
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
	if err := db.Exec("INSERT INTO task (id, doc_id, task_type) VALUES (?, ?, ?)", "range-1", "doc-1", "").Error; err != nil {
		t.Fatal(err)
	}
	connector := &entity.Connector{ID: "conn-1", TenantID: "tenant-1", Name: "c", Source: "rest_api", InputType: "poll",
		Config: entity.ConnectorConfig{}, Status: string(entity.TaskStatusDone)}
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
	locks.AssertSequence(t, "document", "knowledgebase", "fork_document_config", "task")
	var tasks int64
	if err := db.Table("task").Where("doc_id = ?", "doc-1").Count(&tasks).Error; err != nil || tasks != 0 {
		t.Fatalf("task rows of the rebuilt documents = %d, %v; want 0", tasks, err)
	}
	for _, table := range []string{"document", "fork_document_config"} {
		var left int64
		if err := db.Table(table).Where("kb_id = ?", "kb-1").Count(&left).Error; err != nil || left != 0 {
			t.Fatalf("%s rows of the rebuilt documents = %d, %v; want 0", table, left, err)
		}
	}
}

// TestRebuildConnectorDecrementsOnlyTheDocumentsItDeletes pins review_round9's
// note: a single delete of one of the old documents, committed between the
// service's read and the rebuild, already decremented the knowledgebase
// counters for it, so the rebuild decrements only for the rows it deletes.
func TestRebuildConnectorDecrementsOnlyTheDocumentsItDeletes(t *testing.T) {
	db := setupForkSettingsDB(t)
	if err := db.AutoMigrate(&entity.Connector{}, &entity.SyncLogs{}, &entity.File{}, &entity.File2Document{}); err != nil {
		t.Fatal(err)
	}
	f := backfillFixture{db: db}
	f.kb(t, "kb-1", "general", "tenant-1", `{}`)
	f.doc(t, "doc-1", "kb-1")
	f.doc(t, "doc-2", "kb-1")
	counts := map[string][2]int64{"doc-1": {10, 1}, "doc-2": {200, 20}}
	for id, c := range counts {
		if err := db.Model(&entity.Document{}).Where("id = ?", id).
			Updates(map[string]interface{}{"token_num": c[0], "chunk_num": c[1]}).Error; err != nil {
			t.Fatal(err)
		}
	}
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-1").
		Updates(map[string]interface{}{"doc_num": 2, "token_num": 210, "chunk_num": 21}).Error; err != nil {
		t.Fatal(err)
	}
	connector := &entity.Connector{ID: "conn-1", TenantID: "tenant-1", Name: "c", Source: "rest_api", InputType: "poll",
		Config: entity.ConnectorConfig{}, Status: string(entity.TaskStatusDone)}
	if err := db.Create(connector).Error; err != nil {
		t.Fatal(err)
	}
	var documents []*entity.Document
	if err := db.Where("kb_id = ?", "kb-1").Order("id").Find(&documents).Error; err != nil || len(documents) != 2 {
		t.Fatalf("documents = %d, %v", len(documents), err)
	}

	// The concurrent single delete of doc-2, with its counters.
	if err := db.Where("id = ?", "doc-2").Delete(&entity.Document{}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-1").Updates(map[string]interface{}{
		"doc_num": 1, "token_num": 10, "chunk_num": 1}).Error; err != nil {
		t.Fatal(err)
	}

	locks := locktest.Record(t, db)
	if _, _, err := NewConnectorDAO().RebuildConnector(t.Context(), db, connector, "kb-1", documents); err != nil {
		t.Fatal(err)
	}
	locks.AssertSequence(t, "document", "knowledgebase", "fork_document_config", "task")
	var kb entity.Knowledgebase
	if err := db.Where("id = ?", "kb-1").Take(&kb).Error; err != nil {
		t.Fatal(err)
	}
	if kb.DocNum != 0 || kb.TokenNum != 0 || kb.ChunkNum != 0 {
		t.Fatalf("counters after the rebuild = doc %d, token %d, chunk %d; want 0, 0, 0", kb.DocNum, kb.TokenNum, kb.ChunkNum)
	}
}
