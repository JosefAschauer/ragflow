//go:build integration

package dao

import (
	"context"
	"database/sql"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"strconv"
	"testing"
	"time"

	mysqldriver "github.com/go-sql-driver/mysql"

	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/server"
)

// TestInitDBMigrateWaitsForTheMigrateLockOnMySQL pins WP17 Must-keep 3's
// wiring: InitDB(ctx, true), the --migrate entry, migrates only under the
// database's migrate lock, and the migrate runs while that lock is held.
//
//  1. Another session holds GET_LOCK(migrateLockName(db)). InitDB, pointed at
//     the test's throwaway database through server.Init, waits for that lock
//     (performance_schema.metadata_locks PENDING on the lock's name, or a
//     process-list "User lock" wait in this database), does not return and
//     creates no table.
//  2. A third session holds the knowledgebase table (LOCK TABLES ... WRITE,
//     the table pre-created). After the first session releases the migrate
//     lock, InitDB's migrate stops on that table's metadata lock; at that
//     point the migrate lock must be held (IS_USED_LOCK not NULL). A migrate
//     that runs after the lock was given back is caught here, without timing.
//  3. After UNLOCK TABLES, InitDB migrates and returns.
//
// The lock itself is pinned by migrate_lock_mysql_integration_test.go.
func TestInitDBMigrateWaitsForTheMigrateLockOnMySQL(t *testing.T) {
	db := mysqltest.Open(t, "wp17_initdb_lock_it", "")
	database := db.Migrator().CurrentDatabase()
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

	// InitDB loads conf/models relative to the working directory, the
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
	previousDB := DB
	t.Cleanup(func() {
		if DB != nil && DB != previousDB {
			if pool, err := DB.DB(); err == nil {
				_ = pool.Close()
			}
		}
		DB = previousDB
	})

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
	name := migrateLockName(database)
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
	var initErr error
	// Registered after the restores, so it runs first: it frees InitDB (whose
	// GET_LOCK waits up to 30 minutes and whose migrate waits on the table) and
	// waits for it to return before the configuration and dao.DB are restored.
	t.Cleanup(func() {
		release()
		unlock()
		cancel()
		select {
		case <-done:
		case <-time.After(2 * time.Minute):
			t.Error("InitDB did not return after the cleanup freed its locks")
		}
		_ = holder.Close()
		_ = tableHolder.Close()
	})

	go func() {
		defer close(done)
		initErr = InitDB(ctx, true)
	}()

	// Step 1: InitDB waits for the migrate lock.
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
			t.Logf("InitDB waits for %s (metadata_locks PENDING %d, process list 'User lock' %d)", name, pending, userLock)
			break
		}
		select {
		case <-done:
			t.Fatalf("InitDB(ctx, true) returned (err %v) while another session held the migrate lock %s; want it to wait for it", initErr, name)
		default:
		}
		if time.Now().After(deadline) {
			mysqltest.DumpLockState(t, db)
			t.Fatalf("InitDB(ctx, true) is not waiting for the migrate lock %s", name)
		}
	}
	var tables []string
	if err := db.Raw("SHOW TABLES").Scan(&tables).Error; err != nil {
		t.Fatal(err)
	}
	select {
	case <-done:
		t.Fatalf("InitDB(ctx, true) returned (err %v) while another session held the migrate lock", initErr)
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
			t.Fatalf("InitDB(ctx, true) returned (err %v) without waiting for the held knowledgebase table", initErr)
		default:
		}
		if time.Now().After(deadline) {
			mysqltest.DumpLockState(t, db)
			t.Fatal("InitDB's migrate is not waiting for the knowledgebase table")
		}
	}
	var owner sql.NullInt64
	if err := db.Raw("SELECT IS_USED_LOCK(?)", name).Row().Scan(&owner); err != nil {
		t.Fatal(err)
	}
	if !owner.Valid {
		t.Fatalf("InitDB's migrate runs (waiting for the knowledgebase table) while nobody holds the migrate lock %s; want it held by the migrating session", name)
	}

	// Step 3: the migrate completes.
	unlock()
	select {
	case <-done:
	case <-time.After(5 * time.Minute):
		t.Fatal("InitDB(ctx, true) did not finish after the locks were released")
	}
	if initErr != nil {
		t.Fatalf("InitDB(ctx, true) after the release: %v", initErr)
	}
	if !db.Migrator().HasTable("document") {
		t.Fatal("InitDB(ctx, true) returned without migrating (no document table)")
	}
}
