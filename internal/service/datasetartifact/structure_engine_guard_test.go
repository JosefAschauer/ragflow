package datasetartifact

import "testing"

// P15 (RC-644), read-route site: the structure read route's guard admits the
// engines of the shared set (types.DatasetStructureSupported), qdrant included,
// and still refuses an engine outside it.
func TestReadRouteStructureGuardAdmitsTheSharedEngineSet(t *testing.T) {
	for _, engineType := range []string{"qdrant", "infinity", "elasticsearch", "opensearch"} {
		if !datasetStructureSupported(engineType) {
			t.Errorf("read-route guard refuses %q, want admitted", engineType)
		}
	}
	if datasetStructureSupported("oceanbase") {
		t.Error("read-route guard admits oceanbase, want refused")
	}
}
