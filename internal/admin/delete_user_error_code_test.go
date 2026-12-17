//
//  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
//  Licensed under the Apache License, Version 2.0 (the "License");
//  you may not use this file except in compliance with the License.
//  You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
//  Unless required by applicable law or agreed to in writing, software
//  distributed under the License is distributed on an "AS IS" BASIS,
//  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
//  See the License for the specific language governing permissions and
//  limitations under the License.
//

package admin

import (
	"context"
	"errors"
	"fmt"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/knowledge_compile"

	mysqldriver "github.com/go-sql-driver/mysql"
)

// busyRunLock is a document run lease another holder has.
type busyRunLock struct{}

func (busyRunLock) AcquireWithin(context.Context) (bool, error) { return false, nil }
func (busyRunLock) Renew(context.Context) bool                  { return true }
func (busyRunLock) Release(context.Context) bool                { return true }

// busyForkGuardError is the error the user delete's fork guard returns when a
// parse run or purge holds one of the user's documents (RC-804): the real
// forkrun.HoldGuard over a busy run lease. The delete passes it on unwrapped
// (service TestDeleteUserPurgesForkDocumentOutput).
func busyForkGuardError(t *testing.T) error {
	t.Helper()
	previous := forkrun.RunLocks
	t.Cleanup(func() { forkrun.RunLocks = previous })
	forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return busyRunLock{}, nil }
	_, err := forkrun.HoldGuard(t.Context(), nil, []forkrun.Target{{TenantID: "t1", KbID: "kb1", DocID: "doc1"}})
	if !errors.Is(err, forkrun.ErrLeaseUnavailable) {
		t.Fatalf("HoldGuard over a busy run lease = %v, want ErrLeaseUnavailable", err)
	}
	return err
}

// TestDeleteUserErrorCode pins the admin user delete's answer for the errors
// the delete returns wrapped: a busy or lost dataset delete lease, a busy
// document run lease and a lock conflict are conflicts, anything else a
// server error. The refused preconditions are pinned on the real service in
// TestDeleteUserPreservesAdminRestrictions.
func TestDeleteUserErrorCode(t *testing.T) {
	for _, tt := range []struct {
		name string
		err  error
		want common.ErrorCode
	}{
		{"busy lease", fmt.Errorf("take the delete lease of kb1: %w", knowledge_compile.ErrDatasetLeaseBusy), common.CodeConflict},
		{"lost lease", fmt.Errorf("external pre-stage: %w", knowledge_compile.ErrDatasetLeaseLost), common.CodeConflict},
		{"deadlock", fmt.Errorf("failed to delete user data: %w", &mysqldriver.MySQLError{Number: 1213, Message: "Deadlock found"}), common.CodeConflict},
		{"lock wait timeout", fmt.Errorf("failed to delete user data: %w", &mysqldriver.MySQLError{Number: 1205, Message: "Lock wait timeout"}), common.CodeConflict},
		{"other mysql error", fmt.Errorf("failed to delete user data: %w", &mysqldriver.MySQLError{Number: 1062, Message: "Duplicate entry"}), common.CodeServerError},
		{"busy run lease", busyForkGuardError(t), common.CodeConflict},
		{"plain error", errors.New("user 'a@b' is active and can't be deleted. Please deactivate the user first"), common.CodeServerError},
	} {
		t.Run(tt.name, func(t *testing.T) {
			if got := deleteUserErrorCode(tt.err); got != tt.want {
				t.Fatalf("deleteUserErrorCode(%v) = %d, want %d", tt.err, got, tt.want)
			}
		})
	}
}
