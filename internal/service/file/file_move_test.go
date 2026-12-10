package file

import (
	"context"
	"errors"
	"strings"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/storage"

	mysqldialect "gorm.io/driver/mysql"
	"gorm.io/gorm"
)

// Pins of the mover, RC-153 unit 3 U4
// (docs/develop/audits/rc153_items13_20261116/design.md §3.3, §7 "U4").
// Fixture: the guard fixture with C and G (addBucketRows); F = folder-o,
// B = fo-sub, G = folder-g, R = root-t. All moves run as the owner.

// movingStorage counts storage writes and can refuse one Copy.
type movingStorage struct {
	storage.Storage
	copies, removes, puts int
	failCopyFrom          string
}

func (m *movingStorage) Copy(ctx context.Context, srcBucket, srcPath, destBucket, destPath string) bool {
	m.copies++
	if m.failCopyFrom != "" && srcBucket+"/"+srcPath == m.failCopyFrom {
		return false
	}
	return m.Storage.Copy(ctx, srcBucket, srcPath, destBucket, destPath)
}

func (m *movingStorage) Remove(ctx context.Context, bucket, fnm string, tenantID ...string) error {
	m.removes++
	return m.Storage.Remove(ctx, bucket, fnm, tenantID...)
}

func (m *movingStorage) Put(ctx context.Context, bucket, fnm string, binary []byte, tenantID ...string) error {
	m.puts++
	return m.Storage.Put(ctx, bucket, fnm, binary, tenantID...)
}

type moveFixture struct {
	*commitGuardFixture
	files *FileService
	mover *movingStorage
}

func newMoveFixture(t *testing.T) *moveFixture {
	t.Helper()
	f := newCommitGuardFixture(t)
	f.addBucketRows(t)
	if err := f.db.AutoMigrate(&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	mover := &movingStorage{Storage: f.store}
	storage.GetStorageFactory().SetStorage(mover)
	return &moveFixture{commitGuardFixture: f, files: testFileService(), mover: mover}
}

func (f *moveFixture) move(t *testing.T, ids []string, dest, newName string) error {
	t.Helper()
	return f.files.MoveFiles(guardCtx(t, guardOwner), ids, dest, newName)
}

func (f *moveFixture) putObject(t *testing.T, bucket, key, data string) {
	t.Helper()
	if err := f.store.Storage.Put(context.Background(), bucket, key, []byte(data)); err != nil {
		t.Fatal(err)
	}
}

func (f *moveFixture) setLocation(t *testing.T, id, location string) {
	t.Helper()
	if err := f.db.Model(&entity.File{}).Where("id = ?", id).Update("location", location).Error; err != nil {
		t.Fatal(err)
	}
}

func withMoveSeam(t *testing.T, seam func()) {
	t.Helper()
	moveFilesSeam = seam
	t.Cleanup(func() { moveFilesSeam = nil })
}

// M1: a committed File moved to G: the destination has its bytes, the
// committed object stays in F, and the history read works.
func TestMove_M1_CommittedSourceStaysForHistory(t *testing.T) {
	f := newMoveFixture(t)
	change := guardModify("fo")
	commit, err := f.commit(t, guardOwner, guardFO, change)
	if err != nil {
		t.Fatal(err)
	}
	if err := f.move(t, []string{"fo"}, bucketG, ""); err != nil {
		t.Fatal(err)
	}
	if row := f.loadFile(t, "fo"); row.ParentID != bucketG {
		t.Fatalf("fo parent %s, want folder-g", row.ParentID)
	}
	if got := f.readThroughFile(t, "fo"); got != change.Content {
		t.Fatalf("moved File reads %q", got)
	}
	if data, ok := f.objectBytes(t, guardFO, objectKeyOf(change.Content)); !ok || data != change.Content {
		t.Fatal("the committed object in F was removed by the move")
	}
	if got, err := f.svc.GetCommitFileContent(context.Background(), guardFO, commit.ID, "fo"); err != nil || string(got) != change.Content {
		t.Fatalf("history read after the move: %q, %v", got, err)
	}
}

// M2: X moved while sibling Y names the same object (File namer, no items):
// Y stays readable.
func TestMove_M2_SiblingFileNamerKeepsTheObject(t *testing.T) {
	f := newMoveFixture(t)
	f.putObject(t, guardFO, "shared.txt", "shared bytes")
	f.setLocation(t, "fo", "shared.txt")
	f.setLocation(t, "fo-sibling", "shared.txt")
	if err := f.move(t, []string{"fo"}, bucketG, ""); err != nil {
		t.Fatal(err)
	}
	if got := f.readThroughFile(t, "fo-sibling"); got != "shared bytes" {
		t.Fatalf("sibling reads %q", got)
	}
	if got := f.readThroughFile(t, "fo"); got != "shared bytes" {
		t.Fatalf("moved File reads %q", got)
	}
}

// M3: the source is named only by an item's old side: it stays.
func TestMove_M3_OldSideNamerKeepsTheObject(t *testing.T) {
	f := newMoveFixture(t)
	hash, bucket := contentHash("old version"), guardFO
	f.putObject(t, guardFO, objectKeyOf("old version"), "old version")
	f.setLocation(t, "fo", objectKeyOf("old version"))
	if err := f.db.Create(&entity.FileCommitItem{ID: "old-side", CommitID: "c-old", FileID: "other", Operation: "modify",
		OldHash: &hash, OldBucket: &bucket}).Error; err != nil {
		t.Fatal(err)
	}
	if err := f.move(t, []string{"fo"}, bucketG, ""); err != nil {
		t.Fatal(err)
	}
	if _, ok := f.objectBytes(t, guardFO, objectKeyOf("old version")); !ok {
		t.Fatal("the object an item's old side names was removed")
	}
}

// M4: a plain upload moved (control): its source goes.
func TestMove_M4_UnnamedSourceIsRemoved(t *testing.T) {
	f := newMoveFixture(t)
	f.putObject(t, guardFO, "live/fo", "upload bytes")
	if err := f.move(t, []string{"fo"}, bucketG, ""); err != nil {
		t.Fatal(err)
	}
	if _, ok := f.objectBytes(t, guardFO, "live/fo"); ok {
		t.Fatal("the unnamed source object stays after the move")
	}
	if got := f.readThroughFile(t, "fo"); got != "upload bytes" {
		t.Fatalf("moved File reads %q", got)
	}
}

// M5, M11c: X in B committed through F, moved to G, succeeds and reads its
// bytes; Y in F with the same content keeps its own object (each bucket holds
// its own copy).
func TestMove_M5_CommittedSubfolderFileMoves(t *testing.T) {
	f := newMoveFixture(t)
	x := entity.FileChange{FileID: "fo-nested", FileName: "nested.txt", Operation: "modify", Content: "same content"}
	y := entity.FileChange{FileID: "fo", FileName: "fo.txt", Operation: "modify", Content: "same content"}
	commit, err := f.commit(t, guardOwner, guardFO, x, y)
	if err != nil {
		t.Fatal(err)
	}
	if err := f.move(t, []string{"fo-nested"}, bucketG, ""); err != nil {
		t.Fatal(err)
	}
	if got := f.readThroughFile(t, "fo-nested"); got != "same content" {
		t.Fatalf("moved File reads %q", got)
	}
	for _, bucket := range []string{guardFO, "fo-sub"} {
		if _, ok := f.objectBytes(t, bucket, objectKeyOf("same content")); !ok {
			t.Fatalf("object in %s removed", bucket)
		}
	}
	for _, id := range []string{"fo", "fo-nested"} {
		if got, err := f.svc.GetCommitFileContent(context.Background(), guardFO, commit.ID, id); err != nil || string(got) != "same content" {
			t.Fatalf("history of %s: %q, %v", id, got, err)
		}
	}
}

// M6: the row update fails: the row is unchanged, the source intact and the
// destination copy released.
func TestMove_M6_RowFailureReleasesTheCopy(t *testing.T) {
	f := newMoveFixture(t)
	f.putObject(t, guardFO, "live/fo", "upload bytes")
	injected := errors.New("injected file update failure")
	if err := f.db.Callback().Update().Before("gorm:update").Register("test:fail-file-update", func(tx *gorm.DB) {
		if tx.Statement.Table == "file" {
			_ = tx.AddError(injected)
		}
	}); err != nil {
		t.Fatal(err)
	}
	if err := f.move(t, []string{"fo"}, bucketG, ""); !errors.Is(err, injected) {
		t.Fatalf("move err %v, want the injected failure", err)
	}
	if row := f.loadFile(t, "fo"); row.ParentID != guardFO || guardLocation(row.Location) != "live/fo" {
		t.Fatalf("fo row changed: %+v", row)
	}
	if _, ok := f.objectBytes(t, guardFO, "live/fo"); !ok {
		t.Fatal("source removed by a failed move")
	}
	if keys, _ := f.store.Storage.ListObjects(context.Background(), bucketG); len(keys) != 0 {
		t.Fatalf("destination keeps %v after a failed move", keys)
	}
}

// M7: two sources, the second Copy fails: the first source is untouched (its
// row, its object) and its copy is gone.
func TestMove_M7_OneTransactionForTheRequest(t *testing.T) {
	f := newMoveFixture(t)
	f.putObject(t, guardFO, "live/fo", "fo bytes")
	f.putObject(t, guardFO, "live/fo-sibling", "sibling bytes")
	f.mover.failCopyFrom = guardFO + "/live/fo-sibling"
	if err := f.move(t, []string{"fo", "fo-sibling"}, bucketG, ""); err == nil {
		t.Fatal("move succeeded with a failing Copy")
	}
	if row := f.loadFile(t, "fo"); row.ParentID != guardFO || guardLocation(row.Location) != "live/fo" {
		t.Fatalf("first source row changed: %+v", row)
	}
	if _, ok := f.objectBytes(t, guardFO, "live/fo"); !ok {
		t.Fatal("first source object removed")
	}
	if keys, _ := f.store.Storage.ListObjects(context.Background(), bucketG); len(keys) != 0 {
		t.Fatalf("destination keeps %v after a failed move", keys)
	}
}

// M8: a folder with committed children moves by re-parenting: same id,
// children untouched, no storage call, its commits and a child's history
// still read.
func TestMove_M8_FolderMoveReparentsTheRow(t *testing.T) {
	f := newMoveFixture(t)
	change := guardModify("fo-nested")
	commit, err := f.commit(t, guardOwner, "fo-sub", change)
	if err != nil {
		t.Fatal(err)
	}
	before := f.loadFile(t, "fo-nested")
	f.mover.copies, f.mover.removes, f.mover.puts = 0, 0, 0
	if err := f.move(t, []string{"fo-sub"}, bucketG, ""); err != nil {
		t.Fatal(err)
	}
	if row := f.loadFile(t, "fo-sub"); row.ParentID != bucketG {
		t.Fatalf("fo-sub parent %s, want folder-g", row.ParentID)
	}
	if after := f.loadFile(t, "fo-nested"); after.ParentID != before.ParentID || guardLocation(after.Location) != guardLocation(before.Location) {
		t.Fatalf("child changed: %+v -> %+v", before, after)
	}
	if f.mover.copies+f.mover.removes+f.mover.puts != 0 {
		t.Fatalf("storage calls: %d copies, %d removes, %d puts; want none", f.mover.copies, f.mover.removes, f.mover.puts)
	}
	if got, err := f.svc.GetCommitFileContent(context.Background(), "fo-sub", commit.ID, "fo-nested"); err != nil || string(got) != change.Content {
		t.Fatalf("history through the moved folder: %q, %v", got, err)
	}
	if got := f.readThroughFile(t, "fo-nested"); got != change.Content {
		t.Fatalf("child reads %q", got)
	}
}

// M9: a folder sent to its own parent with a new name is renamed in place.
func TestMove_M9_FolderRenameInPlaceKeepsTheID(t *testing.T) {
	f := newMoveFixture(t)
	f.mover.copies, f.mover.removes, f.mover.puts = 0, 0, 0
	if err := f.move(t, []string{"fo-sub"}, guardFO, "renamed-sub"); err != nil {
		t.Fatal(err)
	}
	row := f.loadFile(t, "fo-sub")
	if row.Name != "renamed-sub" || row.ParentID != guardFO {
		t.Fatalf("fo-sub = %+v; want renamed in F", row)
	}
	if f.mover.copies+f.mover.removes+f.mover.puts != 0 {
		t.Fatal("a folder rename touched storage")
	}
	var folders int64
	if err := f.db.Model(&entity.File{}).Where("name = ?", "renamed-sub").Count(&folders).Error; err != nil || folders != 1 {
		t.Fatalf("folders named renamed-sub: %d, %v", folders, err)
	}
}

// M10: the File's location changes between the pre-check and the
// transaction: the bytes moved are those of the new location.
func TestMove_M10_MoverUsesTheLockedLocation(t *testing.T) {
	f := newMoveFixture(t)
	f.putObject(t, guardFO, "live/fo", "stale bytes")
	withMoveSeam(t, func() {
		f.putObject(t, guardFO, "live/fo-v2", "current bytes")
		f.setLocation(t, "fo", "live/fo-v2")
	})
	if err := f.move(t, []string{"fo"}, bucketG, ""); err != nil {
		t.Fatal(err)
	}
	if got := f.readThroughFile(t, "fo"); got != "current bytes" {
		t.Fatalf("moved File reads %q, want the bytes of its current location", got)
	}
}

// M12: the destination key is free of objects and of File rows: an object at
// the first key and a row naming the second key push the choice further.
func TestMove_M12_DestinationKeyAvoidsObjectsAndRows(t *testing.T) {
	f := newMoveFixture(t)
	f.putObject(t, guardFO, "live/fo", "fo bytes")
	f.putObject(t, bucketG, "fo.txt", "existing object")
	row := guardFile("g-row", bucketG, guardTenant, guardOwner, "other.txt", "txt", string(entity.FileSourceLocal))
	taken := "fo(1).txt"
	row.Location = &taken
	if err := f.db.Create(&row).Error; err != nil {
		t.Fatal(err)
	}
	if err := f.move(t, []string{"fo"}, bucketG, ""); err != nil {
		t.Fatal(err)
	}
	moved := f.loadFile(t, "fo")
	if loc := guardLocation(moved.Location); loc == "fo.txt" || loc == taken {
		t.Fatalf("moved File took the occupied key %q", loc)
	}
	if data, _ := f.objectBytes(t, bucketG, "fo.txt"); data != "existing object" {
		t.Fatalf("existing object overwritten: %q", data)
	}
	if got := f.readThroughFile(t, "fo"); got != "fo bytes" {
		t.Fatalf("moved File reads %q", got)
	}
}

// M13: a linked document of a fork-profile dataset with a live run refuses
// the move, and nothing is copied.
func TestMove_M13_LiveForkRunRefusesTheMove(t *testing.T) {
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
	f.mover.copies = 0
	if err := f.move(t, []string{"fo"}, bucketG, ""); !errors.Is(err, forkrun.ErrLeaseUnavailable) {
		t.Fatalf("move err %v, want ErrLeaseUnavailable", err)
	}
	if f.mover.copies != 0 || f.loadFile(t, "fo").ParentID != guardFO {
		t.Fatalf("copies %d; the refused move changed something", f.mover.copies)
	}
}

type heldRunLock struct{}

func (heldRunLock) AcquireWithin(context.Context) (bool, error) { return false, nil }
func (heldRunLock) Renew(context.Context) bool                  { return false }
func (heldRunLock) Release(context.Context) bool                { return true }

// M14: upload, move, then commit (control): the commit writes to the File's
// new parent.
func TestMove_M14_CommitAfterAMoveWritesToTheNewParent(t *testing.T) {
	f := newMoveFixture(t)
	f.putObject(t, guardFO, "live/fo", "upload bytes")
	if err := f.move(t, []string{"fo"}, bucketG, ""); err != nil {
		t.Fatal(err)
	}
	change := entity.FileChange{FileID: "fo", FileName: "fo.txt", Operation: "modify", Content: "after the move"}
	if _, err := f.commit(t, guardOwner, bucketG, change); err != nil {
		t.Fatal(err)
	}
	if data, ok := f.objectBytes(t, bucketG, objectKeyOf(change.Content)); !ok || data != change.Content {
		t.Fatal("the commit after the move did not write to G")
	}
}

// M15: the destination moves under the folder source after the pre-check:
// the check under the lock refuses the move and nothing changes.
func TestMove_M15_CycleCheckedUnderTheLock(t *testing.T) {
	f := newMoveFixture(t)
	withMoveSeam(t, func() {
		if err := f.db.Model(&entity.File{}).Where("id = ?", bucketG).Update("parent_id", "fo-sub").Error; err != nil {
			t.Fatal(err)
		}
	})
	err := f.move(t, []string{"fo-sub"}, bucketG, "")
	if err == nil || !strings.Contains(err.Error(), "own subfolder") {
		t.Fatalf("move err %v, want the subtree refusal", err)
	}
	if row := f.loadFile(t, "fo-sub"); row.ParentID != guardFO {
		t.Fatalf("fo-sub moved to %s", row.ParentID)
	}
}

// M15b: the destination folder is deleted after the pre-check: the move is
// refused with nothing copied.
func TestMove_M15b_DestinationGoneUnderTheLock(t *testing.T) {
	f := newMoveFixture(t)
	f.putObject(t, guardFO, "live/fo", "fo bytes")
	withMoveSeam(t, func() {
		if err := f.db.Where("id = ?", bucketG).Delete(&entity.File{}).Error; err != nil {
			t.Fatal(err)
		}
	})
	f.mover.copies = 0
	if err := f.move(t, []string{"fo"}, bucketG, ""); err == nil {
		t.Fatal("move into a deleted folder succeeded")
	}
	if f.mover.copies != 0 || f.loadFile(t, "fo").ParentID != guardFO {
		t.Fatal("the refused move changed something")
	}
}

// M17: a File named ".objects/<h>" (a commit rename allows "/") moved to G
// gets a key without "/"; a later commit of content h in G leaves its bytes.
func TestMove_M17_DestinationKeyHasNoSlash(t *testing.T) {
	f := newMoveFixture(t)
	f.putObject(t, guardFO, "live/fo", "fo bytes")
	hash := contentHash("committed content")
	if _, err := f.commit(t, guardOwner, guardFO, guardRename("fo", dao.FileObjectKeyPrefix+hash)); err != nil {
		t.Fatal(err)
	}
	if err := f.move(t, []string{"fo"}, bucketG, ""); err != nil {
		t.Fatal(err)
	}
	if loc := guardLocation(f.loadFile(t, "fo").Location); strings.Contains(loc, "/") {
		t.Fatalf("destination key %q contains a slash", loc)
	}
	row := guardFile("g-file", bucketG, guardTenant, guardOwner, "g.txt", "txt", string(entity.FileSourceLocal))
	if err := f.db.Create(&row).Error; err != nil {
		t.Fatal(err)
	}
	if _, err := f.commit(t, guardOwner, bucketG, entity.FileChange{FileID: "g-file", FileName: "g.txt", Operation: "modify", Content: "committed content"}); err != nil {
		t.Fatal(err)
	}
	if got := f.readThroughFile(t, "fo"); got != "fo bytes" {
		t.Fatalf("moved File reads %q after a commit in G", got)
	}
}

// TestLockMoveRowsTakesTheRootFirstOnMySQL pins the lock order of a folder
// move on the MySQL dialect (a dry run, no server; design review r2 R2-1):
// the tenant root row FOR UPDATE in its own first statement, by primary key,
// then the sources, their parents and the destination in one statement
// ordered by id. The lock behaviour itself is pinned on MySQL (M16, DD3).
func TestLockMoveRowsTakesTheRootFirstOnMySQL(t *testing.T) {
	db, err := gorm.Open(mysqldialect.New(mysqldialect.Config{DSN: "u:p@tcp(127.0.0.1:1)/ragflow", SkipInitializeWithVersion: true}),
		&gorm.Config{DryRun: true, DisableAutomaticPing: true})
	if err != nil {
		t.Fatal(err)
	}
	var statements []string
	if err := db.Callback().Query().After("gorm:query").Register("test:sql", func(tx *gorm.DB) {
		statements = append(statements, tx.Statement.SQL.String())
		if rows, ok := tx.Statement.Dest.(*[]*entity.File); ok && len(statements) == 1 {
			*rows = []*entity.File{{ID: "root", ParentID: "root"}}
		}
	}); err != nil {
		t.Fatal(err)
	}
	files := map[string]*entity.File{"a": {ID: "a", ParentID: "p"}}
	if _, err := lockMoveRows(db, []string{"root"}, []string{"a"}, files, "d"); err != nil {
		t.Fatal(err)
	}
	if len(statements) != 2 {
		t.Fatalf("statements %q; want the root lock, then the rest", statements)
	}
	if !strings.HasSuffix(statements[0], "FOR UPDATE") || !strings.Contains(statements[0], "IN (?)") {
		t.Fatalf("first statement %q; want the root row alone FOR UPDATE", statements[0])
	}
	if !strings.HasSuffix(statements[1], "FOR UPDATE") || !strings.Contains(statements[1], "IN (?,?,?)") || !strings.Contains(statements[1], "ORDER BY id") {
		t.Fatalf("second statement %q; want sources, parents and destination FOR UPDATE in id order", statements[1])
	}
}

// M10b: a source re-parented between the pre-check and the transaction
// fails the move with nothing copied: the lock set held its old parent.
func TestMove_M10b_SourceReparentedAfterThePrecheckIsRefused(t *testing.T) {
	f := newMoveFixture(t)
	f.putObject(t, guardFO, "live/fo", "fo bytes")
	withMoveSeam(t, func() {
		if err := f.db.Model(&entity.File{}).Where("id = ?", "fo").Update("parent_id", "fo-sub").Error; err != nil {
			t.Fatal(err)
		}
		f.putObject(t, "fo-sub", "live/fo", "fo bytes")
	})
	f.mover.copies = 0
	if err := f.move(t, []string{"fo"}, bucketG, ""); err == nil {
		t.Fatal("move of a source re-parented after the pre-check succeeded")
	}
	if f.mover.copies != 0 || f.loadFile(t, "fo").ParentID != "fo-sub" {
		t.Fatal("the refused move changed something")
	}
}

// DD2 for initSkillsFolder (RC-153 unit 3 U9): duplicate "skills" folders
// under the root merge into the first: the duplicate's children move to it
// and the duplicate goes.
func TestInitSkillsFolderMergesDuplicates(t *testing.T) {
	f := newMoveFixture(t)
	local := string(entity.FileSourceLocal)
	for _, row := range []entity.File{
		guardFile("skills-k", guardRoot, guardTenant, guardOwner, SkillsFolderName, FileTypeFolder, local),
		guardFile("skills-d", guardRoot, guardTenant, guardOwner, SkillsFolderName, FileTypeFolder, local),
		guardFile("space-under-d", "skills-d", guardTenant, guardOwner, "space", FileTypeFolder, "skill_space"),
	} {
		if err := f.db.Create(&row).Error; err != nil {
			t.Fatal(err)
		}
	}
	existing, err := f.files.fileDAO.Query(context.Background(), dao.DB, SkillsFolderName, guardRoot, guardTenant)
	if err != nil || len(existing) != 2 {
		t.Fatalf("precondition: duplicates %v, %v", existing, err)
	}
	keep, dup := existing[0].ID, existing[1].ID
	if err := f.files.initSkillsFolder(guardCtx(t, guardOwner), guardRoot, guardTenant); err != nil {
		t.Fatal(err)
	}
	var rows []entity.File
	if err := f.db.Where("id = ?", dup).Find(&rows).Error; err != nil || len(rows) != 0 {
		t.Fatalf("duplicate %s stays: %v, %v", dup, rows, err)
	}
	if dup == "skills-d" {
		if row := f.loadFile(t, "space-under-d"); row.ParentID != keep {
			t.Fatalf("space folder parent %s, want %s", row.ParentID, keep)
		}
	}
}

// RC-594: initSkillsFolder merges only folder-typed "skills" rows. A regular
// file named "skills" beside the skills folder is neither merged into nor kept
// in place of it; and listed first, it does not stop two real skills folders
// from merging.
func TestInitSkillsFolderMergesFoldersOnly(t *testing.T) {
	local := string(entity.FileSourceLocal)
	t.Run("a file beside the folder", func(t *testing.T) {
		f := newMoveFixture(t)
		for _, row := range []entity.File{
			guardFile("skills-file", guardRoot, guardTenant, guardOwner, SkillsFolderName, "txt", local),
			guardFile("skills-k", guardRoot, guardTenant, guardOwner, SkillsFolderName, FileTypeFolder, local),
			guardFile("space-under-k", "skills-k", guardTenant, guardOwner, "space", FileTypeFolder, "skill_space"),
		} {
			if err := f.db.Create(&row).Error; err != nil {
				t.Fatal(err)
			}
		}
		if err := f.files.initSkillsFolder(guardCtx(t, guardOwner), guardRoot, guardTenant); err != nil {
			t.Fatal(err)
		}
		if row := f.loadFile(t, "skills-file"); row.Type != "txt" || row.ParentID != guardRoot {
			t.Fatalf("file %+v; want it untouched", row)
		}
		if row := f.loadFile(t, "skills-k"); row.Type != FileTypeFolder || row.ParentID != guardRoot {
			t.Fatalf("skills folder %+v; want it untouched", row)
		}
		if row := f.loadFile(t, "space-under-k"); row.ParentID != "skills-k" {
			t.Fatalf("space folder parent %s, want skills-k", row.ParentID)
		}
	})
	t.Run("a file listed first and two folders", func(t *testing.T) {
		f := newMoveFixture(t)
		for _, row := range []entity.File{
			guardFile("skills-file", guardRoot, guardTenant, guardOwner, SkillsFolderName, "txt", local),
			guardFile("skills-k", guardRoot, guardTenant, guardOwner, SkillsFolderName, FileTypeFolder, local),
			guardFile("skills-d", guardRoot, guardTenant, guardOwner, SkillsFolderName, FileTypeFolder, local),
			guardFile("space-under-d", "skills-d", guardTenant, guardOwner, "space", FileTypeFolder, "skill_space"),
		} {
			if err := f.db.Create(&row).Error; err != nil {
				t.Fatal(err)
			}
		}
		existing, err := f.files.fileDAO.Query(context.Background(), dao.DB, SkillsFolderName, guardRoot, guardTenant)
		if err != nil || len(existing) != 3 || existing[0].ID != "skills-file" {
			t.Fatalf("precondition: Query lists %v, %v; want the file first of three", existing, err)
		}
		keep, dup := existing[1].ID, existing[2].ID
		if err := f.files.initSkillsFolder(guardCtx(t, guardOwner), guardRoot, guardTenant); err != nil {
			t.Fatal(err)
		}
		var rows []entity.File
		if err := f.db.Where("id = ?", dup).Find(&rows).Error; err != nil || len(rows) != 0 {
			t.Fatalf("duplicate folder %s stays: %v, %v", dup, rows, err)
		}
		if row := f.loadFile(t, "skills-file"); row.Type != "txt" || row.ParentID != guardRoot {
			t.Fatalf("file %+v; want it untouched", row)
		}
		if dup == "skills-d" {
			if row := f.loadFile(t, "space-under-d"); row.ParentID != keep {
				t.Fatalf("space folder parent %s, want %s", row.ParentID, keep)
			}
		}
	})
}
