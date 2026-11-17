package main

import (
	"context"

	"go.uber.org/zap"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/ingestion/forkrun"
)

// migrateEnrichmentVerdicts is the --migrate step that converts the
// enrichment rows' legacy verdicts (unit 4 design §7.4); it fails while a
// legacy row remains, and can be repeated.
func migrateEnrichmentVerdicts(ctx context.Context) error {
	converted, err := forkrun.MigrateLegacyEnrichmentVerdicts(ctx, dao.DB)
	if converted > 0 {
		common.Info("Converted legacy enrichment verdicts", zap.Int("rows", converted))
	}
	return err
}

// checkEnrichmentVerdicts refuses an ingestor start, the one process that runs
// enrichment rows, while a legacy verdict remains.
func checkEnrichmentVerdicts(ctx context.Context, serverType common.ServerType) error {
	if serverType != common.ServerTypeIngestion {
		return nil
	}
	return forkrun.RequireEnrichmentVerdictsMigrated(ctx, dao.DB)
}
