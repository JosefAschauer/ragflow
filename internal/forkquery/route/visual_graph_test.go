package route

import (
	"testing"

	"ragflow/internal/forkquery"
)

// The route admits the visual-graph expansion's reads (S24, S25) only for a
// vision request whose datasets have visual_graph_enabled truthy: the
// delegation's VisualGraph flag follows the fork's master gate.
func TestDelegationVisualGraphFollowsTheMasterGate(t *testing.T) {
	for name, want := range map[string]bool{
		"VG1 visual-graph neighbours (visual_graph_enabled, neighbor_k 2)":        true,
		"VG0 visual_graph_neighbor_k 2, visual_graph_enabled false (master gate)": false,
		"V1 vision":            false,
		"T1 text, one dataset": false,
	} {
		t.Run(name, func(t *testing.T) {
			v := newT1(t, name)
			var registered []forkquery.Delegation
			v.deleg.register = func(d forkquery.Delegation) { registered = append(registered, d) }
			assertGolden(t, v.g, v.c, v.serve(t))
			if len(registered) != 1 {
				t.Fatalf("%d delegations registered", len(registered))
			}
			if got := registered[0].VisualGraph; got != want {
				t.Errorf("VisualGraph %v, want %v (vision %v)", got, want, registered[0].Vision)
			}
		})
	}
}
