package service

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
)

// x8Call is one engine call a user delete made: who made it (the router "R"
// or the compile-store view "V"), the verb, the dataset it named, the
// condition of a delete, and whether the dataset's knowledgebase row and fork
// profile row existed at that moment.
type x8Call struct {
	who, verb, dataset string
	cond               map[string]interface{}
	kbRow, profileRow  bool
}

type x8Log struct{ calls []x8Call }

func (l *x8Log) record(who, verb, dataset string, cond map[string]interface{}) {
	var kbs, profiles int64
	dao.DB.Model(&entity.Knowledgebase{}).Where("id = ?", dataset).Count(&kbs)
	dao.DB.Model(&entity.ForkDatasetProfile{}).Where("kb_id = ?", dataset).Count(&profiles)
	l.calls = append(l.calls, x8Call{who: who, verb: verb, dataset: dataset, cond: cond, kbRow: kbs == 1, profileRow: profiles == 1})
}

// of returns the calls of one handle and verb, in order.
func (l *x8Log) of(who, verb string) []x8Call {
	var out []x8Call
	for _, c := range l.calls {
		if c.who == who && c.verb == verb {
			out = append(out, c)
		}
	}
	return out
}

// x8Router stands for the router: of the given engine type, its existence
// answer fixed.
type x8Router struct {
	deletionEngine
	log    *x8Log
	typ    string
	exists bool
}

func (e *x8Router) GetType() string { return e.typ }
func (e *x8Router) DropChunkStore(_ context.Context, _, datasetID string) error {
	e.log.record("R", "drop", datasetID, nil)
	return nil
}
func (e *x8Router) ChunkStoreExists(context.Context, string, string) (bool, error) {
	return e.exists, nil
}
func (e *x8Router) DeleteChunks(_ context.Context, cond map[string]interface{}, _, datasetID string) (int64, error) {
	e.log.record("R", "delete", datasetID, cond)
	return 1, nil
}

// x8View stands for the compile-store view, a handle distinct from the router.
type x8View struct {
	deletionEngine
	log     *x8Log
	dropErr error
}

func (e *x8View) GetType() string { return "qdrant" }
func (e *x8View) DropChunkStore(_ context.Context, _, datasetID string) error {
	e.log.record("V", "drop", datasetID, nil)
	return e.dropErr
}
func (e *x8View) DeleteChunks(_ context.Context, cond map[string]interface{}, _, datasetID string) (int64, error) {
	e.log.record("V", "delete", datasetID, cond)
	return 1, nil
}

// x8Seed seeds the user: an own fork dataset and an own upstream dataset, and
// a document in a fork dataset of another owner that survives the delete
// (with that owner's own document beside it).
func x8Seed(t *testing.T) {
	t.Helper()
	// The fork run guard (leases, purge) is not under test and the engines
	// are doubles that never read a profile; the profile rows are only read
	// back by the doubles' call records.
	forkmodetest.Off(t)
	db := setupUserDeletionDB(t)
	for _, q := range [][]interface{}{
		{"INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", "user-1", "user@example.com", "User", "0", "1", "0"},
		{"INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", "user-2", "other@example.com", "Other", "1", "1", "0"},
		{"INSERT INTO tenant (id, parser_ids) VALUES (?, ?)", "user-1", "general"},
		{"INSERT INTO user_tenant (id, user_id, tenant_id, role, invited_by) VALUES (?, ?, ?, ?, ?)", "owner", "user-1", "user-1", "owner", "user-1"},
		{"INSERT INTO user_tenant (id, user_id, tenant_id, role, invited_by) VALUES (?, ?, ?, ?, ?)", "joined", "user-1", "team", "normal", "user-2"},
		{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES (?, ?, ?, ?, ?, ?, ?)", "own-fork-kb", "user-1", "OwnFork", "embd", "me", "user-1", "general"},
		{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES (?, ?, ?, ?, ?, ?, ?)", "own-up-kb", "user-1", "OwnUp", "embd", "me", "user-1", "general"},
		{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id) VALUES (?, ?, ?, ?, ?, ?, ?)", "team-kb", "team", "Team", "embd", "team", "user-2", "general"},
		{"INSERT INTO fork_dataset_profile (kb_id, profile) VALUES (?, ?)", "own-fork-kb", entity.ForkProfileV1},
		{"INSERT INTO fork_dataset_profile (kb_id, profile) VALUES (?, ?)", "team-kb", entity.ForkProfileV1},
		{"INSERT INTO document (id, kb_id, parser_id, parser_config, type, created_by, suffix) VALUES (?, ?, ?, ?, ?, ?, ?)", "joined-doc", "team-kb", "general", "{}", "pdf", "user-1", "pdf"},
		{"INSERT INTO document (id, kb_id, parser_id, parser_config, type, created_by, suffix) VALUES (?, ?, ?, ?, ?, ?, ?)", "other-doc", "team-kb", "general", "{}", "pdf", "user-2", "pdf"},
	} {
		if err := db.Exec(q[0].(string), q[1:]...).Error; err != nil {
			t.Fatal(err)
		}
	}
}

// x8Run deletes the seeded user on the router, with compileStoreOf answering
// view for the router and counting its calls.
func x8Run(t *testing.T, router *x8Router, view engine.DocEngine) (calls int, err error) {
	t.Helper()
	previous := compileStoreOf
	compileStoreOf = func(e engine.DocEngine) engine.DocEngine {
		calls++
		if e == engine.DocEngine(router) {
			return view
		}
		return e
	}
	t.Cleanup(func() { compileStoreOf = previous })
	service := newUserDelete()
	service.deleteEngine = router
	service.deleteStorage = &deletionStorage{}
	_, err = service.DeleteUser(t.Context(), "user@example.com")
	return calls, err
}

func x8Datasets() []string { return []string{"own-fork-kb", "own-up-kb"} }

// X8P84u: the pre-stage drops each dataset's compile store on the view, after
// the router's drop and while the dataset's rows (profile row included) still
// exist; the post-commit drop stays the router's.
func TestRC650X8P84u_PreStageDropsEachCompileStore(t *testing.T) {
	x8Seed(t)
	log := &x8Log{}
	router := &x8Router{log: log, typ: "qdrant", exists: false}
	if _, err := x8Run(t, router, &x8View{log: log}); err != nil {
		t.Fatalf("DeleteUser: %v", err)
	}
	for _, ds := range x8Datasets() {
		var views []x8Call
		for _, c := range log.of("V", "drop") {
			if c.dataset == ds {
				views = append(views, c)
			}
		}
		if len(views) != 1 || !views[0].kbRow || (ds == "own-fork-kb" && !views[0].profileRow) {
			t.Fatalf("view drops of %s: %+v; want one, with the dataset's rows still there", ds, views)
		}
		first := slices.IndexFunc(log.calls, func(c x8Call) bool { return c.who == "R" && c.verb == "drop" && c.dataset == ds })
		second := slices.IndexFunc(log.calls, func(c x8Call) bool { return c.who == "V" && c.verb == "drop" && c.dataset == ds })
		if first < 0 || second < 0 || first > second || !log.calls[first].kbRow {
			t.Fatalf("calls %+v; want the router's drop of %s before the view's, before the commit", log.calls, ds)
		}
	}
}

// X8P84e: a failed pre-stage drop on the view fails the delete with the user's
// and the datasets' rows in place.
func TestRC650X8P84e_PreStageViewDropFailureKeepsTheRows(t *testing.T) {
	x8Seed(t)
	log := &x8Log{}
	viewErr := errors.New("view drop failed")
	router := &x8Router{log: log, typ: "qdrant"}
	if _, err := x8Run(t, router, &x8View{log: log, dropErr: viewErr}); !errors.Is(err, viewErr) {
		t.Fatalf("err = %v; want the view's drop failure wrapped", err)
	}
	var users, kbs int64
	dao.DB.Model(&entity.User{}).Where("id = ?", "user-1").Count(&users)
	dao.DB.Model(&entity.Knowledgebase{}).Where("id IN ?", x8Datasets()).Count(&kbs)
	if users != 1 || kbs != 2 {
		t.Fatalf("rows after the failed drop: user %d, datasets %d; want 1, 2", users, kbs)
	}
}

// docIDDeletes returns the {doc_id} conditions of a handle's deletes.
func docIDDeletes(l *x8Log, who string) []string {
	var out []string
	for _, c := range l.of(who, "delete") {
		if ids, ok := c.cond["doc_id"]; ok {
			out = append(out, fmt.Sprint(ids))
		}
	}
	return out
}

// X8P85u: a document of the user in a surviving fork dataset leaves the
// dataset's compile store though the router answers that no store exists (its
// answer is about the tenant collection); the router gets no delete.
func TestRC650X8P85u_SurvivingDocumentLeavesTheCompileStore(t *testing.T) {
	x8Seed(t)
	log := &x8Log{}
	router := &x8Router{log: log, typ: "qdrant", exists: false}
	if _, err := x8Run(t, router, &x8View{log: log}); err != nil {
		t.Fatalf("DeleteUser: %v", err)
	}
	if got := docIDDeletes(log, "V"); !slices.Equal(got, []string{"[joined-doc]"}) {
		t.Errorf("view {doc_id} deletes = %v; want one, with exactly the user's document", got)
	}
	if got := docIDDeletes(log, "R"); len(got) != 0 {
		t.Errorf("router {doc_id} deletes = %v; want none (it answered that no store exists)", got)
	}
}

// X8P89s: another engine type has no compile store: the view is not asked for
// and the router's calls are the ones made before.
func TestRC650X8P89s_NonQdrantEngineKeepsItsCalls(t *testing.T) {
	x8Seed(t)
	log := &x8Log{}
	router := &x8Router{log: log, typ: "elasticsearch", exists: true}
	calls, err := x8Run(t, router, &x8View{log: log})
	if err != nil {
		t.Fatalf("DeleteUser: %v", err)
	}
	if calls != 0 {
		t.Errorf("compileStoreOf called %d times; want 0", calls)
	}
	if len(log.of("V", "drop"))+len(log.of("V", "delete")) != 0 {
		t.Errorf("calls %+v; the view must not be reached", log.calls)
	}
	if got := docIDDeletes(log, "R"); !slices.Equal(got, []string{"[joined-doc]"}) {
		t.Errorf("router {doc_id} deletes = %v; want the surviving document's, as before", got)
	}
}

// X8P88s: where the view is the router itself (the default on a fake), each
// dataset is dropped once before the commit and each surviving batch deleted
// once.
func TestRC650X8P88s_SameHandleIsCalledOnce(t *testing.T) {
	x8Seed(t)
	log := &x8Log{}
	router := &x8Router{log: log, typ: "qdrant", exists: true}
	if _, err := x8Run(t, router, router); err != nil {
		t.Fatalf("DeleteUser: %v", err)
	}
	for _, ds := range x8Datasets() {
		pre := 0
		for _, c := range log.of("R", "drop") {
			if c.dataset == ds && c.kbRow {
				pre++
			}
		}
		if pre != 1 {
			t.Errorf("drops of %s before the commit = %d; want 1", ds, pre)
		}
	}
	if got := docIDDeletes(log, "R"); !slices.Equal(got, []string{"[joined-doc]"}) {
		t.Errorf("{doc_id} deletes = %v; want one", got)
	}
}
