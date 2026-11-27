package handler

import (
	"errors"
	"fmt"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/service/file"

	mysqldriver "github.com/go-sql-driver/mysql"
)

// TestFileWriteErrorCode pins the answer of the file write routes (upload,
// folder create, move, delete; RC-153 unit 3 §3.5): a lock conflict and a
// folder that got a new entry during its delete are CodeConflict; a parent
// deleted under the request and any other error stay CodeBadRequest.
func TestFileWriteErrorCode(t *testing.T) {
	cases := []struct {
		name string
		err  error
		want common.ErrorCode
	}{
		{"deadlock", fmt.Errorf("lock moved files: %w", &mysqldriver.MySQLError{Number: 1213}), common.CodeConflict},
		{"lock wait timeout", fmt.Errorf("failed: %w", &mysqldriver.MySQLError{Number: 1205}), common.CodeConflict},
		{"folder not empty", fmt.Errorf("failed to delete folder: %w", file.ErrFolderNotEmpty), common.CodeConflict},
		{"file got a link (RC-171)", fmt.Errorf("failed to delete file: %w", file.ErrFileLinked), common.CodeConflict},
		{"parent gone", fmt.Errorf("x: %w", dao.ErrParentFolderGone), common.CodeBadRequest},
		{"other MySQL error", &mysqldriver.MySQLError{Number: 1062}, common.CodeBadRequest},
		{"other error", errors.New("duplicated file name"), common.CodeBadRequest},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if got := fileWriteErrorCode(tc.err); got != tc.want {
				t.Fatalf("fileWriteErrorCode = %d, want %d", got, tc.want)
			}
		})
	}
}
