package service

import (
	"context"

	"ragflow/internal/engine"
	"ragflow/internal/storage"
)

// Hooks for this directory's external tests (package service_test), which
// import packages that import this one.

// UserDeletionTables are the tables a user delete reads and writes.
func UserDeletionTables() []any { return userDeletionTables() }

// NewDeletionEngine is a recording document engine for a user delete.
func NewDeletionEngine() engine.DocEngine { return &deletionEngine{} }

// DeleteUserOver runs the admin route's user delete over docEngine and store
// and returns its result and the cleanup warnings.
func DeleteUserOver(ctx context.Context, docEngine engine.DocEngine, store storage.Storage, email string) (*DeleteUserResult, []string, error) {
	d := &userDelete{deleteEngine: docEngine, deleteStorage: store}
	result, err := d.DeleteUser(ctx, email)
	return result, d.warnings, err
}
