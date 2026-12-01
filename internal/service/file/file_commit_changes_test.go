package file

import (
	"context"
	"slices"
	"testing"

	"gorm.io/gorm"
)

// Pins of RC-157: the uncommitted-changes scan walks sub-folders through
// ListFolderByParentID. A tenant root is self-parented, so a listing that
// returned the root itself would recurse without bound. The scan runs under
// a query budget: past it the context is cancelled, so an unbounded walk ends
// with a cancelled context instead of hanging the test.

const changesScanQueryBudget = 500

// scanChanges runs GetUncommittedChanges on folderID under the query budget
// and returns the sorted file IDs of the changes and whether the budget ran out.
// The budget callback stays on the fixture's own database: call it once per
// fixture.
func scanChanges(t *testing.T, f *commitGuardFixture, folderID string) ([]string, bool) {
	t.Helper()
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()
	queries := 0
	name := "rc157:query_budget"
	if err := f.db.Callback().Query().Before("gorm:query").Register(name, func(*gorm.DB) {
		queries++
		if queries > changesScanQueryBudget {
			cancel()
		}
	}); err != nil {
		t.Fatalf("register query budget: %v", err)
	}
	changes, err := f.svc.GetUncommittedChanges(ctx, folderID)
	exhausted := ctx.Err() != nil
	if err != nil {
		t.Fatalf("GetUncommittedChanges(%s): %v", folderID, err)
	}
	ids := make([]string, 0, len(changes))
	for _, c := range changes {
		if c.Operation != "add" {
			t.Fatalf("change %s: operation %q, want add (no commit exists)", c.FileID, c.Operation)
		}
		ids = append(ids, c.FileID)
	}
	slices.Sort(ids)
	return ids, exhausted
}

var folderOFiles = []string{"fo", "fo-by-m", "fo-foreign", "fo-local", "fo-msub-file", "fo-nested", "fo-sibling", "fo-skill"}

// Cell: self-parented tenant root with nested sub-folders. The scan ends
// within the budget and lists the files of every nested sub-folder.
func TestUncommittedChanges_RootFolderScanTerminates(t *testing.T) {
	f := newCommitGuardFixture(t)
	ids, exhausted := scanChanges(t, f, guardRoot)
	if exhausted {
		t.Fatalf("scan of the root %s exceeded %d queries: it recursed into the root itself", guardRoot, changesScanQueryBudget)
	}
	want := append([]string{"fm", "fm-by-o", "fm-foreign", "fm-kb-by-o", "k"}, folderOFiles...)
	slices.Sort(want)
	if !slices.Equal(ids, want) {
		t.Fatalf("root scan = %v, want %v", ids, want)
	}
}

// Cell: an ordinary folder with sub-folders. The scan lists its direct files
// and the files of its nested sub-folders, nothing else.
func TestUncommittedChanges_OrdinaryFolderScanUnchanged(t *testing.T) {
	f := newCommitGuardFixture(t)
	ids, exhausted := scanChanges(t, f, guardFO)
	if exhausted {
		t.Fatalf("scan of %s exceeded %d queries", guardFO, changesScanQueryBudget)
	}
	if !slices.Equal(ids, folderOFiles) {
		t.Fatalf("scan of %s = %v, want %v", guardFO, ids, folderOFiles)
	}
}
