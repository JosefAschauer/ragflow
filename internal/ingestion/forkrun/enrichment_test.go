package forkrun

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"

	"gorm.io/gorm"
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

// enrichmentDB is purgeDB with the document and ingestion task tables.
func enrichmentDB(t *testing.T) *gorm.DB {
	t.Helper()
	db := purgeDB(t)
	if err := db.AutoMigrate(&entity.Document{}, &entity.IngestionTask{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.Document{ID: "doc-1", KbID: "kb1", ParserID: "naive", Type: "pdf", ParserConfig: entity.JSONMap{}}).Error; err != nil {
		t.Fatal(err)
	}
	return db
}

func enrichmentRow(t *testing.T, db *gorm.DB, id string) (*entity.Task, EnrichmentVerdict) {
	t.Helper()
	row, v, err := EnrichmentRows{DB: db}.Get(context.Background(), id)
	if err != nil {
		t.Fatalf("row %s: %v", id, err)
	}
	return row, v
}

// TestEnrichmentDigestIsTheForks pins P4's digest: xxh64 of "<doc_id>:<version>"
// as 16 hex digits, the values Python's xxhash.xxh64().hexdigest() gives
// (computed with the fork's formula, document_service.py:1836-1838).
func TestEnrichmentDigestIsTheForks(t *testing.T) {
	for in, want := range map[[2]string]string{
		{"doc-1", "7"}:                 "bf1527fe9a5c58fd",
		{"docling_outline", "7"}:       "e0b3707a21cda635",
		{"doc-1", "7.vlm1.0123456789"}: "d0564273a76fe77d",
	} {
		if got := EnrichmentDigest(in[0], in[1]); got != want {
			t.Fatalf("digest(%q, %q) = %s, want %s", in[0], in[1], got, want)
		}
	}
}

// TestEnrichmentCreateSkipsAndKeepsExistingRows pins P5 and P6: a stored version
// equal to the expected one queues nothing; a create for an id that exists
// (queued, claimed, done or failed) leaves that row exactly as it is.
func TestEnrichmentCreateSkipsAndKeepsExistingRows(t *testing.T) {
	ctx := context.Background()
	verdict := EnrichmentVerdict{Generation: "gen-1", SettingsGeneration: 2, ExpectedVersion: "7"}
	t.Run("stored equals expected", func(t *testing.T) {
		db := enrichmentDB(t)
		if err := db.Model(&entity.Document{}).Where("id = ?", "doc-1").Update("artifact_enrichment_version", "7").Error; err != nil {
			t.Fatal(err)
		}
		id, err := EnrichmentRows{DB: db}.Create(ctx, "doc-1", "task-1", verdict)
		var n int64
		db.Model(&entity.Task{}).Where("task_type = ?", EnrichmentTaskType).Count(&n)
		if err != nil || id != "" || n != 0 {
			t.Fatalf("id %q, %v, rows %d; want nothing queued", id, err, n)
		}
	})
	for name, progress := range map[string]float64{"queued": 0, "claimed": 0.01, "done": 1, "failed": -1} {
		t.Run("existing "+name, func(t *testing.T) {
			db := enrichmentDB(t)
			rows := EnrichmentRows{DB: db}
			id, err := rows.Create(ctx, "doc-1", "task-1", verdict)
			if err != nil || id == "" {
				t.Fatalf("first create: %q, %v", id, err)
			}
			v := verdict
			v.Published, v.Cause = true, "kept"
			data, _ := json.Marshal(v)
			if err := db.Model(&entity.Task{}).Where("id = ?", id).Updates(map[string]any{"progress": progress, "chunk_ids": string(data),
				"progress_msg": "kept", "retry_count": 2}).Error; err != nil {
				t.Fatal(err)
			}
			again, err := rows.Create(ctx, "doc-1", "task-1", verdict)
			if err != nil || again != id {
				t.Fatalf("second create: %q, %v; want the same id", again, err)
			}
			row, got := enrichmentRow(t, db, id)
			var n int64
			db.Model(&entity.Task{}).Where("task_type = ?", EnrichmentTaskType).Count(&n)
			if n != 1 || row.Progress != progress || !got.Published || got.Cause != "kept" || row.RetryCount != 2 || *row.ProgressMsg != "kept" {
				t.Fatalf("rows %d, row %+v verdict %+v; want the existing row untouched", n, row, got)
			}
		})
	}
}

// TestEnrichmentCreateSupersedesTheGenerationsLiveRow pins P55: a new expected
// version on the same generation is a new row with a new id and digest, and the
// generation's older live row is -1 superseded; a live row of another
// generation and a terminal row of this one are not touched.
func TestEnrichmentCreateSupersedesTheGenerationsLiveRow(t *testing.T) {
	ctx := context.Background()
	db := enrichmentDB(t)
	rows := EnrichmentRows{DB: db}
	first, err := rows.Create(ctx, "doc-1", "task-1", EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7"})
	if err != nil {
		t.Fatal(err)
	}
	older, err := rows.Create(ctx, "doc-1", "task-0", EnrichmentVerdict{Generation: "gen-0", ExpectedVersion: "6"})
	if err != nil {
		t.Fatal(err)
	}
	done, err := rows.Create(ctx, "doc-1", "task-1", EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "5"})
	if err != nil {
		t.Fatal(err)
	}
	// The "5" row superseded the "7" row; make "5" a finished row and re-queue "7".
	if err := db.Model(&entity.Task{}).Where("id = ?", done).Update("progress", 1.0).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Model(&entity.Task{}).Where("id = ?", first).Updates(map[string]any{"progress": 0.01}).Error; err != nil {
		t.Fatal(err)
	}
	second, err := rows.Create(ctx, "doc-1", "task-1", EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7.vlm1.0123456789"})
	if err != nil || second == first || second == done {
		t.Fatalf("second = %q, %v; want a new id", second, err)
	}
	row, v := enrichmentRow(t, db, second)
	if *row.Digest != EnrichmentDigest("doc-1", "7.vlm1.0123456789") || row.Progress != 0 || v.Published || v.Generation != "gen-1" {
		t.Fatalf("new row %+v %+v", row, v)
	}
	if row, v := enrichmentRow(t, db, first); row.Progress != -1 || v.Cause != EnrichmentSuperseded || *row.ProgressMsg != "superseded" {
		t.Fatalf("first row %v %+v; want -1 superseded", row.Progress, v)
	}
	if row, _ := enrichmentRow(t, db, done); row.Progress != 1 {
		t.Fatalf("finished row progress %v; want untouched", row.Progress)
	}
	if row, v := enrichmentRow(t, db, older); row.Progress != 0 || v.Cause != "" {
		t.Fatalf("other generation's row %v %+v; want untouched", row.Progress, v)
	}
	var live int64
	db.Model(&entity.Task{}).Where("task_type = ? AND progress >= 0 AND progress < 1 AND id <> ?", EnrichmentTaskType, older).Count(&live)
	if live != 1 {
		t.Fatalf("live rows of gen-1 = %d; want one", live)
	}
}

type recordingPublisher struct {
	messages []common.TaskMessage
	err      error
}

func (p *recordingPublisher) PublishTaskMessage(subject string, msg common.TaskMessage) error {
	if p.err != nil {
		return p.err
	}
	if subject != common.TaskSubject {
		return fmt.Errorf("subject %q", subject)
	}
	p.messages = append(p.messages, msg)
	return nil
}

// TestEnrichmentPublishFollowsTheParse pins P7's publish rule (shared by the
// publish after completeTask and the sweep, design Q8): RUNNING on the row's
// generation leaves the row unpublished; COMPLETED publishes one wake-up and
// marks the row; FAILED, STOPPED or another generation abandon it; a failed
// broker publish leaves it unpublished.
func TestEnrichmentPublishFollowsTheParse(t *testing.T) {
	ctx := context.Background()
	cases := []struct {
		status, generation string
		publishErr         error
		want               string
		messages           int
		progress           float64
		published          bool
	}{
		{common.RUNNING, "gen-1", nil, EnrichmentLeft, 0, 0, false},
		{common.SCHEDULED, "gen-1", nil, EnrichmentLeft, 0, 0, false},
		{common.COMPLETED, "gen-1", nil, EnrichmentPublished, 1, 0, true},
		{common.FAILED, "gen-1", nil, EnrichmentAbandonedRow, 0, -1, false},
		{common.STOPPED, "gen-1", nil, EnrichmentAbandonedRow, 0, -1, false},
		{common.COMPLETED, "gen-2", nil, EnrichmentAbandonedRow, 0, -1, false},
		{common.RUNNING, "gen-2", nil, EnrichmentAbandonedRow, 0, -1, false},
		{common.COMPLETED, "gen-1", errors.New("nats down"), "", 0, 0, false},
	}
	for _, tc := range cases {
		t.Run(tc.status+"/"+tc.generation+"/"+fmt.Sprint(tc.publishErr), func(t *testing.T) {
			db := enrichmentDB(t)
			generation := tc.generation
			if err := db.Create(&entity.IngestionTask{ID: "task-1", DocumentID: "doc-1", DatasetID: "kb1", Status: tc.status,
				PipelineLogID: &generation}).Error; err != nil {
				t.Fatal(err)
			}
			rows := EnrichmentRows{DB: db}
			id, err := rows.Create(ctx, "doc-1", "task-1", EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7"})
			if err != nil {
				t.Fatal(err)
			}
			publisher := &recordingPublisher{err: tc.publishErr}
			got, err := rows.PublishUnpublished(ctx, publisher, id)
			if (err != nil) != (tc.publishErr != nil) || got != tc.want {
				t.Fatalf("outcome %q, %v; want %q", got, err, tc.want)
			}
			row, v := enrichmentRow(t, db, id)
			if len(publisher.messages) != tc.messages || row.Progress != tc.progress || v.Published != tc.published {
				t.Fatalf("messages %v, progress %v, published %v", publisher.messages, row.Progress, v.Published)
			}
			if tc.messages == 1 && publisher.messages[0] != (common.TaskMessage{TaskID: id, TaskType: common.TaskTypeForkEnrichment}) {
				t.Fatalf("message %+v", publisher.messages[0])
			}
			if tc.progress == -1 && v.Cause != EnrichmentAbandoned {
				t.Fatalf("cause %q; want abandoned", v.Cause)
			}
			// A second pass never publishes twice.
			if tc.publishErr == nil {
				if again, err := rows.PublishUnpublished(ctx, publisher, id); err != nil || again != EnrichmentLeft || len(publisher.messages) != tc.messages {
					t.Fatalf("second pass %q, %v, messages %d; want left", again, err, len(publisher.messages))
				}
			}
		})
	}
}

// TestEnrichmentWriteVersionCountsChangedRows pins the stamp write's rows
// changed as the fork reads them (task_handler.py:905-913): 1 from NULL, 0 for
// the value the column already holds, 1 for another value, on every driver.
func TestEnrichmentWriteVersionCountsChangedRows(t *testing.T) {
	db := enrichmentDB(t)
	rows := EnrichmentRows{DB: db}
	for i, step := range []struct {
		version string
		want    int64
	}{{"7", 1}, {"7", 0}, {"7.vlm1.0123456789", 1}} {
		n, err := rows.WriteVersion(context.Background(), "doc-1", step.version)
		if err != nil || n != step.want {
			t.Fatalf("step %d: %d, %v; want %d", i, n, err, step.want)
		}
	}
	live, err := rows.LiveDocument(context.Background(), "doc-1")
	if err != nil || live.Version != "7.vlm1.0123456789" {
		t.Fatalf("live %+v, %v", live, err)
	}
}
