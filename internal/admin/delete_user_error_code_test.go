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
	"errors"
	"fmt"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/ingestion/knowledge_compile"

	mysqldriver "github.com/go-sql-driver/mysql"
)

// TestDeleteUserErrorCode pins the admin user delete's answer for the errors
// the delete returns wrapped: a busy or lost dataset delete lease and a lock
// conflict are conflicts, anything else a server error.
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
		{"inactive check", errors.New("user 'a@b' is active and can't be deleted. Please deactivate the user first"), common.CodeServerError},
	} {
		t.Run(tt.name, func(t *testing.T) {
			if got := deleteUserErrorCode(tt.err); got != tt.want {
				t.Fatalf("deleteUserErrorCode(%v) = %d, want %d", tt.err, got, tt.want)
			}
		})
	}
}
