package document

import (
	"errors"
	"strings"
	"testing"

	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// Pins of the owner-gone repair under the object-lifetime rule, RC-153 unit 3
// U6 (design §7 "U6": RP1, RP4): the row goes first, then the object through
// dao.ReleaseFileObject, which keeps an object a commit item names.

const repairHash = "abababababababababababababababababababababababababababababababab"

// RP1: an owner-gone File whose object a commit item names: the row goes, the
// object stays and the entry notes the item.
func TestRepairLinkedFilesKeepsAnObjectACommitItemNames(t *testing.T) {
	r := newRepairFixture(t, "kb-2")
	key := ".objects/" + repairHash
	r.localFile("F", "P", key, "", "gone-tenant", "gone-user")
	r.put("P", key, linkSourceBytes)
	r.requireOwners("gone-tenant", false, "gone-user", false)
	hash, bucket := repairHash, "P"
	if err := r.db.Create(&entity.FileCommitItem{ID: "history-item", CommitID: "c", FileID: "other", Operation: "add",
		NewHash: &hash, NewBucket: &bucket}).Error; err != nil {
		t.Fatal(err)
	}
	// The bucket P is tried (no File row is left under it) and refused: the
	// kept object is still in it.
	report := r.repair(LinkedFileRepairOptions{Apply: true, Now: pastAge}, "P")
	e := entryOf(t, report, RepairOwnerGone, "F")
	if !e.Applied || !strings.HasPrefix(e.Note, "object named by commit item history-item; kept") {
		t.Fatalf("entry = %+v, want applied with the commit item noted", e)
	}
	if r.fileRows("F") != 0 {
		t.Fatal("F's row is still there")
	}
	if !r.store.ObjExist(t.Context(), "P", key) {
		t.Fatal("the object a commit item names was removed")
	}
}

// RP4: the row delete fails: the object stays.
func TestRepairLinkedFilesKeepsTheObjectWhenTheRowDeleteFails(t *testing.T) {
	r := newRepairFixture(t, "kb-2")
	r.ownerGoneF()
	injected := errors.New("injected row delete failure")
	if err := r.db.Callback().Delete().Before("gorm:delete").Register("test:fail-file-delete", func(tx *gorm.DB) {
		if tx.Statement.Table == "file" {
			_ = tx.AddError(injected)
		}
	}); err != nil {
		t.Fatal(err)
	}
	report := r.repair(LinkedFileRepairOptions{Apply: true, Now: pastAge})
	if e := entryOf(t, report, RepairOwnerGone, "F"); e.Applied {
		t.Fatalf("entry = %+v, want not applied", e)
	}
	if r.fileRows("F") != 1 || !r.store.ObjExist(t.Context(), "P", "f.pdf") {
		t.Fatal("the failed row delete lost the row or the object")
	}
}
