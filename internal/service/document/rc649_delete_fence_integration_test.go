//go:build integration

package document

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"os"
	"testing"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	"ragflow/internal/ingestion/knowledge_compile"
	"ragflow/internal/service/nav"
	"ragflow/internal/service/nlp"
)

// F1c (RC-649 U1 review r1 fold, rc649_fix_design_20261211.md "Fold of the U1
// diff review r1"): document delete against a dirty Wiki compile whose
// product write was accepted, on two real services and the real consumer:
// the production MySQL scheduler (InitializePublisher) with the document
// tables and wiki_document_dirty on the mysql runner's throwaway database, and
// the lab's qdrant-go through the router (an upstream-kind dataset), with the
// production nav service. Run it
// through the mysql runner with the Qdrant pair added, as the P0 pins are run
// (header of knowledge_compile/rc649_p0_integration_test.go); never
// localhost:6333, production's Qdrant.
//
// The compile's write (a hidden doc-level wiki_page of the document) lands at
// bump 2, after the first sweep (cell 2). Its doc_completed is published late,
// just before the final sweep, and the consumer drains the backlog at that
// point; after the delete the consumer drains again, then a second
// doc_completed is appended (cell 4) and drained. End state after each drain:
// no row with doc_id = the document, no dataset-level row whose
// source_doc_ids names it, and no Wiki contribution of it.
func TestRC649F1cDocumentDeleteFenceOnTheRealConsumer(t *testing.T) {
	endpoint, run := os.Getenv("U7IT_QDRANT_URL"), os.Getenv("U7IT_RUN")
	if endpoint == "" && run == "" {
		t.Skip("U7IT_QDRANT_URL and U7IT_RUN are unset (the lab qdrant-go runner sets them)")
	}
	if !rc649U7ITRun.MatchString(run) {
		t.Fatalf("refusing run id %q", run)
	}
	tenant, kb, docID := "u7it"+run, "rc649f1c", "doc-1"
	base := "ragflow_" + tenant
	ctx := context.Background()

	db := mysqltest.Open(t, "rc649_f1c_it", "")
	if err := db.AutoMigrate(&entity.Document{}, &entity.Knowledgebase{}, &entity.ForkDatasetProfile{},
		&entity.ForkDocumentConfig{}, &entity.ForkObjectInventory{}, &entity.PipelineOperationLog{}, &entity.Task{},
		&entity.IngestionTask{}, &entity.IngestionTaskLog{}, &entity.File2Document{}, &entity.File{},
		&entity.FileCommit{}, &entity.FileCommitItem{}, &entity.User{}, &entity.Tenant{}, &entity.UserTenant{},
		&entity.WikiDocumentDirty{}, &entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{},
		&entity.KnowledgeCompileInflight{}); err != nil {
		t.Fatal(err)
	}
	pushServiceDB(t, db)
	insertTestKB(t, kb, tenant, 1, 10, 5)
	insertTestDoc(t, docID, kb, 10, 5)
	if err := db.Create(&entity.WikiDocumentDirty{DocumentID: docID, DatasetID: kb, TenantID: tenant, Revision: 3,
		RunAfter: time.Now(), State: entity.WikiDirtyStateRunning, ClaimOwner: "worker"}).Error; err != nil {
		t.Fatal(err)
	}
	previous := knowledge_compile.DefaultPublisher()
	knowledge_compile.SetScheduler(nil)
	knowledge_compile.InitializePublisher(db, nil)
	t.Cleanup(func() { knowledge_compile.SetScheduler(previous) })
	claimer := knowledge_compile.DefaultClaimer()
	if claimer == nil {
		t.Fatal("fixture: no claimer after InitializePublisher")
	}

	t.Cleanup(forkmode.Set(true))
	eng, err := engine.NewQdrantEngineForIntegration(endpoint, func() *gorm.DB { return db })
	if err != nil {
		t.Fatal(err)
	}
	if exists, err := eng.ChunkStoreExists(ctx, base, kb); err != nil || exists {
		t.Fatalf("store %s/%s exists before the test: %v, %v", base, kb, exists, err)
	}
	if err := eng.CreateChunkStore(ctx, base, kb, 4, "naive", "English"); err != nil {
		t.Fatalf("create store: %v", err)
	}
	t.Cleanup(func() {
		if err := eng.DropChunkStore(context.Background(), base, kb); err != nil {
			t.Errorf("drop store %s/%s: %v", base, kb, err)
		}
	})
	// The production nav service, reaching the store through engine.Get().
	t.Cleanup(engine.InstallForIntegration(eng))
	previousNav := nav.GetNavService()
	nav.SetNavService(nlp.NewNavService(nil))
	t.Cleanup(func() { nav.SetNavService(previousNav) })
	vec := common.VectorColumnName(4)
	page := func(id, slug, title string) map[string]any {
		return map[string]any{"id": id, "doc_id": docID, "kb_id": kb, "available_int": 0,
			"compile_kwd": "wiki", "scope_kwd": "doc", "type_kwd": "wiki_page", "slug_kwd": "entity/" + slug,
			"page_type_kwd": "entity", "title_kwd": title, "content_with_weight": "# " + title + "\n\nBody of " + title,
			vec: []float32{1, 0.5, 0.25, 0.125}}
	}
	// The document's source chunk and its compiled doc-level Wiki page.
	if _, err := eng.InsertChunks(ctx, []map[string]any{
		{"id": "rc649f1c_src", "doc_id": docID, "kb_id": kb, "available_int": 1, "content_with_weight": "source",
			vec: []float32{0.125, 0.25, 0.5, 1}},
		page("rc649f1c_alpha", "alpha", "Alpha"),
	}, base, kb, ""); err != nil {
		t.Fatalf("seed rows: %v", err)
	}

	consumer := knowledge_compile.NewConsumer(claimer,
		knowledge_compile.WithStorage(eng, db),
		knowledge_compile.WithDeduperFactory(func(context.Context, string) (knowledge_compile.Deduper, error) {
			return knowledge_compile.NewNoopDeduper(), nil
		}),
		knowledge_compile.WithPollInterval(100*time.Millisecond))
	drain := func(when string) {
		t.Helper()
		runCtx, cancel := context.WithCancel(ctx)
		done := make(chan struct{})
		go func() {
			defer close(done)
			consumer.Run(runCtx)
		}()
		defer func() {
			cancel()
			<-done
		}()
		deadline := time.Now().Add(60 * time.Second)
		for {
			var backlog, inflight int64
			var row entity.KnowledgeCompileDataset
			db.Model(&entity.KnowledgeCompileBacklog{}).Where("dataset_id = ?", kb).Count(&backlog)
			db.Model(&entity.KnowledgeCompileInflight{}).Where("dataset_id = ?", kb).Count(&inflight)
			rowErr := db.Where("dataset_id = ?", kb).Take(&row).Error
			if backlog == 0 && inflight == 0 && (rowErr != nil || row.ClaimToken == "") {
				return
			}
			if time.Now().After(deadline) {
				t.Fatalf("%s: the consumer did not drain the backlog: backlog %d, inflight %d, state %q, error_msg %q",
					when, backlog, inflight, row.State, row.ErrorMsg)
			}
			time.Sleep(100 * time.Millisecond)
		}
	}
	contributionID := func() string {
		sum := sha256.Sum256([]byte(kb + "\x00" + docID + "\x00wiki-contribution"))
		return hex.EncodeToString(sum[:])
	}()
	scan := func(filter map[string]any) []string {
		t.Helper()
		res, err := eng.Search(ctx, &types.SearchRequest{IndexNames: []string{base}, KbIDs: []string{kb},
			SelectFields: []string{"id"}, Filter: filter, IncludeUnavailable: true, Limit: 1000})
		if err != nil {
			t.Fatalf("scan %v: %v", filter, err)
		}
		var ids []string
		for _, c := range res.Chunks {
			if id, _ := c["id"].(string); id != "" {
				ids = append(ids, id)
			}
		}
		return ids
	}
	assertGone := func(when string) {
		t.Helper()
		if left := scan(map[string]any{"doc_id": []string{docID}}); len(left) != 0 {
			t.Errorf("%s: rows of %s = %v, want none", when, docID, left)
		}
		if merged := scan(map[string]any{"source_doc_ids": []string{docID}}); len(merged) != 0 {
			t.Errorf("%s: dataset-level rows naming %s = %v, want none", when, docID, merged)
		}
		if contribution := scan(map[string]any{"id": []string{contributionID}}); len(contribution) != 0 {
			t.Errorf("%s: Wiki contribution of %s = %v, want none", when, docID, contribution)
		}
	}

	// The accepted write lands at bump 2; the real bump then runs.
	previousBump := bumpWikiDirtyRevision
	bumps := 0
	bumpWikiDirtyRevision = func(ctx context.Context, documentID string) error {
		bumps++
		if bumps == 2 {
			if _, err := eng.InsertChunks(ctx, []map[string]any{page("rc649f1c_beta", "beta", "Beta")}, base, kb, ""); err != nil {
				t.Errorf("fixture: land the accepted write: %v", err)
			}
		}
		return previousBump(ctx, documentID)
	}
	t.Cleanup(func() { bumpWikiDirtyRevision = previousBump })

	svc := testDocumentService(t)
	svc.docEngine = &rc649FinalSweepHook{DocEngine: eng, hook: func() {
		// The write's doc_completed is published late, and the consumer
		// takes the backlog, before the final sweep.
		if err := knowledge_compile.PublishCompleted(ctx, tenant, kb, docID, []string{"wiki"}, nil); err != nil {
			t.Errorf("fixture: publish the late doc_completed: %v", err)
		}
		drain("before the final sweep")
		// The consumer merged the accepted write: what the later doc_deleted
		// has to retract.
		if merged := scan(map[string]any{"source_doc_ids": []string{docID}}); len(merged) == 0 {
			t.Errorf("fixture: no dataset-level row names %s after the late doc_completed; the merge did not run", docID)
		}
	}}
	if err := svc.deleteDocumentFull(ctx, docID); err != nil {
		t.Fatalf("deleteDocumentFull: %v", err)
	}
	if bumps != 2 {
		t.Errorf("bumps = %d, want 2", bumps)
	}
	var dirty entity.WikiDocumentDirty
	if err := db.Where("document_id = ?", docID).Take(&dirty).Error; err != nil || dirty.Revision != 5 {
		t.Errorf("dirty row = %+v (err %v), want revision 5 (both bumps on MySQL)", dirty, err)
	}
	drain("after the delete")
	assertGone("after the delete")
	if err := knowledge_compile.PublishCompleted(ctx, tenant, kb, docID, []string{"wiki"}, nil); err != nil {
		t.Fatalf("publish the second doc_completed: %v", err)
	}
	drain("after the second doc_completed")
	assertGone("after the second doc_completed")
}

// rc649FinalSweepHook runs hook once, before the document delete's second
// {doc_id} sweep (the final pass).
type rc649FinalSweepHook struct {
	engine.DocEngine
	sweeps int
	hook   func()
}

func (e *rc649FinalSweepHook) DeleteChunks(ctx context.Context, condition map[string]any, indexName, datasetID string) (int64, error) {
	if _, ok := condition["doc_id"]; ok && len(condition) == 1 {
		e.sweeps++
		if e.sweeps == 2 {
			e.hook()
		}
	}
	return e.DocEngine.DeleteChunks(ctx, condition, indexName, datasetID)
}
