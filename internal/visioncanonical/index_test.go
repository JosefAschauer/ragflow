package visioncanonical

import (
	"errors"
	"os"
	"strings"
	"testing"
)

// recordedIndexResult is the result the real sidecar returned in the Gate C+B
// lab trial (run 1) for six canonical rows.
func recordedIndexResult(t *testing.T) string {
	t.Helper()
	data, err := os.ReadFile("../../docs/develop/audits/go_applier_20261003/run1/index-result.json")
	if err != nil {
		t.Fatal(err)
	}
	return strings.TrimSpace(string(data))
}

func recordedIndexRequest() IndexRequest {
	return IndexRequest{Schema: IndexSchema, RequestID: "idx-docling-1", Profile: "fork-python-v1",
		Scope: Scope{TenantID: "trial-tenant", KBID: "trial-kb", DocID: "docling_outline", Generation: "pin"}}
}

// TestValidateIndexResult pins the index-mode result contract against the
// recorded sidecar output: exact fields, accounting equal to the fork's handler
// tail, chunk_count equal to the distinct ids Go sent.
func TestValidateIndexResult(t *testing.T) {
	limits := testLimits()
	good := recordedIndexResult(t)
	got, err := validateIndexResult([]byte(good), recordedIndexRequest(), 6, limits)
	if err != nil || got.TokenCount != 24 || got.ChunkCount != 6 || got.VectorSize != 2048 {
		t.Fatalf("recorded result = %+v, %v", got, err)
	}
	if _, err := validateIndexResult([]byte(good), recordedIndexRequest(), 5, limits); !errors.Is(err, ErrResult) {
		t.Fatalf("chunk_count against 5 distinct ids sent: err = %v, want rejection", err)
	}
	for name, bad := range map[string]string{
		"foreign scope":       strings.Replace(good, `"doc_id":"docling_outline"`, `"doc_id":"other"`, 1),
		"accounting mismatch": strings.Replace(good, `"accounting":{"token_count":24`, `"accounting":{"token_count":25`, 1),
		"accounting duration": strings.Replace(good, `"duration":0`, `"duration":1`, 1),
		"case variant field":  strings.Replace(good, `"vector_size"`, `"Vector_size"`, 1),
		"extra field":         strings.Replace(good, `"vector_size"`, `"extra":1,"vector_size"`, 1),
		"no vectors for rows": strings.Replace(good, `"vector_size":2048`, `"vector_size":0`, 1),
		"negative tokens":     strings.Replace(strings.Replace(good, `"token_count":24`, `"token_count":-1`, 2), `"token_count":24`, `"token_count":-1`, 1),
		"empty event":         strings.Replace(good, `{"texts":1,"outcome":"ok"}`, `{"texts":0,"outcome":"ok"}`, 1),
		"event extra key":     strings.Replace(good, `{"texts":1,"outcome":"ok"}`, `{"texts":1,"outcome":"ok","x":1}`, 1),
		"duplicate execution": strings.Replace(good, `{"program":"uname","count":1}`, `{"program":"fc-list","count":1}`, 1),
		"null events":         strings.Replace(good, `"embedding_events":[{"texts":1,"outcome":"ok"},{"texts":6,"outcome":"ok"}]`, `"embedding_events":null`, 1),
	} {
		if _, err := validateIndexResult([]byte(bad), recordedIndexRequest(), 6, limits); !errors.Is(err, ErrResult) {
			t.Errorf("%s: err = %v, want ErrResult", name, err)
		}
	}
	zero := `{"schema":"fork-index.v1","request_id":"idx-docling-1","scope":{"tenant_id":"trial-tenant","kb_id":"trial-kb","doc_id":"docling_outline","generation":"pin"},"profile":"fork-python-v1","token_count":0,"vector_size":0,"chunk_count":0,"embedding_events":[],"accounting":{"token_count":0,"chunk_count":0,"duration":0}}`
	if _, err := validateIndexResult([]byte(zero), recordedIndexRequest(), 0, limits); err != nil {
		t.Fatalf("zero-row result: %v", err)
	}
}
