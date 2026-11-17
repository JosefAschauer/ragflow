package admin

import (
	"net/http"
	"net/http/httptest"
	"testing"

	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/ingestion/forkrun"
)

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
	service := NewService()
	service.deleteEngine = &qdrantVisionDeletionEngine{client: client}
	service.deleteStorage = &deletionStorage{}
	if _, err := service.DeleteUser(t.Context(), "user@example.com"); err != nil {
		t.Fatalf("DeleteUser = %v; want upstream's delete", err)
	}
	if len(calls) != 0 {
		t.Fatalf("the vision store was reached off fork mode: %v", calls)
	}
}
