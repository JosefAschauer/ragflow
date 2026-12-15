// Package locktest pins the row-lock order of rebase invariant L18 in unit
// tests: every transaction that locks rows of more than one of the ranked
// tables locks them in rank order, so no two of them can wait on each other
// in a cycle on MySQL.
package locktest

import (
	"fmt"
	"reflect"
	"sort"
	"strings"
	"sync"
	"sync/atomic"
	"testing"

	"gorm.io/gorm"
)

// rank is L18's lock order: document rows, their ingestion tasks, the
// knowledgebase row, the fork profile row, fork_object_inventory,
// fork_document_config, then task rows (document-scoped and visual-graph rows
// alike), and the knowledge-compile scheduling row last (RC-649 U7e1: no
// holder of the kc row waits for a row lock of a ranked table). Within a
// table, bulk writers lock rows in primary-key order.
var rank = map[string]int{
	"document":               0,
	"ingestion_task":         1,
	"knowledgebase":          2,
	"fork_dataset_profile":   3,
	"fork_object_inventory":  4,
	"fork_document_config":   5,
	"task":                   6,
	"knowledge_compile_docs": 7,
}

// order is the ranked tables in rank order, for the failure messages.
var order = func() string {
	tables := make([]string, 0, len(rank))
	for table := range rank {
		tables = append(tables, table)
	}
	sort.Slice(tables, func(i, j int) bool { return rank[tables[i]] < rank[tables[j]] })
	return strings.Join(tables, ", ")
}()

// Recorder holds, per transaction and in statement order, the ranked tables
// the transaction's statements locked.
type Recorder struct {
	mu     sync.Mutex
	groups map[gorm.ConnPool]int
	tables [][]string
}

var registrations atomic.Int64

// Record registers callbacks on db that record the table of every statement
// that takes row locks on MySQL inside a transaction: every insert, update and
// delete, and every query carrying a locking clause (FOR UPDATE / FOR SHARE).
// A plain read is a consistent read and locks nothing, and an autocommit
// statement holds no lock across statements, so neither is recorded. The
// statements are grouped by their transaction (the statement's connection
// pool implementing gorm.TxCommitter: *sql.Tx, or the prepared-statement
// wrapper; GORM's implicit transaction around a single write is autocommit).
// The callbacks are removed when t ends.
func Record(t testing.TB, db *gorm.DB) *Recorder {
	t.Helper()
	rec := &Recorder{}
	name := fmt.Sprintf("locktest:%d", registrations.Add(1))
	add := func(tx *gorm.DB) {
		if _, ranked := rank[tx.Statement.Table]; !ranked {
			return
		}
		pool := tx.Statement.ConnPool
		if _, inTx := pool.(gorm.TxCommitter); !inTx || !reflect.TypeOf(pool).Comparable() {
			return
		}
		// GORM wraps a single write outside a transaction in its own one
		// (SkipDefaultTransaction off): an autocommit statement all the same.
		if _, implicit := tx.InstanceGet("gorm:started_transaction"); implicit {
			return
		}
		rec.mu.Lock()
		defer rec.mu.Unlock()
		if rec.groups == nil {
			rec.groups = map[gorm.ConnPool]int{}
		}
		i, seen := rec.groups[pool]
		if !seen {
			i = len(rec.tables)
			rec.groups[pool] = i
			rec.tables = append(rec.tables, nil)
		}
		rec.tables[i] = append(rec.tables[i], tx.Statement.Table)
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

// Reset forgets the statements and transactions recorded so far.
func (r *Recorder) Reset() {
	r.mu.Lock()
	r.groups = nil
	r.tables = nil
	r.mu.Unlock()
}

// sequences is each recorded transaction's tables, in the order the
// transactions first locked a ranked row, with consecutive repeats collapsed.
func (r *Recorder) sequences() [][]string {
	r.mu.Lock()
	defer r.mu.Unlock()
	out := make([][]string, 0, len(r.tables))
	for _, tables := range r.tables {
		var sequence []string
		for _, table := range tables {
			if len(sequence) == 0 || sequence[len(sequence)-1] != table {
				sequence = append(sequence, table)
			}
		}
		out = append(out, sequence)
	}
	return out
}

// AssertSequence fails t unless exactly one transaction locked ranked rows and
// its sequence is want (no transaction when want is empty), and want itself
// follows rank (so a test cannot pin an inverted order).
func (r *Recorder) AssertSequence(t testing.TB, want ...string) {
	t.Helper()
	if len(want) == 0 {
		r.AssertSequences(t)
		return
	}
	r.AssertSequences(t, want)
}

// AssertSequences fails t unless the transactions that locked ranked rows,
// in the order each first locked one, have exactly the sequences want, and
// every want follows rank.
func (r *Recorder) AssertSequences(t testing.TB, want ...[]string) {
	t.Helper()
	r.assert(t, "locked tables in order", r.sequences(), want)
}

func (r *Recorder) assert(t testing.TB, what string, got, want [][]string) {
	t.Helper()
	for _, sequence := range want {
		for i := 1; i < len(sequence); i++ {
			if rank[sequence[i]] < rank[sequence[i-1]] {
				t.Fatalf("expected sequence %v breaks the lock order at %s (%s)", sequence, sequence[i], order)
			}
		}
	}
	if len(got) == 0 && len(want) == 0 {
		return
	}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("transactions %s %v, want %v (lock order: %s)", what, got, want, order)
	}
}

// AssertFirstTouches is AssertSequences on the order in which each
// transaction first locked each ranked table: a later statement on a table
// the transaction already holds rows of (a re-touch of a held row, such as a
// profile row written back at the end) is not recorded again.
func (r *Recorder) AssertFirstTouches(t testing.TB, want ...[]string) {
	t.Helper()
	got := r.sequences()
	for i, sequence := range got {
		seen := map[string]bool{}
		first := sequence[:0:0]
		for _, table := range sequence {
			if !seen[table] {
				seen[table] = true
				first = append(first, table)
			}
		}
		got[i] = first
	}
	r.assert(t, "first locked tables in order", got, want)
}
