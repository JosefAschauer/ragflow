//go:build integration

package document

import (
	"context"
	"errors"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/forksettings/validate"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/permission"
	"ragflow/internal/service"
	"ragflow/internal/service/dataset"
	"ragflow/internal/storage"

	"gorm.io/gorm"
)

// The dataset routes take UUID-format dataset ids (normalizeDatasetID).
const (
	raceKBA = "0123456789abcdef0123456789abcd0a"
	raceKBB = "0123456789abcdef0123456789abcd0b"
)

type linkRacePauseKey struct{}

// linkRacePause stops the request whose context carries it right after its
// first statement that match accepts, until release closes.
type linkRacePause struct {
	match   func(kind string, tx *gorm.DB) bool
	once    sync.Once
	held    chan struct{}
	release chan struct{}
}

func newLinkRacePause(match func(kind string, tx *gorm.DB) bool) *linkRacePause {
	return &linkRacePause{match: match, held: make(chan struct{}), release: make(chan struct{})}
}

// armedLinkRacePause pauses a statement whatever its context.
var armedLinkRacePause atomic.Pointer[linkRacePause]

// arm makes p match statements without its context until the test ends.
func (p *linkRacePause) arm(t *testing.T) {
	armedLinkRacePause.Store(p)
	t.Cleanup(func() { armedLinkRacePause.Store(nil) })
}

func (p *linkRacePause) ctx(ctx context.Context) context.Context {
	return context.WithValue(ctx, linkRacePauseKey{}, p)
}

func registerLinkRacePauses(t *testing.T, db *gorm.DB) {
	t.Helper()
	pause := func(kind string) func(*gorm.DB) {
		return func(tx *gorm.DB) {
			p, ok := tx.Statement.Context.Value(linkRacePauseKey{}).(*linkRacePause)
			if !ok {
				// Dataset delete's row transaction carries no request
				// context (dao.DB.Transaction), so its pause is armed for
				// every statement of the database.
				p, ok = armedLinkRacePause.Load(), armedLinkRacePause.Load() != nil
			}
			if !ok || tx.Error != nil || !p.match(kind, tx) {
				return
			}
			p.once.Do(func() {
				close(p.held)
				select {
				case <-p.release:
				case <-time.After(60 * time.Second):
				}
			})
		}
	}
	for _, err := range []error{
		db.Callback().Query().After("gorm:query").Register("test:link-race-query", pause("query")),
		db.Callback().Delete().After("gorm:delete").Register("test:link-race-delete", pause("delete")),
	} {
		if err != nil {
			t.Fatal(err)
		}
	}
}

// folderLocked matches the link transaction's folder lock (the first
// FOR UPDATE on file in the link's context).
func folderLocked(kind string, tx *gorm.DB) bool {
	_, locking := tx.Statement.Clauses["FOR"]
	return kind == "query" && locking && tx.Statement.Table == "file"
}

// datasetFolderDeleted matches dataset delete's removal of the dataset folder
// row (by name), after it ran.
func datasetFolderDeleted(kind string, tx *gorm.DB) bool {
	return kind == "delete" && tx.Statement.Table == "file" && strings.Contains(tx.Statement.SQL.String(), "name =")
}

type linkRaceFixture struct {
	db     *gorm.DB
	docs   *DocumentService
	store  storage.Storage
	source *entity.Document
	kb     *entity.Knowledgebase
	// folderID is the target's dataset folder (a rename keeps the row).
	folderID string
}

// linkRaceMySQL opens a fresh database with the link's and the dataset
// service's tables and seeds tenant-1 (owner membership), the source dataset
// kb-a with its dataset file and object, and the empty target kb-b with its
// dataset folder.
func linkRaceMySQL(t *testing.T, database string) *linkRaceFixture {
	t.Helper()
	db := mysqltest.Open(t, database, "")
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.Document{}, &entity.ForkDatasetProfile{},
		&entity.ForkDocumentConfig{}, &entity.ForkObjectInventory{}, &entity.File{}, &entity.File2Document{},
		&entity.FileCommit{}, &entity.FileCommitItem{}, &entity.Task{}, &entity.IngestionTask{}, &entity.User{},
		&entity.Tenant{}, &entity.UserTenant{}, &entity.Connector{}, &entity.Connector2Kb{}, &entity.SyncLogs{},
		&entity.TenantModelProvider{}, &entity.TenantModelInstance{}, &entity.TenantModel{}, &entity.UserCanvas{},
		&entity.UserCanvasVersion{}, &entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{}, &entity.KnowledgeCompileInflight{}, &entity.WikiDocumentDirty{}); err != nil {
		t.Fatal(err)
	}
	previousDB := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previousDB })
	raise, lower, fence := forkrun.RaiseBumpPending, forkrun.LowerBumpPending, forkrun.VGFenceLocks
	t.Cleanup(func() { forkrun.RaiseBumpPending, forkrun.LowerBumpPending, forkrun.VGFenceLocks = raise, lower, fence })
	forkrun.RaiseBumpPending = func(context.Context, string) error { return nil }
	forkrun.LowerBumpPending = func(context.Context, string) error { return nil }
	forkrun.VGFenceLocks = func(string, string) (forkrun.Lock, error) { return freeVGFence{}, nil }
	factory := storage.GetStorageFactory()
	previousStorage := factory.GetStorage()
	store := storage.NewMemoryStorage()
	factory.SetStorage(store)
	t.Cleanup(func() { factory.SetStorage(previousStorage) })

	active := string(entity.StatusValid)
	for _, row := range []any{
		&entity.User{ID: "tenant-1", Nickname: "tenant-1", Email: "tenant-1@test.local", IsAuthenticated: "1", IsActive: "1", IsAnonymous: "0"},
		&entity.Tenant{ID: "tenant-1", Status: &active},
		&entity.UserTenant{ID: "tenant-1-owner", UserID: "tenant-1", TenantID: "tenant-1", Role: string(permission.RoleOwner),
			InvitedBy: "tenant-1", Status: &active},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	for _, id := range []string{raceKBA, raceKBB} {
		if err := db.Create(&entity.Knowledgebase{ID: id, TenantID: "tenant-1", Name: "Dataset " + id, ParserID: "naive",
			CreatedBy: "tenant-1", Permission: "me", EmbdID: "e", Status: &active}).Error; err != nil {
			t.Fatal(err)
		}
	}
	name, location := "a.pdf", "a.pdf"
	source := &entity.Document{ID: "src-doc", KbID: raceKBA, Name: &name, Location: &location, ParserID: "naive",
		ParserConfig: entity.JSONMap{}, CreatedBy: "tenant-1", Type: "pdf", Suffix: "pdf", Size: 12}
	if err := db.Create(source).Error; err != nil {
		t.Fatal(err)
	}
	if err := store.Put(t.Context(), raceKBA, "a.pdf", []byte("source bytes")); err != nil {
		t.Fatal(err)
	}
	docs := testDocumentService(t)
	ctx := permission.WithIdentity(t.Context(), "tenant-1", "tenant-1")
	var kb entity.Knowledgebase
	if err := db.Where("id = ?", raceKBB).Take(&kb).Error; err != nil {
		t.Fatal(err)
	}
	folder, err := docs.ensureKBFolder(ctx, &kb, "tenant-1")
	if err != nil {
		t.Fatal(err)
	}
	registerLinkRacePauses(t, db)
	return &linkRaceFixture{db: db, docs: docs, store: store, source: source, kb: &kb, folderID: folder.ID}
}

func (f *linkRaceFixture) copyDoc() *entity.Document {
	name := "a.pdf"
	return &entity.Document{ID: "copy-doc", KbID: raceKBB, Name: &name, ParserID: "naive", ParserConfig: entity.JSONMap{},
		CreatedBy: "tenant-1", UserID: "tenant-1", Type: "pdf", Suffix: "pdf", Size: 12}
}

// linkRows counts the rows a link copy writes: its Document, the non-folder
// knowledgebase File rows (the fixture has none of its own) and its mappings.
func (f *linkRaceFixture) linkRows(t *testing.T) (docs, files, mappings int64) {
	t.Helper()
	f.db.Model(&entity.Document{}).Where("id = ?", "copy-doc").Count(&docs)
	f.db.Model(&entity.File{}).Where("type <> ? AND source_type = ?", "folder", string(entity.FileSourceKnowledgebase)).Count(&files)
	f.db.Model(&entity.File2Document{}).Where("document_id = ?", "copy-doc").Count(&mappings)
	return docs, files, mappings
}

// assertLinkWhole checks that the copy's rows hang together (RC-283): its
// mapping points at the copied File row, that row sits under the target's
// dataset folder and names the copy's location, and the copied object is the
// only object in the target's bucket (which the fixture leaves empty).
func (f *linkRaceFixture) assertLinkWhole(t *testing.T) {
	t.Helper()
	var doc entity.Document
	if err := f.db.Where("id = ?", "copy-doc").Take(&doc).Error; err != nil {
		t.Fatal(err)
	}
	var mapping entity.File2Document
	if err := f.db.Where("document_id = ?", "copy-doc").Take(&mapping).Error; err != nil {
		t.Fatal(err)
	}
	var file entity.File
	if mapping.FileID == nil || f.db.Where("id = ?", *mapping.FileID).Take(&file).Error != nil {
		t.Fatalf("the copy's mapping points at no File row: %v", mapping.FileID)
	}
	if file.Type == "folder" || file.SourceType != string(entity.FileSourceKnowledgebase) {
		t.Fatalf("the copy's mapping points at %s File row %s (type %q, source %q)", file.ID, file.Name, file.Type, file.SourceType)
	}
	if file.ParentID != f.folderID {
		t.Fatalf("the copied File row's parent is %q, want the target's dataset folder %q", file.ParentID, f.folderID)
	}
	if doc.Location == nil || *doc.Location == "" || file.Location == nil || *file.Location != *doc.Location {
		t.Fatalf("the copied File row's location %v does not name the copy's location %v", file.Location, doc.Location)
	}
	if keys := f.objectsOf(t, raceKBB); len(keys) != 1 || keys[0] != *doc.Location {
		t.Fatalf("objects in the target %v, want only the copy %s", keys, *doc.Location)
	}
}

func (f *linkRaceFixture) objectsOf(t *testing.T, bucket string) []string {
	t.Helper()
	if !f.store.BucketExists(t.Context(), bucket) {
		return nil
	}
	keys, err := f.store.ListObjects(t.Context(), bucket)
	if err != nil {
		t.Fatal(err)
	}
	return keys
}

// TestLinkRacingDatasetDeleteWaitsForTheFolderOnMySQL pins the link's lock
// order against dataset delete (handover unit 5, design note "Lock order",
// pin I1): the delete holds the target's dataset folder row (deleted, not yet
// committed) and has not reached the knowledgebase row; the link copy waits
// at its folder lock holding nothing. The delete then commits, and the link
// finds the folder gone: no deadlock, neither side a victim, the delete done,
// and nothing of the link left (rows or copied object).
func TestLinkRacingDatasetDeleteWaitsForTheFolderOnMySQL(t *testing.T) {
	f := linkRaceMySQL(t, "u5_link_delete_it")
	pause := newLinkRacePause(datasetFolderDeleted)
	pause.arm(t)
	var deleteErr, linkErr error
	var state string
	deleteDone, linkDone := make(chan struct{}), make(chan struct{})
	go func() {
		defer close(deleteDone)
		_, _, deleteErr = dataset.NewDatasetService().DeleteDatasets(permission.WithIdentity(context.Background(), "tenant-1", "tenant-1"),
			[]string{raceKBB}, false)
	}()
	select {
	case <-pause.held:
	case <-deleteDone:
		t.Fatalf("the dataset delete ended before its folder delete: %v", deleteErr)
	}
	go func() {
		defer close(linkDone)
		state, linkErr = f.docs.copyDocumentToDataset(permission.WithIdentity(context.Background(), "tenant-1", "tenant-1"),
			f.source, f.copyDoc(), f.kb, "tenant-1", nil)
	}()
	if !mysqltest.AwaitLockWait(t, f.db, linkDone) {
		close(pause.release)
		<-deleteDone
		t.Fatalf("the link did not wait for the delete's folder lock (state %s: %v)", state, linkErr)
	}
	close(pause.release)
	<-deleteDone
	<-linkDone
	if deleteErr != nil {
		t.Fatalf("dataset delete = %v; want it done (no deadlock)", deleteErr)
	}
	if state != "file-row-failed" || !errors.Is(linkErr, dao.ErrParentFolderGone) {
		t.Fatalf("link = %s, %v; want file-row-failed on the gone folder", state, linkErr)
	}
	if docs, files, mappings := f.linkRows(t); docs != 0 || files != 0 || mappings != 0 {
		t.Fatalf("link rows left: documents %d, File rows %d, mappings %d", docs, files, mappings)
	}
	if keys := f.objectsOf(t, raceKBB); len(keys) != 0 {
		t.Fatalf("objects left in the deleted target: %v", keys)
	}
	var kbs int64
	f.db.Model(&entity.Knowledgebase{}).Where("id = ?", raceKBB).Count(&kbs)
	if kbs != 0 {
		t.Fatal("the target dataset survived its delete")
	}
}

// TestLinkRacingDatasetRenameHasOneVictimOnMySQL pins the remaining pairing
// of the link's lock order (design note "Lock order", residual (a), pin I2):
// the link holds the target's dataset folder row; a rename of the target
// locks the knowledgebase row and waits for the folder; the link then needs
// the knowledgebase row (doc_num). InnoDB aborts exactly one of them. A link
// victim is retried (code review r1 F1: the link runs after its request was
// answered) and completes on its second attempt, after the rename; a rename
// victim answers CodeConflict and leaves both names, the link done on its
// first attempt. Either way the link's copy is whole.
//
// The fork-profile update route (UpdateForkDataset, RC-126) renames through
// the same helper after the knowledgebase and profile rows; its cell runs
// the same race on a fork-profile target, the request model answered by a
// fixed validator.
func TestLinkRacingDatasetRenameHasOneVictimOnMySQL(t *testing.T) {
	type renameFunc func(ctx context.Context, name string) (common.ErrorCode, error)
	for _, route := range []struct {
		name   string
		rename func(t *testing.T, f *linkRaceFixture) renameFunc
	}{
		{name: "upstream route", rename: func(*testing.T, *linkRaceFixture) renameFunc {
			return func(ctx context.Context, name string) (common.ErrorCode, error) {
				_, code, err := dataset.NewDatasetService().UpdateDataset(ctx, raceKBB, service.UpdateDatasetRequest{Name: &name})
				return code, err
			}
		}},
		{name: "fork route", rename: func(t *testing.T, f *linkRaceFixture) renameFunc {
			forkmodetest.On(t)
			if err := f.db.Create(&entity.ForkDatasetProfile{KbID: raceKBB, Profile: entity.ForkProfileV1}).Error; err != nil {
				t.Fatal(err)
			}
			previous := validate.Validators
			t.Cleanup(func() { validate.Validators = previous })
			return func(ctx context.Context, name string) (common.ErrorCode, error) {
				validate.Validators = func() (validate.Validator, error) { return renameValidator(name), nil }
				_, err := dataset.NewDatasetService().UpdateForkDataset(ctx, raceKBB, "tenant-1", nil, []byte(`{}`))
				var refusal *validate.RouteError
				if errors.As(err, &refusal) {
					return refusal.Code, err
				}
				return common.CodeSuccess, err
			}
		}},
	} {
		t.Run(route.name, func(t *testing.T) {
			f := linkRaceMySQL(t, "u5_link_rename_it")
			linkRacingRenameHasOneVictim(t, f, route.rename(t, f))
		})
	}
}

// renameValidator answers every update with a dump of the new name only.
type renameValidator string

func (name renameValidator) Validate(context.Context, validate.Request) (*validate.Answer, error) {
	return &validate.Answer{Kind: validate.DatasetUpdate, OK: true, Dump: []byte(`{"name":"` + string(name) + `"}`), Ext: []byte(`{}`)}, nil
}

func linkRacingRenameHasOneVictim(t *testing.T, f *linkRaceFixture, rename func(ctx context.Context, name string) (common.ErrorCode, error)) {
	var attempts atomic.Int32
	pause := newLinkRacePause(func(kind string, tx *gorm.DB) bool {
		if !folderLocked(kind, tx) {
			return false
		}
		attempts.Add(1)
		return true
	})
	var linkErr, renameErr error
	var state string
	var renameCode common.ErrorCode
	linkDone, renameDone := make(chan struct{}), make(chan struct{})
	go func() {
		defer close(linkDone)
		state, linkErr = f.docs.copyDocumentToDataset(pause.ctx(permission.WithIdentity(context.Background(), "tenant-1", "tenant-1")),
			f.source, f.copyDoc(), f.kb, "tenant-1", nil)
	}()
	select {
	case <-pause.held:
	case <-linkDone:
		t.Fatalf("the link ended before its folder lock: %s, %v", state, linkErr)
	}
	go func() {
		defer close(renameDone)
		renameCode, renameErr = rename(permission.WithIdentity(context.Background(), "tenant-1", "tenant-1"), "Renamed")
	}()
	if !mysqltest.AwaitLockWait(t, f.db, renameDone) {
		close(pause.release)
		<-linkDone
		t.Fatalf("the rename did not wait for the link's folder lock (code %d: %v)", renameCode, renameErr)
	}
	close(pause.release)
	<-linkDone
	<-renameDone

	var kb entity.Knowledgebase
	if err := f.db.Where("id = ?", raceKBB).Take(&kb).Error; err != nil {
		t.Fatal(err)
	}
	var folder entity.File
	if err := f.db.Where("type = ? AND source_type = ? AND name IN ?", "folder", string(entity.FileSourceKnowledgebase),
		[]string{"Dataset " + raceKBB, "Renamed"}).Take(&folder).Error; err != nil {
		t.Fatal(err)
	}
	if linkErr != nil {
		t.Fatalf("link = %s, %v; want it complete (a lost deadlock is retried)", state, linkErr)
	}
	if docs, files, mappings := f.linkRows(t); docs != 1 || files != 1 || mappings != 1 || kb.DocNum != 1 {
		t.Fatalf("link: documents %d, File rows %d, mappings %d, doc_num %d; want the copy whole", docs, files, mappings, kb.DocNum)
	}
	if folder.ID != f.folderID {
		t.Fatalf("the target's dataset folder is %s, want the fixture's %s", folder.ID, f.folderID)
	}
	f.assertLinkWhole(t)
	switch {
	case renameErr == nil && attempts.Load() == 2:
		// The link lost the deadlock, was retried after the rename.
		t.Logf("race branch: link victim (attempts %d, rename committed)", attempts.Load())
		if kb.Name != "Renamed" || folder.Name != "Renamed" {
			t.Fatalf("rename: dataset %q, folder %q; want both renamed", kb.Name, folder.Name)
		}
	case renameErr != nil && attempts.Load() == 1:
		t.Logf("race branch: rename victim (attempts %d, rename = %d %v)", attempts.Load(), renameCode, renameErr)
		if renameCode != common.CodeConflict {
			t.Fatalf("rename = %d, %v; want CodeConflict", renameCode, renameErr)
		}
		if kb.Name != "Dataset "+raceKBB || folder.Name != "Dataset "+raceKBB {
			t.Fatalf("the victim rename left dataset %q, folder %q", kb.Name, folder.Name)
		}
	default:
		t.Fatalf("link attempts %d, rename %d %v; want exactly one deadlock victim", attempts.Load(), renameCode, renameErr)
	}
}
