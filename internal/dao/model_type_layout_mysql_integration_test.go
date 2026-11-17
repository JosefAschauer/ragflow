//go:build integration

package dao

import (
	"errors"
	"os"
	"testing"
	"time"

	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"

	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

// MySQL pins of the model_type layout step (design
// docs/develop/audits/unit8_modeltype_20261117/design.md §7: P13a, P13b,
// P17, P21). They run through docker/go-lab-mysql-it.sh, one package per
// invocation (internal/dao/mysqltest).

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
	if err := withMigrateLock(t.Context(), db, migrateLockTimeout, func(conn *gorm.DB) error {
		return migrateSchema(t.Context(), conn)
	}); err != nil {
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
	err := withMigrateLock(t.Context(), db, migrateLockTimeout, func(conn *gorm.DB) error {
		return migrateSchema(t.Context(), conn)
	})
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
	err := migrateModelTypeLayout(t.Context(), m.migrateHandle(2))
	var refusal *modelTypeLayoutRefusal
	if err == nil || errors.As(err, &refusal) {
		t.Fatalf("err = %v, want the update error", err)
	}
	m.wantTypes(map[string]int{"a": 128, "b": 128})
	if s := m.snapshot(); s.Marker != "" {
		t.Fatalf("marker = %q written by a failed run", s.Marker)
	}
}

// P17: two migrators under the migrate lock, cell E and cell D. The second
// waits in GET_LOCK, then finds the marker and changes nothing.
func TestModelTypeLayoutConcurrentMigratesDecideOnceOnMySQL(t *testing.T) {
	cases := []struct {
		name      string
		labMarker bool
		rows      map[string]int
		want      map[string]int
	}{
		{"cell E", false, map[string]int{"a": 128, "c": 1}, map[string]int{"a": 512, "c": 1}},
		{"cell D", true, map[string]int{"a": 130, "c": 1}, map[string]int{"a": 130, "c": 1}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			m := openLayoutMySQL(t, "u8_layout_p17_it")
			m.upstreamShaped(true)
			if tc.labMarker {
				m.exec("INSERT INTO system_settings (name, source, data_type, value) VALUES (?, 'migration', 'string', ?)",
					forkSettingsBackfillMarker, forkSettingsBackfillVersion)
			}
			for id, modelType := range tc.rows {
				m.row(id, modelType)
			}
			dbA, dbB := m.migrateHandle(2), m.migrateHandle(2)
			ctx := t.Context()

			const wait = 5 * time.Minute
			aLocked, proceedA, aMigrated, releaseA := make(chan struct{}), make(chan struct{}), make(chan struct{}), make(chan struct{})
			aErr := make(chan error, 1)
			go func() {
				aErr <- withMigrateLock(ctx, dbA, migrateLockTimeout, func(conn *gorm.DB) error {
					close(aLocked)
					<-proceedA
					if err := migrateSchema(ctx, conn); err != nil {
						return err
					}
					close(aMigrated)
					<-releaseA
					return nil
				})
			}()
			await := func(ch <-chan struct{}, what string) {
				t.Helper()
				select {
				case <-ch:
				case err := <-aErr:
					t.Fatalf("migrator A ended before %s: %v", what, err)
				case <-time.After(wait):
					t.Fatalf("timed out waiting for %s", what)
				}
			}
			await(aLocked, "A to take the lock")

			bEntered := make(chan struct{})
			bErr := make(chan error, 1)
			go func() {
				bErr <- withMigrateLock(ctx, dbB, migrateLockTimeout, func(conn *gorm.DB) error {
					close(bEntered)
					return migrateSchema(ctx, conn)
				})
			}()
			database := m.plain.Migrator().CurrentDatabase()
			waiting := func() int64 {
				var n int64
				if err := m.plain.Raw("SELECT COUNT(*) FROM information_schema.PROCESSLIST WHERE DB = ? AND INFO LIKE 'SELECT GET_LOCK%'",
					database).Row().Scan(&n); err != nil {
					t.Fatal(err)
				}
				return n
			}
			for deadline := time.Now().Add(30 * time.Second); waiting() != 1; time.Sleep(100 * time.Millisecond) {
				select {
				case <-bEntered:
					t.Fatal("migrator B ran while A held the migrate lock")
				case err := <-bErr:
					t.Fatalf("migrator B ended while A held the migrate lock: %v", err)
				default:
				}
				if time.Now().After(deadline) {
					t.Fatal("migrator B is not waiting for the migrate lock")
				}
			}
			close(proceedA)
			await(aMigrated, "A to migrate")
			afterA := m.snapshot()
			if afterA.Marker != modelTypeLayoutValue {
				t.Fatalf("marker after A = %q, want %q", afterA.Marker, modelTypeLayoutValue)
			}
			m.wantTypes(tc.want)
			close(releaseA)
			if err := <-aErr; err != nil {
				t.Fatalf("migrator A: %v", err)
			}
			select {
			case err := <-bErr:
				if err != nil {
					t.Fatalf("migrator B: %v", err)
				}
			case <-time.After(wait):
				t.Fatal("timed out waiting for migrator B")
			}
			afterB := m.snapshot()
			for id, updated := range afterA.UpdateTimes {
				if afterB.UpdateTimes[id] != updated || afterB.Types[id] != afterA.Types[id] {
					t.Fatalf("migrator B changed tenant_model %s: %+v -> %+v", id, afterA, afterB)
				}
			}
			if afterB.Marker != afterA.Marker || afterB.MarkerTime != afterA.MarkerTime {
				t.Fatalf("migrator B rewrote the marker: %+v -> %+v", afterA, afterB)
			}
		})
	}
}
