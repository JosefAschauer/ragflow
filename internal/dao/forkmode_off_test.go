package dao

import (
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"

	"gorm.io/gorm"
)

// The startup check (fork predicate design D2): fork mode off over a
// database with a fork profile refuses, naming the count and both knobs;
// off without profiles starts; fork mode on starts without a read.
func TestCheckForkProfiles(t *testing.T) {
	ctx := t.Context()
	t.Run("off with a profile refuses", func(t *testing.T) {
		db := vgLedgerDB(t)
		forkmodetest.Off(t)
		err := CheckForkProfiles(ctx, db, "elasticsearch")
		if err == nil {
			t.Fatal("fork mode off over a fork profile started")
		}
		for _, want := range []string{`"elasticsearch"`, "holds 1 row(s)", "doc_engine: qdrant", "DOC_ENGINE=qdrant", "stops the whole stack", "app stopped"} {
			if !strings.Contains(err.Error(), want) {
				t.Errorf("refusal %q does not name %q", err, want)
			}
		}
	})
	t.Run("off without profiles starts", func(t *testing.T) {
		db := setupTaskTestDB(t)
		if err := db.AutoMigrate(&entity.ForkDatasetProfile{}); err != nil {
			t.Fatal(err)
		}
		forkmodetest.Off(t)
		if err := CheckForkProfiles(ctx, db, "elasticsearch"); err != nil {
			t.Fatalf("empty profile table = %v; want a start", err)
		}
	})
	t.Run("on with profiles starts without a read", func(t *testing.T) {
		db := vgLedgerDB(t)
		forkmodetest.On(t)
		var statements int
		if err := db.Callback().Query().Before("gorm:query").Register("test:count", func(*gorm.DB) { statements++ }); err != nil {
			t.Fatal(err)
		}
		if err := CheckForkProfiles(ctx, db, "qdrant"); err != nil || statements != 0 {
			t.Fatalf("fork mode on = %v after %d statements; want a start and no read", err, statements)
		}
	})
}

// Off fork mode a removed COMPLETED ingestion task (design §2 row 32) reads
// no fork profile and writes no visual-graph marker.
func TestIngestionTaskDeleteOffForkModeReadsNoProfile(t *testing.T) {
	db := vgLedgerDB(t)
	vgCompleted(t, db, "it-1", "kb-1", common.COMPLETED, 2)
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
	if _, err := NewIngestionTaskDAO().Delete(t.Context(), db, "it-1", nil); err != nil {
		t.Fatal(err)
	}
	if vgMarker(t, db, "kb-1") != nil {
		t.Fatal("fork mode off wrote the visual-graph marker")
	}
}

// Off fork mode a connector rebuild (design §2 row 31) deletes no fork
// document config.
func TestRebuildConnectorOffForkModeTouchesNoForkTable(t *testing.T) {
	db := setupForkSettingsDB(t)
	if err := db.AutoMigrate(&entity.Connector{}, &entity.SyncLogs{}, &entity.File{}, &entity.File2Document{}); err != nil {
		t.Fatal(err)
	}
	f := backfillFixture{db: db}
	f.kb(t, "kb-b", "general", "tenant-1", `{}`)
	f.doc(t, "b-own", "kb-b")
	connector := &entity.Connector{ID: "conn-1", TenantID: "tenant-1", Name: "c", Source: "rest_api", InputType: "poll",
		Config: entity.ConnectorConfig{}, Status: string(entity.TaskStatusDone)}
	if err := db.Create(connector).Error; err != nil {
		t.Fatal(err)
	}
	var documents []*entity.Document
	if err := db.Where("kb_id = ?", "kb-b").Find(&documents).Error; err != nil || len(documents) != 1 {
		t.Fatalf("documents = %d, %v", len(documents), err)
	}
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
	if _, _, err := NewConnectorDAO().RebuildConnector(t.Context(), db, connector, "kb-b", documents); err != nil {
		t.Fatal(err)
	}
}
