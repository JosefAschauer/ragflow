//
//  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
//  Licensed under the Apache License, Version 2.0 (the "License");
//  you may not use this file except in compliance with the License.
//  You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
//  Unless required by applicable law or agreed to in writing, software
//  distributed under the License is distributed on an "AS IS" BASIS,
//  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
//  See the License for the specific language governing permissions and
//  limitations under the License.
//

package dao

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"database/sql/driver"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/forksettings"
	"regexp"
	"slices"
	"sort"
	"strings"
	"time"
	"unicode/utf8"

	mysqldriver "github.com/go-sql-driver/mysql"
	"go.uber.org/zap"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// RunMigrations runs all manual database migrations
// These are migrations that cannot be handled by AutoMigrate alone
func RunMigrations(ctx context.Context, db *gorm.DB) error {
	// Check if tenant_llm table has composite primary key and migrate to ID primary key
	if err := migrateTenantLLMPrimaryKey(ctx, db); err != nil {
		return fmt.Errorf("failed to migrate tenant_llm primary key: %w", err)
	}

	// Rename columns (correct typos)
	if err := renameColumnIfExists(ctx, db, "task", "process_duation", "process_duration"); err != nil {
		return fmt.Errorf("failed to rename task.process_duation: %w", err)
	}
	if err := renameColumnIfExists(ctx, db, "document", "process_duation", "process_duration"); err != nil {
		return fmt.Errorf("failed to rename document.process_duation: %w", err)
	}

	// Add unique index on user.email
	if err := migrateAddUniqueEmail(ctx, db); err != nil {
		return fmt.Errorf("failed to add unique index on user.email: %w", err)
	}

	// Add unique index on ingestion_task.document_id
	if err := migrateIngestionTaskDocumentIDUnique(ctx, db); err != nil {
		return fmt.Errorf("failed to add unique index on ingestion_task.document_id: %w", err)
	}

	// Modify column types that AutoMigrate may not handle correctly
	if err := modifyColumnTypes(ctx, db); err != nil {
		return fmt.Errorf("failed to modify column types: %w", err)
	}

	if err := migrateNameColumnWidths(ctx, db); err != nil {
		return fmt.Errorf("failed to widen name columns: %w", err)
	}

	// Add case-insensitive unique constraint on knowledgebase (tenant_id, name)
	if err := migrateKnowledgebaseNameUnique(ctx, db); err != nil {
		return fmt.Errorf("failed to add unique index on knowledgebase (tenant_id, name): %w", err)
	}

	// Add unique constraint on user_canvas (user_id, canvas_category, title)
	if err := migrateUserCanvasTitleUnique(ctx, db); err != nil {
		return fmt.Errorf("failed to add unique index on user_canvas (user_id, canvas_category, title): %w", err)
	}

	if err := migrateGeneralChunkerParserConfigs(ctx, db); err != nil {
		return fmt.Errorf("failed to migrate general chunker parser configs: %w", err)
	}

	// Backfill the tenant model tables from the legacy tenant_llm table.
	if err := migrateModelData(ctx, db); err != nil {
		return fmt.Errorf("failed to migrate tenant model data: %w", err)
	}

	// Drop the unused tenant-level model group tables. Failover is configured
	// per conversation instead, so nothing reads or writes these any more.
	if err := dropModelGroupTables(ctx, db); err != nil {
		return fmt.Errorf("failed to drop tenant model group tables: %w", err)
	}

	common.Info("All manual migrations completed successfully")
	return nil
}

// dropModelGroupTables removes tenant_model_group and
// tenant_model_group_mapping.
//
// The tables were created by AutoMigrate for a tenant-scoped failover-group
// feature that was never shipped: no service read them, and the per-conversation
// failover path replaced the concept entirely. Their Go definitions are gone, so
// without this they would linger in every existing database with no way to remove
// them. AutoMigrate cannot express a drop, hence the explicit migration.
//
// Guarded by HasTable so a database that never had them is a no-op, and
// mapping-first because it references the group table.
func dropModelGroupTables(ctx context.Context, db *gorm.DB) error {
	migrator := db.WithContext(ctx).Migrator()
	for _, table := range []string{"tenant_model_group_mapping", "tenant_model_group"} {
		if !migrator.HasTable(table) {
			continue
		}
		if err := migrator.DropTable(table); err != nil {
			return fmt.Errorf("drop %s: %w", table, err)
		}
		common.Info("Dropped unused table", zap.String("table", table))
	}
	return nil
}

// migrateNameColumnWidths widens name columns whose values are copied from a
// wider source. It is idempotent: it reads the current width and only issues
// DDL when the column is narrower than the target.
//
// On MySQL, widening pipeline_title from varchar(32) to varchar(255) changes
// the VARCHAR length prefix for utf8mb4 and can rebuild the table. Run it
// through the standalone --migrate action during a maintenance window.
func migrateNameColumnWidths(ctx context.Context, db *gorm.DB) error {
	specs := []struct {
		model  any
		field  string
		table  string
		column string
		width  int64
	}{
		{&entity.PipelineOperationLog{}, "PipelineTitle", "pipeline_operation_log", "pipeline_title", common.PipelineTitleLimit},
		{&entity.Tenant{}, "Name", "tenant", "name", common.TenantNameLimit},
	}

	migrator := db.WithContext(ctx).Migrator()
	for _, spec := range specs {
		if !migrator.HasTable(spec.model) {
			continue
		}
		types, err := migrator.ColumnTypes(spec.model)
		if err != nil {
			return fmt.Errorf("read %s columns: %w", spec.table, err)
		}
		for _, ct := range types {
			if ct.Name() != spec.column {
				continue
			}
			length, ok := ct.Length()
			if !ok {
				// Dialects that cannot report a width are left to AutoMigrate.
				break
			}
			if length >= spec.width {
				break
			}
			if err := migrator.AlterColumn(spec.model, spec.field); err != nil {
				return fmt.Errorf("widen %s.%s to %d: %w", spec.table, spec.column, spec.width, err)
			}
			common.Info("Widened name column",
				zap.String("table", spec.table),
				zap.String("column", spec.column),
				zap.Int64("width", spec.width))
			break
		}
	}
	return nil
}

// migrateTenantLLMPrimaryKey migrates tenant_llm from its legacy composite
// primary key (tenant_id, llm_factory, llm_name) to a surrogate auto-increment
// "id" column.
//
// MySQL allows a single PRIMARY KEY per table, so the composite key has to be
// dropped before the new key column can be promoted. The legacy uniqueness
// guarantee is preserved by a unique index on the old key columns.
func migrateTenantLLMPrimaryKey(ctx context.Context, db *gorm.DB) error {
	if !db.WithContext(ctx).Migrator().HasTable("tenant_llm") {
		return nil
	}

	// Idempotency: an auto_increment "id" means the table is already migrated.
	idIsAutoIncrement, err := isAutoIncrementColumn(ctx, db, "tenant_llm", "id")
	if err != nil {
		return err
	}
	if idIsAutoIncrement {
		return nil
	}

	common.Info("Migrating tenant_llm to use ID primary key...")

	// MySQL commits DDL implicitly, so this transaction groups the statements
	// rather than making them atomic. Every step is therefore written to be
	// re-runnable after an interrupted attempt.
	return db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		// A leftover temp_id can only come from an interrupted run.
		if err := dropColumnIfExists(ctx, tx, "tenant_llm", "temp_id"); err != nil {
			return err
		}

		idExists, err := columnExists(ctx, tx, "tenant_llm", "id")
		if err != nil {
			return err
		}

		if idExists {
			alreadyKey, err := dropLegacyPrimaryKey(ctx, tx, "tenant_llm", "id")
			if err != nil {
				return err
			}
			// Re-declaring the primary key on a column that already holds it is
			// rejected as a second primary key definition.
			definition := "BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY"
			if alreadyKey {
				definition = "BIGINT NOT NULL AUTO_INCREMENT"
			}
			if err = tx.Exec("ALTER TABLE tenant_llm MODIFY COLUMN id " + definition).Error; err != nil {
				return fmt.Errorf("failed to make tenant_llm.id auto_increment: %w", err)
			}
		} else {
			if err = tx.Exec(`ALTER TABLE tenant_llm ADD COLUMN temp_id BIGINT NULL`).Error; err != nil {
				return fmt.Errorf("failed to add temp_id column: %w", err)
			}
			// Number the rows explicitly instead of relying on assignment order,
			// so the resulting primary key is stable across runs.
			if err = tx.Exec(`SET @ragflow_tenant_llm_row = 0`).Error; err != nil {
				return fmt.Errorf("failed to initialize the row counter: %w", err)
			}
			if err = tx.Exec(`UPDATE tenant_llm
				SET temp_id = (@ragflow_tenant_llm_row := @ragflow_tenant_llm_row + 1)
				ORDER BY tenant_id, llm_factory, llm_name`).Error; err != nil {
				return fmt.Errorf("failed to number tenant_llm rows: %w", err)
			}
			if _, err = dropLegacyPrimaryKey(ctx, tx, "tenant_llm", "temp_id"); err != nil {
				return err
			}
			if err = tx.Exec(`ALTER TABLE tenant_llm
				MODIFY COLUMN temp_id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY`).Error; err != nil {
				return fmt.Errorf("failed to make temp_id the primary key: %w", err)
			}
		}

		// Preserve the uniqueness contract of the legacy composite primary key.
		legacyKey := []string{"tenant_id", "llm_factory", "llm_name"}
		hasUnique, err := hasUniqueIndex(ctx, tx, "tenant_llm", legacyKey)
		if err != nil {
			return err
		}
		if !hasUnique {
			if err = addUniqueIndex(ctx, tx, "tenant_llm", "uk_tenant_llm", legacyKey); err != nil {
				return err
			}
		}

		if !idExists {
			if err = tx.Exec(`ALTER TABLE tenant_llm RENAME COLUMN temp_id TO id`).Error; err != nil {
				return fmt.Errorf("failed to rename temp_id to id: %w", err)
			}
		}

		common.Info("tenant_llm primary key migration completed")
		return nil
	})
}

// migrateAddUniqueEmail enforces uniqueness on user.email.
//
// Rows that already share an address are resolved before the index is created:
// the superuser - or the oldest account when the address has none - keeps it,
// and the remaining rows are renamed to "<email>_DUPLICATE_<id prefix>".
// Renaming is what makes the index creatable on installations that accumulated
// duplicates before the constraint existed.
func migrateAddUniqueEmail(ctx context.Context, db *gorm.DB) error {
	if !db.WithContext(ctx).Migrator().HasTable("user") {
		return nil
	}

	hasUnique, err := hasUniqueIndex(ctx, db, "user", []string{"email"})
	if err != nil {
		return err
	}
	if hasUnique {
		return nil
	}

	if err = renameDuplicateEmails(ctx, db); err != nil {
		return err
	}

	// Reaching this point means any existing index on the address is not unique,
	// and a same-named non-unique index would block the unique one.
	if err = dropIndexIfExists(ctx, db, "user", "idx_user_email"); err != nil {
		return err
	}

	common.Info("Adding unique index on user.email...")
	return addUniqueIndex(ctx, db, "user", "idx_user_email", []string{"email"})
}

func migrateIngestionTaskDocumentIDUnique(ctx context.Context, db *gorm.DB) error {
	if !db.WithContext(ctx).Migrator().HasTable("ingestion_task") {
		return nil
	}

	const indexName = "idx_ingestion_task_document_id"
	columns := []string{"document_id"}

	hasUnique, err := hasUniqueIndex(ctx, db, "ingestion_task", columns)
	if err != nil {
		return err
	}
	if hasUnique {
		return nil
	}

	if err = repairDuplicateIngestionTasks(ctx, db); err != nil {
		return err
	}

	// A non-unique index under the same name would block the unique one.
	if err = dropIndexIfExists(ctx, db, "ingestion_task", indexName); err != nil {
		return err
	}

	return addUniqueIndex(ctx, db, "ingestion_task", indexName, columns)
}

// repairDuplicateIngestionTasks keeps the task selected by GetByDocumentID and
// removes older terminal rows before the unique document index is created.
// Active duplicates and terminal rows whose bound pipeline log is still open
// require operator intervention because deleting them could orphan a worker or
// run ledger.
func repairDuplicateIngestionTasks(ctx context.Context, db *gorm.DB) error {
	return db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var documentIDs []string
		if err := tx.Model(&entity.IngestionTask{}).
			Select("document_id").
			Group("document_id").
			Having("COUNT(*) > 1").
			Order("document_id").
			Pluck("document_id", &documentIDs).Error; err != nil {
			return fmt.Errorf("find duplicate ingestion_task.document_id values: %w", err)
		}
		if len(documentIDs) == 0 {
			return nil
		}

		hasPipelineLogID := tx.Migrator().HasColumn(&entity.IngestionTask{}, "pipeline_log_id")
		columns := "id, document_id, status, create_time"
		if hasPipelineLogID {
			columns += ", pipeline_log_id"
		}

		var staleTasks []entity.IngestionTask
		for _, documentID := range documentIDs {
			var tasks []entity.IngestionTask
			if err := tx.Model(&entity.IngestionTask{}).
				Select(columns).
				Where("document_id = ?", documentID).
				Order("COALESCE(create_time, 0) DESC").
				Order("id DESC").
				Find(&tasks).Error; err != nil {
				return fmt.Errorf("load duplicate ingestion tasks for document %s: %w", documentID, err)
			}
			if len(tasks) < 2 {
				continue
			}
			for _, task := range tasks[1:] {
				if !common.IsTerminalTaskStatus(task.Status) {
					return fmt.Errorf(
						"cannot add unique index on ingestion_task.document_id: duplicate task %s for document %s is %s; stop ingestors and resolve the duplicate task before upgrading",
						task.ID, task.DocumentID, task.Status,
					)
				}
				if hasPipelineLogID && task.PipelineLogID != nil && *task.PipelineLogID != "" {
					if err := requireSettledDuplicateTaskRun(tx, task); err != nil {
						return err
					}
				}
				staleTasks = append(staleTasks, task)
			}
		}

		for _, task := range staleTasks {
			result := tx.Where("id = ? AND status = ?", task.ID, task.Status).
				Delete(&entity.IngestionTask{})
			if result.Error != nil {
				return fmt.Errorf("delete duplicate ingestion task %s: %w", task.ID, result.Error)
			}
			if result.RowsAffected != 1 {
				return fmt.Errorf(
					"cannot delete duplicate ingestion task %s for document %s: task changed during migration",
					task.ID, task.DocumentID,
				)
			}
		}
		common.Warn(
			"Removed duplicate terminal ingestion tasks before adding the unique document index",
			zap.Int("rows", len(staleTasks)),
		)
		return nil
	})
}

func requireSettledDuplicateTaskRun(tx *gorm.DB, task entity.IngestionTask) error {
	if !tx.Migrator().HasTable("pipeline_operation_log") {
		return fmt.Errorf(
			"cannot add unique index on ingestion_task.document_id: duplicate task %s for document %s references pipeline log %s, but pipeline_operation_log is missing",
			task.ID, task.DocumentID, *task.PipelineLogID,
		)
	}

	var operationStatus string
	err := tx.Table("pipeline_operation_log").
		Select("operation_status").
		Where("id = ? AND document_id = ?", *task.PipelineLogID, task.DocumentID).
		Take(&operationStatus).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return fmt.Errorf(
			"cannot add unique index on ingestion_task.document_id: duplicate task %s for document %s references missing pipeline log %s",
			task.ID, task.DocumentID, *task.PipelineLogID,
		)
	}
	if err != nil {
		return fmt.Errorf("load pipeline log %s for duplicate task %s: %w", *task.PipelineLogID, task.ID, err)
	}
	if isOpenPipelineOperationStatus(operationStatus) {
		return fmt.Errorf(
			"cannot add unique index on ingestion_task.document_id: duplicate task %s for document %s is bound to open pipeline log %s; settle the log before upgrading",
			task.ID, task.DocumentID, *task.PipelineLogID,
		)
	}
	if !isTerminalPipelineOperationStatus(operationStatus) {
		return fmt.Errorf(
			"cannot add unique index on ingestion_task.document_id: duplicate task %s for document %s is bound to pipeline log %s with unknown status %q",
			task.ID, task.DocumentID, *task.PipelineLogID, operationStatus,
		)
	}
	return nil
}

func isOpenPipelineOperationStatus(status string) bool {
	return slices.Contains(expandPipelineOperationStatuses(OpenPipelineOperationStatuses()), status)
}

func isTerminalPipelineOperationStatus(status string) bool {
	return slices.Contains(expandPipelineOperationStatuses([]string{
		string(entity.TaskStatusCancel),
		string(entity.TaskStatusDone),
		string(entity.TaskStatusFail),
	}), status)
}

// migrateIngestionTaskPipelineLogID adds ingestion_task.pipeline_log_id when
// the column is missing.
//
// It runs after AutoMigrate rather than being left to it. AutoMigrate reaches a
// new column only once every earlier column has converged, so any failure on
// the way (a duplicate key, a rejected ALTER) silently skips it, and every
// ingestion_task query selects all columns: a missing column then fails the
// whole API with Error 1054.
func migrateIngestionTaskPipelineLogID(ctx context.Context, db *gorm.DB) error {
	// Use the model, not the bare table name: HasColumn resolves the field
	// against the statement schema and dereferences it, which a plain string
	// does not provide (the SQLite migrator tolerates it, the MySQL one panics).
	migrator := db.WithContext(ctx).Migrator()
	if !migrator.HasTable(&entity.IngestionTask{}) {
		return nil
	}
	if migrator.HasColumn(&entity.IngestionTask{}, "pipeline_log_id") {
		return nil
	}
	if err := db.WithContext(ctx).Exec(
		"ALTER TABLE ingestion_task ADD COLUMN pipeline_log_id varchar(32) NULL",
	).Error; err != nil {
		if isDuplicateColumnErr(err) {
			return nil
		}
		return fmt.Errorf("failed to add ingestion_task.pipeline_log_id: %w", err)
	}
	common.Info("Added ingestion_task.pipeline_log_id")
	return nil
}

// migrateIngestionLogRunIdentity adds the run identity and pipeline version
// columns. It is explicit because runtime AutoMigrate cannot be trusted to
// converge an existing schema safely.
func migrateIngestionLogRunIdentity(ctx context.Context, db *gorm.DB) error {
	migrator := db.WithContext(ctx).Migrator()
	if migrator.HasTable(&entity.PipelineOperationLog{}) {
		if !migrator.HasColumn(&entity.PipelineOperationLog{}, "run_count") {
			if err := db.WithContext(ctx).Exec(
				"ALTER TABLE pipeline_operation_log ADD COLUMN run_count int NULL",
			).Error; err != nil && !isDuplicateColumnErr(err) {
				return fmt.Errorf("add pipeline_operation_log.run_count: %w", err)
			}
		}
		if err := createIngestionLogIndexIfMissing(migrator, &entity.PipelineOperationLog{}, "idx_pipeline_operation_log_document_run", "add pipeline_operation_log document/run index"); err != nil {
			return err
		}
		if !migrator.HasColumn(&entity.PipelineOperationLog{}, "pipeline_version_id") {
			if err := db.WithContext(ctx).Exec(
				"ALTER TABLE pipeline_operation_log ADD COLUMN pipeline_version_id varchar(32) NULL",
			).Error; err != nil && !isDuplicateColumnErr(err) {
				return fmt.Errorf("add pipeline_operation_log.pipeline_version_id: %w", err)
			}
		}
	}

	if migrator.HasTable(&entity.IngestionTaskLog{}) {
		if !migrator.HasColumn(&entity.IngestionTaskLog{}, "pipeline_log_id") {
			if err := db.WithContext(ctx).Exec(
				"ALTER TABLE ingestion_task_log ADD COLUMN pipeline_log_id varchar(32) NULL",
			).Error; err != nil && !isDuplicateColumnErr(err) {
				return fmt.Errorf("add ingestion_task_log.pipeline_log_id: %w", err)
			}
		}
		if !migrator.HasColumn(&entity.IngestionTaskLog{}, "event_type") {
			if err := db.WithContext(ctx).Exec(
				"ALTER TABLE ingestion_task_log ADD COLUMN event_type tinyint NOT NULL DEFAULT 4",
			).Error; err != nil && !isDuplicateColumnErr(err) {
				return fmt.Errorf("add ingestion_task_log.event_type: %w", err)
			}
		}
		if err := createIngestionLogIndexIfMissing(migrator, &entity.IngestionTaskLog{}, "idx_ingestion_task_log_pipeline_id", "add ingestion_task_log pipeline index"); err != nil {
			return err
		}
	}
	return nil
}

type ingestionLogSchemaMigrator interface {
	HasIndex(any, string) bool
	CreateIndex(any, string) error
}

func createIngestionLogIndexIfMissing(migrator ingestionLogSchemaMigrator, model any, name, operation string) error {
	if migrator.HasIndex(model, name) {
		return nil
	}
	if err := migrator.CreateIndex(model, name); err != nil && !migrator.HasIndex(model, name) {
		return fmt.Errorf("%s: %w", operation, err)
	}
	return nil
}

// migrateKnowledgebaseNameUnique adds a case-insensitive unique constraint on
// (tenant_id, name) for valid knowledge bases. A VIRTUAL generated column
// (name_ci) computes LOWER(name) only for status='1' rows and is NULL otherwise,
// so soft-deleted rows never block name reuse. The unique index backstops the
// check-then-write path in CreateDataset/UpdateDataset against concurrent
// duplicate inserts, and the resulting duplicate-key error is mapped back to the
// "already exists" domain error at the service layer.
func migrateKnowledgebaseNameUnique(ctx context.Context, db *gorm.DB) error {
	if !db.WithContext(ctx).Migrator().HasTable("knowledgebase") {
		return nil
	}

	// Add the generated column if it does not exist yet.
	var colExists int64
	if err := db.WithContext(ctx).Raw(`SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
		WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'knowledgebase' AND COLUMN_NAME = 'name_ci'`).Scan(&colExists).Error; err != nil {
		return err
	}
	if colExists == 0 {
		common.Info("Adding generated column name_ci to knowledgebase...")
		if err := db.WithContext(ctx).Exec(`ALTER TABLE knowledgebase
			ADD COLUMN name_ci VARCHAR(128) GENERATED ALWAYS AS (
				CASE WHEN status = '1' THEN LOWER(name) ELSE NULL END
			) VIRTUAL`).Error; err != nil {
			if isDuplicateColumnErr(err) {
				common.Info("Column name_ci already exists, skipping", zap.Error(err))
			} else {
				return fmt.Errorf("failed to add generated column name_ci: %w", err)
			}
		}
	}

	const indexName = "idx_kb_tenant_name_ci"

	// Check whether the unique index already exists.
	var idxExists int64
	if err := db.WithContext(ctx).Raw(`SELECT COUNT(*) FROM INFORMATION_SCHEMA.STATISTICS
		WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'knowledgebase' AND INDEX_NAME = ?`, indexName).Scan(&idxExists).Error; err != nil {
		return err
	}
	if idxExists > 0 {
		return nil
	}

	// Check for duplicate valid names before adding the index.
	var duplicateCount int64
	if err := db.WithContext(ctx).Raw(`
		SELECT COUNT(*) FROM (
			SELECT tenant_id, name_ci FROM knowledgebase
			WHERE name_ci IS NOT NULL
			GROUP BY tenant_id, name_ci HAVING COUNT(*) > 1
		) AS duplicates
	`).Scan(&duplicateCount).Error; err != nil {
		return err
	}
	if duplicateCount > 0 {
		return fmt.Errorf("found %d duplicate (tenant_id, name) pairs among valid knowledge bases; resolve these before the unique index can be created", duplicateCount)
	}

	common.Info("Adding unique index on knowledgebase (tenant_id, name_ci)...")
	if err := db.WithContext(ctx).Exec("ALTER TABLE knowledgebase ADD UNIQUE INDEX " + indexName + " (tenant_id, name_ci)").Error; err != nil {
		errStr := err.Error()
		if strings.Contains(errStr, "Error 1061") && strings.Contains(errStr, "Duplicate key name") {
			common.Info("Index already exists, skipping", zap.String("error", errStr))
			return nil
		}
		return fmt.Errorf("failed to add unique index on knowledgebase (tenant_id, name_ci): %w", err)
	}

	return nil
}

func migrateUserCanvasTitleUnique(ctx context.Context, db *gorm.DB) error {
	if !db.WithContext(ctx).Migrator().HasTable("user_canvas") {
		return nil
	}

	const indexName = "idx_user_canvas_user_category_title"

	var idxExists int64
	if err := db.WithContext(ctx).Raw(`SELECT COUNT(*) FROM INFORMATION_SCHEMA.STATISTICS
		WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'user_canvas' AND INDEX_NAME = ?`, indexName).Scan(&idxExists).Error; err != nil {
		return err
	}
	if idxExists > 0 {
		return nil
	}

	var duplicateCount int64
	if err := db.WithContext(ctx).Raw(`
		SELECT COUNT(*) FROM (
			SELECT user_id, canvas_category, title FROM user_canvas
			WHERE title IS NOT NULL
			GROUP BY user_id, canvas_category, title HAVING COUNT(*) > 1
		) AS duplicates
	`).Scan(&duplicateCount).Error; err != nil {
		return err
	}
	if duplicateCount > 0 {
		return fmt.Errorf("found %d duplicate (user_id, canvas_category, title) groups in user_canvas; resolve these before the unique index can be created", duplicateCount)
	}

	common.Info("Adding unique index on user_canvas (user_id, canvas_category, title)...")
	if err := db.WithContext(ctx).Exec("ALTER TABLE user_canvas ADD UNIQUE INDEX " + indexName + " (user_id, canvas_category, title)").Error; err != nil {
		errStr := err.Error()
		if strings.Contains(errStr, "Error 1061") && strings.Contains(errStr, "Duplicate key name") {
			common.Info("Index already exists, skipping", zap.String("error", errStr))
			return nil
		}
		return fmt.Errorf("failed to add unique index on user_canvas (user_id, canvas_category, title): %w", err)
	}

	return nil
}

// knowledgebaseParserConfigTargetVersion is the database version a completed
// ingestion/parser config migration brings the database to. It is stored in
// the shared system_settings migration marker and precedes the tenant-model
// max_tokens backfill.
const knowledgebaseParserConfigTargetVersion = "v1.0.0-rc2.dev1"

// removedParserConfigKeys are the top level knowledgebase parser config keys the
// cleanup deletes. raptor and graphrag moved out of the dataset
// parser config, so the stored sections are dead data.
var removedParserConfigKeys = []string{"raptor", "graphrag"}

// migrateKnowledgebaseParserConfig deletes the retired raptor and graphrag
// sections from knowledgebase.parser_config, leaving every other key of the
// stored JSON untouched.
//
// It runs after AutoMigrate: the shared version marker is monotonic, and this
// step's version sorts above the conversation split's, so running it any
// earlier would mark that split as done on a database that has not run it yet.
func migrateKnowledgebaseParserConfig(ctx context.Context, db *gorm.DB) error {
	currentVersion, err := GetDatabaseMigrationVersion(ctx, db)
	if err != nil {
		return fmt.Errorf("read database migration version: %w", err)
	}
	if shouldSkipMigration(currentVersion, knowledgebaseParserConfigTargetVersion) {
		common.Info("Knowledgebase parser configs already cleaned, skipping",
			zap.String("current_version", currentVersion),
			zap.String("target_version", knowledgebaseParserConfigTargetVersion))
		return nil
	}
	if !db.WithContext(ctx).Migrator().HasTable("knowledgebase") {
		return nil
	}

	common.Info("Running knowledgebase parser config migration",
		zap.String("current_version", currentVersion),
		zap.String("target_version", knowledgebaseParserConfigTargetVersion))
	migrated, err := removeParserConfigKeys(ctx, db)
	if err != nil {
		return err
	}
	if err := setDatabaseMigrationVersion(ctx, db, knowledgebaseParserConfigTargetVersion); err != nil {
		return fmt.Errorf("mark database migration version %s: %w", knowledgebaseParserConfigTargetVersion, err)
	}
	common.Info("Knowledgebase parser config migration completed",
		zap.Int("knowledgebases", migrated),
		zap.String("version", knowledgebaseParserConfigTargetVersion))
	return nil
}

// knowledgebaseParserConfigRow reads one knowledgebase row's parser config as
// raw text, so a malformed payload is skipped instead of failing the stage.
type knowledgebaseParserConfigRow struct {
	ID           string  `gorm:"column:id"`
	ParserConfig *string `gorm:"column:parser_config"`
}

func removeParserConfigKeys(ctx context.Context, db *gorm.DB) (int, error) {
	var migrated int
	var rows []knowledgebaseParserConfigRow
	result := db.WithContext(ctx).Model(&entity.Knowledgebase{}).
		Select("id", "parser_config").Order("id").
		FindInBatches(&rows, parserConfigMigrationBatchSize, func(batchDB *gorm.DB, _ int) error {
			return batchDB.Transaction(func(tx *gorm.DB) error {
				for _, row := range rows {
					config, ok := parseParserConfig(row.ParserConfig)
					if !ok || !dropRemovedParserConfigKeys(config) {
						continue
					}
					if err := tx.Model(&entity.Knowledgebase{}).Where("id = ?", row.ID).
						Update("parser_config", entity.JSONMap(config)).Error; err != nil {
						return fmt.Errorf("update knowledgebase parser config %q: %w", row.ID, err)
					}
					migrated++
				}
				return nil
			})
		})
	if result.Error != nil {
		return migrated, fmt.Errorf("read knowledgebase parser configs: %w", result.Error)
	}
	return migrated, nil
}

// parseParserConfig decodes one stored parser config. It reports false for a
// missing, empty or non-object payload, which no cleanup can apply to.
func parseParserConfig(raw *string) (map[string]interface{}, bool) {
	if raw == nil {
		return nil, false
	}
	trimmed := strings.TrimSpace(*raw)
	if trimmed == "" {
		return nil, false
	}
	config := make(map[string]interface{})
	if err := json.Unmarshal([]byte(trimmed), &config); err != nil {
		return nil, false
	}
	return config, true
}

// dropRemovedParserConfigKeys deletes the retired sections and reports whether
// the config changed, so only rows that actually carry them are rewritten.
func dropRemovedParserConfigKeys(config map[string]interface{}) bool {
	removed := false
	for _, key := range removedParserConfigKeys {
		if _, ok := config[key]; ok {
			delete(config, key)
			removed = true
		}
	}
	return removed
}

// modifyColumnTypes aligns columns whose stored type must match the Python
// models in api/db/db_models.py. The target types are also declared on the Go
// entities, so AutoMigrate converges on the same definition and the two paths
// cannot fight over the column.
func modifyColumnTypes(ctx context.Context, db *gorm.DB) error {
	// The specs carry MySQL type names (int, longtext, datetime) compared
	// against COLUMN_TYPE to keep the shared schema aligned with the Python
	// models. On Vastbase the columns are created by AutoMigrate's postgres
	// mapping, whose reported type names (integer, bigint, timestamp) never
	// compare equal to the specs, so every startup would re-issue the MODIFY
	// and AutoMigrate would flip the column back — an ALTER loop measured on
	// a live instance (spec int NOT NULL vs stored bigint YES). The columns
	// are already correct there; there is nothing to align.
	if isVastbaseMetaDB(db) {
		return nil
	}

	specs := []columnSpec{
		// dialog.top_k mirrors Python's IntegerField(default=1024).
		{
			table: "dialog", column: "top_k",
			columnType: "int", nullable: false,
			definition: "int NOT NULL DEFAULT 1024",
		},
		// tenant_llm.api_key mirrors Python's TextField(null=True).
		{
			table: "tenant_llm", column: "api_key",
			columnType: "text", nullable: true,
			definition: "text",
		},
		// api_token.dialog_id mirrors Python's CharField(max_length=32, null=True).
		{
			table: "api_token", column: "dialog_id",
			columnType: "varchar(32)", nullable: true,
			definition: "varchar(32)",
		},
		// canvas_template.title/description mirror Python's JSONField, which is a
		// nullable LONGTEXT.
		{
			table: "canvas_template", column: "title",
			columnType: "longtext", nullable: true,
			definition: "longtext NULL",
		},
		{
			table: "canvas_template", column: "description",
			columnType: "longtext", nullable: true,
			definition: "longtext NULL",
		},
		// system_settings.value mirrors Python's EmptyStringTextField(null=False).
		{
			table: "system_settings", column: "value",
			columnType: "text", nullable: false,
			definition: "text NOT NULL",
		},
		// knowledgebase task timestamps mirror Python's DateTimeField.
		{
			table: "knowledgebase", column: "raptor_task_finish_at",
			columnType: "datetime", nullable: true,
			definition: "datetime",
		},
		{
			table: "knowledgebase", column: "mindmap_task_finish_at",
			columnType: "datetime", nullable: true,
			definition: "datetime",
		},
	}
	specs = append(specs, tenantModelIDColumnSpecs()...)

	for _, spec := range specs {
		if err := applyColumnSpec(ctx, db, spec); err != nil {
			return err
		}
	}
	return nil
}

// tenantModelIDColumnSpecs projects tenantModelIDFields into column specs for
// the tenant model id columns. These columns were once declared *int64, so a
// database built by one of those releases holds them as bigint and the daily
// cast back to varchar(32) is what lets AutoMigrate succeed at all. Sharing
// tenantModelIDFields keeps this list and the backfill reading one inventory.
func tenantModelIDColumnSpecs() []columnSpec {
	tables := tenantModelIDFieldTables()

	total := 0
	for _, table := range tables {
		total += len(tenantModelIDFields[table])
	}

	specs := make([]columnSpec, 0, total)
	for _, table := range tables {
		for _, field := range tenantModelIDFields[table] {
			specs = append(specs, columnSpec{
				table:      table,
				column:     field.tenantIDColumn,
				columnType: "varchar(32)", nullable: true,
				definition: "varchar(32)",
				keepLength: 32,
			})
		}
	}
	return specs
}

// tenantModelIDFieldTables lists the tables carrying tenant model id columns in
// a stable order, so both the spec builder and anything reporting on them agree.
func tenantModelIDFieldTables() []string {
	tables := make([]string, 0, len(tenantModelIDFields))
	for table := range tenantModelIDFields {
		tables = append(tables, table)
	}
	sort.Strings(tables)
	return tables
}

// renameColumnIfExists renames a column if it exists and the new column doesn't exist
func renameColumnIfExists(ctx context.Context, db *gorm.DB, tableName, oldName, newName string) error {
	if !db.WithContext(ctx).Migrator().HasTable(tableName) {
		return nil
	}

	oldExists, err := columnExists(ctx, db, tableName, oldName)
	if err != nil {
		return err
	}
	if !oldExists {
		return nil
	}

	newExists, err := columnExists(ctx, db, tableName, newName)
	if err != nil {
		return err
	}
	if newExists {
		// Both exist, drop the old one
		common.Warn("Both old and new columns exist, dropping old one",
			zap.String("table", tableName),
			zap.String("oldColumn", oldName),
			zap.String("newColumn", newName))
		return db.WithContext(ctx).Migrator().DropColumn(tableName, oldName)
	}

	common.Info("Renaming column",
		zap.String("table", tableName),
		zap.String("oldColumn", oldName),
		zap.String("newColumn", newName))
	return db.WithContext(ctx).Migrator().RenameColumn(tableName, oldName, newName)
}

// addColumnIfNotExists adds a column if it doesn't exist
func addColumnIfNotExists(ctx context.Context, db *gorm.DB, tableName, columnName, columnDef string) error {
	if !db.WithContext(ctx).Migrator().HasTable(tableName) {
		return nil
	}

	exists, err := columnExists(ctx, db, tableName, columnName)
	if err != nil {
		return err
	}
	if exists {
		return nil
	}

	common.Info("Adding column",
		zap.String("table", tableName),
		zap.String("column", columnName))
	sql := fmt.Sprintf("ALTER TABLE %s ADD COLUMN %s %s", tableName, columnName, columnDef)
	if err := db.WithContext(ctx).Exec(sql).Error; err != nil && !isDuplicateColumnErr(err) {
		return err
	}
	return nil
}

// isDuplicateColumnErr reports that the column is already there: MySQL's 1060
// (ER_DUP_FIELDNAME) on the MySQL wire, or the duplicate-object SQLSTATEs on the
// Vastbase connection (a concurrent process added the column between the
// existence check and the ALTER). It is the one classifier; a text match is
// deliberately absent, unrelated failures phrase themselves that way too.
func isDuplicateColumnErr(err error) bool {
	var mysqlErr *mysqldriver.MySQLError
	if errors.As(err, &mysqlErr) {
		return mysqlErr.Number == 1060
	}
	return isPostgresDuplicateObjectErr(err)
}

// columnExists reports whether the current database already has the column.
// TABLE_SCHEMA is pinned to DATABASE() so that a MySQL server hosting more than
// one RAGFlow database never matches another schema's tables.
//
// It replaces gorm's Migrator.HasColumn, which panics when the table is passed
// as a string: HasColumn only fills Statement.Table for strings and then
// dereferences the unparsed Statement.Schema.
func columnExists(ctx context.Context, db *gorm.DB, table, column string) (bool, error) {
	var count int64
	if err := db.WithContext(ctx).Raw(`
		SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
		WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = ? AND COLUMN_NAME = ?
	`, table, column).Scan(&count).Error; err != nil {
		return false, err
	}
	return count > 0, nil
}

// columnDefinition returns the stored COLUMN_TYPE and whether the column accepts
// NULL. ok is false when the column does not exist.
func columnDefinition(ctx context.Context, db *gorm.DB, table, column string) (columnType string, nullable, ok bool, err error) {
	var row struct {
		ColumnType string
		IsNullable string
	}
	if err = db.WithContext(ctx).Raw(`
		SELECT COLUMN_TYPE AS column_type, IS_NULLABLE AS is_nullable
		FROM INFORMATION_SCHEMA.COLUMNS
		WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = ? AND COLUMN_NAME = ?
	`, table, column).Scan(&row).Error; err != nil {
		return "", false, false, err
	}
	return row.ColumnType, strings.EqualFold(row.IsNullable, "YES"), row.ColumnType != "", nil
}

// isAutoIncrementColumn reports whether the column is declared AUTO_INCREMENT.
func isAutoIncrementColumn(ctx context.Context, db *gorm.DB, table, column string) (bool, error) {
	var count int64
	if err := db.WithContext(ctx).Raw(`
		SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
		WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = ? AND COLUMN_NAME = ?
		  AND EXTRA LIKE '%auto_increment%'
	`, table, column).Scan(&count).Error; err != nil {
		return false, err
	}
	return count > 0, nil
}

// primaryKeyColumns lists the current PRIMARY KEY columns in key order.
func primaryKeyColumns(ctx context.Context, db *gorm.DB, table string) ([]string, error) {
	var columns []string
	if err := db.WithContext(ctx).Raw(`
		SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.KEY_COLUMN_USAGE
		WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = ? AND CONSTRAINT_NAME = 'PRIMARY'
		ORDER BY ORDINAL_POSITION
	`, table).Scan(&columns).Error; err != nil {
		return nil, err
	}
	return columns, nil
}

// dropLegacyPrimaryKey removes the table's PRIMARY KEY unless it is already the
// single-column key being migrated to. MySQL rejects a second PRIMARY KEY
// definition, so the legacy key must be dropped first. It reports whether
// keepColumn is the primary key once it returns.
func dropLegacyPrimaryKey(ctx context.Context, db *gorm.DB, table, keepColumn string) (bool, error) {
	columns, err := primaryKeyColumns(ctx, db, table)
	if err != nil {
		return false, err
	}
	if len(columns) == 1 && columns[0] == keepColumn {
		return true, nil
	}
	if len(columns) == 0 {
		return false, nil
	}
	common.Info("Dropping legacy primary key", zap.String("table", table), zap.Strings("columns", columns))
	if err = db.WithContext(ctx).Exec("ALTER TABLE " + table + " DROP PRIMARY KEY").Error; err != nil {
		return false, fmt.Errorf("failed to drop the legacy primary key on %s: %w", table, err)
	}
	return false, nil
}

// hasUniqueIndex reports whether a unique index spans exactly the given columns.
// Matching on the column set rather than on the index name keeps the migrations
// idempotent when an equivalent index already exists under another name.
func hasUniqueIndex(ctx context.Context, db *gorm.DB, table string, columns []string) (bool, error) {
	// The column names come from this file's call sites, never from input.
	quoted := "'" + strings.Join(columns, "', '") + "'"
	var count int64
	// An index only qualifies when its whole column set is the requested one: a
	// broader unique index such as (email, tenant_id) does not make email unique
	// on its own. Prefix indexes are excluded because they only constrain a
	// leading substring.
	if err := db.WithContext(ctx).Raw(fmt.Sprintf(`
		SELECT COUNT(*) FROM (
			SELECT INDEX_NAME FROM INFORMATION_SCHEMA.STATISTICS
			WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = ?
			  AND NON_UNIQUE = 0 AND INDEX_NAME <> 'PRIMARY'
			  AND SUB_PART IS NULL
			GROUP BY INDEX_NAME
			HAVING COUNT(*) = %d
			   AND COUNT(CASE WHEN COLUMN_NAME IN (%s) THEN 1 END) = %d
		) AS equivalent
	`, len(columns), quoted, len(columns)), table).Scan(&count).Error; err != nil {
		return false, err
	}
	return count > 0, nil
}

// addUniqueIndex creates a unique index over the given columns.
func addUniqueIndex(ctx context.Context, db *gorm.DB, table, indexName string, columns []string) error {
	sql := fmt.Sprintf("ALTER TABLE %s ADD UNIQUE INDEX %s (%s)", table, indexName, strings.Join(columns, ", "))
	if err := db.WithContext(ctx).Exec(sql).Error; err != nil {
		if isDuplicateIndexErr(err) {
			common.Info("Index already exists, skipping", zap.String("index", indexName))
			return nil
		}
		return fmt.Errorf("failed to add unique index %s on %s: %w", indexName, table, err)
	}
	return nil
}

// dropIndexIfExists removes a named index when it is present.
func dropIndexIfExists(ctx context.Context, db *gorm.DB, table, indexName string) error {
	var count int64
	if err := db.WithContext(ctx).Raw(`
		SELECT COUNT(*) FROM INFORMATION_SCHEMA.STATISTICS
		WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = ? AND INDEX_NAME = ?
	`, table, indexName).Scan(&count).Error; err != nil {
		return err
	}
	if count == 0 {
		return nil
	}
	if err := db.WithContext(ctx).Exec(fmt.Sprintf("ALTER TABLE %s DROP INDEX %s", table, indexName)).Error; err != nil {
		return fmt.Errorf("failed to drop index %s on %s: %w", indexName, table, err)
	}
	return nil
}

// dropColumnIfExists removes a column when it is present.
func dropColumnIfExists(ctx context.Context, db *gorm.DB, table, column string) error {
	exists, err := columnExists(ctx, db, table, column)
	if err != nil {
		return err
	}
	if !exists {
		return nil
	}
	common.Info("Dropping column", zap.String("table", table), zap.String("column", column))
	if err = db.WithContext(ctx).Exec(fmt.Sprintf("ALTER TABLE %s DROP COLUMN %s", table, column)).Error; err != nil {
		return fmt.Errorf("failed to drop column %s on %s: %w", column, table, err)
	}
	return nil
}

// isDuplicateIndexErr reports whether the error is MySQL error 1061 (duplicate
// key name), which means the index already exists.
func isDuplicateIndexErr(err error) bool {
	return strings.Contains(err.Error(), "Error 1061") || strings.Contains(err.Error(), "Duplicate key name")
}

// renameDuplicateEmails renames every user row that shares an address with
// another row, leaving the address on the superuser - or on the oldest row when
// the address has no superuser. The unique index is only creatable once no
// duplicates remain.
func renameDuplicateEmails(ctx context.Context, db *gorm.DB) error {
	var duplicates []string
	if err := db.WithContext(ctx).Raw(`
		SELECT email FROM user GROUP BY email HAVING COUNT(*) > 1
	`).Scan(&duplicates).Error; err != nil {
		return err
	}
	if len(duplicates) == 0 {
		return nil
	}

	common.Warn("Renaming duplicate user emails before adding the unique index", zap.Int("addresses", len(duplicates)))
	for _, email := range duplicates {
		var ids []string
		if err := db.WithContext(ctx).Raw(`
			SELECT id FROM user WHERE email = ?
			ORDER BY is_superuser DESC, create_time ASC
		`, email).Scan(&ids).Error; err != nil {
			return err
		}
		if len(ids) < 2 {
			continue
		}
		for _, id := range ids[1:] {
			if err := db.WithContext(ctx).Exec(
				`UPDATE user SET email = ? WHERE id = ?`,
				duplicateEmailAddress(email, id), id,
			).Error; err != nil {
				return fmt.Errorf("failed to rename duplicate email %q: %w", email, err)
			}
		}
	}
	return nil
}

// duplicateEmailAddress builds the placeholder address for a shadowed duplicate
// row, clamped to the column width so the rename cannot fail on length.
func duplicateEmailAddress(email, id string) string {
	const (
		maxEmailLength = 255
		duplicateTag   = "_DUPLICATE_"
		idPrefixLength = 8
	)
	if len(id) > idPrefixLength {
		id = id[:idPrefixLength]
	}
	suffix := duplicateTag + id
	runes := []rune(email)
	if keep := maxEmailLength - len(suffix); len(runes) > keep {
		runes = runes[:keep]
	}
	return string(runes) + suffix
}

// integerDisplayWidth matches the deprecated integer display width emitted by
// MySQL 5.7 ("int(11)"), which MySQL 8 accepts but no longer reports.
var integerDisplayWidth = regexp.MustCompile(`^(tinyint|smallint|mediumint|int|bigint)\(\d+\)$`)

// normalizeColumnType strips integer display widths so a stored type compares
// equal to its canonical name.
func normalizeColumnType(columnType string) string {
	lowered := strings.ToLower(strings.TrimSpace(columnType))
	if match := integerDisplayWidth.FindStringSubmatch(lowered); match != nil {
		return match[1]
	}
	return lowered
}

// columnSpec is the definition a column is expected to have.
type columnSpec struct {
	table      string
	column     string
	columnType string // compared against INFORMATION_SCHEMA.COLUMNS.COLUMN_TYPE
	nullable   bool
	definition string // used verbatim when an ALTER is required
	keepLength int    // when non-zero, values wider or narrower than this are orphaned by the type change and reset to NULL
}

// applyColumnSpec aligns a column with its expected definition, issuing DDL only
// when the stored definition differs so that a steady-state startup runs no
// ALTER at all.
func applyColumnSpec(ctx context.Context, db *gorm.DB, spec columnSpec) error {
	if !db.WithContext(ctx).Migrator().HasTable(spec.table) {
		return nil
	}

	currentType, nullable, exists, err := columnDefinition(ctx, db, spec.table, spec.column)
	if err != nil {
		return err
	}
	if !exists {
		return nil
	}
	if normalizeColumnType(currentType) == normalizeColumnType(spec.columnType) && nullable == spec.nullable {
		return nil
	}

	common.Info("Modifying column type",
		zap.String("table", spec.table),
		zap.String("column", spec.column),
		zap.String("from", currentType),
		zap.String("to", spec.columnType))
	if err = db.WithContext(ctx).Exec(
		fmt.Sprintf("ALTER TABLE %s MODIFY COLUMN %s %s", spec.table, spec.column, spec.definition),
	).Error; err != nil {
		common.Warn("Failed to modify column",
			zap.String("table", spec.table),
			zap.String("column", spec.column),
			zap.Error(err))
		return nil
	}
	discardOrphanedColumnValues(ctx, db, spec)
	return nil
}

// The system_settings row that records the fork settings backfill as done.
// It is the lab's own row; the shared mysql_migration.database.version marker
// belongs to the upstream (and Python) model migration and is not touched.
const (
	forkSettingsBackfillMarker  = "fork_settings.backfill"
	forkSettingsBackfillVersion = "gate-f-d"
)

// forkSettingsBackfilled reports whether the fork settings backfill has run on
// the database (its system_settings row holds forkSettingsBackfillVersion).
func forkSettingsBackfilled(ctx context.Context, db *gorm.DB) (bool, error) {
	if !db.WithContext(ctx).Migrator().HasTable(&entity.SystemSettings{}) {
		return false, nil
	}
	var values []string
	if err := db.WithContext(ctx).Model(&entity.SystemSettings{}).Where("name = ?", forkSettingsBackfillMarker).
		Limit(1).Pluck("value", &values).Error; err != nil {
		return false, err
	}
	return len(values) > 0 && values[0] == forkSettingsBackfillVersion, nil
}

func markForkSettingsBackfilled(ctx context.Context, db *gorm.DB) error {
	if err := ensureMigrationVersionTable(ctx, db); err != nil {
		return err
	}
	nowMs := time.Now().UnixMilli()
	now := time.Now()
	setting := entity.SystemSettings{
		Name: forkSettingsBackfillMarker, Source: "migration", DataType: "string", Value: forkSettingsBackfillVersion,
		BaseModel: entity.BaseModel{CreateTime: &nowMs, CreateDate: &now, UpdateTime: &nowMs, UpdateDate: &now},
	}
	return db.WithContext(ctx).Clauses(clause.OnConflict{
		Columns:   []clause.Column{{Name: "name"}},
		DoUpdates: clause.AssignmentColumns([]string{"value", "update_time", "update_date"}),
	}).Create(&setting).Error
}

// errForkSettingsNotBackfilled refuses a server start over a database the
// backfill has not run on (rebase invariant L18).
var errForkSettingsNotBackfilled = errors.New("the fork settings backfill has not run on this database: " +
	"run `ragflow_server --migrate` of this build first; docker/entrypoint.sh, launch_backend_service.sh, " +
	"build.sh --run and scripts/restart_ingestor.sh run it before the server modes they start, " +
	"a server started any other way needs it once")

// errMigrateLockTimeout is the answer of a --migrate that waited
// migrateLockTimeout for another migrator of the same database.
var errMigrateLockTimeout = errors.New("timed out waiting for the migrate lock: another `ragflow_server --migrate` " +
	"is running on this database")

// errMigrateLockLost stops a migrate whose lock session stopped holding the
// migrate lock (killed or reset connection).
var errMigrateLockLost = errors.New("the migrate lock was lost during the migrate")

// migrateLockCheckInterval is how often the lock session confirms it holds the
// lock while the migrate runs (far below MySQL's idle timeouts).
var migrateLockCheckInterval = 2 * time.Second

// errMigratePoolTooSmall refuses a --migrate whose pool allows one open
// connection: the lock session would hold it while the migrate waits for another.
var errMigratePoolTooSmall = errors.New("the migrate lock needs a database pool of at least two connections " +
	"(mysql.max_connections)")

// migrateLockTimeout bounds the wait for another migrator. It is far above a
// migrate of the lab's data (seconds), so a timeout means a stuck migrator.
const migrateLockTimeout = 30 * time.Minute

// migrateLockName is the server-wide lock name of a database's migrate:
// "ragflow_migrate:<database>", or, when that exceeds MySQL's 64-character
// limit, the database's SHA-256 in hex (cut to fit), so two long names that
// share a prefix never share a lock and no character is split.
func migrateLockName(database string) string {
	const prefix = "ragflow_migrate:"
	if name := prefix + database; utf8.RuneCountInString(name) <= 64 {
		return name
	}
	sum := sha256.Sum256([]byte(database))
	return prefix + hex.EncodeToString(sum[:])[:64-len(prefix)]
}

// withMigrateLock runs fn with the database's migrate lock held, so two
// --migrate processes started together (two containers, a launcher and
// restart_ingestor.sh) run one after the other: the second one's checks
// (the tenant_llm columns, the backfill marker, ...) then read what the first
// one wrote, and it skips the backfill instead of completing a config a
// server stored in between. The lock is a MySQL named lock,
// GET_LOCK("ragflow_migrate:<database>", timeout), taken and released on one
// pinned connection; a migrator that dies drops it with its connection. fn
// runs on db's pool while that session holds the lock: GORM steps that open a
// connection of their own (the MySQL migrator's DropTable runs in
// db.Connection) cannot run inside a pinned connection. Named locks are server-wide, hence the
// database in the name (migrateLockName). Other dialects (the SQLite unit
// tests, one process) run fn on db without a lock.
func withMigrateLock(ctx context.Context, db *gorm.DB, timeout time.Duration, fn func(*gorm.DB) error) error {
	if db.Dialector.Name() != "mysql" {
		return fn(db)
	}
	// The lock session holds one connection while fn uses the pool.
	if pool, err := db.DB(); err != nil {
		return fmt.Errorf("take the migrate lock: %w", err)
	} else if pool.Stats().MaxOpenConnections == 1 {
		return errMigratePoolTooSmall
	}
	return db.WithContext(ctx).Connection(func(conn *gorm.DB) error {
		database := conn.Migrator().CurrentDatabase()
		if database == "" {
			return errors.New("take the migrate lock: no database selected")
		}
		name := migrateLockName(database)
		var acquired sql.NullInt64
		if err := conn.Raw("SELECT GET_LOCK(?, ?)", name, int64(timeout/time.Second)).Row().Scan(&acquired); err != nil {
			return fmt.Errorf("take the migrate lock %s: %w", name, err)
		}
		if !acquired.Valid {
			return fmt.Errorf("take the migrate lock %s: GET_LOCK returned NULL", name)
		}
		if acquired.Int64 != 1 {
			return fmt.Errorf("%w (lock %s, waited %s)", errMigrateLockTimeout, name, timeout)
		}
		// The lock lives with this session, not with the pool fn uses: a
		// watcher keeps the session busy (no idle timeout) and cancels fn the
		// moment the session no longer holds the lock (killed, reset), so
		// another migrator never runs beside this one's remaining steps.
		fnCtx, cancel := context.WithCancelCause(ctx)
		watched := make(chan struct{})
		go func() {
			defer close(watched)
			ticker := time.NewTicker(migrateLockCheckInterval)
			defer ticker.Stop()
			for {
				select {
				case <-fnCtx.Done():
					return
				case <-ticker.C:
				}
				var held sql.NullInt64
				if err := conn.WithContext(fnCtx).Raw("SELECT IS_USED_LOCK(?) = CONNECTION_ID()", name).Row().Scan(&held); err != nil || !held.Valid || held.Int64 != 1 {
					if fnCtx.Err() == nil {
						cancel(fmt.Errorf("%w (lock %s; check: %v)", errMigrateLockLost, name, err))
					}
					return
				}
			}
		}()
		err := fn(db.WithContext(fnCtx))
		lost := context.Cause(fnCtx)
		cancel(nil)
		<-watched
		if lost != nil && errors.Is(lost, errMigrateLockLost) {
			err = errors.Join(lost, err)
		}
		var released sql.NullInt64
		releaseErr := conn.WithContext(context.WithoutCancel(ctx)).Raw("SELECT RELEASE_LOCK(?)", name).Row().Scan(&released)
		if releaseErr == nil && released.Int64 != 1 {
			releaseErr = fmt.Errorf("RELEASE_LOCK returned %v", released)
		}
		if releaseErr != nil {
			// Never hand a connection that may still hold the lock back to
			// the pool: closing it ends the session and the lock.
			if pinned, ok := conn.Statement.ConnPool.(*sql.Conn); ok {
				_ = pinned.Raw(func(any) error { return driver.ErrBadConn })
			}
			if err == nil {
				err = fmt.Errorf("release the migrate lock %s: %w", name, releaseErr)
			}
		}
		return err
	})
}

// requireForkSettingsBackfill is the server modes' migrate-first check: a
// database without the backfill marker refuses to start, whether or not it
// holds fork profiles yet, so no document snapshot copies a profile the
// backfill has not completed, and the backfill runs once, from --migrate,
// before any server mode can store a config it would later complete. A
// fork_dataset_profile without the settings_generation column (Gate F F-f;
// no backfill: 0 is every existing profile's generation) refuses too, so no
// run or settings change works without the fence.
func requireForkSettingsBackfill(ctx context.Context, db *gorm.DB) error {
	done, err := forkSettingsBackfilled(ctx, db)
	if err != nil {
		return fmt.Errorf("read the fork settings backfill marker: %w", err)
	}
	if !done {
		return errForkSettingsNotBackfilled
	}
	migrator := db.WithContext(ctx).Migrator()
	if migrator.HasTable(&entity.ForkDatasetProfile{}) && !migrator.HasColumn(&entity.ForkDatasetProfile{}, "settings_generation") {
		return errForkSettingsGenerationMissing
	}
	return nil
}

// errForkSettingsGenerationMissing refuses a server start over a
// fork_dataset_profile without the settings_generation column.
var errForkSettingsGenerationMissing = errors.New("fork_dataset_profile has no settings_generation column: " +
	"run `ragflow_server --migrate` of this build first")

// migrateForkSettingsGeneration adds fork_dataset_profile.settings_generation
// (Gate F F-f) when AutoMigrate left it out: AutoMigrate reaches a new column
// only once every earlier one converged and autoMigrateSafely swallows some
// failures on the way (migrateIngestionTaskPipelineLogID has the same
// reason). The column is Go-only (the table is Go-owned, L18); 0 is the
// right start for every existing profile, so there is no backfill.
func migrateForkSettingsGeneration(ctx context.Context, db *gorm.DB) error {
	migrator := db.WithContext(ctx).Migrator()
	if !migrator.HasTable(&entity.ForkDatasetProfile{}) || migrator.HasColumn(&entity.ForkDatasetProfile{}, "settings_generation") {
		return nil
	}
	if err := db.WithContext(ctx).Exec(
		"ALTER TABLE fork_dataset_profile ADD COLUMN settings_generation bigint NOT NULL DEFAULT 0",
	).Error; err != nil && !isDuplicateColumnErr(err) {
		return fmt.Errorf("failed to add fork_dataset_profile.settings_generation: %w", err)
	}
	common.Info("Added fork_dataset_profile.settings_generation")
	return nil
}

// migrateForkSettingsBackfill is the one-time Gate F backfill (plan v2 F3,
// v2.2 "Backfill"): every fork profile's config becomes the fork's
// create-time config over the stored one (forksettings.DatasetParserConfig:
// defaults under the stored values, llm_id from the tenant's default models
// (TenantDefaultModels, which migrateSchema's earlier steps filled) only when
// neither llm_id nor tenant_llm_id is set), and every document of a fork
// dataset without a fork_document_config row gets a full snapshot of that
// config. One transaction per dataset; existing document rows are never
// touched. It runs after AutoMigrate, which creates the fork tables, and
// once: the forkSettingsBackfillMarker row written after the last dataset
// makes every later migrate skip it, so a config stored afterwards
// (raptor: {} as sent, llm_id "") is never completed again. --migrate runs it
// under the migrate lock (withMigrateLock), so a migrator that waited for
// another reads the marker the other wrote and skips. A dataset whose
// config cannot be completed (its profile or knowledgebase row is gone, its
// method has no fork defaults, its stored config is not a JSON object) is
// skipped by name and keeps no new rows. A database without profiles gets
// the marker too, so server modes start on it (requireForkSettingsBackfill).
func migrateForkSettingsBackfill(ctx context.Context, db *gorm.DB) error {
	migrator := db.WithContext(ctx).Migrator()
	if !migrator.HasTable(&entity.ForkDatasetProfile{}) || !migrator.HasTable(&entity.ForkDocumentConfig{}) {
		return nil
	}
	done, err := forkSettingsBackfilled(ctx, db)
	if err != nil {
		return fmt.Errorf("read the fork settings backfill marker: %w", err)
	}
	if done {
		return nil
	}
	var kbIDs []string
	if err := db.WithContext(ctx).Model(&entity.ForkDatasetProfile{}).Order("kb_id").Pluck("kb_id", &kbIDs).Error; err != nil {
		return fmt.Errorf("list fork profiles: %w", err)
	}
	snapshots := 0
	for _, kbID := range kbIDs {
		n, err := backfillForkDataset(ctx, db, kbID)
		if err != nil {
			return fmt.Errorf("fork settings backfill of dataset %s: %w", kbID, err)
		}
		snapshots += n
	}
	if snapshots > 0 {
		common.Info("Backfilled fork document configs", zap.Int("documents", snapshots))
	}
	// A crash before this write re-runs the loop once more over rows that
	// are its own output; servers refuse to start until the row exists
	// (requireForkSettingsBackfill), so no other writer has changed them.
	if err := markForkSettingsBackfilled(ctx, db); err != nil {
		return fmt.Errorf("record the fork settings backfill: %w", err)
	}
	return nil
}

type forkBackfillKB struct {
	ParserID string `gorm:"column:parser_id"`
	TenantID string `gorm:"column:tenant_id"`
}

func backfillForkDataset(ctx context.Context, db *gorm.DB, kbID string) (int, error) {
	created := 0
	err := db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		// The first statement holds the profile row. A locking read does not
		// fix the transaction's REPEATABLE READ snapshot, so the plain reads
		// below run after a concurrent migrator's transaction on this dataset
		// has committed and see its rows: no snapshot is inserted twice.
		var held []string
		if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).Table(entity.ForkDatasetProfile{}.TableName()).
			Where("kb_id = ?", kbID).Limit(1).Pluck("kb_id", &held).Error; err != nil {
			return err
		}
		if len(held) == 0 {
			common.Warn("fork settings backfill: profile deleted since it was listed, skipped", zap.String("kb_id", kbID))
			return nil
		}
		var kbs []forkBackfillKB
		if err := tx.Table("knowledgebase").Select("parser_id, tenant_id").Where("id = ?", kbID).Limit(1).Find(&kbs).Error; err != nil {
			return err
		}
		if len(kbs) == 0 {
			common.Warn("fork settings backfill: profile without a dataset row, skipped", zap.String("kb_id", kbID))
			return nil
		}
		defaults, err := TenantDefaultModels(ctx, tx, kbs[0].TenantID)
		if err != nil {
			return err
		}
		tenantLLMID := defaults.LLMID
		method := entity.LegacyParserID(kbs[0].ParserID)
		err = NewForkProfileDAO().UpdateConfig(ctx, tx, kbID, func(_ *gorm.DB, stored map[string]any) (map[string]any, error) {
			return forksettings.DatasetParserConfig(method, stored, tenantLLMID, forksettings.ProductionEnv())
		})
		if errors.Is(err, forksettings.ErrUnknownChunkMethod) ||
			errors.Is(err, forksettings.ErrNotObject) || errors.Is(err, errStoredForkConfig) {
			common.Warn("fork settings backfill: dataset config cannot be completed, skipped",
				zap.String("kb_id", kbID), zap.String("parser_id", kbs[0].ParserID), zap.Error(err))
			return nil
		}
		if err != nil {
			return err
		}
		var docIDs []string
		missing := tx.Table("fork_document_config").Select("doc_id")
		if err := tx.Table("document").Where("kb_id = ? AND id NOT IN (?)", kbID, missing).Order("id").Pluck("id", &docIDs).Error; err != nil {
			return err
		}
		for _, docID := range docIDs {
			if _, err := NewForkProfileDAO().SnapshotDocumentConfig(ctx, tx, docID, kbID, nil); err != nil {
				return err
			}
		}
		created = len(docIDs)
		return nil
	})
	if err != nil {
		return 0, err
	}
	return created, nil
}

// discardOrphanedColumnValues clears values that the type change in spec leaves
// behind. This exists because a successful MODIFY says nothing about whether
// the surviving values are still meaningful: an int column converted to a
// hex-id column keeps "3", which every reader treats as an unresolved model
// reference rather than as the unset value it has become.
//
// LENGTH() is NULL on NULL rows and NULL <> any number is not true, so rows
// already unset are never counted or rewritten.
func discardOrphanedColumnValues(ctx context.Context, db *gorm.DB, spec columnSpec) {
	if spec.keepLength <= 0 {
		return
	}

	stale := fmt.Sprintf("SELECT COUNT(1) FROM %s WHERE LENGTH(%s) <> %d", spec.table, spec.column, spec.keepLength)
	var count int64
	if err := db.WithContext(ctx).Raw(stale).Scan(&count).Error; err != nil {
		common.Warn("Failed to count orphaned values",
			zap.String("table", spec.table),
			zap.String("column", spec.column),
			zap.Error(err))
		return
	}
	if count == 0 {
		return
	}

	common.Info("Discarding orphaned values from converted column",
		zap.String("table", spec.table),
		zap.String("column", spec.column),
		zap.Int64("count", count))
	result := db.WithContext(ctx).Exec(
		fmt.Sprintf("UPDATE %s SET %s = NULL WHERE LENGTH(%s) <> %d", spec.table, spec.column, spec.column, spec.keepLength),
	)
	if result.Error != nil {
		common.Warn("Failed to discard orphaned values",
			zap.String("table", spec.table),
			zap.String("column", spec.column),
			zap.Error(result.Error))
	}
}
