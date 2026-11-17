package dao

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"sort"
	"strings"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/entity"

	"go.uber.org/zap"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// The system_settings row that records which model_type bit layout the
// database's tenant_model rows follow. The lab keeps the fork's bits
// (vision_retrieval 128, vision_rerank 256) and stores decision at 512;
// upstream Go stores decision at 128. Like fork_settings.backfill it is the
// lab's own row, never the shared mysql_migration.database.version marker.
const (
	modelTypeLayoutMarker = "model_type.layout"
	modelTypeLayoutValue  = "vision128-decision512"
)

// Refusal codes of the model_type layout step.
const (
	layoutMarkerUnknown             = "layout_marker_unknown"
	layoutTextWithBit128            = "text_layout_with_bit_128"
	layoutOriginUndetermined        = "origin_undetermined"
	layoutDecisionReferenceOnVision = "decision_reference_on_vision_row"
	layoutLabBitsInUpstream         = "lab_bits_in_upstream_database"
	layoutLabTablesInUpstream       = "lab_tables_in_upstream_database"
	layoutVisionReferenceOnDecision = "vision_reference_on_decision_row"
	layoutForkSchemaInUpstream      = "fork_schema_in_upstream_database"
	layoutUnmapped                  = "layout_unmapped"
)

const (
	upstreamDecisionBit = int(entity.ModelTypeVisionRetrieval) // upstream's decision bit, the lab's vision retrieval
	labDecisionBit      = int(entity.ModelTypeDecision)
	labVisionRerankBit  = int(entity.ModelTypeVisionRerank)
)

// labForkTables are the fork tables every lab build creates, by --migrate and
// by a server start alike. Upstream Go and the fork's Python never create them.
var labForkTables = []string{"fork_dataset_profile", "fork_document_config", "fork_object_inventory", "fork_enrichment_decision"}

// modelTypeLayoutRow is one tenant_model row as the step reads it.
type modelTypeLayoutRow struct {
	ID         string
	ProviderID string
	InstanceID string
	ModelName  string
	ModelType  int
}

// modelTypeLayoutState is what the database records about its origin, read at
// the start of migrateSchema before any step of the run changes it.
type modelTypeLayoutState struct {
	MarkerPresent    bool   // S3
	Marker           string // S3's value
	LabMarker        bool   // S1: a fork_settings.backfill row, any value
	DecisionSchema   bool   // S2: column dialog.decision_id
	TextColumn       bool   // tenant_model.model_type is not an integer column
	Rows             []modelTypeLayoutRow
	DecisionRefs     map[string]bool // non-empty tenant_decision_id values
	ForkTables       bool            // E1: table fork_dataset_profile
	ForkTenantColumn bool            // E3: column tenant.tenant_vision_retrieval_id
	VisionRefs       map[string]bool // E2: tenant_vision_retrieval_id values in knowledgebase.parser_config
}

type modelTypeLayoutAction int

const (
	layoutNoop modelTypeLayoutAction = iota
	layoutMark
	layoutRenumber
	layoutRefuse
)

// modelTypeLayoutPlan is the step's decision: the cell of the origin table,
// the action, and the rows it renumbers or refuses over.
type modelTypeLayoutPlan struct {
	Cell   string
	Action modelTypeLayoutAction
	Code   string
	Detail string
	Rows   []modelTypeLayoutRow
}

// modelTypeLayoutRefusal fails --migrate before any write.
type modelTypeLayoutRefusal struct {
	Cell   string
	Code   string
	Detail string
	Rows   []modelTypeLayoutRow
}

func (r *modelTypeLayoutRefusal) Error() string {
	var b strings.Builder
	fmt.Fprintf(&b, "%s step refused (%s, cell %s): %s; nothing was written", modelTypeLayoutMarker, r.Code, r.Cell, r.Detail)
	if len(r.Rows) > 0 {
		b.WriteString("; tenant_model rows:")
		for _, row := range r.Rows {
			fmt.Fprintf(&b, " [id=%s provider_id=%s instance_id=%s model_name=%q model_type=%d]",
				row.ID, row.ProviderID, row.InstanceID, row.ModelName, row.ModelType)
		}
	}
	return b.String()
}

// migrateModelTypeLayout moves upstream's decision models from bit 128 to the
// lab's bit 512, once per database. Bit 128 means decision on a database only
// upstream Go wrote and vision retrieval on one the lab or the fork wrote; no
// row tells them apart, so the step decides from the database's recorded
// origin (the lab's fork_settings.backfill row, column dialog.decision_id) and
// records its own marker. It runs first in migrateSchema: the rest of the run
// writes both origin facts.
func migrateModelTypeLayout(ctx context.Context, db *gorm.DB) error {
	state, err := readModelTypeLayoutState(ctx, db)
	if err != nil {
		return fmt.Errorf("%s step: read the database origin: %w", modelTypeLayoutMarker, err)
	}
	plan := decideModelTypeLayout(state)
	common.Info("model_type layout step", zap.String("cell", plan.Cell), zap.Int("rows", len(plan.Rows)))
	return applyModelTypeLayout(ctx, db, plan)
}

// readModelTypeLayoutState reads the origin facts. A missing table or column
// is a defined value; any failed read, catalogue probes included, is an error.
// A present marker ends the read: the step decides from it alone (§4.2).
func readModelTypeLayoutState(ctx context.Context, db *gorm.DB) (modelTypeLayoutState, error) {
	scoped := db.WithContext(ctx)
	state := modelTypeLayoutState{DecisionRefs: map[string]bool{}, VisionRefs: map[string]bool{}}
	catalog, err := newLayoutCatalog(scoped)
	if err != nil {
		return state, err
	}

	hasSettings, err := catalog.hasTable("system_settings")
	if err != nil {
		return state, err
	}
	if hasSettings {
		var settings []entity.SystemSettings
		if err := scoped.Where("name IN ?", []string{modelTypeLayoutMarker, forkSettingsBackfillMarker}).
			Find(&settings).Error; err != nil {
			return state, err
		}
		for _, setting := range settings {
			switch setting.Name {
			case modelTypeLayoutMarker:
				state.MarkerPresent, state.Marker = true, setting.Value
			case forkSettingsBackfillMarker:
				state.LabMarker = true
			}
		}
	}
	if state.MarkerPresent {
		return state, nil
	}
	if state.DecisionSchema, err = catalog.hasColumn("dialog", "decision_id"); err != nil {
		return state, err
	}

	hasTenantModel, err := catalog.hasTable("tenant_model")
	if err != nil {
		return state, err
	}
	if hasTenantModel {
		modelType, ok, err := catalog.columnType("tenant_model", "model_type")
		if err != nil {
			return state, err
		}
		if !ok {
			return state, errors.New("table tenant_model has no column model_type")
		}
		// As tenantModelModelTypeIsInteger: the merge has run on an integer column.
		state.TextColumn = !strings.Contains(strings.ToLower(modelType), "int")
		rows, err := scoped.Raw("SELECT id, provider_id, instance_id, model_name, model_type FROM tenant_model ORDER BY id").Rows()
		if err != nil {
			return state, err
		}
		defer rows.Close()
		for rows.Next() {
			var id, provider, instance, name, modelType sql.NullString
			if err := rows.Scan(&id, &provider, &instance, &name, &modelType); err != nil {
				return state, err
			}
			// The parse of the later merge step (mergeTenantModelTypes): a type
			// name, else the number the text holds.
			state.Rows = append(state.Rows, modelTypeLayoutRow{ID: id.String, ProviderID: provider.String,
				InstanceID: instance.String, ModelName: name.String, ModelType: mergeTenantModelTypeBits(modelType.String)})
		}
		if err := rows.Err(); err != nil {
			return state, err
		}
	}

	// The decision references: user_tenant and dialog since the default-model
	// move, tenant before it. Each column is younger than its table.
	for _, table := range []string{"user_tenant", "dialog", "tenant"} {
		has, err := catalog.hasColumn(table, "tenant_decision_id")
		if err != nil {
			return state, err
		}
		if !has {
			continue
		}
		var ids []string
		if err := scoped.Table(table).Where("tenant_decision_id IS NOT NULL AND tenant_decision_id <> ''").
			Pluck("tenant_decision_id", &ids).Error; err != nil {
			return state, err
		}
		for _, id := range ids {
			state.DecisionRefs[id] = true
		}
	}

	if state.ForkTables, err = catalog.hasTable("fork_dataset_profile"); err != nil {
		return state, err
	}
	if state.ForkTenantColumn, err = catalog.hasColumn("tenant", "tenant_vision_retrieval_id"); err != nil {
		return state, err
	}

	hasParserConfig, err := catalog.hasColumn("knowledgebase", "parser_config")
	if err != nil {
		return state, err
	}
	if hasParserConfig {
		var configs []sql.NullString
		if err := scoped.Table("knowledgebase").Pluck("parser_config", &configs).Error; err != nil {
			return state, err
		}
		for _, config := range configs {
			if id, ok := parserConfigVisionRetrievalID(config.String); ok {
				state.VisionRefs[id] = true
			}
		}
	}
	return state, nil
}

// layoutCatalog answers "does this table / column exist" with every query
// error returned. GORM's own probes do not: Migrator.HasTable drops its query
// error, MySQL's CurrentDatabase drops its Scan error, and MySQL's ColumnTypes
// never checks rows.Err(), so a failed probe would read as "absent" and could
// move the database to another cell. Generic HasColumn also panics on a bare
// table name on MySQL.
type layoutCatalog struct {
	db      *gorm.DB
	dialect string
	schema  string // MySQL: DATABASE(); PostgreSQL: current_schema()
}

func newLayoutCatalog(db *gorm.DB) (layoutCatalog, error) {
	catalog := layoutCatalog{db: db, dialect: db.Dialector.Name()}
	var query string
	switch catalog.dialect {
	case "sqlite":
		return catalog, nil
	case "mysql":
		query = "SELECT DATABASE()"
	case "postgres":
		query = "SELECT current_schema()"
	default:
		return catalog, fmt.Errorf("no catalogue probe for dialect %q", catalog.dialect)
	}
	var schema sql.NullString
	if err := layoutScanOne(db, &schema, query); err != nil {
		return catalog, fmt.Errorf("read the current schema: %w", err)
	}
	if !schema.Valid || schema.String == "" {
		return catalog, errors.New("read the current schema: none selected")
	}
	catalog.schema = schema.String
	return catalog, nil
}

func (c layoutCatalog) hasTable(table string) (bool, error) {
	var n int64
	var err error
	switch c.dialect {
	case "sqlite":
		err = layoutScanOne(c.db, &n, "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = ?", table)
	default:
		err = layoutScanOne(c.db, &n, "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = ? AND table_name = ? AND table_type = 'BASE TABLE'",
			c.schema, table)
	}
	if err != nil {
		return false, fmt.Errorf("probe table %s: %w", table, err)
	}
	return n > 0, nil
}

func (c layoutCatalog) hasColumn(table, column string) (bool, error) {
	_, ok, err := c.columnType(table, column)
	return ok, err
}

// columnType is the column's declared type, and false when the table or the
// column is missing.
func (c layoutCatalog) columnType(table, column string) (string, bool, error) {
	var types []string
	var query string
	var args []any
	switch c.dialect {
	case "sqlite":
		query, args = "SELECT type FROM pragma_table_info(?) WHERE name = ?", []any{table, column}
	default:
		query, args = "SELECT data_type FROM information_schema.columns WHERE table_schema = ? AND table_name = ? AND column_name = ?",
			[]any{c.schema, table, column}
	}
	rows, err := c.db.Raw(query, args...).Rows()
	if err != nil {
		return "", false, fmt.Errorf("probe column %s.%s: %w", table, column, err)
	}
	defer rows.Close()
	for rows.Next() {
		var t string
		if err := rows.Scan(&t); err != nil {
			return "", false, fmt.Errorf("probe column %s.%s: %w", table, column, err)
		}
		types = append(types, t)
	}
	if err := rows.Err(); err != nil {
		return "", false, fmt.Errorf("probe column %s.%s: %w", table, column, err)
	}
	if len(types) == 0 {
		return "", false, nil
	}
	return types[0], true, nil
}

// layoutScanOne scans the first row of query into dest, returning the query's,
// the scan's and the iteration's errors.
func layoutScanOne(db *gorm.DB, dest any, query string, args ...any) error {
	rows, err := db.Raw(query, args...).Rows()
	if err != nil {
		return err
	}
	defer rows.Close()
	if !rows.Next() {
		if err := rows.Err(); err != nil {
			return err
		}
		return errors.New("the query returned no row")
	}
	if err := rows.Scan(dest); err != nil {
		return err
	}
	return rows.Err()
}

// parserConfigVisionRetrievalID is the fork's tenant_vision_retrieval_id of a
// dataset's parser_config, as text (the fork stores a string or a number). A
// parser_config that is not a JSON object carries no reference.
func parserConfigVisionRetrievalID(text string) (string, bool) {
	if !strings.Contains(text, "tenant_vision_retrieval_id") {
		return "", false
	}
	decoder := json.NewDecoder(strings.NewReader(text))
	decoder.UseNumber()
	var config map[string]any
	if err := decoder.Decode(&config); err != nil {
		return "", false
	}
	// One JSON object and nothing after it.
	if _, err := decoder.Token(); err != io.EOF {
		return "", false
	}
	switch value := config["tenant_vision_retrieval_id"].(type) {
	case string:
		return value, value != ""
	case json.Number:
		return value.String(), true
	}
	return "", false
}

// decideModelTypeLayout maps the origin facts to one cell (design §2.2) and
// runs the refusal checks (§4.3). It reads no database. A combination it does
// not map is a refusal.
func decideModelTypeLayout(state modelTypeLayoutState) modelTypeLayoutPlan {
	refuse := func(cell, code, detail string, rows []modelTypeLayoutRow) modelTypeLayoutPlan {
		return modelTypeLayoutPlan{Cell: cell, Action: layoutRefuse, Code: code, Detail: detail, Rows: rows}
	}
	if state.MarkerPresent {
		if state.Marker == modelTypeLayoutValue {
			return modelTypeLayoutPlan{Cell: "A", Action: layoutNoop}
		}
		return refuse("B", layoutMarkerUnknown, fmt.Sprintf("system_settings %s holds %q, a value this build does not know",
			modelTypeLayoutMarker, state.Marker), nil)
	}
	r128 := rowsWhere(state.Rows, func(row modelTypeLayoutRow) bool { return row.ModelType&upstreamDecisionBit != 0 })
	if state.TextColumn && len(r128) > 0 {
		return refuse("-", layoutTextWithBit128, "tenant_model.model_type is a text column holding bit 128; "+
			"the step writes integers only", r128)
	}
	if len(r128) == 0 {
		return modelTypeLayoutPlan{Cell: "C", Action: layoutMark}
	}
	if state.LabMarker {
		// Lab lineage: 128 is vision retrieval. A decision reference on such a
		// row is a decision model stored at 128 (L38-a).
		referenced := rowsWhere(r128, func(row modelTypeLayoutRow) bool {
			return row.ModelType&labDecisionBit == 0 && state.DecisionRefs[row.ID]
		})
		if len(referenced) > 0 {
			return refuse("D", layoutDecisionReferenceOnVision, "a tenant_decision_id (user_tenant, dialog or tenant) "+
				"points at a bit-128 row of a lab-written database", referenced)
		}
		return modelTypeLayoutPlan{Cell: "D", Action: layoutMark}
	}
	if state.DecisionSchema {
		if lab := rowsWhere(state.Rows, func(row modelTypeLayoutRow) bool {
			return row.ModelType&(labVisionRerankBit|labDecisionBit) != 0
		}); len(lab) > 0 {
			return refuse("E", layoutLabBitsInUpstream, "rows carry bit 256 or 512: the database is not written by "+
				"upstream Go alone", lab)
		}
		if state.ForkTables {
			return refuse("E", layoutLabTablesInUpstream, "table fork_dataset_profile exists: a lab build has touched "+
				"this database. If a lab server mode was started on an upstream database before its first lab "+
				"--migrate, then after reading the listed rows drop the Go-created fork tables ("+
				strings.Join(labForkTables, ", ")+") only if all of them are empty, and re-run --migrate", r128)
		}
		if referenced := rowsWhere(r128, func(row modelTypeLayoutRow) bool { return state.VisionRefs[row.ID] }); len(referenced) > 0 {
			return refuse("E", layoutVisionReferenceOnDecision, "a dataset's parser_config names a bit-128 row as its "+
				"tenant_vision_retrieval_id", referenced)
		}
		if state.ForkTenantColumn {
			return refuse("E", layoutForkSchemaInUpstream, "column tenant.tenant_vision_retrieval_id exists: the fork's "+
				"Python wrote this database", r128)
		}
		return modelTypeLayoutPlan{Cell: "E", Action: layoutRenumber, Rows: r128}
	}
	if !state.LabMarker && !state.DecisionSchema {
		return refuse("F", layoutOriginUndetermined, "bit-128 rows without the lab's fork_settings.backfill row and "+
			"without column dialog.decision_id: the writer of bit 128 is not established", r128)
	}
	return refuse("?", layoutUnmapped, "the origin facts map to no cell", r128)
}

func rowsWhere(rows []modelTypeLayoutRow, keep func(modelTypeLayoutRow) bool) []modelTypeLayoutRow {
	var kept []modelTypeLayoutRow
	for _, row := range rows {
		if keep(row) {
			kept = append(kept, row)
		}
	}
	sort.Slice(kept, func(i, j int) bool { return kept[i].ID < kept[j].ID })
	return kept
}

// applyModelTypeLayout carries out the plan: nothing (cell A), a refusal, or
// one transaction that renumbers the rows (cell E) and writes the marker.
// system_settings is created before the transaction opens: DDL commits
// implicitly on MySQL and would commit earlier updates without the marker.
func applyModelTypeLayout(ctx context.Context, db *gorm.DB, plan modelTypeLayoutPlan) error {
	switch plan.Action {
	case layoutNoop:
		return nil
	case layoutRefuse:
		return &modelTypeLayoutRefusal{Cell: plan.Cell, Code: plan.Code, Detail: plan.Detail, Rows: plan.Rows}
	case layoutMark, layoutRenumber:
	default:
		return fmt.Errorf("%s step: unknown action %d", modelTypeLayoutMarker, plan.Action)
	}
	if err := ensureMigrationVersionTable(ctx, db); err != nil {
		return fmt.Errorf("%s step: ensure system_settings: %w", modelTypeLayoutMarker, err)
	}
	return db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		nowMs := time.Now().UnixMilli()
		now := time.Now()
		for _, row := range plan.Rows {
			next := (row.ModelType &^ upstreamDecisionBit) | labDecisionBit
			result := tx.Exec("UPDATE tenant_model SET model_type = ?, update_time = ?, update_date = ? WHERE id = ? AND model_type = ?",
				next, nowMs, now, row.ID, row.ModelType)
			if result.Error != nil {
				return fmt.Errorf("%s step: renumber tenant_model %s: %w", modelTypeLayoutMarker, row.ID, result.Error)
			}
			if result.RowsAffected != 1 {
				return fmt.Errorf("%s step: tenant_model %s changed while the step ran (%d rows updated)",
					modelTypeLayoutMarker, row.ID, result.RowsAffected)
			}
			common.Info("model_type layout step renumbered a decision model", zap.String("id", row.ID),
				zap.String("provider_id", row.ProviderID), zap.String("instance_id", row.InstanceID),
				zap.String("model_name", row.ModelName), zap.Int("old", row.ModelType), zap.Int("new", next))
		}
		setting := entity.SystemSettings{
			Name: modelTypeLayoutMarker, Source: "migration", DataType: "string", Value: modelTypeLayoutValue,
			BaseModel: entity.BaseModel{CreateTime: &nowMs, CreateDate: &now, UpdateTime: &nowMs, UpdateDate: &now},
		}
		return tx.Clauses(clause.OnConflict{
			Columns:   []clause.Column{{Name: "name"}},
			DoUpdates: clause.AssignmentColumns([]string{"value", "update_time", "update_date"}),
		}).Create(&setting).Error
	})
}
