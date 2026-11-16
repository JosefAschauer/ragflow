package file

import (
	"context"
	"errors"
	"testing"

	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// Pins of delete, RC-153 unit 3 U5
// (docs/develop/audits/rc153_items13_20261116/design.md §6 U5, §7 "U5"):
// rows first, then the release of the pairs those rows named; a folder delete
// takes its commit history with it and re-checks for children under its lock.
// Fixture: the move fixture; F = folder-o, B = fo-sub, G = folder-g.

func (f *moveFixture) deleteIDs(t *testing.T, ids ...string) error {
	t.Helper()
	return f.files.DeleteFiles(guardCtx(t, guardOwner), ids)
}

// deleteFolderRows runs the folder delete without DeleteFiles' tree
// authorization (folder-o holds rows of other users and tenants).
func (f *moveFixture) deleteFolderRows(t *testing.T, id string) error {
	t.Helper()
	row := f.loadFile(t, id)
	return f.files.deleteFolderRecursive(guardCtx(t, guardOwner), &row)
}

func (f *moveFixture) bucketExists(t *testing.T, bucket string) bool {
	t.Helper()
	exists, err := f.store.Storage.BucketExistsWithError(context.Background(), bucket)
	if err != nil {
		t.Fatal(err)
	}
	return exists
}

func (f *moveFixture) rowExists(t *testing.T, id string) bool {
	t.Helper()
	var rows []entity.File
	if err := f.db.Where("id = ?", id).Find(&rows).Error; err != nil {
		t.Fatal(err)
	}
	return len(rows) == 1
}

// D1: a committed File deleted: its row goes, the object its history names
// stays and the history read works.
func TestDelete_D1_HistoryKeepsTheObject(t *testing.T) {
	f := newMoveFixture(t)
	change := guardModify("fo")
	commit, err := f.commit(t, guardOwner, guardFO, change)
	if err != nil {
		t.Fatal(err)
	}
	if err := f.deleteIDs(t, "fo"); err != nil {
		t.Fatal(err)
	}
	if f.rowExists(t, "fo") {
		t.Fatal("row kept")
	}
	if _, ok := f.objectBytes(t, guardFO, objectKeyOf(change.Content)); !ok {
		t.Fatal("the object history names was removed")
	}
	if got, err := f.svc.GetCommitFileContent(context.Background(), guardFO, commit.ID, "fo"); err != nil || string(got) != change.Content {
		t.Fatalf("history read after the delete: %q, %v", got, err)
	}
}

// D2: X deleted while sibling Y names the same object: Y stays readable.
func TestDelete_D2_SiblingFileNamerKeepsTheObject(t *testing.T) {
	f := newMoveFixture(t)
	f.putObject(t, guardFO, "shared.txt", "shared bytes")
	f.setLocation(t, "fo", "shared.txt")
	f.setLocation(t, "fo-sibling", "shared.txt")
	if err := f.deleteIDs(t, "fo"); err != nil {
		t.Fatal(err)
	}
	if got := f.readThroughFile(t, "fo-sibling"); got != "shared bytes" {
		t.Fatalf("sibling reads %q", got)
	}
}

// D3: the object is named only by an item's old side: it stays.
func TestDelete_D3_OldSideNamerKeepsTheObject(t *testing.T) {
	f := newMoveFixture(t)
	hash, bucket := contentHash("old version"), guardFO
	f.putObject(t, guardFO, objectKeyOf("old version"), "old version")
	f.setLocation(t, "fo", objectKeyOf("old version"))
	if err := f.db.Create(&entity.FileCommitItem{ID: "old-side", CommitID: "c-old", FileID: "other", Operation: "modify",
		OldHash: &hash, OldBucket: &bucket}).Error; err != nil {
		t.Fatal(err)
	}
	if err := f.deleteIDs(t, "fo"); err != nil {
		t.Fatal(err)
	}
	if _, ok := f.objectBytes(t, guardFO, objectKeyOf("old version")); !ok {
		t.Fatal("the object an item's old side names was removed")
	}
}

// D4: a plain upload deleted (control): its object goes.
func TestDelete_D4_UnnamedObjectIsRemoved(t *testing.T) {
	f := newMoveFixture(t)
	f.putObject(t, guardFO, "live/fo", "upload bytes")
	if err := f.deleteIDs(t, "fo"); err != nil {
		t.Fatal(err)
	}
	if _, ok := f.objectBytes(t, guardFO, "live/fo"); ok {
		t.Fatal("the unnamed object stays")
	}
}

// D5: X in B committed through F, deleted: (B, S) stays, history through F
// works.
func TestDelete_D5_SubfolderFileHistoryKeepsTheObject(t *testing.T) {
	f := newMoveFixture(t)
	change := guardModify("fo-nested")
	commit, err := f.commit(t, guardOwner, guardFO, change)
	if err != nil {
		t.Fatal(err)
	}
	if err := f.deleteIDs(t, "fo-nested"); err != nil {
		t.Fatal(err)
	}
	if got, err := f.svc.GetCommitFileContent(context.Background(), guardFO, commit.ID, "fo-nested"); err != nil || string(got) != change.Content {
		t.Fatalf("history read after the delete: %q, %v", got, err)
	}
}

// D6: a folder with its own history deleted: its commits and items go, the
// objects only they named go, and the emptied bucket goes.
func TestDelete_D6_FolderDeleteTakesItsHistory(t *testing.T) {
	f := newMoveFixture(t)
	first := guardModify("fo-nested")
	if _, err := f.commit(t, guardOwner, "fo-sub", first); err != nil {
		t.Fatal(err)
	}
	second := entity.FileChange{FileID: "fo-nested", FileName: "nested.txt", Operation: "modify", Content: "second"}
	if _, err := f.commit(t, guardOwner, "fo-sub", second); err != nil {
		t.Fatal(err)
	}
	// An item of B's history whose old side is the only record of an object
	// in G: the delete releases it too.
	oldHash, oldBucket := contentHash("only an old side"), bucketG
	f.putObject(t, bucketG, objectKeyOf("only an old side"), "only an old side")
	f.seedCommit(t, "b-old-side", "fo-sub", `{}`)
	if err := f.db.Create(&entity.FileCommitItem{ID: "b-old-item", CommitID: "b-old-side", FileID: "gone", Operation: "delete",
		OldHash: &oldHash, OldBucket: &oldBucket}).Error; err != nil {
		t.Fatal(err)
	}
	if err := f.deleteIDs(t, "fo-sub"); err != nil {
		t.Fatal(err)
	}
	if _, ok := f.objectBytes(t, bucketG, objectKeyOf("only an old side")); ok {
		t.Fatal("the object only an old side of B's history named stays")
	}
	var commits, items int64
	f.db.Model(&entity.FileCommit{}).Where("folder_id = ?", "fo-sub").Count(&commits)
	f.db.Model(&entity.FileCommitItem{}).Count(&items)
	if commits != 0 || items != 0 {
		t.Fatalf("commits %d, items %d; want the folder's history gone", commits, items)
	}
	for _, c := range []entity.FileChange{first, second} {
		if _, ok := f.objectBytes(t, "fo-sub", objectKeyOf(c.Content)); ok {
			t.Fatalf("object of %q stays", c.Content)
		}
	}
	if f.bucketExists(t, "fo-sub") {
		t.Fatal("the emptied bucket stays")
	}
}

// D7: B deleted while F's history names (B, S): object and bucket B stay and
// F's history reads it; then F deleted: object and bucket B go.
func TestDelete_D7_HistoryInAnotherFolderPinsTheBucket(t *testing.T) {
	f := newMoveFixture(t)
	change := guardModify("fo-nested")
	commit, err := f.commit(t, guardOwner, guardFO, change)
	if err != nil {
		t.Fatal(err)
	}
	if err := f.deleteFolderRows(t, "fo-sub"); err != nil {
		t.Fatal(err)
	}
	if _, ok := f.objectBytes(t, "fo-sub", objectKeyOf(change.Content)); !ok || !f.bucketExists(t, "fo-sub") {
		t.Fatal("B's object or bucket went while F's history names it")
	}
	if got, err := f.svc.GetCommitFileContent(context.Background(), guardFO, commit.ID, "fo-nested"); err != nil || string(got) != change.Content {
		t.Fatalf("history read after B's delete: %q, %v", got, err)
	}
	if err := f.deleteFolderRows(t, guardFO); err != nil {
		t.Fatal(err)
	}
	if _, ok := f.objectBytes(t, "fo-sub", objectKeyOf(change.Content)); ok {
		t.Fatal("B's object stays after F's history went")
	}
	if f.bucketExists(t, "fo-sub") {
		t.Fatal("B's bucket stays after F's history went")
	}
}

// D9: the row step fails: the object stays.
func TestDelete_D9_RowFailureKeepsTheObject(t *testing.T) {
	f := newMoveFixture(t)
	f.putObject(t, guardFO, "live/fo", "upload bytes")
	injected := errors.New("injected row delete failure")
	if err := f.db.Callback().Delete().Before("gorm:delete").Register("test:fail-file-delete", func(tx *gorm.DB) {
		if tx.Statement.Table == "file" {
			_ = tx.AddError(injected)
		}
	}); err != nil {
		t.Fatal(err)
	}
	if err := f.deleteIDs(t, "fo"); !errors.Is(err, injected) {
		t.Fatalf("delete err %v, want the injected failure", err)
	}
	if _, ok := f.objectBytes(t, guardFO, "live/fo"); !ok {
		t.Fatal("object removed although its row stays")
	}
}

// D10 (review F7): the File moves between DeleteFiles' first read and its
// row transaction: the delete releases the pair its transaction deleted (the
// new one) and does not touch the old pair.
func TestDelete_D10_ReleasesThePairTheTransactionDeleted(t *testing.T) {
	f := newMoveFixture(t)
	f.putObject(t, guardFO, "live/fo", "old place")
	f.putObject(t, bucketG, "fo.txt", "new place")
	deleteFilesSeam = func() {
		if err := f.db.Model(&entity.File{}).Where("id = ?", "fo").Updates(map[string]interface{}{"parent_id": bucketG, "location": "fo.txt"}).Error; err != nil {
			t.Fatal(err)
		}
	}
	t.Cleanup(func() { deleteFilesSeam = nil })
	if err := f.deleteIDs(t, "fo"); err != nil {
		t.Fatal(err)
	}
	if _, ok := f.objectBytes(t, bucketG, "fo.txt"); ok {
		t.Fatal("the object the deleted row named stays")
	}
	if _, ok := f.objectBytes(t, guardFO, "live/fo"); !ok {
		t.Fatal("the delete removed the object of the pre-read pair")
	}
}

// D11 (review F5): a child arrives under the folder after its children were
// deleted and before its own row transaction: folder-not-empty, the folder
// and the child stay; a repeat deletes both.
func TestDelete_D11_LateChildRefusesTheFolderDelete(t *testing.T) {
	f := newMoveFixture(t)
	inserted := false
	folderDrainSeam = func(folderID string) {
		if folderID != "fo-sub" || inserted {
			return
		}
		inserted = true
		row := guardFile("late-child", "fo-sub", guardTenant, guardOwner, "late.txt", "txt", string(entity.FileSourceLocal))
		if err := f.db.Create(&row).Error; err != nil {
			t.Fatal(err)
		}
	}
	t.Cleanup(func() { folderDrainSeam = nil })
	if err := f.deleteIDs(t, "fo-sub"); !errors.Is(err, ErrFolderNotEmpty) {
		t.Fatalf("delete err %v, want ErrFolderNotEmpty", err)
	}
	if !f.rowExists(t, "fo-sub") || !f.rowExists(t, "late-child") {
		t.Fatal("the folder or the late child went")
	}
	if err := f.deleteIDs(t, "fo-sub"); err != nil {
		t.Fatalf("repeat: %v", err)
	}
	if f.rowExists(t, "fo-sub") || f.rowExists(t, "late-child") {
		t.Fatal("the repeat left rows")
	}
}
