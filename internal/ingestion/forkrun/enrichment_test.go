package forkrun

import (
	"context"
	"testing"

	"ragflow/internal/entity"
)

// TestEnrichmentRowsStayOutOfTheLedgerAndGoWithThePurge pins P12 (forkrun half,
// RC-45): an enrichment row of a document is not a prior-run range
// (SQLStore.Ledger reads the empty task_type only), a purge of another document leaves
// it and its decisions, and a purge of its own document deletes both with the
// range ledger.
func TestEnrichmentRowsStayOutOfTheLedgerAndGoWithThePurge(t *testing.T) {
	db := purgeDB(t)
	for _, row := range []any{
		&entity.Task{ID: "enrich-1", DocID: "doc-1", TaskType: EnrichmentTaskType, FromPage: 100000000, ToPage: 100000000, Progress: -1},
		&entity.Task{ID: "enrich-2", DocID: "doc-2", TaskType: EnrichmentTaskType, FromPage: 100000000, ToPage: 100000000, Progress: 1},
		&entity.Task{ID: "raptor-1", DocID: "doc-1", TaskType: "raptor"},
		&entity.ForkEnrichmentDecision{KbID: "kb1", DocID: "doc-1", Field: "0123456789abcdef", Decision: "abstain"},
		&entity.ForkEnrichmentDecision{KbID: "kb1", DocID: "doc-2", Field: "0123456789abcdef", Decision: "split"},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	ledger, err := SQLStore{DB: db}.Ledger(context.Background(), "doc-1")
	if err != nil || len(ledger) != 1 || ledger[0].ID != "range-1" {
		t.Fatalf("ledger of doc-1 = %v, %v; want the range row only", ledger, err)
	}
	purger := EnginePurger{DB: db, Engine: &purgeEngine{}, Objects: &purgeStorage{}}
	// The purge engine fake answers doc-1 only; doc-2's purge is the "other
	// document" of the pin, seen through its rows.
	if err := purger.PurgeDocument(context.Background(), "t1", "kb1", "doc-1"); err != nil {
		t.Fatal(err)
	}
	var left []entity.Task
	if err := db.Order("id").Find(&left).Error; err != nil {
		t.Fatal(err)
	}
	ids := []string{}
	for _, row := range left {
		ids = append(ids, row.ID)
	}
	// raptor-1 is a task kind the purge does not own (no lab writer); it stays.
	if len(ids) != 3 || ids[0] != "enrich-2" || ids[1] != "other" || ids[2] != "raptor-1" {
		t.Fatalf("task rows after doc-1's purge = %v; want doc-2's rows and the foreign kind only", ids)
	}
	var decisions []entity.ForkEnrichmentDecision
	if err := db.Find(&decisions).Error; err != nil || len(decisions) != 1 || decisions[0].DocID != "doc-2" {
		t.Fatalf("decisions after doc-1's purge = %+v, %v; want doc-2's only", decisions, err)
	}
}
