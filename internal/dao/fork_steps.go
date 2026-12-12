package dao

import (
	"context"
	"errors"
	"fmt"

	"go.uber.org/zap"
	"gorm.io/gorm"

	"ragflow/internal/common"
)

// MigrateForkSteps runs the lab's schema and data steps that follow the
// baseline: the settings_generation column, the vision_generation column shape,
// the knowledge_compile_docs.claim_attempts column and the one-time fork
// settings backfill. Every step is idempotent, so migration.Migrate runs them
// on every --migrate, after the numbered steps and under the migrate lock.
func MigrateForkSteps(ctx context.Context, db *gorm.DB) error {
	if err := migrateForkSettingsGeneration(ctx, db); err != nil {
		return err
	}
	if _, err := migrateVisionGeneration(ctx, db); err != nil {
		return err
	}
	if err := migrateClaimAttempts(ctx, db); err != nil {
		return err
	}
	// The backfill writes the fork tables the baseline AutoMigrate created.
	if err := migrateForkSettingsBackfill(ctx, db); err != nil {
		return fmt.Errorf("failed to backfill fork settings: %w", err)
	}
	return nil
}

// ForkStepsReady reports whether MigrateForkSteps has nothing left to do, from
// each step's own check: the fork settings backfill marker and the
// settings_generation column (requireForkSettingsBackfill), the
// vision_generation columns (requireVisionGeneration) and the claim_attempts
// column (requireClaimAttempts). A pending step is (false, nil) and is logged
// by name; a failed read is an error.
func ForkStepsReady(ctx context.Context, db *gorm.DB) (bool, error) {
	for _, check := range []func(context.Context, *gorm.DB) error{requireForkSettingsBackfill, requireVisionGeneration, requireClaimAttempts} {
		err := check(ctx, db)
		if errors.Is(err, errForkSettingsNotBackfilled) || errors.Is(err, errForkSettingsGenerationMissing) ||
			errors.Is(err, errVisionGenerationMissing) || errors.Is(err, errClaimAttemptsMissing) {
			common.Info("Lab migrate step pending", zap.Error(err))
			return false, nil
		}
		if err != nil {
			return false, err
		}
	}
	return true, nil
}
