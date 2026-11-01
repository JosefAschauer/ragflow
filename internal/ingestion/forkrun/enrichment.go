package forkrun

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/cespare/xxhash/v2"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/entity"
)

// EnrichmentTaskType is the ledger task_type of a document's artifact-enrichment
// row (the fork's ARTIFACT_ENRICHMENT_TASK_TYPE). The range ledger readers
// (SQLStore.Ledger, the purge sweep's candidates) select the empty task_type only; the
// document purge deletes both kinds.
const EnrichmentTaskType = "artifact_enrichment"

// EnrichmentPage is the from_page and to_page of an enrichment row (the fork's
// MAXIMUM_TASK_PAGE_NUMBER).
const EnrichmentPage = 100000000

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
// otherwise a new unpublished row at progress 0, and every other live row (0 <=
// progress < 1) of the same generation is marked -1 "superseded" in the same
// transaction, so one live row per generation carries the need. The caller holds
// the document's run lease.
func (r EnrichmentRows) Create(ctx context.Context, docID, ingestionTaskID string, v EnrichmentVerdict) (string, error) {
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
			return nil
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

// supersede marks every other live row of the generation -1 "superseded".
func supersede(tx *gorm.DB, docID, keep, generation string) error {
	var live []entity.Task
	if err := tx.Where("doc_id = ? AND task_type = ? AND id <> ? AND progress >= 0 AND progress < 1", docID, EnrichmentTaskType, keep).
		Find(&live).Error; err != nil {
		return err
	}
	for i := range live {
		v, err := DecodeEnrichmentVerdict(&live[i])
		if err != nil || v.Generation != generation {
			continue
		}
		if err := writeTerminal(tx, live[i].ID, v, -1, "superseded", EnrichmentSuperseded, nil, 0); err != nil {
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
	switch {
	case parse == nil || parseGeneration(parse) != v.Generation || parse.Status == common.FAILED || parse.Status == common.STOPPED:
		return EnrichmentAbandonedRow, writeTerminal(r.DB.WithContext(ctx), id, v, -1,
			"abandoned: the parse of this generation did not complete", EnrichmentAbandoned, nil, 0)
	case parse.Status != common.COMPLETED:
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
