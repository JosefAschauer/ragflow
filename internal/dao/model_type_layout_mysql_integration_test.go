//go:build integration

package dao

import (
	"context"
	"errors"
	"fmt"
	"os"
	"runtime/debug"
	"strings"
	"testing"

	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"

	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

// MySQL pins of the model_type layout step (design
// docs/develop/audits/unit8_modeltype_20261117/design.md §7: P13a, P13b,
// P17, P21). They run through docker/go-lab-mysql-it.sh, one package per
// invocation (internal/dao/mysqltest).

// layoutCall runs fn and turns a panic into an error with its stack, so a
// panicking step fails the pin with a message instead of aborting the binary
// (and, inside a migrator goroutine, every other pin of the run).
func layoutCall(fn func() error) (err error) {
	defer func() {
		if r := recover(); r != nil {
			err = fmt.Errorf("panic: %v\n%s", r, debug.Stack())
		}
	}()
	return fn()
}

// migrateFreshDatabase runs the dao half of what migration.Migrate runs on a
// database without a version, in Migrate's order: the baseline
// (MigrateLegacy), then the lab hook's schema and data steps
// (MigrateForkSteps). The migrate lock and the version records are
// migration's and are pinned there (internal/migration).
func migrateFreshDatabase(ctx context.Context, db *gorm.DB) error {
	if err := MigrateLegacy(ctx, db); err != nil {
		return err
	}
	return MigrateForkSteps(ctx, db)
}

// layoutMySQL opens the test database twice: plain for fixtures and checks,
// and the migrate handle through newMigrationAwareDialector as InitDB opens
// it, with maxConns connections (the migrate lock needs two).
type layoutMySQL struct {
	t     *testing.T
	plain *gorm.DB
	dsn   string
}

func openLayoutMySQL(t *testing.T, database string) layoutMySQL {
	t.Helper()
	plain := mysqltest.Open(t, database, "&loc=Local")
	name := plain.Migrator().CurrentDatabase()
	if name == "" {
		t.Fatal("no database selected")
	}
	return layoutMySQL{t: t, plain: plain,
		dsn: os.Getenv("FORKQUERY_TEST_MYSQL_DSN") + name + "?charset=utf8mb4&parseTime=True&loc=Local"}
}

func (m layoutMySQL) migrateHandle(maxConns int) *gorm.DB {
	m.t.Helper()
	db, err := gorm.Open(newMigrationAwareDialector(m.dsn), &gorm.Config{TranslateError: true, Logger: logger.Default.LogMode(logger.Silent)})
	if err != nil {
		m.t.Fatal(err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		m.t.Fatal(err)
	}
	sqlDB.SetMaxOpenConns(maxConns)
	m.t.Cleanup(func() { _ = sqlDB.Close() })
	return db
}

func (m layoutMySQL) exec(sql string, args ...any) {
	m.t.Helper()
	if err := m.plain.Exec(sql, args...).Error; err != nil {
		m.t.Fatalf("%s: %v", sql, err)
	}
}

// upstreamShaped creates what an upstream Go database at the lab's version
// marker holds for the step: tenant_model, system_settings with the shared
// version marker (the version-gated model steps then skip), and, with
// decisionSchema, dialog with decision_id.
func (m layoutMySQL) upstreamShaped(decisionSchema bool) {
	m.t.Helper()
	if err := m.plain.AutoMigrate(&entity.TenantModel{}, &entity.SystemSettings{}); err != nil {
		m.t.Fatal(err)
	}
	m.exec("INSERT INTO system_settings (name, source, data_type, value) VALUES (?, 'migration', 'string', ?)",
		migrationDBVersionMarker, resourceUserIDMigrationTargetVersion)
	if decisionSchema {
		if err := m.plain.AutoMigrate(&entity.Chat{}); err != nil {
			m.t.Fatal(err)
		}
	}
}

func (m layoutMySQL) row(id string, modelType int) {
	m.t.Helper()
	updated := int64(1000)
	if err := m.plain.Create(&entity.TenantModel{ID: id, ModelName: "model-" + id, ProviderID: "p1", InstanceID: "i1",
		ModelType: modelType, BaseModel: entity.BaseModel{CreateTime: &updated, UpdateTime: &updated}}).Error; err != nil {
		m.t.Fatal(err)
	}
}

type layoutMySQLSnapshot struct {
	Types       map[string]int
	UpdateTimes map[string]int64
	Marker      string
	MarkerTime  int64
}

func (m layoutMySQL) snapshot() layoutMySQLSnapshot {
	m.t.Helper()
	var rows []entity.TenantModel
	if err := m.plain.Order("id").Find(&rows).Error; err != nil {
		m.t.Fatal(err)
	}
	s := layoutMySQLSnapshot{Types: map[string]int{}, UpdateTimes: map[string]int64{}}
	for _, row := range rows {
		s.Types[row.ID] = row.ModelType
		if row.UpdateTime != nil {
			s.UpdateTimes[row.ID] = *row.UpdateTime
		}
	}
	if m.plain.Migrator().HasTable(&entity.SystemSettings{}) {
		var settings []entity.SystemSettings
		if err := m.plain.Where("name = ?", modelTypeLayoutMarker).Find(&settings).Error; err != nil {
			m.t.Fatal(err)
		}
		if len(settings) > 0 {
			s.Marker = settings[0].Value
			if settings[0].UpdateTime != nil {
				s.MarkerTime = *settings[0].UpdateTime
			}
		}
	}
	return s
}

func (m layoutMySQL) wantTypes(want map[string]int) {
	m.t.Helper()
	got := m.snapshot().Types
	if len(got) != len(want) {
		m.t.Fatalf("tenant_model = %v, want %v", got, want)
	}
	for id, modelType := range want {
		if got[id] != modelType {
			m.t.Fatalf("tenant_model = %v, want %v", got, want)
		}
	}
}

// P13a: on an upstream-shaped database the step renumbers although the same
// run's backfill writes fork_settings.backfill afterwards.
func TestModelTypeLayoutRunsBeforeTheBackfillOnMySQL(t *testing.T) {
	m := openLayoutMySQL(t, "u8_layout_p13a_it")
	m.upstreamShaped(true)
	m.row("a", 128)
	m.row("c", 1)
	db := m.migrateHandle(2)
	if err := layoutCall(func() error { return migrateFreshDatabase(t.Context(), db) }); err != nil {
		t.Fatal(err)
	}
	m.wantTypes(map[string]int{"a": 512, "c": 1})
	if marker := m.snapshot().Marker; marker != modelTypeLayoutValue {
		t.Fatalf("marker = %q, want %q", marker, modelTypeLayoutValue)
	}
	if done, err := forkSettingsBackfilled(t.Context(), m.plain); err != nil || !done {
		t.Fatalf("the same run's backfill marker = %v, %v; want written", done, err)
	}
}

// P13b: without dialog.decision_id the step refuses (cell F) although the
// same run's AutoMigrate would add the column.
func TestModelTypeLayoutRunsBeforeAutoMigrateOnMySQL(t *testing.T) {
	m := openLayoutMySQL(t, "u8_layout_p13b_it")
	m.upstreamShaped(false)
	m.row("a", 128)
	db := m.migrateHandle(2)
	err := layoutCall(func() error { return migrateFreshDatabase(t.Context(), db) })
	var refusal *modelTypeLayoutRefusal
	if !errors.As(err, &refusal) || refusal.Code != layoutOriginUndetermined {
		t.Fatalf("err = %v, want refusal %s", err, layoutOriginUndetermined)
	}
	m.wantTypes(map[string]int{"a": 128})
	if s := m.snapshot(); s.Marker != "" {
		t.Fatalf("marker = %q written by a refused run", s.Marker)
	}
	if m.plain.Migrator().HasTable("dialog") {
		t.Fatal("the run went on past the refusal")
	}
}

// P17 (sequential, WP17 U3): the layout decision is made once. A fresh
// baseline interrupted after the layout step or after MigrateLegacy leaves
// the database unversioned with its layout already decided, so the next
// --migrate runs MigrateLegacy again; that re-run converts nothing and
// rewrites nothing. The row z, stored at 128 after the decision, is a lab
// vision-retrieval row. Interrupted after the layout step, the marker alone
// guards it: without the marker the re-run reads the database as
// upstream-written (no fork tables, no fork backfill marker yet) and moves z
// to 512 in cell C, or refuses on the renumbered row in cell E. Interrupted
// after MigrateLegacy, the fork tables the run created refuse it as well.
func TestModelTypeLayoutRerunBaselineDecidesOnceOnMySQL(t *testing.T) {
	cases := []struct {
		name  string
		rows  map[string]int
		after map[string]int
	}{
		{"cell C", map[string]int{"c": 1}, map[string]int{"c": 1}},
		{"cell E", map[string]int{"a": 128, "c": 1}, map[string]int{"a": 512, "c": 1}},
	}
	interruptions := []struct {
		name  string
		first func(context.Context, *gorm.DB) error
	}{
		{"after the layout step", migrateModelTypeLayout},
		{"after MigrateLegacy", MigrateLegacy},
	}
	for _, tc := range cases {
		for _, interrupted := range interruptions {
			t.Run(tc.name+" "+interrupted.name, func(t *testing.T) {
				m := openLayoutMySQL(t, "u8_layout_p17_it")
				m.upstreamShaped(true)
				for id, modelType := range tc.rows {
					m.row(id, modelType)
				}
				db := m.migrateHandle(2)
				if err := layoutCall(func() error { return interrupted.first(t.Context(), db) }); err != nil {
					t.Fatalf("first run: %v", err)
				}
				m.wantTypes(tc.after)
				m.row("z", 128)
				before := m.snapshot()
				if before.Marker != modelTypeLayoutValue {
					t.Fatalf("marker after the first run = %q, want %q", before.Marker, modelTypeLayoutValue)
				}
				if err := layoutCall(func() error { return MigrateLegacy(t.Context(), db) }); err != nil {
					t.Fatalf("re-run baseline: %v", err)
				}
				want := map[string]int{"z": 128}
				for id, modelType := range tc.after {
					want[id] = modelType
				}
				m.wantTypes(want)
				after := m.snapshot()
				for id, updated := range before.UpdateTimes {
					if after.UpdateTimes[id] != updated {
						t.Fatalf("the re-run wrote tenant_model %s: %+v -> %+v", id, before, after)
					}
				}
				if after.Marker != before.Marker || after.MarkerTime != before.MarkerTime {
					t.Fatalf("the re-run rewrote the marker: %+v -> %+v", before, after)
				}
			})
		}
	}
}

// P21: with system_settings missing, a failed second update leaves the first
// row and no marker: the table is created before the transaction, whose DDL
// would otherwise commit the first update on MySQL.
func TestModelTypeLayoutCreatesSettingsBeforeTheTransactionOnMySQL(t *testing.T) {
	m := openLayoutMySQL(t, "u8_layout_p21_it")
	if err := m.plain.AutoMigrate(&entity.TenantModel{}, &entity.Chat{}); err != nil {
		t.Fatal(err)
	}
	m.row("a", 128)
	m.row("b", 128)
	m.exec("ALTER TABLE tenant_model ADD CONSTRAINT u8_layout_p21 CHECK (id <> 'b' OR model_type < 512)")
	err := layoutCall(func() error { return migrateModelTypeLayout(t.Context(), m.migrateHandle(2)) })
	var refusal *modelTypeLayoutRefusal
	if err == nil || errors.As(err, &refusal) || !strings.Contains(err.Error(), "renumber tenant_model b") {
		t.Fatalf("err = %v, want the update error", err)
	}
	m.wantTypes(map[string]int{"a": 128, "b": 128})
	if s := m.snapshot(); s.Marker != "" {
		t.Fatalf("marker = %q written by a failed run", s.Marker)
	}
}

// The read's call shape on MySQL: every column probe of U1 takes a bare table
// name. GORM's generic HasColumn panicked on that (nil schema) and crashed
// --migrate; layoutTableHasColumn reads ColumnTypes instead. Each probe is
// reached here with the column present, and dialog with only
// tenant_decision_id must not read as S2.
func TestModelTypeLayoutReadsTheOriginOnMySQL(t *testing.T) {
	m := openLayoutMySQL(t, "u8_layout_read_it")
	if err := m.plain.AutoMigrate(&entity.TenantModel{}); err != nil {
		t.Fatal(err)
	}
	m.exec("CREATE TABLE dialog (id VARCHAR(32) PRIMARY KEY, decision_id VARCHAR(256), tenant_decision_id VARCHAR(32))")
	m.exec("CREATE TABLE user_tenant (id VARCHAR(32) PRIMARY KEY, tenant_decision_id VARCHAR(32))")
	m.exec("CREATE TABLE tenant (id VARCHAR(32) PRIMARY KEY, tenant_decision_id VARCHAR(32), tenant_vision_retrieval_id VARCHAR(32))")
	m.exec("CREATE TABLE knowledgebase (id VARCHAR(32) PRIMARY KEY, parser_config LONGTEXT)")
	m.row("a", 128)
	m.exec("INSERT INTO user_tenant (id, tenant_decision_id) VALUES ('u1', 'ref-ut')")
	m.exec("INSERT INTO dialog (id, tenant_decision_id) VALUES ('d1', 'ref-dialog')")
	m.exec("INSERT INTO tenant (id, tenant_decision_id) VALUES ('t1', 'ref-tenant')")
	m.exec(`INSERT INTO knowledgebase (id, parser_config) VALUES ('kb', '{"tenant_vision_retrieval_id": "a"}')`)
	var state modelTypeLayoutState
	if err := layoutCall(func() (err error) {
		state, err = readModelTypeLayoutState(t.Context(), m.migrateHandle(2))
		return err
	}); err != nil {
		t.Fatal(err)
	}
	if !state.DecisionSchema || !state.ForkTenantColumn || len(state.Rows) != 1 || !state.VisionRefs["a"] {
		t.Fatalf("state = %+v, want S2, E3 column, one row and the vision reference", state)
	}
	for _, ref := range []string{"ref-ut", "ref-dialog", "ref-tenant"} {
		if !state.DecisionRefs[ref] {
			t.Fatalf("decision references = %v, want %s", state.DecisionRefs, ref)
		}
	}

	m.exec("DROP TABLE dialog")
	m.exec("CREATE TABLE dialog (id VARCHAR(32) PRIMARY KEY, tenant_decision_id VARCHAR(32))")
	if err := layoutCall(func() (err error) {
		state, err = readModelTypeLayoutState(t.Context(), m.migrateHandle(2))
		return err
	}); err != nil {
		t.Fatal(err)
	}
	if state.DecisionSchema {
		t.Fatal("dialog with only tenant_decision_id reads as S2")
	}
}

// F1 (code review r1) on MySQL: a failed catalogue probe, the schema name
// read included, fails the step with nothing written. The failure is
// injected on the migrate handle only (a GORM row callback), so the checks
// read the database through the plain handle.
func TestModelTypeLayoutFailedProbeFailsTheStepOnMySQL(t *testing.T) {
	cases := []struct {
		name  string
		match func(tx *gorm.DB) bool
	}{
		{"fork_dataset_profile probe", func(tx *gorm.DB) bool {
			for _, v := range tx.Statement.Vars {
				if v == "fork_dataset_profile" {
					return true
				}
			}
			return false
		}},
		{"schema name read", func(tx *gorm.DB) bool { return strings.Contains(tx.Statement.SQL.String(), "DATABASE()") }},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			m := openLayoutMySQL(t, "u8_layout_probe_it")
			m.upstreamShaped(true)
			m.row("a", 128)
			db := m.migrateHandle(2)
			if err := db.Callback().Row().Before("gorm:row").Register("u8_fail_probe", func(tx *gorm.DB) {
				if tc.match(tx) {
					_ = tx.AddError(errors.New("injected probe failure"))
				}
			}); err != nil {
				t.Fatal(err)
			}
			err := layoutCall(func() error { return migrateModelTypeLayout(t.Context(), db) })
			var refusal *modelTypeLayoutRefusal
			if err == nil || errors.As(err, &refusal) || !strings.Contains(err.Error(), "injected probe failure") {
				t.Fatalf("err = %v, want the probe failure", err)
			}
			m.wantTypes(map[string]int{"a": 128})
			if s := m.snapshot(); s.Marker != "" {
				t.Fatalf("marker = %q written by a failed run", s.Marker)
			}
		})
	}
}

// F1 on MySQL: on a closed pool the read fails instead of returning an empty
// origin.
func TestModelTypeLayoutReadOnAClosedPoolFailsOnMySQL(t *testing.T) {
	m := openLayoutMySQL(t, "u8_layout_closed_it")
	m.upstreamShaped(true)
	db := m.migrateHandle(2)
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	_ = sqlDB.Close()
	if err := layoutCall(func() error {
		_, err := readModelTypeLayoutState(t.Context(), db)
		return err
	}); err == nil {
		t.Fatal("the read on a closed pool returned no error")
	}
}
