//go:build integration

package forkrun

import (
	"context"
	"fmt"
	"sync"
	"testing"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkindex"
)

// The lock pins of the enrichment resource records (unit 4 design §5.2, review
// r2 R2-4; pins 28, 50 and the opposite-order pin). They run on the MySQL
// server of FORKQUERY_TEST_MYSQL_DSN (never the lab's database), one package
// at a time (docker/go-lab-mysql-it.sh).

func enrichmentMySQL(t *testing.T, database string, docs int) *gorm.DB {
	t.Helper()
	db := mysqltest.Open(t, database, "")
	if err := db.AutoMigrate(&entity.Task{}, &entity.Document{}, &entity.IngestionTask{}, &entity.ForkResourceHold{},
		&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb1", Profile: entity.ForkProfileV1, SettingsGeneration: 5}).Error; err != nil {
		t.Fatal(err)
	}
	generation := "gen-1"
	for i := 0; i < docs; i++ {
		docID := fmt.Sprintf("doc-%02d", i)
		if err := db.Create(&entity.Document{ID: docID, KbID: "kb1", ParserID: "naive", Type: "pdf", ParserConfig: entity.JSONMap{},
			Progress: 1}).Error; err != nil {
			t.Fatal(err)
		}
		if err := db.Create(&entity.IngestionTask{ID: "task-" + docID, DocumentID: docID, DatasetID: "kb1", Status: common.COMPLETED,
			PipelineLogID: &generation}).Error; err != nil {
			t.Fatal(err)
		}
	}
	return db
}

// claimedRows queues and claims one row per document.
func claimedRows(t *testing.T, db *gorm.DB, docs int) ([]*entity.Task, []EnrichmentVerdict) {
	t.Helper()
	rows := EnrichmentRows{DB: db}
	var tasks []*entity.Task
	var verdicts []EnrichmentVerdict
	for i := 0; i < docs; i++ {
		docID, id := fmt.Sprintf("doc-%02d", i), fmt.Sprintf("row-%02d", i)
		if err := db.Create(enrichmentRowOf(docID, id, 0, EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7", Published: true})).Error; err != nil {
			t.Fatal(err)
		}
		row, v, got, err := rows.Claim(context.Background(), id, BaseEnrichmentKeys().Declared())
		if err != nil || got != EnrichmentClaimed {
			t.Fatalf("claim %s: %q %v", id, got, err)
		}
		tasks, verdicts = append(tasks, row), append(verdicts, v)
	}
	return tasks, verdicts
}

// TestEnrichmentConcurrentFinishesSumOnMySQL pins pin 28 and R2-4's absent
// record: N finishes at the start of an outage, all failing on one resource
// whose record does not exist yet, each from another document: none is lost
// to a gap-lock deadlock or a lost update; the record opens and sums every
// cost.
func TestEnrichmentConcurrentFinishesSumOnMySQL(t *testing.T) {
	const n = 8
	db := enrichmentMySQL(t, "u4enrich_finish_sum_it", n)
	tasks, verdicts := claimedRows(t, db, n)
	if err := db.Where("1 = 1").Delete(&entity.ForkResourceHold{}).Error; err != nil {
		t.Fatal(err)
	}
	rows := EnrichmentRows{DB: db}
	var wg sync.WaitGroup
	errs := make([]error, n)
	for i := 0; i < n; i++ {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			applied, err := rows.Finish(context.Background(), tasks[i], verdicts[i], EnrichmentTerminal{Progress: -1, Cause: EnrichmentWaiting,
				Class: WaitUnavailable, Resource: "runtime:8000", Duration: float64(i + 1), Message: "unavailable"})
			if err == nil && !applied {
				err = fmt.Errorf("not applied")
			}
			errs[i] = err
		}(i)
	}
	wg.Wait()
	for i, err := range errs {
		if err != nil {
			t.Fatalf("finish %d: %v", i, err)
		}
	}
	var h entity.ForkResourceHold
	if err := db.Where("resource = ?", "runtime:8000").Take(&h).Error; err != nil {
		t.Fatal(err)
	}
	if !h.Open || h.FailedSeconds != n*(n+1)/2 {
		t.Fatalf("record %+v; want open with the sum %d", h, n*(n+1)/2)
	}
}

// TestEnrichmentOppositeOrderFinishesOnMySQL pins R2-4's lock order: pairs of
// finishes that lock the same two records from opposite sides (one fails on A
// and proves B, the other fails on B and proves A) never meet a lock conflict
// they cannot finish: every finish applies.
func TestEnrichmentOppositeOrderFinishesOnMySQL(t *testing.T) {
	const pairs = 10
	db := enrichmentMySQL(t, "u4enrich_finish_order_it", 2*pairs)
	tasks, verdicts := claimedRows(t, db, 2*pairs)
	rows := EnrichmentRows{DB: db}
	now := time.Now()
	var wg sync.WaitGroup
	errs := make([]error, 2*pairs)
	for i := 0; i < 2*pairs; i++ {
		failOn, prove := "a:1", "b:1"
		if i%2 == 1 {
			failOn, prove = prove, failOn
		}
		wg.Add(1)
		go func(i int, failOn, prove string) {
			defer wg.Done()
			_, errs[i] = rows.Finish(context.Background(), tasks[i], verdicts[i], EnrichmentTerminal{Progress: -1, Cause: EnrichmentWaiting,
				Class: WaitUnavailable, Resource: failOn, Duration: 1, Message: "unavailable",
				Evidence: map[string]forkindex.ResourceCall{prove: {Any: now, Work: now}}})
		}(i, failOn, prove)
	}
	wg.Wait()
	for i, err := range errs {
		if err != nil {
			t.Fatalf("finish %d: %v", i, err)
		}
	}
}

// TestEnrichmentTwoReleasesTakeOneTrialOnMySQL pins pin 50: two sweeps (two
// ingestors) release two waiting rows of different documents against one open,
// due hold at once: exactly one becomes its trial.
func TestEnrichmentTwoReleasesTakeOneTrialOnMySQL(t *testing.T) {
	db := enrichmentMySQL(t, "u4enrich_release_it", 2)
	past := time.Now().Add(-time.Hour).UnixMilli()
	if err := db.Create(&entity.ForkResourceHold{Resource: "store", Open: true, FailedSeconds: 1, LastEnd: past, Since: past}).Error; err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 2; i++ {
		v := EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7", Published: true, Cause: EnrichmentWaiting,
			Resources: BaseEnrichmentKeys().Declared(), Wait: &EnrichmentWait{Class: WaitUnavailable, Resource: "store", LastEnd: past, Since: past}}
		if err := db.Create(enrichmentRowOf(fmt.Sprintf("doc-%02d", i), fmt.Sprintf("row-%02d", i), -1, v)).Error; err != nil {
			t.Fatal(err)
		}
	}
	rows := EnrichmentRows{DB: db}
	var wg sync.WaitGroup
	outcomes := make([]string, 2)
	errs := make([]error, 2)
	start := make(chan struct{})
	for i := 0; i < 2; i++ {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			<-start
			outcomes[i], errs[i] = rows.SweepRow(context.Background(), &recordingPublisher{}, fmt.Sprintf("row-%02d", i), EnrichmentSweep{})
		}(i)
	}
	close(start)
	wg.Wait()
	requeued := 0
	for i := range outcomes {
		if errs[i] != nil {
			t.Fatalf("release %d: %v", i, errs[i])
		}
		if outcomes[i] == EnrichmentRequeued {
			requeued++
		}
	}
	var h entity.ForkResourceHold
	if err := db.Where("resource = ?", "store").Take(&h).Error; err != nil {
		t.Fatal(err)
	}
	var queued int64
	db.Model(&entity.Task{}).Where("progress = 0").Count(&queued)
	if requeued != 1 || queued != 1 || h.TrialRow == "" {
		t.Fatalf("requeued %d, queued rows %d, trial %q; want exactly one trial", requeued, queued, h.TrialRow)
	}
}
