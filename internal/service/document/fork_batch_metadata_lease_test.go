package document

import (
	"reflect"
	"testing"

	"ragflow/internal/common"
)

// TestBatchMetadataUpdateWritesNothingAfterALostLease pins WP17 Must-keep 3
// (L6) on the batch metadata route (BatchUpdateDocumentMetadatas →
// patchDocumentMetadata): without a held lease (the lease was lost, or the
// lock service was unavailable so no lease exists), an update
// (SetDocumentMetadata's lease check), a key delete and a delete of the last
// key (DeleteDocumentMetadata's lease check) leave the stored record as it was
// and the document is not counted as updated. With the lease held (control)
// the same request succeeds, is applied and counted. The refusal's response
// code is not pinned: the merge changes it (its post-merge twin pins that).
func TestBatchMetadataUpdateWritesNothingAfterALostLease(t *testing.T) {
	for _, test := range []struct {
		name    string
		stored  map[string]interface{}
		updates []MetadataUpdate
		deletes []MetadataDelete
		applied map[string]interface{}
	}{
		{name: "update", stored: map[string]interface{}{"author": "alice"},
			updates: []MetadataUpdate{{Key: "category", Value: "paper"}},
			applied: map[string]interface{}{"author": "alice", "category": "paper"}},
		{name: "key delete", stored: map[string]interface{}{"a": "1", "b": "2"},
			deletes: []MetadataDelete{{Key: "a"}},
			applied: map[string]interface{}{"b": "2"}},
		{name: "last key delete", stored: map[string]interface{}{"a": "1"},
			deletes: []MetadataDelete{{Key: "a"}},
			applied: map[string]interface{}{}},
	} {
		for _, mode := range []string{"lease lost", "lock unavailable", "lease held"} {
			t.Run(test.name+" "+mode, func(t *testing.T) {
				stored := make(map[string]interface{}, len(test.stored))
				for k, v := range test.stored {
					stored[k] = v
				}
				svc, engine, locks := metadataLockFixture(t, map[string]map[string]interface{}{"doc-1": stored})
				locks.loseLease = mode == "lease lost"
				locks.unavailable = mode == "lock unavailable"
				resp, code, err := svc.BatchUpdateDocumentMetadatas(documentTestContext(t.Context()), "kb-1",
					&MetadataSelector{DocumentIDs: []string{"doc-1"}}, test.updates, test.deletes)
				updated := 0
				if resp != nil {
					updated = resp.Updated
				}
				want, wantUpdated := test.stored, 0
				if mode == "lease held" {
					want, wantUpdated = test.applied, 1
					if err != nil || code != common.CodeSuccess {
						t.Fatalf("lease held: code %d err %v; want success", code, err)
					}
				}
				// The last key's delete leaves no keys (an empty or removed record).
				got := engine.records["doc-1"]
				same := reflect.DeepEqual(got, want) || len(got) == 0 && len(want) == 0
				if !same || updated != wantUpdated {
					t.Fatalf("stored %v, updated %d; want stored %v, updated %d", got, updated, want, wantUpdated)
				}
			})
		}
	}
}
