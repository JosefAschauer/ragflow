//go:build integration

package migration

import (
	"context"
	"crypto/md5"
	"database/sql"
	"encoding/hex"
	"errors"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"strconv"
	"testing"
	"time"

	mysqldriver "github.com/go-sql-driver/mysql"
	"gorm.io/driver/mysql"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"

	"ragflow/internal/dao"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/server"
)

// migrateLockNameOf is the MySQL migrate lock name of database, computed here
// rather than read from mysqlMigrateLockName, so the tests pin the name too:
// "ragflow:migrate:" + the hex MD5 of the database name.
func migrateLockNameOf(database string) string {
	sum := md5.Sum([]byte(database))
	return "ragflow:migrate:" + hex.EncodeToString(sum[:])
}

// lockMySQL is the test database of one lock test: base is the handle
// mysqltest opened (fixtures and checks), and pool opens further pools on the
// same database, one per migrator.
type lockMySQL struct {
	t        *testing.T
	base     *gorm.DB
	database string
	dsn      string
}

func openLockMySQL(t *testing.T, database string) lockMySQL {
	t.Helper()
	base := mysqltest.Open(t, database, "&loc=Local")
	name := base.Migrator().CurrentDatabase()
	if name == "" {
		t.Fatal("no database selected")
	}
	return lockMySQL{t: t, base: base, database: name,
		dsn: os.Getenv("FORKQUERY_TEST_MYSQL_DSN") + name + "?charset=utf8mb4&parseTime=True&loc=Local"}
}

func (m lockMySQL) pool(maxConns int) *gorm.DB {
	m.t.Helper()
	db, err := gorm.Open(mysql.Open(m.dsn), &gorm.Config{TranslateError: true, Logger: logger.Default.LogMode(logger.Silent)})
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

// holder returns the connection id that holds the migrate lock, or false.
func (m lockMySQL) holder() (int64, bool) {
	m.t.Helper()
	var holder sql.NullInt64
	if err := m.base.Raw("SELECT IS_USED_LOCK(?)", migrateLockNameOf(m.database)).Row().Scan(&holder); err != nil {
		m.t.Fatal(err)
	}
	return holder.Int64, holder.Valid
}

// TestConcurrentMigratesRunOneAfterTheOtherOnMySQL pins G1-b (WP17
// Must-keep 3, L18) on the merged lock: while migrator A holds the database's
// migrate lock, migrator B waits in GET_LOCK and does not run; it runs after A
// returns. A migrator with a one-second timeout answers errMigrateLockTimeout
// without running. A one-connection pool still migrates (the pool is raised
// for the lock session and restored). Afterwards nobody holds the lock.
func TestConcurrentMigratesRunOneAfterTheOtherOnMySQL(t *testing.T) {
	m := openLockMySQL(t, "wp17_migration_lock_it")
	ctx := t.Context()
	const wait = 5 * time.Minute

	aLocked, releaseA := make(chan struct{}), make(chan struct{})
	aErr := make(chan error, 1)
	go func() {
		aErr <- withMigrationLock(ctx, m.pool(2), func(context.Context, *gorm.DB) error {
			close(aLocked)
			<-releaseA
			return nil
		})
	}()
	select {
	case <-aLocked:
	case err := <-aErr:
		t.Fatalf("migrator A ended before taking the lock: %v", err)
	case <-time.After(wait):
		t.Fatal("timed out waiting for A to take the lock")
	}
	if _, held := m.holder(); !held {
		t.Fatalf("A runs but nobody holds %s", migrateLockNameOf(m.database))
	}

	bEntered := make(chan struct{})
	bErr := make(chan error, 1)
	go func() {
		bErr <- withMigrationLock(ctx, m.pool(2), func(context.Context, *gorm.DB) error {
			close(bEntered)
			return nil
		})
	}()
	waiting := func() int64 {
		var n int64
		if err := m.base.Raw("SELECT COUNT(*) FROM information_schema.PROCESSLIST WHERE DB = ? AND INFO LIKE 'SELECT GET_LOCK%'",
			m.database).Row().Scan(&n); err != nil {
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
			mysqltest.DumpLockState(t, m.base)
			t.Fatal("migrator B is not waiting in GET_LOCK")
		}
	}

	ranC := false
	err := withMySQLMigrationLock(ctx, m.pool(2), time.Second, func(context.Context, *gorm.DB) error {
		ranC = true
		return nil
	})
	if !errors.Is(err, errMigrateLockTimeout) || ranC {
		t.Fatalf("a migrator that waited past its timeout: err = %v, ran = %v; want errMigrateLockTimeout, not run", err, ranC)
	}
	select {
	case <-bEntered:
		t.Fatal("migrator B ran while A held the migrate lock")
	default:
	}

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
		t.Fatal("migrator B did not finish after A released the lock")
	}
	select {
	case <-bEntered:
	default:
		t.Fatal("migrator B did not run")
	}

	single := m.pool(1)
	ranSingle := false
	if err := withMigrationLock(ctx, single, func(context.Context, *gorm.DB) error {
		ranSingle = true
		return nil
	}); err != nil || !ranSingle {
		t.Fatalf("one-connection pool: err = %v, ran = %v; want it to migrate", err, ranSingle)
	}
	if pool, err := single.DB(); err != nil || pool.Stats().MaxOpenConnections != 1 {
		t.Fatalf("one-connection pool after the migrate: %v, %v; want its limit restored to 1", pool.Stats().MaxOpenConnections, err)
	}
	if holder, held := m.holder(); held {
		t.Fatalf("the migrate lock is still held by connection %d", holder)
	}
}

// killLockHolder kills the session that holds the migrate lock.
func (m lockMySQL) killLockHolder() error {
	holder, held := m.holder()
	if !held {
		return errors.New("nobody holds the migrate lock")
	}
	return m.base.Exec("KILL CONNECTION ?", holder).Error
}

// TestMigrateStopsWhenItsLockSessionDies pins G1-b's loss watcher:
// the migrate runs on the pool, so a killed lock session must stop it (its
// context is cancelled and the lock answers errMigrateLockLost) before another
// migrator could take the freed lock.
func TestMigrateStopsWhenItsLockSessionDies(t *testing.T) {
	m := openLockMySQL(t, "wp17_migration_lock_lost_it")
	previous := migrateLockCheckInterval
	migrateLockCheckInterval = 50 * time.Millisecond
	t.Cleanup(func() { migrateLockCheckInterval = previous })

	err := withMigrationLock(t.Context(), m.pool(2), func(ctx context.Context, _ *gorm.DB) error {
		if err := m.killLockHolder(); err != nil {
			return err
		}
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(30 * time.Second):
			return errors.New("the migrate went on after its lock session died")
		}
	})
	if !errors.Is(err, errMigrateLockLost) || !errors.Is(err, context.Canceled) {
		t.Fatalf("err = %v; want errMigrateLockLost and the cancelled migrate", err)
	}
}

// TestMigrationAppliesNoStepAfterItsLockIsLostOnMySQL pins G1-b (astra A8):
// the lock's watched context reaches every step and the version record. Step
// 1 loses the lock and, ignoring its context, finishes; its version is then
// not recorded and step 2 never runs, as Migrate composes them (migrate under
// withMigrationLock).
func TestMigrationAppliesNoStepAfterItsLockIsLostOnMySQL(t *testing.T) {
	m := openLockMySQL(t, "wp17_migration_next_step_it")
	previous := migrateLockCheckInterval
	migrateLockCheckInterval = 50 * time.Millisecond
	t.Cleanup(func() { migrateLockCheckInterval = previous })

	secondRuns := 0
	ordered := []migrationStep{
		{id: 1, summary: "Loses the lock", apply: func(ctx context.Context, _ *gorm.DB) error {
			if err := m.killLockHolder(); err != nil {
				return err
			}
			select {
			case <-ctx.Done():
			case <-time.After(30 * time.Second):
			}
			return nil
		}},
		{id: 2, summary: "After the loss", apply: func(context.Context, *gorm.DB) error {
			secondRuns++
			return nil
		}},
	}
	baseline := func(context.Context, *gorm.DB) error { return nil }
	err := withMigrationLock(t.Context(), m.pool(2), func(ctx context.Context, locked *gorm.DB) error {
		return migrate(ctx, locked, baseline, ordered)
	})
	if !errors.Is(err, errMigrateLockLost) {
		t.Fatalf("err = %v; want errMigrateLockLost", err)
	}
	var versions []int
	if err := m.base.Model(&entity.DatabaseVersion{}).Order("id").Pluck("id", &versions).Error; err != nil {
		t.Fatal(err)
	}
	if secondRuns != 0 || len(versions) != 1 || versions[0] != baselineVersion {
		t.Fatalf("after the lost lock: step 2 ran %d times, versions %v; want no run and only the baseline", secondRuns, versions)
	}
}

// TestMigrateWaitsForTheMigrateLockOnMySQL pins WP17 Must-keep 3's wiring
// (P-M6c, re-targeted from InitDB(ctx, true) to migration.Migrate on the
// handle InitDB opens): Migrate migrates only under the database's migrate
// lock, and the migrate runs while that lock is held.
//
//  1. Another session holds GET_LOCK on the database's lock name. Migrate
//     waits for it (performance_schema.metadata_locks PENDING on the name, or
//     a process-list "User lock" wait in this database), does not return and
//     creates no table.
//  2. A third session holds the knowledgebase table (LOCK TABLES ... WRITE,
//     the table pre-created). After the first session releases the migrate
//     lock, the migrate stops on that table's metadata lock; at that point the
//     migrate lock must be held (IS_USED_LOCK not NULL). A migrate that runs
//     after the lock was given back is caught here, without timing.
//  3. After UNLOCK TABLES, Migrate finishes.
//
// That runServer --migrate calls Migrate is pinned in cmd.
func TestMigrateWaitsForTheMigrateLockOnMySQL(t *testing.T) {
	m := openLockMySQL(t, "wp17_migrate_lock_wiring_it")
	db, database := m.base, m.database
	// The table the migrate is held on in step 2.
	if err := db.AutoMigrate(&entity.Knowledgebase{}); err != nil {
		t.Fatal(err)
	}
	dsn, err := mysqldriver.ParseDSN(os.Getenv("FORKQUERY_TEST_MYSQL_DSN"))
	if err != nil {
		t.Fatal(err)
	}
	host, portText, err := net.SplitHostPort(dsn.Addr)
	if err != nil {
		t.Fatal(err)
	}
	port, err := strconv.Atoi(portText)
	if err != nil {
		t.Fatal(err)
	}

	// The migrate loads conf/models relative to the working directory, the
	// repository root of a server.
	t.Chdir("../..")
	// InitDB reads the global configuration: point it at this database only.
	t.Cleanup(server.SaveConfig())
	conf := filepath.Join(t.TempDir(), "service_conf.yaml")
	body := fmt.Sprintf("general:\n  database: mysql\nmysql:\n  name: %q\n  user: %q\n  password: %q\n  host: %q\n  port: %d\n  max_connections: 4\n  stale_timeout: 60\n  charset: utf8mb4\n",
		database, dsn.User, dsn.Passwd, host, port)
	if err := os.WriteFile(conf, []byte(body), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := server.Init(conf); err != nil {
		t.Fatalf("server.Init: %v", err)
	}
	cfg := server.GetConfig()
	if got := cfg.GetMySQLConfig(); cfg.DatabaseType() != "mysql" || got.DatabaseName != database || got.Host != host ||
		got.Port != port || got.User != dsn.User {
		t.Fatalf("refusing to migrate: configuration %s %s@%s:%d/%s is not the test database %s@%s:%d/%s",
			cfg.DatabaseType(), got.User, got.Host, got.Port, got.DatabaseName, dsn.User, host, port, database)
	}
	previousDB := dao.DB
	t.Cleanup(func() {
		if dao.DB != nil && dao.DB != previousDB {
			if pool, err := dao.DB.DB(); err == nil {
				_ = pool.Close()
			}
		}
		dao.DB = previousDB
	})
	if err := dao.InitDB(); err != nil {
		t.Fatalf("dao.InitDB: %v", err)
	}

	pool, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	bg := context.Background()
	holder, err := pool.Conn(bg)
	if err != nil {
		t.Fatal(err)
	}
	tableHolder, err := pool.Conn(bg)
	if err != nil {
		t.Fatal(err)
	}
	name := migrateLockNameOf(database)
	var acquired sql.NullInt64
	if err := holder.QueryRowContext(bg, "SELECT GET_LOCK(?, 0)", name).Scan(&acquired); err != nil || acquired.Int64 != 1 {
		t.Fatalf("holder GET_LOCK(%s) = %v, %v", name, acquired, err)
	}
	if _, err := tableHolder.ExecContext(bg, "LOCK TABLES knowledgebase WRITE"); err != nil {
		t.Fatalf("LOCK TABLES: %v", err)
	}
	released, unlocked := false, false
	release := func() {
		if !released {
			released = true
			_, _ = holder.ExecContext(bg, "DO RELEASE_LOCK(?)", name)
		}
	}
	unlock := func() {
		if !unlocked {
			unlocked = true
			_, _ = tableHolder.ExecContext(bg, "UNLOCK TABLES")
		}
	}
	ctx, cancel := context.WithCancel(bg)
	done := make(chan struct{})
	var migrateErr error
	// Registered after the restores, so it runs first: it frees Migrate (whose
	// GET_LOCK waits up to 30 minutes and whose migrate waits on the table) and
	// waits for it to return before the configuration and dao.DB are restored.
	t.Cleanup(func() {
		release()
		unlock()
		cancel()
		select {
		case <-done:
		case <-time.After(2 * time.Minute):
			t.Error("Migrate did not return after the cleanup freed its locks")
		}
		_ = holder.Close()
		_ = tableHolder.Close()
	})

	go func() {
		defer close(done)
		migrateErr = Migrate(ctx, dao.DB)
	}()

	// Step 1: Migrate waits for the migrate lock.
	lockWaitQuery := `SELECT
		(SELECT COUNT(*) FROM performance_schema.metadata_locks
			WHERE OBJECT_TYPE = 'USER LEVEL LOCK' AND OBJECT_NAME = ? AND LOCK_STATUS = 'PENDING'),
		(SELECT COUNT(*) FROM information_schema.PROCESSLIST
			WHERE DB = ? AND ID <> CONNECTION_ID() AND STATE = 'User lock')`
	for deadline := time.Now().Add(30 * time.Second); ; time.Sleep(50 * time.Millisecond) {
		var pending, userLock int64
		if err := db.Raw(lockWaitQuery, name, database).Row().Scan(&pending, &userLock); err != nil {
			t.Fatal(err)
		}
		if pending+userLock > 0 {
			t.Logf("Migrate waits for %s (metadata_locks PENDING %d, process list 'User lock' %d)", name, pending, userLock)
			break
		}
		select {
		case <-done:
			t.Fatalf("Migrate returned (err %v) while another session held the migrate lock %s; want it to wait for it", migrateErr, name)
		default:
		}
		if time.Now().After(deadline) {
			mysqltest.DumpLockState(t, db)
			t.Fatalf("Migrate is not waiting for the migrate lock %s", name)
		}
	}
	var tables []string
	if err := db.Raw("SHOW TABLES").Scan(&tables).Error; err != nil {
		t.Fatal(err)
	}
	select {
	case <-done:
		t.Fatalf("Migrate returned (err %v) while another session held the migrate lock", migrateErr)
	default:
	}
	if len(tables) != 1 || tables[0] != "knowledgebase" {
		t.Fatalf("tables %v while the migrate lock is held elsewhere; want only the pre-created knowledgebase", tables)
	}

	// Step 2: the migrate, stopped on the knowledgebase table, holds the lock.
	release()
	tableWaitQuery := `SELECT COUNT(*) FROM performance_schema.metadata_locks
		WHERE OBJECT_TYPE = 'TABLE' AND OBJECT_SCHEMA = ? AND OBJECT_NAME = 'knowledgebase' AND LOCK_STATUS = 'PENDING'`
	for deadline := time.Now().Add(2 * time.Minute); ; time.Sleep(50 * time.Millisecond) {
		var pending int64
		if err := db.Raw(tableWaitQuery, database).Scan(&pending).Error; err != nil {
			t.Fatal(err)
		}
		if pending > 0 {
			break
		}
		select {
		case <-done:
			t.Fatalf("Migrate returned (err %v) without waiting for the held knowledgebase table", migrateErr)
		default:
		}
		if time.Now().After(deadline) {
			mysqltest.DumpLockState(t, db)
			t.Fatal("Migrate is not waiting for the knowledgebase table")
		}
	}
	if _, held := m.holder(); !held {
		t.Fatalf("the migrate runs (waiting for the knowledgebase table) while nobody holds the migrate lock %s; want it held by the migrating session", name)
	}

	// Step 3: the migrate completes.
	unlock()
	select {
	case <-done:
	case <-time.After(5 * time.Minute):
		t.Fatal("Migrate did not finish after the locks were released")
	}
	if migrateErr != nil {
		t.Fatalf("Migrate after the release: %v", migrateErr)
	}
	if !db.Migrator().HasTable("document") {
		t.Fatal("Migrate returned without migrating (no document table)")
	}
}
