//go:build integration

package dao

import (
	"strings"
	"testing"
)

// P9m (RC-649 U7a): on a migrated database without
// knowledge_compile_docs.last_queue_position the lab steps are not ready;
// MigrateForkSteps adds the column and sets each counter to the dataset's
// largest backlog position, a second run changes nothing, and a counter below
// its backlog maximum makes the steps not ready again. It runs on the
// throwaway database of docker/go-lab-mysql-it.sh.
func TestRC649U7aP9m_QueueCounterMigrationOnMySQL(t *testing.T) {
	m := openLayoutMySQL(t, "rc649_qc_it")
	m.upstreamShaped(true)
	db := m.migrateHandle(2)
	if err := layoutCall(func() error { return migrateFreshDatabase(t.Context(), db) }); err != nil {
		t.Fatalf("fixture: fresh migrate: %v", err)
	}
	ready := func(when string, want bool) {
		t.Helper()
		got, err := ForkStepsReady(t.Context(), db)
		if err != nil || got != want {
			t.Fatalf("%s: ForkStepsReady = %v, %v; want %v, nil", when, got, err, want)
		}
	}
	ddl := func() string {
		t.Helper()
		var name, create string
		if err := m.plain.Raw("SHOW CREATE TABLE knowledge_compile_docs").Row().Scan(&name, &create); err != nil {
			t.Fatal(err)
		}
		for _, line := range strings.Split(create, "\n") {
			if strings.Contains(line, "`last_queue_position`") {
				return strings.TrimSuffix(strings.TrimSpace(line), ",")
			}
		}
		return "<absent>"
	}
	counters := func() map[string]int64 {
		t.Helper()
		var rows []struct {
			DatasetID         string
			LastQueuePosition int64
		}
		if err := m.plain.Table("knowledge_compile_docs").Select("dataset_id, last_queue_position").Scan(&rows).Error; err != nil {
			t.Fatal(err)
		}
		out := map[string]int64{}
		for _, r := range rows {
			out[r.DatasetID] = r.LastQueuePosition
		}
		return out
	}
	const converged = "`last_queue_position` bigint NOT NULL DEFAULT '0'"
	ready("after the fresh migrate", true)
	if got := ddl(); got != converged {
		t.Fatalf("after the fresh migrate: column %s, want %s", got, converged)
	}
	for _, ds := range []string{"kb-1", "kb-2"} {
		m.exec("INSERT INTO knowledge_compile_docs (dataset_id, error_msg, progress_msg) VALUES (?, '', '')", ds)
	}
	for _, row := range []struct {
		ds  string
		pos int64
	}{{"kb-1", 2}, {"kb-1", 6}, {"kb-2", 9}} {
		m.exec("INSERT INTO knowledge_compile_docs_backlog (dataset_id, doc_id, queue_position, event_type) VALUES (?, 'd', ?, 'doc_completed')", row.ds, row.pos)
	}
	m.exec("ALTER TABLE knowledge_compile_docs DROP COLUMN last_queue_position")
	ready("without the column", false)
	for run := 1; run <= 2; run++ {
		if err := layoutCall(func() error { return MigrateForkSteps(t.Context(), db) }); err != nil {
			t.Fatalf("MigrateForkSteps run %d: %v", run, err)
		}
		if got := ddl(); got != converged {
			t.Fatalf("after run %d: column %s, want %s", run, got, converged)
		}
		if got := counters(); got["kb-1"] != 6 || got["kb-2"] != 9 || len(got) != 2 {
			t.Fatalf("after run %d: counters %v, want kb-1 6 and kb-2 9", run, got)
		}
	}
	ready("after the migrate", true)
	m.exec("UPDATE knowledge_compile_docs SET last_queue_position = 5 WHERE dataset_id = 'kb-1'")
	ready("a counter below its backlog maximum", false)
}
