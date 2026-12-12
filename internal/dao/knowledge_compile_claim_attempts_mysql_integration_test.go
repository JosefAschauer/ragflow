//go:build integration

package dao

import (
	"strings"
	"testing"
)

// T23 (RC-649 U3a, rc649_fix_design_20261211.md §2.3 item 8): on a migrated
// database without knowledge_compile_docs.claim_attempts the lab steps are not
// ready; MigrateForkSteps adds the column, a second run is a no-op, and the
// database is ready. It runs on the throwaway database of
// docker/go-lab-mysql-it.sh.
func TestRC649T23ClaimAttemptsMigrationOnMySQL(t *testing.T) {
	m := openLayoutMySQL(t, "rc649_ca_it")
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
			if strings.Contains(line, "`claim_attempts`") {
				return strings.TrimSuffix(strings.TrimSpace(line), ",")
			}
		}
		return "<absent>"
	}
	const converged = "`claim_attempts` int NOT NULL DEFAULT '0'"
	ready("after the fresh migrate", true)
	m.exec("INSERT INTO knowledge_compile_docs (dataset_id, error_msg, progress_msg) VALUES ('kb-1', '', '')")
	m.exec("ALTER TABLE knowledge_compile_docs DROP COLUMN claim_attempts")
	ready("without the column", false)
	for run := 1; run <= 2; run++ {
		if err := layoutCall(func() error { return MigrateForkSteps(t.Context(), db) }); err != nil {
			t.Fatalf("MigrateForkSteps run %d: %v", run, err)
		}
		if got := ddl(); got != converged {
			t.Fatalf("after run %d: column %s, want %s", run, got, converged)
		}
	}
	var attempts []int
	if err := m.plain.Table("knowledge_compile_docs").Pluck("claim_attempts", &attempts).Error; err != nil {
		t.Fatal(err)
	}
	if len(attempts) != 1 || attempts[0] != 0 {
		t.Fatalf("existing rows read %v, want one 0", attempts)
	}
	ready("after the migrate", true)
}
