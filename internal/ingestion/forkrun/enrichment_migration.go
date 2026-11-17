package forkrun

import (
	"context"
	"errors"
	"fmt"

	"gorm.io/gorm"

	"ragflow/internal/entity"
)

// The verdict causes the enrichment rows carried before unit 4 (design §7.4):
// a retryable or exhausted row, and a lane row whose model call failed. Only
// the migration knows them; the sweep and the handler never write or read
// them.
var legacyVerdictPatterns = []string{`%"cause":"retryable"%`, `%"cause":"exhausted"%`, `%"lane":{"cause":"error"%`}

// legacyCode is the failed code a converted row carries: a child-family code,
// so the first code identity re-arms it once (design §7.1, legacy rows).
const legacyCode = "legacy"

// ErrLegacyEnrichmentVerdicts refuses a step or a start while legacy verdicts
// remain.
var ErrLegacyEnrichmentVerdicts = errors.New("enrichment rows with a legacy verdict remain: run `ragflow_server --migrate` of this build")

// legacyRows reads the enrichment rows whose verdict carries a legacy cause.
func legacyRows(ctx context.Context, db *gorm.DB) ([]entity.Task, error) {
	var out []entity.Task
	for _, pattern := range legacyVerdictPatterns {
		var rows []entity.Task
		if err := db.WithContext(ctx).Where("task_type = ? AND chunk_ids LIKE ?", EnrichmentTaskType, pattern).Find(&rows).Error; err != nil {
			return nil, err
		}
		out = append(out, rows...)
	}
	return out, nil
}

// MigrateLegacyEnrichmentVerdicts converts every legacy verdict to failed,
// code "legacy", with no tried identity (design §7.4): decoded and re-encoded
// in Go, each row written only while it still carries the verdict read, so a
// repeated run changes nothing. It then counts the legacy rows left and fails
// while any remains (F15); the step can be repeated.
func MigrateLegacyEnrichmentVerdicts(ctx context.Context, db *gorm.DB) (int, error) {
	rows, err := legacyRows(ctx, db)
	if err != nil {
		return 0, err
	}
	converted := 0
	for i := range rows {
		v, err := DecodeEnrichmentVerdict(&rows[i])
		if err != nil {
			return converted, fmt.Errorf("enrichment row %s: %w", rows[i].ID, err)
		}
		v.Cause, v.Code, v.Lane, v.Tried, v.Wait = EnrichmentFailed, legacyCode, nil, nil, nil
		verdict, err := encodeVerdict(v)
		if err != nil {
			return converted, err
		}
		result := db.WithContext(ctx).Model(&entity.Task{}).Where("id = ? AND chunk_ids = ?", rows[i].ID, stringValue(rows[i].ChunkIDs)).
			Update("chunk_ids", verdict)
		if result.Error != nil {
			return converted, result.Error
		}
		converted += int(result.RowsAffected)
	}
	if err := RequireEnrichmentVerdictsMigrated(ctx, db); err != nil {
		return converted, err
	}
	return converted, nil
}

// RequireEnrichmentVerdictsMigrated refuses while any enrichment row still
// carries a legacy verdict: the app does not start on a half-converted table.
func RequireEnrichmentVerdictsMigrated(ctx context.Context, db *gorm.DB) error {
	left, err := legacyRows(ctx, db)
	if err != nil {
		return err
	}
	if len(left) > 0 {
		return fmt.Errorf("%w (%d rows)", ErrLegacyEnrichmentVerdicts, len(left))
	}
	return nil
}
