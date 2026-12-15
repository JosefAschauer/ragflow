package dao

import (
	"context"
	"errors"
	"fmt"

	"ragflow/internal/common"
	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// errQueueCounterMissing refuses a server start over a knowledge_compile_docs
// table without the last_queue_position column: every backlog append numbers
// its entries from it.
var errQueueCounterMissing = errors.New("knowledge_compile_docs has no last_queue_position column: " +
	"run `ragflow_server --migrate` of this build first")

// errQueueCounterBehind refuses a server start over a position counter that is
// negative or below the dataset's largest backlog position: the next append
// would reuse a position.
var errQueueCounterBehind = errors.New("knowledge_compile_docs.last_queue_position is behind the backlog: " +
	"run `ragflow_server --migrate` of this build first")

// queueCounterTarget is the value a dataset's counter must at least have: the
// largest backlog position, and never below 0. It is one dialect-neutral
// correlated subquery (no GREATEST, which SQLite lacks) and reads only the
// backlog, so MySQL's error 1093 does not apply to the UPDATE that uses it.
const queueCounterTarget = "(SELECT CASE WHEN MAX(b.queue_position) > 0 THEN MAX(b.queue_position) ELSE 0 END " +
	"FROM knowledge_compile_docs_backlog b WHERE b.dataset_id = knowledge_compile_docs.dataset_id)"

// requireQueueCounter is the server modes' migrate-first check for
// knowledge_compile_docs.last_queue_position.
func requireQueueCounter(ctx context.Context, db *gorm.DB) error {
	migrator := db.WithContext(ctx).Migrator()
	if !migrator.HasTable(&entity.KnowledgeCompileDataset{}) {
		return nil
	}
	if !migrator.HasColumn(&entity.KnowledgeCompileDataset{}, "last_queue_position") {
		return errQueueCounterMissing
	}
	floor := "0"
	if migrator.HasTable(&entity.KnowledgeCompileBacklog{}) {
		floor = queueCounterTarget
	}
	var behind int64
	if err := db.WithContext(ctx).Table("knowledge_compile_docs").
		Where("last_queue_position < " + floor).Count(&behind).Error; err != nil {
		return fmt.Errorf("read knowledge_compile_docs.last_queue_position: %w", err)
	}
	if behind > 0 {
		return errQueueCounterBehind
	}
	return nil
}

// migrateQueueCounter adds knowledge_compile_docs.last_queue_position, the
// highest backlog position allocated for the dataset (RC-649 U7a), and raises
// it to the dataset's largest backlog position wherever it is lower. The raise
// runs on every call, not only after the column was added: AutoMigrate adds the
// column first at 0 on a baseline run, and an interrupted earlier run leaves it
// behind. It never lowers a counter (a claim deletes backlog rows, so the
// counter is legitimately above the backlog) and lifts a negative one to 0.
// The queue tables migrate before the fork steps, so the backlog read here is
// the migrated one.
func migrateQueueCounter(ctx context.Context, db *gorm.DB) error {
	migrator := db.WithContext(ctx).Migrator()
	if !migrator.HasTable(&entity.KnowledgeCompileDataset{}) {
		return nil
	}
	if !migrator.HasColumn(&entity.KnowledgeCompileDataset{}, "last_queue_position") {
		if err := db.WithContext(ctx).Exec(
			"ALTER TABLE knowledge_compile_docs ADD COLUMN last_queue_position bigint NOT NULL DEFAULT 0",
		).Error; err != nil && !isDuplicateColumnErr(err) {
			return fmt.Errorf("failed to add knowledge_compile_docs.last_queue_position: %w", err)
		}
		common.Info("Added knowledge_compile_docs.last_queue_position")
	}
	target := "0"
	if migrator.HasTable(&entity.KnowledgeCompileBacklog{}) {
		target = queueCounterTarget
	}
	if err := db.WithContext(ctx).Exec(
		"UPDATE knowledge_compile_docs SET last_queue_position = " + target + " WHERE last_queue_position < " + target,
	).Error; err != nil {
		return fmt.Errorf("failed to raise knowledge_compile_docs.last_queue_position: %w", err)
	}
	return nil
}
