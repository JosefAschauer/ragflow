package task

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"testing"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/entity"
	kc "ragflow/internal/ingestion/component/knowledge_compiler/common"
	"ragflow/internal/ingestion/knowledge_compile"
)

// RC-787 U1: the delete's revoke of running wiki-dirty claims, the dirty-write
// fence's lease check, and the kc-row creation guard seen from the dirty write.

func rc787DirtyProducts(t *testing.T) ([]map[string]any, []kc.WikiMapActiveState) {
	t.Helper()
	return []map[string]any{dirtyWikiReconcilePage("new", "entity/new")},
		[]kc.WikiMapActiveState{dirtyWikiReconcileState(t, "plan", "entity/new")}
}

func rc787MigrateQueues(t *testing.T) {
	t.Helper()
	if err := kcWiringDeps.DB.AutoMigrate(&entity.KnowledgeCompileBacklog{}, &entity.KnowledgeCompileInflight{}); err != nil {
		t.Fatal(err)
	}
}

// W2: a running claim at the revoke is reset; the in-flight product write finds
// the claim gone and writes no products and publishes nothing. A running row of
// another dataset is left alone.
func TestRC787W2_RevokeResetsARunningClaimAndTheWriteIsRefused(t *testing.T) {
	eng, publisher, request := dirtyWikiReconcileSetup(t)
	rc649UseDirtyDB(t)
	if err := kcWiringDeps.DB.Create(&entity.WikiDocumentDirty{DocumentID: "other-document", DatasetID: "other-dataset", TenantID: "tenant",
		Revision: 1, AffectedChunkIDs: "[]", RunAfter: time.Now(), State: entity.WikiDirtyStateRunning, ClaimOwner: "worker"}).Error; err != nil {
		t.Fatal(err)
	}
	if err := knowledge_compile.RevokeWikiDirtyClaims(t.Context(), request.DatasetID); err != nil {
		t.Fatalf("RevokeWikiDirtyClaims: %v", err)
	}
	if row := rc649DirtyRow(t); row.State != entity.WikiDirtyStatePending || row.ClaimOwner != "" || row.ClaimExpiresAt != nil {
		t.Fatalf("revoked row = %s/%q/%v, want pending with no claim", row.State, row.ClaimOwner, row.ClaimExpiresAt)
	}
	var other entity.WikiDocumentDirty
	if err := kcWiringDeps.DB.Where("document_id = ?", "other-document").First(&other).Error; err != nil ||
		other.State != entity.WikiDirtyStateRunning || other.ClaimOwner != "worker" {
		t.Fatalf("another dataset's row = %+v (err %v), want still running under worker", other, err)
	}
	rc649DirtyWrite(t, request)
	if eng.rows["new"] != nil || eng.writes != 0 || publisher.calls != 0 {
		t.Errorf("after the revoke: inserted %v, writes %d, completions %d; want none", eng.rows["new"] != nil, eng.writes, publisher.calls)
	}
}

// W4: a dirty write whose publish runs after the knowledgebase row is gone
// creates no scheduling row; with the row present the same write creates it.
func TestRC787W4_PublishAfterTheKnowledgebaseRowIsGoneCreatesNoRow(t *testing.T) {
	for _, tc := range []struct {
		name       string
		deleteKB   bool
		wantRows   int64
		wantBackog int64
	}{
		{"knowledgebase row present", false, 1, 1},
		{"knowledgebase row gone", true, 0, 0},
	} {
		t.Run(tc.name, func(t *testing.T) {
			eng, _, request := dirtyWikiReconcileSetup(t)
			db := kcWiringDeps.DB
			if err := db.AutoMigrate(&entity.KnowledgeCompileBacklog{}, &entity.KnowledgeCompileInflight{}); err != nil {
				t.Fatal(err)
			}
			knowledge_compile.SetScheduler(nil)
			knowledge_compile.InitializePublisher(db, nil)
			if tc.deleteKB {
				if err := db.Where("id = ?", request.DatasetID).Delete(&entity.Knowledgebase{}).Error; err != nil {
					t.Fatal(err)
				}
			}
			rc649DirtyWrite(t, request)
			if eng.rows["new"] == nil {
				t.Fatal("fixture: the product write did not run")
			}
			var rows, backlog int64
			if err := db.Model(&entity.KnowledgeCompileDataset{}).Where("dataset_id = ?", request.DatasetID).Count(&rows).Error; err != nil {
				t.Fatal(err)
			}
			if err := db.Model(&entity.KnowledgeCompileBacklog{}).Where("dataset_id = ?", request.DatasetID).Count(&backlog).Error; err != nil {
				t.Fatal(err)
			}
			if rows != tc.wantRows || backlog != tc.wantBackog {
				t.Errorf("scheduling rows %d, backlog entries %d; want %d, %d", rows, backlog, tc.wantRows, tc.wantBackog)
			}
		})
	}
}

// W9: under a live delete lease the fence returns an error wrapping
// ErrDatasetLeaseBusy (no products, no publish), and through the worker's error
// path the dirty row is pending again, not deleted.
func TestRC787W9_FenceRefusesUnderALiveDeleteLease(t *testing.T) {
	t.Run("the fence", func(t *testing.T) {
		eng, publisher, request := dirtyWikiReconcileSetup(t)
		rc649UseDirtyDB(t)
		rc787MigrateQueues(t)
		if _, err := knowledge_compile.BeginDeleteLease(t.Context(), request.DatasetID); err != nil {
			t.Fatalf("BeginDeleteLease: %v", err)
		}
		rows, states := rc787DirtyProducts(t)
		err := replaceDirtyWikiProducts(t.Context(), request, rows, []string{"entity/new"}, nil, states, false)
		if !errors.Is(err, knowledge_compile.ErrDatasetLeaseBusy) {
			t.Fatalf("replaceDirtyWikiProducts under a delete lease = %v, want ErrDatasetLeaseBusy", err)
		}
		if eng.rows["new"] != nil || eng.writes != 0 || publisher.calls != 0 {
			t.Errorf("refused write: inserted %v, writes %d, completions %d; want none", eng.rows["new"] != nil, eng.writes, publisher.calls)
		}
		if row := rc649DirtyRow(t); row.State != entity.WikiDirtyStateRunning || row.ClaimOwner != request.Owner {
			t.Errorf("dirty row after the refusal = %s/%q, want running under the claim, untouched", row.State, row.ClaimOwner)
		}
	})

	t.Run("through the worker's error path", func(t *testing.T) {
		eng, _, request := dirtyWikiReconcileSetup(t)
		rc649UseDirtyDB(t)
		rc787MigrateQueues(t)
		db := kcWiringDeps.DB
		if err := db.Model(&entity.WikiDocumentDirty{}).Where("document_id = ?", request.DocumentID).
			Updates(map[string]any{"state": entity.WikiDirtyStatePending, "claim_owner": "", "run_after": time.Now().Add(-time.Minute),
				"affected_chunk_ids": "[]"}).Error; err != nil {
			t.Fatal(err)
		}
		rows, states := rc787DirtyProducts(t)
		compiled := make(chan error, 1)
		var before string
		// The compiler runs after the worker's claim committed: the delete takes
		// its lease in that window, with no revoke, so only the fence can refuse.
		knowledge_compile.SetWikiDirtyCompiler(func(ctx context.Context, req knowledge_compile.WikiDirtyRequest) error {
			if _, err := knowledge_compile.BeginDeleteLease(ctx, req.DatasetID); err != nil {
				compiled <- err
				return err
			}
			before = rc787PublishState(t, db, req.DatasetID)
			err := replaceDirtyWikiProducts(ctx, req, rows, []string{"entity/new"}, nil, states, false)
			compiled <- err
			return err
		})
		t.Cleanup(func() { knowledge_compile.SetWikiDirtyCompiler(compileDirtyWikiDocument) })
		workerCtx, stop := context.WithCancel(t.Context())
		t.Cleanup(stop)
		if err := knowledge_compile.Provision(workerCtx, nil, db); err != nil {
			t.Fatal(err)
		}
		select {
		case err := <-compiled:
			if !errors.Is(err, knowledge_compile.ErrDatasetLeaseBusy) {
				t.Fatalf("the compile under the lease = %v, want ErrDatasetLeaseBusy", err)
			}
		case <-time.After(15 * time.Second):
			t.Fatal("the worker did not claim and compile the dirty row within 15s")
		}
		deadline := time.Now().Add(10 * time.Second)
		for {
			var row entity.WikiDocumentDirty
			err := db.Where("document_id = ?", request.DocumentID).First(&row).Error
			if err == nil && row.State == entity.WikiDirtyStatePending && row.ClaimOwner == "" && strings.Contains(row.ErrorMsg, "lease") {
				break
			}
			if time.Now().After(deadline) {
				t.Fatalf("dirty row after the refusal = %+v (err %v), want pending, unclaimed, with the refusal recorded, not deleted", row, err)
			}
			time.Sleep(100 * time.Millisecond)
		}
		// Provision installed the real scheduler, so publisher.calls cannot move:
		// the publish a missing fence would make shows in the scheduling row and
		// the backlog, snapshotted after the lease was taken and before the write.
		if eng.rows["new"] != nil || eng.writes != 0 {
			t.Errorf("refused write: inserted %v, writes %d; want none", eng.rows["new"] != nil, eng.writes)
		}
		if after := rc787PublishState(t, db, request.DatasetID); after != before {
			t.Errorf("publish state changed across the refusal: %s -> %s", before, after)
		}
	})
}

// rc787PublishState is what a publish writes for a dataset: its backlog entries
// and the scheduling row's queue position, state and claim attempts.
func rc787PublishState(t *testing.T, db *gorm.DB, datasetID string) string {
	t.Helper()
	var backlog int64
	if err := db.Model(&entity.KnowledgeCompileBacklog{}).Where("dataset_id = ?", datasetID).Count(&backlog).Error; err != nil {
		t.Error(err)
	}
	var row entity.KnowledgeCompileDataset
	if err := db.Where("dataset_id = ?", datasetID).Take(&row).Error; err != nil {
		t.Error(err)
	}
	return fmt.Sprintf("backlog=%d last_queue_position=%d state=%s attempts=%d", backlog, row.LastQueuePosition, row.State, row.ClaimAttempts)
}
