package file

import (
	"encoding/json"
	"errors"
	"testing"
	"time"

	"ragflow/internal/entity"
	"ragflow/internal/permission"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// Pins of RC-158 (docs/develop/audits/rc158_171_172_tx_20261127/design.md
// U1): the commit's discovery read of the head decides which delete IDs are
// walked; the head read again on the transaction after the last lock is the
// parent, the tree the delete rules use and the tree the commit builds on;
// the commit's four timestamps are strictly above that head. Cells of a delete
// ID: (in the discovery tree, in the transaction tree, row live).

// landCommit seeds a commit of folderID with the given tree, created at
// createTime, when CreateCommit has done its discovery read.
func landCommit(t *testing.T, f *commitGuardFixture, id, folderID, tree string, createTime int64) {
	t.Helper()
	landed := false
	commitHeadPreReadSeam = func(got string) {
		if got != folderID || landed {
			return
		}
		landed = true
		row := &entity.FileCommit{ID: id, FolderID: folderID, Message: "landed", AuthorID: guardOwner, TreeState: &tree}
		row.CreateTime = &createTime
		if err := f.db.Create(row).Error; err != nil {
			t.Fatalf("land commit %s: %v", id, err)
		}
	}
	t.Cleanup(func() { commitHeadPreReadSeam = nil })
}

func loadCommit(t *testing.T, f *commitGuardFixture, id string) (entity.FileCommit, map[string]interface{}) {
	t.Helper()
	var row entity.FileCommit
	if err := f.db.Where("id = ?", id).First(&row).Error; err != nil {
		t.Fatal(err)
	}
	tree := map[string]interface{}{}
	if row.TreeState != nil {
		if err := json.Unmarshal([]byte(*row.TreeState), &tree); err != nil {
			t.Fatal(err)
		}
	}
	return row, tree
}

const landedTree = `{"ghost":{"name":"ghost.txt","status":"1","parent_id":"folder-o"},"fo-sibling":{"name":"sibling.txt","status":"1","parent_id":"folder-o"}}`

// H1: a commit lands between the discovery read and the transaction: the new
// commit's parent is it, and the new tree keeps its entries.
func TestCommitHead_H1_ChainsOnTheCommitThatLandedMeanwhile(t *testing.T) {
	f := newCommitGuardFixture(t)
	landCommit(t, f, "c-landed", guardFO, landedTree, time.Now().UnixMilli()+1000)
	commit, err := f.commit(t, guardOwner, guardFO, guardModify("fo"))
	if err != nil {
		t.Fatal(err)
	}
	row, tree := loadCommit(t, f, commit.ID)
	if row.ParentID == nil || *row.ParentID != "c-landed" {
		t.Fatalf("parent %v, want c-landed", row.ParentID)
	}
	for _, id := range []string{"ghost", "fo-sibling", "fo"} {
		if _, ok := tree[id]; !ok {
			t.Fatalf("tree lost %s: %v", id, tree)
		}
	}
}

// H2 (cell: not in discovery, in transaction tree, no row): a delete of an ID
// only the landed commit knows is recorded as a tombstone.
func TestCommitHead_H2_DeleteKnownOnlyToTheLandedTreeIsATombstone(t *testing.T) {
	f := newCommitGuardFixture(t)
	landCommit(t, f, "c-landed", guardFO, landedTree, time.Now().UnixMilli()+1000)
	commit, err := f.commit(t, guardOwner, guardFO, guardDelete("ghost"))
	if err != nil {
		t.Fatalf("delete of ghost: %v", err)
	}
	_, tree := loadCommit(t, f, commit.ID)
	entry, _ := tree["ghost"].(map[string]interface{})
	if entry == nil || entry["status"] != "0" {
		t.Fatalf("ghost entry %v, want a tombstone", tree["ghost"])
	}
}

// H3 (cell: not in discovery, in transaction tree, row live): the commit is
// refused as a conflict for a caller with Update on the folder, and with the
// permission denial for one without; nothing is written.
func TestCommitHead_H3_UnwalkedLiveDeleteIsAConflictAfterThePermission(t *testing.T) {
	t.Run("owner", func(t *testing.T) {
		f := newCommitGuardFixture(t)
		landCommit(t, f, "c-landed", guardFO, landedTree, time.Now().UnixMilli()+1000)
		before := f.store.puts
		_, err := f.commit(t, guardOwner, guardFO, guardModify("fo"), guardDelete("fo-sibling"))
		if !errors.Is(err, ErrCommitFolderChanged) {
			t.Fatalf("err %v, want ErrCommitFolderChanged", err)
		}
		if f.store.puts != before {
			t.Fatal("a refused commit wrote an object")
		}
		var commits int64
		if err := f.db.Model(&entity.FileCommit{}).Where("id <> ?", "c-landed").Count(&commits).Error; err != nil || commits != 0 {
			t.Fatalf("commit rows %d, %v; want 0", commits, err)
		}
	})
	t.Run("member without folder update", func(t *testing.T) {
		f := newCommitGuardFixture(t)
		landCommit(t, f, "c-landed", guardFO, landedTree, time.Now().UnixMilli()+1000)
		_, err := f.commit(t, guardMember, guardFO, guardDelete("fo-sibling"))
		if errors.Is(err, ErrCommitFolderChanged) || !errors.Is(err, permission.ErrPermissionDenied) {
			t.Fatalf("err %v, want the permission denial and not the conflict", err)
		}
	})
}

// H4 (cell: in neither tree): denied, as before.
func TestCommitHead_H4_DeleteOutsideBothTreesIsDenied(t *testing.T) {
	f := newCommitGuardFixture(t)
	landCommit(t, f, "c-landed", guardFO, landedTree, time.Now().UnixMilli()+1000)
	if _, err := f.commit(t, guardOwner, guardFO, guardDelete("never-committed")); !errors.Is(err, permission.ErrPermissionDenied) {
		t.Fatalf("err %v, want the permission denial", err)
	}
}

// H8 (astra F1): a batch with an unknown delete ID next to a delete ID whose
// row now sits in another folder is denied without walking that folder's
// ancestry: the only file locks are the commit folder and the named rows.
func TestCommitHead_H8_UnknownDeleteIDWalksNoDeleteAncestry(t *testing.T) {
	f := newCommitGuardFixture(t)
	f.seedCommit(t, "c-pre", guardFO, `{"fm":{"name":"fm.txt","status":"1","parent_id":"folder-o"}}`)
	fileLocks := 0
	if err := f.db.Callback().Query().Before("gorm:query").Register("test:rc158-f1", func(tx *gorm.DB) {
		if c, ok := tx.Statement.Clauses["FOR"]; ok && tx.Statement.Table == "file" {
			if l, ok := c.Expression.(clause.Locking); ok && l.Strength == "UPDATE" {
				fileLocks++
			}
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = f.db.Callback().Query().Remove("test:rc158-f1") })
	if _, err := f.commit(t, guardOwner, guardFO, guardDelete("fm"), guardDelete("never-committed")); !errors.Is(err, permission.ErrPermissionDenied) {
		t.Fatalf("err %v, want the permission denial", err)
	}
	if fileLocks != 2 {
		t.Fatalf("file FOR UPDATE reads = %d; want 2 (the folder, the named rows), no ancestry walk", fileLocks)
	}
}

// H5: a head dated in the future: the commit's four timestamps are head + 1,
// in the stored row and in the response.
func TestCommitHead_H5_TimestampsAreStrictlyAboveTheHead(t *testing.T) {
	f := newCommitGuardFixture(t)
	future := time.Now().Add(time.Hour).UnixMilli()
	tree := `{}`
	head := &entity.FileCommit{ID: "c-future", FolderID: guardFO, Message: "future", AuthorID: guardOwner, TreeState: &tree}
	head.CreateTime = &future
	if err := f.db.Create(head).Error; err != nil {
		t.Fatal(err)
	}
	commit, err := f.commit(t, guardOwner, guardFO, guardModify("fo"))
	if err != nil {
		t.Fatal(err)
	}
	want := future + 1
	wantDate := time.UnixMilli(want).Local().Truncate(time.Second)
	row, _ := loadCommit(t, f, commit.ID)
	if commit.CreateTime == nil || *commit.CreateTime != want {
		t.Fatalf("response create_time %v, want %d", commit.CreateTime, want)
	}
	if row.CreateTime == nil || *row.CreateTime != want || row.UpdateTime == nil || *row.UpdateTime != want {
		t.Fatalf("stored create/update time %v/%v, want %d", row.CreateTime, row.UpdateTime, want)
	}
	if row.CreateDate == nil || !row.CreateDate.Equal(wantDate) || row.UpdateDate == nil || !row.UpdateDate.Equal(wantDate) {
		t.Fatalf("stored create/update date %v/%v, want %v", row.CreateDate, row.UpdateDate, wantDate)
	}
}

// H6: an error of the in-transaction head read fails the commit before any
// object is written (the discovery read succeeds).
func TestCommitHead_H6_HeadReadErrorFailsBeforeAnyPut(t *testing.T) {
	f := newCommitGuardFixture(t)
	reads := 0
	injected := errors.New("injected head read failure")
	if err := f.db.Callback().Query().Before("gorm:query").Register("test:rc158-head-error", func(tx *gorm.DB) {
		if tx.Statement.Table != "file_commit" {
			return
		}
		reads++
		if reads == 2 {
			_ = tx.AddError(injected)
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = f.db.Callback().Query().Remove("test:rc158-head-error") })
	before := f.store.puts
	if _, err := f.commit(t, guardOwner, guardFO, guardModify("fo")); !errors.Is(err, injected) {
		t.Fatalf("err %v, want the injected head read failure", err)
	}
	if f.store.puts != before {
		t.Fatal("an object was written")
	}
}

// H7: statement order: no file_commit read takes a lock, and the second one
// (the in-transaction head) comes after the last file FOR UPDATE.
func TestCommitHead_H7_TheHeadIsReadPlainlyAfterTheLastLock(t *testing.T) {
	f := newCommitGuardFixture(t)
	type stmt struct{ table, lock string }
	var got []stmt
	if err := f.db.Callback().Query().Before("gorm:query").Register("test:rc158-order", func(tx *gorm.DB) {
		lock := ""
		if c, ok := tx.Statement.Clauses["FOR"]; ok {
			if l, ok := c.Expression.(clause.Locking); ok {
				lock = l.Strength
			}
		}
		got = append(got, stmt{tx.Statement.Table, lock})
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = f.db.Callback().Query().Remove("test:rc158-order") })
	if _, err := f.commit(t, guardOwner, guardFO, guardModify("fo-nested")); err != nil {
		t.Fatal(err)
	}
	var headReads []int
	lastFileLock := -1
	for i, s := range got {
		if s.table == "file_commit" {
			if s.lock != "" {
				t.Fatalf("file_commit read %d takes %s", i, s.lock)
			}
			headReads = append(headReads, i)
		}
		if s.table == "file" && s.lock == "UPDATE" {
			lastFileLock = i
		}
	}
	if len(headReads) < 2 || lastFileLock < 0 || headReads[1] < lastFileLock {
		t.Fatalf("head reads %v, last file lock %d: %+v", headReads, lastFileLock, got)
	}
}
