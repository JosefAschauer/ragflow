//go:build integration

package file

import (
	"fmt"
	"testing"
)

// TestCommitAncestorsUpToCommitFolderOnMySQL runs the RC-193 shape table
// (file_commit_ancestor_test.go) on MySQL: the ancestor rule judges the rows
// the locking ancestry walk returned there.
func TestCommitAncestorsUpToCommitFolderOnMySQL(t *testing.T) {
	runAncestorCells(t, func(t *testing.T, cell int) *commitGuardFixture {
		return moveMySQL(t, fmt.Sprintf("rc193_a%d_it", cell+1), "").commitGuardFixture
	})
}
