package file

import (
	"errors"
	"testing"

	"ragflow/internal/entity"
)

// Pins of RC-171 (docs/develop/audits/rc158_171_172_tx_20261127/design.md U2):
// a file delete removes only the links it read, and its row step refuses the
// delete when a link committed after that read. Fixture: the move fixture.

func (f *moveFixture) link(t *testing.T, id, fileID, docID string) {
	t.Helper()
	if err := f.db.Create(&entity.File2Document{ID: id, FileID: &fileID, DocumentID: &docID}).Error; err != nil {
		t.Fatal(err)
	}
}

func (f *moveFixture) linkExists(t *testing.T, id string) bool {
	t.Helper()
	var n int64
	if err := f.db.Model(&entity.File2Document{}).Where("id = ?", id).Count(&n).Error; err != nil {
		t.Fatal(err)
	}
	return n == 1
}

// lateLink inserts the mapping id once, right after the delete read the
// file's links.
func lateLink(t *testing.T, f *moveFixture, id, fileID, docID string) {
	t.Helper()
	inserted := false
	fileLinksReadSeam = func(got string) {
		if got != fileID || inserted {
			return
		}
		inserted = true
		f.link(t, id, fileID, docID)
	}
	t.Cleanup(func() { fileLinksReadSeam = nil })
}

// L1: the file started linked and a second link commits during the cleanup:
// the delete is refused, the file and the late link stay, the read link goes.
func TestDeleteLink_L1_LateLinkOnALinkedFileRefusesTheDelete(t *testing.T) {
	f := newMoveFixture(t)
	f.link(t, "map-early", "fo", "doc-early")
	lateLink(t, f, "map-late", "fo", "doc-late")
	if err := f.deleteIDs(t, "fo"); !errors.Is(err, ErrFileLinked) {
		t.Fatalf("delete err %v, want ErrFileLinked", err)
	}
	if !f.rowExists(t, "fo") {
		t.Fatal("the file went while a link names it")
	}
	if !f.linkExists(t, "map-late") {
		t.Fatal("the late link was removed with the links the delete read")
	}
	if f.linkExists(t, "map-early") {
		t.Fatal("the link the delete read stays")
	}
}

// L2: the file started unlinked and a link commits before the row step: the
// delete is refused and the link does not dangle.
func TestDeleteLink_L2_LateLinkOnAnUnlinkedFileRefusesTheDelete(t *testing.T) {
	f := newMoveFixture(t)
	lateLink(t, f, "map-late", "fo", "doc-late")
	if err := f.deleteIDs(t, "fo"); !errors.Is(err, ErrFileLinked) {
		t.Fatalf("delete err %v, want ErrFileLinked", err)
	}
	if !f.rowExists(t, "fo") || !f.linkExists(t, "map-late") {
		t.Fatal("the file or its late link went")
	}
}

// L3: the repeat after a refusal deletes the file and the late link.
func TestDeleteLink_L3_RepeatDeletesTheFileAndTheLateLink(t *testing.T) {
	f := newMoveFixture(t)
	f.link(t, "map-early", "fo", "doc-early")
	lateLink(t, f, "map-late", "fo", "doc-late")
	if err := f.deleteIDs(t, "fo"); !errors.Is(err, ErrFileLinked) {
		t.Fatalf("delete err %v, want ErrFileLinked", err)
	}
	if err := f.deleteIDs(t, "fo"); err != nil {
		t.Fatalf("repeat: %v", err)
	}
	if f.rowExists(t, "fo") || f.linkExists(t, "map-late") {
		t.Fatal("the repeat left the file or the late link")
	}
}

// L4 (control): a linked file without a late link is deleted with its link.
func TestDeleteLink_L4_LinkedFileIsDeleted(t *testing.T) {
	f := newMoveFixture(t)
	f.link(t, "map-early", "fo", "doc-early")
	if err := f.deleteIDs(t, "fo"); err != nil {
		t.Fatal(err)
	}
	if f.rowExists(t, "fo") || f.linkExists(t, "map-early") {
		t.Fatal("the file or its link stays")
	}
}

// L5: a late link inside a folder delete stops the folder delete; the folder
// and the linked file stay.
func TestDeleteLink_L5_LateLinkStopsTheFolderDelete(t *testing.T) {
	f := newMoveFixture(t)
	lateLink(t, f, "map-late", "fo-nested", "doc-late")
	if err := f.deleteFolderRows(t, "fo-sub"); !errors.Is(err, ErrFileLinked) {
		t.Fatalf("delete err %v, want ErrFileLinked", err)
	}
	if !f.rowExists(t, "fo-sub") || !f.rowExists(t, "fo-nested") {
		t.Fatal("the folder or the linked file went")
	}
}
