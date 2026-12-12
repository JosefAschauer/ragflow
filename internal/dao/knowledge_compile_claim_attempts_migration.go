package dao

import (
	"context"
	"errors"
	"fmt"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/entity"
)

// errClaimAttemptsMissing refuses a server start over a knowledge_compile_docs
// table without the claim_attempts column: every whole-row save of the
// scheduling row names it.
var errClaimAttemptsMissing = errors.New("knowledge_compile_docs has no claim_attempts column: " +
	"run `ragflow_server --migrate` of this build first")

// requireClaimAttempts is the server modes' migrate-first check for
// knowledge_compile_docs.claim_attempts.
func requireClaimAttempts(ctx context.Context, db *gorm.DB) error {
	migrator := db.WithContext(ctx).Migrator()
	if migrator.HasTable(&entity.KnowledgeCompileDataset{}) && !migrator.HasColumn(&entity.KnowledgeCompileDataset{}, "claim_attempts") {
		return errClaimAttemptsMissing
	}
	return nil
}

// migrateClaimAttempts adds knowledge_compile_docs.claim_attempts, the count
// of consecutive claims without a successful Ack (RC-649 U3), when AutoMigrate
// left it out: a versioned database runs no baseline AutoMigrate, and
// autoMigrateSafely swallows some failures on the way. The table is Go-only;
// 0 is the right start for every existing row, so there is no backfill.
func migrateClaimAttempts(ctx context.Context, db *gorm.DB) error {
	migrator := db.WithContext(ctx).Migrator()
	if !migrator.HasTable(&entity.KnowledgeCompileDataset{}) || migrator.HasColumn(&entity.KnowledgeCompileDataset{}, "claim_attempts") {
		return nil
	}
	if err := db.WithContext(ctx).Exec(
		"ALTER TABLE knowledge_compile_docs ADD COLUMN claim_attempts int NOT NULL DEFAULT 0",
	).Error; err != nil && !isDuplicateColumnErr(err) {
		return fmt.Errorf("failed to add knowledge_compile_docs.claim_attempts: %w", err)
	}
	common.Info("Added knowledge_compile_docs.claim_attempts")
	return nil
}
