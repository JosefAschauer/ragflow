package file

import (
	"context"
	"errors"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/storage"
)

// Pins of the history and changes readers, RC-153 unit 3 U3
// (docs/develop/audits/rc153_items13_20261116/design.md §2 Q1, §7 "U3").
// History (R7) reads the bucket its item recorded; the changes view (R8)
// hashes a live File at (parent_id, location).

// gettingStorage counts object reads.
type gettingStorage struct {
	storage.Storage
	gets int
}

func (g *gettingStorage) Get(ctx context.Context, bucket, fnm string, tenantID ...string) ([]byte, error) {
	g.gets++
	return g.Storage.Get(ctx, bucket, fnm, tenantID...)
}

func (f *commitGuardFixture) history(t *testing.T, folderID, commitID, fileID string) (string, error) {
	t.Helper()
	data, err := f.svc.GetCommitFileContent(context.Background(), folderID, commitID, fileID)
	return string(data), err
}

// H1: a File in B committed through F is read from B.
func TestCommitReader_H1_HistoryReadsTheItemBucket(t *testing.T) {
	f := newCommitGuardFixture(t)
	change := guardModify("fo-nested")
	commit, err := f.commit(t, guardOwner, guardFO, change)
	if err != nil {
		t.Fatal(err)
	}
	if got, err := f.history(t, guardFO, commit.ID, "fo-nested"); err != nil || got != change.Content {
		t.Fatalf("history read %q, %v; want the committed content", got, err)
	}
}

// H2: an item with a hash and no bucket answers "content address not
// recorded" and reads nothing.
func TestCommitReader_H2_ItemWithoutBucketReadsNothing(t *testing.T) {
	f := newCommitGuardFixture(t)
	getter := &gettingStorage{Storage: f.store}
	storage.GetStorageFactory().SetStorage(getter)
	f.seedCommit(t, "old-layout", guardFO, `{}`)
	hash := contentHash("old layout bytes")
	if err := f.store.Storage.Put(context.Background(), guardFO, objectKeyOf("old layout bytes"), []byte("old layout bytes")); err != nil {
		t.Fatal(err)
	}
	if err := f.db.Create(&entity.FileCommitItem{ID: "old-item", CommitID: "old-layout", FileID: "fo", Operation: "add", NewHash: &hash}).Error; err != nil {
		t.Fatal(err)
	}
	_, err := f.history(t, guardFO, "old-layout", "fo")
	if !errors.Is(err, ErrCommitContentAddressUnknown) || getter.gets != 0 {
		t.Fatalf("err %v, gets %d; want ErrCommitContentAddressUnknown and no read", err, getter.gets)
	}
}

// H3: a delete item is read at its old side.
func TestCommitReader_H3_DeleteItemReadsTheOldSide(t *testing.T) {
	f := newCommitGuardFixture(t)
	change := guardModify("fo")
	if _, err := f.commit(t, guardOwner, guardFO, change); err != nil {
		t.Fatal(err)
	}
	if err := f.db.Where("id = ?", "fo").Delete(&entity.File{}).Error; err != nil {
		t.Fatal(err)
	}
	commit, err := f.commit(t, guardOwner, guardFO, guardDelete("fo"))
	if err != nil {
		t.Fatal(err)
	}
	if got, err := f.history(t, guardFO, commit.ID, "fo"); err != nil || got != change.Content {
		t.Fatalf("history of the delete item %q, %v; want the old content", got, err)
	}
}

// H4: a File committed in F, moved to B and committed again: each version is
// read from the bucket it was written to.
func TestCommitReader_H4_EachVersionFromItsOwnBucket(t *testing.T) {
	f := newCommitGuardFixture(t)
	first := guardModify("fo")
	c1, err := f.commit(t, guardOwner, guardFO, first)
	if err != nil {
		t.Fatal(err)
	}
	if err := f.db.Model(&entity.File{}).Where("id = ?", "fo").Update("parent_id", "fo-sub").Error; err != nil {
		t.Fatal(err)
	}
	second := entity.FileChange{FileID: "fo", FileName: "fo.txt", Operation: "modify", Content: "version two"}
	c2, err := f.commit(t, guardOwner, guardFO, second)
	if err != nil {
		t.Fatal(err)
	}
	if got, err := f.history(t, guardFO, c1.ID, "fo"); err != nil || got != first.Content {
		t.Fatalf("version 1: %q, %v", got, err)
	}
	if got, err := f.history(t, guardFO, c2.ID, "fo"); err != nil || got != second.Content {
		t.Fatalf("version 2: %q, %v", got, err)
	}
}

func (f *commitGuardFixture) changesOf(t *testing.T, folderID string) map[string]string {
	t.Helper()
	diff, err := f.svc.GetUncommittedChanges(context.Background(), folderID)
	if err != nil {
		t.Fatal(err)
	}
	ops := make(map[string]string, len(diff))
	for _, entry := range diff {
		ops[entry.FileID] = entry.Operation
	}
	return ops
}

// V1: a File in B committed through F, then again through B: F's changes
// view reports the newer content as modify.
func TestCommitReader_V1_ChangesViewReadsTheFilesBucket(t *testing.T) {
	f := newCommitGuardFixture(t)
	if _, err := f.commit(t, guardOwner, guardFO, guardModify("fo-nested")); err != nil {
		t.Fatal(err)
	}
	newer := entity.FileChange{FileID: "fo-nested", FileName: "nested.txt", Operation: "add", Content: "through B"}
	if _, err := f.commit(t, guardOwner, "fo-sub", newer); err != nil {
		t.Fatal(err)
	}
	if op := f.changesOf(t, guardFO)["fo-nested"]; op != "modify" {
		t.Fatalf("fo-nested in F's changes: %q, want modify", op)
	}
}

// V2: committed in F, moved to B with the same bytes under a new key; a
// decoy object at (F, new key) holds other bytes. No change is reported.
func TestCommitReader_V2_MovedFileWithSameBytesIsUnchanged(t *testing.T) {
	f := newCommitGuardFixture(t)
	change := guardModify("fo")
	if _, err := f.commit(t, guardOwner, guardFO, change); err != nil {
		t.Fatal(err)
	}
	ctx := context.Background()
	if err := f.store.Storage.Put(ctx, "fo-sub", "fo.txt", []byte(change.Content)); err != nil {
		t.Fatal(err)
	}
	if err := f.store.Storage.Put(ctx, guardFO, "fo.txt", []byte("decoy")); err != nil {
		t.Fatal(err)
	}
	if err := f.db.Model(&entity.File{}).Where("id = ?", "fo").Updates(map[string]interface{}{"parent_id": "fo-sub", "location": "fo.txt"}).Error; err != nil {
		t.Fatal(err)
	}
	if op, ok := f.changesOf(t, guardFO)["fo"]; ok {
		t.Fatalf("fo reported as %q; want no change", op)
	}
}

// V3, V4: a rename-only tree entry (no content committed) is reported as
// add on every scan, for a File in F and in B. V5: a File never committed
// is add (control).
func TestCommitReader_V3toV5_RenameOnlyEntryIsAdd(t *testing.T) {
	f := newCommitGuardFixture(t)
	ctx := context.Background()
	for _, obj := range []struct{ bucket, id string }{{guardFO, "fo"}, {"fo-sub", "fo-nested"}} {
		if err := f.store.Storage.Put(ctx, obj.bucket, "live/"+obj.id, []byte("live bytes")); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := f.commit(t, guardOwner, guardFO, guardRename("fo", "renamed.txt"), guardRename("fo-nested", "renamed-nested.txt")); err != nil {
		t.Fatal(err)
	}
	for scan := 1; scan <= 2; scan++ {
		ops := f.changesOf(t, guardFO)
		for _, id := range []string{"fo", "fo-nested", "fo-sibling"} {
			if ops[id] != "add" {
				t.Fatalf("scan %d: %s is %q, want add", scan, id, ops[id])
			}
		}
	}
}
