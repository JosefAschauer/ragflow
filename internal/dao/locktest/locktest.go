// Package locktest pins the row-lock order of rebase invariant L18 in unit
// tests: every transaction that locks rows of more than one of the ranked
// tables locks them in Rank order, so no two of them can wait on each other
// in a cycle on MySQL.
package locktest

import (
	"fmt"
	"reflect"
	"sync"
	"sync/atomic"
	"testing"

	"gorm.io/gorm"
)

// Rank is L18's lock order: document rows, the knowledgebase row, the fork
// profile row, fork_object_inventory, fork_document_config.
var Rank = map[string]int{
	"document":              0,
	"knowledgebase":         1,
	"fork_dataset_profile":  2,
	"fork_object_inventory": 3,
	"fork_document_config":  4,
}

// Recorder holds, in statement order, the ranked tables a database's
// statements locked.
type Recorder struct {
	mu     sync.Mutex
	tables []string
}

var registrations atomic.Int64

// Record registers callbacks on db that record the table of every statement
// that takes row locks on MySQL: every insert, update and delete, and every
// query carrying a locking clause (FOR UPDATE / FOR SHARE). A plain read is
// a consistent read and locks nothing, so it is not recorded. The callbacks
// are removed when t ends.
func Record(t testing.TB, db *gorm.DB) *Recorder {
	t.Helper()
	rec := &Recorder{}
	name := fmt.Sprintf("locktest:%d", registrations.Add(1))
	add := func(tx *gorm.DB) {
		if _, ranked := Rank[tx.Statement.Table]; !ranked {
			return
		}
		rec.mu.Lock()
		rec.tables = append(rec.tables, tx.Statement.Table)
		rec.mu.Unlock()
	}
	locking := func(tx *gorm.DB) {
		if _, ok := tx.Statement.Clauses["FOR"]; ok {
			add(tx)
		}
	}
	callbacks := db.Callback()
	register := []error{
		callbacks.Create().Before("gorm:create").Register(name, add),
		callbacks.Update().Before("gorm:update").Register(name, add),
		callbacks.Delete().Before("gorm:delete").Register(name, add),
		callbacks.Query().Before("gorm:query").Register(name, locking),
	}
	for _, err := range register {
		if err != nil {
			t.Fatal(err)
		}
	}
	t.Cleanup(func() {
		_ = callbacks.Create().Remove(name)
		_ = callbacks.Update().Remove(name)
		_ = callbacks.Delete().Remove(name)
		_ = callbacks.Query().Remove(name)
	})
	return rec
}

// Reset forgets the statements recorded so far.
func (r *Recorder) Reset() {
	r.mu.Lock()
	r.tables = nil
	r.mu.Unlock()
}

// Sequence is the recorded tables with consecutive repeats collapsed.
func (r *Recorder) Sequence() []string {
	r.mu.Lock()
	defer r.mu.Unlock()
	var out []string
	for _, table := range r.tables {
		if len(out) == 0 || out[len(out)-1] != table {
			out = append(out, table)
		}
	}
	return out
}

// AssertSequence fails t unless the recorded sequence is want, and want
// itself follows Rank (so a test cannot pin an inverted order).
func (r *Recorder) AssertSequence(t testing.TB, want ...string) {
	t.Helper()
	for i := 1; i < len(want); i++ {
		if Rank[want[i]] < Rank[want[i-1]] {
			t.Fatalf("expected sequence %v breaks the L18 order at %s", want, want[i])
		}
	}
	if got := r.Sequence(); !reflect.DeepEqual(got, want) {
		t.Fatalf("locked tables in order %v, want %v (L18: document, knowledgebase, fork_dataset_profile, fork_object_inventory, fork_document_config)", got, want)
	}
}
