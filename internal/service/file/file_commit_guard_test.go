package file

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/permission"
	"ragflow/internal/permission/testsupport"
	"ragflow/internal/storage"

	"gorm.io/gorm"
)

// Pins of the commit write guard, RC-153 unit 1
// (docs/develop/audits/rc153_commit_authz_20261116/design.md §3 and §5).
// Every pin runs the real permission checker on SQLite.
//
// Actors: tenant guardTenant with owner guardOwner (O) and normal member
// guardMember (M); guardSharer (S) holds a dataset-linked share on "fo";
// guardOutsider (X) has no membership.
const (
	guardTenant        = "tenant-t"
	guardForeignTenant = "tenant-x"
	guardOwner         = "user-o"
	guardMember        = "user-m"
	guardSharer        = "user-s"
	guardOutsider      = "user-x"

	guardRoot   = "root-t"    // R: tenant root, created by O
	guardFO     = "folder-o"  // FO: O's folder under R
	guardFM     = "folder-m"  // FM: M's folder under R
	guardKBRoot = "kb-root"   // .knowledgebase folder under R
	guardKD     = "folder-kd" // KD: a dataset folder under .knowledgebase
)

// countingStorage counts object writes so a refused commit can be shown to
// have written none: object storage has no transaction to roll back.
type countingStorage struct {
	storage.Storage
	puts int
}

func (c *countingStorage) Put(ctx context.Context, bucket, fnm string, binary []byte, tenantID ...string) error {
	c.puts++
	return c.Storage.Put(ctx, bucket, fnm, binary, tenantID...)
}

type commitGuardFixture struct {
	db    *gorm.DB
	store *countingStorage
	svc   *FileCommitService
}

func guardFile(id, parentID, tenantID, createdBy, name, fileType, sourceType string) entity.File {
	location := "live/" + id
	return entity.File{
		ID:         id,
		ParentID:   parentID,
		TenantID:   tenantID,
		CreatedBy:  createdBy,
		Name:       name,
		Type:       fileType,
		SourceType: sourceType,
		Location:   &location,
		Size:       3,
	}
}

func newCommitGuardFixture(t *testing.T) *commitGuardFixture {
	t.Helper()
	db := newCommitAuthTestDB(t)
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	store := &countingStorage{Storage: storage.NewMemoryStorage()}
	factory.SetStorage(store)
	t.Cleanup(func() { factory.SetStorage(previous) })

	seedTenantMembership(t, db, guardOwner, guardTenant, permission.RoleOwner)
	seedTenantMembership(t, db, guardMember, guardTenant, permission.RoleNormal)
	if err := testsupport.PrepareEnterprisePermissionFixture(db, guardTenant, guardOwner, guardMember); err != nil {
		t.Fatalf("prepare permission fixture: %v", err)
	}

	local := string(entity.FileSourceLocal)
	kb := string(entity.FileSourceKnowledgebase)
	rows := []entity.File{
		guardFile(guardRoot, guardRoot, guardTenant, guardOwner, "/", FileTypeFolder, local),

		guardFile(guardFO, guardRoot, guardTenant, guardOwner, "folder-o", FileTypeFolder, local),
		guardFile("fo", guardFO, guardTenant, guardOwner, "fo.txt", "txt", local),
		guardFile("fo-sibling", guardFO, guardTenant, guardOwner, "sibling.txt", "txt", local),
		guardFile("fo-skill", guardFO, guardTenant, guardOwner, "skill.txt", "txt", "skill_space"),
		guardFile("fo-local", guardFO, guardTenant, guardOwner, "local.txt", "txt", "local"),
		guardFile("fo-sub", guardFO, guardTenant, guardOwner, "sub", FileTypeFolder, local),
		guardFile("fo-nested", "fo-sub", guardTenant, guardOwner, "nested.txt", "txt", local),
		guardFile("fo-by-m", guardFO, guardTenant, guardMember, "by-m.txt", "txt", local),
		guardFile("fo-foreign", guardFO, guardForeignTenant, guardOwner, "foreign.txt", "txt", local),
		// A subfolder of FO that M created, holding a file O created: O has
		// no Update on the subfolder, only on the file (P21).
		guardFile("fo-msub", guardFO, guardTenant, guardMember, "member-sub", FileTypeFolder, local),
		guardFile("fo-msub-file", "fo-msub", guardTenant, guardOwner, "in-member-sub.txt", "txt", local),

		guardFile(guardFM, guardRoot, guardTenant, guardMember, "folder-m", FileTypeFolder, local),
		guardFile("fm", guardFM, guardTenant, guardMember, "fm.txt", "txt", local),
		guardFile("fm-by-o", guardFM, guardTenant, guardOwner, "by-o.txt", "txt", local),
		guardFile("fm-foreign", guardFM, guardForeignTenant, guardMember, "foreign.txt", "txt", local),
		guardFile("fm-sub-by-o", guardFM, guardTenant, guardOwner, "sub-by-o", FileTypeFolder, local),
		guardFile("fm-kb-by-o", guardFM, guardTenant, guardOwner, "kb-by-o.pdf", "pdf", kb),

		guardFile(guardKBRoot, guardRoot, guardTenant, guardOwner, ".knowledgebase", FileTypeFolder, "system"),
		guardFile(guardKD, guardKBRoot, guardTenant, guardOwner, "dataset", FileTypeFolder, kb),
		guardFile("k", guardKD, guardTenant, guardOwner, "k.pdf", "pdf", kb),
	}
	for i := range rows {
		if err := db.Create(&rows[i]).Error; err != nil {
			t.Fatalf("seed file %s: %v", rows[i].ID, err)
		}
	}
	return &commitGuardFixture{db: db, store: store, svc: NewFileCommitService()}
}

func guardCtx(t *testing.T, userID string) context.Context {
	t.Helper()
	return permission.WithIdentity(t.Context(), userID, guardTenant)
}

func guardModify(id string) entity.FileChange {
	return entity.FileChange{FileID: id, FileName: id, Operation: "modify", Content: "new content of " + id}
}

func guardAdd(id string) entity.FileChange {
	return entity.FileChange{FileID: id, FileName: id, Operation: "add", Content: "added content of " + id}
}

func guardRename(id, newName string) entity.FileChange {
	return entity.FileChange{FileID: id, Operation: "rename", NewName: newName}
}

func guardDelete(id string) entity.FileChange {
	return entity.FileChange{FileID: id, FileName: id, Operation: "delete"}
}

// commit runs CreateCommit with the context user as the author.
func (f *commitGuardFixture) commit(t *testing.T, userID, folderID string, changes ...entity.FileChange) (*entity.FileCommit, error) {
	t.Helper()
	return f.svc.CreateCommit(guardCtx(t, userID), folderID, userID, "guard pin", changes)
}

// seedCommit records a previous commit of folderID with the given tree state.
func (f *commitGuardFixture) seedCommit(t *testing.T, id, folderID, tree string) {
	t.Helper()
	row := &entity.FileCommit{ID: id, FolderID: folderID, Message: "seed", AuthorID: guardOwner, TreeState: &tree}
	if err := f.db.Create(row).Error; err != nil {
		t.Fatalf("seed commit %s: %v", id, err)
	}
}

type commitGuardSnapshot struct {
	files   map[string]entity.File
	commits int64
	items   int64
	puts    int
}

func guardLocation(location *string) string {
	if location == nil {
		return "<nil>"
	}
	return *location
}

func (f *commitGuardFixture) snapshot(t *testing.T) commitGuardSnapshot {
	t.Helper()
	var rows []entity.File
	if err := f.db.Find(&rows).Error; err != nil {
		t.Fatalf("load files: %v", err)
	}
	snap := commitGuardSnapshot{files: make(map[string]entity.File, len(rows)), puts: f.store.puts}
	for _, row := range rows {
		snap.files[row.ID] = row
	}
	if err := f.db.Model(&entity.FileCommit{}).Count(&snap.commits).Error; err != nil {
		t.Fatalf("count commits: %v", err)
	}
	if err := f.db.Model(&entity.FileCommitItem{}).Count(&snap.items).Error; err != nil {
		t.Fatalf("count commit items: %v", err)
	}
	return snap
}

// assertRefused checks the four facts every refusal pin asserts: the
// sentinel, no commit or item row, every File row unchanged, and no object
// written.
func (f *commitGuardFixture) assertRefused(t *testing.T, before commitGuardSnapshot, err, want error) {
	t.Helper()
	if !errors.Is(err, want) {
		t.Fatalf("CreateCommit error = %v, want %v", err, want)
	}
	after := f.snapshot(t)
	if after.puts != before.puts {
		t.Fatalf("refused commit wrote %d objects", after.puts-before.puts)
	}
	if after.commits != before.commits {
		t.Fatalf("refused commit left %d commit rows", after.commits-before.commits)
	}
	if after.items != before.items {
		t.Fatalf("refused commit left %d commit item rows", after.items-before.items)
	}
	for id, was := range before.files {
		now, ok := after.files[id]
		if !ok {
			t.Fatalf("file %s disappeared", id)
		}
		if now.Name != was.Name || now.ParentID != was.ParentID || now.TenantID != was.TenantID ||
			now.Size != was.Size || guardLocation(now.Location) != guardLocation(was.Location) {
			t.Fatalf("file %s changed by a refused commit: %+v -> %+v", id, was, now)
		}
	}
}

func (f *commitGuardFixture) loadFile(t *testing.T, id string) entity.File {
	t.Helper()
	var row entity.File
	if err := f.db.Where("id = ?", id).First(&row).Error; err != nil {
		t.Fatalf("reload %s: %v", id, err)
	}
	return row
}

// assertModified checks that a modify or add of id wrote the row and the
// tree state, and that its object was stored.
func (f *commitGuardFixture) assertModified(t *testing.T, commit *entity.FileCommit, change entity.FileChange, putsBefore int) {
	t.Helper()
	row := f.loadFile(t, change.FileID)
	if row.Size != int64(len(change.Content)) {
		t.Fatalf("file %s size = %d, want %d", change.FileID, row.Size, len(change.Content))
	}
	if guardLocation(row.Location) == "live/"+change.FileID {
		t.Fatalf("file %s location was not updated", change.FileID)
	}
	if f.store.puts <= putsBefore {
		t.Fatalf("accepted commit of %s wrote no object", change.FileID)
	}
	entry := guardTreeEntry(t, commit, change.FileID)
	if entry["status"] != "1" || entry["location"] != guardLocation(row.Location) {
		t.Fatalf("tree entry of %s = %v, want status 1 and location %s", change.FileID, entry, guardLocation(row.Location))
	}
}

// assertRenamed checks that a rename of id wrote the row and the tree state.
func (f *commitGuardFixture) assertRenamed(t *testing.T, commit *entity.FileCommit, id, wantName string) {
	t.Helper()
	if row := f.loadFile(t, id); row.Name != wantName {
		t.Fatalf("file %s name = %q, want %q", id, row.Name, wantName)
	}
	if entry := guardTreeEntry(t, commit, id); entry["name"] != wantName {
		t.Fatalf("tree entry of %s = %v, want name %q", id, entry, wantName)
	}
}

func guardTreeEntry(t *testing.T, commit *entity.FileCommit, id string) map[string]interface{} {
	t.Helper()
	if commit == nil || commit.TreeState == nil {
		t.Fatalf("commit has no tree state")
	}
	var state map[string]map[string]interface{}
	if err := json.Unmarshal([]byte(*commit.TreeState), &state); err != nil {
		t.Fatalf("unmarshal tree state: %v", err)
	}
	entry, ok := state[id]
	if !ok {
		t.Fatalf("tree state has no entry for %s: %v", id, state)
	}
	return entry
}

// ── U1: identity (G0) and Update on the commit folder (G1) ──────────────────

// P1: a member holds Read and Create on the tenant root, not Update. A file
// the member may write does not make the root writable.
func TestCommitAuthz_P1_MemberCannotCommitOnTenantRoot(t *testing.T) {
	for _, change := range []entity.FileChange{guardModify("fm"), guardRename("fm", "renamed.txt")} {
		t.Run(change.Operation, func(t *testing.T) {
			f := newCommitGuardFixture(t)
			if err := permission.NewDatabaseChecker(f.db).CheckResource(guardCtx(t, guardMember), permission.ResourceRef{
				Kind: permission.ResourceKindFile, ID: "fm",
			}, permission.OperationUpdate); err != nil {
				t.Fatalf("precondition: member holds Update on fm, got %v", err)
			}
			before := f.snapshot(t)
			_, err := f.commit(t, guardMember, guardRoot, change)
			f.assertRefused(t, before, err, permission.ErrPermissionDenied)
		})
	}
}

// guardGoneTree is a root tree state with an entry whose live row is gone.
const guardGoneTree = `{"gone-d":{"hash":"hd","location":".objects/hd","name":"gone.txt","size":3,"status":"1","parent_id":"root-t"}}`

// P2: a delete-only change writes no File row but rewrites the folder's tree
// state, so it needs Update on the folder too.
func TestCommitAuthz_P2_MemberCannotTombstoneOnTenantRoot(t *testing.T) {
	f := newCommitGuardFixture(t)
	f.seedCommit(t, "seed-root", guardRoot, guardGoneTree)
	before := f.snapshot(t)
	_, err := f.commit(t, guardMember, guardRoot, guardDelete("gone-d"))
	f.assertRefused(t, before, err, permission.ErrPermissionDenied)
}

// P2c: positive control for P2 on the same fixture: the folder owner records
// the tombstone.
func TestCommitAuthz_P2c_OwnerTombstonesOnTenantRoot(t *testing.T) {
	f := newCommitGuardFixture(t)
	f.seedCommit(t, "seed-root", guardRoot, guardGoneTree)
	commit, err := f.commit(t, guardOwner, guardRoot, guardDelete("gone-d"))
	if err != nil {
		t.Fatalf("owner delete-only commit on root: %v", err)
	}
	if entry := guardTreeEntry(t, commit, "gone-d"); entry["status"] != "0" {
		t.Fatalf("tombstone status = %v, want 0", entry["status"])
	}
}

// P3: the tenant owner still commits on the root.
func TestCommitAuthz_P3_OwnerCommitsOnTenantRoot(t *testing.T) {
	f := newCommitGuardFixture(t)
	change := guardModify("fo")
	commit, err := f.commit(t, guardOwner, guardRoot, change)
	if err != nil {
		t.Fatalf("owner commit on root: %v", err)
	}
	f.assertModified(t, commit, change, 0)
}

// P12: a dataset-linked share on a File gives no access to the folder it is
// committed under.
func TestCommitAuthz_P12_FileShareGrantsNoFolderWrite(t *testing.T) {
	f := newCommitGuardFixture(t)
	valid := string(entity.StatusValid)
	seedTenantMembership(t, f.db, guardSharer, "tenant-s", permission.RoleOwner)
	dataset := &entity.Knowledgebase{ID: "kb-s", TenantID: "tenant-s", Name: "S", EmbdID: "embedding", Permission: string(entity.TenantPermissionMe), CreatedBy: guardSharer, Status: &valid}
	if err := f.db.Create(dataset).Error; err != nil {
		t.Fatalf("seed dataset: %v", err)
	}
	document := &entity.Document{ID: "doc-s", KbID: "kb-s", ParserID: "general", ParserConfig: entity.JSONMap{}, SourceType: "local", Type: "txt", CreatedBy: guardSharer, Suffix: "txt", Status: &valid}
	if err := f.db.Create(document).Error; err != nil {
		t.Fatalf("seed document: %v", err)
	}
	fileID, documentID := "fo", "doc-s"
	if err := f.db.Create(&entity.File2Document{ID: "link-fo", FileID: &fileID, DocumentID: &documentID}).Error; err != nil {
		t.Fatalf("seed link: %v", err)
	}
	if err := permission.NewDatabaseChecker(f.db).CheckResource(guardCtx(t, guardSharer), permission.ResourceRef{
		Kind: permission.ResourceKindFile, ID: "fo",
	}, permission.OperationUpdate); err != nil {
		t.Fatalf("precondition: the share grants Update on fo, got %v", err)
	}

	before := f.snapshot(t)
	_, err := f.commit(t, guardSharer, guardFO, guardModify("fo"))
	f.assertRefused(t, before, err, permission.ErrPermissionDenied)
}

// P13: the service does not rely on the handler's folder prefilter.
func TestCommitAuthz_P13_NonMemberDenied(t *testing.T) {
	f := newCommitGuardFixture(t)
	before := f.snapshot(t)
	_, err := f.commit(t, guardOutsider, guardFO, guardModify("fo"))
	f.assertRefused(t, before, err, permission.ErrPermissionDenied)
}

// P14: the checker authorizes the context identity and the commit records
// authorID; G0 makes them the same user before anything is read.
func TestCommitAuthz_P14_IdentityMustMatchAuthor(t *testing.T) {
	t.Run("no user in context", func(t *testing.T) {
		f := newCommitGuardFixture(t)
		// An unknown folder: only an identity check placed before the
		// folder lookup answers ErrUnauthenticated here.
		for _, folderID := range []string{"no-such-folder", guardFO} {
			before := f.snapshot(t)
			_, err := f.svc.CreateCommit(t.Context(), folderID, guardOwner, "guard pin", []entity.FileChange{guardModify("fo")})
			f.assertRefused(t, before, err, permission.ErrUnauthenticated)
		}
	})
	t.Run("context owner, author member", func(t *testing.T) {
		f := newCommitGuardFixture(t)
		before := f.snapshot(t)
		_, err := f.svc.CreateCommit(guardCtx(t, guardOwner), guardFO, guardMember, "guard pin", []entity.FileChange{guardModify("fo")})
		f.assertRefused(t, before, err, permission.ErrPermissionDenied)
	})
	t.Run("context member, author owner", func(t *testing.T) {
		f := newCommitGuardFixture(t)
		before := f.snapshot(t)
		_, err := f.svc.CreateCommit(guardCtx(t, guardMember), guardFO, guardOwner, "guard pin", []entity.FileChange{guardModify("fo")})
		f.assertRefused(t, before, err, permission.ErrPermissionDenied)
	})
}

// ── U2: tenant (G2), Update on the File (G3), not a folder (G4), LOCAL (G5) ──

// requireUpdate asserts a pin precondition: userID holds Update on the row, so
// a denial in the pin comes from the guard under test and not from G3.
func (f *commitGuardFixture) requireUpdate(t *testing.T, userID string, kind permission.ResourceKind, id string) {
	t.Helper()
	if err := permission.NewDatabaseChecker(f.db).CheckResource(guardCtx(t, userID), permission.ResourceRef{Kind: kind, ID: id}, permission.OperationUpdate); err != nil {
		t.Fatalf("precondition: %s holds Update on %s, got %v", userID, id, err)
	}
}

// P0: positive control for every pin run as the member. The context tenant
// varies: G2 compares with the folder's tenant, never the caller's.
func TestCommitAuthz_P0_MemberCommitsOnOwnFolder(t *testing.T) {
	for _, contextTenant := range []string{guardTenant, "tenant-other"} {
		t.Run(contextTenant, func(t *testing.T) {
			f := newCommitGuardFixture(t)
			ctx := permission.WithIdentity(t.Context(), guardMember, contextTenant)

			modify := guardModify("fm")
			commit, err := f.svc.CreateCommit(ctx, guardFM, guardMember, "guard pin", []entity.FileChange{modify})
			if err != nil {
				t.Fatalf("member modify on own folder: %v", err)
			}
			f.assertModified(t, commit, modify, 0)

			commit, err = f.svc.CreateCommit(ctx, guardFM, guardMember, "guard pin", []entity.FileChange{guardRename("fm", "fm-renamed.txt")})
			if err != nil {
				t.Fatalf("member rename on own folder: %v", err)
			}
			f.assertRenamed(t, commit, "fm", "fm-renamed.txt")
		})
	}
}

// P4: Update on the folder does not cover a File in it that the caller cannot
// write.
func TestCommitAuthz_P4_FolderUpdateDoesNotCoverOthersFile(t *testing.T) {
	f := newCommitGuardFixture(t)
	before := f.snapshot(t)
	_, err := f.commit(t, guardMember, guardFM, guardModify("fm-by-o"))
	f.assertRefused(t, before, err, permission.ErrPermissionDenied)
}

// P5: a row of another tenant inside the folder's tree is refused even when
// the caller holds Update on it.
func TestCommitAuthz_P5_ForeignTenantRowRefused(t *testing.T) {
	f := newCommitGuardFixture(t)
	f.requireUpdate(t, guardMember, permission.ResourceKindFile, "fm-foreign")
	before := f.snapshot(t)
	_, err := f.commit(t, guardMember, guardFM, guardModify("fm-foreign"))
	f.assertRefused(t, before, err, permission.ErrPermissionDenied)
}

// P6: a knowledgebase File belongs to its document; neither the dataset
// folder nor the root takes a commit change on it.
func TestCommitAuthz_P6_KnowledgebaseFileRefused(t *testing.T) {
	for _, folderID := range []string{guardKD, guardRoot} {
		for _, change := range []entity.FileChange{guardModify("k"), guardRename("k", "renamed.pdf")} {
			t.Run(folderID+"/"+change.Operation, func(t *testing.T) {
				f := newCommitGuardFixture(t)
				before := f.snapshot(t)
				_, err := f.commit(t, guardOwner, folderID, change)
				f.assertRefused(t, before, err, ErrCommitTargetNotLocal)
			})
		}
	}
}

// P7: LOCAL is an allow-list; a source type other than "" and "local" is
// refused, not only "knowledgebase".
func TestCommitAuthz_P7_SkillSpaceSourceRefused(t *testing.T) {
	f := newCommitGuardFixture(t)
	before := f.snapshot(t)
	_, err := f.commit(t, guardOwner, guardFO, guardModify("fo-skill"))
	f.assertRefused(t, before, err, ErrCommitTargetNotLocal)
}

// P8: source_type "local" is LOCAL.
func TestCommitAuthz_P8_LocalSourceAccepted(t *testing.T) {
	f := newCommitGuardFixture(t)
	change := guardModify("fo-local")
	commit, err := f.commit(t, guardOwner, guardFO, change)
	if err != nil {
		t.Fatalf("commit on a local-source file: %v", err)
	}
	f.assertModified(t, commit, change, 0)
}

// P9: a folder row takes no content and is not renamed by a commit.
func TestCommitAuthz_P9_SubfolderTargetRefused(t *testing.T) {
	for _, change := range []entity.FileChange{guardModify("fo-sub"), guardRename("fo-sub", "renamed")} {
		t.Run(change.Operation, func(t *testing.T) {
			f := newCommitGuardFixture(t)
			before := f.snapshot(t)
			_, err := f.commit(t, guardOwner, guardFO, change)
			f.assertRefused(t, before, err, ErrCommitTargetNotFile)
		})
	}
}

// P10: the commit folder itself is a target like any other; the ancestry
// shortcut for id == folderID does not bypass G2-G5.
func TestCommitAuthz_P10_CommitFolderAsTargetRefused(t *testing.T) {
	for _, folderID := range []string{guardFO, guardRoot} {
		t.Run(folderID, func(t *testing.T) {
			f := newCommitGuardFixture(t)
			before := f.snapshot(t)
			_, err := f.commit(t, guardOwner, folderID, guardRename(folderID, "renamed"))
			f.assertRefused(t, before, err, ErrCommitTargetNotFile)
		})
	}
}

// P11: a caller without Update on a row is denied before its type or source
// is looked at, so the answer discloses neither.
func TestCommitAuthz_P11_DenialBeforeKindChecks(t *testing.T) {
	for _, id := range []string{"fm-sub-by-o", "fm-kb-by-o"} {
		t.Run(id, func(t *testing.T) {
			f := newCommitGuardFixture(t)
			before := f.snapshot(t)
			_, err := f.commit(t, guardMember, guardFM, guardModify(id))
			f.assertRefused(t, before, err, permission.ErrPermissionDenied)
		})
	}
}

// P15: an ID with any operation other than delete is row-writing, whatever
// the order of its operations.
func TestCommitAuthz_P15_DeleteDoesNotExemptRowWritingID(t *testing.T) {
	orders := map[string][]entity.FileChange{
		"delete then rename": {guardDelete("k"), guardRename("k", "renamed.pdf")},
		"rename then delete": {guardRename("k", "renamed.pdf"), guardDelete("k")},
	}
	for name, changes := range orders {
		t.Run(name, func(t *testing.T) {
			f := newCommitGuardFixture(t)
			before := f.snapshot(t)
			_, err := f.commit(t, guardOwner, guardKD, changes...)
			f.assertRefused(t, before, err, ErrCommitTargetNotLocal)
		})
	}
}

// P16: an unknown operation gets the full guard. The target is in the
// folder's previous tree state, so the history check alone would pass it.
func TestCommitAuthz_P16_UnknownOperationIsRowWriting(t *testing.T) {
	f := newCommitGuardFixture(t)
	f.seedCommit(t, "seed-fm", guardFM, `{"fm-by-o":{"hash":"h","location":".objects/h","name":"by-o.txt","size":3,"status":"1","parent_id":"folder-m"}}`)
	before := f.snapshot(t)
	_, err := f.commit(t, guardMember, guardFM, entity.FileChange{FileID: "fm-by-o", FileName: "by-o.txt", Operation: "touch"})
	f.assertRefused(t, before, err, permission.ErrPermissionDenied)
}

// P21: a LOCAL file in a subfolder is committed without Update being asked on
// its ancestors. "fo-msub-file" sits in a subfolder O cannot update, so a
// guard that demanded Update on ancestors would refuse it. One change per
// commit: a commit holds one item per file.
func TestCommitAuthz_P21_FileInSubfolderAccepted(t *testing.T) {
	for _, id := range []string{"fo-nested", "fo-msub-file"} {
		t.Run(id, func(t *testing.T) {
			f := newCommitGuardFixture(t)
			if id == "fo-msub-file" {
				if err := permission.NewDatabaseChecker(f.db).CheckResource(guardCtx(t, guardOwner), permission.ResourceRef{
					Kind: permission.ResourceKindFolder, ID: "fo-msub",
				}, permission.OperationUpdate); !errors.Is(err, permission.ErrPermissionDenied) {
					t.Fatalf("precondition: O holds no Update on fo-msub, got %v", err)
				}
			}
			for _, change := range []entity.FileChange{guardAdd(id), guardModify(id)} {
				putsBefore := f.store.puts
				commit, err := f.commit(t, guardOwner, guardFO, change)
				if err != nil {
					t.Fatalf("%s of a file in a subfolder: %v", change.Operation, err)
				}
				f.assertModified(t, commit, change, putsBefore)
			}
			commit, err := f.commit(t, guardOwner, guardFO, guardRename(id, "renamed-"+id+".txt"))
			if err != nil {
				t.Fatalf("rename of a file in a subfolder: %v", err)
			}
			f.assertRenamed(t, commit, id, "renamed-"+id+".txt")
		})
	}
}

// P22: every target is checked before the first object write. A valid add
// comes first; the refused change second must leave no object behind.
func TestCommitAuthz_P22_AllTargetsCheckedBeforeObjectWrites(t *testing.T) {
	cases := []struct {
		guard  string
		change entity.FileChange
		want   error
	}{
		{"G2 tenant", guardModify("fo-foreign"), permission.ErrPermissionDenied},
		{"G3 file permission", guardModify("fo-by-m"), permission.ErrPermissionDenied},
		{"G4 not a folder", guardModify("fo-sub"), ErrCommitTargetNotFile},
		{"G5 local", guardModify("fo-skill"), ErrCommitTargetNotLocal},
		{"G6 rename collision", guardRename("fo-local", "sibling.txt"), ErrInvalidRenameTarget},
	}
	for _, tc := range cases {
		t.Run(tc.guard, func(t *testing.T) {
			f := newCommitGuardFixture(t)
			if tc.guard == "G2 tenant" {
				f.requireUpdate(t, guardOwner, permission.ResourceKindFile, "fo-foreign")
			}
			before := f.snapshot(t)
			_, err := f.commit(t, guardOwner, guardFO, guardAdd("fo"), tc.change)
			f.assertRefused(t, before, err, tc.want)
		})
	}
}

// P23: G3 covers every permission batch, not only the first. The commit holds
// one full batch of permitted targets; the last target sits in the second
// batch. A forbidden one there refuses the whole commit with nothing written;
// a permitted one there lets it through (positive control across batches).
func TestCommitAuthz_P23_G3CoversEveryPermissionBatch(t *testing.T) {
	cases := []struct {
		name string
		last string
		want error
	}{
		{"forbidden in second batch", "fo-by-m", permission.ErrPermissionDenied},
		{"permitted in second batch", "fo", nil},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			f := newCommitGuardFixture(t)
			local := string(entity.FileSourceLocal)
			changes := make([]entity.FileChange, 0, commitPermissionBatchSize+1)
			for i := 0; i < commitPermissionBatchSize; i++ {
				id := fmt.Sprintf("bulk-%04d", i)
				row := guardFile(id, guardFO, guardTenant, guardOwner, id+".txt", "txt", local)
				if err := f.db.Create(&row).Error; err != nil {
					t.Fatalf("seed file %s: %v", id, err)
				}
				changes = append(changes, guardModify(id))
			}
			changes = append(changes, guardModify(tc.last))
			before := f.snapshot(t)
			commit, err := f.commit(t, guardOwner, guardFO, changes...)
			if tc.want != nil {
				f.assertRefused(t, before, err, tc.want)
				return
			}
			if err != nil {
				t.Fatalf("CreateCommit across two permission batches: %v", err)
			}
			if commit.FileCount != commitPermissionBatchSize+1 {
				t.Fatalf("commit FileCount = %d, want %d", commit.FileCount, commitPermissionBatchSize+1)
			}
			if puts := f.store.puts - before.puts; puts != commitPermissionBatchSize+1 {
				t.Fatalf("commit wrote %d objects, want %d", puts, commitPermissionBatchSize+1)
			}
		})
	}
}

// P11b: all permission checks run over every target before any kind check. A
// target the caller may update but that fails G4 or G5 comes first; a target
// the caller may not update comes second. The answer is the denial, so the
// checks run guard by guard across all targets, not target by target.
func TestCommitAuthz_P11b_PermissionChecksPrecedeKindChecksAcrossTargets(t *testing.T) {
	cases := []struct {
		name  string
		first string
	}{
		{"G4 target first", "fo-sub"},
		{"G5 target first", "fo-skill"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			f := newCommitGuardFixture(t)
			f.requireUpdate(t, guardOwner, permission.ResourceKindFolder, "fo-sub")
			f.requireUpdate(t, guardOwner, permission.ResourceKindFile, "fo-skill")
			before := f.snapshot(t)
			_, err := f.commit(t, guardOwner, guardFO, guardModify(tc.first), guardModify("fo-by-m"))
			f.assertRefused(t, before, err, permission.ErrPermissionDenied)
		})
	}
}

// ── U3: rename collisions (G6) ──────────────────────────────────────────────

// P17: a rename onto a sibling's name is refused, ignoring case.
func TestCommitAuthz_P17_RenameOntoSiblingRefused(t *testing.T) {
	f := newCommitGuardFixture(t)
	before := f.snapshot(t)
	_, err := f.commit(t, guardOwner, guardFO, guardRename("fo", "SIBLING.TXT"))
	f.assertRefused(t, before, err, ErrInvalidRenameTarget)
}

// P18: two files of one commit may not end on one name under one parent;
// the same name under two parents is fine.
func TestCommitAuthz_P18_InCommitDuplicateNames(t *testing.T) {
	t.Run("same parent", func(t *testing.T) {
		f := newCommitGuardFixture(t)
		before := f.snapshot(t)
		_, err := f.commit(t, guardOwner, guardFO, guardRename("fo", "same.txt"), guardRename("fo-sibling", "SAME.txt"))
		f.assertRefused(t, before, err, ErrInvalidRenameTarget)
	})
	t.Run("two parents", func(t *testing.T) {
		f := newCommitGuardFixture(t)
		commit, err := f.commit(t, guardOwner, guardFO, guardRename("fo", "same.txt"), guardRename("fo-nested", "same.txt"))
		if err != nil {
			t.Fatalf("same name under two parents: %v", err)
		}
		f.assertRenamed(t, commit, "fo", "same.txt")
		f.assertRenamed(t, commit, "fo-nested", "same.txt")
	})
}

// authorize runs the guard alone inside a transaction, as CreateCommit does.
// P18b needs it: file_commit_item has a unique (commit_id, file_id) index, so
// a commit with two changes on one file is refused at the item insert after
// the guard, whatever the guard decided.
func (f *commitGuardFixture) authorize(t *testing.T, folderID string, changes ...entity.FileChange) error {
	t.Helper()
	ctx := guardCtx(t, guardOwner)
	return f.db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		return f.svc.authorizeCommitFiles(ctx, tx, folderID, guardOwner, changes, map[string]interface{}{})
	})
}

// P18b: a file renamed twice is judged on its final name only, and never
// collides with itself.
func TestCommitAuthz_P18b_FinalNameDecides(t *testing.T) {
	cases := []struct {
		name    string
		changes []entity.FileChange
		want    error
	}{
		{"twice to the same free name", []entity.FileChange{guardRename("fo", "free.txt"), guardRename("fo", "free.txt")}, nil},
		{"sibling name then free name", []entity.FileChange{guardRename("fo", "sibling.txt"), guardRename("fo", "free.txt")}, nil},
		{"free name then sibling name", []entity.FileChange{guardRename("fo", "free.txt"), guardRename("fo", "sibling.txt")}, ErrInvalidRenameTarget},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			f := newCommitGuardFixture(t)
			if tc.want == nil {
				if err := f.authorize(t, guardFO, tc.changes...); err != nil {
					t.Fatalf("guard refused %s: %v", tc.name, err)
				}
				return
			}
			// A refusal comes before the item insert, so it is pinned
			// through CreateCommit with the full refusal facts.
			before := f.snapshot(t)
			_, err := f.commit(t, guardOwner, guardFO, tc.changes...)
			f.assertRefused(t, before, err, tc.want)
		})
	}
}

// P20: renaming a file to its own name in another case is not a collision.
func TestCommitAuthz_P20_RenameToOwnNameInOtherCase(t *testing.T) {
	f := newCommitGuardFixture(t)
	commit, err := f.commit(t, guardOwner, guardFO, guardRename("fo", "FO.TXT"))
	if err != nil {
		t.Fatalf("rename to own name in another case: %v", err)
	}
	f.assertRenamed(t, commit, "fo", "FO.TXT")
}
