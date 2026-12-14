package knowledge_compiler

import (
	"testing"

	"ragflow/internal/ingestion/component/knowledge_compiler/common"
)

// RC-650 X6 P6.11d: the checkpoint-safe encoding carries the base hash.
func TestRC650X6P11d_ActiveStateValuesCarryTheBaseHash(t *testing.T) {
	values := wikiActiveStateValues([]common.WikiMapActiveState{{
		Key: "k", TenantID: "t", DatasetID: "d", DocumentID: "x", Payload: []byte(`{}`), BaseSHA256: "abc123",
	}, {
		Key: "k2", TenantID: "t", DatasetID: "d", DocumentID: "x", Payload: []byte(`{}`),
	}})
	if len(values) != 2 || values[0]["base_sha256"] != "abc123" || values[1]["base_sha256"] != "" {
		t.Fatalf("values = %#v", values)
	}
}
