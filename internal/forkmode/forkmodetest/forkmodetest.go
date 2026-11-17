// Package forkmodetest fixes the fork mode for a test and trips on any fork
// table statement a test database runs. Tests that use it must not call
// t.Parallel: the fork mode is process-wide.
package forkmodetest

import (
	"strings"
	"sync"
	"testing"

	"ragflow/internal/forkmode"

	"gorm.io/gorm"
)

// Off turns fork mode off for the test and restores it afterwards.
func Off(t testing.TB) {
	t.Helper()
	t.Cleanup(forkmode.Set(false))
}

// On turns fork mode on for the test and restores it afterwards.
func On(t testing.TB) {
	t.Helper()
	t.Cleanup(forkmode.Set(true))
}

// forkTables are the fork-owned tables.
var forkTables = []string{"fork_dataset_profile", "fork_document_config", "fork_object_inventory", "fork_enrichment_decision",
	"fork_resource_hold"}

// Tripwire records every statement db runs that names a fork table, by its
// final SQL text (a raw JOIN names the table nowhere else). A tripped
// statement also fails with an error, so a caller that propagates it fails
// too; the record catches the callers that swallow it.
type Tripwire struct {
	mu  sync.Mutex
	hit []string
}

// Hits returns the tripped statements.
func (w *Tripwire) Hits() []string {
	w.mu.Lock()
	defer w.mu.Unlock()
	return append([]string(nil), w.hit...)
}

// ForbidForkTables arms a tripwire on db that fails the test at cleanup when
// any statement named a fork table, and returns it.
func ForbidForkTables(t testing.TB, db *gorm.DB) *Tripwire {
	t.Helper()
	w := &Tripwire{}
	check := func(tx *gorm.DB) {
		if tx.Statement == nil {
			return
		}
		sql := tx.Statement.SQL.String()
		table := tx.Statement.Table
		for _, name := range forkTables {
			if table == name || strings.Contains(sql, name) {
				w.mu.Lock()
				w.hit = append(w.hit, sql)
				w.mu.Unlock()
				_ = tx.AddError(errForkTable)
				return
			}
		}
	}
	cb := db.Callback()
	name := "forkmodetest:tripwire"
	register := []error{
		cb.Query().After("gorm:query").Register(name, check),
		cb.Row().After("gorm:row").Register(name, check),
		cb.Raw().After("gorm:raw").Register(name, check),
		cb.Create().After("gorm:create").Register(name, check),
		cb.Update().After("gorm:update").Register(name, check),
		cb.Delete().After("gorm:delete").Register(name, check),
	}
	for _, err := range register {
		if err != nil {
			t.Fatalf("register fork-table tripwire: %v", err)
		}
	}
	t.Cleanup(func() {
		if hits := w.Hits(); len(hits) > 0 {
			t.Errorf("fork mode off ran %d fork-table statement(s): %q", len(hits), hits)
		}
	})
	return w
}

type tripError struct{}

func (tripError) Error() string { return "forkmodetest: fork-table statement with fork mode off" }

var errForkTable error = tripError{}
