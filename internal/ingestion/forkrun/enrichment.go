package forkrun

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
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
const EnrichmentTaskType = common.TaskTypeArtifactEnrichment

// EnrichmentPage is the from_page and to_page of an enrichment row (the fork's
// MAXIMUM_TASK_PAGE_NUMBER).
const EnrichmentPage = 100000000

// Lane causes of a lane -1 row (EnrichmentLane.Cause): the cap stopped the lane,
// or the lane's model could not be resolved. A failed model call is classified
// by its facts (unit 4 design §4.3).
const (
	LaneCapped            = "capped"
	LaneUnresolvableModel = "unresolvable_model"
)

// Causes of a terminal enrichment row, kept in its verdict: the sweep decides a
// re-queue by the cause, never by progress_msg (unit 4 design §3.2). A waiting
// row is re-queued by the sweep when its yield is due; a failed or refused row
// once when the code that produced its code changes.
const (
	EnrichmentWaiting    = "waiting"
	EnrichmentFailed     = "failed"
	EnrichmentLaneFailed = "lane"
	EnrichmentRefused    = "refused"
	EnrichmentAbandoned  = "abandoned"
	EnrichmentSuperseded = "superseded"
)

// EnrichmentVerdict is what an enrichment row carries in its chunk_ids column
// (unused by this row kind in the fork): the parse generation the row belongs
// to, the profile's settings generation the parse read and the dataset's
// vision generation read with it (the row's task.vision_generation too), the
// plan's enrichment verdict, whether the row was published; the row's
// executions (counted by Claim, never reset for the row's life: the handler
// fence, review r2 R2-5), the marker revision that last re-armed it, the
// seconds its executions that ended waiting took since its last done or
// re-arm, and the resource keys its last resolution declared; on a terminal
// row its cause, the failure code, the lane, the identities under which it
// already failed (tried), and on a waiting row the wait.
type EnrichmentVerdict struct {
	Generation         string           `json:"generation"`
	SettingsGeneration int64            `json:"settings_generation"`
	VisionGeneration   int32            `json:"vision_generation"`
	ExpectedVersion    string           `json:"expected_version"`
	VLMModel           string           `json:"vlm_model"`
	VisionForDoc       bool             `json:"vision_for_doc"`
	Published          bool             `json:"published"`
	Executions         int64            `json:"executions,omitempty"`
	MarkerRevision     string           `json:"marker_revision,omitempty"`
	FailedSeconds      float64          `json:"failed_seconds,omitempty"`
	Resources          []string         `json:"resources,omitempty"`
	Cause              string           `json:"cause,omitempty"`
	Code               string           `json:"code,omitempty"`
	Lane               *EnrichmentLane  `json:"lane,omitempty"`
	Tried              []string         `json:"tried,omitempty"`
	Rearm              *EnrichmentRearm `json:"rearm,omitempty"`
	Wait               *EnrichmentWait  `json:"wait,omitempty"`
}

// EnrichmentRearm is a code re-arm (code review r1 F3): the identity the re-run
// is for, and the failure it re-runs, which the row goes back to when a sweep
// under another identity finds that identity gone and its own already tried.
type EnrichmentRearm struct {
	For   string `json:"for"`
	Cause string `json:"cause"`
	Code  string `json:"code"`
}

// rearmFor is the identity a row's re-arm is for, "" when it has none.
func (v EnrichmentVerdict) rearmFor() string {
	if v.Rearm == nil {
		return ""
	}
	return v.Rearm.For
}

// EnrichmentLane records a lane failure: capped or unresolvable_model, and the
// vlm_call_cap the run sent.
type EnrichmentLane struct {
	Cause   string `json:"cause"`
	CapUsed int    `json:"cap_used"`
}

// EnrichmentWait is a waiting row's wait: its class (WaitUnavailable,
// WaitInterrupted, WaitUnusable), the hold key it waits on (an unavailable
// resource; "vlm" for an unusable reply), when its last execution ended and
// when it entered waiting (unix ms). Since is reset on every entry: the trial
// order is a FIFO queue over the waiting rows (review r2 R2-1).
type EnrichmentWait struct {
	Class    string `json:"class"`
	Resource string `json:"resource,omitempty"`
	LastEnd  int64  `json:"last_end"`
	Since    int64  `json:"since"`
}

// due reports equal-time yield (unit 4 design §5.1): now is at least lastEnd
// plus the failed seconds.
func due(now time.Time, lastEnd int64, failedSeconds float64) bool {
	return now.UnixMilli() >= lastEnd+int64(failedSeconds*1000)
}

// declared is the row's declared hold keys: its last resolution's, or the
// base kinds and the key it waits on when it was never resolved.
func (v EnrichmentVerdict) declared() []string {
	if len(v.Resources) > 0 {
		return v.Resources
	}
	keys := BaseEnrichmentKeys()
	if v.Wait != nil && v.Wait.Resource != "" {
		keys[v.Wait.Resource] = v.Wait.Resource
	}
	return keys.Declared()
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

// DecodeEnrichmentVerdict reads an enrichment row's verdict. A verdict
// without vision_generation is at generation 0: it was written before the
// lab stamped one, and no generation moved before that (P-RC267 C3).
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
// With RearmSupersededOrDone (the marker pass only, design S6 §3a and unit 4
// §7.2) an existing row is re-armed when markerRearms says so: the
// generation's other unfinished rows are superseded and the row goes back to
// an unpublished progress 0 with this call's verdict (v.MarkerRevision is the
// marker's revision; a row already re-armed for it is left). Every other
// existing row is left as it is and "" returned, so the caller can tell a
// queued row from a no-op.
func (r EnrichmentRows) Create(ctx context.Context, docID, ingestionTaskID string, v EnrichmentVerdict, opts ...CreateOption) (string, error) {
	rearm := false
	for _, opt := range opts {
		rearm = rearm || opt == RearmSupersededOrDone
	}
	v.Published, v.Cause, v.Lane, v.Code, v.Wait, v.FailedSeconds, v.Executions, v.Tried = false, "", nil, "", nil, 0, 0, nil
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
			TaskType: EnrichmentTaskType, Digest: &digest, ProgressMsg: &msg, ChunkIDs: &verdict, BeginAt: &now,
			VisionGeneration: v.VisionGeneration}).Error
	})
	if err != nil {
		return "", err
	}
	return id, nil
}

// CreateOption changes what Create does with an existing row.
type CreateOption int

// RearmSupersededOrDone re-arms an existing row markerRearms admits (Create).
const RearmSupersededOrDone CreateOption = 1

// markerRearmsFailed is the operator's decision D2 (unit 4 design §16, ruled
// yes on 2026-11-17): a user's configuration write re-runs, once per write, a
// row that failed for the same expected version, so a failure stays visible
// and recoverable without a re-parse. markerRearms reads it in one place.
const markerRearmsFailed = true

// markerRearms is the one decision whether a configuration write re-arms an
// existing row (design §7.2): a done row and a superseded row always; with
// rearmsFailed every other terminal row except a waiting one (a configuration
// write must not bypass the yield); a queued or claimed row never.
func markerRearms(progress float64, v EnrichmentVerdict, rearmsFailed bool) bool {
	switch {
	case progress == 1:
		return true
	case progress != -1:
		return false
	case v.Cause == EnrichmentSuperseded:
		return true
	default:
		return rearmsFailed && v.Cause != EnrichmentWaiting
	}
}

// rearmRow is Create's re-arm of the existing row *id (design S6 §3a, unit 4
// §7.2): a row markerRearms admits is queued again unless it already carries
// this marker revision (one execution per marker, F9); any other row is left
// and *id cleared.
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
	if err != nil || !markerRearms(rows[0].Progress, old, markerRearmsFailed) ||
		(v.MarkerRevision != "" && old.MarkerRevision == v.MarkerRevision) {
		*id = ""
		return nil
	}
	if err := supersede(tx, docID, *id, v.Generation); err != nil {
		return err
	}
	// The row keeps its executions for its life (the handler fence, review r2
	// R2-5) and the identities it already failed under; its yield sum restarts.
	v.Executions, v.Tried = old.Executions, old.Tried
	verdict, err := encodeVerdict(v)
	if err != nil {
		return err
	}
	msg := time.Now().Format("15:04:05") + " re-armed task " + EnrichmentTaskType
	return tx.Model(&entity.Task{}).Where("id = ?", *id).
		Updates(map[string]any{"progress": 0.0, "retry_count": fenceToken(v.Executions), "progress_msg": msg, "chunk_ids": verdict,
			"vision_generation": v.VisionGeneration}).Error
}

// fenceToken is the retry_count column of a row with n executions: n - 1, the
// value Claim writes and every later handler write compares (unit 4 design
// §3.2); 0 before the first.
func fenceToken(executions int64) int64 {
	return max(executions-1, 0)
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
// the verdict and, when positive, the run's duration. A done row's yield sum
// restarts.
func writeTerminal(tx *gorm.DB, id string, v EnrichmentVerdict, progress float64, msg, cause string, lane *EnrichmentLane, duration float64) error {
	v.Cause, v.Lane, v.Code, v.Wait = cause, lane, "", nil
	if progress == 1 {
		v.FailedSeconds = 0
	}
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

// EnrichmentSweep is what a sweep pass decides by: the configured VLM call
// cap (a capped lane row re-runs once it exceeds the cap its run used) and the
// live enrichment code identity (a failed row with a child code re-runs once
// under a new identity, design §7.1).
type EnrichmentSweep struct {
	Cap           int
	ChildIdentity string
	// skip are the rows a sweep could not re-decide (lease held, an error)
	// since it last did: no trial head (code review r1 F4). The map is the
	// caller's and outlives the pass, because the cursor pages: a head's own
	// page may come only passes later.
	skip map[string]bool
	// heads caches each key's trial head for the pass (code review r1 F5).
	heads map[string]string
}

// NewEnrichmentSweep is one sweep pass's decision inputs over the caller's
// skip set, with the pass's trial-head cache.
func NewEnrichmentSweep(configuredCap int, childIdentity string, skip map[string]bool) EnrichmentSweep {
	return EnrichmentSweep{Cap: configuredCap, ChildIdentity: childIdentity, skip: skip, heads: map[string]string{}}
}

// Decided records whether the pass re-decided row id (code review r1 F4): a row
// it could not joins the skip set, a row it did leaves it; a change drops the
// pass's cached trial heads.
func (s EnrichmentSweep) Decided(id string, decided bool) {
	if s.skip == nil || s.skip[id] != decided {
		return
	}
	if decided {
		delete(s.skip, id)
	} else {
		s.skip[id] = true
	}
	clear(s.heads)
}

// Candidate kinds of the sweep.
const (
	sweepUnpublished = "unpublished"
	sweepWaiting     = "waiting"
	sweepCapped      = "capped"
	sweepStale       = "stale"
	sweepFailed      = "failed"
	sweepRefused     = "refused"
)

// sweepKinds select the rows a pass may change, by the verdict Go wrote
// (encoding/json's compact form, pin 45): unpublished queued rows, waiting
// rows, capped lane failures, and published 0 or 0.01 rows without a write for
// EnrichmentStaleAfter. The pass decodes every row, keeps the eligible ones
// (sweepEligible), and SweepRow re-checks each under the lease.
var sweepKinds = []struct{ name, where, pattern string }{
	{sweepUnpublished, "progress = 0", `%"published":false%`},
	{sweepWaiting, "progress = -1", `%"cause":"` + EnrichmentWaiting + `"%`},
	{sweepCapped, "progress = -1", `%"lane":{"cause":"` + LaneCapped + `"%`},
	{sweepStale, "progress >= 0 AND progress < 1 AND update_time < ?", `%"published":true%`},
	{sweepFailed, "progress = -1", `%"cause":"` + EnrichmentFailed + `"%`},
	{sweepRefused, "progress = -1", `%"cause":"` + EnrichmentRefused + `"%`},
}

// rearmedByCode reports a failed or refused row whose code's producer changed
// since it failed (unit 4 design §7.1): the live identity of its code's family
// is not among the identities it already failed under. A code no change
// re-arms (a rejected request, the cgroup limit) never is.
func rearmedByCode(v EnrichmentVerdict, childIdentity string) bool {
	if v.Cause != EnrichmentFailed && v.Cause != EnrichmentRefused {
		return false
	}
	identity := CodeIdentity(v.Code, childIdentity)
	return identity != "" && childIdentity != "" && !slices.Contains(v.Tried, identity)
}

// SweepCandidates lists the rows a sweep pass may change: per kind, in id
// order from the cursor, up to EnrichmentSweepBatch eligible rows out of at
// most EnrichmentSweepPages pages of EnrichmentSweepBatch rows. It advances
// cursor (nil: every kind from its first row, nothing kept).
func (r EnrichmentRows) SweepCandidates(ctx context.Context, s EnrichmentSweep, cursor EnrichmentSweepCursor) ([]EnrichmentCandidate, error) {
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
				ok, err := r.sweepEligible(ctx, kind.name, &rows[i], s)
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
// is still running, a waiting row whose own yield is due, a capped row only
// below the configured cap, a stale published row (its age is the query's).
func (r EnrichmentRows) sweepEligible(ctx context.Context, kind string, row *entity.Task, s EnrichmentSweep) (bool, error) {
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
	case sweepWaiting:
		return waitingDue(v, enrichmentNow()), nil
	case sweepCapped:
		return cappedBelow(v, s.Cap), nil
	case sweepFailed, sweepRefused:
		return rearmedByCode(v, s.ChildIdentity), nil
	default:
		return v.Published, nil
	}
}

// waitingDue reports a waiting row whose own yield is due (design §5.3 rule 3).
func waitingDue(v EnrichmentVerdict, now time.Time) bool {
	return v.Cause == EnrichmentWaiting && v.Wait != nil && due(now, v.Wait.LastEnd, v.FailedSeconds)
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
	// EnrichmentRequeued: a released waiting row, a stale queued row or a
	// capped row with a raised cap is queued again and its wake-up published.
	EnrichmentRequeued = "requeued"
	// EnrichmentDone: the document already carries the row's expected
	// version; the row is done without a run (design §7.3).
	EnrichmentDone = "done"
	// EnrichmentStillWaiting: a waiting row stays: its yield or a resource's
	// trial is not due.
	EnrichmentStillWaiting = "waiting"
)

// SweepRow re-decides one candidate under the document's run lease (unit 4
// design §5.3, §6, §7.3): an unpublished queued row by its parse
// (PublishUnpublished); a row whose document is no longer its parse is
// abandoned, one whose document carries its expected version is done; a
// waiting row is released when its yield is due and every resource it
// declares is free or gives it the trial (SweepRelease); a published 0.01 row
// without a write for EnrichmentStaleAfter had a handler that never finished
// it: it waits, interrupted, at the cost of the time since its claim; a stale
// queued row's wake-up is re-sent; a capped lane row is re-queued once the
// configured call cap exceeds the cap its run used. Nothing else changes.
func (r EnrichmentRows) SweepRow(ctx context.Context, publisher TaskPublisher, id string, s EnrichmentSweep) (string, error) {
	row, v, err := r.Get(ctx, id)
	if err != nil {
		return "", err
	}
	if row.Progress == 0 && !v.Published {
		return r.PublishUnpublished(ctx, publisher, id)
	}
	now := enrichmentNow()
	waiting := row.Progress == -1 && v.Cause == EnrichmentWaiting
	raised := row.Progress == -1 && cappedBelow(v, s.Cap)
	stale := v.Published && row.Progress >= 0 && row.Progress < 1 && staleRow(row, now)
	recoded := row.Progress == -1 && rearmedByCode(v, s.ChildIdentity)
	if !waiting && !raised && !stale && !recoded {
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
		return EnrichmentDone, writeTerminal(db, id, v, 1, "done: the document already carries the expected version", "", nil, 0)
	case waiting:
		return r.release(ctx, publisher, s, row, v, now)
	case recoded:
		// Re-run once under the new identity: queued unpublished, the
		// unpublished kind publishes it; tried keeps the identities it failed
		// under, and the re-arm names the identity it is for: only a process
		// running under it claims the row (code review r1 F3), so two builds on
		// one stream cannot bounce it.
		q := v
		q.Published, q.Cause, q.Code, q.Lane, q.Wait, q.FailedSeconds = false, "", "", nil, nil, 0
		q.Rearm = &EnrichmentRearm{For: CodeIdentity(v.Code, s.ChildIdentity), Cause: v.Cause, Code: v.Code}
		_, err := updateRow(db, id, "progress = -1", nil, 0, "re-queued: the code that failed it changed ("+v.Code+")", q)
		return EnrichmentRequeued, err
	case stale && row.Progress == 0 && !identityOwned(v.rearmFor(), s.ChildIdentity):
		return r.retarget(ctx, publisher, s, row, v)
	case stale && row.Progress > 0:
		// A stale claimed row had a handler that never finished it (rule 6).
		w := v
		cost := 0.0
		if row.BeginAt != nil {
			cost = max(now.Sub(*row.BeginAt).Seconds(), 0)
		}
		w.FailedSeconds += cost
		w.Cause, w.Code, w.Lane = EnrichmentWaiting, "", nil
		w.Wait = &EnrichmentWait{Class: WaitInterrupted, LastEnd: now.UnixMilli(), Since: now.UnixMilli()}
		_, err := updateRow(db, id, "progress = ?", []any{row.Progress}, -1,
			fmt.Sprintf("waiting: no handler finished the row within %s", EnrichmentStaleAfter), w)
		return EnrichmentStillWaiting, err
	}
	msg, from := fmt.Sprintf("re-queued: the call cap is now %d", s.Cap), "progress = -1"
	if stale {
		msg, from = fmt.Sprintf("re-sent: the row waited %s without a claim", EnrichmentStaleAfter), "progress = 0"
	}
	if err := publisher.PublishTaskMessage(common.TaskSubject, common.TaskMessage{TaskID: id, TaskType: common.TaskTypeForkEnrichment}); err != nil {
		return "", fmt.Errorf("publish enrichment row %s: %w", id, err)
	}
	v.Published, v.Cause, v.Lane, v.Code, v.Wait = true, "", nil, "", nil
	_, err = updateRow(db, id, from, nil, 0, msg, v)
	return EnrichmentRequeued, err
}

// retarget re-decides a queued row re-armed for another identity that has not
// claimed it within EnrichmentStaleAfter (code review r1 F3): that build is gone
// or not consuming. Untried under this identity, the re-arm becomes this
// identity's and the row is re-sent; tried, the row goes back to the failure it
// was re-armed from, so a build never re-runs a failure of its own.
func (r EnrichmentRows) retarget(ctx context.Context, publisher TaskPublisher, s EnrichmentSweep, row *entity.Task, v EnrichmentVerdict) (string, error) {
	db := r.DB.WithContext(ctx)
	target := CodeIdentity(v.Rearm.Code, s.ChildIdentity)
	if target == "" || s.ChildIdentity == "" || slices.Contains(v.Tried, target) {
		q := v
		q.Cause, q.Code, q.Rearm = v.Rearm.Cause, v.Rearm.Code, nil
		_, err := updateRow(db, row.ID, "progress = 0", nil, -1,
			fmt.Sprintf("%s: the build its re-run was for did not claim it, and this build already ran it (%s)", v.Rearm.Cause, v.Rearm.Code), q)
		return EnrichmentLeft, err
	}
	if err := publisher.PublishTaskMessage(common.TaskSubject, common.TaskMessage{TaskID: row.ID, TaskType: common.TaskTypeForkEnrichment}); err != nil {
		return "", fmt.Errorf("publish enrichment row %s: %w", row.ID, err)
	}
	q := v
	q.Rearm = &EnrichmentRearm{For: target, Cause: v.Rearm.Cause, Code: v.Rearm.Code}
	_, err := updateRow(db, row.ID, "progress = 0", nil, 0,
		"re-sent: re-armed for this build (the build it was for did not claim it, "+v.Rearm.Code+")", q)
	return EnrichmentRequeued, err
}

// generationsOf reads the live settings and vision generations of the
// document's dataset, in one statement (P-RC267 D2): a retry runs against the
// settings and the vision collection as they are now (a settings change
// re-parses no parsed document, so the parse's generation would fail every
// retry's fence). A dataset without a fork profile is an error.
func (r EnrichmentRows) generationsOf(ctx context.Context, docID string) (int64, int32, error) {
	var kbIDs []string
	if err := r.DB.WithContext(ctx).Model(&entity.Document{}).Where("id = ?", docID).Limit(1).Pluck("kb_id", &kbIDs).Error; err != nil {
		return 0, 0, err
	}
	if len(kbIDs) == 0 {
		return 0, 0, fmt.Errorf("document %s not found", docID)
	}
	return dao.NewForkProfileDAO().Generations(ctx, r.DB, kbIDs[0])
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
// held elsewhere or not configured, a *SetupError for a configuration the
// attempt cannot use, a *ResourceError for a failed store read), or with
// BackfillQueued the publish failure. revision is the marker's, recorded on a
// re-armed row (design §7.2, F9).
func (b *EnrichmentBackfill) Queue(held context.Context, docID, revision string) (BackfillOutcome, string, error) {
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
	profile, visionGeneration, err := b.Store.ProfileSnapshot(held, in.KB.ID)
	if err != nil {
		return "", "", storeError("fork profile: %w", err)
	}
	if profile == nil || profile.Profile != entity.ForkProfileV1 {
		return "", "", setupError(CodeNoForkProfile, errors.New("fork profile: dataset has no fork profile"))
	}
	// The gate is tried once: a marker waits for the next pass instead of
	// holding the pass, at no cost (ResolveMarker).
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
	outcome, id, err := b.queueSource(gated, docID, revision, in, parse, profile, visionGeneration)
	return outcome, id, leaseError(gated, err)
}

// queueSource is Queue after the gate: it reads the source, plans and queues
// at visionGeneration, the vision generation read with profile.
func (b *EnrichmentBackfill) queueSource(held context.Context, docID, revision string, in Input, parse *entity.IngestionTask,
	profile *entity.ForkDatasetProfile, visionGeneration int32) (BackfillOutcome, string, error) {
	source, err := b.Store.SourceBytes(held, in.Doc)
	if err != nil {
		return "", "", storeError("fork profile: read source: %w", err)
	}
	if in.Doc.Size != int64(len(source)) {
		return "", "", setupError(CodeSourceSize, fmt.Errorf("fork profile: document size %d differs from the stored source (%d bytes)",
			in.Doc.Size, len(source)))
	}
	sum := sha256.Sum256(source)
	src := visioncanonical.Source{Name: docName(in.Doc), SHA256: hex.EncodeToString(sum[:]), BytesB64: base64.StdEncoding.EncodeToString(source)}
	docConfig, err := b.Store.DocumentConfig(held, docID)
	if err != nil {
		return "", "", storeError("fork profile: document config: %w", err)
	}
	parserConfig, kbParserConfig := PlanConfigs(profile, docConfig)
	scope := visioncanonical.Scope{TenantID: in.Tenant.ID, KBID: in.KB.ID, DocID: docID, Generation: parseGeneration(parse)}
	plan, err := b.Planner.Plan(held, planRequest(in, scope, src, parserConfig, kbParserConfig, visionGeneration))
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
		VisionGeneration: visionGeneration, ExpectedVersion: plan.Enrichment.ExpectedVersion, VLMModel: plan.Enrichment.VLMModel,
		VisionForDoc: plan.Enrichment.VisionForDoc, MarkerRevision: revision}, RearmSupersededOrDone)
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
