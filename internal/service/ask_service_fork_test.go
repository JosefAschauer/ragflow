package service

import (
	"context"
	"errors"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/permission"
)

type refusingRetriever struct{ err error }

func (r refusingRetriever) RetrievalTest(context.Context, *RetrievalTestRequest) (*RetrievalTestResponse, error) {
	return nil, r.err
}

// Ask emits the fork refusal's own text (plan q1d3 v4 C2); every other
// retrieval error keeps upstream's generic text.
func TestAskServiceNamesTheForkRefusal(t *testing.T) {
	for _, tc := range []struct {
		err  error
		want string
	}{
		{dao.ErrForkRetrieval, dao.ErrForkRetrieval.Error()},
		{errors.New("engine down"), "retrieval failed"},
	} {
		svc := NewAskService(refusingRetriever{err: tc.err}, nil, 0, 0)
		var deltas []AskDelta
		for delta := range svc.Stream(permission.WithIdentity(t.Context(), "user-1", "user-1"), nil, "q", []string{"kb-fork"}) {
			deltas = append(deltas, delta)
		}
		if len(deltas) != 1 || deltas[0].Kind != AskDeltaError || deltas[0].Value != tc.want {
			t.Errorf("%v: deltas %+v, want one error %q", tc.err, deltas, tc.want)
		}
	}
}
