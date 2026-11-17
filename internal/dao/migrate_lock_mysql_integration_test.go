//go:build integration

package dao

import (
	"context"
	"errors"
	"os"
	"testing"
	"time"

	"ragflow/internal/entity"

	"gorm.io/driver/mysql"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

// TestConcurrentMigratesRunOneAfterTheOtherOnMySQL pins review_round10
// finding 1: a --migrate started while another one holds the migrate lock
// waits in GET_LOCK, then runs and skips the backfill, so a config a server
// stored between the two (graphrag: {}, raptor: {} and llm_id "" as sent) and
// a dataset created then stay as stored. Each pool has two connections: the lock session holds one while the
// migrate runs on the pool (rc2's DropTable opens its own connection, so both
// group tables exist here). A third migrator with a one-second timeout answers
// errMigrateLockTimeout without running. It runs on the MySQL server of
// FORKQUERY_TEST_MYSQL_DSN (a server DSN ending in "/", never the lab's
// database) in its own database.
func TestConcurrentMigratesRunOneAfterTheOtherOnMySQL(t *testing.T) {
	if os.Getenv("FORKQUERY_TEST_MYSQL_DB") != "" {
		t.Skip("needs CREATE DATABASE on the server; FORKQUERY_TEST_MYSQL_DB grants one database only")
	}
	dsn := os.Getenv("FORKQUERY_TEST_MYSQL_DSN")
	if dsn == "" {
		t.Skip("FORKQUERY_TEST_MYSQL_DSN is not set")
	}
	const database = "forksettings_migrate_lock_it"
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
	open := func(maxConns int) *gorm.DB {
		db, err := gorm.Open(newMigrationAwareDialector(dsn+database+"?charset=utf8mb4&parseTime=True&loc=Local"), config)
		if err != nil {
			t.Fatal(err)
		}
		sqlDB, err := db.DB()
		if err != nil {
			t.Fatal(err)
		}
		sqlDB.SetMaxOpenConns(maxConns)
		t.Cleanup(func() { _ = sqlDB.Close() })
		return db
	}
	// Two connections each: the lock session holds one while the migrate uses the pool.
	dbA, dbB, observer := open(2), open(2), open(4)
	ctx := t.Context()

	if err := observer.AutoMigrate(&entity.Knowledgebase{}, &entity.Document{}, &entity.Tenant{}, &entity.UserTenant{},
		&entity.ForkDatasetProfile{}, &entity.ForkDocumentConfig{}); err != nil {
		t.Fatal(err)
	}
	// rc2's dropModelGroupTables runs GORM's DropTable, which opens a
	// connection of its own: the migrate under the lock must allow it.
	for _, ddl := range []string{"CREATE TABLE tenant_model_group (id VARCHAR(32) PRIMARY KEY)",
		"CREATE TABLE tenant_model_group_mapping (id VARCHAR(32) PRIMARY KEY)"} {
		if err := observer.Exec(ddl).Error; err != nil {
			t.Fatal(err)
		}
	}
	f := backfillFixture{db: observer}
	createForkSettingsTenant(t, observer)
	f.kb(t, "kb-1", "general", "tenant-1", `{}`)
	f.doc(t, "doc-1", "kb-1")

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
	waiting := func() int64 {
		var n int64
		if err := observer.Raw("SELECT COUNT(*) FROM information_schema.PROCESSLIST WHERE DB = ? AND INFO LIKE 'SELECT GET_LOCK%'",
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
			t.Fatal("migrator B is not waiting in GET_LOCK")
		}
	}

	ranC := false
	err = withMigrateLock(ctx, open(2), time.Second, func(*gorm.DB) error {
		ranC = true
		return nil
	})
	if !errors.Is(err, errMigrateLockTimeout) || ranC {
		t.Fatalf("a migrator that waited past its timeout: err = %v, ran = %v; want errMigrateLockTimeout, not run", err, ranC)
	}
	// A one-connection pool is refused, not left waiting on itself.
	if err := withMigrateLock(ctx, open(1), time.Second, func(*gorm.DB) error {
		t.Fatal("a migrate ran over a one-connection pool")
		return nil
	}); !errors.Is(err, errMigratePoolTooSmall) {
		t.Fatalf("one-connection pool: err = %v, want errMigratePoolTooSmall", err)
	}

	close(proceedA)
	await(aMigrated, "A's migrate")
	if done, err := forkSettingsBackfilled(ctx, observer); err != nil || !done {
		t.Fatalf("marker after A = %v, %v; want recorded", done, err)
	}
	if text, _ := rawConfig(t, observer, "fork_dataset_profile", "kb_id", "kb-1"); text == `{}` {
		t.Fatal("A did not complete kb-1")
	}
	// A server started on A's marker stores a config and creates a dataset
	// while B still waits.
	stored := `{"graphrag":{},"llm_id":"","raptor":{}}`
	if err := observer.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", stored, "kb-1").Error; err != nil {
		t.Fatal(err)
	}
	f.kb(t, "kb-later", "general", "tenant-1", `{}`)
	f.doc(t, "doc-later", "kb-later")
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
	if text, _ := rawConfig(t, observer, "fork_dataset_profile", "kb_id", "kb-1"); text != stored {
		t.Fatalf("B rewrote a config stored after A's backfill: %s, want %s", text, stored)
	}
	if text, _ := rawConfig(t, observer, "fork_dataset_profile", "kb_id", "kb-later"); text != `{}` {
		t.Fatalf("B completed a profile created after A's backfill: %s", text)
	}
	if _, ok := rawConfig(t, observer, "fork_document_config", "doc_id", "doc-later"); ok {
		t.Fatal("B wrote a document row")
	}
	var holder *int64
	if err := observer.Raw("SELECT IS_USED_LOCK(?)", "ragflow_migrate:"+database).Row().Scan(&holder); err != nil {
		t.Fatal(err)
	}
	if holder != nil {
		t.Fatalf("the migrate lock is still held by connection %d", *holder)
	}
}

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

// TestMigrateStopsWhenItsLockSessionDies pins review r2 finding 1: the migrate
// runs on the pool, so a killed lock session must stop it (its context is
// cancelled and withMigrateLock answers errMigrateLockLost) before another
// migrator could take the freed lock.
func TestMigrateStopsWhenItsLockSessionDies(t *testing.T) {
	if os.Getenv("FORKQUERY_TEST_MYSQL_DB") != "" {
		t.Skip("needs CREATE DATABASE on the server; FORKQUERY_TEST_MYSQL_DB grants one database only")
	}
	dsn := os.Getenv("FORKQUERY_TEST_MYSQL_DSN")
	if dsn == "" {
		t.Skip("FORKQUERY_TEST_MYSQL_DSN is not set")
	}
	const database = "forksettings_migrate_lock_lost_it"
	config := &gorm.Config{TranslateError: true, Logger: logger.Default.LogMode(logger.Silent)}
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
	db, err := gorm.Open(newMigrationAwareDialector(dsn+database+"?charset=utf8mb4&parseTime=True&loc=Local"), config)
	if err != nil {
		t.Fatal(err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	sqlDB.SetMaxOpenConns(2)
	t.Cleanup(func() { _ = sqlDB.Close() })
	previous := migrateLockCheckInterval
	migrateLockCheckInterval = 50 * time.Millisecond
	t.Cleanup(func() { migrateLockCheckInterval = previous })

	err = withMigrateLock(t.Context(), db, migrateLockTimeout, func(pool *gorm.DB) error {
		var holder int64
		if err := server.Raw("SELECT IS_USED_LOCK(?)", migrateLockName(database)).Row().Scan(&holder); err != nil {
			return err
		}
		if err := server.Exec("KILL CONNECTION ?", holder).Error; err != nil {
			return err
		}
		select {
		case <-pool.Statement.Context.Done():
			return pool.Statement.Context.Err()
		case <-time.After(30 * time.Second):
			return errors.New("the migrate went on after its lock session died")
		}
	})
	if !errors.Is(err, errMigrateLockLost) || !errors.Is(err, context.Canceled) {
		t.Fatalf("err = %v; want errMigrateLockLost and the cancelled migrate", err)
	}
}
