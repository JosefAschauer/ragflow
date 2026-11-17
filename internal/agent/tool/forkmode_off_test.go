package tool

import (
	"errors"
	"testing"

	"ragflow/internal/forkmode/forkmodetest"
)

// Off fork mode the agent retrieval (design §2 row 10) takes the upstream
// path over a dataset that holds a fork profile (a state the startup check
// forbids then), without a fork-table read and without the fork retrieval.
func TestAgentRetrievalOffForkModeTakesTheUpstreamPath(t *testing.T) {
	db, _ := forkWorld(t)
	adapter, _, _, fork := servedAdapter(t)
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
	_, err := adapter.Search(forkCanvasContext(t), db, RetrievalRequest{Query: "q", DatasetIDs: []string{"kb-fork"},
		TenantID: "tenant-1"})
	if !errors.Is(err, errModelReached) || len(fork.reqs) != 0 {
		t.Fatalf("error %v, fork calls %d; want the upstream embedding resolution", err, len(fork.reqs))
	}
}

// Off fork mode the navigation guard the constructor installs (design §2
// row 5) admits a fork-profile dataset without a read.
func TestDatasetNavigationGuardOffForkModeReadsNothing(t *testing.T) {
	db, _ := forkWorld(t)
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
	if err := NewDatasetNavigationByTree().forkGuard(t.Context(), nil, []string{"kb-fork"}); err != nil {
		t.Fatalf("navigation guard = %v; want nil", err)
	}
}
