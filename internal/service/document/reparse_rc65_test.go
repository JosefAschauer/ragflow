package document

import (
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
)

// TestReparseClearOfAnActiveOrSettlingTask is the r36 observation pin for
// fork inv-223 (RC-65: POST /datasets/<id>/chunks refuses a re-parse while the
// prior parse is active or being cleaned). Go's single ingestion task row: a
// SCHEDULED (queued, not started) row is superseded and deleted before the new
// run; a RUNNING or STOPPING (mid-stop, still settling) row refuses the clear
// and keeps the row and the counters. A SCHEDULED row that starts running
// during the clear is refused by DeleteIfTerminal
// (TestClearDocumentParseResultsDoesNotClearResultsWhenTaskStartsRunning), so
// no row is deleted under a live run and no port is needed.
func TestReparseClearOfAnActiveOrSettlingTask(t *testing.T) {
	for _, c := range []struct {
		status  string
		refused bool
	}{
		{common.SCHEDULED, false},
		{common.RUNNING, true},
		{common.STOPPING, true},
	} {
		t.Run(c.status, func(t *testing.T) {
			db := setupServiceTestDB(t)
			pushServiceDB(t, db)
			insertTestKB(t, "kb-1", "tenant-1", 1, 10, 5)
			insertTestDoc(t, "doc-1", "kb-1", 10, 5)
			insertTestIngestionTaskWithStatus(t, "task-1", "user-1", "doc-1", "kb-1", c.status)
			ctx := t.Context()
			doc, err := dao.NewDocumentDAO().GetByID(ctx, db, "doc-1")
			if err != nil {
				t.Fatalf("get doc: %v", err)
			}
			svc := testDocumentService(t)
			err = svc.clearDocumentParseResults(ctx, doc, "tenant-1", taskTerminalMessageSuperseded)
			task, _ := svc.ingestionTaskDAO.GetByDocumentID(ctx, db, "doc-1")
			if !c.refused {
				if err != nil || task != nil {
					t.Fatalf("%s: err %v, task left %+v", c.status, err, task)
				}
				return
			}
			if err == nil || !strings.Contains(err.Error(), "stop it and wait for a terminal state") {
				t.Fatalf("%s: clear not refused: %v", c.status, err)
			}
			if task == nil || task.Status != c.status {
				t.Fatalf("%s: task changed: %+v", c.status, task)
			}
			updated, _ := dao.NewDocumentDAO().GetByID(ctx, db, "doc-1")
			if updated.TokenNum != 10 || updated.ChunkNum != 5 {
				t.Fatalf("%s: counters cleared: token %d chunk %d", c.status, updated.TokenNum, updated.ChunkNum)
			}
		})
	}
}
