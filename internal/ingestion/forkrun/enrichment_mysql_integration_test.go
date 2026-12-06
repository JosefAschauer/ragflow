//go:build integration

package forkrun

import (
	"context"
	"fmt"
	"sync"
	"testing"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
)

// The lock pins of the enrichment resource records (unit 4 design §5.2, review
// r2 R2-4; pins 28, 50 and the opposite-order pin). They run on the MySQL
// server of FORKQUERY_TEST_MYSQL_DSN (never the lab's database), one package
// at a time (docker/go-lab-mysql-it.sh).

func enrichmentMySQL(t *testing.T, database string, docs int) *gorm.DB {
	t.Helper()
	db := mysqltest.Open(t, database, "")
	if err := db.AutoMigrate(&entity.Task{}, &entity.Document{}, &entity.IngestionTask{}, &entity.ForkResourceHold{},
		&entity.ForkDatasetProfile{}, &entity.Knowledgebase{}); err != nil {
		t.Fatal(err)
	}
	for _, row := range []any{&entity.ForkDatasetProfile{KbID: "kb1", Profile: entity.ForkProfileV1, SettingsGeneration: 5},
		&entity.Knowledgebase{ID: "kb1", TenantID: "t1", Name: "kb", EmbdID: "embd", CreatedBy: "u"}} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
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
		row, v, got, err := rows.Claim(context.Background(), id, BaseEnrichmentKeys().Declared(), "")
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
