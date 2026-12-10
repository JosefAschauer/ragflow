//go:build integration

package dao

import (
	"os"
	"testing"

	"gorm.io/driver/mysql"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

// TestAddColumnAcceptsAColumnAddedAfterItsCheckOnMySQL pins
// addColumnIfNotExists' call site (review_f_e_fix finding 5): a concurrent
// migrator adds the column between columnExists and the ALTER, here a raw
// callback that runs the same ALTER on another connection just before
// addColumnIfNotExists' own, so the ALTER answers MySQL's 1060 and the call
// still succeeds. It runs on the MySQL server of FORKQUERY_TEST_MYSQL_DSN in
// its own database.
func TestAddColumnAcceptsAColumnAddedAfterItsCheckOnMySQL(t *testing.T) {
	if os.Getenv("FORKQUERY_TEST_MYSQL_DB") != "" {
		t.Skip("needs CREATE DATABASE on the server; FORKQUERY_TEST_MYSQL_DB grants one database only")
	}
	dsn := os.Getenv("FORKQUERY_TEST_MYSQL_DSN")
	if dsn == "" {
		t.Skip("FORKQUERY_TEST_MYSQL_DSN is not set")
	}
	const database = "forksettings_add_column_it"
	config := &gorm.Config{TranslateError: true, Logger: logger.Default.LogMode(logger.Silent)}
	server, err := gorm.Open(mysql.Open(dsn), config)
	if err != nil {
		t.Fatal(err)
	}
	serverDB, err := server.DB()
	if err != nil {
		t.Fatal(err)
	}
	// Registered before the DROP DATABASE cleanup, so it runs after it.
	t.Cleanup(func() { _ = serverDB.Close() })
	// A killed earlier run leaves the database behind.
	if err := server.Exec("DROP DATABASE IF EXISTS " + database).Error; err != nil {
		t.Fatal(err)
	}
	if err := server.Exec("CREATE DATABASE " + database).Error; err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { server.Exec("DROP DATABASE IF EXISTS " + database) })
	open := func() *gorm.DB {
		db, err := gorm.Open(mysql.Open(dsn+database+"?charset=utf8mb4&parseTime=True&loc=Local"), &gorm.Config{TranslateError: config.TranslateError, Logger: config.Logger})
		if err != nil {
			t.Fatal(err)
		}
		sqlDB, err := db.DB()
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { _ = sqlDB.Close() })
		return db
	}
	migrator, other := open(), open()
	ctx := t.Context()
	if err := other.Exec("CREATE TABLE add_column_it (id INT PRIMARY KEY)").Error; err != nil {
		t.Fatal(err)
	}
	const alter = "ALTER TABLE add_column_it ADD COLUMN parser_ids LONGTEXT NULL"
	raced := false
	if err := migrator.Callback().Raw().Before("gorm:raw").Register("test:concurrent_add_column", func(tx *gorm.DB) {
		if tx.Statement.SQL.String() == alter && !raced {
			raced = true
			if err := other.Exec(alter).Error; err != nil {
				t.Errorf("concurrent ALTER: %v", err)
			}
		}
	}); err != nil {
		t.Fatal(err)
	}
	if err := addColumnIfNotExists(ctx, migrator, "add_column_it", "parser_ids", "LONGTEXT NULL"); err != nil {
		t.Fatalf("addColumnIfNotExists after a concurrent add = %v; want nil", err)
	}
	if !raced {
		t.Fatal("the concurrent ALTER did not run between the check and the ALTER")
	}
	if exists, err := columnExists(ctx, other, "add_column_it", "parser_ids"); err != nil || !exists {
		t.Fatalf("column exists = %v, %v", exists, err)
	}
}
