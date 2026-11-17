// Package forkmode holds the process's fork-mode signal: whether the fork's
// stack (fork-profile datasets, the vision store, the fork's settings routes)
// is active in this process. It is decided once at process start from the
// effective document engine (Config.DocEngineType: DOC_ENGINE over
// service_conf doc_engine); fork mode is on when that engine is qdrant.
//
// Every upstream path that asks "does this dataset carry a fork profile?"
// reads it first: with fork mode off it answers "none" without touching a
// fork table. The startup check (dao.CheckForkProfiles) refuses a process
// with fork mode off over a database that holds fork profiles, so that answer
// is exact.
//
// Engine-capability checks (what the qdrant engine can or cannot do) are not
// fork mode and stay engine checks.
package forkmode

import "sync/atomic"

const (
	unset int32 = iota
	off
	on
)

var mode atomic.Int32

// engineQdrant is the document engine type that turns fork mode on.
const engineQdrant = "qdrant"

// Init decides the process's fork mode from its effective document engine
// type. The server calls it once at start, before the database opens.
func Init(docEngineType string) {
	if docEngineType == engineQdrant {
		mode.Store(on)
		return
	}
	mode.Store(off)
}

// Enabled reports whether fork mode is on. A process that has not decided
// it answers on: the fork-table reads then run as before, so an unset mode
// fails closed and never reports "no fork profile" for a dataset that has one.
func Enabled() bool {
	return mode.Load() != off
}

// On reports whether fork mode was decided on. Unlike Enabled it answers
// false while the mode is unset, so a path that must not run outside a
// decided fork process (a process or test that never ran Init) stays off.
func On() bool {
	return mode.Load() == on
}

// Set fixes the fork mode and returns a func that restores the previous
// state. Tests use it; they must not run in parallel with tests that read
// the mode.
func Set(enabled bool) (restore func()) {
	previous := mode.Load()
	if enabled {
		mode.Store(on)
	} else {
		mode.Store(off)
	}
	return func() { mode.Store(previous) }
}
