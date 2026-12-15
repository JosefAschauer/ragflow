package service

import (
	"slices"
	"strings"
	"testing"

	"ragflow/internal/dao/locktest"
	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// u7e1Statement is one statement the recorder saw: its kind (create, update,
// delete or query), table, SQL, bound variables and whether it carried a
// locking clause.
type u7e1Statement struct {
	kind    string
	table   string
	sql     string
	vars    []any
	locking bool
}

// u7e1Record registers After callbacks that record every write on every table
// and every read of knowledge_compile_docs, in statement order. The callbacks
// are removed when t ends.
func u7e1Record(t *testing.T, db *gorm.DB) *[]u7e1Statement {
	t.Helper()
	var seen []u7e1Statement
	capture := func(kind string) func(*gorm.DB) {
		return func(tx *gorm.DB) {
			if kind == "query" && tx.Statement.Table != "knowledge_compile_docs" {
				return
			}
			_, locking := tx.Statement.Clauses["FOR"]
			seen = append(seen, u7e1Statement{
				kind:    kind,
				table:   tx.Statement.Table,
				sql:     tx.Statement.SQL.String(),
				vars:    slices.Clone(tx.Statement.Vars),
				locking: locking,
			})
		}
	}
	const name = "test:rc649-u7e1"
	for _, err := range []error{
		db.Callback().Create().After("gorm:create").Register(name, capture("create")),
		db.Callback().Update().After("gorm:update").Register(name, capture("update")),
		db.Callback().Delete().After("gorm:delete").Register(name, capture("delete")),
		db.Callback().Query().After("gorm:query").Register(name, capture("query")),
	} {
		if err != nil {
			t.Fatal(err)
		}
	}
	t.Cleanup(func() {
		_ = db.Callback().Create().Remove(name)
		_ = db.Callback().Update().Remove(name)
		_ = db.Callback().Delete().Remove(name)
		_ = db.Callback().Query().Remove(name)
	})
	return &seen
}

func u7e1Exec(t *testing.T, db *gorm.DB, queries ...[]any) {
	t.Helper()
	for _, q := range queries {
		if err := db.Exec(q[0].(string), q[1:]...).Error; err != nil {
			t.Fatal(err)
		}
	}
}

func u7e1CompileRow(id, tenant string) []any {
	return []any{"INSERT INTO knowledge_compile_docs (dataset_id, tenant_id, error_msg, progress_msg) VALUES (?, ?, ?, ?)", id, tenant, "", ""}
}

func u7e1Queue(table, dataset string, position int) []any {
	return []any{"INSERT INTO " + table + " (dataset_id, doc_id, queue_position, event_type) VALUES (?, ?, ?, ?)", dataset, "doc-" + dataset, position, "doc_added"}
}

func u7e1User(id string) []any {
	return []any{"INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", id, id + "@example.com", "User", "0", "1", "0"}
}

// u7e1OwnerSeed seeds the owner cell: user-1 owns the tenant user-1 and the
// dataset own-kb; aaa-old-kb is a dataset of the owner deleted earlier (not in
// the deletion data, sorting before own-kb).
func u7e1OwnerSeed(t *testing.T, db *gorm.DB) *userDeletionData {
	t.Helper()
	u7e1Exec(t, db,
		u7e1CompileRow("own-kb", "user-1"),
		u7e1CompileRow("aaa-old-kb", "user-1"),
		u7e1CompileRow("team-kb", "team"),
		u7e1CompileRow("blank-kb", ""),
		u7e1Queue("knowledge_compile_docs_backlog", "own-kb", 3),
		u7e1Queue("knowledge_compile_docs_backlog", "aaa-old-kb", 2),
		u7e1Queue("knowledge_compile_docs_backlog", "team-kb", 1),
		u7e1Queue("knowledge_compile_docs_inflight", "own-kb", 3),
		u7e1Queue("knowledge_compile_docs_inflight", "aaa-old-kb", 2),
		u7e1Queue("knowledge_compile_docs_inflight", "team-kb", 1),
		u7e1User("user-1"),
		[]any{"INSERT INTO user_tenant (id, user_id, tenant_id, role, invited_by) VALUES (?, ?, ?, ?, ?)", "ut-1", "user-1", "user-1", "owner", "user-1"},
	)
	return &userDeletionData{ownedTenantID: "user-1", datasetIDs: []string{"own-kb"}}
}

// u7e1MemberSeed seeds the member cell: no owned tenant, one dataset the
// member created in team.
func u7e1MemberSeed(t *testing.T, db *gorm.DB) *userDeletionData {
	t.Helper()
	u7e1Exec(t, db,
		u7e1CompileRow("mine-kb", "team"),
		u7e1CompileRow("amine-kb", "team"),
		u7e1CompileRow("team-kb", "team"),
		u7e1CompileRow("blank-kb", ""),
		u7e1Queue("knowledge_compile_docs_backlog", "mine-kb", 3),
		u7e1Queue("knowledge_compile_docs_backlog", "amine-kb", 2),
		u7e1Queue("knowledge_compile_docs_backlog", "team-kb", 1),
		u7e1Queue("knowledge_compile_docs_inflight", "mine-kb", 3),
		u7e1Queue("knowledge_compile_docs_inflight", "amine-kb", 2),
		u7e1Queue("knowledge_compile_docs_inflight", "team-kb", 1),
		u7e1User("user-1"),
	)
	// Out of sorted order: the union delete must sort on the member path too.
	return &userDeletionData{datasetIDs: []string{"mine-kb", "amine-kb"}}
}

func u7e1Run(t *testing.T, db *gorm.DB, data *userDeletionData) {
	t.Helper()
	if err := db.Transaction(func(tx *gorm.DB) error {
		return data.deleteDatabaseRows(t.Context(), tx, "user-1", &DeleteUserResult{Username: "user-1@example.com"})
	}); err != nil {
		t.Fatal(err)
	}
}

func u7e1Writes(seen []u7e1Statement) []u7e1Statement {
	var writes []u7e1Statement
	for _, s := range seen {
		if s.kind != "query" {
			writes = append(writes, s)
		}
	}
	return writes
}

func u7e1Count(t *testing.T, db *gorm.DB, table, column, id string) int64 {
	t.Helper()
	var n int64
	if err := db.Table(table).Where(column+" = ?", id).Count(&n).Error; err != nil {
		t.Fatal(err)
	}
	return n
}

func u7e1Strings(vars []any) []string {
	var out []string
	for _, v := range vars {
		if s, ok := v.(string); ok {
			out = append(out, s)
		}
	}
	return out
}

// TestRC649U7e1L1u_KnowledgeCompileRowIsTheLastRankedLock pins the rank: the
// kc row is ranked after task, and the user delete takes it after every other
// ranked table (RC-649 U7e1).
func TestRC649U7e1L1u_KnowledgeCompileRowIsTheLastRankedLock(t *testing.T) {
	db := setupUserDeletionDB(t)
	u7e1Exec(t, db,
		[]any{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id, doc_num) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", "own-kb", "user-1", "Own", "embd", "me", "user-1", "general", 1},
		[]any{"INSERT INTO knowledgebase (id, tenant_id, name, embd_id, permission, created_by, parser_id, doc_num) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", "team-kb", "team", "Team", "embd", "team", "user-2", "general", 2},
		[]any{"INSERT INTO fork_dataset_profile (kb_id, profile) VALUES (?, ?)", "own-kb", entity.ForkProfileV1},
		[]any{"INSERT INTO fork_dataset_profile (kb_id, profile) VALUES (?, ?)", "team-kb", entity.ForkProfileV1},
		[]any{"INSERT INTO document (id, kb_id, parser_id, parser_config, type, created_by, suffix) VALUES (?, ?, ?, ?, ?, ?, ?)", "own-doc", "own-kb", "general", "{}", "pdf", "user-1", "pdf"},
		[]any{"INSERT INTO document (id, kb_id, parser_id, parser_config, type, created_by, suffix) VALUES (?, ?, ?, ?, ?, ?, ?)", "joined-doc", "team-kb", "general", "{}", "pdf", "user-1", "pdf"},
		[]any{"INSERT INTO fork_document_config (doc_id, kb_id, parser_config) VALUES (?, ?, ?)", "own-doc", "own-kb", "{}"},
		[]any{"INSERT INTO fork_document_config (doc_id, kb_id, parser_config) VALUES (?, ?, ?)", "joined-doc", "team-kb", "{}"},
		[]any{"INSERT INTO fork_object_inventory (doc_id, kb_id, bucket, object_key, task_id) VALUES (?, ?, ?, ?, ?)", "own-doc", "own-kb", "own-kb", "k", "t"},
		[]any{"INSERT INTO ingestion_task (id, user_id, document_id, dataset_id, status) VALUES (?, ?, ?, ?, ?)", "joined-task", "user-1", "team-other-doc", "team-kb", "COMPLETED"},
		[]any{"INSERT INTO ingestion_task (id, user_id, document_id, dataset_id, status) VALUES (?, ?, ?, ?, ?)", "failed-task", "user-1", "team-failed-doc", "team-kb", "FAILED"},
	)
	data := u7e1OwnerSeed(t, db)
	data.documentIDs = []string{"joined-doc", "own-doc"}
	data.documents = []entity.Document{{ID: "own-doc", KbID: "own-kb"}, {ID: "joined-doc", KbID: "team-kb"}}
	locks := locktest.Record(t, db)
	u7e1Run(t, db, data)
	locks.AssertSequence(t, "document", "ingestion_task", "knowledgebase", "fork_dataset_profile", "fork_object_inventory", "fork_document_config", "task", "knowledge_compile_docs")
}

// TestRC649U7e1E1_KnowledgeCompileRowsAreTheTailAfterTheUserRow pins the end
// of the transaction: after the last write on user come exactly the deletes of
// the kc rows, the backlog and the inflight rows, in that order.
func TestRC649U7e1E1_KnowledgeCompileRowsAreTheTailAfterTheUserRow(t *testing.T) {
	db := setupUserDeletionDB(t)
	data := u7e1OwnerSeed(t, db)
	seen := u7e1Record(t, db)
	u7e1Run(t, db, data)
	writes := u7e1Writes(*seen)
	firstKC, lastUser := -1, -1
	for i, w := range writes {
		if w.table == "knowledge_compile_docs" && firstKC < 0 {
			firstKC = i
		}
		if w.table == "user" {
			lastUser = i
		}
	}
	if lastUser < 0 || firstKC < 0 || lastUser > firstKC {
		t.Fatalf("user write at %d, first kc write at %d; want a user write before the first kc write", lastUser, firstKC)
	}
	var tail []string
	for _, w := range writes[lastUser+1:] {
		tail = append(tail, w.kind+" "+w.table)
	}
	want := []string{"delete knowledge_compile_docs", "delete knowledge_compile_docs_backlog", "delete knowledge_compile_docs_inflight"}
	if !slices.Equal(tail, want) {
		t.Fatalf("writes after the last user write = %v; want %v", tail, want)
	}
}

// TestRC649U7e1E2_OwnerRowsAreDeletedByPrimaryKeyInOneSortedDelete pins the
// one kc delete: by dataset_id, the union of the deletion data and the
// owner's earlier datasets, sorted; never by tenant_id.
func TestRC649U7e1E2_OwnerRowsAreDeletedByPrimaryKeyInOneSortedDelete(t *testing.T) {
	db := setupUserDeletionDB(t)
	data := u7e1OwnerSeed(t, db)
	seen := u7e1Record(t, db)
	u7e1Run(t, db, data)
	var deletes []u7e1Statement
	for _, s := range *seen {
		if s.kind == "delete" && s.table == "knowledge_compile_docs" {
			deletes = append(deletes, s)
		}
	}
	if len(deletes) != 1 {
		t.Fatalf("kc deletes = %d; want exactly 1", len(deletes))
	}
	d := deletes[0]
	if !strings.Contains(d.sql, "dataset_id IN") || strings.Contains(d.sql, "tenant_id") {
		t.Fatalf("kc delete SQL %q; want dataset_id IN and no tenant_id", d.sql)
	}
	if got, want := u7e1Strings(d.vars), []string{"aaa-old-kb", "own-kb"}; !slices.Equal(got, want) {
		t.Fatalf("kc delete ids %v; want %v", got, want)
	}
}

// TestRC649U7e1E3_OwnerReadTakesNoLock pins the owner's kc read: one plain
// read by tenant, no locking clause.
func TestRC649U7e1E3_OwnerReadTakesNoLock(t *testing.T) {
	db := setupUserDeletionDB(t)
	data := u7e1OwnerSeed(t, db)
	seen := u7e1Record(t, db)
	u7e1Run(t, db, data)
	var queries []u7e1Statement
	for _, s := range *seen {
		if s.kind == "query" {
			queries = append(queries, s)
		}
	}
	if len(queries) != 1 {
		t.Fatalf("kc queries = %d; want exactly 1", len(queries))
	}
	if queries[0].locking || !strings.Contains(queries[0].sql, "tenant_id") {
		t.Fatalf("kc query %q locking=%v; want a plain read by tenant_id", queries[0].sql, queries[0].locking)
	}
}

// TestRC649U7e1E4_OwnerDeleteRemovesTheKcAndQueueRowsOfItsDatasets pins the
// outcome: the owner's kc rows and their queue rows go, the neighbours stay.
func TestRC649U7e1E4_OwnerDeleteRemovesTheKcAndQueueRowsOfItsDatasets(t *testing.T) {
	db := setupUserDeletionDB(t)
	data := u7e1OwnerSeed(t, db)
	u7e1Run(t, db, data)
	for _, id := range []string{"own-kb", "aaa-old-kb"} {
		for _, table := range []string{"knowledge_compile_docs", "knowledge_compile_docs_backlog", "knowledge_compile_docs_inflight"} {
			if n := u7e1Count(t, db, table, "dataset_id", id); n != 0 {
				t.Errorf("%s rows of %s = %d; want 0", table, id, n)
			}
		}
	}
	for _, id := range []string{"team-kb"} {
		for _, table := range []string{"knowledge_compile_docs", "knowledge_compile_docs_backlog", "knowledge_compile_docs_inflight"} {
			if n := u7e1Count(t, db, table, "dataset_id", id); n != 1 {
				t.Errorf("%s rows of %s = %d; want 1", table, id, n)
			}
		}
	}
	if n := u7e1Count(t, db, "knowledge_compile_docs", "dataset_id", "blank-kb"); n != 1 {
		t.Errorf("blank-kb kc rows = %d; want 1", n)
	}
}

// TestRC649U7e1E5_MemberDeleteReadsNoKcRowsAndDeletesItsOwnLast pins the
// member path: no owner read, the member's dataset only, after the user row.
func TestRC649U7e1E5_MemberDeleteReadsNoKcRowsAndDeletesItsOwnLast(t *testing.T) {
	db := setupUserDeletionDB(t)
	data := u7e1MemberSeed(t, db)
	seen := u7e1Record(t, db)
	u7e1Run(t, db, data)
	var kcDeletes []u7e1Statement
	for _, s := range *seen {
		if s.kind == "query" {
			t.Fatalf("query on knowledge_compile_docs %q; want none without an owner", s.sql)
		}
		if s.kind == "delete" && s.table == "knowledge_compile_docs" {
			kcDeletes = append(kcDeletes, s)
		}
	}
	if len(kcDeletes) != 1 || !slices.Equal(u7e1Strings(kcDeletes[0].vars), []string{"amine-kb", "mine-kb"}) {
		t.Fatalf("kc deletes %+v; want one with ids [amine-kb mine-kb]", kcDeletes)
	}
	writes := u7e1Writes(*seen)
	lastUser := -1
	for i, w := range writes {
		if w.table == "user" {
			lastUser = i
		}
	}
	if lastUser < 0 {
		t.Fatal("no write on user")
	}
	var tail []string
	for _, w := range writes[lastUser+1:] {
		tail = append(tail, w.kind+" "+w.table)
	}
	want := []string{"delete knowledge_compile_docs", "delete knowledge_compile_docs_backlog", "delete knowledge_compile_docs_inflight"}
	if !slices.Equal(tail, want) {
		t.Fatalf("writes after the last user write = %v; want %v", tail, want)
	}
	for _, table := range []string{"knowledge_compile_docs", "knowledge_compile_docs_backlog", "knowledge_compile_docs_inflight"} {
		if n := u7e1Count(t, db, table, "dataset_id", "team-kb"); n != 1 {
			t.Errorf("%s rows of team-kb = %d; want 1", table, n)
		}
		for _, id := range []string{"mine-kb", "amine-kb"} {
			if n := u7e1Count(t, db, table, "dataset_id", id); n != 0 {
				t.Errorf("%s rows of %s = %d; want 0", table, id, n)
			}
		}
	}
	if n := u7e1Count(t, db, "knowledge_compile_docs", "dataset_id", "blank-kb"); n != 1 {
		t.Errorf("blank-kb kc rows = %d; want 1", n)
	}
}
