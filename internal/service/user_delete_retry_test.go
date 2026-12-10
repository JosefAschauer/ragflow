package service

import (
	"errors"
	"testing"

	"ragflow/internal/entity"

	mysqldriver "github.com/go-sql-driver/mysql"
	"gorm.io/gorm"
)

// TestDeleteUserRetriesTheTransactionOnALockConflict pins the bounded retry
// of the user delete's row transaction (lock-order review astra #1): a MySQL
// deadlock (1213) or lock wait timeout (1205) rolls the transaction back and
// it runs again, up to three attempts, after which the error surfaces
// unchanged; any other error is not retried. The pre-check runs once; the
// external deletes run once after the commit, and not at all when the
// transaction fails (DX-u).
func TestDeleteUserRetriesTheTransactionOnALockConflict(t *testing.T) {
	for _, cell := range []struct {
		name         string
		number       uint16
		failures     int
		wantAttempts int
		wantErr      bool
	}{
		{"a deadlock once", 1213, 1, 2, false},
		{"a lock wait timeout once", 1205, 1, 2, false},
		{"a deadlock every time", 1213, 99, 3, true},
		{"another MySQL error", 1062, 1, 1, true},
	} {
		t.Run(cell.name, func(t *testing.T) {
			db := refusalFixture(t)
			// No fork profile: the delete takes no run lease.
			if err := db.Exec("DELETE FROM fork_dataset_profile").Error; err != nil {
				t.Fatal(err)
			}
			attempts := 0
			const name = "test:lock-conflict"
			if err := db.Callback().Delete().Before("gorm:delete").Register(name, func(tx *gorm.DB) {
				if tx.Statement.Table != "document" {
					return
				}
				attempts++
				if attempts <= cell.failures {
					tx.AddError(&mysqldriver.MySQLError{Number: cell.number, Message: "injected"})
				}
			}); err != nil {
				t.Fatal(err)
			}
			t.Cleanup(func() { _ = db.Callback().Delete().Remove(name) })
			store := &deletionStorage{}
			service := newUserDelete()
			service.deleteEngine, service.deleteStorage = &deletionEngine{}, store
			result, err := service.DeleteUser(t.Context(), "user@example.com")
			if attempts != cell.wantAttempts {
				t.Fatalf("transaction attempts = %d, want %d", attempts, cell.wantAttempts)
			}
			wantRemovals := 1
			if cell.wantErr {
				wantRemovals = 0
			}
			if len(store.files) != wantRemovals {
				t.Fatalf("object removals %v; want %d: the external deletes run once, after a commit", store.files, wantRemovals)
			}
			var users int64
			if err := db.Model(&entity.User{}).Where("id = ?", "user-1").Count(&users).Error; err != nil {
				t.Fatal(err)
			}
			if !cell.wantErr {
				if err != nil || users != 0 || result == nil || result.UserCount != 1 {
					t.Fatalf("DeleteUser = %+v, %v (user rows %d); want the retried delete to succeed once", result, err, users)
				}
				return
			}
			var mysqlErr *mysqldriver.MySQLError
			if !errors.As(err, &mysqlErr) || mysqlErr.Number != cell.number || users != 1 {
				t.Fatalf("DeleteUser = %v (user rows %d); want MySQL error %d unchanged and the user kept", err, users, cell.number)
			}
		})
	}
}
