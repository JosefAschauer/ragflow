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
	"os"
	"testing"

	"gorm.io/driver/mysql"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

// Open returns a database for the test, or skips it without
// FORKQUERY_TEST_MYSQL_DSN. params are extra DSN parameters, each starting
// with "&".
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
		var tables []string
		if err := db.Raw("SHOW TABLES").Scan(&tables).Error; err != nil {
			t.Fatal(err)
		}
		for _, table := range tables {
			if err := db.Exec("DROP TABLE `" + table + "`").Error; err != nil {
				t.Fatal(err)
			}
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
