// Package mysqltest opens the MySQL database of an integration test.
//
// FORKQUERY_TEST_MYSQL_DSN is a server DSN ending in "/" (never the lab's
// application database). Without FORKQUERY_TEST_MYSQL_DB the test creates
// its own database by name and drops it afterwards; that needs CREATE on the
// server. With FORKQUERY_TEST_MYSQL_DB the test uses that one database (a
// throwaway database its user owns, no server-wide CREATE) and drops every
// table in it first, so each test starts from an empty schema.
package mysqltest

import (
	"fmt"
	"os"
	"strings"
	"testing"
	"time"

	"gorm.io/driver/mysql"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

// Open returns a database for the test, or skips it without
// FORKQUERY_TEST_MYSQL_DSN. params are extra DSN parameters, each starting
// with "&". Run one package at a time on a shared database (go test -p 1):
// every test drops every table of it.
func Open(t testing.TB, database, params string) *gorm.DB {
	t.Helper()
	dsn := os.Getenv("FORKQUERY_TEST_MYSQL_DSN")
	if dsn == "" {
		t.Skip("FORKQUERY_TEST_MYSQL_DSN is not set")
	}
	config := &gorm.Config{TranslateError: true, Logger: logger.Default.LogMode(logger.Silent)}
	if shared := os.Getenv("FORKQUERY_TEST_MYSQL_DB"); shared != "" {
		db, err := gorm.Open(mysql.Open(dsn+shared+"?charset=utf8mb4&parseTime=True"+params), config)
		if err != nil {
			t.Fatal(err)
		}
		// One session: FOREIGN_KEY_CHECKS is a session variable.
		if err := db.Connection(func(conn *gorm.DB) error {
			var tables []string
			if err := conn.Raw("SHOW TABLES").Scan(&tables).Error; err != nil {
				return err
			}
			if err := conn.Exec("SET FOREIGN_KEY_CHECKS = 0").Error; err != nil {
				return err
			}
			for _, table := range tables {
				if err := conn.Exec("DROP TABLE `" + table + "`").Error; err != nil {
					return err
				}
			}
			return conn.Exec("SET FOREIGN_KEY_CHECKS = 1").Error
		}); err != nil {
			t.Fatal(err)
		}
		closeOnCleanup(t, db)
		return db
	}
	server, err := gorm.Open(mysql.Open(dsn), config)
	if err != nil {
		t.Fatal(err)
	}
	if err := server.Exec("DROP DATABASE IF EXISTS " + database).Error; err != nil {
		t.Fatal(err)
	}
	if err := server.Exec("CREATE DATABASE " + database).Error; err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { server.Exec("DROP DATABASE IF EXISTS " + database) })
	db, err := gorm.Open(mysql.Open(dsn+database+"?charset=utf8mb4&parseTime=True"+params), config)
	if err != nil {
		t.Fatal(err)
	}
	closeOnCleanup(t, db)
	return db
}

func closeOnCleanup(t testing.TB, db *gorm.DB) {
	if sqlDB, err := db.DB(); err == nil {
		t.Cleanup(func() { _ = sqlDB.Close() })
	}
}

// SharedDatabase reports whether the run uses one throwaway database
// (FORKQUERY_TEST_MYSQL_DB) instead of creating databases per test.
func SharedDatabase() bool { return os.Getenv("FORKQUERY_TEST_MYSQL_DB") != "" }

// AwaitLockWait reports whether a statement of the test database waits for
// a lock before done closes or 20 s pass. information_schema.innodb_trx does
// not show the waiting transaction to a user without server-wide rights, so
// the probe reads performance_schema.data_lock_waits joined to data_locks of
// this database (the runner grants SELECT on both), and falls back to the
// process list: a statement of the test user on this database, other than
// the probe's own connection, executing with a state for at least a second.
// When it gives up while done is still open it logs the lock state.
func AwaitLockWait(t testing.TB, db *gorm.DB, done <-chan struct{}) bool {
	t.Helper()
	deadline := time.After(20 * time.Second)
	for {
		if lockWaitSeen(t, db) {
			return true
		}
		select {
		case <-done:
			return false
		case <-deadline:
			DumpLockState(t, db)
			return false
		case <-time.After(20 * time.Millisecond):
		}
	}
}

const (
	lockWaitsQuery = `SELECT COUNT(*) FROM performance_schema.data_lock_waits w
		JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID = w.REQUESTING_ENGINE_LOCK_ID
		WHERE l.OBJECT_SCHEMA = DATABASE()`
	blockedStatementQuery = `SELECT COUNT(*) FROM information_schema.PROCESSLIST
		WHERE USER = SUBSTRING_INDEX(CURRENT_USER(), '@', 1) AND ID <> CONNECTION_ID() AND DB = DATABASE()
		AND COMMAND IN ('Query', 'Execute') AND STATE <> '' AND TIME >= 1`
)

func lockWaitSeen(t testing.TB, db *gorm.DB) bool {
	t.Helper()
	var waits int64
	if err := db.Raw(lockWaitsQuery).Scan(&waits).Error; err == nil && waits > 0 {
		return true
	}
	var blocked int64
	if err := db.Raw(blockedStatementQuery).Scan(&blocked).Error; err != nil {
		t.Fatal(err)
	}
	return blocked > 0
}

// DumpLockState logs the probe session, the InnoDB transactions, the process
// list and, where the user may read them, the performance_schema lock tables.
// A query the user may not run is logged with its error.
func DumpLockState(t testing.TB, db *gorm.DB) {
	t.Helper()
	queries := []string{
		"SELECT CONNECTION_ID() AS connection_id, CURRENT_USER() AS current_user_name, @@transaction_isolation AS isolation, @@innodb_lock_wait_timeout AS lock_wait_timeout",
		"SELECT trx_id, trx_state, trx_started, trx_wait_started, trx_mysql_thread_id, trx_operation_state, trx_tables_in_use, trx_tables_locked, trx_lock_structs, trx_rows_locked, trx_isolation_level, trx_query FROM information_schema.innodb_trx",
		"SHOW FULL PROCESSLIST",
		"SELECT OBJECT_TYPE, OBJECT_SCHEMA, OBJECT_NAME, LOCK_TYPE, LOCK_DURATION, LOCK_STATUS, OWNER_THREAD_ID FROM performance_schema.metadata_locks WHERE OBJECT_SCHEMA = DATABASE()",
		"SELECT ENGINE_TRANSACTION_ID, THREAD_ID, OBJECT_NAME, INDEX_NAME, LOCK_TYPE, LOCK_MODE, LOCK_STATUS, LOCK_DATA FROM performance_schema.data_locks",
		"SELECT REQUESTING_ENGINE_TRANSACTION_ID, BLOCKING_ENGINE_TRANSACTION_ID FROM performance_schema.data_lock_waits",
	}
	for _, query := range queries {
		rows, err := db.Raw(query).Rows()
		if err != nil {
			t.Logf("lock state: %s: %v", query, err)
			continue
		}
		columns, _ := rows.Columns()
		t.Logf("lock state: %s", query)
		for rows.Next() {
			values := make([]any, len(columns))
			pointers := make([]any, len(columns))
			for i := range values {
				pointers[i] = &values[i]
			}
			if err := rows.Scan(pointers...); err != nil {
				t.Logf("  scan: %v", err)
				break
			}
			fields := make([]string, len(columns))
			for i, column := range columns {
				value := values[i]
				if b, ok := value.([]byte); ok {
					value = string(b)
				}
				fields[i] = fmt.Sprintf("%s=%v", column, value)
			}
			t.Logf("  %s", strings.Join(fields, " "))
		}
		_ = rows.Close()
	}
}
