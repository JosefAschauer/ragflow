package migration

import (
	"context"
	"errors"
	"fmt"

	"go.uber.org/zap"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/ingestion/forkrun"
)

// migrateForkSteps is the lab's migrate hook: the fork schema and data steps
// (dao.MigrateForkSteps), then the conversion of the enrichment rows' legacy
// verdicts, then the agent template seed (dao.SeedCanvasTemplates), so a
// versioned database receives template changes too. Every step is idempotent.
// Migrate runs it on every --migrate, under the lock and after the numbered
// steps, so a lab step added later reaches a database that is already
// versioned. The seed runs last and is not part of forkStepsReady: a seed
// error cannot stop a readiness-gated step, and an empty gallery does not
// block a server start.
func migrateForkSteps(ctx context.Context, db *gorm.DB) error {
	if err := dao.MigrateForkSteps(ctx, db); err != nil {
		return err
	}
	// The verdict conversion lives here, not in dao: forkrun imports dao.
	converted, err := forkrun.MigrateLegacyEnrichmentVerdicts(ctx, db)
	if converted > 0 {
		common.Info("Converted legacy enrichment verdicts", zap.Int("rows", converted))
	}
	if err != nil {
		return fmt.Errorf("failed to migrate enrichment verdicts: %w", err)
	}
	if err := dao.SeedCanvasTemplates(ctx, db); err != nil {
		return fmt.Errorf("failed to seed canvas templates: %w", err)
	}
	return nil
}

// forkStepsReady reports whether migrateForkSteps has nothing left to do,
// from each step's own check. A pending step is (false, nil).
func forkStepsReady(ctx context.Context, db *gorm.DB) (bool, error) {
	if ready, err := dao.ForkStepsReady(ctx, db); err != nil || !ready {
		return false, err
	}
	err := forkrun.RequireEnrichmentVerdictsMigrated(ctx, db)
	if errors.Is(err, forkrun.ErrLegacyEnrichmentVerdicts) {
		common.Info("Lab migrate step pending", zap.Error(err))
		return false, nil
	}
	return err == nil, err
}
