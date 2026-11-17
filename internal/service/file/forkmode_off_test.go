package file

import (
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/ingestion/forkrun"
)

// Off fork mode a move (moveIntoFolder, a GuardDocumentsByID caller added
// after the fork predicate design's enumeration) takes no run lease for a
// linked document of a dataset holding a fork profile: a held lease would
// refuse it. The move copies the object as upstream does.
func TestMoveOffForkModeTakesNoLease(t *testing.T) {
	f := newMoveFixture(t)
	f.putObject(t, guardFO, "live/fo", "fo bytes")
	name := "fo.txt"
	if err := f.db.Create(&entity.Knowledgebase{ID: "kb-fork", TenantID: guardTenant, Name: "fork", CreatedBy: guardOwner,
		Permission: "me", EmbdID: "e", ParserID: "naive"}).Error; err != nil {
		t.Fatal(err)
	}
	if err := f.db.Create(&entity.Document{ID: "doc-fork", KbID: "kb-fork", Name: &name, ParserID: "naive", ParserConfig: entity.JSONMap{},
		Type: "doc", CreatedBy: guardOwner, Suffix: "txt"}).Error; err != nil {
		t.Fatal(err)
	}
	fileID, docID := "fo", "doc-fork"
	if err := f.db.Create(&entity.File2Document{ID: "f2d-fork", FileID: &fileID, DocumentID: &docID}).Error; err != nil {
		t.Fatal(err)
	}
	if err := f.db.Create(&entity.ForkDatasetProfile{KbID: "kb-fork", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	previous := forkrun.RunLocks
	forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return heldRunLock{}, nil }
	t.Cleanup(func() { forkrun.RunLocks = previous })
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, f.db)
	f.mover.copies = 0
	if err := f.move(t, []string{"fo"}, bucketG, ""); err != nil {
		t.Fatalf("move = %v; want upstream's move", err)
	}
	if f.mover.copies != 1 || f.loadFile(t, "fo").ParentID != bucketG {
		t.Fatalf("copies %d, parent %q; want the moved File", f.mover.copies, f.loadFile(t, "fo").ParentID)
	}
}
