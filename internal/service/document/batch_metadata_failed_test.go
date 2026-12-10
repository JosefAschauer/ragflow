package document

import (
	"strings"
	"testing"

	"ragflow/internal/common"
)

// TestBatchMetadataUpdateAnswersALeaseRefusalAsAFailure is P-L6b's post-merge
// twin on the response (PLAN §2, L6 twin; layer-4 item D-c): a document whose
// patch is refused for want of a lease (lost, or the lock service was
// unavailable) counts as failed, and the batch answers CodeServerError with no
// response, naming the failed count. With the lease held (control) the batch
// succeeds and counts the document as updated.
func TestBatchMetadataUpdateAnswersALeaseRefusalAsAFailure(t *testing.T) {
	for _, test := range []struct {
		name    string
		updates []MetadataUpdate
		deletes []MetadataDelete
	}{
		{name: "update", updates: []MetadataUpdate{{Key: "category", Value: "paper"}}},
		{name: "key delete", deletes: []MetadataDelete{{Key: "a"}}},
	} {
		for _, mode := range []string{"lease lost", "lock unavailable", "lease held"} {
			t.Run(test.name+" "+mode, func(t *testing.T) {
				svc, _, locks := metadataLockFixture(t, map[string]map[string]interface{}{"doc-1": {"a": "1", "b": "2"}})
				locks.loseLease = mode == "lease lost"
				locks.unavailable = mode == "lock unavailable"
				resp, code, err := svc.BatchUpdateDocumentMetadatas(documentTestContext(t.Context()), "kb-1",
					&MetadataSelector{DocumentIDs: []string{"doc-1"}}, test.updates, test.deletes)
				if mode == "lease held" {
					if err != nil || code != common.CodeSuccess || resp == nil || resp.Updated != 1 {
						t.Fatalf("lease held: resp %+v, code %d, err %v; want success with one updated", resp, code, err)
					}
					return
				}
				if code != common.CodeServerError || resp != nil || err == nil ||
					!strings.Contains(err.Error(), "failed to save metadata for 1 of 1 documents") {
					t.Fatalf("resp %+v, code %d, err %v; want CodeServerError, no response, 1 of 1 failed", resp, code, err)
				}
			})
		}
	}
}
