package service

import (
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/testutil"
)

// TestEnrichmentRowNeverMakesAPurgeCandidate pins P12 (service half, RC-45): a
// -1 enrichment row of a COMPLETED fork document, and the only ledger row of a
// STOPPED one, never make the document a purge candidate; the sweep leaves both
// documents' counts and rows alone.
func TestEnrichmentRowNeverMakesAPurgeCandidate(t *testing.T) {
	db := testutil.SetupTestDB(t)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))
	seed := func(kb, doc, task, status string) {
		testutil.SeedTestData(t, db, testutil.WithTenantID("tenant-"+kb), testutil.WithKBID(kb), testutil.WithDocID(doc), testutil.WithTaskID(task))
		for _, step := range []func() error{
			func() error {
				return db.Model(&entity.IngestionTask{}).Where("id = ?", task).Update("status", status).Error
			},
			func() error {
				return db.Create(&entity.Task{ID: "enrich-" + doc, DocID: doc, TaskType: forkrun.EnrichmentTaskType,
					FromPage: 100000000, ToPage: 100000000, Progress: -1}).Error
			},
			func() error {
				return db.Model(&entity.Document{}).Where("id = ?", doc).Updates(map[string]any{"chunk_num": 3, "token_num": 30, "progress": 1}).Error
			},
			func() error {
				return db.Create(&entity.ForkDatasetProfile{KbID: kb, Profile: entity.ForkProfileV1}).Error
			},
		} {
			if err := step(); err != nil {
				t.Fatal(err)
			}
		}
	}
	seed("kb-done", "doc-done", "task-done", common.COMPLETED)
	seed("kb-stopped", "doc-stopped", "task-stopped", common.STOPPED)
	candidates, err := forkPurgeCandidates(t.Context(), db, "")
	if err != nil || len(candidates) != 0 {
		t.Fatalf("candidates = %+v, %v; an enrichment row is not a range ledger row", candidates, err)
	}
	purger := &recordingPurger{}
	ingestor := newUnitIngestor("test", 1, []string{"pdf"})
	ingestor.fork = &forkrun.Runner{Purger: purger}
	useRunLocks(t, func(string, string) (forkrun.Lock, error) { return fakeForkLock{acquire: true, renew: true}, nil })
	ingestor.sweepForkPurges(db)
	if len(purger.docs) != 0 {
		t.Fatalf("swept %v; want no purge", purger.docs)
	}
	for _, id := range []string{"doc-done", "doc-stopped"} {
		var doc entity.Document
		if err := db.First(&doc, "id = ?", id).Error; err != nil || doc.ChunkNum != 3 || doc.TokenNum != 30 || doc.Progress != 1 {
			t.Fatalf("%s = chunks %d tokens %d progress %v (%v); want untouched", id, doc.ChunkNum, doc.TokenNum, doc.Progress, err)
		}
		var rows int64
		db.Model(&entity.Task{}).Where("doc_id = ? AND task_type = ?", id, forkrun.EnrichmentTaskType).Count(&rows)
		if rows != 1 {
			t.Fatalf("%s task rows = %d; want its enrichment row kept", id, rows)
		}
	}
}
