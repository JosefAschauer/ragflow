package service

import (
	"errors"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/ingestion/forkrun"
)

// forkOffChatDB is forkChatDB with the fork tables, a profile on the chat's
// dataset (the state the startup check forbids off fork mode) and the
// fork-table tripwire armed, fork mode off.
func forkOffChatDB(t *testing.T) {
	t.Helper()
	db := forkChatDB(t)
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}, &entity.ForkDocumentConfig{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-fork", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
}

// Off fork mode the chat guards the real constructors install (design §2
// rows 1-3: AsyncChat, ChatbotCompletion through its pipeline, the channel
// message) admit the dialog's datasets without a fork-table read.
func TestChatGuardsOffForkModeReadNothing(t *testing.T) {
	forkOffChatDB(t)
	kbIDs := []string{"kb-fork"}
	for name, guard := range map[string]dao.ForkGuard{
		"AsyncChat (NewChatPipelineService)":         NewChatPipelineService().forkGuard,
		"ChatbotCompletion (NewBotService pipeline)": NewBotService(nil).pipeline.forkGuard,
		"channel message (NewChatChannelService)":    NewChatChannelService().forkGuard,
	} {
		if err := guard(t.Context(), nil, kbIDs); err != nil {
			t.Errorf("%s: guard = %v; want nil", name, err)
		}
	}
}

// Off fork mode the chat route (design §2 row 12) takes the upstream path
// without reading the datasets, through an injected reader or the database.
func TestForkRouteOffForkModeReadsNothing(t *testing.T) {
	forkOffChatDB(t)
	reader := &fakeForkKBs{rows: []route.Knowledgebase{forkRow("kb-fork", "tenant-1", true, "{}")}}
	for name, s := range map[string]*ChatSessionService{
		"injected reader": {forkKBs: reader},
		"database reader": {},
	} {
		rows, fork, err := s.forkRoute(t.Context(), forkDialog(), true)
		if rows != nil || fork || err != nil {
			t.Errorf("%s: forkRoute = %v, %v, %v; want the upstream path", name, rows, fork, err)
		}
	}
	if len(reader.calls) != 0 {
		t.Errorf("the reader was called %d times off fork mode", len(reader.calls))
	}
}

// Off fork mode a connector rebuild (design §2 row 21) takes no run lease and
// purges nothing for a dataset holding a fork profile: the visual-graph fence
// held elsewhere would refuse the fork purge.
func TestRebuildConnectorOffForkModeTakesNoLease(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	if err := db.AutoMigrate(&entity.Connector{}, &entity.Connector2Kb{}, &entity.SyncLogs{}, &entity.ForkObjectInventory{}, &entity.ForkDocumentConfig{}); err != nil {
		t.Fatalf("migrate connector tables: %v", err)
	}
	for _, row := range []any{
		&entity.Connector{ID: "conn-1", TenantID: "user-1", Name: "conn-1", Source: "gmail", InputType: "poll",
			Config: entity.JSONMap{}, Status: string(entity.TaskStatusFail), TimeoutSecs: 60},
		&entity.Knowledgebase{ID: "kb-1", TenantID: "user-1", Name: "kb-1", CreatedBy: "user-1", EmbdID: "embd",
			Permission: string(entity.TenantPermissionMe), Status: sptr(string(entity.StatusValid))},
		&entity.UserTenant{ID: "ut-owner", UserID: "user-1", TenantID: "user-1", Role: "owner", Status: sptr(string(entity.StatusValid))},
		&entity.Connector2Kb{ID: "conn-1-kb-1", ConnectorID: "conn-1", KbID: "kb-1", AutoParse: "1"},
		&entity.SyncLogs{ID: "done-sync", ConnectorID: "conn-1", KbID: "kb-1", TaskType: dao.TaskTypeSync, Status: string(entity.TaskStatusDone)},
		&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1},
		&entity.Document{ID: "doc-1", KbID: "kb-1", ParserID: "naive", ParserConfig: entity.JSONMap{}, CreatedBy: "user-1",
			SourceType: "gmail/conn-1", Suffix: ".eml", Status: sptr("1")},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatalf("insert %T: %v", row, err)
		}
	}
	publisher := &fakeSyncerTaskPublisher{}
	store := &fakeSyncCheckpointLoader{}
	previousPublisher, previousDeleter := getSyncerTaskPublisher, getSyncCheckpointDeleter
	getSyncerTaskPublisher = func() (syncTaskPublisher, bool) { return publisher, true }
	getSyncCheckpointDeleter = func() (syncCheckpointDeleter, bool) { return store, true }
	runLocks, purgers, fences := forkrun.RunLocks, forkrun.Purgers, forkrun.VGFenceLocks
	t.Cleanup(func() {
		getSyncerTaskPublisher, getSyncCheckpointDeleter = previousPublisher, previousDeleter
		forkrun.RunLocks, forkrun.Purgers, forkrun.VGFenceLocks = runLocks, purgers, fences
	})
	forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return heldVGFenceLock{}, nil }
	forkrun.Purgers = func() (forkrun.Purger, error) {
		return forkrun.EnginePurger{DB: db, Engine: fakeChatDocEngine{}}, nil
	}
	forkrun.VGFenceLocks = func(string, string) (forkrun.Lock, error) { return heldVGFenceLock{}, nil }
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
	ok, code, err := NewConnectorService().RebuildConnector(serviceTestContext(t, "user-1", "user-1"), "conn-1", "kb-1")
	if errors.Is(err, forkrun.ErrLeaseUnavailable) || !ok || code != common.CodeSuccess {
		t.Fatalf("RebuildConnector = %v, %v, %v; want upstream's rebuild", ok, code, err)
	}
}
