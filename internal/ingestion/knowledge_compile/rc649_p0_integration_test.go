//go:build integration

package knowledge_compile

import (
	"context"
	"slices"
	"sort"
	"testing"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/service/nav"
	"ragflow/internal/service/nlp"
)

// P0, the RC-649 red reproduction (rc649_fix_design_20261211.md §2.0): a
// dataset's stale inflight entry (claimed, never acked) is retried after newer
// events and out of order, and its replayed doc_deleted removes the document's
// fresh rows.
//
// Two real services in one run (tier deviation R2-9, recorded in the design):
// the production MySQL scheduler (newScheduler: its SQL and its row locks) on
// the throwaway database of docker/go-lab-mysql-it.sh, and the lab's qdrant-go
// through the router rc644Setup builds (in-memory sqlite holding the
// knowledgebase row; the consumer's WithStorage gets that same sqlite handle,
// so the warn-only dataset-log writes find no table and are skipped).
//
// Deviation from §2.0: the design names RAGFLOW_TEST_MYSQL_DSN, which the
// mysql runner does not set (a test reading it skips and prints ok). MySQL is
// opened with mysqltest.Open, which reads FORKQUERY_TEST_MYSQL_DSN and
// FORKQUERY_TEST_MYSQL_DB as the runner exports them, and drops every table of
// that database first. Qdrant comes from U7IT_QDRANT_URL and U7IT_RUN.
//
// Neither runner sets both pairs, and a missing pair skips the test (go test
// still prints ok). Run it through the mysql runner with the Qdrant pair added,
// the endpoint being qdrant-go's address on ragflow-go-lab_qdrant-go-private
// (never localhost:6333, production's Qdrant) and the run id fresh
// (^[a-z0-9]{8,24}$):
//
//	BUILDER_EXTRA="-e U7IT_QDRANT_URL=http://<qdrant-go IP>:6333 -e U7IT_RUN=<run id>" \
//	  bash docker/go-lab-mysql-it.sh -v \
//	  -run '^(TestRC649P0aStaleInflightRetriedFirstInOrder|TestRC649P0bReplayedDeleteKeepsFreshRows|TestRC649P0cRetriedDeleteCompletesAndKeepsFreshRows)$' \
//	  ./internal/ingestion/knowledge_compile/
//
// Evidence is the -v line "--- PASS" or "--- FAIL" of each test; a SKIP or a
// bare ok is no evidence. Afterwards list the collections on that network and
// delete only leftovers named chunks_ragflow_u7it<run id>_*.
//
// The nav service is the production type (nlp.NewNavService), reaching the
// store through engine.Get(), which InstallForIntegration sets.
//
// Status: all three were red on the post-RC-644 base. P0a passes since U2,
// P0c since U1 (the consumer no longer deletes document rows). P0b is
// base-only evidence (§2.0): it passes since U2 without exercising the
// consumer.

const (
	rc649Lease = time.Second
	rc649Doc   = "d1"
)

type rc649Env struct {
	*rc644Env
	sql   *gorm.DB
	sched *mysqlScheduler
}

func rc649Setup(t *testing.T, kb string) *rc649Env {
	t.Helper()
	store := rc644Setup(t, kb)
	db := mysqltest.Open(t, "rc649p0", "")
	models := []interface{}{&entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{}, &entity.KnowledgeCompileInflight{}}
	if err := db.AutoMigrate(models...); err != nil {
		t.Fatalf("fixture: migrate the scheduling tables: %v", err)
	}
	seedKnowledgebases(t, db, kb)
	t.Cleanup(engine.InstallForIntegration(store.eng))
	previous := nav.GetNavService()
	nav.SetNavService(nlp.NewNavService(nil))
	t.Cleanup(func() { nav.SetNavService(previous) })
	return &rc649Env{rc644Env: store, sql: db, sched: newScheduler(db, nil, "rc649-worker", rc649Lease)}
}

func (e *rc649Env) consumer() *Consumer {
	return NewConsumer(e.sched, WithStorage(e.eng, e.db))
}

func (e *rc649Env) publish(event EventType) {
	e.t.Helper()
	if err := e.sched.Publish(context.Background(), e.tenant, e.kb, rc649Doc, string(event), []string{"wiki"}, nil); err != nil {
		e.t.Fatalf("fixture: publish %s: %v", event, err)
	}
}

func (e *rc649Env) claimFixture(cr ClaimResult, ok bool, err error, what string) ClaimResult {
	e.t.Helper()
	if err != nil || !ok || cr.DatasetID != e.kb || cr.Token == "" {
		e.t.Fatalf("fixture: %s = %+v, ok %v, err %v; want a claim of %s", what, cr, ok, err, e.kb)
	}
	return cr
}

// step1 publishes (d1, doc_deleted) and claims it; the worker does nothing more.
func (e *rc649Env) step1() {
	e.t.Helper()
	e.publish(EventTypeDeleted)
	cr, ok, err := e.sched.Claim(context.Background(), e.kb)
	e.claimFixture(cr, ok, err, "Claim (step 1)")
}

// step2 writes d1's fresh rows (two source chunks without compile_kwd and one
// hidden document-level wiki row) and returns their sorted ids.
func (e *rc649Env) step2() []string {
	e.t.Helper()
	vec := common.VectorColumnName(rc644Dim)
	rows := []map[string]interface{}{
		{"id": "rc649_src_1", "doc_id": rc649Doc, "kb_id": e.kb, "available_int": 1,
			"content_with_weight": "first source chunk", vec: rc644Vector(1)},
		{"id": "rc649_src_2", "doc_id": rc649Doc, "kb_id": e.kb, "available_int": 1,
			"content_with_weight": "second source chunk", vec: rc644Vector(2)},
		{"id": "rc649_wiki_doc", "doc_id": rc649Doc, "kb_id": e.kb, "available_int": 0,
			"compile_kwd": "wiki", "scope_kwd": "doc", "content_with_weight": "# Alpha\n\nBody", vec: rc644Vector(3)},
	}
	if _, err := e.eng.InsertChunks(context.Background(), rows, e.base, e.kb, ""); err != nil {
		e.t.Fatalf("fixture: write d1's rows: %v", err)
	}
	ids := e.docRowIDs()
	if len(ids) != len(rows) {
		e.t.Fatalf("fixture: d1's rows after the write = %v, want %d", ids, len(rows))
	}
	return ids
}

// docRowIDs is every row id with doc_id=d1, hidden rows included, sorted.
func (e *rc649Env) docRowIDs() []string {
	e.t.Helper()
	res, err := e.eng.Search(context.Background(), &types.SearchRequest{
		IndexNames:         []string{e.base},
		KbIDs:              []string{e.kb},
		SelectFields:       []string{"id"},
		Filter:             map[string]interface{}{"kb_id": e.kb, "doc_id": rc649Doc},
		IncludeUnavailable: true,
		Limit:              10000,
	})
	if err != nil {
		e.t.Fatalf("read d1's rows: %v", err)
	}
	var ids []string
	for _, c := range res.Chunks {
		if id, _ := c["id"].(string); id != "" {
			ids = append(ids, id)
		}
	}
	sort.Strings(ids)
	return ids
}

// waitLease sleeps past the dataset's claim expiry; a NULL expiry has nothing
// to wait for.
func (e *rc649Env) waitLease() {
	e.t.Helper()
	row := e.schedRow()
	if row.ClaimExpiresAt == nil {
		return
	}
	if d := time.Until(*row.ClaimExpiresAt); d > -50*time.Millisecond {
		time.Sleep(d + 100*time.Millisecond)
	}
}

func (e *rc649Env) schedRow() entity.KnowledgeCompileDataset {
	e.t.Helper()
	var row entity.KnowledgeCompileDataset
	if err := e.sql.Where("dataset_id = ?", e.kb).Take(&row).Error; err != nil {
		e.t.Fatalf("read the scheduling row: %v", err)
	}
	return row
}

func (e *rc649Env) queueCount(model interface{}) int64 {
	e.t.Helper()
	var n int64
	if err := e.sql.Model(model).Where("dataset_id = ?", e.kb).Count(&n).Error; err != nil {
		e.t.Fatalf("count %T: %v", model, err)
	}
	return n
}

// logState records the scheduler state after a consumer run: a batch that
// errored before its delete would leave the rows in place for another reason.
func (e *rc649Env) logState(when string) (entity.KnowledgeCompileDataset, int64, int64) {
	e.t.Helper()
	row := e.schedRow()
	inflight, backlog := e.queueCount(&entity.KnowledgeCompileInflight{}), e.queueCount(&entity.KnowledgeCompileBacklog{})
	e.t.Logf("%s: state %q, error_msg %q, claim_owner %q, claim_token %q, claim_expires_at %v, last_completed_at %v, inflight %d, backlog %d",
		when, row.State, row.ErrorMsg, row.ClaimOwner, row.ClaimToken, row.ClaimExpiresAt, row.LastCompletedAt, inflight, backlog)
	return row, inflight, backlog
}

func rc649Pairs(entries []BacklogEntry) []string {
	out := make([]string, len(entries))
	for i, entry := range entries {
		out[i] = entry.DocID + "/" + entry.EventType
	}
	return out
}

func assertRowsUnchanged(t *testing.T, before, after []string) {
	t.Helper()
	if slices.Equal(before, after) {
		return
	}
	var missing []string
	for _, id := range before {
		if !slices.Contains(after, id) {
			missing = append(missing, id)
		}
	}
	t.Errorf("d1's row ids = %v, want unchanged %v (missing %v)", after, before, missing)
}

// P0a (steps 1-3): the expired claim's stale delete is retried first, in order.
func TestRC649P0aStaleInflightRetriedFirstInOrder(t *testing.T) {
	env := rc649Setup(t, "rc649p0a")
	env.step1()
	env.step2()
	env.publish(EventTypeCompleted)
	env.waitLease()
	cr, ok, err := env.sched.TryClaim(context.Background())
	cr = env.claimFixture(cr, ok, err, "TryClaim (step 3)")
	got := rc649Pairs(cr.Entries)
	want := []string{rc649Doc + "/" + string(EventTypeDeleted), rc649Doc + "/" + string(EventTypeCompleted)}
	if !slices.Equal(got, want) {
		t.Errorf("batch after the expired claim = %v, want %v in that order", got, want)
	}
}

// P0b (steps 1-4, base-only evidence): the stale delete replayed after the
// newer completion has been acked removes d1's fresh rows.
func TestRC649P0bReplayedDeleteKeepsFreshRows(t *testing.T) {
	env := rc649Setup(t, "rc649p0b")
	env.step1()
	before := env.step2()
	env.publish(EventTypeCompleted)
	env.waitLease()
	cr, ok, err := env.sched.TryClaim(context.Background())
	cr = env.claimFixture(cr, ok, err, "TryClaim (step 3)")
	if _, err := env.sched.Ack(context.Background(), env.kb, cr.Token, cr.Entries); err != nil {
		t.Fatalf("fixture: Ack (step 4) = %v", err)
	}
	env.logState("after the step-4 Ack")
	env.waitLease()
	env.consumer().tryClaimAndProcess(context.Background())
	env.logState("after tryClaimAndProcess")
	assertRowsUnchanged(t, before, env.docRowIDs())
}

// P0c (step 5): the stale delete, retried alone, completes the batch (i) and
// leaves d1's fresh rows in place (ii).
func TestRC649P0cRetriedDeleteCompletesAndKeepsFreshRows(t *testing.T) {
	env := rc649Setup(t, "rc649p0c")
	env.step1()
	before := env.step2()
	env.waitLease()
	env.consumer().tryClaimAndProcess(context.Background())
	row, inflight, backlog := env.logState("after tryClaimAndProcess")
	if inflight != 0 || backlog != 0 || row.ClaimOwner != "" || row.ClaimToken != "" || row.ClaimExpiresAt != nil ||
		row.State != DatasetStateCompleted || row.ErrorMsg != "" || row.LastCompletedAt == nil {
		t.Errorf("(i) after tryClaimAndProcess: inflight %d, backlog %d, claim %q/%q/%v, state %q, error_msg %q, last_completed_at %v; "+
			"want one batch acked (queues empty, claim cleared, state completed, no error)",
			inflight, backlog, row.ClaimOwner, row.ClaimToken, row.ClaimExpiresAt, row.State, row.ErrorMsg, row.LastCompletedAt)
	}
	assertRowsUnchanged(t, before, env.docRowIDs())
}
