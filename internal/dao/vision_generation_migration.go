package dao

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"strings"

	"go.uber.org/zap"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/entity"
)

// visionGenerationColumn is the RC-267 column on knowledgebase and task (prod
// db_models RC267_VISION_GENERATION_COLUMNS): the dataset's vision collection
// generation and the generation a task row was created under.
const visionGenerationColumn = "vision_generation"

// visionGenerationTables lists the tables that carry vision_generation, with
// the model the migrator reads them through (a bare table name panics in the
// MySQL migrator's HasColumn, see columnExists).
var visionGenerationTables = []struct {
	table string
	model any
}{
	{"knowledgebase", &entity.Knowledgebase{}},
	{"task", &entity.Task{}},
}

// errVisionGenerationMissing refuses a server start over a knowledgebase or
// task table without vision_generation; the wrapping error names the table.
var errVisionGenerationMissing = errors.New("vision_generation column missing")

// requireVisionGeneration is the server modes' migrate-first check for
// vision_generation: server modes run no AutoMigrate of knowledgebase or
// task, so on a database the current build has not migrated every
// whole-struct Create of either entity (which names the column) and every
// statement that reads or writes the column by name would fail. It refuses
// the start instead, naming the table.
func requireVisionGeneration(ctx context.Context, db *gorm.DB) error {
	migrator := db.WithContext(ctx).Migrator()
	for _, target := range visionGenerationTables {
		if !migrator.HasColumn(target.model, visionGenerationColumn) {
			return fmt.Errorf("%s has no %s column: run `ragflow_server --migrate` of this build first: %w",
				target.table, visionGenerationColumn, errVisionGenerationMissing)
		}
	}
	return nil
}

// migrateVisionGeneration gives knowledgebase.vision_generation and
// task.vision_generation the shape INT NOT NULL DEFAULT 0, as prod's
// ensure_int_column_not_null_default_zero does. AutoMigrate, which runs
// before it, adds a missing column and repairs a default, but on a NULL-able
// column holding NULLs MySQL refuses its MODIFY (Error 1138) and
// autoMigrateSafely swallows that, so the column would stay NULL-able. It
// returns the statements it ran; a converged database runs none.
func migrateVisionGeneration(ctx context.Context, db *gorm.DB) ([]string, error) {
	migrator := db.WithContext(ctx).Migrator()
	mysql := db.Dialector.Name() == "mysql"
	var ran []string
	for _, target := range visionGenerationTables {
		if !migrator.HasTable(target.model) {
			continue
		}
		shape, err := readIntColumnShape(migrator, target.model, visionGenerationColumn)
		if err != nil {
			return ran, fmt.Errorf("read %s.%s: %w", target.table, visionGenerationColumn, err)
		}
		for _, statement := range intColumnNotNullDefaultZeroStatements(target.table, visionGenerationColumn, shape, mysql) {
			if err := db.WithContext(ctx).Exec(statement).Error; err != nil {
				if shape == nil && isDuplicateColumnErr(err) {
					continue
				}
				return ran, fmt.Errorf("ensure %s.%s INT NOT NULL DEFAULT 0 (%s): %w", target.table, visionGenerationColumn, statement, err)
			}
			ran = append(ran, statement)
		}
	}
	if len(ran) > 0 {
		common.Info("Converged vision_generation columns", zap.Strings("statements", ran))
	}
	return ran, nil
}

// intColumnShape is what the database reports of an existing column: whether
// it is NULL-able and its default (Valid false: no default).
type intColumnShape struct {
	Nullable bool
	Default  sql.NullString
}

// readIntColumnShape returns the column's shape, or nil when the table has no
// such column.
func readIntColumnShape(migrator gorm.Migrator, model any, column string) (*intColumnShape, error) {
	columns, err := migrator.ColumnTypes(model)
	if err != nil {
		return nil, err
	}
	for _, c := range columns {
		if !strings.EqualFold(c.Name(), column) {
			continue
		}
		shape := &intColumnShape{}
		nullable, ok := c.Nullable()
		if !ok {
			return nil, fmt.Errorf("the database reports no nullability for %s", column)
		}
		shape.Nullable = nullable
		if value, ok := c.DefaultValue(); ok {
			shape.Default = sql.NullString{String: value, Valid: true}
		}
		return shape, nil
	}
	return nil, nil
}

// intColumnNotNullDefaultZeroStatements is the DDL that gives a column of
// shape (nil: missing) the shape INT NOT NULL DEFAULT 0, as prod's
// int_column_not_null_default_zero_statements: a missing column is added; a
// NULL-able one has its NULLs set to 0 and then becomes NOT NULL (on MySQL one
// MODIFY that restates the default too); a default other than 0 is set to 0.
func intColumnNotNullDefaultZeroStatements(table, column string, shape *intColumnShape, mysql bool) []string {
	if shape == nil {
		return []string{fmt.Sprintf("ALTER TABLE %s ADD COLUMN %s INTEGER NOT NULL DEFAULT 0", table, column)}
	}
	var statements []string
	if shape.Nullable {
		statements = append(statements, fmt.Sprintf("UPDATE %s SET %s = 0 WHERE %s IS NULL", table, column, column))
		if mysql {
			return append(statements, fmt.Sprintf("ALTER TABLE %s MODIFY COLUMN %s INT NOT NULL DEFAULT 0", table, column))
		}
		statements = append(statements, fmt.Sprintf("ALTER TABLE %s ALTER COLUMN %s SET NOT NULL", table, column))
	}
	if !columnDefaultIsZero(shape.Default) {
		statements = append(statements, fmt.Sprintf("ALTER TABLE %s ALTER COLUMN %s SET DEFAULT 0", table, column))
	}
	return statements
}

// columnDefaultIsZero reports whether a reported column default is 0: MySQL
// and SQLite report '0', PostgreSQL '0', '(0)' or '0'::integer (prod
// _column_default_is_zero).
func columnDefaultIsZero(value sql.NullString) bool {
	if !value.Valid {
		return false
	}
	text, _, _ := strings.Cut(strings.TrimSpace(value.String), "::")
	text = strings.Trim(strings.Trim(strings.TrimSpace(text), "()"), " '")
	return text == "0"
}
