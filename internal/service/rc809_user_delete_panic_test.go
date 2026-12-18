package service

import "testing"

// RC-809: a panic in the user delete's pre-stage after the delete leases are
// taken releases them, as a returned error does; the panic still reaches the
// caller.

// runRecovered runs the delete and returns what it panicked with.
func (e *rc787uEnv) runRecovered() (recovered any) {
	e.t.Helper()
	defer func() { recovered = recover() }()
	if err := e.run(); err != nil {
		e.t.Fatalf("DeleteTx returned %v, want a panic", err)
	}
	return nil
}

// assertPanicReleased checks the panic reached the caller, nothing was deleted,
// and both leases are given back and claimable.
func (e *rc787uEnv) assertPanicReleased(got, want any) {
	e.t.Helper()
	if got != want {
		e.t.Fatalf("DeleteTx panicked with %v, want %v", got, want)
	}
	e.assertKept()
	e.assertReleased("kb-1")
	e.assertReleased("kb-2")
	if claimed := e.claimAll(); len(claimed) != 2 || claimed[0] != "kb-1" || claimed[1] != "kb-2" {
		e.t.Fatalf("datasets a worker claims after the panic = %v, want kb-1 and kb-2", claimed)
	}
}

// Cell 1: the panic comes after the takes, before the external pre-stage.
func TestRC809_PanicAfterTheTakesReleasesEveryLease(t *testing.T) {
	env := rc787uNew(t, "kb-1", "kb-2")
	env.pendingWithBacklog("kb-1")
	env.pendingWithBacklog("kb-2")
	const boom = "rc809 seam panic"
	userDeleteLeasedSeam = func() error { panic(boom) }
	env.assertPanicReleased(env.runRecovered(), boom)
}

// Cell 2: the panic comes inside the external pre-stage: the engine's
// chunk-store drop panics. The fixture has no fork-profile dataset, so the
// guard released here holds nothing.
func TestRC809_PanicInTheExternalPreStageReleasesEveryLease(t *testing.T) {
	env := rc787uNew(t, "kb-1", "kb-2")
	env.pendingWithBacklog("kb-1")
	env.pendingWithBacklog("kb-2")
	const boom = "rc809 drop panic"
	env.engine.dropPanic = boom
	env.assertPanicReleased(env.runRecovered(), boom)
}
