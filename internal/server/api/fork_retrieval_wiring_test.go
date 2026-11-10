package api

import (
	"testing"

	forkretrieval "ragflow/internal/forkquery/retrieval"
	"ragflow/internal/forkquery/route"
)

// recordingOwner records the fork retrieval it is given.
type recordingOwner struct {
	calls int
	got   forkretrieval.Retriever
}

func (o *recordingOwner) SetForkRetrieval(r forkretrieval.Retriever) {
	o.calls++
	o.got = r
}

// P17: with the query workers each of the four upstream retrieval owners gets
// the adapter over the route shell; without them none gets one (and each
// refuses fork datasets with ErrForkRetrieval).
func TestWireForkRetrieval(t *testing.T) {
	owners := []*recordingOwner{{}, {}, {}, {}}
	wireForkRetrieval(nil, owners[0], owners[1], owners[2], owners[3])
	wireForkRetrieval(&forkGateway{}, owners[0], owners[1], owners[2], owners[3])
	for i, o := range owners {
		if o.calls != 0 {
			t.Errorf("owner %d given a fork retrieval without the query workers", i)
		}
	}
	shell := &route.Shell{}
	wireForkRetrieval(&forkGateway{shell: shell}, owners[0], owners[1], owners[2], owners[3])
	for i, o := range owners {
		adapter, ok := o.got.(*forkretrieval.Adapter)
		if o.calls != 1 || !ok || adapter == nil || adapter != owners[0].got {
			t.Errorf("owner %d: calls %d, retrieval %#v", i, o.calls, o.got)
		}
	}
}
