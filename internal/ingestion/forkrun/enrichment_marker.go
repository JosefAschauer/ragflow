package forkrun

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

// EnrichmentBackfillTaskType is the ledger task_type of a document's
// "enrichment due" marker (design S6 §1): a config change of the document or
// its dataset writes it with the change, and the ingestor's marker pass
// resolves it (ResolveMarker). The range ledger readers, the purge candidates,
// supersede, the row sweep and the document purge all filter on other task
// types, so they never see it; a document delete takes it with doc_id.
const EnrichmentBackfillTaskType = "artifact_enrichment_backfill"

// EnrichmentMarkerBatch is the markers one upsert statement writes and one
// marker pass attempts (the fork's ARTIFACT_ENRICHMENT_RESWEEP_BATCH).
const EnrichmentMarkerBatch = 100

// MaxEnrichmentRetries bounds the marker's failed attempts.
const MaxEnrichmentRetries = 3

// enrichmentMarkerID is the document's one marker id,
// xxh64("<doc_id>:enrichment-backfill") as 16 hex digits.
func enrichmentMarkerID(docID string) string {
	return fmt.Sprintf("%016x", xxhash.Sum64String(docID+":enrichment-backfill"))
}

// markerRevision is a marker's chunk_ids: a token every write of the marker
// replaces, which the marker pass's writes compare (update_time is only
// millisecond-grained).
type markerRevision struct {
	Revision string `json:"revision"`
}

// MarkEnrichmentDue writes the documents' markers in db (the caller's
// transaction, so the marker commits with the config change), in statements of
// EnrichmentMarkerBatch rows: a new marker at progress 0, or an existing one
// with a new revision, retry_count 0 and the message. The conflict path runs no
// GORM update hook, so update_time and update_date are set here.
func MarkEnrichmentDue(ctx context.Context, db *gorm.DB, docIDs []string) error {
	now := time.Now().Local()
	ms, date := now.UnixMilli(), now.Truncate(time.Second)
	const msg = "enrichment due: the enrichment configuration changed"
	set := append(clause.AssignmentColumns([]string{"chunk_ids", "update_time", "update_date"}),
		clause.Assignment{Column: clause.Column{Name: "retry_count"}, Value: 0},
		clause.Assignment{Column: clause.Column{Name: "progress_msg"}, Value: msg})
	for start := 0; start < len(docIDs); start += EnrichmentMarkerBatch {
		batch := docIDs[start:min(start+EnrichmentMarkerBatch, len(docIDs))]
		rows := make([]entity.Task, 0, len(batch))
		for _, docID := range batch {
			data, err := json.Marshal(markerRevision{Revision: common.GenerateUUID()})
			if err != nil {
				return err
			}
			revision, message := string(data), msg
			rows = append(rows, entity.Task{ID: enrichmentMarkerID(docID), DocID: docID, FromPage: EnrichmentPage, ToPage: EnrichmentPage,
				TaskType: EnrichmentBackfillTaskType, ProgressMsg: &message, ChunkIDs: &revision,
				BaseModel: entity.BaseModel{CreateTime: &ms, CreateDate: &date, UpdateTime: &ms, UpdateDate: &date}})
		}
		if err := db.WithContext(ctx).Clauses(clause.OnConflict{Columns: []clause.Column{{Name: "id"}}, DoUpdates: set}).
			Create(&rows).Error; err != nil {
			return fmt.Errorf("mark enrichment due: %w", err)
		}
	}
	return nil
}

// EnrichmentMarker is a due marker as the pass read it: its document and the
// revision its writes compare (ResolveMarker re-reads the attempts under the
// lease).
type EnrichmentMarker struct {
	ID, DocID, Revision string
}

// DueMarkers reads up to EnrichmentMarkerBatch markers after the cursor, in id
// order, whose document has no ingestion task in a non-terminal status (no
// join to document: a deleted document's marker is read and cleared). It
// returns the cursor of the next pass: the last id read, or "" once the scan
// reached the last marker, so markers the pass leaves cannot hide the ones
// behind them.
func (r EnrichmentRows) DueMarkers(ctx context.Context, after string) ([]EnrichmentMarker, string, error) {
	var rows []entity.Task
	if err := r.DB.WithContext(ctx).
		Where("task_type = ? AND id > ? AND NOT EXISTS (SELECT 1 FROM ingestion_task it WHERE it.document_id = task.doc_id AND it.status IN ?)",
			EnrichmentBackfillTaskType, after, common.ActiveTaskStatuses).
		Order("id").Limit(EnrichmentMarkerBatch).Find(&rows).Error; err != nil {
		return nil, after, err
	}
	markers := make([]EnrichmentMarker, len(rows))
	for i, row := range rows {
		markers[i] = EnrichmentMarker{ID: row.ID, DocID: row.DocID, Revision: stringValue(row.ChunkIDs)}
	}
	next := ""
	if len(rows) == EnrichmentMarkerBatch {
		next = rows[len(rows)-1].ID
	}
	return markers, next, nil
}

// What ResolveMarker did with a marker.
const (
	// MarkerLeft: the lease or the large-source gate is held elsewhere, the
	// parse is not terminal, or the ingestor is stopping; untouched, not an
	// attempt.
	MarkerLeft = "left"
	// MarkerCleared: nothing to queue (nothing parsed, enrichment off, the
	// document current); deleted.
	MarkerCleared = "cleared"
	// MarkerQueued: a row was created or re-armed; deleted.
	MarkerQueued = "queued"
	// MarkerRefused: the plan refused the configuration; deleted.
	MarkerRefused = "refused"
	// MarkerRetried: the attempt failed; retry_count + 1.
	MarkerRetried = "retried"
	// MarkerExhausted: the attempt failed for the MaxEnrichmentRetries-th
	// time; deleted.
	MarkerExhausted = "exhausted"
	// MarkerChanged: the marker no longer carries the revision read: a newer
	// write landed (it stays for the next pass with its new revision) or it was
	// deleted since the pass read it.
	MarkerChanged = "changed"
)

// ResolveMarker attempts one due marker under the document's run lease
// (design S6 §3): Queue's outcome decides whether the marker is left, deleted
// or counted, and every write compares the revision read, so a config change
// that lands during the attempt keeps its marker. err is the attempt's
// failure (with MarkerQueued a failed publish, the row sweep publishes the
// row) or a failed marker write.
func (b *EnrichmentBackfill) ResolveMarker(ctx context.Context, m EnrichmentMarker) (string, error) {
	held, release, err := HoldRunLease(ctx, m.DocID, fmt.Sprintf("%s:enrichment-marker:%d", b.Owner, time.Now().UnixNano()))
	if errors.Is(err, ErrLeaseUnavailable) {
		return MarkerLeft, nil
	}
	if err != nil {
		return "", err
	}
	defer release()
	// The attempts are re-read under the lease: the pass's snapshot may predate
	// another ingestor's attempt on the same revision.
	var stored []entity.Task
	if err := b.Rows.DB.WithContext(held).Where("id = ? AND task_type = ? AND chunk_ids = ?", m.ID, EnrichmentBackfillTaskType, m.Revision).
		Limit(1).Find(&stored).Error; err != nil {
		return "", err
	}
	if len(stored) == 0 {
		return MarkerChanged, nil
	}
	attempts := stored[0].RetryCount
	outcome, _, queueErr := b.Queue(held, m.DocID)
	switch {
	case outcome == BackfillQueued:
		return b.dropMarker(held, m, MarkerQueued, queueErr)
	case queueErr == nil && outcome == BackfillWaiting:
		return MarkerLeft, nil
	case queueErr == nil:
		return b.dropMarker(held, m, MarkerCleared, nil)
	case ctx.Err() != nil || LeaseLost(held, queueErr):
		// A shutdown (or a lost lease) is not the document's failure.
		return MarkerLeft, queueErr
	case errors.Is(queueErr, ErrNotAdmitted):
		return b.dropMarker(held, m, MarkerRefused, queueErr)
	case errors.Is(queueErr, ErrLargeSourceBusy):
		// A large run holds the gate (for hours): the marker waits for it and
		// is never exhausted by it.
		return MarkerLeft, nil
	case attempts+1 >= MaxEnrichmentRetries:
		return b.dropMarker(held, m, MarkerExhausted, queueErr)
	}
	result := b.Rows.DB.WithContext(held).Model(&entity.Task{}).Where("id = ? AND chunk_ids = ?", m.ID, m.Revision).
		Updates(map[string]any{"retry_count": attempts + 1, "progress_msg": fmt.Sprintf("attempt %d of %d failed: %v", attempts+1,
			MaxEnrichmentRetries, queueErr)})
	if result.Error != nil {
		return "", result.Error
	}
	if result.RowsAffected == 0 {
		return MarkerChanged, queueErr
	}
	return MarkerRetried, queueErr
}

// dropMarker deletes the marker if it still carries the revision read.
func (b *EnrichmentBackfill) dropMarker(held context.Context, m EnrichmentMarker, outcome string, cause error) (string, error) {
	result := b.Rows.DB.WithContext(held).Where("id = ? AND task_type = ? AND chunk_ids = ?", m.ID, EnrichmentBackfillTaskType, m.Revision).
		Delete(&entity.Task{})
	if result.Error != nil {
		return "", result.Error
	}
	if result.RowsAffected == 0 {
		return MarkerChanged, cause
	}
	return outcome, cause
}
