package forkrun

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/storage"
	"ragflow/internal/visioncanonical"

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

// sweepRow writes an enrichment row of doc-1 with the given state.
func sweepRow(t *testing.T, db *gorm.DB, id string, progress float64, retries int64, v EnrichmentVerdict) {
	t.Helper()
	if v.Generation == "" {
		v.Generation = "gen-1"
	}
	if v.ExpectedVersion == "" {
		v.ExpectedVersion = "7"
	}
	data, _ := json.Marshal(v)
	verdict, msg, digest := string(data), "earlier", EnrichmentDigest("doc-1", v.ExpectedVersion)
	if err := db.Create(&entity.Task{ID: id, DocID: "doc-1", TaskType: EnrichmentTaskType, FromPage: EnrichmentPage, ToPage: EnrichmentPage,
		Progress: progress, RetryCount: retries, ChunkIDs: &verdict, ProgressMsg: &msg, Digest: &digest}).Error; err != nil {
		t.Fatal(err)
	}
}

// sweepDB is enrichmentDB with doc-1 parsed (progress 1) and its ingestion
// task in status on generation gen-1.
func sweepDB(t *testing.T, status string) *gorm.DB {
	t.Helper()
	db := enrichmentDB(t)
	generation := "gen-1"
	if err := db.Create(&entity.IngestionTask{ID: "task-1", DocumentID: "doc-1", DatasetID: "kb1", Status: status, PipelineLogID: &generation}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Model(&entity.Document{}).Where("id = ?", "doc-1").Update("progress", 1).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb1", Profile: entity.ForkProfileV1, SettingsGeneration: 5}).Error; err != nil {
		t.Fatal(err)
	}
	return db
}

// backdate moves a row's last write before EnrichmentStaleAfter (UpdateColumn
// skips the update-time hook).
func backdate(t *testing.T, db *gorm.DB, id string) {
	t.Helper()
	old := time.Now().Add(-EnrichmentStaleAfter - time.Minute).UnixMilli()
	if err := db.Model(&entity.Task{}).Where("id = ?", id).UpdateColumn("update_time", old).Error; err != nil {
		t.Fatal(err)
	}
}

// TestEnrichmentSweepCandidatesSelectByVerdict pins the sweep's selection: the
// unpublished queued, retryable and capped (below the configured cap) rows and
// the stale published 0 and 0.01 rows; never a recent published queued or
// claimed (0.01), refused, abandoned (published or not), superseded,
// exhausted, lane-error or done row.
func TestEnrichmentSweepCandidatesSelectByVerdict(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	sweepRow(t, db, "unpublished", 0, 0, EnrichmentVerdict{})
	sweepRow(t, db, "published", 0, 0, EnrichmentVerdict{Published: true})
	sweepRow(t, db, "claimed", 0.01, 0, EnrichmentVerdict{Published: true})
	sweepRow(t, db, "retryable", -1, 1, EnrichmentVerdict{Published: true, Cause: EnrichmentRetryable})
	sweepRow(t, db, "capped", -1, 0, EnrichmentVerdict{Published: true, Cause: EnrichmentLaneFailed, Lane: &EnrichmentLane{Cause: LaneCapped, CapUsed: 2}})
	for _, cause := range []string{EnrichmentRefused, EnrichmentAbandoned, EnrichmentSuperseded, EnrichmentExhausted} {
		sweepRow(t, db, cause, -1, 0, EnrichmentVerdict{Published: true, Cause: cause})
	}
	sweepRow(t, db, "lane-error", -1, 0, EnrichmentVerdict{Published: true, Cause: EnrichmentLaneFailed, Lane: &EnrichmentLane{Cause: LaneError, CapUsed: 2}})
	// An unpublished row the publish rule abandoned keeps published false.
	sweepRow(t, db, "abandoned-unpublished", -1, 0, EnrichmentVerdict{Cause: EnrichmentAbandoned})
	sweepRow(t, db, "done", 1, 0, EnrichmentVerdict{Published: true})
	// Published 0 and 0.01 rows without a write for EnrichmentStaleAfter (F2).
	sweepRow(t, db, "stale-published", 0, 0, EnrichmentVerdict{Published: true})
	sweepRow(t, db, "stale-claimed", 0.01, 0, EnrichmentVerdict{Published: true})
	sweepRow(t, db, "stale-done", 1, 0, EnrichmentVerdict{Published: true})
	for _, id := range []string{"stale-published", "stale-claimed", "stale-done"} {
		backdate(t, db, id)
	}
	candidates, err := EnrichmentRows{DB: db}.SweepCandidates(context.Background(), 3, nil)
	if err != nil {
		t.Fatal(err)
	}
	ids := []string{}
	for _, c := range candidates {
		if c.DocID != "doc-1" {
			t.Fatalf("candidate %+v", c)
		}
		ids = append(ids, c.ID)
	}
	if fmt.Sprint(ids) != "[unpublished retryable capped stale-claimed stale-published]" {
		t.Fatalf("candidates = %v; want the unpublished, retryable, capped and stale rows", ids)
	}
}

// TestEnrichmentSweepRowFollowsTheRules pins the sweep's per-row rules (design
// Q8, the S4 design line): P56 (a running parse's own row is left), P7's sweep
// half, P34 (retry up to three, then exhausted), P62's second shape (the
// retryable sidecar row re-published once with retry_count 1), P33 (a capped
// row at the configured cap and a lane-error row are not re-published), P61
// (b) a cap raise re-publishes the same row with retry_count unchanged, (c) not
// for a stale generation; a claimed row and a refused row are never touched.
func TestEnrichmentSweepRowFollowsTheRules(t *testing.T) {
	capped := func(capUsed int) EnrichmentVerdict {
		return EnrichmentVerdict{Published: true, Cause: EnrichmentLaneFailed, Lane: &EnrichmentLane{Cause: LaneCapped, CapUsed: capUsed}}
	}
	cases := []struct {
		name       string
		status     string
		generation string
		progress   float64
		retries    int64
		verdict    EnrichmentVerdict
		cap        int
		want       string
		messages   int
		progressTo float64
		retriesTo  int64
		causeTo    string
	}{
		{"unpublished, parse running (P56)", common.RUNNING, "", 0, 0, EnrichmentVerdict{}, 0, EnrichmentLeft, 0, 0, 0, ""},
		{"unpublished, parse completed (P7)", common.COMPLETED, "", 0, 0, EnrichmentVerdict{}, 0, EnrichmentPublished, 1, 0, 0, ""},
		{"unpublished, parse failed (P7)", common.FAILED, "", 0, 0, EnrichmentVerdict{}, 0, EnrichmentAbandonedRow, 0, -1, 0, EnrichmentAbandoned},
		{"retryable, first retry (P34, P62)", common.COMPLETED, "", -1, 0, EnrichmentVerdict{Published: true, Cause: EnrichmentRetryable}, 0,
			EnrichmentRequeued, 1, 0, 1, ""},
		{"retryable, third retry (P34)", common.COMPLETED, "", -1, 2, EnrichmentVerdict{Published: true, Cause: EnrichmentRetryable}, 0,
			EnrichmentRequeued, 1, 0, 3, ""},
		{"retryable, exhausted (P34)", common.COMPLETED, "", -1, 3, EnrichmentVerdict{Published: true, Cause: EnrichmentRetryable}, 0,
			EnrichmentExhaustedRow, 0, -1, 3, EnrichmentExhausted},
		{"retryable, reparsed", common.COMPLETED, "gen-2", -1, 0, EnrichmentVerdict{Published: true, Cause: EnrichmentRetryable}, 0,
			EnrichmentAbandonedRow, 0, -1, 0, EnrichmentAbandoned},
		{"refused (P62)", common.COMPLETED, "", -1, 0, EnrichmentVerdict{Published: true, Cause: EnrichmentRefused}, 9, EnrichmentLeft, 0, -1, 0, EnrichmentRefused},
		{"claimed", common.COMPLETED, "", 0.01, 0, EnrichmentVerdict{Published: true}, 9, EnrichmentLeft, 0, 0.01, 0, ""},
		{"capped at the configured cap (P33)", common.COMPLETED, "", -1, 0, capped(3), 3, EnrichmentLeft, 0, -1, 0, EnrichmentLaneFailed},
		{"lane error, cap raised (P33)", common.COMPLETED, "", -1, 0, EnrichmentVerdict{Published: true, Cause: EnrichmentLaneFailed,
			Lane: &EnrichmentLane{Cause: LaneError, CapUsed: 3}}, 4, EnrichmentLeft, 0, -1, 0, EnrichmentLaneFailed},
		{"capped, cap raised (P61 b)", common.COMPLETED, "", -1, 2, capped(3), 4, EnrichmentRequeued, 1, 0, 2, ""},
		{"capped, cap raised, reparsed (P61 c)", common.COMPLETED, "gen-2", -1, 0, capped(3), 4, EnrichmentAbandonedRow, 0, -1, 0, EnrichmentAbandoned},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			db := sweepDB(t, tc.status)
			if tc.generation != "" {
				if err := db.Model(&entity.IngestionTask{}).Where("id = ?", "task-1").Update("pipeline_log_id", tc.generation).Error; err != nil {
					t.Fatal(err)
				}
			}
			sweepRow(t, db, "row", tc.progress, tc.retries, tc.verdict)
			publisher := &recordingPublisher{}
			got, err := EnrichmentRows{DB: db}.SweepRow(context.Background(), publisher, "row", tc.cap)
			if err != nil || got != tc.want {
				t.Fatalf("outcome %q, %v; want %q", got, err, tc.want)
			}
			row, v := enrichmentRow(t, db, "row")
			if len(publisher.messages) != tc.messages || row.Progress != tc.progressTo || row.RetryCount != tc.retriesTo || v.Cause != tc.causeTo {
				t.Fatalf("messages %d, progress %v, retries %d, cause %q; want %d, %v, %d, %q", len(publisher.messages), row.Progress,
					row.RetryCount, v.Cause, tc.messages, tc.progressTo, tc.retriesTo, tc.causeTo)
			}
			if tc.want == EnrichmentRequeued && (!v.Published || v.Lane != nil || publisher.messages[0].TaskID != "row") {
				t.Fatalf("re-queued verdict %+v, messages %v", v, publisher.messages)
			}
		})
	}
}

// TestEnrichmentCapRaiseCannotLoop pins P61 (a) and (d): a create for the
// capped row's (generation, expected version) is a no-op; after the
// re-published row ran again and was capped at the raised cap, the next pass at
// that cap leaves it.
func TestEnrichmentCapRaiseCannotLoop(t *testing.T) {
	ctx := context.Background()
	db := sweepDB(t, common.COMPLETED)
	rows := EnrichmentRows{DB: db}
	v := EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7.vlm1.0123456789", VLMModel: "62812a38b00c11f1b27127838a5dd4f4"}
	id, err := rows.Create(ctx, "doc-1", "task-1", v)
	if err != nil {
		t.Fatal(err)
	}
	publisher := &recordingPublisher{}
	if _, err := rows.PublishUnpublished(ctx, publisher, id); err != nil {
		t.Fatal(err)
	}
	_, v = enrichmentRow(t, db, id)
	if err := rows.Finish(ctx, id, v, EnrichmentTerminal{Progress: -1, Message: "lane: capped", Cause: EnrichmentLaneFailed,
		Lane: &EnrichmentLane{Cause: LaneCapped, CapUsed: 3}}); err != nil {
		t.Fatal(err)
	}
	if again, err := rows.Create(ctx, "doc-1", "task-1", EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: v.ExpectedVersion,
		VLMModel: v.VLMModel}); err != nil || again != id {
		t.Fatalf("create %q, %v", again, err)
	}
	if row, _ := enrichmentRow(t, db, id); row.Progress != -1 || len(publisher.messages) != 1 {
		t.Fatalf("after (a): progress %v, messages %d; want the capped row untouched", row.Progress, len(publisher.messages))
	}
	if got, err := rows.SweepRow(ctx, publisher, id, 4); err != nil || got != EnrichmentRequeued || len(publisher.messages) != 2 {
		t.Fatalf("raise to 4: %q, %v, messages %d", got, err, len(publisher.messages))
	}
	_, v = enrichmentRow(t, db, id)
	if err := rows.Finish(ctx, id, v, EnrichmentTerminal{Progress: -1, Message: "lane: capped", Cause: EnrichmentLaneFailed,
		Lane: &EnrichmentLane{Cause: LaneCapped, CapUsed: 4}}); err != nil {
		t.Fatal(err)
	}
	if got, err := rows.SweepRow(ctx, publisher, id, 4); err != nil || got != EnrichmentLeft || len(publisher.messages) != 2 {
		t.Fatalf("(d) at 4: %q, %v, messages %d; want left", got, err, len(publisher.messages))
	}
}

// backfillPlanner answers plan mode with the enrichment verdict.
type backfillPlanner struct {
	plan  *visioncanonical.PlanResult
	calls []visioncanonical.PlanRequest
}

func (p *backfillPlanner) Plan(_ context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
	p.calls = append(p.calls, request)
	return p.plan, nil
}

// backfillFixture is sweepDB plus the dataset, tenant and profile, the source
// object and a backfill over them.
func backfillFixture(t *testing.T, status string, enrichment visioncanonical.PlanEnrichment) (*gorm.DB, *EnrichmentBackfill, *backfillPlanner, *recordingPublisher) {
	t.Helper()
	db := sweepDB(t, status)
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.Tenant{}, &entity.ForkDatasetProfile{}, &entity.ForkDocumentConfig{}); err != nil {
		t.Fatal(err)
	}
	name, location := "doc-1.pdf", "doc-1.pdf"
	source := []byte("%PDF-backfill")
	for _, row := range []any{
		&entity.Knowledgebase{ID: "kb1", TenantID: "t1", Name: "kb", EmbdID: "embd"},
		&entity.Tenant{ID: "t1"},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	if err := db.Model(&entity.Document{}).Where("id = ?", "doc-1").Updates(map[string]any{"name": name, "location": location, "size": len(source)}).Error; err != nil {
		t.Fatal(err)
	}
	objects := storage.NewMemoryStorage()
	if err := objects.Put(context.Background(), "kb1", location, source); err != nil {
		t.Fatal(err)
	}
	previous := RunLocks
	t.Cleanup(func() { RunLocks = previous })
	var released []string
	RunLocks = func(docID, _ string) (Lock, error) {
		return guardLock{free: true, released: &released, doc: docID}, nil
	}
	planner := &backfillPlanner{plan: &visioncanonical.PlanResult{Refused: []string{}, Enrichment: enrichment}}
	publisher := &recordingPublisher{}
	return db, &EnrichmentBackfill{Planner: planner, Rows: EnrichmentRows{DB: db}, Publisher: publisher, Owner: "test",
		Store: SQLStore{DB: db, Objects: objects, SourceAddress: func(_ context.Context, doc *entity.Document) (string, string, error) {
			return doc.KbID, *doc.Location, nil
		}}}, planner, publisher
}

// TestEnrichmentBackfillQueuesTheParsedDocument pins the backfill (R12, P55
// through the config change): a COMPLETED parse is planned once with its
// generation, the new expected version gets its own row (published, one
// wake-up), the generation's older live row is superseded; nothing is queued
// for a parse that is not COMPLETED, enrichment off, the stored version equal
// to the expected one, or a refused plan.
func TestEnrichmentBackfillQueuesTheParsedDocument(t *testing.T) {
	ctx := context.Background()
	on := visioncanonical.PlanEnrichment{Enabled: true, ExpectedVersion: "7.vlm1.0123456789", VLMModel: "62812a38b00c11f1b27127838a5dd4f4"}
	t.Run("queued", func(t *testing.T) {
		db, backfill, planner, publisher := backfillFixture(t, common.COMPLETED, on)
		sweepRow(t, db, "older", 0, 0, EnrichmentVerdict{Published: true})
		id, err := backfill.Queue(ctx, "doc-1")
		if err != nil || id == "" || len(planner.calls) != 1 || planner.calls[0].Scope.Generation != "gen-1" {
			t.Fatalf("id %q, %v, plans %d", id, err, len(planner.calls))
		}
		row, v := enrichmentRow(t, db, id)
		want := EnrichmentVerdict{Generation: "gen-1", SettingsGeneration: 5, ExpectedVersion: on.ExpectedVersion, VLMModel: on.VLMModel, Published: true}
		if row.Progress != 0 || v != want || len(publisher.messages) != 1 || publisher.messages[0].TaskID != id {
			t.Fatalf("row %v %+v messages %v; want %+v published", row.Progress, v, publisher.messages, want)
		}
		if older, v := enrichmentRow(t, db, "older"); older.Progress != -1 || v.Cause != EnrichmentSuperseded {
			t.Fatalf("older row %v %q; want superseded", older.Progress, v.Cause)
		}
	})
	t.Run("parse not completed", func(t *testing.T) {
		_, backfill, planner, publisher := backfillFixture(t, common.RUNNING, on)
		if id, err := backfill.Queue(ctx, "doc-1"); err != nil || id != "" || len(planner.calls) != 0 || len(publisher.messages) != 0 {
			t.Fatalf("id %q, %v, plans %d", id, err, len(planner.calls))
		}
	})
	t.Run("enrichment off", func(t *testing.T) {
		db, backfill, _, publisher := backfillFixture(t, common.COMPLETED, visioncanonical.PlanEnrichment{ExpectedVersion: "7"})
		if id, err := backfill.Queue(ctx, "doc-1"); err != nil || id != "" || len(publisher.messages) != 0 {
			t.Fatalf("id %q, %v", id, err)
		}
		var n int64
		db.Model(&entity.Task{}).Where("task_type = ?", EnrichmentTaskType).Count(&n)
		if n != 0 {
			t.Fatalf("rows %d", n)
		}
	})
	t.Run("already enriched", func(t *testing.T) {
		db, backfill, _, publisher := backfillFixture(t, common.COMPLETED, on)
		if err := db.Model(&entity.Document{}).Where("id = ?", "doc-1").Update("artifact_enrichment_version", on.ExpectedVersion).Error; err != nil {
			t.Fatal(err)
		}
		if id, err := backfill.Queue(ctx, "doc-1"); err != nil || id != "" || len(publisher.messages) != 0 {
			t.Fatalf("id %q, %v", id, err)
		}
	})
	t.Run("plan refused", func(t *testing.T) {
		_, backfill, planner, publisher := backfillFixture(t, common.COMPLETED, on)
		planner.plan.Refused = []string{"artifact_heading_prefix"}
		if id, err := backfill.Queue(ctx, "doc-1"); !errors.Is(err, ErrNotAdmitted) || id != "" || len(publisher.messages) != 0 {
			t.Fatalf("id %q, %v; want ErrNotAdmitted", id, err)
		}
	})
}

// TestEnrichmentSweepSupersedesAnEnrichedRow pins the sweep's skip #1: a
// retryable or capped row whose document already carries its expected version
// (another row stamped it) is superseded, not re-queued.
func TestEnrichmentSweepSupersedesAnEnrichedRow(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	if err := db.Model(&entity.Document{}).Where("id = ?", "doc-1").Update("artifact_enrichment_version", "7").Error; err != nil {
		t.Fatal(err)
	}
	sweepRow(t, db, "row", -1, 0, EnrichmentVerdict{Published: true, Cause: EnrichmentRetryable})
	publisher := &recordingPublisher{}
	got, err := EnrichmentRows{DB: db}.SweepRow(context.Background(), publisher, "row", 0)
	row, v := enrichmentRow(t, db, "row")
	if err != nil || got != EnrichmentSuperseded || row.Progress != -1 || v.Cause != EnrichmentSuperseded || len(publisher.messages) != 0 {
		t.Fatalf("outcome %q, %v, row %v %q, messages %d", got, err, row.Progress, v.Cause, len(publisher.messages))
	}
}

// enrichmentRowOf writes an enrichment row of docID at progress with v.
func enrichmentRowOf(docID, id string, progress float64, v EnrichmentVerdict) *entity.Task {
	data, _ := json.Marshal(v)
	verdict, digest := string(data), EnrichmentDigest(docID, v.ExpectedVersion)
	return &entity.Task{ID: id, DocID: docID, TaskType: EnrichmentTaskType, FromPage: EnrichmentPage, ToPage: EnrichmentPage,
		Progress: progress, ChunkIDs: &verdict, Digest: &digest}
}

func candidateIDs(t *testing.T, rows EnrichmentRows, configuredCap int, cursor EnrichmentSweepCursor) []string {
	t.Helper()
	candidates, err := rows.SweepCandidates(context.Background(), configuredCap, cursor)
	if err != nil {
		t.Fatal(err)
	}
	ids := []string{}
	for _, c := range candidates {
		ids = append(ids, c.ID)
	}
	return ids
}

// TestEnrichmentSweepCandidatesReachTheEligibleRows pins F1 and F7 of review r1:
// rows the sweep would leave (capped at the configured cap, unpublished rows
// of running parses) neither fill a pass's batch nor take a lease, so the only
// eligible row reaches the pass although it sorts after more than a batch of
// them; and past the per-pass page bound the next pass resumes from the
// cursor and reaches it.
func TestEnrichmentSweepCandidatesReachTheEligibleRows(t *testing.T) {
	capped := func(capUsed int) EnrichmentVerdict {
		return EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7", Published: true, Cause: EnrichmentLaneFailed,
			Lane: &EnrichmentLane{Cause: LaneCapped, CapUsed: capUsed}}
	}
	t.Run("capped rows at the configured cap", func(t *testing.T) {
		db := sweepDB(t, common.COMPLETED)
		var rows []*entity.Task
		for i := 0; i < EnrichmentSweepBatch+20; i++ {
			rows = append(rows, enrichmentRowOf("doc-1", fmt.Sprintf("c%04d", i), -1, capped(3)))
		}
		rows = append(rows, enrichmentRowOf("doc-1", "zzz", -1, capped(2)))
		if err := db.CreateInBatches(rows, 200).Error; err != nil {
			t.Fatal(err)
		}
		if ids := candidateIDs(t, EnrichmentRows{DB: db}, 3, EnrichmentSweepCursor{}); fmt.Sprint(ids) != "[zzz]" {
			t.Fatalf("candidates %v; want the one row below the cap", ids)
		}
	})
	t.Run("unpublished rows of running parses", func(t *testing.T) {
		db := sweepDB(t, common.COMPLETED)
		generation := "gen-1"
		var rows []*entity.Task
		for i := 0; i < EnrichmentSweepBatch+20; i++ {
			docID := fmt.Sprintf("d%04d", i)
			if err := db.Create(&entity.IngestionTask{ID: "task-" + docID, DocumentID: docID, DatasetID: "kb1", Status: common.RUNNING,
				PipelineLogID: &generation}).Error; err != nil {
				t.Fatal(err)
			}
			rows = append(rows, enrichmentRowOf(docID, fmt.Sprintf("u%04d", i), 0, EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7"}))
		}
		rows = append(rows, enrichmentRowOf("doc-1", "zzz", 0, EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7"}))
		if err := db.CreateInBatches(rows, 200).Error; err != nil {
			t.Fatal(err)
		}
		if ids := candidateIDs(t, EnrichmentRows{DB: db}, 0, EnrichmentSweepCursor{}); fmt.Sprint(ids) != "[zzz]" {
			t.Fatalf("candidates %v; want the completed parse's row only", ids)
		}
	})
	t.Run("past the page bound the cursor resumes", func(t *testing.T) {
		db := sweepDB(t, common.COMPLETED)
		var rows []*entity.Task
		for i := 0; i < EnrichmentSweepPages*EnrichmentSweepBatch+50; i++ {
			rows = append(rows, enrichmentRowOf("doc-1", fmt.Sprintf("c%04d", i), -1, capped(3)))
		}
		rows = append(rows, enrichmentRowOf("doc-1", "zzz", -1, capped(2)))
		if err := db.CreateInBatches(rows, 200).Error; err != nil {
			t.Fatal(err)
		}
		cursor := EnrichmentSweepCursor{}
		er := EnrichmentRows{DB: db}
		last := fmt.Sprintf("c%04d", EnrichmentSweepPages*EnrichmentSweepBatch-1)
		if ids := candidateIDs(t, er, 3, cursor); len(ids) != 0 || cursor[sweepCapped] != last {
			t.Fatalf("first pass %v, cursor %q; want nothing and the cursor at %s", ids, cursor[sweepCapped], last)
		}
		if ids := candidateIDs(t, er, 3, cursor); fmt.Sprint(ids) != "[zzz]" || cursor[sweepCapped] != "" {
			t.Fatalf("second pass %v, cursor %q; want the row and the cursor wrapped", ids, cursor[sweepCapped])
		}
	})
	t.Run("a batch filled inside a short page resumes after it", func(t *testing.T) {
		// Review r2 #2: 30 rows at the cap, then 110 below it. The batch fills
		// at the 30th row of the 40-row second page; the next pass must start
		// after that row, not over from the first.
		db := sweepDB(t, common.COMPLETED)
		var rows []*entity.Task
		for i := 0; i < 30; i++ {
			rows = append(rows, enrichmentRowOf("doc-1", fmt.Sprintf("a%03d", i), -1, capped(3)))
		}
		for i := 0; i < 110; i++ {
			rows = append(rows, enrichmentRowOf("doc-1", fmt.Sprintf("e%03d", i), -1, capped(2)))
		}
		if err := db.CreateInBatches(rows, 200).Error; err != nil {
			t.Fatal(err)
		}
		cursor := EnrichmentSweepCursor{}
		er := EnrichmentRows{DB: db}
		if ids := candidateIDs(t, er, 3, cursor); len(ids) != EnrichmentSweepBatch || cursor[sweepCapped] != "e099" {
			t.Fatalf("first pass %d rows, cursor %q; want %d and the cursor at e099", len(ids), cursor[sweepCapped], EnrichmentSweepBatch)
		}
		ids := candidateIDs(t, er, 3, cursor)
		if len(ids) != 10 || ids[0] != "e100" || ids[9] != "e109" || cursor[sweepCapped] != "" {
			t.Fatalf("second pass %v, cursor %q; want e100..e109 and the cursor wrapped", ids, cursor[sweepCapped])
		}
	})
}

// TestEnrichmentSupersedeEndsTheGenerationsFailedRows pins F3 of review r1: a
// new expected version supersedes every unfinished row of its generation, -1
// rows included, so a cap raise cannot revive a capped (or a retryable)
// predecessor next to the new row; a row already superseded keeps its
// message, a finished row and another generation's row are untouched.
func TestEnrichmentSupersedeEndsTheGenerationsFailedRows(t *testing.T) {
	ctx := context.Background()
	db := sweepDB(t, common.COMPLETED)
	sweepRow(t, db, "capped", -1, 0, EnrichmentVerdict{ExpectedVersion: "7.vlm1.a", Published: true, Cause: EnrichmentLaneFailed,
		Lane: &EnrichmentLane{Cause: LaneCapped, CapUsed: 0}})
	sweepRow(t, db, "retryable", -1, 1, EnrichmentVerdict{ExpectedVersion: "7.vlm1.b", Published: true, Cause: EnrichmentRetryable})
	sweepRow(t, db, "superseded", -1, 0, EnrichmentVerdict{ExpectedVersion: "7.vlm1.c", Published: true, Cause: EnrichmentSuperseded})
	sweepRow(t, db, "done", 1, 0, EnrichmentVerdict{ExpectedVersion: "7.vlm1.d", Published: true})
	sweepRow(t, db, "other-generation", -1, 0, EnrichmentVerdict{Generation: "gen-0", ExpectedVersion: "6", Published: true,
		Cause: EnrichmentRetryable})
	rows := EnrichmentRows{DB: db}
	id, err := rows.Create(ctx, "doc-1", "task-1", EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7.vlm2.e"})
	if err != nil {
		t.Fatal(err)
	}
	for _, old := range []string{"capped", "retryable"} {
		if row, v := enrichmentRow(t, db, old); row.Progress != -1 || v.Cause != EnrichmentSuperseded || v.Lane != nil {
			t.Fatalf("%s: %v %+v; want -1 superseded", old, row.Progress, v)
		}
	}
	if row, _ := enrichmentRow(t, db, "superseded"); *row.ProgressMsg != "earlier" {
		t.Fatalf("superseded row rewritten: %q", *row.ProgressMsg)
	}
	if row, _ := enrichmentRow(t, db, "done"); row.Progress != 1 {
		t.Fatalf("done row %v", row.Progress)
	}
	if _, v := enrichmentRow(t, db, "other-generation"); v.Cause != EnrichmentRetryable {
		t.Fatalf("other generation's row %+v", v)
	}
	// The cap raise: the predecessor is neither a candidate nor re-queued.
	if ids := candidateIDs(t, rows, 3, nil); fmt.Sprint(ids) != fmt.Sprint([]string{id, "other-generation"}) {
		t.Fatalf("candidates %v; want the new row and the other generation's retryable row", ids)
	}
	publisher := &recordingPublisher{}
	if got, err := rows.SweepRow(ctx, publisher, "capped", 3); err != nil || got != EnrichmentLeft || len(publisher.messages) != 0 {
		t.Fatalf("capped predecessor at a raised cap: %q, %v, messages %d", got, err, len(publisher.messages))
	}
	var revivable int64
	db.Model(&entity.Task{}).Where("task_type = ? AND progress < 1 AND chunk_ids LIKE ? AND (chunk_ids LIKE ? OR chunk_ids LIKE ?)",
		EnrichmentTaskType, `%"generation":"gen-1"%`, `%"cause":"retryable"%`, `%"cause":"lane"%`).Count(&revivable)
	if revivable != 0 {
		t.Fatalf("gen-1 rows the sweep could re-queue = %d; want none besides the new row", revivable)
	}
}

// TestEnrichmentSweepRequeuesAStaleRow pins F2 of review r1: a published 0 or
// 0.01 row without a write for EnrichmentStaleAfter, reached under the run
// lease (no live handler), is re-queued once with retry_count + 1, then ends
// exhausted at the bound, abandoned once reparsed; a row a claim just wrote
// (the claim refreshes update_time) is left, so P60's resume is intact.
func TestEnrichmentSweepRequeuesAStaleRow(t *testing.T) {
	cases := []struct {
		name       string
		generation string
		progress   float64
		retries    int64
		want       string
		messages   int
		progressTo float64
		retriesTo  int64
		causeTo    string
	}{
		{"stale claimed row, first retry", "", 0.01, 0, EnrichmentRequeued, 1, 0, 1, ""},
		// Review r2 #1: a queued row's re-send is a duplicate wake-up, never a retry.
		{"stale queued row, re-sent without a retry", "", 0, 2, EnrichmentRequeued, 1, 0, 2, ""},
		{"stale queued row at the retry max, re-sent", "", 0, 3, EnrichmentRequeued, 1, 0, 3, ""},
		{"stale claimed row, exhausted", "", 0.01, 3, EnrichmentExhaustedRow, 0, -1, 3, EnrichmentExhausted},
		{"stale claimed row, reparsed", "gen-2", 0.01, 0, EnrichmentAbandonedRow, 0, -1, 0, EnrichmentAbandoned},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			db := sweepDB(t, common.COMPLETED)
			if tc.generation != "" {
				if err := db.Model(&entity.IngestionTask{}).Where("id = ?", "task-1").Update("pipeline_log_id", tc.generation).Error; err != nil {
					t.Fatal(err)
				}
			}
			sweepRow(t, db, "row", tc.progress, tc.retries, EnrichmentVerdict{Published: true})
			backdate(t, db, "row")
			publisher := &recordingPublisher{}
			got, err := EnrichmentRows{DB: db}.SweepRow(context.Background(), publisher, "row", 0)
			if err != nil || got != tc.want {
				t.Fatalf("outcome %q, %v; want %q", got, err, tc.want)
			}
			row, v := enrichmentRow(t, db, "row")
			if len(publisher.messages) != tc.messages || row.Progress != tc.progressTo || row.RetryCount != tc.retriesTo || v.Cause != tc.causeTo {
				t.Fatalf("messages %d, progress %v, retries %d, cause %q; want %d, %v, %d, %q", len(publisher.messages), row.Progress,
					row.RetryCount, v.Cause, tc.messages, tc.progressTo, tc.retriesTo, tc.causeTo)
			}
			if tc.want == EnrichmentRequeued && (!v.Published || staleRow(row, time.Now()) || publisher.messages[0].TaskID != "row") {
				t.Fatalf("re-queued row %+v verdict %+v messages %v", row, v, publisher.messages)
			}
		})
	}
	t.Run("a claim refreshes the row (P60)", func(t *testing.T) {
		db := sweepDB(t, common.COMPLETED)
		sweepRow(t, db, "row", 0, 0, EnrichmentVerdict{Published: true})
		backdate(t, db, "row")
		rows := EnrichmentRows{DB: db}
		if _, _, claim, err := rows.Claim(context.Background(), "row"); err != nil || claim != EnrichmentClaimed {
			t.Fatalf("claim %q, %v", claim, err)
		}
		if ids := candidateIDs(t, rows, 0, nil); len(ids) != 0 {
			t.Fatalf("candidates %v; want none for a just-claimed row", ids)
		}
		publisher := &recordingPublisher{}
		if got, err := rows.SweepRow(context.Background(), publisher, "row", 0); err != nil || got != EnrichmentLeft || len(publisher.messages) != 0 {
			t.Fatalf("outcome %q, %v, messages %d; want left", got, err, len(publisher.messages))
		}
		if row, _ := enrichmentRow(t, db, "row"); row.Progress != 0.01 || row.RetryCount != 0 {
			t.Fatalf("row %v retry %d", row.Progress, row.RetryCount)
		}
	})
}

// TestEnrichmentRetryReadsTheLiveSettingsGeneration pins F8 of review r1: a
// vision-settings change bumps the dataset's settings generation without
// re-parsing a parsed document, so the sweep's retry carries the live
// generation (5) instead of the parse's (3); a cap-raise re-queue is not a
// retry and keeps the row's.
func TestEnrichmentRetryReadsTheLiveSettingsGeneration(t *testing.T) {
	for name, tc := range map[string]struct {
		verdict EnrichmentVerdict
		cap     int
		want    int64
	}{
		"retryable": {EnrichmentVerdict{SettingsGeneration: 3, Published: true, Cause: EnrichmentRetryable}, 0, 5},
		"capped, cap raised": {EnrichmentVerdict{SettingsGeneration: 3, Published: true, Cause: EnrichmentLaneFailed,
			Lane: &EnrichmentLane{Cause: LaneCapped, CapUsed: 1}}, 2, 3},
	} {
		t.Run(name, func(t *testing.T) {
			db := sweepDB(t, common.COMPLETED)
			sweepRow(t, db, "row", -1, 0, tc.verdict)
			got, err := EnrichmentRows{DB: db}.SweepRow(context.Background(), &recordingPublisher{}, "row", tc.cap)
			if err != nil || got != EnrichmentRequeued {
				t.Fatalf("outcome %q, %v", got, err)
			}
			if _, v := enrichmentRow(t, db, "row"); v.SettingsGeneration != tc.want {
				t.Fatalf("settings generation %d; want %d", v.SettingsGeneration, tc.want)
			}
		})
	}
}
