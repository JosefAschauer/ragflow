package forkrun

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/cespare/xxhash/v2"
	"go.uber.org/zap"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/visioncanonical"
)

// EnrichmentTaskType is the ledger task_type of a document's artifact-enrichment
// row (the fork's ARTIFACT_ENRICHMENT_TASK_TYPE). The range ledger readers
// (SQLStore.Ledger, the purge sweep's candidates) select the empty task_type only; the
// document purge deletes both kinds.
const EnrichmentTaskType = "artifact_enrichment"

// EnrichmentPage is the from_page and to_page of an enrichment row (the fork's
// MAXIMUM_TASK_PAGE_NUMBER).
const EnrichmentPage = 100000000

// Lane causes of a lane -1 row (EnrichmentLane.Cause): the cap stopped the lane,
// a model call failed, or the lane's model could not be resolved.
const (
	LaneCapped            = "capped"
	LaneError             = "error"
	LaneUnresolvableModel = "unresolvable_model"
)

// Causes of a terminal enrichment row, kept in its verdict: the sweep decides a
// re-queue by the cause, never by progress_msg.
const (
	EnrichmentRetryable  = "retryable"
	EnrichmentLaneFailed = "lane"
	EnrichmentRefused    = "refused"
	EnrichmentAbandoned  = "abandoned"
	EnrichmentSuperseded = "superseded"
	EnrichmentExhausted  = "exhausted"
)

// EnrichmentVerdict is what an enrichment row carries in its chunk_ids column
// (unused by this row kind in the fork): the parse generation the row belongs
// to, the profile's settings generation the parse read, the plan's enrichment
// verdict, whether the row was published, and on a terminal row its cause (and
// on a lane failure the lane's cause and the call cap the run sent).
type EnrichmentVerdict struct {
	Generation         string          `json:"generation"`
	SettingsGeneration int64           `json:"settings_generation"`
	ExpectedVersion    string          `json:"expected_version"`
	VLMModel           string          `json:"vlm_model"`
	VisionForDoc       bool            `json:"vision_for_doc"`
	Published          bool            `json:"published"`
	Cause              string          `json:"cause,omitempty"`
	Lane               *EnrichmentLane `json:"lane,omitempty"`
}

// EnrichmentLane records a lane failure: capped, error or unresolvable_model,
// and the vlm_call_cap the run sent.
type EnrichmentLane struct {
	Cause   string `json:"cause"`
	CapUsed int    `json:"cap_used"`
}

// EnrichmentDigest is the fork's enrichment task digest,
// xxh64("<doc_id>:<expected_version>") as 16 hex digits
// (document_service.py queue_artifact_enrichment).
func EnrichmentDigest(docID, expectedVersion string) string {
	return fmt.Sprintf("%016x", xxhash.Sum64String(docID+":"+expectedVersion))
}

// enrichmentRowID is the row's id: stable for one parse run (ingestion task and
// generation) and one expected version (the digest), new for any other.
func enrichmentRowID(ingestionTaskID, generation, digest string) string {
	sum := sha256.Sum256([]byte(fmt.Sprintf("%s\x00%s\x00%s\x00enrich", ingestionTaskID, generation, digest)))
	return hex.EncodeToString(sum[:16])
}

// DecodeEnrichmentVerdict reads an enrichment row's verdict.
func DecodeEnrichmentVerdict(row *entity.Task) (EnrichmentVerdict, error) {
	var v EnrichmentVerdict
	if row.TaskType != EnrichmentTaskType {
		return v, fmt.Errorf("task %s is not an enrichment row", row.ID)
	}
	if row.ChunkIDs == nil || json.Unmarshal([]byte(*row.ChunkIDs), &v) != nil || v.Generation == "" || v.ExpectedVersion == "" {
		return v, fmt.Errorf("enrichment row %s has no verdict", row.ID)
	}
	return v, nil
}

func encodeVerdict(v EnrichmentVerdict) (string, error) {
	data, err := json.Marshal(v)
	return string(data), err
}

// TaskPublisher publishes a broker wake-up (service.TaskPublisher).
type TaskPublisher interface {
	PublishTaskMessage(subject string, msg common.TaskMessage) error
}

// EnrichmentRows is the documents' enrichment rows in the ledger task table.
type EnrichmentRows struct {
	DB *gorm.DB
}

// ErrEnrichmentRowNotFound reports an enrichment row that no longer exists (a
// purge removed it).
var ErrEnrichmentRowNotFound = errors.New("fork profile: enrichment row not found")

// Get reads one task row and, for an enrichment row, its verdict.
func (r EnrichmentRows) Get(ctx context.Context, id string) (*entity.Task, EnrichmentVerdict, error) {
	var rows []entity.Task
	if err := r.DB.WithContext(ctx).Where("id = ?", id).Limit(1).Find(&rows).Error; err != nil {
		return nil, EnrichmentVerdict{}, err
	}
	if len(rows) == 0 {
		return nil, EnrichmentVerdict{}, ErrEnrichmentRowNotFound
	}
	v, err := DecodeEnrichmentVerdict(&rows[0])
	return &rows[0], v, err
}

// Create queues the document's enrichment for one parse generation and expected
// version (design §3.1 step 2a, the fork's skip-queue #1 and #2): nothing when
// the stored version already equals the expected one ("" returned); the
// existing row, unchanged, when one with this id exists, whatever its progress;
// otherwise a new unpublished row at progress 0, and every other unfinished
// row of the same generation (supersede) is marked -1 "superseded" in the same
// transaction, so one row per generation carries the need. The caller holds
// the document's run lease.
//
// With RearmSupersededOrDone (the marker pass only, design S6 §3a) an existing
// row is re-armed when it is done (1) or -1 superseded: the generation's other
// unfinished rows are superseded and the row goes back to an unpublished
// progress 0 with retry_count 0 and this call's verdict. Every other existing
// row is left as it is and "" returned, so the caller can tell a queued row
// from a no-op.
func (r EnrichmentRows) Create(ctx context.Context, docID, ingestionTaskID string, v EnrichmentVerdict, opts ...CreateOption) (string, error) {
	rearm := false
	for _, opt := range opts {
		rearm = rearm || opt == RearmSupersededOrDone
	}
	v.Published, v.Cause, v.Lane = false, "", nil
	digest := EnrichmentDigest(docID, v.ExpectedVersion)
	id := enrichmentRowID(ingestionTaskID, v.Generation, digest)
	err := r.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var docs []entity.Document
		if err := tx.Select("id", "artifact_enrichment_version").Where("id = ?", docID).Limit(1).Find(&docs).Error; err != nil {
			return err
		}
		if len(docs) == 0 {
			return fmt.Errorf("document %s not found", docID)
		}
		if stored := docs[0].ArtifactEnrichmentVersion; stored != nil && *stored == v.ExpectedVersion {
			id = ""
			return nil
		}
		var existing int64
		if err := tx.Model(&entity.Task{}).Where("id = ?", id).Count(&existing).Error; err != nil {
			return err
		}
		if existing > 0 {
			if !rearm {
				return nil
			}
			return rearmRow(tx, docID, &id, v)
		}
		if err := supersede(tx, docID, id, v.Generation); err != nil {
			return err
		}
		verdict, err := encodeVerdict(v)
		if err != nil {
			return err
		}
		now := time.Now()
		msg := now.Format("15:04:05") + " created task " + EnrichmentTaskType
		return tx.Create(&entity.Task{ID: id, DocID: docID, FromPage: EnrichmentPage, ToPage: EnrichmentPage,
			TaskType: EnrichmentTaskType, Digest: &digest, ProgressMsg: &msg, ChunkIDs: &verdict, BeginAt: &now}).Error
	})
	if err != nil {
		return "", err
	}
	return id, nil
}

// CreateOption changes what Create does with an existing row.
type CreateOption int

// RearmSupersededOrDone re-arms an existing done or superseded row (Create).
const RearmSupersededOrDone CreateOption = 1

// rearmRow is Create's re-arm of the existing row *id (design S6 §3a): a row
// at 1, or at -1 superseded, is queued again; any other row is left and *id
// cleared.
func rearmRow(tx *gorm.DB, docID string, id *string, v EnrichmentVerdict) error {
	var rows []entity.Task
	if err := tx.Where("id = ?", *id).Limit(1).Find(&rows).Error; err != nil {
		return err
	}
	if len(rows) == 0 {
		*id = ""
		return nil
	}
	old, err := DecodeEnrichmentVerdict(&rows[0])
	if err != nil || !(rows[0].Progress == 1 || (rows[0].Progress == -1 && old.Cause == EnrichmentSuperseded)) {
		*id = ""
		return nil
	}
	if err := supersede(tx, docID, *id, v.Generation); err != nil {
		return err
	}
	verdict, err := encodeVerdict(v)
	if err != nil {
		return err
	}
	msg := time.Now().Format("15:04:05") + " re-armed task " + EnrichmentTaskType
	return tx.Model(&entity.Task{}).Where("id = ?", *id).
		Updates(map[string]any{"progress": 0.0, "retry_count": 0, "progress_msg": msg, "chunk_ids": verdict}).Error
}

// supersede marks every other unfinished row of the generation (progress 0,
// 0.01 or -1, except a -1 row already superseded) -1 "superseded", so no older expected
// version of the generation can be re-queued by the sweep. The creator holds
// the document's run lease, so a 0.01 row here belongs to no live handler.
func supersede(tx *gorm.DB, docID, keep, generation string) error {
	var unfinished []entity.Task
	if err := tx.Where("doc_id = ? AND task_type = ? AND id <> ? AND progress < 1", docID, EnrichmentTaskType, keep).
		Find(&unfinished).Error; err != nil {
		return err
	}
	for i := range unfinished {
		v, err := DecodeEnrichmentVerdict(&unfinished[i])
		if err != nil || v.Generation != generation || (unfinished[i].Progress == -1 && v.Cause == EnrichmentSuperseded) {
			continue
		}
		if err := writeTerminal(tx, unfinished[i].ID, v, -1, "superseded", EnrichmentSuperseded, nil, 0); err != nil {
			return err
		}
	}
	return nil
}

// writeTerminal writes a terminal row: progress, message, the cause and lane in
// the verdict and, when positive, the run's duration.
func writeTerminal(tx *gorm.DB, id string, v EnrichmentVerdict, progress float64, msg, cause string, lane *EnrichmentLane, duration float64) error {
	v.Cause, v.Lane = cause, lane
	verdict, err := encodeVerdict(v)
	if err != nil {
		return err
	}
	updates := map[string]any{"progress": progress, "progress_msg": msg, "chunk_ids": verdict}
	if duration > 0 {
		updates["process_duration"] = duration
	}
	return tx.Model(&entity.Task{}).Where("id = ?", id).Updates(updates).Error
}

// What PublishUnpublished did with a row.
const (
	// EnrichmentPublished: the parse is COMPLETED on the row's generation; the
	// wake-up was published and the row marked published.
	EnrichmentPublished = "published"
	// EnrichmentLeft: the parse of the row's generation is still running, or the
	// row is already published or not queued; nothing changed.
	EnrichmentLeft = "left"
	// EnrichmentAbandonedRow: a newer parse owns the document, or the parse of
	// this generation ended FAILED or STOPPED; the row is now -1 "abandoned".
	EnrichmentAbandonedRow = "abandoned"
)

// PublishUnpublished publishes a queued unpublished row once its parse is
// COMPLETED, abandons it once that parse can no longer complete, and leaves it
// otherwise (design Q8; the publish after completeTask and the sweep share it).
// The wake-up goes out before the row is marked published: a crash in between
// leaves an unpublished row the sweep publishes again, and a delivery that
// finds the row unpublished leaves it to the sweep. The caller holds the
// document's run lease.
func (r EnrichmentRows) PublishUnpublished(ctx context.Context, publisher TaskPublisher, id string) (string, error) {
	row, v, err := r.Get(ctx, id)
	if err != nil {
		return "", err
	}
	if v.Published || row.Progress != 0 {
		return EnrichmentLeft, nil
	}
	parse, err := ingestionTaskOf(ctx, r.DB, row.DocID)
	if err != nil {
		return "", err
	}
	switch parseOutcome(parse, v) {
	case EnrichmentAbandonedRow:
		return EnrichmentAbandonedRow, writeTerminal(r.DB.WithContext(ctx), id, v, -1,
			"abandoned: the parse of this generation did not complete", EnrichmentAbandoned, nil, 0)
	case EnrichmentLeft:
		return EnrichmentLeft, nil
	}
	if err := publisher.PublishTaskMessage(common.TaskSubject, common.TaskMessage{TaskID: id, TaskType: common.TaskTypeForkEnrichment}); err != nil {
		return "", fmt.Errorf("publish enrichment row %s: %w", id, err)
	}
	v.Published = true
	verdict, err := encodeVerdict(v)
	if err != nil {
		return "", err
	}
	return EnrichmentPublished, r.DB.WithContext(ctx).Model(&entity.Task{}).Where("id = ?", id).Update("chunk_ids", verdict).Error
}

// parseOutcome is what the publish rule does with an unpublished row given
// the document's ingestion task: abandon it when no parse or a newer one owns
// the document or the row's parse ended FAILED or STOPPED, publish it once
// that parse is COMPLETED, leave it otherwise.
func parseOutcome(parse *entity.IngestionTask, v EnrichmentVerdict) string {
	switch {
	case parse == nil || parseGeneration(parse) != v.Generation || parse.Status == common.FAILED || parse.Status == common.STOPPED:
		return EnrichmentAbandonedRow
	case parse.Status == common.COMPLETED:
		return EnrichmentPublished
	default:
		return EnrichmentLeft
	}
}

// ingestionTaskOf reads the document's ingestion task (one per document), nil
// when there is none.
func ingestionTaskOf(ctx context.Context, db *gorm.DB, docID string) (*entity.IngestionTask, error) {
	var tasks []entity.IngestionTask
	if err := db.WithContext(ctx).Where("document_id = ?", docID).Limit(1).Find(&tasks).Error; err != nil {
		return nil, err
	}
	if len(tasks) == 0 {
		return nil, nil
	}
	return &tasks[0], nil
}

func parseGeneration(task *entity.IngestionTask) string {
	if task.PipelineLogID == nil {
		return ""
	}
	return *task.PipelineLogID
}

// LiveDocument is the document state an enrichment run is checked against:
// its ingestion task's status and generation, whether document.progress is 1,
// and the stored version.
func (r EnrichmentRows) LiveDocument(ctx context.Context, docID string) (forkindex.EnrichmentDocument, error) {
	var docs []entity.Document
	if err := r.DB.WithContext(ctx).Select("id", "progress", "artifact_enrichment_version").Where("id = ?", docID).Limit(1).
		Find(&docs).Error; err != nil {
		return forkindex.EnrichmentDocument{}, err
	}
	if len(docs) == 0 {
		return forkindex.EnrichmentDocument{}, fmt.Errorf("document %s not found", docID)
	}
	parse, err := ingestionTaskOf(ctx, r.DB, docID)
	if err != nil {
		return forkindex.EnrichmentDocument{}, err
	}
	live := forkindex.EnrichmentDocument{Done: docs[0].Progress == 1}
	if parse != nil {
		live.Completed, live.Generation = parse.Status == common.COMPLETED, parseGeneration(parse)
	}
	if docs[0].ArtifactEnrichmentVersion != nil {
		live.Version = *docs[0].ArtifactEnrichmentVersion
	}
	return live, nil
}

// current reports whether the live document is the row's parse, done.
func current(live forkindex.EnrichmentDocument, v EnrichmentVerdict) bool {
	return live.Completed && live.Generation == v.Generation && live.Done
}

// WriteVersion stamps the document's artifact_enrichment_version (the
// gateway's W8, after its checks) and returns the rows changed: 0 when the
// column already holds the value, explicitly, whatever the driver counts.
func (r EnrichmentRows) WriteVersion(ctx context.Context, docID, version string) (int64, error) {
	result := r.DB.WithContext(ctx).Model(&entity.Document{}).
		Where("id = ? AND (artifact_enrichment_version IS NULL OR artifact_enrichment_version <> ?)", docID, version).
		Update("artifact_enrichment_version", version)
	return result.RowsAffected, result.Error
}

// What Claim found.
const (
	// EnrichmentClaimed: the row is now at 0.01, this delivery runs it.
	EnrichmentClaimed = "claimed"
	// EnrichmentDuplicate: the row is terminal (1 or -1), or another claim took
	// it; the delivery is a duplicate.
	EnrichmentDuplicate = "duplicate"
	// EnrichmentUnpublished: the row is not published yet; the sweep owns it.
	EnrichmentUnpublished = "unpublished"
	// EnrichmentStale: the document is no longer the row's parse; the row is now
	// -1 "abandoned: reparsed".
	EnrichmentStale = "stale"
)

// Claim takes a published row for this delivery (design §3.1 step 3) under the
// document's run lease: a queued row (0) or one a crashed or lease-lost handler
// left at 0.01 (a resume of the same row, retry_count unchanged); a terminal row
// is a duplicate. Only the three document checks (ingestion task COMPLETED, its
// pipeline_log_id the row's generation, document.progress 1) abandon the row.
func (r EnrichmentRows) Claim(ctx context.Context, id string) (*entity.Task, EnrichmentVerdict, string, error) {
	row, v, err := r.Get(ctx, id)
	if err != nil {
		return nil, v, "", err
	}
	if row.Progress < 0 || row.Progress >= 1 {
		return row, v, EnrichmentDuplicate, nil
	}
	if !v.Published {
		return row, v, EnrichmentUnpublished, nil
	}
	live, err := r.LiveDocument(ctx, row.DocID)
	if err != nil {
		return nil, v, "", err
	}
	if !current(live, v) {
		return row, v, EnrichmentStale, writeTerminal(r.DB.WithContext(ctx), id, v, -1, "abandoned: reparsed", EnrichmentAbandoned, nil, 0)
	}
	now := time.Now()
	result := r.DB.WithContext(ctx).Model(&entity.Task{}).Where("id = ? AND progress >= 0 AND progress < 1", id).
		Updates(map[string]any{"progress": claimedProgress, "progress_msg": now.Format("15:04:05") + " enrichment started", "begin_at": now})
	if result.Error != nil {
		return nil, v, "", result.Error
	}
	if result.RowsAffected == 0 {
		return row, v, EnrichmentDuplicate, nil
	}
	row.Progress = claimedProgress
	return row, v, EnrichmentClaimed, nil
}

// claimedProgress is a claimed row's progress ("enrichment started").
const claimedProgress = 0.01

// EnrichmentTerminal is a row's terminal write: progress 1 or -1, the message,
// the cause (none on success), the lane on a lane failure and the duration.
type EnrichmentTerminal struct {
	Progress float64
	Message  string
	Cause    string
	Lane     *EnrichmentLane
	Duration float64
}

// Finish writes the row's terminal state.
func (r EnrichmentRows) Finish(ctx context.Context, id string, v EnrichmentVerdict, t EnrichmentTerminal) error {
	return writeTerminal(r.DB.WithContext(ctx), id, v, t.Progress, t.Message, t.Cause, t.Lane, t.Duration)
}

// MaxEnrichmentRetries bounds the sweep's re-queue of a retryable or stale
// row (design Q8, enrichment_max_retries).
const MaxEnrichmentRetries = 3

// EnrichmentSweepBatch is the eligible rows of each kind one sweep pass
// re-decides (the fork's resweep batch, constants.py:266); EnrichmentSweepPages
// bounds the rows of each kind one pass reads to that many batches.
const (
	EnrichmentSweepBatch = 100
	EnrichmentSweepPages = 10
)

// EnrichmentStaleAfter is how long a published row may stay at 0 or 0.01
// without a write before the sweep re-queues it: the enrichment call's budget
// and a margin. A handler holds the document's run lease from its claim to its
// terminal write, so a row the sweep reaches under that lease has no live
// handler; the age keeps the rule off a row whose wake-up is still being
// redelivered.
const EnrichmentStaleAfter = EnrichBudget + 15*time.Minute

// EnrichmentCandidate is a row a sweep pass re-decides.
type EnrichmentCandidate struct {
	ID, DocID string
}

// EnrichmentSweepCursor is, per candidate kind, the last row id a pass read;
// the next pass resumes after it, and a kind whose scan reached its last row
// starts over, so rows the sweep leaves cannot hide the rows behind them.
type EnrichmentSweepCursor map[string]string

// Candidate kinds of the sweep.
const (
	sweepUnpublished = "unpublished"
	sweepRetryable   = "retryable"
	sweepCapped      = "capped"
	sweepStale       = "stale"
)

// sweepKinds select the rows a pass may change, by the verdict Go wrote
// (encoding/json's compact form): unpublished queued rows, retryable failures,
// capped lane failures, and published 0 or 0.01 rows without a write for
// EnrichmentStaleAfter. The pass decodes every row, keeps the eligible ones
// (sweepEligible), and SweepRow re-checks each under the lease.
var sweepKinds = []struct{ name, where, pattern string }{
	{sweepUnpublished, "progress = 0", `%"published":false%`},
	{sweepRetryable, "progress = -1", `%"cause":"` + EnrichmentRetryable + `"%`},
	{sweepCapped, "progress = -1", `%"lane":{"cause":"` + LaneCapped + `"%`},
	{sweepStale, "progress >= 0 AND progress < 1 AND update_time < ?", `%"published":true%`},
}

// SweepCandidates lists the rows a sweep pass may change: per kind, in id
// order from the cursor, up to EnrichmentSweepBatch eligible rows out of at
// most EnrichmentSweepPages pages of EnrichmentSweepBatch rows. It advances
// cursor (nil: every kind from its first row, nothing kept).
func (r EnrichmentRows) SweepCandidates(ctx context.Context, configuredCap int, cursor EnrichmentSweepCursor) ([]EnrichmentCandidate, error) {
	var out []EnrichmentCandidate
	seen := map[string]bool{}
	staleBefore := time.Now().Add(-EnrichmentStaleAfter).UnixMilli()
	for _, kind := range sweepKinds {
		after, eligible := cursor[kind.name], 0
		for page := 0; page < EnrichmentSweepPages && eligible < EnrichmentSweepBatch; page++ {
			args := []any{EnrichmentTaskType, kind.pattern, after}
			if kind.name == sweepStale {
				args = append(args, staleBefore)
			}
			var rows []entity.Task
			if err := r.DB.WithContext(ctx).Where("task_type = ? AND chunk_ids LIKE ? AND id > ? AND "+kind.where, args...).
				Order("id").Limit(EnrichmentSweepBatch).Find(&rows).Error; err != nil {
				return nil, err
			}
			examined := 0
			for i := 0; i < len(rows) && eligible < EnrichmentSweepBatch; i++ {
				after, examined = rows[i].ID, i+1
				ok, err := r.sweepEligible(ctx, kind.name, &rows[i], configuredCap)
				if err != nil {
					return nil, err
				}
				if ok && !seen[rows[i].ID] {
					seen[rows[i].ID] = true
					out = append(out, EnrichmentCandidate{ID: rows[i].ID, DocID: rows[i].DocID})
					eligible++
				}
			}
			if examined < len(rows) {
				// The batch filled inside this page: resume after the last examined row.
				break
			}
			if len(rows) < EnrichmentSweepBatch {
				after = ""
				break
			}
		}
		if cursor != nil {
			cursor[kind.name] = after
		}
	}
	return out, nil
}

// sweepEligible is a candidate's check before the pass takes its lease, the
// rule SweepRow applies from the verdict: an unpublished row unless its parse
// is still running, a retryable row, a capped row only below the configured
// cap, a stale published row (its age is the query's).
func (r EnrichmentRows) sweepEligible(ctx context.Context, kind string, row *entity.Task, configuredCap int) (bool, error) {
	v, err := DecodeEnrichmentVerdict(row)
	if err != nil {
		return false, nil
	}
	switch kind {
	case sweepUnpublished:
		if v.Published {
			return false, nil
		}
		parse, err := ingestionTaskOf(ctx, r.DB, row.DocID)
		if err != nil {
			return false, err
		}
		return parseOutcome(parse, v) != EnrichmentLeft, nil
	case sweepRetryable:
		return v.Cause == EnrichmentRetryable, nil
	case sweepCapped:
		return cappedBelow(v, configuredCap), nil
	default:
		return v.Published, nil
	}
}

// cappedBelow reports a capped lane row whose run used a cap below the
// configured one (the S4 design line's cap-raise rule).
func cappedBelow(v EnrichmentVerdict, configuredCap int) bool {
	return v.Cause == EnrichmentLaneFailed && v.Lane != nil && v.Lane.Cause == LaneCapped && v.Lane.CapUsed < configuredCap
}

// staleRow reports a row without a write for EnrichmentStaleAfter.
func staleRow(row *entity.Task, now time.Time) bool {
	return row.UpdateTime != nil && *row.UpdateTime < now.Add(-EnrichmentStaleAfter).UnixMilli()
}

// What SweepRow did with a row (besides PublishUnpublished's outcomes).
const (
	// EnrichmentRequeued: a retryable, stale or capped row is queued again and
	// its wake-up published.
	EnrichmentRequeued = "requeued"
	// EnrichmentExhaustedRow: a retryable or stale row reached
	// MaxEnrichmentRetries.
	EnrichmentExhaustedRow = "exhausted"
)

// SweepRow re-decides one candidate under the document's run lease (design Q8
// and the S4 design line): an unpublished queued row by its parse
// (PublishUnpublished); a retryable -1 row, and a published 0 or 0.01 row
// without a write for EnrichmentStaleAfter (no handler holds the lease, its
// wake-up is spent), are re-queued with retry_count + 1 and the dataset's live
// settings generation up to MaxEnrichmentRetries, then marked exhausted; a
// capped lane row of the current generation is re-queued, retry_count
// unchanged, once the configured call cap exceeds the cap its run used. A row
// that is not of the current parse is abandoned, one whose document already
// carries its expected version superseded; nothing else changes (a recent 0 or
// 0.01, refused, abandoned, superseded, exhausted or other lane row is left).
func (r EnrichmentRows) SweepRow(ctx context.Context, publisher TaskPublisher, id string, configuredCap int) (string, error) {
	row, v, err := r.Get(ctx, id)
	if err != nil {
		return "", err
	}
	if row.Progress == 0 && !v.Published {
		return r.PublishUnpublished(ctx, publisher, id)
	}
	retryable := row.Progress == -1 && v.Cause == EnrichmentRetryable
	raised := row.Progress == -1 && cappedBelow(v, configuredCap)
	stale := v.Published && row.Progress >= 0 && row.Progress < 1 && staleRow(row, time.Now())
	// A stale claimed row had a handler that never finished it: a retry. A
	// stale queued row may still have its wake-up waiting behind a long queue
	// (the lease proves no handler, not an empty queue): its re-send is a
	// harmless duplicate and never a retry, so a backlog cannot exhaust it.
	staleClaimed := stale && row.Progress > 0
	if !retryable && !raised && !stale {
		return EnrichmentLeft, nil
	}
	live, err := r.LiveDocument(ctx, row.DocID)
	if err != nil {
		return "", err
	}
	db := r.DB.WithContext(ctx)
	switch {
	case !current(live, v):
		return EnrichmentAbandonedRow, writeTerminal(db, id, v, -1, "abandoned: the document is no longer this parse", EnrichmentAbandoned, nil, 0)
	case live.Version == v.ExpectedVersion:
		return EnrichmentSuperseded, writeTerminal(db, id, v, -1, "superseded: the document already carries the expected version",
			EnrichmentSuperseded, nil, 0)
	case retryable && row.RetryCount >= MaxEnrichmentRetries:
		return EnrichmentExhaustedRow, writeTerminal(db, id, v, -1, "retries exhausted: "+stringValue(row.ProgressMsg), EnrichmentExhausted, nil, 0)
	case staleClaimed && row.RetryCount >= MaxEnrichmentRetries:
		return EnrichmentExhaustedRow, writeTerminal(db, id, v, -1, fmt.Sprintf("retries exhausted: no handler finished the row (left at %v)",
			row.Progress), EnrichmentExhausted, nil, 0)
	}
	retries, msg, from := row.RetryCount, fmt.Sprintf("re-queued: the call cap is now %d", configuredCap), "progress = -1"
	if retryable || staleClaimed {
		generation, err := r.settingsGenerationOf(ctx, row.DocID)
		if err != nil {
			return "", err
		}
		v.SettingsGeneration = generation
		retries, msg = row.RetryCount+1, fmt.Sprintf("re-queued: retry %d of %d", row.RetryCount+1, MaxEnrichmentRetries)
	}
	switch {
	case staleClaimed:
		msg, from = fmt.Sprintf("re-queued: no handler finished the row within %s; retry %d of %d", EnrichmentStaleAfter, retries,
			MaxEnrichmentRetries), "progress >= 0 AND progress < 1"
	case stale:
		msg, from = fmt.Sprintf("re-sent: the row waited %s without a claim", EnrichmentStaleAfter), "progress = 0"
	}
	if err := publisher.PublishTaskMessage(common.TaskSubject, common.TaskMessage{TaskID: id, TaskType: common.TaskTypeForkEnrichment}); err != nil {
		return "", fmt.Errorf("publish enrichment row %s: %w", id, err)
	}
	v.Published, v.Cause, v.Lane = true, "", nil
	verdict, err := encodeVerdict(v)
	if err != nil {
		return "", err
	}
	return EnrichmentRequeued, db.Model(&entity.Task{}).Where("id = ? AND "+from, id).
		Updates(map[string]any{"progress": 0.0, "retry_count": retries, "progress_msg": msg, "chunk_ids": verdict}).Error
}

// settingsGenerationOf reads the live settings generation of the document's
// dataset: a retry runs against the settings as they are now (a settings
// change re-parses no parsed document, so the parse's generation would fail
// every retry's fence).
func (r EnrichmentRows) settingsGenerationOf(ctx context.Context, docID string) (int64, error) {
	var kbIDs []string
	if err := r.DB.WithContext(ctx).Model(&entity.Document{}).Where("id = ?", docID).Limit(1).Pluck("kb_id", &kbIDs).Error; err != nil {
		return 0, err
	}
	if len(kbIDs) == 0 {
		return 0, fmt.Errorf("document %s not found", docID)
	}
	return dao.NewForkProfileDAO().SettingsGeneration(ctx, r.DB, kbIDs[0])
}

// Planner runs plan mode (ProcessSidecar).
type Planner interface {
	Plan(ctx context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error)
}

// EnrichmentBackfill queues the enrichment of a parsed document whose
// enrichment configuration changed (the fork's
// trigger_enrichment_backfill_on_config_change and its settle re-sweep, design
// §3.1 step 2 and S6 §3): the marker pass resolves each due marker through it
// (ResolveMarker), planning the document once with its current configuration
// and creating or re-arming the row for the COMPLETED parse, under the
// document's run lease.
type EnrichmentBackfill struct {
	Planner   Planner
	Store     Store
	Rows      EnrichmentRows
	Publisher TaskPublisher
	// Owner prefixes the run lease's owner.
	Owner string
	// LargeSourceLock is the runner's lock on the large-source gate, with its
	// LockTTL and LockRenewEvery: Queue tries it once for a document above
	// largeSource.
	LargeSourceLock         func(key string, wait time.Duration) Lock
	LockTTL, LockRenewEvery time.Duration
}

// BackfillOutcome is what Queue found (design S6 §3, the outcome table).
type BackfillOutcome string

const (
	// BackfillWaiting: the document's ingestion task is in a non-terminal
	// status; the parse decides first.
	BackfillWaiting BackfillOutcome = "waiting"
	// BackfillNothingParsed: the document is gone, has no ingestion task, its
	// parse ended FAILED or STOPPED, or a COMPLETED parse has no generation.
	BackfillNothingParsed BackfillOutcome = "nothing_parsed"
	// BackfillDisabled: the plan says enrichment is off (DISABLE retains).
	BackfillDisabled BackfillOutcome = "disabled"
	// BackfillCurrent: Create queued nothing (the stored version is the
	// expected one, or the row exists and is live or failed).
	BackfillCurrent BackfillOutcome = "current"
	// BackfillQueued: a row was created or re-armed; its publish may still
	// have failed (the row sweep publishes it then).
	BackfillQueued BackfillOutcome = "queued"
)

// Queue plans the document and queues its enrichment. The caller holds the
// document's run lease (held). It returns the outcome, the row id when one was
// queued, and an error: the attempt's failure (ErrNotAdmitted for a refused
// plan, ErrLargeSourceBusy for a document above largeSource whose gate is
// held elsewhere or not configured), or with BackfillQueued the publish
// failure.
func (b *EnrichmentBackfill) Queue(held context.Context, docID string) (BackfillOutcome, string, error) {
	var docs []entity.Document
	if err := b.Rows.DB.WithContext(held).Select("id").Where("id = ?", docID).Limit(1).Find(&docs).Error; err != nil {
		return "", "", err
	}
	if len(docs) == 0 {
		return BackfillNothingParsed, "", nil
	}
	parse, err := ingestionTaskOf(held, b.Rows.DB, docID)
	switch {
	case err != nil:
		return "", "", err
	case parse == nil:
		return BackfillNothingParsed, "", nil
	case common.IsActiveTaskStatus(parse.Status):
		return BackfillWaiting, "", nil
	case parse.Status != common.COMPLETED || parseGeneration(parse) == "":
		return BackfillNothingParsed, "", nil
	}
	in, err := b.input(held, parse)
	if err != nil {
		return "", "", err
	}
	profile, err := b.Store.Profile(held, in.KB.ID)
	if err != nil {
		return "", "", fmt.Errorf("fork profile: %w", err)
	}
	if profile == nil || profile.Profile != entity.ForkProfileV1 {
		return "", "", errors.New("fork profile: dataset has no fork profile")
	}
	// The gate is tried once: a marker waits for the next pass instead of
	// holding the pass, and is never counted for it (ResolveMarker).
	gated, release, err := holdLargeSource(held, in.Doc, b.LargeSourceLock, 0, b.LockTTL, b.LockRenewEvery)
	if errors.Is(err, errNoLargeSourceGate) {
		common.Warn("fork enrichment backfill: no large-source gate is configured; the marker waits", zap.String("doc_id", docID))
		return "", "", fmt.Errorf("%w (%v)", ErrLargeSourceBusy, err)
	}
	if err != nil {
		return "", "", err
	}
	defer release()
	// A lost gate ends a call with a bare context.Canceled: report it as lost.
	outcome, id, err := b.queueSource(gated, docID, in, parse, profile)
	return outcome, id, leaseError(gated, err)
}

// queueSource is Queue after the gate: it reads the source, plans and queues.
func (b *EnrichmentBackfill) queueSource(held context.Context, docID string, in Input, parse *entity.IngestionTask,
	profile *entity.ForkDatasetProfile) (BackfillOutcome, string, error) {
	source, err := b.Store.SourceBytes(held, in.Doc)
	if err != nil {
		return "", "", fmt.Errorf("fork profile: read source: %w", err)
	}
	if in.Doc.Size != int64(len(source)) {
		return "", "", fmt.Errorf("fork profile: document size %d differs from the stored source (%d bytes)", in.Doc.Size, len(source))
	}
	sum := sha256.Sum256(source)
	src := visioncanonical.Source{Name: docName(in.Doc), SHA256: hex.EncodeToString(sum[:]), BytesB64: base64.StdEncoding.EncodeToString(source)}
	docConfig, err := b.Store.DocumentConfig(held, docID)
	if err != nil {
		return "", "", fmt.Errorf("fork profile: document config: %w", err)
	}
	parserConfig, kbParserConfig := PlanConfigs(profile, docConfig)
	scope := visioncanonical.Scope{TenantID: in.Tenant.ID, KBID: in.KB.ID, DocID: docID, Generation: parseGeneration(parse)}
	plan, err := b.Planner.Plan(held, planRequest(in, scope, src, parserConfig, kbParserConfig))
	if err != nil {
		return "", "", fmt.Errorf("fork profile: plan: %w", err)
	}
	if len(plan.Refused) > 0 {
		return "", "", fmt.Errorf("%w: %s", ErrNotAdmitted, strings.Join(plan.Refused, ", "))
	}
	if !plan.Enrichment.Enabled {
		return BackfillDisabled, "", nil
	}
	id, err := b.Rows.Create(held, docID, parse.ID, EnrichmentVerdict{Generation: scope.Generation, SettingsGeneration: profile.SettingsGeneration,
		ExpectedVersion: plan.Enrichment.ExpectedVersion, VLMModel: plan.Enrichment.VLMModel, VisionForDoc: plan.Enrichment.VisionForDoc},
		RearmSupersededOrDone)
	if err != nil {
		return "", "", err
	}
	if id == "" {
		return BackfillCurrent, "", nil
	}
	if _, err := b.Rows.PublishUnpublished(held, b.Publisher, id); err != nil {
		return BackfillQueued, id, err
	}
	return BackfillQueued, id, nil
}

// input loads the parse's document, dataset, tenant and its default models.
func (b *EnrichmentBackfill) input(ctx context.Context, parse *entity.IngestionTask) (Input, error) {
	db := b.Rows.DB.WithContext(ctx)
	var doc entity.Document
	if err := db.Where("id = ?", parse.DocumentID).Take(&doc).Error; err != nil {
		return Input{}, fmt.Errorf("document %s: %w", parse.DocumentID, err)
	}
	var kb entity.Knowledgebase
	if err := db.Where("id = ?", doc.KbID).Take(&kb).Error; err != nil {
		return Input{}, fmt.Errorf("dataset %s: %w", doc.KbID, err)
	}
	var tenant entity.Tenant
	if err := db.Where("id = ?", kb.TenantID).Take(&tenant).Error; err != nil {
		return Input{}, fmt.Errorf("tenant %s: %w", kb.TenantID, err)
	}
	defaults, err := b.Store.TenantDefaults(ctx, kb.TenantID)
	if err != nil {
		return Input{}, fmt.Errorf("tenant %s default models: %w", kb.TenantID, err)
	}
	return Input{Task: parse, Doc: &doc, KB: &kb, Tenant: &tenant, Defaults: defaults}, nil
}
