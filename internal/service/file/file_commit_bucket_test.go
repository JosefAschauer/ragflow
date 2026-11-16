package file

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/component"
	"ragflow/internal/permission"
	"ragflow/internal/storage"

	"gorm.io/gorm"
)

// Pins of the commit writer, RC-153 unit 3 U2
// (docs/develop/audits/rc153_items13_20261116/design.md §4, §7 "U2").
// Fixture (the guard fixture): commit folder F = folder-o, its subfolder
// B = fo-sub (holding fo-nested), C = B's subfolder fo-sub-c (added here),
// tenant root R; G = folder-g, a folder of O under R (added here).

const (
	bucketC = "fo-sub-c"
	bucketG = "folder-g"
)

func contentHash(content string) string {
	sum := sha256.Sum256([]byte(content))
	return hex.EncodeToString(sum[:])
}

func objectKeyOf(content string) string {
	return dao.FileObjectKeyPrefix + contentHash(content)
}

// addBucketRows adds C under B with a file, and G under R.
func (f *commitGuardFixture) addBucketRows(t *testing.T) {
	t.Helper()
	local := string(entity.FileSourceLocal)
	rows := []entity.File{
		guardFile(bucketC, "fo-sub", guardTenant, guardOwner, "c", FileTypeFolder, local),
		guardFile("fo-c-file", bucketC, guardTenant, guardOwner, "in-c.txt", "txt", local),
		guardFile(bucketG, guardRoot, guardTenant, guardOwner, "g", FileTypeFolder, local),
	}
	for i := range rows {
		if err := f.db.Create(&rows[i]).Error; err != nil {
			t.Fatalf("seed %s: %v", rows[i].ID, err)
		}
	}
}

func (f *commitGuardFixture) objectBytes(t *testing.T, bucket, key string) (string, bool) {
	t.Helper()
	ok, err := f.store.Storage.ObjectExists(context.Background(), bucket, key)
	if err != nil {
		t.Fatalf("stat %s/%s: %v", bucket, key, err)
	}
	if !ok {
		return "", false
	}
	data, err := f.store.Storage.Get(context.Background(), bucket, key)
	if err != nil {
		t.Fatalf("read %s/%s: %v", bucket, key, err)
	}
	return string(data), true
}

// readThroughFile reads a File's content the way the download and parse
// paths do: (parent_id, location) of its row (R1).
func (f *commitGuardFixture) readThroughFile(t *testing.T, id string) string {
	t.Helper()
	row := f.loadFile(t, id)
	data, ok := f.objectBytes(t, row.ParentID, guardLocation(row.Location))
	if !ok {
		t.Fatalf("file %s: no object at (%s, %s)", id, row.ParentID, guardLocation(row.Location))
	}
	return data
}

func (f *commitGuardFixture) itemOf(t *testing.T, commitID, fileID string) entity.FileCommitItem {
	t.Helper()
	var item entity.FileCommitItem
	if err := f.db.Where("commit_id = ? AND file_id = ?", commitID, fileID).Take(&item).Error; err != nil {
		t.Fatalf("item of %s in %s: %v", fileID, commitID, err)
	}
	return item
}

func treeEntryOf(t *testing.T, commit *entity.FileCommit, fileID string) map[string]interface{} {
	t.Helper()
	var tree map[string]map[string]interface{}
	if err := json.Unmarshal([]byte(*commit.TreeState), &tree); err != nil {
		t.Fatalf("tree state: %v", err)
	}
	return tree[fileID]
}

func strOf(p *string) string {
	if p == nil {
		return "<nil>"
	}
	return *p
}

// C1-C4: the object goes to the bucket of the File's own parent folder,
// whatever folder the commit runs through; item and tree entry record it.
func TestCommitBucket_C1toC4_ObjectGoesToTheParentFolder(t *testing.T) {
	cases := []struct {
		name, commitFolder, fileID, bucket string
	}{
		{"C1 X in F through F", guardFO, "fo", guardFO},
		{"C2 X in B through F", guardFO, "fo-nested", "fo-sub"},
		{"C3 X in C through F", guardFO, "fo-c-file", bucketC},
		{"C4 X in a subfolder of R through R", guardRoot, "fo", guardFO},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			f := newCommitGuardFixture(t)
			f.addBucketRows(t)
			change := guardModify(tc.fileID)
			commit, err := f.commit(t, guardOwner, tc.commitFolder, change)
			if err != nil {
				t.Fatal(err)
			}
			key := objectKeyOf(change.Content)
			if data, ok := f.objectBytes(t, tc.bucket, key); !ok || data != change.Content {
				t.Fatalf("object at (%s, %s): %q %v; want the content", tc.bucket, key, data, ok)
			}
			if tc.bucket != tc.commitFolder {
				if _, ok := f.objectBytes(t, tc.commitFolder, key); ok {
					t.Fatalf("object also written to the commit folder %s", tc.commitFolder)
				}
			}
			item := f.itemOf(t, commit.ID, tc.fileID)
			if strOf(item.NewBucket) != tc.bucket {
				t.Fatalf("item new_bucket %s, want %s", strOf(item.NewBucket), tc.bucket)
			}
			if entry := treeEntryOf(t, commit, tc.fileID); entry["bucket"] != tc.bucket {
				t.Fatalf("tree entry bucket %v, want %s", entry["bucket"], tc.bucket)
			}
			if got := f.readThroughFile(t, tc.fileID); got != change.Content {
				t.Fatalf("read through the File row: %q", got)
			}
		})
	}
}

// C2b: a File committed in a subfolder and linked into a dataset is read by
// the parse path (R4, ResolveDocumentStorage) at (B, .objects/S).
func TestCommitBucket_C2b_LinkedDocumentReadsTheCommittedObject(t *testing.T) {
	f := newCommitGuardFixture(t)
	change := guardModify("fo-nested")
	if _, err := f.commit(t, guardOwner, guardFO, change); err != nil {
		t.Fatal(err)
	}
	fileID, docID := "fo-nested", "doc-nested"
	if err := f.db.Create(&entity.File2Document{ID: "f2d-nested", FileID: &fileID, DocumentID: &docID}).Error; err != nil {
		t.Fatal(err)
	}
	name := "nested.txt"
	if err := f.db.Create(&entity.Document{ID: docID, KbID: "kb-x", Name: &name, ParserID: "naive", ParserConfig: entity.JSONMap{},
		Type: "doc", CreatedBy: guardOwner, Suffix: "txt"}).Error; err != nil {
		t.Fatal(err)
	}
	ref, err := component.ResolveDocumentStorage(context.Background(), f.db, docID)
	if err != nil {
		t.Fatal(err)
	}
	if ref.Bucket != "fo-sub" || ref.Path != objectKeyOf(change.Content) {
		t.Fatalf("ResolveDocumentStorage = (%s, %s), want (fo-sub, %s)", ref.Bucket, ref.Path, objectKeyOf(change.Content))
	}
	if data, ok := f.objectBytes(t, ref.Bucket, ref.Path); !ok || data != change.Content {
		t.Fatalf("object at the resolved address: %q %v", data, ok)
	}
}

// C5: a File in B committed twice through F: both objects in B, and the
// second item's old side is B (not the commit folder).
func TestCommitBucket_C5_SecondCommitOldSideIsTheFilesBucket(t *testing.T) {
	f := newCommitGuardFixture(t)
	first := guardModify("fo-nested")
	if _, err := f.commit(t, guardOwner, guardFO, first); err != nil {
		t.Fatal(err)
	}
	second := entity.FileChange{FileID: "fo-nested", FileName: "nested.txt", Operation: "modify", Content: "second version"}
	commit, err := f.commit(t, guardOwner, guardFO, second)
	if err != nil {
		t.Fatal(err)
	}
	for _, c := range []entity.FileChange{first, second} {
		if data, ok := f.objectBytes(t, "fo-sub", objectKeyOf(c.Content)); !ok || data != c.Content {
			t.Fatalf("object of %q missing in B", c.Content)
		}
	}
	item := f.itemOf(t, commit.ID, "fo-nested")
	if strOf(item.OldBucket) != "fo-sub" || strOf(item.OldHash) != contentHash(first.Content) {
		t.Fatalf("second item old side (%s, %s), want (fo-sub, %s)", strOf(item.OldBucket), strOf(item.OldHash), contentHash(first.Content))
	}
}

// C5c: a File in B committed through B, then through F: both objects in B.
func TestCommitBucket_C5c_NestedCommitFoldersShareTheFilesBucket(t *testing.T) {
	f := newCommitGuardFixture(t)
	first := guardModify("fo-nested")
	if _, err := f.commit(t, guardOwner, guardFO, first); err != nil {
		t.Fatal(err)
	}
	second := entity.FileChange{FileID: "fo-nested", FileName: "nested.txt", Operation: "add", Content: "through B"}
	if _, err := f.commit(t, guardOwner, "fo-sub", second); err != nil {
		t.Fatal(err)
	}
	for _, c := range []entity.FileChange{first, second} {
		if data, ok := f.objectBytes(t, "fo-sub", objectKeyOf(c.Content)); !ok || data != c.Content {
			t.Fatalf("object of %q missing in B", c.Content)
		}
	}
}

// C6: X committed in F, moved to B, then modified through F: the new side is
// B, the old side stays F, where the first version was written.
func TestCommitBucket_C6_OldSideKeepsTheBucketOfTheOldVersion(t *testing.T) {
	f := newCommitGuardFixture(t)
	first := guardModify("fo")
	if _, err := f.commit(t, guardOwner, guardFO, first); err != nil {
		t.Fatal(err)
	}
	if err := f.db.Model(&entity.File{}).Where("id = ?", "fo").Update("parent_id", "fo-sub").Error; err != nil {
		t.Fatal(err)
	}
	second := entity.FileChange{FileID: "fo", FileName: "fo.txt", Operation: "modify", Content: "after the move"}
	commit, err := f.commit(t, guardOwner, guardFO, second)
	if err != nil {
		t.Fatal(err)
	}
	item := f.itemOf(t, commit.ID, "fo")
	if strOf(item.NewBucket) != "fo-sub" || strOf(item.OldBucket) != guardFO || strOf(item.OldHash) != contentHash(first.Content) {
		t.Fatalf("item new %s old (%s, %s); want new fo-sub, old (folder-o, %s)",
			strOf(item.NewBucket), strOf(item.OldBucket), strOf(item.OldHash), contentHash(first.Content))
	}
}

// C8: one file_id twice is refused before any object is written, also when
// a valid add comes first.
func TestCommitBucket_C8_DuplicateFileIDRefusedBeforeAnyPut(t *testing.T) {
	cases := map[string][]entity.FileChange{
		"modify and rename":                     {guardModify("fo"), guardRename("fo", "other.txt")},
		"add elsewhere, then modify and rename": {guardAdd("fo-sibling"), guardModify("fo"), guardRename("fo", "other.txt")},
		"add elsewhere, then two modifies":      {guardAdd("fo-sibling"), guardModify("fo"), guardModify("fo")},
	}
	for name, changes := range cases {
		t.Run(name, func(t *testing.T) {
			f := newCommitGuardFixture(t)
			before := f.snapshot(t)
			_, err := f.commit(t, guardOwner, guardFO, changes...)
			f.assertRefused(t, before, err, ErrDuplicateCommitFile)
		})
	}
}

// C9: an add on one File, then the delete of a live File in the folder: the
// delete is refused before the add's object is written.
func TestCommitBucket_C9_LiveDeleteRefusedBeforeAnyPut(t *testing.T) {
	f := newCommitGuardFixture(t)
	f.seedCommit(t, "seed-fo", guardFO, `{"fo":{"hash":"h","location":".objects/h","bucket":"folder-o","name":"fo.txt","size":3,"status":"1","parent_id":"folder-o"}}`)
	before := f.snapshot(t)
	_, err := f.commit(t, guardOwner, guardFO, guardAdd("fo-sibling"), guardDelete("fo"))
	f.assertRefused(t, before, err, ErrDeleteLiveFile)
}

// C10: a caller without Update on the folder learns nothing about a live
// File: the answer is the denial, not ErrDeleteLiveFile.
func TestCommitBucket_C10_LiveDeleteAnswersDenialWithoutFolderUpdate(t *testing.T) {
	f := newCommitGuardFixture(t)
	if err := permission.NewDatabaseChecker(f.db).CheckResource(guardCtx(t, guardMember), permission.ResourceRef{
		Kind: permission.ResourceKindFolder, ID: guardFO,
	}, permission.OperationUpdate); !errors.Is(err, permission.ErrPermissionDenied) {
		t.Fatalf("precondition: M holds no Update on folder-o, got %v", err)
	}
	f.seedCommit(t, "seed-fo", guardFO, `{"fo":{"hash":"h","location":".objects/h","bucket":"folder-o","name":"fo.txt","size":3,"status":"1","parent_id":"folder-o"}}`)
	before := f.snapshot(t)
	_, err := f.commit(t, guardMember, guardFO, guardDelete("fo"))
	f.assertRefused(t, before, err, permission.ErrPermissionDenied)
}

// C11: without storage an add is refused with nothing written; a commit of
// renames only does not need storage (C11c).
func TestCommitBucket_C11_StorageRequiredForContentOnly(t *testing.T) {
	t.Run("C11 add", func(t *testing.T) {
		f := newCommitGuardFixture(t)
		storage.GetStorageFactory().SetStorage(nil)
		before := f.snapshot(t)
		_, err := f.commit(t, guardOwner, guardFO, guardAdd("fo"))
		f.assertRefused(t, before, err, ErrCommitStorageUnavailable)
	})
	t.Run("C11c rename only", func(t *testing.T) {
		f := newCommitGuardFixture(t)
		storage.GetStorageFactory().SetStorage(nil)
		commit, err := f.commit(t, guardOwner, guardFO, guardRename("fo", "renamed.txt"))
		if err != nil {
			t.Fatalf("rename-only commit without storage: %v", err)
		}
		f.assertRenamed(t, commit, "fo", "renamed.txt")
	})
}

// C12: the row step fails after two Puts. The object nothing else names is
// released; the one an earlier commit item names stays readable.
func TestCommitBucket_C12_FailedCommitReleasesOnlyUnnamedObjects(t *testing.T) {
	f := newCommitGuardFixture(t)
	x := entity.FileChange{FileID: "fo", FileName: "fo.txt", Operation: "modify", Content: "x content"}
	y := entity.FileChange{FileID: "fo-sibling", FileName: "sibling.txt", Operation: "modify", Content: "y content"}
	yHash, bucket := contentHash(y.Content), guardFO
	if err := f.store.Storage.Put(context.Background(), guardFO, objectKeyOf(y.Content), []byte(y.Content)); err != nil {
		t.Fatal(err)
	}
	if err := f.db.Create(&entity.FileCommitItem{ID: "earlier-item", CommitID: "earlier", FileID: "other",
		Operation: "add", NewHash: &yHash, NewBucket: &bucket}).Error; err != nil {
		t.Fatal(err)
	}
	injected := errors.New("injected tree-state failure")
	if err := f.db.Callback().Update().Before("gorm:update").Register("test:fail-tree-state", func(tx *gorm.DB) {
		if tx.Statement.Table == "file_commit" {
			_ = tx.AddError(injected)
		}
	}); err != nil {
		t.Fatal(err)
	}
	putsBefore := f.store.puts
	if _, err := f.commit(t, guardOwner, guardFO, x, y); !errors.Is(err, injected) {
		t.Fatalf("commit err %v, want the injected failure", err)
	}
	if f.store.puts-putsBefore != 2 {
		t.Fatalf("puts %d, want both objects written before the failure", f.store.puts-putsBefore)
	}
	if _, ok := f.objectBytes(t, guardFO, objectKeyOf(x.Content)); ok {
		t.Fatal("the failed commit's unnamed object stays")
	}
	if data, ok := f.objectBytes(t, guardFO, objectKeyOf(y.Content)); !ok || data != y.Content {
		t.Fatal("the object an earlier item names was removed")
	}
	var items int64
	if err := f.db.Model(&entity.FileCommitItem{}).Where("commit_id <> ?", "earlier").Count(&items).Error; err != nil || items != 0 {
		t.Fatalf("items of the failed commit: %d %v", items, err)
	}
}

// C13: two Files of one folder with the same content in one commit: one
// object, two items naming it.
func TestCommitBucket_C13_SameContentOneObjectTwoItems(t *testing.T) {
	f := newCommitGuardFixture(t)
	x := entity.FileChange{FileID: "fo", FileName: "fo.txt", Operation: "modify", Content: "shared"}
	y := entity.FileChange{FileID: "fo-sibling", FileName: "sibling.txt", Operation: "modify", Content: "shared"}
	commit, err := f.commit(t, guardOwner, guardFO, x, y)
	if err != nil {
		t.Fatal(err)
	}
	keys, err := f.store.Storage.ListObjects(context.Background(), guardFO)
	if err != nil {
		t.Fatal(err)
	}
	objects := 0
	for _, key := range keys {
		if key == objectKeyOf("shared") {
			objects++
		}
	}
	if objects != 1 {
		t.Fatalf("objects for the shared content: %d (%v), want one", objects, keys)
	}
	for _, id := range []string{"fo", "fo-sibling"} {
		item := f.itemOf(t, commit.ID, id)
		if strOf(item.NewBucket) != guardFO || strOf(item.NewHash) != contentHash("shared") {
			t.Fatalf("item of %s names (%s, %s)", id, strOf(item.NewBucket), strOf(item.NewHash))
		}
	}
}

// C14: the previous tree entry names an object no File and no item names
// (its commit was removed): the new item gets no old side. C14c: with the
// earlier item present, the old side is recorded.
func TestCommitBucket_C14_OldSideOnlyWhenARowStillNamesIt(t *testing.T) {
	const oldHash = "0123456789012345678901234567890123456789012345678901234567890123"
	tree := `{"fo":{"hash":"` + oldHash + `","location":".objects/` + oldHash + `","bucket":"folder-o","name":"fo.txt","size":3,"status":"1","parent_id":"folder-o"},` +
		`"gone":{"hash":"` + oldHash + `","location":".objects/` + oldHash + `","bucket":"folder-o","name":"gone.txt","size":3,"status":"1","parent_id":"folder-o"}}`
	for _, withItem := range []bool{false, true} {
		for _, change := range []entity.FileChange{guardModify("fo"), guardDelete("gone")} {
			name := "C14 " + change.Operation
			if withItem {
				name = "C14c " + change.Operation
			}
			t.Run(name, func(t *testing.T) {
				f := newCommitGuardFixture(t)
				f.seedCommit(t, "seed-fo", guardFO, tree)
				if withItem {
					h, b := oldHash, guardFO
					if err := f.db.Create(&entity.FileCommitItem{ID: "seed-item", CommitID: "seed-fo", FileID: "fo",
						Operation: "add", NewHash: &h, NewBucket: &b}).Error; err != nil {
						t.Fatal(err)
					}
				}
				commit, err := f.commit(t, guardOwner, guardFO, change)
				if err != nil {
					t.Fatal(err)
				}
				item := f.itemOf(t, commit.ID, change.FileID)
				recorded := item.OldHash != nil || item.OldBucket != nil
				if recorded != withItem {
					t.Fatalf("old side (%s, %s), want recorded = %v", strOf(item.OldBucket), strOf(item.OldHash), withItem)
				}
				if withItem && (strOf(item.OldBucket) != guardFO || strOf(item.OldHash) != oldHash) {
					t.Fatalf("old side (%s, %s), want (folder-o, %s)", strOf(item.OldBucket), strOf(item.OldHash), oldHash)
				}
			})
		}
	}
}
