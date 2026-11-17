package dao

import (
	"database/sql"
	"errors"
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"strings"
	"testing"

	"ragflow/internal/entity"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// Pins of the model_type layout step (design
// docs/develop/audits/unit8_modeltype_20261117/design.md §7). Each fixture is
// one in-memory SQLite database on one connection. Note on SQLite's
// HasColumn: it matches the table's DDL text, so a column ending in another
// one's name (tenant_decision_id, decision_id) would read as both; no fixture
// here has tenant_decision_id on dialog without decision_id.

type layoutFixture struct {
	t  *testing.T
	db *gorm.DB
}

// newLayoutFixture creates tenant_model with the given model_type column
// type and extra table constraints ("" for none).
func newLayoutFixture(t *testing.T, modelTypeDefinition, constraint string) layoutFixture {
	t.Helper()
	f := newLayoutFixtureWithoutTenantModel(t)
	if constraint != "" {
		constraint = ", " + constraint
	}
	f.exec(fmt.Sprintf(`CREATE TABLE tenant_model (
		id VARCHAR(32) NOT NULL PRIMARY KEY,
		model_name VARCHAR(128),
		provider_id VARCHAR(32) NOT NULL,
		instance_id VARCHAR(32) NOT NULL,
		model_type %s NOT NULL,
		status VARCHAR(32) DEFAULT 'active',
		extra VARCHAR(1024) DEFAULT '{}',
		create_time BIGINT,
		create_date DATETIME,
		update_time BIGINT,
		update_date DATETIME%s
	)`, modelTypeDefinition, constraint))
	return f
}

func newLayoutFixtureWithoutTenantModel(t *testing.T) layoutFixture {
	t.Helper()
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{TranslateError: true})
	if err != nil {
		t.Fatal(err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	sqlDB.SetMaxOpenConns(1)
	t.Cleanup(func() { _ = sqlDB.Close() })
	return layoutFixture{t: t, db: db}
}

func (f layoutFixture) exec(sql string, args ...any) {
	f.t.Helper()
	if err := f.db.Exec(sql, args...).Error; err != nil {
		f.t.Fatalf("%s: %v", sql, err)
	}
}

func (f layoutFixture) row(id string, modelType any) {
	f.t.Helper()
	f.exec(`INSERT INTO tenant_model (id, model_name, provider_id, instance_id, model_type, create_time, update_time)
		VALUES (?, ?, 'p1', 'i1', ?, 1000, 1000)`, id, "model-"+id, modelType)
}

func (f layoutFixture) setting(name, value string) {
	f.t.Helper()
	if err := ensureMigrationVersionTable(f.t.Context(), f.db); err != nil {
		f.t.Fatal(err)
	}
	f.exec(`INSERT INTO system_settings (name, source, data_type, value) VALUES (?, 'migration', 'string', ?)`, name, value)
}

// labMarker is S1, the lab's fork_settings.backfill row.
func (f layoutFixture) labMarker() {
	f.setting(forkSettingsBackfillMarker, forkSettingsBackfillVersion)
}

// decisionSchema is S2: dialog with decision_id and tenant_decision_id.
func (f layoutFixture) decisionSchema() {
	f.exec("CREATE TABLE dialog (id VARCHAR(32) PRIMARY KEY, decision_id VARCHAR(256), tenant_decision_id VARCHAR(32))")
}

// userTenantDecisionColumn creates user_tenant with tenant_decision_id.
func (f layoutFixture) userTenantDecisionColumn() {
	f.exec("CREATE TABLE user_tenant (id VARCHAR(32) PRIMARY KEY, decision_id VARCHAR(256), tenant_decision_id VARCHAR(32))")
}

func (f layoutFixture) types() map[string]int {
	f.t.Helper()
	type typed struct {
		ID        string
		ModelType string
	}
	var rows []typed
	if err := f.db.Raw("SELECT id, model_type FROM tenant_model").Scan(&rows).Error; err != nil {
		f.t.Fatal(err)
	}
	got := map[string]int{}
	for _, row := range rows {
		got[row.ID] = mergeTenantModelTypeBits(row.ModelType)
	}
	return got
}

func (f layoutFixture) updateTimes() map[string]int64 {
	f.t.Helper()
	type timed struct {
		ID         string
		UpdateTime int64
	}
	var rows []timed
	if err := f.db.Raw("SELECT id, update_time FROM tenant_model").Scan(&rows).Error; err != nil {
		f.t.Fatal(err)
	}
	got := map[string]int64{}
	for _, row := range rows {
		got[row.ID] = row.UpdateTime
	}
	return got
}

// marker is S3 as stored ("" and false when absent).
func (f layoutFixture) marker() (string, bool) {
	f.t.Helper()
	if !f.db.Migrator().HasTable("system_settings") {
		return "", false
	}
	var values []string
	if err := f.db.Raw("SELECT value FROM system_settings WHERE name = ?", modelTypeLayoutMarker).Scan(&values).Error; err != nil {
		f.t.Fatal(err)
	}
	if len(values) == 0 {
		return "", false
	}
	return values[0], true
}

func (f layoutFixture) run() error {
	f.t.Helper()
	return migrateModelTypeLayout(f.t.Context(), f.db)
}

func (f layoutFixture) wantTypes(want map[string]int) {
	f.t.Helper()
	got := f.types()
	if len(got) != len(want) {
		f.t.Fatalf("tenant_model = %v, want %v", got, want)
	}
	for id, modelType := range want {
		if got[id] != modelType {
			f.t.Fatalf("tenant_model = %v, want %v", got, want)
		}
	}
}

func (f layoutFixture) wantMarked() {
	f.t.Helper()
	if value, ok := f.marker(); !ok || value != modelTypeLayoutValue {
		f.t.Fatalf("marker = %q, %v; want %q", value, ok, modelTypeLayoutValue)
	}
}

func (f layoutFixture) wantNoMarker() {
	f.t.Helper()
	if value, ok := f.marker(); ok {
		f.t.Fatalf("marker = %q written, want none", value)
	}
}

// wantRefusal checks the refusal code and that the step wrote nothing: the
// rows are as before and there is no marker.
func (f layoutFixture) wantRefusal(err error, code string, before map[string]int) *modelTypeLayoutRefusal {
	f.t.Helper()
	var refusal *modelTypeLayoutRefusal
	if !errors.As(err, &refusal) || refusal.Code != code {
		f.t.Fatalf("err = %v, want refusal %s", err, code)
	}
	f.wantTypes(before)
	f.wantNoMarker()
	return refusal
}

// P1 cell A: the known marker returns at once, even over upstream-shaped rows.
func TestModelTypeLayoutKnownMarkerIsANoop(t *testing.T) {
	f := newLayoutFixture(t, "INT", "")
	f.decisionSchema()
	f.row("a", 128)
	f.setting(modelTypeLayoutMarker, modelTypeLayoutValue)
	if err := f.run(); err != nil {
		t.Fatal(err)
	}
	f.wantTypes(map[string]int{"a": 128})
	// Cell A writes nothing, the marker row included.
	var updated []sql.NullInt64
	if err := f.db.Raw("SELECT update_time FROM system_settings WHERE name = ?", modelTypeLayoutMarker).Scan(&updated).Error; err != nil {
		t.Fatal(err)
	}
	if len(updated) != 1 || updated[0].Valid {
		t.Fatalf("marker update_time = %v, want the row as seeded (NULL)", updated)
	}
}

// P2 cell B: an unknown marker value refuses.
func TestModelTypeLayoutUnknownMarkerRefuses(t *testing.T) {
	f := newLayoutFixture(t, "INT", "")
	f.decisionSchema()
	f.row("a", 128)
	f.setting(modelTypeLayoutMarker, "something-else")
	var refusal *modelTypeLayoutRefusal
	if err := f.run(); !errors.As(err, &refusal) || refusal.Code != layoutMarkerUnknown {
		t.Fatalf("err = %v, want refusal %s", err, layoutMarkerUnknown)
	}
	f.wantTypes(map[string]int{"a": 128})
	if value, _ := f.marker(); value != "something-else" {
		t.Fatalf("marker = %q, want it untouched", value)
	}
}

// P3 cell C: no tenant_model table, and an empty one.
func TestModelTypeLayoutWithoutRowsMarks(t *testing.T) {
	t.Run("no table", func(t *testing.T) {
		f := newLayoutFixtureWithoutTenantModel(t)
		if err := f.run(); err != nil {
			t.Fatal(err)
		}
		f.wantMarked()
	})
	t.Run("empty table", func(t *testing.T) {
		f := newLayoutFixture(t, "INT", "")
		if err := f.run(); err != nil {
			t.Fatal(err)
		}
		f.wantMarked()
	})
}

// P4 cell C: rows above 128 without bit 128 are not candidates.
func TestModelTypeLayoutRowsWithoutBit128Mark(t *testing.T) {
	f := newLayoutFixture(t, "INT", "")
	f.decisionSchema()
	f.row("a", 1)
	f.row("b", 9)
	f.row("c", 272)
	if err := f.run(); err != nil {
		t.Fatal(err)
	}
	f.wantTypes(map[string]int{"a": 1, "b": 9, "c": 272})
	f.wantMarked()
}

// P5 cell C: a text column of names and numeric text without bit 128.
func TestModelTypeLayoutTextColumnWithoutBit128Marks(t *testing.T) {
	f := newLayoutFixture(t, "VARCHAR(32)", "")
	f.decisionSchema()
	f.row("a", "chat")
	f.row("b", "embedding")
	f.row("c", "2")
	if err := f.run(); err != nil {
		t.Fatal(err)
	}
	var raw []string
	if err := f.db.Raw("SELECT model_type FROM tenant_model ORDER BY id").Scan(&raw).Error; err != nil {
		t.Fatal(err)
	}
	if strings.Join(raw, ",") != "chat,embedding,2" {
		t.Fatalf("text rows = %v, want them untouched", raw)
	}
	f.wantMarked()
}

// P5b: a text column holding numeric "128" refuses.
func TestModelTypeLayoutTextColumnWithBit128Refuses(t *testing.T) {
	f := newLayoutFixture(t, "VARCHAR(32)", "")
	f.decisionSchema()
	f.row("a", "128")
	f.row("b", "chat")
	f.wantRefusal(f.run(), layoutTextWithBit128, map[string]int{"a": 128, "b": 1})
}

// P6 cell D: on a lab-written database 128 is vision retrieval.
func TestModelTypeLayoutLabDatabaseKeepsVisionRows(t *testing.T) {
	f := newLayoutFixture(t, "INT", "")
	f.labMarker()
	f.decisionSchema()
	f.userTenantDecisionColumn()
	f.row("a", 130)
	f.row("b", 128)
	if err := f.run(); err != nil {
		t.Fatal(err)
	}
	f.wantTypes(map[string]int{"a": 130, "b": 128})
	f.wantMarked()
}

// P7, P8, P20 cell D tripwire: a tenant_decision_id on a bit-128 row of a
// lab-written database refuses, from each of the three tables.
func TestModelTypeLayoutDecisionReferenceOnVisionRowRefuses(t *testing.T) {
	for _, table := range []string{"user_tenant", "dialog", "tenant"} {
		t.Run(table, func(t *testing.T) {
			f := newLayoutFixture(t, "INT", "")
			f.labMarker()
			f.decisionSchema()
			f.userTenantDecisionColumn()
			// tenant before the default-model move (upstream 5a6b09406).
			f.exec("CREATE TABLE tenant (id VARCHAR(32) PRIMARY KEY, decision_id VARCHAR(256), tenant_decision_id VARCHAR(32))")
			f.row("a", 128)
			f.row("b", 130)
			f.exec("INSERT INTO "+table+" (id, tenant_decision_id) VALUES ('r1', ?)", "a")
			refusal := f.wantRefusal(f.run(), layoutDecisionReferenceOnVision, map[string]int{"a": 128, "b": 130})
			if len(refusal.Rows) != 1 || refusal.Rows[0].ID != "a" {
				t.Fatalf("refused rows = %+v, want row a", refusal.Rows)
			}
		})
	}
}

// P9 cell D: a reference on a row that also carries bit 512 is a decision model.
func TestModelTypeLayoutDecisionReferenceOnDecisionRowMarks(t *testing.T) {
	f := newLayoutFixture(t, "INT", "")
	f.labMarker()
	f.decisionSchema()
	f.userTenantDecisionColumn()
	f.row("a", 640)
	f.exec("INSERT INTO user_tenant (id, tenant_decision_id) VALUES ('r1', 'a')")
	if err := f.run(); err != nil {
		t.Fatal(err)
	}
	f.wantTypes(map[string]int{"a": 640})
	f.wantMarked()
}

// P10 cell E: upstream's decision rows move to 512, other bits kept.
func TestModelTypeLayoutUpstreamDatabaseRenumbers(t *testing.T) {
	f := newLayoutFixture(t, "INT", "")
	f.decisionSchema()
	f.userTenantDecisionColumn()
	f.row("a", 128)
	f.row("b", 129)
	f.row("c", 1)
	f.exec("INSERT INTO user_tenant (id, tenant_decision_id) VALUES ('r1', 'a')")
	if err := f.run(); err != nil {
		t.Fatal(err)
	}
	f.wantTypes(map[string]int{"a": 512, "b": 513, "c": 1})
	f.wantMarked()
	times := f.updateTimes()
	if times["a"] <= 1000 || times["b"] <= 1000 || times["c"] != 1000 {
		t.Fatalf("update_time = %v, want a and b advanced, c 1000", times)
	}
}

// P11, P11b cell E precondition E0: a row with bit 256 or 512 refuses.
func TestModelTypeLayoutLabBitsInUpstreamDatabaseRefuse(t *testing.T) {
	for _, other := range []int{272, 640} {
		t.Run(fmt.Sprint(other), func(t *testing.T) {
			f := newLayoutFixture(t, "INT", "")
			f.decisionSchema()
			f.row("a", 128)
			f.row("b", other)
			f.wantRefusal(f.run(), layoutLabBitsInUpstream, map[string]int{"a": 128, "b": other})
		})
	}
}

// P22 E1: an empty fork_dataset_profile refuses, and the message names the
// recovery (R2-1).
func TestModelTypeLayoutLabTablesInUpstreamDatabaseRefuse(t *testing.T) {
	f := newLayoutFixture(t, "INT", "")
	f.decisionSchema()
	f.row("a", 128)
	if err := f.db.AutoMigrate(&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	err := f.run()
	f.wantRefusal(err, layoutLabTablesInUpstream, map[string]int{"a": 128})
	for _, want := range []string{"drop the Go-created fork tables", "only if all of them are empty", "re-run --migrate", "fork_dataset_profile"} {
		if !strings.Contains(err.Error(), want) {
			t.Fatalf("refusal %q does not name the recovery (%q)", err, want)
		}
	}
}

// P23 E2: a dataset's tenant_vision_retrieval_id on a bit-128 row refuses,
// as a string or as a number.
func TestModelTypeLayoutVisionReferenceOnDecisionRowRefuses(t *testing.T) {
	cases := []struct{ name, id, config string }{
		{"string", "a", `{"tenant_vision_retrieval_id": "a", "enable_vision_rag": true}`},
		{"number", "7", `{"tenant_vision_retrieval_id": 7}`},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			f := newLayoutFixture(t, "INT", "")
			f.decisionSchema()
			f.row(tc.id, 128)
			f.row("b", 129)
			f.exec("CREATE TABLE knowledgebase (id VARCHAR(32) PRIMARY KEY, parser_config TEXT)")
			f.exec("INSERT INTO knowledgebase (id, parser_config) VALUES ('kb', ?)", tc.config)
			refusal := f.wantRefusal(f.run(), layoutVisionReferenceOnDecision, map[string]int{tc.id: 128, "b": 129})
			if len(refusal.Rows) != 1 || refusal.Rows[0].ID != tc.id {
				t.Fatalf("refused rows = %+v, want row %s", refusal.Rows, tc.id)
			}
		})
	}
}

// P24 E2 negative: the key naming a row without bit 128, an unknown id or a
// number no row has, and parser_configs that are no JSON object.
func TestModelTypeLayoutVisionReferenceElsewhereRenumbers(t *testing.T) {
	cases := map[string]string{
		"row without bit 128": `{"tenant_vision_retrieval_id": "c"}`,
		"unknown id":          `{"tenant_vision_retrieval_id": "zz"}`,
		"number":              `{"tenant_vision_retrieval_id": 12345}`,
		"array":               `["tenant_vision_retrieval_id", "a"]`,
		"malformed":           `{"tenant_vision_retrieval_id": "a"`,
		"trailing junk":       `{"tenant_vision_retrieval_id": "a"} x`,
	}
	for name, config := range cases {
		t.Run(name, func(t *testing.T) {
			f := newLayoutFixture(t, "INT", "")
			f.decisionSchema()
			f.row("a", 128)
			f.row("c", 1)
			f.exec("CREATE TABLE knowledgebase (id VARCHAR(32) PRIMARY KEY, parser_config TEXT)")
			f.exec("INSERT INTO knowledgebase (id, parser_config) VALUES ('kb', ?), ('kb-null', NULL)", config)
			if err := f.run(); err != nil {
				t.Fatal(err)
			}
			f.wantTypes(map[string]int{"a": 512, "c": 1})
			f.wantMarked()
		})
	}
}

// P25 E3: the fork's tenant.tenant_vision_retrieval_id column refuses.
func TestModelTypeLayoutForkSchemaInUpstreamDatabaseRefuses(t *testing.T) {
	f := newLayoutFixture(t, "INT", "")
	f.decisionSchema()
	f.row("a", 128)
	f.exec("CREATE TABLE tenant (id VARCHAR(32) PRIMARY KEY, tenant_vision_retrieval_id VARCHAR(32))")
	f.wantRefusal(f.run(), layoutForkSchemaInUpstream, map[string]int{"a": 128})
}

// P26 cell D: the lab's own fork tables do not refuse a lab-written database.
func TestModelTypeLayoutLabDatabaseWithForkTablesMarks(t *testing.T) {
	f := newLayoutFixture(t, "INT", "")
	f.labMarker()
	f.decisionSchema()
	f.row("a", 130)
	if err := f.db.AutoMigrate(&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	if err := f.run(); err != nil {
		t.Fatal(err)
	}
	f.wantTypes(map[string]int{"a": 130})
	f.wantMarked()
}

// P12 cell F: bit-128 rows without either origin fact refuse.
func TestModelTypeLayoutUndeterminedOriginRefuses(t *testing.T) {
	f := newLayoutFixture(t, "INT", "")
	f.row("a", 128)
	f.wantRefusal(f.run(), layoutOriginUndetermined, map[string]int{"a": 128})
}

// P14: a failed second update rolls back the first and writes no marker.
func TestModelTypeLayoutRenumberIsAtomic(t *testing.T) {
	f := newLayoutFixture(t, "INT", "CHECK (id <> 'b' OR model_type < 512)")
	f.decisionSchema()
	f.row("a", 128)
	f.row("b", 128)
	err := f.run()
	if err == nil {
		t.Fatal("the failing update did not fail the step")
	}
	var refusal *modelTypeLayoutRefusal
	if errors.As(err, &refusal) {
		t.Fatalf("err = %v, want the update error", err)
	}
	f.wantTypes(map[string]int{"a": 128, "b": 128})
	f.wantNoMarker()
}

// P15: a second run changes nothing, not even a vision row added later.
func TestModelTypeLayoutRunsOnce(t *testing.T) {
	f := newLayoutFixture(t, "INT", "")
	f.decisionSchema()
	f.row("a", 128)
	if err := f.run(); err != nil {
		t.Fatal(err)
	}
	f.row("z", 128)
	before := f.updateTimes()
	if err := f.run(); err != nil {
		t.Fatalf("second run: %v", err)
	}
	f.wantTypes(map[string]int{"a": 512, "z": 128})
	after := f.updateTimes()
	if after["a"] != before["a"] || after["z"] != before["z"] {
		t.Fatalf("update_time %v -> %v: the second run wrote", before, after)
	}
}

// P16 cell D: S1 is the row's presence, whatever its value.
func TestModelTypeLayoutLabMarkerByNameOnly(t *testing.T) {
	f := newLayoutFixture(t, "INT", "")
	f.setting(forkSettingsBackfillMarker, "an-older-gate")
	f.decisionSchema()
	f.row("a", 130)
	if err := f.run(); err != nil {
		t.Fatal(err)
	}
	f.wantTypes(map[string]int{"a": 130})
	f.wantMarked()
}

// P18 cell D on a pre-D15 lab schema: no tenant_decision_id anywhere.
func TestModelTypeLayoutLabDatabaseWithoutDecisionColumnsMarks(t *testing.T) {
	f := newLayoutFixture(t, "INT", "")
	f.labMarker()
	f.exec("CREATE TABLE user_tenant (id VARCHAR(32) PRIMARY KEY)")
	f.exec("CREATE TABLE dialog (id VARCHAR(32) PRIMARY KEY)")
	f.exec("CREATE TABLE tenant (id VARCHAR(32) PRIMARY KEY)")
	f.row("a", 130)
	if err := f.run(); err != nil {
		t.Fatal(err)
	}
	f.wantTypes(map[string]int{"a": 130})
	f.wantMarked()
}

// P19 cell E on upstream's 5a6b09406 schema: the defaults on tenant,
// user_tenant without a decision column.
func TestModelTypeLayoutUpstreamSchemaBeforeTheDefaultMoveRenumbers(t *testing.T) {
	f := newLayoutFixture(t, "INT", "")
	f.decisionSchema()
	f.exec("CREATE TABLE tenant (id VARCHAR(32) PRIMARY KEY, decision_id VARCHAR(256), tenant_decision_id VARCHAR(32))")
	f.exec("CREATE TABLE user_tenant (id VARCHAR(32) PRIMARY KEY)")
	f.exec("INSERT INTO tenant (id, tenant_decision_id) VALUES ('t1', 'a')")
	f.row("a", 128)
	f.row("b", 129)
	if err := f.run(); err != nil {
		t.Fatal(err)
	}
	f.wantTypes(map[string]int{"a": 512, "b": 513})
	f.wantMarked()
}

// Column probes match the column's exact name: dialog with only
// tenant_decision_id is no decision schema (cell F, not E).
func TestModelTypeLayoutProbesColumnsByExactName(t *testing.T) {
	f := newLayoutFixture(t, "INT", "")
	f.exec("CREATE TABLE dialog (id VARCHAR(32) PRIMARY KEY, tenant_decision_id VARCHAR(32))")
	f.row("a", 128)
	f.wantRefusal(f.run(), layoutOriginUndetermined, map[string]int{"a": 128})
}

// The step probes the catalogue only through layoutCatalog. GORM's own
// probes swallow errors (Migrator.HasTable, MySQL CurrentDatabase and
// ColumnTypes) or panic on a bare table name on MySQL (generic HasColumn),
// and the unit tier cannot reproduce the MySQL behaviour, so the file must not
// call any of them.
func TestModelTypeLayoutProbesOnlyThroughTheCatalog(t *testing.T) {
	file, err := parser.ParseFile(token.NewFileSet(), "model_type_layout_migration.go", nil, 0)
	if err != nil {
		t.Fatal(err)
	}
	forbidden := map[string]bool{"HasTable": true, "HasColumn": true, "ColumnTypes": true, "CurrentDatabase": true, "Migrator": true}
	ast.Inspect(file, func(node ast.Node) bool {
		if call, ok := node.(*ast.CallExpr); ok {
			if selector, ok := call.Fun.(*ast.SelectorExpr); ok && forbidden[selector.Sel.Name] {
				t.Errorf("model_type_layout_migration.go calls %s.%s; probe through layoutCatalog",
					fmt.Sprint(selector.X), selector.Sel.Name)
			}
		}
		return true
	})
}

// failCatalogProbe makes every catalogue probe (Raw ... Rows) whose bound
// arguments name target fail, as a lost connection or a refused metadata
// query would. Other queries run. The returned func removes the failure, so
// the checks after the run read the database for real.
func failCatalogProbe(t *testing.T, db *gorm.DB, target string) func() {
	t.Helper()
	name := "u8_fail_probe_" + target
	if err := db.Callback().Row().Before("gorm:row").Register(name, func(tx *gorm.DB) {
		for _, v := range tx.Statement.Vars {
			if s, ok := v.(string); ok && s == target {
				_ = tx.AddError(fmt.Errorf("injected probe failure on %s", target))
				return
			}
		}
	}); err != nil {
		t.Fatal(err)
	}
	return func() {
		if err := db.Callback().Row().Remove(name); err != nil {
			t.Fatal(err)
		}
	}
}

// F1 (code review r1): a failed catalogue probe fails the step with nothing
// written. Each target is a probe whose swallowed failure would change the
// cell: fork_dataset_profile (E1 bypassed, renumber), tenant_model (no rows,
// cell C marks), dialog (no S2, cell F), system_settings (S1 and S3 unseen).
func TestModelTypeLayoutFailedProbeFailsTheStep(t *testing.T) {
	for _, target := range []string{"fork_dataset_profile", "tenant_model", "dialog", "system_settings"} {
		t.Run(target, func(t *testing.T) {
			f := newLayoutFixture(t, "INT", "")
			f.decisionSchema()
			f.row("a", 128)
			if err := ensureMigrationVersionTable(t.Context(), f.db); err != nil {
				t.Fatal(err)
			}
			restore := failCatalogProbe(t, f.db, target)
			err := f.run()
			restore()
			var refusal *modelTypeLayoutRefusal
			if err == nil || errors.As(err, &refusal) || !strings.Contains(err.Error(), "injected probe failure") {
				t.Fatalf("err = %v, want the probe failure", err)
			}
			f.wantTypes(map[string]int{"a": 128})
			f.wantNoMarker()
		})
	}
}

// F1: on a closed pool every read fails; the read reports it instead of an
// empty origin.
func TestModelTypeLayoutReadOnAClosedPoolFails(t *testing.T) {
	f := newLayoutFixture(t, "INT", "")
	sqlDB, err := f.db.DB()
	if err != nil {
		t.Fatal(err)
	}
	_ = sqlDB.Close()
	if _, err := readModelTypeLayoutState(t.Context(), f.db); err == nil {
		t.Fatal("the read on a closed pool returned no error")
	}
}

// F2 (code review r1, §4.2): a present marker ends the read, so a later read
// failure neither blocks a decided database nor hides an unknown marker.
func TestModelTypeLayoutMarkerEndsTheRead(t *testing.T) {
	cases := []struct {
		name, value string
		code        string
	}{{"known", modelTypeLayoutValue, ""}, {"unknown", "something-else", layoutMarkerUnknown}}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			f := newLayoutFixture(t, "INT", "")
			f.decisionSchema()
			f.row("a", 128)
			f.setting(modelTypeLayoutMarker, tc.value)
			restoreModels := failCatalogProbe(t, f.db, "tenant_model")
			restoreDialog := failCatalogProbe(t, f.db, "dialog")
			err := f.run()
			restoreModels()
			restoreDialog()
			if tc.code == "" {
				if err != nil {
					t.Fatalf("decided database: err = %v, want nil", err)
				}
			} else {
				var refusal *modelTypeLayoutRefusal
				if !errors.As(err, &refusal) || refusal.Code != tc.code {
					t.Fatalf("err = %v, want refusal %s", err, tc.code)
				}
			}
			f.wantTypes(map[string]int{"a": 128})
		})
	}
}
