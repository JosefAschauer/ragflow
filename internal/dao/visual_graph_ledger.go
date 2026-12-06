package dao

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/cespare/xxhash/v2"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"

	"ragflow/internal/common"
	"ragflow/internal/entity"
)

// The visual-graph ledger rows in the shared task table (VG design §1, R2-3).
// The due marker and the build row are dataset rows (doc_id = kb_id); the
// purge-open row is a document row (doc_id = the document), so every document
// deleter's doc_id delete removes it. The range ledger readers, the purge
// candidates and the document purge filter on other task types.
const (
	// VisualGraphDueTaskType is the due marker: chunk_ids {"revision"}, new on
	// every write; digest is the purge token, new on every purge.
	VisualGraphDueTaskType = "visual_graph_due"
	// VisualGraphTaskType is the build row: chunk_ids is the verdict of the
	// current attempt, retry_count its count (VG design §10).
	VisualGraphTaskType = "visual_graph"
	// VisualGraphPurgingTaskType is a document's purge-open row, written with
	// the token bump and deleted by the purge's success transaction.
	VisualGraphPurgingTaskType = "visual_graph_purging"
)

// VisualGraphMaxRetries is the counted attempts after which a dataset's build
// is exhausted until new evidence (VG design V11).
const VisualGraphMaxRetries = 3

// How a build attempt ended, the verdict's "ended". Empty means the attempt
// never wrote its end (a crash, a lost lease, a stale reclaim).
const (
	VisualGraphEndedShutdown   = "shutdown"
	VisualGraphEndedContended  = "contended"
	VisualGraphEndedSuperseded = "superseded"
	VisualGraphEndedFailed     = "failed"
	VisualGraphEndedSuccess    = "success"
	// VisualGraphEndedExhausted is written only by ArmBuild, never by EndBuild.
	VisualGraphEndedExhausted = "exhausted"
)

var (
	// ErrBuildRowChanged: the build row no longer carries the verdict read
	// (re-armed, ended or deleted since); nothing was written.
	ErrBuildRowChanged = errors.New("visual graph build row changed")
	// ErrBuildExhausted: ArmBuild refused because the dataset's attempts are
	// exhausted and no new evidence arrived since the last one.
	ErrBuildExhausted = errors.New("visual graph build exhausted")
)

// visualGraphMarkerBatch is the markers one upsert statement writes.
const visualGraphMarkerBatch = 100

func vgID(key string) string { return fmt.Sprintf("%016x", xxhash.Sum64String(key)) }

func visualGraphDueID(kbID string) string      { return vgID(kbID + ":visual-graph-due") }
func visualGraphPurgingID(docID string) string { return vgID(docID + ":visual-graph-purging") }

// VisualGraphBuildID is the id of the dataset's build row, the build's task id.
func VisualGraphBuildID(kbID string) string { return vgID(kbID + ":visual-graph") }
func visualGraphRevision() (string, error)  { return markerRevisionJSON(common.GenerateUUID()) }
func markerRevisionJSON(rev string) (string, error) {
	data, err := json.Marshal(struct {
		Revision string `json:"revision"`
	}{rev})
	return string(data), err
}

// visualGraphVerdict is the build row's chunk_ids (plan decision D-a).
// BuiltThroughMs is the snapshot of the last published success; the rest
// describe the current (or last) attempt.
type visualGraphVerdict struct {
	DueRevision    string `json:"due_revision"`
	PurgeToken     string `json:"purge_token"`
	SnapshotMs     int64  `json:"snapshot_ms"`
	Owner          string `json:"owner"`
	BuiltThroughMs int64  `json:"built_through_ms"`
	Ended          string `json:"ended"`
}

func stringOf(p *string) string {
	if p == nil {
		return ""
	}
	return *p
}

// findTask reads the row with the id and task type, nil when absent.
func findTask(ctx context.Context, db *gorm.DB, id, taskType string) (*entity.Task, error) {
	var rows []entity.Task
	if err := db.WithContext(ctx).Where("id = ? AND task_type = ?", id, taskType).Limit(1).Find(&rows).Error; err != nil {
		return nil, err
	}
	if len(rows) == 0 {
		return nil, nil
	}
	return &rows[0], nil
}

// markerRevisionOf reads the due marker's revision, "" when there is no marker.
func markerRevisionOf(ctx context.Context, db *gorm.DB, kbID string) (string, error) {
	marker, err := findTask(ctx, db, visualGraphDueID(kbID), VisualGraphDueTaskType)
	if err != nil || marker == nil {
		return "", err
	}
	var rev struct {
		Revision string `json:"revision"`
	}
	if err := json.Unmarshal([]byte(stringOf(marker.ChunkIDs)), &rev); err != nil {
		return "", fmt.Errorf("visual graph marker of %s: %w", kbID, err)
	}
	return rev.Revision, nil
}

// upsertMarkers writes the due markers with new revisions; withToken also
// gives each a new purge token (digest). The conflict path runs no GORM hook,
// so update_time and update_date are set here.
func upsertMarkers(ctx context.Context, tx *gorm.DB, kbIDs []string, withToken bool, msg string) error {
	now := time.Now().Local()
	ms, date := now.UnixMilli(), now.Truncate(time.Second)
	columns := []string{"chunk_ids", "update_time", "update_date", "progress_msg"}
	if withToken {
		columns = append(columns, "digest")
	}
	for start := 0; start < len(kbIDs); start += visualGraphMarkerBatch {
		batch := kbIDs[start:min(start+visualGraphMarkerBatch, len(kbIDs))]
		rows := make([]entity.Task, 0, len(batch))
		for _, kbID := range batch {
			revision, err := visualGraphRevision()
			if err != nil {
				return err
			}
			message := msg
			row := entity.Task{ID: visualGraphDueID(kbID), DocID: kbID, TaskType: VisualGraphDueTaskType,
				ProgressMsg: &message, ChunkIDs: &revision,
				BaseModel: entity.BaseModel{CreateTime: &ms, CreateDate: &date, UpdateTime: &ms, UpdateDate: &date}}
			if withToken {
				token := common.GenerateUUID()
				row.Digest = &token
			}
			rows = append(rows, row)
		}
		if err := tx.WithContext(ctx).Clauses(clause.OnConflict{Columns: []clause.Column{{Name: "id"}},
			DoUpdates: clause.AssignmentColumns(columns)}).Create(&rows).Error; err != nil {
			return err
		}
	}
	return nil
}

// MarkVisualGraphDue writes the due marker of every dataset in kbIDs that has
// a fork profile, in tx (the caller's transaction, so the marker commits with
// its cause): a new marker, or an existing one with a new revision. It never
// touches the purge token (digest); only purges move it.
func MarkVisualGraphDue(ctx context.Context, tx *gorm.DB, kbIDs []string) error {
	if len(kbIDs) == 0 {
		return nil
	}
	var forkKBs []string
	if err := tx.WithContext(ctx).Model(&entity.ForkDatasetProfile{}).Where("kb_id IN ?", kbIDs).
		Order("kb_id").Pluck("kb_id", &forkKBs).Error; err != nil {
		return fmt.Errorf("mark visual graph due: %w", err)
	}
	if err := upsertMarkers(ctx, tx, forkKBs, false, "visual graph due: its inputs changed"); err != nil {
		return fmt.Errorf("mark visual graph due: %w", err)
	}
	return nil
}

// BumpPurgeToken moves the dataset's purge token in tx: the marker upsert
// with a new revision and a new token, plus, when docID is set, the
// document's purge-open row upserted on its stable id (VG design §10 (1)).
func BumpPurgeToken(ctx context.Context, tx *gorm.DB, kbID, docID string) error {
	if err := upsertMarkers(ctx, tx, []string{kbID}, true, "visual graph due: a document purge"); err != nil {
		return fmt.Errorf("bump visual graph purge token: %w", err)
	}
	if docID == "" {
		return nil
	}
	now := time.Now().Local()
	ms, date := now.UnixMilli(), now.Truncate(time.Second)
	row := entity.Task{ID: visualGraphPurgingID(docID), DocID: docID, TaskType: VisualGraphPurgingTaskType,
		BaseModel: entity.BaseModel{CreateTime: &ms, CreateDate: &date, UpdateTime: &ms, UpdateDate: &date}}
	if err := tx.WithContext(ctx).Clauses(clause.OnConflict{Columns: []clause.Column{{Name: "id"}},
		DoUpdates: clause.AssignmentColumns([]string{"update_time", "update_date"})}).Create(&row).Error; err != nil {
		return fmt.Errorf("write visual graph purge-open row: %w", err)
	}
	return nil
}

// ReadFence reads the dataset's purge token ("" when it has no marker) and
// whether its knowledgebase row exists.
func ReadFence(ctx context.Context, tx *gorm.DB, kbID string) (string, bool, error) {
	marker, err := findTask(ctx, tx, visualGraphDueID(kbID), VisualGraphDueTaskType)
	if err != nil {
		return "", false, err
	}
	var n int64
	if err := tx.WithContext(ctx).Model(&entity.Knowledgebase{}).Where("id = ?", kbID).Count(&n).Error; err != nil {
		return "", false, err
	}
	token := ""
	if marker != nil {
		token = stringOf(marker.Digest)
	}
	return token, n > 0, nil
}

// completedAfter reports whether the dataset has a COMPLETED ingestion task
// stamped after ms.
func completedAfter(ctx context.Context, db *gorm.DB, kbID string, ms int64) (bool, error) {
	var ids []string
	err := db.WithContext(ctx).Model(&entity.IngestionTask{}).
		Where("dataset_id = ? AND status = ? AND update_time > ?", kbID, common.COMPLETED, ms).
		Limit(1).Pluck("id", &ids).Error
	return len(ids) > 0, err
}

// readBuild reads the build row and its verdict; nil when absent.
func readBuild(ctx context.Context, db *gorm.DB, kbID string) (*entity.Task, visualGraphVerdict, error) {
	var verdict visualGraphVerdict
	row, err := findTask(ctx, db, VisualGraphBuildID(kbID), VisualGraphTaskType)
	if err != nil || row == nil {
		return nil, verdict, err
	}
	if err := json.Unmarshal([]byte(stringOf(row.ChunkIDs)), &verdict); err != nil {
		return nil, verdict, fmt.Errorf("visual graph build row of %s: %w", kbID, err)
	}
	return row, verdict, nil
}

// Due reports whether the dataset's visual graph is due (VG design R2-1): its
// marker exists, it has no build row, or a COMPLETED ingestion task of the
// dataset is later than the last published build's snapshot.
func Due(ctx context.Context, db *gorm.DB, kbID string) (bool, error) {
	marker, err := findTask(ctx, db, visualGraphDueID(kbID), VisualGraphDueTaskType)
	if err != nil || marker != nil {
		return marker != nil, err
	}
	row, verdict, err := readBuild(ctx, db, kbID)
	if err != nil {
		return false, err
	}
	if row == nil {
		return true, nil
	}
	return completedAfter(ctx, db, kbID, verdict.BuiltThroughMs)
}

// OpenPurges returns the documents of the dataset that have a purge-open row.
func OpenPurges(ctx context.Context, tx *gorm.DB, kbID string) ([]string, error) {
	var docIDs []string
	err := tx.WithContext(ctx).Model(&entity.Task{}).
		Where("task_type = ? AND doc_id IN (SELECT id FROM document WHERE kb_id = ?)", VisualGraphPurgingTaskType, kbID).
		Order("doc_id").Pluck("doc_id", &docIDs).Error
	return docIDs, err
}

// writeBuild replaces the build row's verdict if it still carries read
// (compare-and-set on chunk_ids, plan decision D-a).
func writeBuild(ctx context.Context, tx *gorm.DB, kbID, read string, verdict visualGraphVerdict, set map[string]any) error {
	data, err := json.Marshal(verdict)
	if err != nil {
		return err
	}
	set["chunk_ids"] = string(data)
	result := tx.WithContext(ctx).Model(&entity.Task{}).
		Where("id = ? AND task_type = ? AND chunk_ids = ?", VisualGraphBuildID(kbID), VisualGraphTaskType, read).Updates(set)
	if result.Error != nil {
		return result.Error
	}
	if result.RowsAffected == 0 {
		return ErrBuildRowChanged
	}
	return nil
}

// ArmBuild arms the dataset's build row for a new attempt by owner, with the
// purge token and the snapshot the caller read under the fence lock (VG
// design §9 row 8 as §10 and §10.1 row 5 amend it). The previous attempt
// counts retry + 1 when it ended empty (crash, lost lease, stale reclaim) or
// "failed"; new evidence (a marker revision other than the previous attempt's,
// or a completion after its snapshot) resets the count to 0. The count is
// taken before the exhaustion check: reaching VisualGraphMaxRetries writes the
// count and "exhausted" and refuses with ErrBuildExhausted; an exhausted row
// counts nothing and refuses until new evidence. Every write is a
// compare-and-set; a lost one is ErrBuildRowChanged. The armed row carries
// visionGeneration, the dataset's vision generation the build's input read
// (P-RC267 G5); an exhausted write leaves it.
func ArmBuild(ctx context.Context, tx *gorm.DB, kbID, token string, snapshotMs int64, owner string, visionGeneration int32) error {
	revision, err := markerRevisionOf(ctx, tx, kbID)
	if err != nil {
		return err
	}
	row, prev, err := readBuild(ctx, tx, kbID)
	if err != nil {
		return err
	}
	next := visualGraphVerdict{DueRevision: revision, PurgeToken: token, SnapshotMs: snapshotMs, Owner: owner}
	if row == nil {
		data, err := json.Marshal(next)
		if err != nil {
			return err
		}
		verdict := string(data)
		create := entity.Task{ID: VisualGraphBuildID(kbID), DocID: kbID, TaskType: VisualGraphTaskType, ChunkIDs: &verdict,
			VisionGeneration: visionGeneration}
		result := tx.WithContext(ctx).Clauses(clause.OnConflict{DoNothing: true}).Create(&create)
		if result.Error != nil {
			return result.Error
		}
		if result.RowsAffected == 0 {
			return ErrBuildRowChanged
		}
		return nil
	}
	evidence := revision != "" && revision != prev.DueRevision
	if !evidence {
		if evidence, err = completedAfter(ctx, tx, kbID, prev.SnapshotMs); err != nil {
			return err
		}
	}
	read := stringOf(row.ChunkIDs)
	retries := row.RetryCount
	switch {
	case evidence:
		retries = 0
	case prev.Ended == VisualGraphEndedExhausted:
		return ErrBuildExhausted
	case prev.Ended == "" || prev.Ended == VisualGraphEndedFailed:
		retries++
	}
	if retries >= VisualGraphMaxRetries {
		exhausted := prev
		exhausted.Ended = VisualGraphEndedExhausted
		if err := writeBuild(ctx, tx, kbID, read, exhausted, map[string]any{"retry_count": retries}); err != nil {
			return err
		}
		return ErrBuildExhausted
	}
	next.BuiltThroughMs = prev.BuiltThroughMs
	return writeBuild(ctx, tx, kbID, read, next, map[string]any{"retry_count": retries, "progress": 0, "vision_generation": visionGeneration})
}

// EndBuild writes the end of owner's attempt on the dataset's build row and
// returns the "ended" it wrote. The row must still be owner's unended attempt,
// else ErrBuildRowChanged. A success is published only when the purge token
// still equals the armed one and the knowledgebase row exists; otherwise it is
// written as "superseded" (progress -1). A published success sets
// built_through_ms to the attempt's snapshot, resets retry_count and deletes
// the due marker iff its revision is the armed one. For a success the caller
// opens tx after taking the fence lock.
func EndBuild(ctx context.Context, tx *gorm.DB, kbID, owner, ended string, progress float64) (string, error) {
	switch ended {
	case VisualGraphEndedShutdown, VisualGraphEndedContended, VisualGraphEndedSuperseded, VisualGraphEndedFailed, VisualGraphEndedSuccess:
	default:
		return "", fmt.Errorf("visual graph build end %q is not an attempt end", ended)
	}
	row, verdict, err := readBuild(ctx, tx, kbID)
	if err != nil {
		return "", err
	}
	if row == nil || verdict.Owner != owner || verdict.Ended != "" {
		return "", ErrBuildRowChanged
	}
	read := stringOf(row.ChunkIDs)
	set := map[string]any{"progress": progress}
	if ended == VisualGraphEndedSuccess {
		token, kbExists, err := ReadFence(ctx, tx, kbID)
		if err != nil {
			return "", err
		}
		if token != verdict.PurgeToken || !kbExists {
			ended, set["progress"] = VisualGraphEndedSuperseded, -1
		}
	}
	armed := verdict
	verdict.Ended = ended
	if ended == VisualGraphEndedSuccess {
		verdict.BuiltThroughMs = verdict.SnapshotMs
		set["retry_count"] = 0
	}
	if err := writeBuild(ctx, tx, kbID, read, verdict, set); err != nil {
		return "", err
	}
	if ended == VisualGraphEndedSuccess && armed.DueRevision != "" {
		revision, err := markerRevisionJSON(armed.DueRevision)
		if err != nil {
			return "", err
		}
		if err := tx.WithContext(ctx).Where("id = ? AND task_type = ? AND chunk_ids = ?",
			visualGraphDueID(kbID), VisualGraphDueTaskType, revision).Delete(&entity.Task{}).Error; err != nil {
			return "", err
		}
	}
	return ended, nil
}

// DeleteVisualGraphMarker deletes the dataset's due marker, its purge token
// with it. The sweep calls it for a dataset whose visual graph is off (while
// no build holds the dataset's lease) or whose knowledgebase row is gone.
func DeleteVisualGraphMarker(ctx context.Context, tx *gorm.DB, kbID string) error {
	return tx.WithContext(ctx).Where("id = ? AND task_type = ?", visualGraphDueID(kbID), VisualGraphDueTaskType).
		Delete(&entity.Task{}).Error
}

// DeleteDatasetRows deletes the due marker and the build row of the datasets.
func DeleteDatasetRows(ctx context.Context, tx *gorm.DB, kbIDs []string) error {
	if len(kbIDs) == 0 {
		return nil
	}
	return tx.WithContext(ctx).Where("doc_id IN ? AND task_type IN ?", kbIDs,
		[]string{VisualGraphDueTaskType, VisualGraphTaskType}).Delete(&entity.Task{}).Error
}
