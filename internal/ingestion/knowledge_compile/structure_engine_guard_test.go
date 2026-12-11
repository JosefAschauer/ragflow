package knowledge_compile

import "testing"

// P15 (RC-644), writer site: the compile writer's structure guard admits the
// engines of the shared set (types.DatasetStructureSupported), qdrant included,
// and still refuses an engine outside it.
func TestWriterStructureGuardAdmitsTheSharedEngineSet(t *testing.T) {
	for _, engineType := range []string{"qdrant", "infinity", "elasticsearch", "opensearch"} {
		if !(engineWriter{eng: &fakeEngine{engineType: engineType}}).datasetStructureSupported() {
			t.Errorf("writer guard refuses %q, want admitted", engineType)
		}
	}
	if (engineWriter{eng: &fakeEngine{engineType: "oceanbase"}}).datasetStructureSupported() {
		t.Error("writer guard admits oceanbase, want refused")
	}
}
