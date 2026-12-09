package service

import (
	"errors"
	"net/http"
	"net/http/httptest"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine/qdrant"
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
// rows 1-2: AsyncChat, ChatbotCompletion) admit the dialog's datasets without
// a fork-table read. Row 3, the channel completion, is a cell of
// TestChannelCompletionRefusesForkChatBeforeTheSession.
func TestChatGuardsOffForkModeReadNothing(t *testing.T) {
	forkOffChatDB(t)
	kbIDs := []string{"kb-fork"}
	for name, guard := range map[string]dao.ForkGuard{
		"AsyncChat (NewChatPipelineService)": NewChatPipelineService().forkGuard,
		"ChatbotCompletion (NewBotService)":  NewBotService(nil).forkGuard,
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
			Config: entity.ConnectorConfig{}, Status: string(entity.TaskStatusFail), TimeoutSecs: 60},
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

// Off fork mode the admin user delete (design §2 rows 24, 34, 39) takes no
// run lease (a busy one would refuse it), deletes no fork row, writes no
// visual-graph marker and never reaches the vision store, for a user whose
// dataset holds a fork profile (a state the startup check forbids then): no
// fork-table statement runs.
func TestDeleteUserOffForkModeTouchesNoForkTable(t *testing.T) {
	// p24Fixture: user-1 is a member of team, whose surviving datasets (one
	// with a fork profile and a COMPLETED task) the delete marks due in fork
	// mode; user-1 also owns own-kb, whose fork rows the delete removes in
	// fork mode.
	db := p24Fixture(t)
	for _, q := range [][]interface{}{
		{"INSERT INTO tenant (id, parser_ids) VALUES (?, ?)", "user-1", "general"},
		{"INSERT INTO user_tenant (id, user_id, tenant_id, role, invited_by) VALUES (?, ?, ?, ?, ?)", "owner", "user-1", "user-1", "owner", "user-1"},
		{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES (?, ?, ?, ?, ?, ?, ?)", "own-kb", "user-1", "Own", "embd", "me", "user-1", "general"},
		{"INSERT INTO document (id, kb_id, parser_id, parser_config, type, created_by, suffix) VALUES (?, ?, ?, ?, ?, ?, ?)", "own-doc", "own-kb", "naive", "{}", "pdf", "user-1", "pdf"},
		{"INSERT INTO fork_dataset_profile (kb_id, profile) VALUES (?, ?)", "own-kb", entity.ForkProfileV1},
	} {
		if err := db.Exec(q[0].(string), q[1:]...).Error; err != nil {
			t.Fatal(err)
		}
	}
	previous := forkrun.RunLocks
	forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return userDeleteRunLock{free: false}, nil }
	t.Cleanup(func() { forkrun.RunLocks = previous })
	var calls []string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls = append(calls, r.Method+" "+r.URL.Path)
		w.WriteHeader(http.StatusInternalServerError)
	}))
	t.Cleanup(server.Close)
	client, err := qdrant.NewClient(server.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
	service := newUserDelete()
	service.deleteEngine = &qdrantVisionDeletionEngine{client: client}
	service.deleteStorage = &deletionStorage{}
	if _, err := service.DeleteUser(t.Context(), "user@example.com"); err != nil {
		t.Fatalf("DeleteUser = %v; want upstream's delete", err)
	}
	if len(calls) != 0 {
		t.Fatalf("the vision store was reached off fork mode: %v", calls)
	}
}
