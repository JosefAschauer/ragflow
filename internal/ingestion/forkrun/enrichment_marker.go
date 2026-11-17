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
// with a new revision, its attempts' cost (process_duration) reset and the
// message (unit 4 design §7.2: a new configuration write restarts the pacing).
// The conflict path runs no GORM update hook, so update_time and update_date
// are set here.
func MarkEnrichmentDue(ctx context.Context, db *gorm.DB, docIDs []string) error {
	now := time.Now().Local()
	ms, date := now.UnixMilli(), now.Truncate(time.Second)
	const msg = "enrichment due: the enrichment configuration changed"
	set := append(clause.AssignmentColumns([]string{"chunk_ids", "update_time", "update_date"}),
		clause.Assignment{Column: clause.Column{Name: "process_duration"}, Value: 0},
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
// join to document: a deleted document's marker is read and cleared), and
// returns those whose attempts' yield is due (unit 4 design §7.2: a marker
// whose attempts failed waits as long as they took since its last write). It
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
	now := enrichmentNow()
	markers := make([]EnrichmentMarker, 0, len(rows))
	for _, row := range rows {
		var since int64
		if row.UpdateTime != nil {
			since = *row.UpdateTime
		}
		if !due(now, since, row.ProcessDuration) {
			continue
		}
		markers = append(markers, EnrichmentMarker{ID: row.ID, DocID: row.DocID, Revision: stringValue(row.ChunkIDs)})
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
	// MarkerRefused: the plan, a validation or the admission refused the
	// configuration; deleted.
	MarkerRefused = "refused"
	// MarkerDeferred: the attempt failed on something else (a store read, the
	// planner); the marker stays and waits as long as its attempts took.
	MarkerDeferred = "deferred"
	// MarkerChanged: the marker no longer carries the revision read: a newer
	// write landed (it stays for the next pass with its new revision) or it was
	// deleted since the pass read it.
	MarkerChanged = "changed"
)

// ResolveMarker attempts one due marker under the document's run lease
// (design S6 §3, unit 4 §7.2): Queue's outcome decides whether the marker is
// left, deleted or deferred with its attempt's cost, and every write compares
// the revision read, so a config change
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
	started := enrichmentNow()
	outcome, _, queueErr := b.Queue(held, m.DocID, markerToken(m.Revision))
	var setup *SetupError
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
	case errors.Is(queueErr, ErrNotAdmitted), errors.As(queueErr, &setup), errors.Is(queueErr, ErrChildTooLarge):
		// The configuration itself is refused: no later attempt changes that.
		return b.dropMarker(held, m, MarkerRefused, queueErr)
	case errors.Is(queueErr, ErrLargeSourceBusy):
		// A large run holds the gate (for hours): the marker waits for it,
		// at no cost.
		return MarkerLeft, nil
	}
	// Any other failure keeps the marker (unit 4 design §7.2, F11): its
	// attempts' duration is the yield the next pass waits for.
	cost := enrichmentNow().Sub(started).Seconds()
	result := b.Rows.DB.WithContext(held).Model(&entity.Task{}).Where("id = ? AND chunk_ids = ?", m.ID, m.Revision).
		Updates(map[string]any{"process_duration": gorm.Expr("process_duration + ?", cost),
			"progress_msg": fmt.Sprintf("attempt failed: %v", queueErr)})
	if result.Error != nil {
		return "", result.Error
	}
	if result.RowsAffected == 0 {
		return MarkerChanged, queueErr
	}
	return MarkerDeferred, queueErr
}

// markerToken is a marker revision's token (its chunk_ids {"revision": ...}),
// the value a re-arm records in the row's verdict (design §7.2, F9); the raw
// text when it is no such object.
func markerToken(revision string) string {
	var r markerRevision
	if json.Unmarshal([]byte(revision), &r) == nil && r.Revision != "" {
		return r.Revision
	}
	return revision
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
