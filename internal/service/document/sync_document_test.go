package document

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"sort"
	"strings"
	"testing"
	"time"
	"unicode/utf8"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/permission"
	"ragflow/internal/service"
	"ragflow/internal/storage"
	syncerconnector "ragflow/internal/syncer/connector"
)

// The fixture of the connector-sync pins (plan-before-purge step 3b, rebase
// invariant L32): the re-parse fixture (exclusive leases, recording purger,
// admission worker and task publisher) plus synced documents with a linked
// file row, the object storage the sync writes, a switchable broker and
// database write faults.

// syncStore is the re-parse fixture's sized storage with injectable Put and
// Remove errors, a size skew of staged objects (a source stat mismatch) and
// one-shot hooks that run before the next Put or Remove (interleaving points
// outside every database write and parse lock).
type syncStore struct {
	*sizedStorage
	putErr       error
	removeErr    map[string]error
	skewStaged   bool
	beforePut    func()
	beforeRemove func()
}

func (s *syncStore) Put(ctx context.Context, bucket, name string, data []byte, tenantID ...string) error {
	if hook := s.beforePut; hook != nil {
		s.beforePut = nil
		hook()
	}
	if s.putErr != nil {
		return s.putErr
	}
	return s.sizedStorage.Put(ctx, bucket, name, data, tenantID...)
}

func (s *syncStore) Remove(ctx context.Context, bucket, name string, tenantID ...string) error {
	if hook := s.beforeRemove; hook != nil {
		s.beforeRemove = nil
		hook()
	}
	if err := s.removeErr[s.key(bucket, name)]; err != nil {
		return err
	}
	return s.sizedStorage.Remove(ctx, bucket, name, tenantID...)
}

func (s *syncStore) ObjectSize(ctx context.Context, bucket, name string) (int64, bool, error) {
	size, ok, err := s.sizedStorage.ObjectSize(ctx, bucket, name)
	if s.skewStaged && strings.Contains(name, "/.staged/") {
		size++
	}
	return size, ok, err
}

// switchPublisher is the broker: it fails while err is set.
type switchPublisher struct {
	inner *recordingTaskPublisher
	err   error
}

func (p *switchPublisher) PublishTaskMessage(subject string, msg common.TaskMessage) error {
	if p.err != nil {
		return p.err
	}
	return p.inner.PublishTaskMessage(subject, msg)
}

// syncFault fails the database writes (op on table, matching dest) while
// armed; once disarms it at its first hit, then arms a follow-up fault.
type syncFault struct {
	op, table string
	match     func(dest any) bool
	err       error
	armed     bool
	once      bool
	then      *syncFault
	hits      int
}

type syncFixture struct {
	*reparseFixture
	objects *syncStore
	broker  *switchPublisher
	faults  []*syncFault
}

const syncBlob0, syncBlob1, syncBlob2 = "%PDF-1.7 first", "%PDF-1.7 second version", "%PDF-1.7 third version!"

func newSyncFixture(t *testing.T) *syncFixture {
	t.Helper()
	f := &syncFixture{reparseFixture: newReparseFixture(t)}
	f.objects = &syncStore{sizedStorage: f.store, removeErr: map[string]error{}}
	f.adm.Objects = f.objects
	f.broker = &switchPublisher{inner: f.publisher}
	f.svc.ingestionTaskSvc.SetTaskPublisher(f.broker)
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(f.objects)
	t.Cleanup(func() { factory.SetStorage(previous) })
	check := func(op string) func(*gorm.DB) {
		return func(tx *gorm.DB) {
			for _, fault := range f.faults {
				if fault.armed && fault.op == op && tx.Statement.Table == fault.table && (fault.match == nil || fault.match(tx.Statement.Dest)) {
					fault.hits++
					if fault.once {
						fault.armed = false
					}
					if fault.then != nil {
						fault.then.armed = true
					}
					_ = tx.AddError(fault.err)
					return
				}
			}
		}
	}
	callbacks := f.db.Callback()
	for _, err := range []error{
		callbacks.Create().Before("gorm:create").Register("sync_fault:create", check("create")),
		callbacks.Update().Before("gorm:update").Register("sync_fault:update", check("update")),
		callbacks.Delete().Before("gorm:delete").Register("sync_fault:delete", check("delete")),
	} {
		if err != nil {
			t.Fatal(err)
		}
	}
	return f
}

// fault adds an armed write fault.
func (f *syncFixture) fault(op, table string, match func(any) bool, msg string) *syncFault {
	fault := &syncFault{op: op, table: table, match: match, err: errors.New(msg), armed: true}
	f.faults = append(f.faults, fault)
	return fault
}

// updates matches an Updates map: has holds every key, lacks none.
func updates(has []string, lacks ...string) func(any) bool {
	return func(dest any) bool {
		m, ok := dest.(map[string]any)
		if !ok {
			return false
		}
		for _, key := range has {
			if _, ok := m[key]; !ok {
				return false
			}
		}
		for _, key := range lacks {
			if _, ok := m[key]; ok {
				return false
			}
		}
		return true
	}
}

// hashWrite matches the document write of content_hash without the source
// fields (BeforeUpdate adds the timestamps): nil (the invalidation) or a value
// (the commit).
func hashWrite(null bool) func(any) bool {
	return func(dest any) bool {
		m, ok := dest.(map[string]any)
		if !ok {
			return false
		}
		_, published := m["location"]
		value, ok := m["content_hash"]
		return ok && !published && (value == nil) == null
	}
}

func statusWrite(status string) func(any) bool {
	return func(dest any) bool {
		m, ok := dest.(map[string]any)
		return ok && m["status"] == status
	}
}

func stagedKey(docID, token string) string {
	return "sync/github/.staged/" + token + "/" + docID + ".pdf"
}

// syncedDocument adds a synced document committed at hash: its row and its
// file-manager row name key, whose object holds blob; counters, a COMPLETED
// ingestion task, a ledger row and an inventory row.
func (f *syncFixture) syncedDocument(docID, kbID, key, blob, hash string) {
	f.t.Helper()
	name, status, fileID := "source.pdf", "1", "file-"+docID
	for _, row := range []any{
		&entity.Document{ID: docID, KbID: kbID, ParserID: "naive", ParserConfig: entity.JSONMap{}, SourceType: "github", Type: "pdf",
			Suffix: "pdf", Name: &name, Location: &key, Size: int64(len(blob)), Status: &status, ContentHash: &hash,
			TokenNum: 30, ChunkNum: 10, Progress: 1},
		&entity.Task{ID: "range-" + docID, DocID: docID},
		&entity.ForkObjectInventory{DocID: docID, Bucket: kbID, Key: "obj-" + docID, KbID: kbID, TaskID: "range-" + docID},
		&entity.File{ID: fileID, ParentID: "folder-" + kbID, TenantID: "tenant-1", CreatedBy: "tenant-1", Name: name, Type: "pdf",
			Size: int64(len(blob)), Location: &key, SourceType: string(entity.FileSourceKnowledgebase)},
		&entity.File2Document{ID: "f2d-" + docID, FileID: &fileID, DocumentID: &docID},
	} {
		if err := f.db.Create(row).Error; err != nil {
			f.t.Fatal(err)
		}
	}
	if err := f.db.Model(&entity.Knowledgebase{}).Where("id = ?", kbID).Updates(map[string]any{
		"doc_num": gorm.Expr("doc_num + 1"), "token_num": gorm.Expr("token_num + 30"), "chunk_num": gorm.Expr("chunk_num + 10")}).Error; err != nil {
		f.t.Fatal(err)
	}
	insertTestIngestionTaskWithStatus(f.t, "it-"+docID, "tenant-1", docID, kbID, common.COMPLETED)
	if err := f.store.Put(context.Background(), kbID, key, []byte(blob)); err != nil {
		f.t.Fatal(err)
	}
}

// input is a connector document of kbID with blob, as the syncer passes it.
func (f *syncFixture) input(kbID, docID, blob, fingerprint string, autoParse bool) service.DocumentUpsertInput {
	f.t.Helper()
	kb, err := f.svc.kbDAO.GetByID(context.Background(), f.db, kbID)
	if err != nil {
		f.t.Fatal(err)
	}
	return service.DocumentUpsertInput{
		TaskContext: service.SyncTaskContext{Connector: entity.Connector{ID: "connector-1", UserID: "tenant-1", TenantID: "tenant-1"}, Knowledgebase: *kb},
		SourceType:  "github", DocumentID: docID, AutoParse: autoParse,
		SourceDocument: syncerconnector.SourceDocument{SourceID: "source-1", SemanticIdentifier: "source", Extension: ".pdf",
			Blob: []byte(blob), Fingerprint: fingerprint},
	}
}

func (f *syncFixture) upsert(in service.DocumentUpsertInput) (service.DocumentUpsertResult, error) {
	return f.svc.Upsert(f.t.Context(), in)
}

func (f *syncFixture) row(docID string) *entity.Document {
	f.t.Helper()
	var doc entity.Document
	if err := f.db.Where("id = ?", docID).First(&doc).Error; err != nil {
		f.t.Fatalf("document %s: %v", docID, err)
	}
	return &doc
}

func (f *syncFixture) hashIsNull(docID string) bool {
	f.t.Helper()
	var n int64
	if err := f.db.Model(&entity.Document{}).Where("id = ? AND content_hash IS NULL", docID).Count(&n).Error; err != nil {
		f.t.Fatal(err)
	}
	return n == 1
}

func (f *syncFixture) fileLocation(docID string) string {
	f.t.Helper()
	location, err := f.svc.syncDocumentFileLocation(context.Background(), docID)
	if err != nil {
		f.t.Fatal(err)
	}
	return location
}

func (f *syncFixture) object(kbID, key string) (string, bool) {
	data, ok := f.store.objects[f.store.key(kbID, key)]
	return string(data), ok
}

// stagedKeys lists the staged objects of docID in kbID.
func (f *syncFixture) stagedKeys(kbID, docID string) []string {
	var keys []string
	for key := range f.store.objects {
		if name, ok := strings.CutPrefix(key, kbID+"/"); ok && isSyncStagedKey(name, docID) {
			keys = append(keys, name)
		}
	}
	sort.Strings(keys)
	return keys
}

func (f *syncFixture) task(docID string) *entity.IngestionTask {
	f.t.Helper()
	task, err := f.svc.ingestionTaskDAO.GetByDocumentID(context.Background(), f.db, docID)
	if err != nil {
		f.t.Fatal(err)
	}
	return task
}

func (f *syncFixture) fingerprint(kbID, docID string) (string, bool) {
	f.t.Helper()
	got, err := service.NewGormDocumentStore().GetFingerprintsByIDs(context.Background(), kbID, "github", []string{docID})
	if err != nil {
		f.t.Fatal(err)
	}
	value, ok := got[docID]
	return value, ok
}

// syncSnapshot is the re-parse snapshot plus the file-manager rows and every
// stored object.
func (f *syncFixture) syncSnapshot() string {
	f.t.Helper()
	var files []entity.File
	if err := f.db.Order("id").Find(&files).Error; err != nil {
		f.t.Fatal(err)
	}
	objects := map[string]string{}
	for key, data := range f.store.objects {
		objects[key] = string(data)
	}
	out, err := json.Marshal([]any{files, objects})
	if err != nil {
		f.t.Fatal(err)
	}
	return f.snapshot() + string(out)
}

func (f *syncFixture) assertSyncUntouched(before string) {
	f.t.Helper()
	if after := f.syncSnapshot(); after != before {
		f.t.Errorf("state changed:\nbefore %s\nafter  %s", before, after)
	}
	if len(f.purger.docs) != 0 || len(f.publisher.messages) != 0 || f.locks.heldCount() != 0 {
		f.t.Errorf("purged %v, enqueued %d, leases left %v; want none", f.purger.docs, len(f.publisher.messages), f.locks.held)
	}
}

// assertCommitted asserts a successful changed sync whose superseded objects
// were all retired: assertPublished, and no other staged object of docID.
func (f *syncFixture) assertCommitted(kbID, docID, blob, hash string) {
	f.t.Helper()
	f.assertPublished(kbID, docID, blob, hash)
	f.assertOnlyObject(kbID, docID)
}

// assertPublished asserts a successful changed sync: the row and its file row
// name one staged object of docID, which holds blob, under hash.
func (f *syncFixture) assertPublished(kbID, docID, blob, hash string) {
	f.t.Helper()
	row := f.row(docID)
	key := stringValue(row.Location)
	if !isSyncStagedKey(key, docID) || f.fileLocation(docID) != key {
		f.t.Fatalf("row names %q, file row %q; want one staged object named by both", key, f.fileLocation(docID))
	}
	if data, _ := f.object(kbID, key); data != blob || row.Size != int64(len(blob)) || stringValue(row.ContentHash) != hash {
		f.t.Fatalf("object %q, size %d, hash %q; want %q, %d, %q", data, row.Size, stringValue(row.ContentHash), blob, len(blob), hash)
	}
}

// assertOnlyObject asserts that the object the row names is the only staged
// object of docID left: every superseded one was retired.
func (f *syncFixture) assertOnlyObject(kbID, docID string) {
	f.t.Helper()
	if keys := f.stagedKeys(kbID, docID); len(keys) != 1 || keys[0] != stringValue(f.row(docID).Location) {
		f.t.Fatalf("staged objects %v; want only the one the row names", keys)
	}
}

// TestSyncDocumentUpsertUTF8Filename pins the synced name's byte limit: it is
// cut at a rune boundary, keeps the extension and stays valid UTF-8.
func TestSyncDocumentUpsertUTF8Filename(t *testing.T) {
	tests := []struct {
		name      string
		title     string
		extension string
		want      string
	}{
		{
			name:      "cyrillic_page_hierarchy",
			title:     "Wiki / Parent / " + strings.Repeat("П", 150),
			extension: ".txt",
			want:      "Wiki _ Parent _ " + strings.Repeat("П", 117) + ".txt",
		},
		{
			name:      "chinese_inside_rune",
			title:     strings.Repeat("文", 100),
			extension: ".txt",
			want:      strings.Repeat("文", 83) + ".txt",
		},
		{
			name:      "emoji_with_existing_extension",
			title:     strings.Repeat("📄", 80) + ".TXT",
			extension: ".txt",
			want:      strings.Repeat("📄", 62) + ".TXT",
		},
		{
			name:      "cut_at_rune_boundary",
			title:     "AB" + strings.Repeat("文", 84),
			extension: ".txt",
			want:      "AB" + strings.Repeat("文", 83) + ".txt",
		},
		{
			name:      "already_at_byte_limit",
			title:     "AB" + strings.Repeat("文", 83) + ".txt",
			extension: ".txt",
			want:      "AB" + strings.Repeat("文", 83) + ".txt",
		},
		{
			name:      "ascii_over_byte_limit",
			title:     strings.Repeat("a", 260),
			extension: ".md",
			want:      strings.Repeat("a", 252) + ".md",
		},
	}
	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			f := newSyncFixture(t)
			insertTestKB(t, "kb-1", "tenant-1", 0, 0, 0)
			input := f.input("kb-1", "doc-1", syncBlob0, "", false)
			input.SourceDocument.SemanticIdentifier = tt.title
			input.SourceDocument.Extension = tt.extension
			result, err := f.upsert(input)
			if err != nil || result.Action != service.DocumentActionAdded {
				t.Fatalf("Upsert = %+v, err = %v, want added document", result, err)
			}
			doc := f.row("doc-1")
			if doc.Name == nil {
				t.Fatal("persisted document has no name")
			}
			got := *doc.Name
			if !utf8.ValidString(got) {
				t.Fatalf("persisted document name is invalid UTF-8 (last bytes %q)", got[max(0, len(got)-8):])
			}
			if len(got) > 255 {
				t.Fatalf("persisted document name is %d bytes, want at most 255", len(got))
			}
			if got != tt.want {
				t.Fatalf("persisted document name = %q, want %q", got, tt.want)
			}
		})
	}
}

// TestSyncUpsertRefusedReparseChangesNothing pins L32 at E3: a changed-source
// sync of a fork-profile document whose admission refuses changes nothing,
// its hash included (the invalidation runs only right before the purge);
// the next identical sync is not skipped and asks again.
func TestSyncUpsertRefusedReparseChangesNothing(t *testing.T) {
	f := newSyncFixture(t)
	f.forkDataset("kb-1")
	h0 := contentHashHex([]byte(syncBlob0))
	f.syncedDocument("doc-1", "kb-1", stagedKey("doc-1", "t0"), syncBlob0, h0)
	f.admitter.refuse["doc-1"] = []string{"raptor"}
	before := f.syncSnapshot()
	for attempt := 1; attempt <= 2; attempt++ {
		_, err := f.upsert(f.input("kb-1", "doc-1", syncBlob1, "", true))
		if !errors.Is(err, forkrun.ErrNotAdmitted) || err.Error() != "document doc-1: fork profile: stage not admitted: raptor" {
			t.Fatalf("attempt %d: Upsert = %v; want the refusal", attempt, err)
		}
		f.assertSyncUntouched(before)
		if len(f.admitter.calls) != attempt {
			t.Fatalf("attempt %d: %d admissions; the sync must not be skipped", attempt, len(f.admitter.calls))
		}
	}
	if hash, _ := f.fingerprint("kb-1", "doc-1"); hash != h0 {
		t.Fatalf("stored fingerprint %q; want %q", hash, h0)
	}
	// The admission judged the would-be row: the new object and its size.
	record := f.admitter.calls[0].records[0]
	if location, _ := record["location"].(string); location == stagedKey("doc-1", "t0") || !isSyncStagedKey(location, "doc-1") ||
		record["size"] != float64(len(syncBlob1)) {
		t.Fatalf("admitted record location %v, size %v; want the staged object of %d bytes", record["location"], record["size"], len(syncBlob1))
	}
}

// TestSyncerModeRefusesForkReparseByDesign pins §2.6: in a process without
// an admission (the syncer) a changed-source sync into a fork-profile dataset
// is refused by name, and nothing changes.
func TestSyncerModeRefusesForkReparseByDesign(t *testing.T) {
	f := newSyncFixture(t)
	f.forkDataset("kb-1")
	f.syncedDocument("doc-1", "kb-1", stagedKey("doc-1", "t0"), syncBlob0, contentHashHex([]byte(syncBlob0)))
	forkrun.Admitters = func() (*forkrun.Admissions, error) { return nil, forkrun.ErrAdmissionNotConfigured }
	before := f.syncSnapshot()
	_, err := f.upsert(f.input("kb-1", "doc-1", syncBlob1, "", true))
	if !errors.Is(err, forkrun.ErrNotAdmitted) || !errors.Is(err, forkrun.ErrAdmissionNotConfigured) || !strings.Contains(err.Error(), "not configured") {
		t.Fatalf("Upsert = %v; want ErrAdmissionNotConfigured", err)
	}
	f.assertSyncUntouched(before)
}

// TestSyncerModeRefusesAnUnparsedInsertedForkDocument pins A6.2: a document
// inserted into a fork-profile dataset whose first enqueue failed has no
// committed hash, so every later sync re-parses it with delete, which the
// syncer refuses: nothing changes, no staged object is left behind.
func TestSyncerModeRefusesAnUnparsedInsertedForkDocument(t *testing.T) {
	f := newSyncFixture(t)
	f.forkDataset("kb-1")
	forkrun.Admitters = func() (*forkrun.Admissions, error) { return nil, forkrun.ErrAdmissionNotConfigured }
	f.broker.err = errors.New("broker down")
	if _, err := f.upsert(f.input("kb-1", "doc-1", syncBlob0, "", true)); err == nil || !strings.Contains(err.Error(), "broker down") {
		t.Fatalf("insert = %v; want the publish error", err)
	}
	if task := f.task("doc-1"); task == nil || task.Status != common.FAILED || !f.hashIsNull("doc-1") {
		t.Fatalf("after the insert: task %+v, hash NULL %v; want FAILED and NULL", task, f.hashIsNull("doc-1"))
	}
	f.broker.err = nil
	before := f.syncSnapshot()
	_, err := f.upsert(f.input("kb-1", "doc-1", syncBlob0, "", true))
	if !errors.Is(err, forkrun.ErrNotAdmitted) || !strings.Contains(err.Error(), "not configured") {
		t.Fatalf("second Upsert = %v; want ErrAdmissionNotConfigured", err)
	}
	f.assertSyncUntouched(before)
}

// TestSyncUpsertBusyParseStartChangesNothing pins the upstream defect: a parse
// start that fails before the publish (a RUNNING task; a busy fork lease)
// leaves the row, its hash and its object as they were and removes the staged
// object; once the obstacle is gone the same sync publishes and commits.
func TestSyncUpsertBusyParseStartChangesNothing(t *testing.T) {
	for _, fork := range []bool{false, true} {
		t.Run(fmt.Sprintf("fork=%v", fork), func(t *testing.T) {
			f := newSyncFixture(t)
			if fork {
				f.forkDataset("kb-1")
			} else {
				insertTestKB(t, "kb-1", "tenant-1", 0, 0, 0)
			}
			legacy := "sync/github/doc-1.pdf"
			h0, h1 := contentHashHex([]byte(syncBlob0)), contentHashHex([]byte(syncBlob1))
			f.syncedDocument("doc-1", "kb-1", legacy, syncBlob0, h0)
			if fork {
				f.locks.held["doc-1"] = "another run"
			} else if err := f.db.Model(&entity.IngestionTask{}).Where("id = ?", "it-doc-1").Update("status", common.RUNNING).Error; err != nil {
				t.Fatal(err)
			}
			before := f.syncSnapshot()
			if _, err := f.upsert(f.input("kb-1", "doc-1", syncBlob1, "", true)); err == nil {
				t.Fatal("Upsert succeeded past a busy parse start")
			}
			if after := f.syncSnapshot(); after != before {
				t.Fatalf("state changed:\nbefore %s\nafter  %s", before, after)
			}
			if fork {
				delete(f.locks.held, "doc-1")
			} else if err := f.db.Model(&entity.IngestionTask{}).Where("id = ?", "it-doc-1").Update("status", common.COMPLETED).Error; err != nil {
				t.Fatal(err)
			}
			result, err := f.upsert(f.input("kb-1", "doc-1", syncBlob1, "", true))
			if err != nil || result.Action != service.DocumentActionUpdated {
				t.Fatalf("Upsert after the obstacle = %+v, %v", result, err)
			}
			f.assertCommitted("kb-1", "doc-1", syncBlob1, h1)
			if task := f.task("doc-1"); task == nil || task.Status != common.SCHEDULED {
				t.Fatalf("task %+v; want the new run SCHEDULED", task)
			}
			if data, ok := f.object("kb-1", legacy); !ok || data != syncBlob0 {
				t.Fatal("a previous key of another shape is never removed")
			}
		})
	}
}

// TestSyncUpsertFailureAfterPublishKeepsTheSource pins R1 and R2: an enqueue
// failure after the publish write keeps the object the row now names, leaves
// the hash NULL, and the next sync re-parses and commits.
func TestSyncUpsertFailureAfterPublishKeepsTheSource(t *testing.T) {
	f := newSyncFixture(t)
	insertTestKB(t, "kb-1", "tenant-1", 0, 0, 0)
	h1 := contentHashHex([]byte(syncBlob1))
	f.syncedDocument("doc-1", "kb-1", stagedKey("doc-1", "t0"), syncBlob0, contentHashHex([]byte(syncBlob0)))
	f.broker.err = errors.New("broker down")
	if _, err := f.upsert(f.input("kb-1", "doc-1", syncBlob1, "", true)); err == nil {
		t.Fatal("Upsert succeeded past a failed enqueue")
	}
	row := f.row("doc-1")
	if data, ok := f.object("kb-1", stringValue(row.Location)); !ok || data != syncBlob1 || !f.hashIsNull("doc-1") {
		t.Fatalf("row names %q (present %v), hash NULL %v; want the new object kept and no hash", stringValue(row.Location), ok, f.hashIsNull("doc-1"))
	}
	f.broker.err = nil
	if result, err := f.upsert(f.input("kb-1", "doc-1", syncBlob1, "", true)); err != nil || result.Action != service.DocumentActionUpdated {
		t.Fatalf("next sync = %+v, %v", result, err)
	}
	f.assertCommitted("kb-1", "doc-1", syncBlob1, h1)
}

// TestSyncInsertFailureAfterPublishKeepsTheSource pins A6 and v2.2 #5: an
// inserted document whose enqueue failed names an existing object and has a
// NULL hash, so the next sync with the same content takes the update path,
// clears the FAILED task, enqueues and commits.
func TestSyncInsertFailureAfterPublishKeepsTheSource(t *testing.T) {
	f := newSyncFixture(t)
	insertTestKB(t, "kb-1", "tenant-1", 0, 0, 0)
	f.broker.err = errors.New("broker down")
	if _, err := f.upsert(f.input("kb-1", "doc-1", syncBlob0, "", true)); err == nil {
		t.Fatal("insert succeeded past a failed enqueue")
	}
	row := f.row("doc-1")
	if data, ok := f.object("kb-1", stringValue(row.Location)); !ok || data != syncBlob0 || !f.hashIsNull("doc-1") {
		t.Fatalf("row names %q (present %v), content_hash IS NULL %v", stringValue(row.Location), ok, f.hashIsNull("doc-1"))
	}
	if task := f.task("doc-1"); task == nil || task.Status != common.FAILED {
		t.Fatalf("task %+v; want FAILED", task)
	}
	f.broker.err = nil
	result, err := f.upsert(f.input("kb-1", "doc-1", syncBlob0, "", true))
	if err != nil || result.Action != service.DocumentActionUpdated {
		t.Fatalf("next sync = %+v, %v; want the update path", result, err)
	}
	if task := f.task("doc-1"); task == nil || task.Status != common.SCHEDULED || len(f.publisher.messages) != 1 {
		t.Fatalf("task %+v, %d published; want a new run", task, len(f.publisher.messages))
	}
	f.assertCommitted("kb-1", "doc-1", syncBlob0, contentHashHex([]byte(syncBlob0)))
}

// TestSyncInsertRollbackRemovesTheStagedObject pins R1's re-arm: a failed
// file-manager link deletes the inserted row, and then the staged object.
func TestSyncInsertRollbackRemovesTheStagedObject(t *testing.T) {
	f := newSyncFixture(t)
	insertTestKB(t, "kb-1", "tenant-1", 0, 0, 0)
	f.fault("create", "file2document", nil, "link failed")
	if _, err := f.upsert(f.input("kb-1", "doc-1", syncBlob0, "", true)); err == nil || !strings.Contains(err.Error(), "link failed") {
		t.Fatalf("Upsert = %v; want the link error", err)
	}
	var n int64
	if err := f.db.Model(&entity.Document{}).Where("id = ?", "doc-1").Count(&n).Error; err != nil || n != 0 {
		t.Fatalf("rows %d, %v; want the insert rolled back", n, err)
	}
	if keys := f.stagedKeys("kb-1", "doc-1"); len(keys) != 0 {
		t.Fatalf("staged objects %v left after the rollback", keys)
	}
	assertKBDocNum(t, "kb-1", 0)
}

// TestSyncUpsertSourceReversionReparses pins A4 and N1: an attempt that fails
// after the purge or after the publish leaves the hash NULL, so a source that
// then reverts to the committed content is synced again (not skipped):
// re-parsed with delete, published and committed.
func TestSyncUpsertSourceReversionReparses(t *testing.T) {
	for _, c := range []struct {
		name   string
		inject func(f *syncFixture)
		clear  func(f *syncFixture)
	}{
		{"after the publish (file row)", func(f *syncFixture) {
			f.fault("update", "file", updates([]string{"location"}), "file row write failed")
		},
			func(f *syncFixture) { f.faults = nil }},
		{"after the purge (task state)", func(f *syncFixture) {
			f.svc.purgeTaskState = func(context.Context, string) error { return errors.New("task state purge failed") }
		}, func(f *syncFixture) { f.svc.purgeTaskState = func(context.Context, string) error { return nil } }},
	} {
		for _, fingerprinted := range []bool{true, false} {
			t.Run(fmt.Sprintf("%s/fingerprint=%v", c.name, fingerprinted), func(t *testing.T) {
				f := newSyncFixture(t)
				f.forkDataset("kb-1")
				fp0, fp1 := "", ""
				h0 := contentHashHex([]byte(syncBlob0))
				if fingerprinted {
					fp0, fp1, h0 = "fp-0", "fp-1", "fp-0"
				}
				f.syncedDocument("doc-1", "kb-1", stagedKey("doc-1", "t0"), syncBlob0, h0)
				c.inject(f)
				if _, err := f.upsert(f.input("kb-1", "doc-1", syncBlob1, fp1, true)); err == nil {
					t.Fatal("the failing attempt succeeded")
				}
				if stored, ok := f.fingerprint("kb-1", "doc-1"); !ok || stored != "" || !f.hashIsNull("doc-1") {
					t.Fatalf("after the failure: fingerprint %q (present %v), NULL %v; want \"\" and NULL", stored, ok, f.hashIsNull("doc-1"))
				}
				if len(f.purger.docs) != 1 {
					t.Fatalf("purges %v; the failing attempt passed the purge", f.purger.docs)
				}
				c.clear(f)
				result, err := f.upsert(f.input("kb-1", "doc-1", syncBlob0, fp0, true))
				if err != nil || result.Action != service.DocumentActionUpdated {
					t.Fatalf("reverted sync = %+v, %v; want it re-parsed, not skipped", result, err)
				}
				if len(f.purger.docs) != 2 || len(f.publisher.messages) != 1 {
					t.Fatalf("purges %v, enqueued %d; want a re-parse with delete", f.purger.docs, len(f.publisher.messages))
				}
				f.assertCommitted("kb-1", "doc-1", syncBlob0, h0)
			})
		}
	}
}

// TestSyncUpsertEnqueueErrorAfterBrokerPublish pins N2: the scheduled mark
// fails after the broker took the message; the task stays CREATED, the row
// names the new object with no hash, and the next sync supersedes the task,
// enqueues again and commits.
func TestSyncUpsertEnqueueErrorAfterBrokerPublish(t *testing.T) {
	f := newSyncFixture(t)
	insertTestKB(t, "kb-1", "tenant-1", 0, 0, 0)
	h1 := contentHashHex([]byte(syncBlob1))
	f.syncedDocument("doc-1", "kb-1", stagedKey("doc-1", "t0"), syncBlob0, contentHashHex([]byte(syncBlob0)))
	scheduled := f.fault("update", "ingestion_task", statusWrite(common.SCHEDULED), "mark scheduled failed")
	scheduled.once = true
	if _, err := f.upsert(f.input("kb-1", "doc-1", syncBlob1, "", true)); err == nil {
		t.Fatal("Upsert succeeded past a failed scheduled mark")
	}
	task := f.task("doc-1")
	row := f.row("doc-1")
	if data, ok := f.object("kb-1", stringValue(row.Location)); task == nil || task.Status != common.CREATED || len(f.publisher.messages) != 1 ||
		!ok || data != syncBlob1 || !f.hashIsNull("doc-1") {
		t.Fatalf("task %+v, %d published, object present %v, NULL %v", task, len(f.publisher.messages), ok, f.hashIsNull("doc-1"))
	}
	first := task.ID
	if result, err := f.upsert(f.input("kb-1", "doc-1", syncBlob1, "", true)); err != nil || result.Action != service.DocumentActionUpdated {
		t.Fatalf("next sync = %+v, %v", result, err)
	}
	if task := f.task("doc-1"); task == nil || task.ID == first || len(f.publisher.messages) != 2 {
		t.Fatalf("task %+v, %d published; want the CREATED task superseded and a new one enqueued", task, len(f.publisher.messages))
	}
	f.assertCommitted("kb-1", "doc-1", syncBlob1, h1)
}

// TestSyncUpsertRetiresTheSupersededStagedObject pins §2.5.3 with A7 and
// v2.2 #6: once the publish write was made, the previous staged object is
// removed in the same attempt, unless a row still names it, it has another
// shape, or (without auto_parse) a run may still read it; a removal error
// does not fail the sync.
func TestSyncUpsertRetiresTheSupersededStagedObject(t *testing.T) {
	k0 := stagedKey("doc-1", "t0")
	h1, h2 := contentHashHex([]byte(syncBlob1)), contentHashHex([]byte(syncBlob2))
	setup := func(t *testing.T) *syncFixture {
		f := newSyncFixture(t)
		insertTestKB(t, "kb-1", "tenant-1", 0, 0, 0)
		f.syncedDocument("doc-1", "kb-1", k0, syncBlob0, contentHashHex([]byte(syncBlob0)))
		return f
	}
	t.Run("retired on success", func(t *testing.T) {
		f := setup(t)
		if _, err := f.upsert(f.input("kb-1", "doc-1", syncBlob1, "", true)); err != nil {
			t.Fatal(err)
		}
		f.assertCommitted("kb-1", "doc-1", syncBlob1, h1)
		if _, ok := f.object("kb-1", k0); ok {
			t.Fatal("the superseded object survived")
		}
	})
	t.Run("retired in the failing attempt, the next one retires its own", func(t *testing.T) {
		f := setup(t)
		f.broker.err = errors.New("broker down")
		if _, err := f.upsert(f.input("kb-1", "doc-1", syncBlob1, "", true)); err == nil {
			t.Fatal("attempt 1 succeeded")
		}
		k1 := stringValue(f.row("doc-1").Location)
		if _, ok := f.object("kb-1", k0); ok || len(f.stagedKeys("kb-1", "doc-1")) != 1 {
			t.Fatalf("after attempt 1: %v; want only the published object", f.stagedKeys("kb-1", "doc-1"))
		}
		f.broker.err = nil
		if _, err := f.upsert(f.input("kb-1", "doc-1", syncBlob2, "", true)); err != nil {
			t.Fatal(err)
		}
		f.assertCommitted("kb-1", "doc-1", syncBlob2, h2)
		if _, ok := f.object("kb-1", k1); ok {
			t.Fatal("attempt 1's object survived attempt 2")
		}
	})
	t.Run("kept while the file row names it", func(t *testing.T) {
		f := setup(t)
		fileRow := f.fault("update", "file", updates([]string{"location"}), "file row write failed")
		if _, err := f.upsert(f.input("kb-1", "doc-1", syncBlob1, "", true)); err == nil {
			t.Fatal("Upsert succeeded past a failed file row write")
		}
		if data, ok := f.object("kb-1", k0); !ok || data != syncBlob0 || f.fileLocation("doc-1") != k0 {
			t.Fatal("the object the file row still names was removed")
		}
		fileRow.armed = false
		if _, err := f.upsert(f.input("kb-1", "doc-1", syncBlob1, "", true)); err != nil {
			t.Fatal(err)
		}
		f.assertCommitted("kb-1", "doc-1", syncBlob1, h1)
	})
	t.Run("kept for a running task without auto_parse", func(t *testing.T) {
		f := setup(t)
		if err := f.db.Model(&entity.IngestionTask{}).Where("id = ?", "it-doc-1").Update("status", common.RUNNING).Error; err != nil {
			t.Fatal(err)
		}
		if _, err := f.upsert(f.input("kb-1", "doc-1", syncBlob1, "", false)); err != nil {
			t.Fatal(err)
		}
		f.assertPublished("kb-1", "doc-1", syncBlob1, h1)
		if _, ok := f.object("kb-1", k0); !ok {
			t.Fatal("removed the object a running task may read")
		}
	})
	t.Run("retired without auto_parse when no run reads it", func(t *testing.T) {
		f := setup(t)
		if _, err := f.upsert(f.input("kb-1", "doc-1", syncBlob1, "", false)); err != nil {
			t.Fatal(err)
		}
		f.assertCommitted("kb-1", "doc-1", syncBlob1, h1)
		if _, ok := f.object("kb-1", k0); ok {
			t.Fatal("the superseded object survived")
		}
	})
	t.Run("a removal error does not fail the sync", func(t *testing.T) {
		f := setup(t)
		f.objects.removeErr[f.store.key("kb-1", k0)] = errors.New("storage down")
		if result, err := f.upsert(f.input("kb-1", "doc-1", syncBlob1, "", true)); err != nil || result.Action != service.DocumentActionUpdated {
			t.Fatalf("Upsert = %+v, %v", result, err)
		}
		if _, ok := f.object("kb-1", k0); !ok {
			t.Fatal("object gone despite the removal error")
		}
		if row := f.row("doc-1"); stringValue(row.ContentHash) != h1 {
			t.Fatalf("hash %q; want the commit", stringValue(row.ContentHash))
		}
	})
}

// TestSyncUpsertKeepsAnObjectAnotherDatasetNames pins v2.2 #1: a superseded
// key is kept while a document or file row of any dataset names it (on OSS
// with a configured bucket, a document linked into another dataset addresses
// the same object).
func TestSyncUpsertKeepsAnObjectAnotherDatasetNames(t *testing.T) {
	k0 := stagedKey("doc-1", "t0")
	for _, other := range []string{"document", "file"} {
		t.Run(other, func(t *testing.T) {
			f := newSyncFixture(t)
			insertTestKB(t, "kb-1", "tenant-1", 0, 0, 0)
			insertTestKB(t, "kb-x", "tenant-1", 0, 0, 0)
			f.syncedDocument("doc-1", "kb-1", k0, syncBlob0, contentHashHex([]byte(syncBlob0)))
			key := k0
			if other == "document" {
				insertTestDoc(t, "doc-x", "kb-x", 0, 0)
				if err := f.db.Model(&entity.Document{}).Where("id = ?", "doc-x").Update("location", key).Error; err != nil {
					t.Fatal(err)
				}
			} else {
				insertTestFile(t, "file-x", "folder-x", "linked.pdf", &key)
			}
			if _, err := f.upsert(f.input("kb-1", "doc-1", syncBlob1, "", true)); err != nil {
				t.Fatal(err)
			}
			f.assertPublished("kb-1", "doc-1", syncBlob1, contentHashHex([]byte(syncBlob1)))
			if data, ok := f.object("kb-1", k0); !ok || data != syncBlob0 {
				t.Fatal("removed an object another dataset's row names")
			}
		})
	}
}

// TestSyncUpsertInterleavedAttemptsCommitOnePair pins L32 under concurrent
// batches of one sync task (review_pbp_impl.md finding 1): two Upserts A and B
// of one document interleave, with or without auto_parse. The row ends naming
// one attempt's object under that attempt's hash, its file row names the same
// object, and no other staged object of the document is left.
//   - "B in A's publish-commit window": B runs entirely when A retires what it
//     replaced (after A's publish and parse start, before A's commit). A's
//     fenced commit misses: A is Skipped, not failed.
//   - "A in B's publish": A starts when B reads the file row (the read of what
//     B's publish replaces) and gets up to a second to finish before B goes
//     on. The parse lock holds A until B published, so whichever publishes
//     second re-reads and retires the other's object; a read of what is
//     replaced outside that lock leaves A's object behind.
//   - "B in A's insert": B, an update of the row A inserted, starts at A's
//     location write and is held until A linked its file row.
//   - "A failed after its publish, in B's read-publish window": A runs when B
//     stages its object (after B read the row) and fails at its file row
//     write, so the row names A's object while the file row still names the
//     old one. B's publish retires both: the row's location is re-read too,
//     not taken from B's first read.
func TestSyncUpsertInterleavedAttemptsCommitOnePair(t *testing.T) {
	for _, autoParse := range []bool{true, false} {
		t.Run(fmt.Sprintf("auto_parse=%v/A failed after its publish, in B's read-publish window", autoParse), func(t *testing.T) {
			f, k0 := newInterleavedSync(t)
			a := f.input("kb-1", "doc-1", syncBlob1, "", autoParse)
			b := f.input("kb-1", "doc-1", syncBlob2, "", autoParse)
			var aErr error
			f.objects.beforePut = func() {
				f.fault("update", "file", updates([]string{"location"}), "file row failed").once = true
				_, aErr = f.upsert(a)
			}
			result, err := f.upsert(b)
			if aErr == nil || !strings.Contains(aErr.Error(), "file row failed") || err != nil || result.Action != service.DocumentActionUpdated {
				t.Fatalf("A = %v (want the file row error); B = %+v, %v (want updated)", aErr, result, err)
			}
			f.assertCommitted("kb-1", "doc-1", syncBlob2, contentHashHex([]byte(syncBlob2)))
			if _, ok := f.object("kb-1", k0); ok {
				t.Fatal("the object the file row named survived")
			}
		})
		t.Run(fmt.Sprintf("auto_parse=%v/B in A's retirement", autoParse), func(t *testing.T) {
			f, k0 := newInterleavedSync(t)
			a := f.input("kb-1", "doc-1", syncBlob1, "", autoParse)
			b := f.input("kb-1", "doc-1", syncBlob2, "", autoParse)
			var inner service.DocumentUpsertResult
			var innerErr error
			f.objects.beforeRemove = func() { inner, innerErr = f.upsert(b) }
			result, err := f.upsert(a)
			// A committed under its parse lock, before its retirement.
			if err != nil || innerErr != nil || result.Action != service.DocumentActionUpdated || inner.Action != service.DocumentActionUpdated {
				t.Fatalf("A = %+v, %v; B = %+v, %v (want both updated)", result, err, inner, innerErr)
			}
			// B published last: the row pairs B's object with B's hash.
			f.assertCommitted("kb-1", "doc-1", syncBlob2, contentHashHex([]byte(syncBlob2)))
			if _, ok := f.object("kb-1", k0); ok {
				t.Fatal("the object both attempts replaced survived")
			}
		})
		t.Run(fmt.Sprintf("auto_parse=%v/A in B's publish", autoParse), func(t *testing.T) {
			f, k0 := newInterleavedSync(t)
			a := f.input("kb-1", "doc-1", syncBlob1, "", autoParse)
			b := f.input("kb-1", "doc-1", syncBlob2, "", autoParse)
			var aResult service.DocumentUpsertResult
			var aErr error
			wait := f.concurrentlyAt(f.db.Callback().Query().After("gorm:query"), func(tx *gorm.DB) bool { return tx.Statement.Table == "file" },
				func() { aResult, aErr = f.svc.Upsert(context.Background(), a) })
			bResult, bErr := f.upsert(b)
			if !wait() {
				t.Fatal("B read no file row; A never ran")
			}
			if aErr != nil || bErr != nil {
				t.Fatalf("A = %+v, %v; B = %+v, %v", aResult, aErr, bResult, bErr)
			}
			f.assertOneAttemptCommitted("kb-1", "doc-1", map[string]service.DocumentUpsertResult{syncBlob1: aResult, syncBlob2: bResult})
			if _, ok := f.object("kb-1", k0); ok {
				t.Fatal("the object both attempts replaced survived")
			}
		})
		t.Run(fmt.Sprintf("auto_parse=%v/B in A's insert", autoParse), func(t *testing.T) {
			f := newSyncFixture(t)
			insertTestKB(t, "kb-1", "tenant-1", 0, 0, 0)
			a := f.input("kb-1", "doc-1", syncBlob1, "", autoParse)
			b := f.input("kb-1", "doc-1", syncBlob2, "", autoParse)
			var bResult service.DocumentUpsertResult
			var bErr error
			wait := f.concurrentlyAt(f.db.Callback().Update().Before("gorm:begin_transaction"), func(tx *gorm.DB) bool {
				m, ok := tx.Statement.Dest.(map[string]any)
				_, location := m["location"]
				return ok && location && tx.Statement.Table == "document"
			}, func() { bResult, bErr = f.svc.Upsert(context.Background(), b) })
			aResult, aErr := f.upsert(a)
			if !wait() {
				t.Fatal("A wrote no location; B never ran")
			}
			// With auto_parse, A's parse start can lose the parse lock to B's,
			// whose task A's enqueue then finds: A fails without committing.
			if (aErr != nil && (!autoParse || !strings.Contains(aErr.Error(), "already exists"))) || bErr != nil {
				t.Fatalf("A = %+v, %v; B = %+v, %v", aResult, aErr, bResult, bErr)
			}
			if aErr != nil {
				aResult.Action = service.DocumentActionSkipped
			}
			f.assertOneAttemptCommitted("kb-1", "doc-1", map[string]service.DocumentUpsertResult{syncBlob1: aResult, syncBlob2: bResult})
			var links int64
			if err := f.db.Model(&entity.File2Document{}).Where("document_id = ?", "doc-1").Count(&links).Error; err != nil || links != 1 {
				t.Fatalf("%d file links, %v; want one", links, err)
			}
		})
	}
}

// TestSyncUpsertSupersedingClearFollowsTheCommit pins L32's commit under the
// parse lock: attempt B starts when attempt A writes its hash commit, and its
// clear supersedes A's queued task and fails before its own publish (between
// the supersede and the task delete, so the superseded task row stays). B's
// clear runs after A's commit and invalidates the hash, so the next sync of
// A's content is not skipped: it re-parses and commits.
func TestSyncUpsertSupersedingClearFollowsTheCommit(t *testing.T) {
	for _, insert := range []bool{false, true} {
		t.Run(fmt.Sprintf("insert=%v", insert), func(t *testing.T) {
			f := newSyncFixture(t)
			insertTestKB(t, "kb-1", "tenant-1", 0, 0, 0)
			want := service.DocumentActionAdded
			if !insert {
				f.syncedDocument("doc-1", "kb-1", stagedKey("doc-1", "t0"), syncBlob0, contentHashHex([]byte(syncBlob0)))
				want = service.DocumentActionUpdated
			}
			a := f.input("kb-1", "doc-1", syncBlob1, "", true)
			b := f.input("kb-1", "doc-1", syncBlob2, "", true)
			commit := hashWrite(false)
			var bErr error
			wait := f.concurrentlyAt(f.db.Callback().Update().Before("gorm:begin_transaction"), func(tx *gorm.DB) bool {
				return tx.Statement.Table == "document" && commit(tx.Statement.Dest)
			}, func() {
				f.fault("delete", "ingestion_task", nil, "task delete failed").once = true
				_, bErr = f.svc.Upsert(context.Background(), b)
			})
			result, err := f.upsert(a)
			if !wait() {
				t.Fatal("A wrote no hash commit; B never ran")
			}
			if err != nil || result.Action != want || bErr == nil || !strings.Contains(bErr.Error(), "task delete failed") {
				t.Fatalf("A = %+v, %v (want %s); B = %v (want the task delete error)", result, err, want, bErr)
			}
			if task := f.task("doc-1"); task == nil || task.Status != common.STOPPED || !f.hashIsNull("doc-1") {
				t.Fatalf("task %+v, hash NULL %v; want A's task superseded and the hash invalidated", task, f.hashIsNull("doc-1"))
			}
			next, err := f.upsert(f.input("kb-1", "doc-1", syncBlob1, "", true))
			if err != nil || next.Action != service.DocumentActionUpdated {
				t.Fatalf("next sync of A's content = %+v, %v; want updated", next, err)
			}
			f.assertCommitted("kb-1", "doc-1", syncBlob1, contentHashHex([]byte(syncBlob1)))
			if task := f.task("doc-1"); task == nil || task.Status != common.SCHEDULED {
				t.Fatalf("task %+v; want the re-parse SCHEDULED", task)
			}
		})
	}
}

// TestSyncCommitIsFencedOnTheAttemptsKey pins the commit's location fence
// (L32; a second syncer process reaches it): a commit whose staged key the
// row no longer names stores nothing and reports Skipped.
func TestSyncCommitIsFencedOnTheAttemptsKey(t *testing.T) {
	f, k0 := newInterleavedSync(t)
	h0, h1 := contentHashHex([]byte(syncBlob0)), contentHashHex([]byte(syncBlob1))
	result, err := f.svc.commitSyncDocument(context.Background(), "doc-1", stagedKey("doc-1", "t1"), h1, service.DocumentActionUpdated)
	if err != nil || result.Action != service.DocumentActionSkipped || stringValue(f.row("doc-1").ContentHash) != h0 {
		t.Fatalf("stale commit = %+v, %v, hash %q; want skipped and %q kept", result, err, stringValue(f.row("doc-1").ContentHash), h0)
	}
	result, err = f.svc.commitSyncDocument(context.Background(), "doc-1", k0, h1, service.DocumentActionUpdated)
	if err != nil || result.Action != service.DocumentActionUpdated || stringValue(f.row("doc-1").ContentHash) != h1 {
		t.Fatalf("current commit = %+v, %v, hash %q; want updated and %q", result, err, stringValue(f.row("doc-1").ContentHash), h1)
	}
}

// newInterleavedSync is the fixture of the interleaving pins: doc-1 of a
// plain dataset synced at blob 0 under the staged key it returns.
func newInterleavedSync(t *testing.T) (*syncFixture, string) {
	f := newSyncFixture(t)
	insertTestKB(t, "kb-1", "tenant-1", 0, 0, 0)
	k0 := stagedKey("doc-1", "t0")
	f.syncedDocument("doc-1", "kb-1", k0, syncBlob0, contentHashHex([]byte(syncBlob0)))
	return f, k0
}

// concurrentlyAt registers a callback at point that, at the first statement
// match accepts, starts run on its own goroutine and gives it up to a second
// to finish before the statement's attempt goes on: a parse lock held around
// the statement holds run back until it is released. The returned wait
// reports whether run started, and waits for its end. One connection keeps
// the in-memory database shared between the goroutines.
func (f *syncFixture) concurrentlyAt(point interface {
	Register(string, func(*gorm.DB)) error
}, match func(*gorm.DB) bool, run func()) (wait func() bool) {
	f.t.Helper()
	sqlDB, err := f.db.DB()
	if err != nil {
		f.t.Fatal(err)
	}
	sqlDB.SetMaxOpenConns(1)
	done := make(chan struct{})
	started := false
	if err := point.Register("sync_hook:concurrently", func(tx *gorm.DB) {
		if started || !match(tx) {
			return
		}
		started = true
		go func() {
			defer close(done)
			run()
		}()
		select {
		case <-done:
		case <-time.After(time.Second):
		}
	}); err != nil {
		f.t.Fatal(err)
	}
	return func() bool {
		if !started {
			return false
		}
		<-done
		return true
	}
}

// assertOneAttemptCommitted asserts that the row pairs one attempt's object
// with that attempt's hash, that its file row names the same object and that
// no other staged object is left (assertCommitted), where results maps each
// attempt's blob to its result: the committed attempt reports a change, the
// other a change or, when its commit missed, Skipped.
func (f *syncFixture) assertOneAttemptCommitted(kbID, docID string, results map[string]service.DocumentUpsertResult) {
	f.t.Helper()
	hash := stringValue(f.row(docID).ContentHash)
	committed := false
	for blob, result := range results {
		changed := result.Action == service.DocumentActionUpdated || result.Action == service.DocumentActionAdded
		if contentHashHex([]byte(blob)) == hash {
			if !changed {
				f.t.Fatalf("the committed attempt reported %+v", result)
			}
			f.assertCommitted(kbID, docID, blob, hash)
			committed = true
		} else if !changed && result.Action != service.DocumentActionSkipped {
			f.t.Fatalf("the other attempt reported %+v", result)
		}
	}
	if !committed {
		f.t.Fatalf("hash %q is no attempt's", hash)
	}
}

// TestSyncUpsertSkipWritesTheFileRowFromTheCurrentRow pins L32's skip path
// against a change of the content. A change that commits after the skip's
// unlocked read moves the hash: the skip's re-read under the parse lock sees
// it and writes nothing (RC-593), so the change's file row stands. A change
// held by the parse lock after the re-read runs after the skip, whose file row
// came from the re-read row; either way the file row never names the object
// the change retired.
func TestSyncUpsertSkipWritesTheFileRowFromTheCurrentRow(t *testing.T) {
	for _, autoParse := range []bool{true, false} {
		t.Run(fmt.Sprintf("auto_parse=%v/change after the skip's read", autoParse), func(t *testing.T) {
			f, _ := newInterleavedSync(t)
			skip := f.input("kb-1", "doc-1", syncBlob0, "", autoParse)
			change := f.input("kb-1", "doc-1", syncBlob1, "", autoParse)
			var inner service.DocumentUpsertResult
			var innerErr error
			// The change runs entirely right after the skip read the row.
			hook := func(tx *gorm.DB) {
				if tx.Statement.Table == "document" && change.DocumentID != "" {
					in := change
					change.DocumentID = ""
					inner, innerErr = f.upsert(in)
				}
			}
			if err := f.db.Callback().Query().After("gorm:query").Register("sync_hook:query", hook); err != nil {
				t.Fatal(err)
			}
			result, err := f.upsert(skip)
			if err != nil || innerErr != nil || result.Action != service.DocumentActionSkipped || inner.Action != service.DocumentActionUpdated {
				t.Fatalf("skip = %+v, %v; change = %+v, %v", result, err, inner, innerErr)
			}
			f.assertCommitted("kb-1", "doc-1", syncBlob1, contentHashHex([]byte(syncBlob1)))
		})
		// The change starts when the skip reads the file link, between its
		// re-read and its file row write, and is held by the parse lock.
		t.Run(fmt.Sprintf("auto_parse=%v/change in the skip's file row write", autoParse), func(t *testing.T) {
			f, _ := newInterleavedSync(t)
			skip := f.input("kb-1", "doc-1", syncBlob0, "", autoParse)
			change := f.input("kb-1", "doc-1", syncBlob1, "", autoParse)
			var changeResult service.DocumentUpsertResult
			var changeErr error
			wait := f.concurrentlyAt(f.db.Callback().Query().After("gorm:query"), func(tx *gorm.DB) bool { return tx.Statement.Table == "file2document" },
				func() { changeResult, changeErr = f.svc.Upsert(context.Background(), change) })
			result, err := f.upsert(skip)
			if !wait() {
				t.Fatal("the skip read no file link; the change never ran")
			}
			if err != nil || changeErr != nil || result.Action != service.DocumentActionSkipped || changeResult.Action != service.DocumentActionUpdated {
				t.Fatalf("skip = %+v, %v; change = %+v, %v", result, err, changeResult, changeErr)
			}
			f.assertCommitted("kb-1", "doc-1", syncBlob1, contentHashHex([]byte(syncBlob1)))
		})
	}
}

// withSyncMetadata gives the service the package's observing metadata engine
// (metadataLockFixture's), so the skip's metadata write is stored and seen.
func (f *syncFixture) withSyncMetadata() *metadataDocEngine {
	f.t.Helper()
	engine := newMetadataDocEngine(map[string]map[string]interface{}{}, map[string]string{"doc-1": "kb-1"})
	f.svc.docEngine = engine
	f.svc.metadataSvc = service.NewMetadataServiceForTest(dao.NewKnowledgebaseDAO(), engine)
	f.svc.metadataLock = newMemoryMetadataLock().lock
	return engine
}

// afterSkipRead runs fn once, right after the first document read: the
// skip's unlocked read of the row in Upsert.
func (f *syncFixture) afterSkipRead(fn func()) {
	f.t.Helper()
	ran := false
	if err := f.db.Callback().Query().After("gorm:query").Register("sync_hook:after_skip_read", func(tx *gorm.DB) {
		if tx.Statement.Table == "document" && !ran {
			ran = true
			fn()
		}
	}); err != nil {
		f.t.Fatal(err)
	}
	f.t.Cleanup(func() { _ = f.db.Callback().Query().Remove("sync_hook:after_skip_read") })
}

// TestSyncSkipProceedsOnlyOnItsOwnContent pins R5 (RC-593): after the re-read
// under the parse lock, an unchanged-content skip writes its name, file row
// and metadata and starts its parse only while the row still holds the
// attempt's content: the same hash, or a NULL hash (a failed update cleared
// it before its publish) at the location the unlocked read saw. A different
// hash, or a NULL at a moved location, is a newer revision's row, and the skip
// writes nothing. Every skip carries a new name and metadata, auto-parse on,
// on a document whose ingestion task is gone (so a parse would start).
func TestSyncSkipProceedsOnlyOnItsOwnContent(t *testing.T) {
	setup := func(t *testing.T) (*syncFixture, *metadataDocEngine, service.DocumentUpsertInput) {
		f, _ := newInterleavedSync(t)
		engine := f.withSyncMetadata()
		if err := f.db.Where("id = ?", "it-doc-1").Delete(&entity.IngestionTask{}).Error; err != nil {
			t.Fatal(err)
		}
		skip := f.input("kb-1", "doc-1", syncBlob0, "", true)
		skip.SourceDocument.SemanticIdentifier = "skipped"
		skip.SourceDocument.Metadata = map[string]any{"rev": "skip"}
		return f, engine, skip
	}
	upsertSkip := func(t *testing.T, f *syncFixture, skip service.DocumentUpsertInput) {
		t.Helper()
		result, err := f.upsert(skip)
		if err != nil || result.Action != service.DocumentActionSkipped {
			t.Fatalf("skip = %+v, %v; want Skipped", result, err)
		}
	}
	metadataRev := func(engine *metadataDocEngine) any {
		return engine.records["doc-1"]["rev"]
	}
	setRow := func(t *testing.T, f *syncFixture, values map[string]any) {
		t.Helper()
		if err := f.db.Session(&gorm.Session{NewDB: true}).Model(&entity.Document{}).Where("id = ?", "doc-1").UpdateColumns(values).Error; err != nil {
			t.Fatal(err)
		}
	}

	t.Run("different hash", func(t *testing.T) {
		f, engine, skip := setup(t)
		change := f.input("kb-1", "doc-1", syncBlob1, "", false)
		change.SourceDocument.SemanticIdentifier = "changed"
		change.SourceDocument.Metadata = map[string]any{"rev": "change"}
		var inner service.DocumentUpsertResult
		var innerErr error
		f.afterSkipRead(func() { inner, innerErr = f.upsert(change) })
		upsertSkip(t, f, skip)
		if innerErr != nil || inner.Action != service.DocumentActionUpdated {
			t.Fatalf("change = %+v, %v; want Updated", inner, innerErr)
		}
		f.assertCommitted("kb-1", "doc-1", syncBlob1, contentHashHex([]byte(syncBlob1)))
		if name := stringValue(f.row("doc-1").Name); name != "changed.pdf" {
			t.Errorf("name %q; want the change's changed.pdf", name)
		}
		if rev := metadataRev(engine); rev != "change" {
			t.Errorf("metadata rev %v; want the change's", rev)
		}
		if task := f.task("doc-1"); task != nil {
			t.Errorf("ingestion task %+v; want none (no parse started for the overtaken skip)", task)
		}
	})
	t.Run("new-null: NULL hash at a moved location", func(t *testing.T) {
		f, engine, skip := setup(t)
		moved := stagedKey("doc-1", "t1")
		f.afterSkipRead(func() { setRow(t, f, map[string]any{"content_hash": nil, "location": moved}) })
		upsertSkip(t, f, skip)
		if name := stringValue(f.row("doc-1").Name); name != "source.pdf" {
			t.Errorf("name %q; want it unchanged", name)
		}
		if location := f.fileLocation("doc-1"); location == moved {
			t.Errorf("file row names %q; want it unchanged", location)
		}
		if rev, ok := engine.records["doc-1"]; ok {
			t.Errorf("metadata %v; want none written", rev)
		}
		if task := f.task("doc-1"); task != nil {
			t.Errorf("ingestion task %+v; want no parse started", task)
		}
	})
	t.Run("old-null: NULL hash at the read location", func(t *testing.T) {
		f, engine, skip := setup(t)
		f.afterSkipRead(func() { setRow(t, f, map[string]any{"content_hash": nil}) })
		upsertSkip(t, f, skip)
		if name := stringValue(f.row("doc-1").Name); name != "skipped.pdf" {
			t.Fatalf("name %q; want skipped.pdf", name)
		}
		if rev := metadataRev(engine); rev != "skip" {
			t.Fatalf("metadata rev %v; want the skip's", rev)
		}
		if task := f.task("doc-1"); task == nil {
			t.Fatal("no ingestion task; want the skip's parse started")
		}
	})
	t.Run("equal hash (control)", func(t *testing.T) {
		f, engine, skip := setup(t)
		upsertSkip(t, f, skip)
		if name := stringValue(f.row("doc-1").Name); name != "skipped.pdf" {
			t.Fatalf("name %q; want skipped.pdf", name)
		}
		if rev := metadataRev(engine); rev != "skip" {
			t.Fatalf("metadata rev %v; want the skip's", rev)
		}
		if task := f.task("doc-1"); task == nil {
			t.Fatal("no ingestion task; want the skip's parse started")
		}
	})
	// R2: H0 -> H1 -> H0 both commit after the skip's unlocked read: the
	// re-read hash equals the skip's, but the row names the second change's
	// object; the skip's file row must name that location.
	t.Run("same hash at a moved location", func(t *testing.T) {
		f, _, skip := setup(t)
		first := f.input("kb-1", "doc-1", syncBlob1, "", false)
		second := f.input("kb-1", "doc-1", syncBlob0, "", false)
		var errs []error
		f.afterSkipRead(func() {
			for _, in := range []service.DocumentUpsertInput{first, second} {
				result, err := f.upsert(in)
				if err == nil && result.Action != service.DocumentActionUpdated {
					err = fmt.Errorf("change %+v; want Updated", result)
				}
				errs = append(errs, err)
			}
		})
		upsertSkip(t, f, skip)
		if len(errs) != 2 || errs[0] != nil || errs[1] != nil {
			t.Fatalf("changes %v; want both Updated", errs)
		}
		row := f.row("doc-1")
		if stringValue(row.ContentHash) != contentHashHex([]byte(syncBlob0)) {
			t.Fatalf("hash %q; want H0 again", stringValue(row.ContentHash))
		}
		if location := f.fileLocation("doc-1"); location != stringValue(row.Location) {
			t.Fatalf("file row names %q, the document %q; want the document's location", location, stringValue(row.Location))
		}
		// Only the skip writes this name: the two changes left the file row on
		// the current location already, so the location alone passes a skip
		// that wrote nothing.
		if name := stringValue(row.Name); name != "skipped.pdf" {
			t.Fatalf("name %q; want skipped.pdf (the skip proceeds on its own content)", name)
		}
		f.assertCommitted("kb-1", "doc-1", syncBlob0, contentHashHex([]byte(syncBlob0)))
	})
}

// syncEndState is one row of the end-state table (A4.3 with v2.2 Q2 and #6):
// where a changed-source sync fails, and what it leaves.
type syncEndState struct {
	name      string
	fork      bool
	autoParse bool
	// inject arms the failure; clear removes it before the next sync.
	inject, clear func(f *syncFixture)
	// row: "old" (fields, location and hash H0), "old-null" (fields and
	// location, hash NULL), "new-null" (the attempt's object, hash NULL).
	row      string
	prevKept bool
	purged   bool
	// task is the ingestion task's status after the attempt; "" none.
	task string
}

// TestSyncUpsertEndStates pins every reachable row of the update path's
// end-state table: the row, the objects, the prior output and the task after
// the failing attempt, and that the next sync publishes and commits. (Crash
// rows are records; a metadata failure needs the engine and shares the file
// row's row.)
func TestSyncUpsertEndStates(t *testing.T) {
	off := func(*syncFixture) {}
	setStatus := func(status string) func(f *syncFixture) {
		return func(f *syncFixture) {
			if err := f.db.Model(&entity.IngestionTask{}).Where("id = ?", "it-doc-1").Update("status", status).Error; err != nil {
				f.t.Fatal(err)
			}
		}
	}
	dropFaults := func(f *syncFixture) {
		for _, fault := range f.faults {
			fault.armed = false
		}
	}
	for _, c := range []syncEndState{
		{name: "staging", autoParse: true, inject: func(f *syncFixture) { f.objects.putErr = errors.New("put failed") },
			clear: func(f *syncFixture) { f.objects.putErr = nil }, row: "old", prevKept: true, task: common.COMPLETED},
		{name: "invalidation write", fork: true, autoParse: true,
			inject: func(f *syncFixture) { f.fault("update", "document", hashWrite(true), "invalidation failed") }, clear: dropFaults,
			row: "old", prevKept: true, task: common.COMPLETED},
		{name: "RUNNING task", autoParse: true, inject: setStatus(common.RUNNING), clear: setStatus(common.COMPLETED),
			row: "old", prevKept: true, task: common.RUNNING},
		{name: "STOPPING task", autoParse: true, inject: setStatus(common.STOPPING), clear: setStatus(common.STOPPED),
			row: "old", prevKept: true, task: common.STOPPING},
		{name: "busy lease", fork: true, autoParse: true, inject: func(f *syncFixture) { f.locks.held["doc-1"] = "another run" },
			clear: func(f *syncFixture) { delete(f.locks.held, "doc-1") }, row: "old", prevKept: true, task: common.COMPLETED},
		{name: "admission refusal", fork: true, autoParse: true, inject: func(f *syncFixture) { f.admitter.refuse["doc-1"] = []string{"raptor"} },
			clear: func(f *syncFixture) { delete(f.admitter.refuse, "doc-1") }, row: "old", prevKept: true, task: common.COMPLETED},
		{name: "source stat", fork: true, autoParse: true, inject: func(f *syncFixture) { f.objects.skewStaged = true },
			clear: func(f *syncFixture) { f.objects.skewStaged = false }, row: "old", prevKept: true, task: common.COMPLETED},
		{name: "clear after the purge", fork: true, autoParse: true,
			inject: func(f *syncFixture) {
				f.svc.purgeTaskState = func(context.Context, string) error { return errors.New("task state purge failed") }
			},
			// The task cache is purged after the row is deleted (rc3's
			// cleanupDocumentTask order, D15 §4): a failed purge leaves no row.
			clear: func(f *syncFixture) { f.svc.purgeTaskState = func(context.Context, string) error { return nil } },
			row:   "old-null", prevKept: true, purged: true},
		{name: "publish write", fork: true, autoParse: true,
			inject: func(f *syncFixture) { f.fault("update", "document", updates([]string{"location"}), "publish failed") }, clear: dropFaults,
			row: "old-null", prevKept: true, purged: true},
		{name: "file row", fork: true, autoParse: true,
			inject: func(f *syncFixture) { f.fault("update", "file", updates([]string{"location"}), "file row failed") }, clear: dropFaults,
			row: "new-null", prevKept: true, purged: true},
		{name: "enqueue: run identity", fork: true, autoParse: true,
			inject: func(f *syncFixture) { f.fault("create", "pipeline_operation_log", nil, "run identity failed") }, clear: dropFaults,
			row: "new-null", purged: true},
		{name: "enqueue: run identity, rollback failed", fork: true, autoParse: true,
			inject: func(f *syncFixture) {
				rollback := &syncFault{op: "delete", table: "ingestion_task", err: errors.New("rollback failed")}
				identity := f.fault("create", "pipeline_operation_log", nil, "run identity failed")
				identity.then = rollback
				f.faults = append(f.faults, rollback)
			}, clear: dropFaults, row: "new-null", purged: true, task: common.CREATED},
		{name: "enqueue: broker publish", fork: true, autoParse: true,
			inject: func(f *syncFixture) { f.broker.err = errors.New("broker down") }, clear: func(f *syncFixture) { f.broker.err = nil },
			row: "new-null", purged: true, task: common.FAILED},
		{name: "enqueue: scheduled mark after the broker", fork: true, autoParse: true,
			inject: func(f *syncFixture) {
				f.fault("update", "ingestion_task", statusWrite(common.SCHEDULED), "mark failed")
			},
			clear: dropFaults, row: "new-null", purged: true, task: common.CREATED},
		{name: "commit", fork: true, autoParse: true,
			inject: func(f *syncFixture) { f.fault("update", "document", hashWrite(false), "commit failed") }, clear: dropFaults,
			row: "new-null", purged: true, task: common.SCHEDULED},
		{name: "no auto_parse: publish write", inject: func(f *syncFixture) {
			f.fault("update", "document", updates([]string{"location"}), "publish failed")
		}, clear: dropFaults, row: "old", prevKept: true, task: common.COMPLETED},
		{name: "no auto_parse: file row", inject: func(f *syncFixture) {
			f.fault("update", "file", updates([]string{"location"}), "file row failed")
		}, clear: dropFaults, row: "new-null", prevKept: true, task: common.COMPLETED},
		{name: "no auto_parse: commit", inject: func(f *syncFixture) {
			f.fault("update", "document", hashWrite(false), "commit failed")
		}, clear: dropFaults, row: "new-null", task: common.COMPLETED},
	} {
		t.Run(c.name, func(t *testing.T) {
			f := newSyncFixture(t)
			if c.fork {
				f.forkDataset("kb-1")
			} else {
				insertTestKB(t, "kb-1", "tenant-1", 0, 0, 0)
			}
			k0, h0, h1 := stagedKey("doc-1", "t0"), contentHashHex([]byte(syncBlob0)), contentHashHex([]byte(syncBlob1))
			f.syncedDocument("doc-1", "kb-1", k0, syncBlob0, h0)
			if c.clear == nil {
				c.clear = off
			}
			c.inject(f)
			if _, err := f.upsert(f.input("kb-1", "doc-1", syncBlob1, "", c.autoParse)); err == nil {
				t.Fatal("the failing attempt succeeded")
			}
			row := f.row("doc-1")
			location := stringValue(row.Location)
			switch c.row {
			case "old":
				if location != k0 || row.Size != int64(len(syncBlob0)) || stringValue(row.ContentHash) != h0 || f.hashIsNull("doc-1") {
					t.Fatalf("row names %q, size %d, hash %q; want it unchanged with H0", location, row.Size, stringValue(row.ContentHash))
				}
			case "old-null":
				if location != k0 || row.Size != int64(len(syncBlob0)) || !f.hashIsNull("doc-1") {
					t.Fatalf("row names %q, size %d, NULL %v; want it unchanged with no hash", location, row.Size, f.hashIsNull("doc-1"))
				}
			case "new-null":
				if data, ok := f.object("kb-1", location); location == k0 || !ok || data != syncBlob1 || row.Size != int64(len(syncBlob1)) || !f.hashIsNull("doc-1") {
					t.Fatalf("row names %q (present %v), size %d, NULL %v; want the new object, no hash", location, ok, row.Size, f.hashIsNull("doc-1"))
				}
			}
			staged := f.stagedKeys("kb-1", "doc-1")
			wantStaged := map[bool]int{false: 0, true: 1}[c.row == "new-null"] + map[bool]int{false: 0, true: 1}[c.prevKept]
			if _, ok := f.object("kb-1", k0); ok != c.prevKept || len(staged) != wantStaged {
				t.Fatalf("previous object present %v (want %v); staged objects %v", ok, c.prevKept, staged)
			}
			if purged := len(f.purger.docs) > 0; purged != c.purged {
				t.Fatalf("purged %v; want %v", f.purger.docs, c.purged)
			}
			status := ""
			if task := f.task("doc-1"); task != nil {
				status = task.Status
			}
			if status != c.task {
				t.Fatalf("task %q; want %q", status, c.task)
			}
			c.clear(f)
			result, err := f.upsert(f.input("kb-1", "doc-1", syncBlob1, "", c.autoParse))
			if err != nil || result.Action != service.DocumentActionUpdated {
				t.Fatalf("next sync = %+v, %v; want it published and committed", result, err)
			}
			f.assertCommitted("kb-1", "doc-1", syncBlob1, h1)
		})
	}
}

// TestSyncInsertEndStates pins the insert path's rows: a failed location write
// or file-manager link rolls the row back and removes the staged object (a
// failed rollback keeps the object its row names); a failure after the link
// keeps the row with a NULL hash and its object, and the next sync takes the
// update path.
func TestSyncInsertEndStates(t *testing.T) {
	for _, c := range []struct {
		name   string
		inject func(f *syncFixture)
		// kept: the row survives the attempt (naming its object, hash NULL).
		kept bool
		task string
	}{
		{"location write", func(f *syncFixture) {
			f.fault("update", "document", updates([]string{"location"}), "location write failed")
		}, false, ""},
		{"file-manager link", func(f *syncFixture) { f.fault("create", "file2document", nil, "link failed") }, false, ""},
		{"file-manager link, rollback failed", func(f *syncFixture) {
			f.fault("create", "file2document", nil, "link failed")
			f.fault("delete", "document", nil, "rollback failed")
		}, true, ""},
		{"enqueue: run identity", func(f *syncFixture) { f.fault("create", "pipeline_operation_log", nil, "run identity failed") }, true, ""},
		{"enqueue: broker publish", func(f *syncFixture) { f.broker.err = errors.New("broker down") }, true, common.FAILED},
		{"commit", func(f *syncFixture) { f.fault("update", "document", hashWrite(false), "commit failed") }, true, common.SCHEDULED},
	} {
		t.Run(c.name, func(t *testing.T) {
			f := newSyncFixture(t)
			insertTestKB(t, "kb-1", "tenant-1", 0, 0, 0)
			c.inject(f)
			if _, err := f.upsert(f.input("kb-1", "doc-1", syncBlob0, "", true)); err == nil {
				t.Fatal("the failing insert succeeded")
			}
			var n int64
			if err := f.db.Model(&entity.Document{}).Where("id = ?", "doc-1").Count(&n).Error; err != nil {
				t.Fatal(err)
			}
			staged := f.stagedKeys("kb-1", "doc-1")
			if !c.kept {
				if n != 0 || len(staged) != 0 {
					t.Fatalf("rows %d, staged objects %v; want the insert rolled back and its object removed", n, staged)
				}
			} else {
				row := f.row("doc-1")
				if len(staged) != 1 || stringValue(row.Location) != staged[0] || !f.hashIsNull("doc-1") {
					t.Fatalf("row names %q, staged %v, NULL %v; want the row naming its object, no hash", stringValue(row.Location), staged, f.hashIsNull("doc-1"))
				}
			}
			if task := f.task("doc-1"); (task == nil) != (c.task == "") || (task != nil && task.Status != c.task) {
				t.Fatalf("task %+v; want %q", task, c.task)
			}
			for _, fault := range f.faults {
				fault.armed = false
			}
			f.broker.err = nil
			want := service.DocumentActionUpdated
			if !c.kept {
				want = service.DocumentActionAdded
			}
			result, err := f.upsert(f.input("kb-1", "doc-1", syncBlob0, "", true))
			if err != nil || result.Action != want {
				t.Fatalf("next sync = %+v, %v; want %s", result, err, want)
			}
			f.assertCommitted("kb-1", "doc-1", syncBlob0, contentHashHex([]byte(syncBlob0)))
		})
	}
}

// TestSyncDocumentAutoParseRejectsMissingConnectorOwner: an auto-parse runs as
// the connector's owner; a connector without one is refused before anything
// is staged or written (rebase invariant L32: a refused sync changes nothing).
func TestSyncDocumentAutoParseRejectsMissingConnectorOwner(t *testing.T) {
	f := newSyncFixture(t)
	insertTestKB(t, "kb-1", "tenant-1", 0, 0, 0)
	for _, docID := range []string{"doc-new", "doc-1"} {
		if docID == "doc-1" {
			f.syncedDocument("doc-1", "kb-1", stagedKey("doc-1", "t0"), syncBlob0, contentHashHex([]byte(syncBlob0)))
		}
		before := f.syncSnapshot()
		in := f.input("kb-1", docID, syncBlob1, "", true)
		in.TaskContext.Connector.UserID = ""
		if _, err := f.upsert(in); err == nil || !strings.Contains(err.Error(), "connector connector-1 has no owner user_id") {
			t.Fatalf("%s: Upsert = %v; want the missing connector owner", docID, err)
		}
		f.assertSyncUntouched(before)
		if keys := f.stagedKeys("kb-1", docID); docID == "doc-new" && len(keys) != 0 {
			t.Fatalf("%s: staged objects %v; want none", docID, keys)
		}
	}
}

// TestSyncDocumentReenqueuesParseWithConnectorOwner: the skip path's re-enqueue
// of an unparsed synced document runs as the connector's owner.
func TestSyncDocumentReenqueuesParseWithConnectorOwner(t *testing.T) {
	f := newSyncFixture(t)
	insertTestKB(t, "kb-1", "tenant-1", 0, 0, 0)
	if _, err := f.upsert(f.input("kb-1", "doc-new", syncBlob0, "", false)); err != nil {
		t.Fatalf("sync without auto_parse: %v", err)
	}
	if task := f.task("doc-new"); task != nil {
		t.Fatalf("task %+v before the auto_parse sync; want none", task)
	}
	in := f.input("kb-1", "doc-new", syncBlob0, "", true)
	in.TaskContext.Connector.UserID = "connector-owner"
	// The parse runs the dataset's run check as the connector owner, so the
	// owner is a member of the tenant.
	status := string(entity.StatusValid)
	if err := f.db.Create(&entity.UserTenant{ID: "ut-connector-owner", UserID: "connector-owner", TenantID: "tenant-1",
		Role: "normal", InvitedBy: "tenant-1", Status: &status}).Error; err != nil {
		t.Fatal(err)
	}
	result, err := f.upsert(in)
	if err != nil || result.Action != service.DocumentActionSkipped {
		t.Fatalf("parse retry = %+v, %v; want skipped", result, err)
	}
	task := f.task("doc-new")
	if task == nil || task.UserID != "connector-owner" {
		t.Fatalf("enqueued task %+v; want one owned by connector-owner", task)
	}
}

func TestSyncDocumentParseContextUsesConnectorIdentity(t *testing.T) {
	ctx := permission.WithIdentity(t.Context(), "request-user", "request-tenant")
	parseCtx, err := syncDocumentParseContext(ctx, service.SyncTaskContext{
		Connector: entity.Connector{ID: "connector-1", UserID: "connector-owner", TenantID: "connector-tenant"},
	})
	if err != nil {
		t.Fatal(err)
	}
	if got := permission.UserIDFromContext(parseCtx); got != "connector-owner" {
		t.Fatalf("parse context user id = %q, want connector-owner", got)
	}
	if got := permission.TenantIDFromContext(parseCtx); got != "connector-tenant" {
		t.Fatalf("parse context tenant id = %q, want connector-tenant", got)
	}
}
