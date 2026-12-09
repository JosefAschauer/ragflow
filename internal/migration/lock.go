package migration

import (
	"context"
	"database/sql"
	"database/sql/driver"
	"errors"
	"fmt"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/entity"
)

// migrateLockTimeout bounds the wait for another migrator of the same
// database. It is far above a migrate of the lab's data (seconds), so a
// timeout means a stuck migrator.
const migrateLockTimeout = 30 * time.Minute

// migrateLockCheckInterval is how often the lock session confirms it holds the
// lock while the migrate runs (far below MySQL's idle timeouts).
var migrateLockCheckInterval = 2 * time.Second

// errMigrateLockTimeout is the answer of a migrate that waited
// migrateLockTimeout for another migrator of the same database.
var errMigrateLockTimeout = errors.New("timed out waiting for the database migration lock: another " +
	"RAGFlow database migration is running on this database")

// errMigrateLockLost stops a migrate whose lock session stopped holding the
// lock (killed or reset connection).
var errMigrateLockLost = errors.New("the database migration lock was lost during the migration")

// mysqlMigrateLockName names the MySQL lock of the current database. Named
// locks are server-wide, hence the database in the name.
const mysqlMigrateLockName = "CONCAT('ragflow:migrate:', MD5(DATABASE()))"

// withMigrationLock runs run while this process holds the database's migration
// lock, and hands run the context that every step must use: on MySQL it is
// cancelled the moment the lock is lost.
func withMigrationLock(ctx context.Context, db *gorm.DB, run func(context.Context, *gorm.DB) error) error {
	db = db.WithContext(ctx)
	switch db.Dialector.Name() {
	case "sqlite":
		return db.Transaction(func(tx *gorm.DB) error {
			// SQLite allows a single writer. Upgrade to a write transaction before
			// inspecting the history. On a fresh store, CREATE TABLE takes the lock.
			if tx.Migrator().HasTable(&entity.DatabaseVersion{}) {
				if err := tx.Exec("UPDATE database_version SET id = id WHERE 1 = 0").Error; err != nil {
					return fmt.Errorf("lock SQLite migration history: %w", err)
				}
			}
			return run(ctx, tx)
		})
	case "mysql":
		return withMySQLMigrationLock(ctx, db, migrateLockTimeout, run)
	case "postgres":
		return withPostgresMigrationLock(ctx, db, run)
	default:
		return fmt.Errorf("unsupported metadata database dialect %q", db.Dialector.Name())
	}
}

// raiseSingleConnectionPool lets the lock session keep its own connection
// while the migration uses the pool: the MySQL migrator opens pooled
// connections for DDL such as DropTable. It returns the restore function.
func raiseSingleConnectionPool(db *gorm.DB) (func(), error) {
	pool, err := db.DB()
	if err != nil {
		return nil, fmt.Errorf("open database migration lock session: %w", err)
	}
	if pool.Stats().MaxOpenConnections == 1 {
		pool.SetMaxOpenConns(2)
		return func() { pool.SetMaxOpenConns(1) }, nil
	}
	return func() {}, nil
}

// withMySQLMigrationLock takes the MySQL named lock on one pinned session and
// waits up to timeout for another migrator, so two --migrate processes started
// together run one after the other and the second reads what the first wrote.
// run uses the pool while that session holds the lock. A watcher keeps the
// session busy (no idle timeout) and cancels run's context the moment the
// session no longer holds the lock (killed, reset), so another migrator never
// runs beside this one's remaining steps. A migrator that dies drops the lock
// with its connection.
func withMySQLMigrationLock(ctx context.Context, db *gorm.DB, timeout time.Duration, run func(context.Context, *gorm.DB) error) error {
	restore, err := raiseSingleConnectionPool(db)
	if err != nil {
		return err
	}
	defer restore()
	return db.Connection(func(conn *gorm.DB) error {
		var acquired sql.NullInt64
		if err := conn.Raw("SELECT GET_LOCK("+mysqlMigrateLockName+", ?)", int64(timeout/time.Second)).Row().Scan(&acquired); err != nil {
			return fmt.Errorf("acquire database migration lock: %w", err)
		}
		if !acquired.Valid {
			return errors.New("acquire database migration lock: GET_LOCK returned NULL")
		}
		if acquired.Int64 != 1 {
			return fmt.Errorf("%w (waited %s)", errMigrateLockTimeout, timeout)
		}
		runCtx, cancel := context.WithCancelCause(ctx)
		watched := make(chan struct{})
		go func() {
			defer close(watched)
			ticker := time.NewTicker(migrateLockCheckInterval)
			defer ticker.Stop()
			for {
				select {
				case <-runCtx.Done():
					return
				case <-ticker.C:
				}
				var held sql.NullInt64
				if err := conn.WithContext(runCtx).Raw("SELECT IS_USED_LOCK(" + mysqlMigrateLockName + ") = CONNECTION_ID()").Row().Scan(&held); err != nil || !held.Valid || held.Int64 != 1 {
					if runCtx.Err() == nil {
						cancel(fmt.Errorf("%w (check: %v)", errMigrateLockLost, err))
					}
					return
				}
			}
		}()
		err := run(runCtx, db.WithContext(runCtx))
		lost := context.Cause(runCtx)
		cancel(nil)
		<-watched
		if lost != nil && errors.Is(lost, errMigrateLockLost) {
			err = errors.Join(lost, err)
		}
		var released sql.NullInt64
		releaseErr := conn.WithContext(context.WithoutCancel(ctx)).Raw("SELECT RELEASE_LOCK(" + mysqlMigrateLockName + ")").Row().Scan(&released)
		if releaseErr == nil && released.Int64 != 1 {
			releaseErr = fmt.Errorf("RELEASE_LOCK returned %v", released)
		}
		if releaseErr != nil {
			// Never hand a connection that may still hold the lock back to
			// the pool: closing it ends the session and the lock.
			if pinned, ok := conn.Statement.ConnPool.(*sql.Conn); ok {
				_ = pinned.Raw(func(any) error { return driver.ErrBadConn })
			}
			if err == nil {
				err = fmt.Errorf("release database migration lock: %w", releaseErr)
			}
		}
		return err
	})
}

// withPostgresMigrationLock takes the session advisory lock without waiting.
func withPostgresMigrationLock(ctx context.Context, db *gorm.DB, run func(context.Context, *gorm.DB) error) error {
	const key = "hashtext(concat('ragflow:migrate:', current_database()))"
	restore, err := raiseSingleConnectionPool(db)
	if err != nil {
		return err
	}
	defer restore()
	return db.Connection(func(conn *gorm.DB) (err error) {
		var acquired bool
		if err := conn.Raw("SELECT pg_try_advisory_lock(" + key + ")").Row().Scan(&acquired); err != nil {
			return fmt.Errorf("acquire database migration lock: %w", err)
		}
		if !acquired {
			return errors.New("another RAGFlow database migration is running")
		}
		defer func() {
			cleanup, cancel := context.WithTimeout(context.WithoutCancel(ctx), 5*time.Second)
			defer cancel()
			var released bool
			if releaseErr := conn.WithContext(cleanup).Raw("SELECT pg_advisory_unlock(" + key + ")").Row().Scan(&released); releaseErr != nil {
				err = errors.Join(err, fmt.Errorf("release database migration lock: %w", releaseErr))
			} else if !released {
				err = errors.Join(err, errors.New("database migration lock was not released"))
			}
		}()
		return run(ctx, db)
	})
}
