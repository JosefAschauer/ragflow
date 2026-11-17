package forkrun

import (
	"context"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
)

// TestEnrichmentRowScopeEndsTouchNoRecord pins rule 6: a run that ended
// waiting at row scope (an unusable reply, an interruption) adds its cost to
// the row and writes no resource record, not even the suspect stage.
func TestEnrichmentRowScopeEndsTouchNoRecord(t *testing.T) {
	for _, tc := range []EnrichmentTerminal{
		{Progress: -1, Cause: EnrichmentWaiting, Class: WaitUnusable, Resource: "vlm", Duration: 40, Message: "unusable"},
		{Progress: -1, Cause: EnrichmentWaiting, Class: WaitInterrupted, Duration: 40, Message: "interrupted"},
	} {
		t.Run(tc.Class, func(t *testing.T) {
			db := sweepDB(t, common.COMPLETED)
			rows := EnrichmentRows{DB: db}
			queuedRow(t, db, "doc-1", "row", EnrichmentVerdict{})
			row, v := claim(t, rows, "row", EnrichmentClaimed)
			if applied, err := rows.Finish(context.Background(), row, v, tc); err != nil || !applied {
				t.Fatalf("finish %v %v", applied, err)
			}
			var holds []entity.ForkResourceHold
			if err := db.Where("suspect_doc <> '' OR open = ? OR failed_seconds <> 0", true).Find(&holds).Error; err != nil || len(holds) != 0 {
				t.Fatalf("records %+v, %v; want none written", holds, err)
			}
			if _, sv := enrichmentRow(t, db, "row"); sv.FailedSeconds != 40 || sv.Wait == nil || sv.Wait.Class != tc.Class {
				t.Fatalf("row verdict %+v", sv)
			}
		})
	}
}

// TestEnrichmentClaimInterruptsARowOfAnEarlierBuild pins the interrupted
// rule's predicate: a 0.01 row claimed before executions were counted (any
// retry_count) still waits, interrupted, instead of sitting as a duplicate.
func TestEnrichmentClaimInterruptsARowOfAnEarlierBuild(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	sweepRow(t, db, "row", 0.01, 5, EnrichmentVerdict{Published: true})
	claim(t, EnrichmentRows{DB: db}, "row", EnrichmentInterrupted)
	if row, v := enrichmentRow(t, db, "row"); row.Progress != -1 || v.Wait == nil || v.Wait.Class != WaitInterrupted {
		t.Fatalf("row %v %+v", row.Progress, v)
	}
}
