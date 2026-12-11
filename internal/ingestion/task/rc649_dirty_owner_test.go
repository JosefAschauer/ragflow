package task

import (
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	kc "ragflow/internal/ingestion/component/knowledge_compiler/common"
	"ragflow/internal/ingestion/knowledge_compile"
)

// U1 step 0 (RC-649, rc649_fix_design_20261211.md §2.1): the dirty product
// write is accepted only for the claim that is still current: the row's
// revision equals the request's, the row is running, and its claim owner is
// the request's Owner. The re-parse cleanup's revision bump refuses a held
// worker; a reclaimed or recreated row refuses it by state or owner.

// rc649DirtyWrite runs the held worker's product write: one new page with its
// complete plan.
func rc649DirtyWrite(t *testing.T, request knowledge_compile.WikiDirtyRequest) {
	t.Helper()
	states := []kc.WikiMapActiveState{dirtyWikiReconcileState(t, "plan", "entity/new")}
	if err := replaceDirtyWikiProducts(t.Context(), request, []map[string]any{dirtyWikiReconcilePage("new", "entity/new")},
		[]string{"entity/new"}, nil, states, false); err != nil {
		t.Fatalf("replaceDirtyWikiProducts: %v", err)
	}
}

func rc649DirtyRow(t *testing.T) entity.WikiDocumentDirty {
	t.Helper()
	var row entity.WikiDocumentDirty
	if err := kcWiringDeps.DB.Where("document_id = ?", "document").First(&row).Error; err != nil {
		t.Fatalf("load the dirty row: %v", err)
	}
	return row
}

func rc649UseDirtyDB(t *testing.T) {
	t.Helper()
	previous := dao.DB
	dao.DB = kcWiringDeps.DB
	t.Cleanup(func() { dao.DB = previous })
}

// R8: the row is running under the request's owner at the request's
// revision, so only the bump can refuse the write. Second cell: the row was
// deleted and marked again (revision 1, pending); a request at revision 1 is
// still refused.
func TestRC649R8BumpRefusesTheHeldWorkersWrite(t *testing.T) {
	t.Run("bumped", func(t *testing.T) {
		eng, publisher, request := dirtyWikiReconcileSetup(t)
		rc649UseDirtyDB(t)
		if err := knowledge_compile.BumpWikiDocumentDirtyRevision(t.Context(), request.DocumentID); err != nil {
			t.Fatalf("bump: %v", err)
		}
		rc649DirtyWrite(t, request)
		row := rc649DirtyRow(t)
		if eng.rows["new"] != nil || eng.writes != 0 || publisher.calls != 0 || row.Revision != request.Revision+1 {
			t.Errorf("after the bump: inserted %v, writes %d, completions %d, revision %d; want no write, no completion, revision %d",
				eng.rows["new"] != nil, eng.writes, publisher.calls, row.Revision, request.Revision+1)
		}
	})
	t.Run("deleted and marked again", func(t *testing.T) {
		eng, publisher, request := dirtyWikiReconcileSetup(t)
		rc649UseDirtyDB(t)
		if err := kcWiringDeps.DB.Where("document_id = ?", request.DocumentID).Delete(&entity.WikiDocumentDirty{}).Error; err != nil {
			t.Fatal(err)
		}
		if err := knowledge_compile.MarkWikiDocumentDirty(t.Context(), request.TenantID, request.DatasetID, request.DocumentID, nil, 0); err != nil {
			t.Fatalf("mark: %v", err)
		}
		request.Revision = 1
		rc649DirtyWrite(t, request)
		row := rc649DirtyRow(t)
		if eng.rows["new"] != nil || eng.writes != 0 || publisher.calls != 0 || row.Revision != 1 || row.State != entity.WikiDirtyStatePending {
			t.Errorf("after delete and mark: inserted %v, writes %d, completions %d, row %d/%s; want no write, no completion, 1/pending",
				eng.rows["new"] != nil, eng.writes, publisher.calls, row.Revision, row.State)
		}
	})
}

// R8h: the revision matches the request's in every cell; (a) the row is
// pending (with the request's owner, so that only the state check refuses),
// (b) running under another owner, (c) running under the request's owner, the
// accepted cell.
func TestRC649R8hOwnerAndStateGateTheWrite(t *testing.T) {
	for _, tc := range []struct {
		name, state, owner string
		accepted           bool
	}{
		{"a pending", entity.WikiDirtyStatePending, "worker", false},
		{"b another owner", entity.WikiDirtyStateRunning, "other-worker", false},
		{"c the request's owner", entity.WikiDirtyStateRunning, "worker", true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			eng, publisher, request := dirtyWikiReconcileSetup(t)
			if err := kcWiringDeps.DB.Model(&entity.WikiDocumentDirty{}).Where("document_id = ?", request.DocumentID).
				Updates(map[string]any{"state": tc.state, "claim_owner": tc.owner}).Error; err != nil {
				t.Fatal(err)
			}
			rc649DirtyWrite(t, request)
			row := rc649DirtyRow(t)
			if row.Revision != request.Revision || row.State != tc.state || row.ClaimOwner != tc.owner {
				t.Errorf("dirty row = %d/%s/%q, want %d/%s/%q unchanged", row.Revision, row.State, row.ClaimOwner, request.Revision, tc.state, tc.owner)
			}
			inserted := eng.rows["new"] != nil
			if tc.accepted && (!inserted || publisher.calls != 1) {
				t.Errorf("accepted write: inserted %v, completions %d; want the page and one completion", inserted, publisher.calls)
			}
			if !tc.accepted && (inserted || eng.writes != 0 || publisher.calls != 0) {
				t.Errorf("refused write: inserted %v, writes %d, completions %d; want none", inserted, eng.writes, publisher.calls)
			}
		})
	}
}
