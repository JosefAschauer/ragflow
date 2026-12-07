package labdata

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
)

// rowsPresent counts the planned rows present in the lab.
func (l *labFixture) rowsPresent(t *testing.T, im *Importer) (present, total int) {
	t.Helper()
	all := append(append([]sqlRow{}, im.phase1...), im.phase2...)
	n, err := im.presentRows(all)
	if err != nil {
		t.Fatal(err)
	}
	return n, len(all)
}

func (l *labFixture) assertEmpty(t *testing.T) {
	t.Helper()
	im := l.importer(t, ModeImport)
	if err := im.plan(); err != nil {
		t.Fatal(err)
	}
	if present, _ := l.rowsPresent(t, im); present != 0 {
		t.Fatalf("%d planned rows present", present)
	}
	if len(l.qdrant.collections) != 0 || l.objects.count() != 0 {
		t.Fatalf("lab not empty: %d collections, %d objects", len(l.qdrant.collections), l.objects.count())
	}
}

func TestImportWritesTheLabAndRollsBack(t *testing.T) {
	lab := newLabFixture(t)
	if err := lab.run(t, ModeImport); err != nil {
		t.Fatal(err)
	}
	// Qdrant: every collection with every exported point, payload indexes.
	text := lab.qdrant.collections[textCollection(fixtureTenant)]
	if text == nil || len(text.points) != 3 || len(text.schema) != 2 {
		t.Fatalf("text collection %+v", text)
	}
	if vision := lab.qdrant.collections[mustVisionCollection(t, fixtureTenant, fixtureKB, 0)]; vision == nil || len(vision.points) != 1 {
		t.Fatalf("vision collection %+v", vision)
	}
	if lab.objects.count() != 4 {
		t.Fatalf("%d objects", lab.objects.count())
	}
	db := lab.db
	var kb entity.Knowledgebase
	if err := db.First(&kb, "id = ?", fixtureKB).Error; err != nil || kb.DocNum != 1 || kb.ChunkNum != 2 || kb.TokenNum != 17947 || kb.ParserID != "general" {
		t.Fatalf("kb %+v %v", kb, err)
	}
	var profile entity.ForkDatasetProfile
	if err := db.First(&profile, "kb_id = ?", fixtureKB).Error; err != nil || profile.Profile != entity.ForkProfileV1 ||
		profile.VisionSettings["vision_quantization"] != "none" || profile.ParserConfig["vision_sparse_mode"] != "sentence_transformers" {
		t.Fatalf("profile %+v %v", profile, err)
	}
	var docConfig entity.ForkDocumentConfig
	if err := db.First(&docConfig, "doc_id = ?", fixtureDoc).Error; err != nil || docConfig.ParserConfig["vision_sparse_mode"] != "off" || docConfig.KbID != fixtureKB {
		t.Fatalf("document config %+v %v", docConfig, err)
	}
	var task entity.IngestionTask
	if err := db.First(&task, "document_id = ?", fixtureDoc).Error; err != nil || task.Status != common.COMPLETED || task.PipelineLogID == nil {
		t.Fatalf("task %+v %v", task, err)
	}
	var log entity.PipelineOperationLog
	if err := db.First(&log, "id = ?", *task.PipelineLogID).Error; err != nil || log.OperationStatus != "3" || log.DocumentID != fixtureDoc {
		t.Fatalf("log %+v %v", log, err)
	}
	var events int64
	db.Model(&entity.IngestionTaskLog{}).Where("task_id = ?", task.ID).Count(&events)
	if events != 5 {
		t.Fatalf("%d events", events)
	}
	var inventory []entity.ForkObjectInventory
	db.Order("object_key").Find(&inventory)
	if len(inventory) != 2 || inventory[0].Key != "img1" || inventory[1].Key != "img1.caption.v1" || inventory[0].DocID != fixtureDoc || !strings.HasPrefix(inventory[0].TaskID, "import_") {
		t.Fatalf("inventory %+v (only images; sources and thumbnails are not inventoried)", inventory)
	}
	var root entity.File
	if err := db.First(&root, "parent_id = id AND tenant_id = ?", fixtureTenant).Error; err != nil || root.Name != "/" {
		t.Fatalf("root folder %+v %v", root, err)
	}
	var user entity.User
	if err := db.First(&user, "email = ?", LabEmail).Error; err != nil || user.Password != nil {
		t.Fatalf("user %+v %v", user, err)
	}
	var instance entity.TenantModelInstance
	if err := db.First(&instance, "id = ?", "290fe40f604311f1a650e1f56dd3f4e6").Error; err != nil || instance.Extra != `{"base_url":"http://model-egress:18080"}` || instance.APIKey != "" {
		t.Fatalf("instance %+v %v", instance, err)
	}
	if _, err := os.Stat(filepath.Join(lab.state, "import_report.json")); err != nil {
		t.Fatal(err)
	}
	entries, _, err := readJournal(filepath.Join(lab.state, journalName))
	if err != nil || entries[0].Kind != "header" || entries[len(entries)-1].Kind != "sql" || entries[len(entries)-1].Key != "phase2" {
		t.Fatalf("journal %+v %v", entries, err)
	}

	// A second import refuses: the targets exist.
	if err := lab.run(t, ModeImport); err == nil || !strings.Contains(err.Error(), "targets exist") {
		t.Fatalf("second import: %v", err)
	}
	// Resume over a finished journal re-checks and writes nothing new.
	upserts := lab.qdrant.upserts
	if err := lab.run(t, ModeResume); err != nil {
		t.Fatal(err)
	}
	if lab.qdrant.upserts != upserts {
		t.Fatal("resume of a finished import upserted again")
	}
	// Rollback removes exactly the journaled writes.
	if err := lab.run(t, ModeRollback); err != nil {
		t.Fatal(err)
	}
	lab.assertEmpty(t)
	// After a completed rollback, import starts a new journal.
	if err := lab.run(t, ModeImport); err != nil {
		t.Fatalf("import after rollback: %v", err)
	}
	kept, _ := filepath.Glob(filepath.Join(lab.state, "import_journal.*.rolledback.jsonl"))
	if len(kept) != 1 {
		t.Fatalf("rolled-back journal kept as %v", kept)
	}
}

func TestImportResumesAfterAFailedWrite(t *testing.T) {
	lab := newLabFixture(t)
	lab.qdrant.failUpsertAt = 3
	if err := lab.run(t, ModeImport); err == nil || !strings.Contains(err.Error(), "injected failure") {
		t.Fatalf("import with a failing upsert: %v", err)
	}
	var tasks int64
	lab.db.Model(&entity.IngestionTask{}).Count(&tasks)
	if tasks != 0 {
		t.Fatal("finished-parse records written before the points")
	}
	if err := lab.run(t, ModeImport); err == nil || !strings.Contains(err.Error(), "targets exist") {
		t.Fatalf("a re-run in import mode was not refused: %v", err)
	}
	if err := lab.run(t, ModeResume); err != nil {
		t.Fatalf("resume: %v", err)
	}
	im := lab.importer(t, ModeResume)
	if err := im.plan(); err != nil {
		t.Fatal(err)
	}
	if present, total := lab.rowsPresent(t, im); present != total {
		t.Fatalf("%d of %d rows after resume", present, total)
	}
	if len(lab.qdrant.collections[textCollection(fixtureTenant)].points) != 3 {
		t.Fatal("text points missing after resume")
	}
	// A crash after a collection's create, before its payload index and done
	// entry: resume completes the collection.
	if err := lab.run(t, ModeRollback); err != nil {
		t.Fatal(err)
	}
	lab.qdrant.failUpsertAt = lab.qdrant.upserts + 1
	if err := lab.run(t, ModeImport); err == nil {
		t.Fatal("injected failure did not fail")
	}
	text := textCollection(fixtureTenant)
	rewriteJournal(t, lab, func(e journalEntry) bool { return !(e.Kind == "collection" && e.Key == text && e.State == "done") })
	delete(lab.qdrant.collections[text].schema, "content_with_weight")
	if err := lab.run(t, ModeResume); err != nil {
		t.Fatalf("resume with a half-built collection: %v", err)
	}
	if len(lab.qdrant.collections[text].schema) != 2 {
		t.Fatal("resume did not restore the payload index")
	}
}

// rewriteJournal keeps the journal entries keep accepts (a simulated crash).
func rewriteJournal(t *testing.T, lab *labFixture, keep func(journalEntry) bool) {
	t.Helper()
	path := filepath.Join(lab.state, journalName)
	entries, _, err := readJournal(path)
	if err != nil {
		t.Fatal(err)
	}
	var lines []string
	for _, e := range entries {
		if keep(e) {
			data, err := json.Marshal(e)
			if err != nil {
				t.Fatal(err)
			}
			lines = append(lines, string(data))
		}
	}
	if err := os.WriteFile(path, []byte(strings.Join(lines, "\n")+"\n"), 0o600); err != nil {
		t.Fatal(err)
	}
}

// tearJournal cuts the journal's last line in half, as a write killed part-way
// leaves it, and returns the journal's bytes after the cut.
func tearJournal(t *testing.T, lab *labFixture) []byte {
	t.Helper()
	path := filepath.Join(lab.state, journalName)
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	last := strings.LastIndexByte(strings.TrimSuffix(string(data), "\n"), '\n') + 1
	torn := data[:last+(len(data)-last)/2]
	if err := os.WriteFile(path, torn, 0o600); err != nil {
		t.Fatal(err)
	}
	return torn
}

// assertJournalWhole reads the journal back: every line parses and none is torn.
func assertJournalWhole(t *testing.T, lab *labFixture) []journalEntry {
	t.Helper()
	path := filepath.Join(lab.state, journalName)
	entries, complete, err := readJournal(path)
	if err != nil {
		t.Fatalf("journal unreadable: %v", err)
	}
	if info, _ := os.Stat(path); info.Size() != complete {
		t.Fatalf("journal ends in an unfinished line (%d of %d bytes complete)", complete, info.Size())
	}
	return entries
}

func TestImportRecoversFromATornJournalLine(t *testing.T) {
	// Resume: the torn final line (a batch begin) is ignored and cut, the
	// import completes, and the journal stays readable.
	lab := newLabFixture(t)
	lab.qdrant.failUpsertAt = 3
	if err := lab.run(t, ModeImport); err == nil {
		t.Fatal("injected failure did not fail")
	}
	torn := tearJournal(t, lab)
	if entries, complete, err := readJournal(filepath.Join(lab.state, journalName)); err != nil || complete >= int64(len(torn)) || len(entries) == 0 {
		t.Fatalf("torn journal: %d entries, %d of %d bytes complete, %v", len(entries), complete, len(torn), err)
	}
	if err := lab.run(t, ModeResume); err != nil {
		t.Fatalf("resume over a torn journal line: %v", err)
	}
	entries := assertJournalWhole(t, lab)
	if last := entries[len(entries)-1]; last.Kind != "sql" || last.Key != "phase2" || last.State != "done" {
		t.Fatalf("resumed journal ends in %+v", last)
	}
	im := lab.importer(t, ModeResume)
	if err := im.plan(); err != nil {
		t.Fatal(err)
	}
	if present, total := lab.rowsPresent(t, im); present != total {
		t.Fatalf("%d of %d rows after resume", present, total)
	}

	// Rollback: the earlier begins are undone and the rollback is journaled.
	lab = newLabFixture(t)
	lab.qdrant.failUpsertAt = 3
	if err := lab.run(t, ModeImport); err == nil {
		t.Fatal("injected failure did not fail")
	}
	tearJournal(t, lab)
	if err := lab.run(t, ModeRollback); err != nil {
		t.Fatalf("rollback over a torn journal line: %v", err)
	}
	lab.assertEmpty(t)
	entries = assertJournalWhole(t, lab)
	if last := entries[len(entries)-1]; last.Kind != "rollback" || last.State != "done" {
		t.Fatalf("rolled-back journal ends in %+v", last)
	}

	// A malformed line that is not a torn final line still fails.
	for name, corrupt := range map[string]func([]byte) []byte{
		"malformed middle line": func(data []byte) []byte {
			first := strings.IndexByte(string(data), '\n') + 1
			return append(append(append([]byte{}, data[:first]...), "{not json\n"...), data[first:]...)
		},
		"malformed terminated final line": func(data []byte) []byte { return append(append([]byte{}, data...), "{not json\n"...) },
	} {
		lab := newLabFixture(t)
		lab.qdrant.failUpsertAt = 3
		if err := lab.run(t, ModeImport); err == nil {
			t.Fatal("injected failure did not fail")
		}
		path := filepath.Join(lab.state, journalName)
		data, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, corrupt(data), 0o600); err != nil {
			t.Fatal(err)
		}
		for _, mode := range []ImportMode{ModeResume, ModeRollback} {
			if err := lab.run(t, mode); err == nil {
				t.Errorf("%s: %s accepted the journal", name, mode)
			}
		}
	}
}

// labState is what rollback could delete: the planned rows present, the
// collections, the objects and the journal length.
type labState struct{ rows, collections, objects, journal int }

func (l *labFixture) snapshot(t *testing.T) labState {
	t.Helper()
	im := l.importer(t, ModeImport)
	if err := im.plan(); err != nil {
		t.Fatal(err)
	}
	rows, _ := l.rowsPresent(t, im)
	entries, _, err := readJournal(filepath.Join(l.state, journalName))
	if err != nil {
		t.Fatal(err)
	}
	return labState{rows: rows, collections: len(l.qdrant.collections), objects: l.objects.count(), journal: len(entries)}
}

// assertRollbackRefused runs rollback, expects a refusal naming want, and
// that nothing was deleted or journaled.
func (l *labFixture) assertRollbackRefused(t *testing.T, want ...string) {
	t.Helper()
	before := l.snapshot(t)
	err := l.run(t, ModeRollback)
	if err == nil || !strings.Contains(err.Error(), "rollback refused, nothing was deleted") {
		t.Fatalf("rollback over lab work: %v", err)
	}
	for _, w := range want {
		if !strings.Contains(err.Error(), w) {
			t.Errorf("refusal does not name %q: %v", w, err)
		}
	}
	if after := l.snapshot(t); after != before {
		t.Fatalf("refused rollback changed the lab: %+v -> %+v", before, after)
	}
}

// Rollback refuses after a lab re-parse of an imported document: the newer
// run's task, log and events would be orphaned under deleted documents,
// datasets and collections. Deleting that run by hand lets rollback finish.
func TestImportRollbackRefusesOverANewerRun(t *testing.T) {
	lab := newLabFixture(t)
	if err := lab.run(t, ModeImport); err != nil {
		t.Fatal(err)
	}
	var imported entity.IngestionTask
	if err := lab.db.First(&imported, "document_id = ?", fixtureDoc).Error; err != nil {
		t.Fatal(err)
	}
	// The re-parse.
	if err := lab.db.Delete(&entity.IngestionTask{}, "id = ?", imported.ID).Error; err != nil {
		t.Fatal(err)
	}
	newerTask, newerLog, runCount, status := "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", 2, "1"
	if err := lab.db.Create(&entity.PipelineOperationLog{ID: newerLog, DocumentID: fixtureDoc, RunCount: &runCount, TenantID: fixtureTenant, KbID: fixtureKB,
		ParserID: "naive", DSL: entity.JSONMap{}, TaskType: string(entity.PipelineTaskTypeParse), OperationStatus: string(entity.TaskStatusRunning), Status: &status}).Error; err != nil {
		t.Fatal(err)
	}
	if err := lab.db.Create(&entity.IngestionTask{ID: newerTask, UserID: fixtureTenant, DocumentID: fixtureDoc, DatasetID: fixtureKB, Status: common.RUNNING,
		PipelineLogID: &newerLog}).Error; err != nil {
		t.Fatal(err)
	}
	if err := lab.db.Create(&entity.IngestionTaskLog{TaskID: newerTask, PipelineLogID: &newerLog, Checkpoint: entity.JSONMap{}, Message: "Task is running..."}).Error; err != nil {
		t.Fatal(err)
	}
	lab.assertRollbackRefused(t, "ingestion_task "+newerTask, "pipeline_operation_log "+newerLog)
	count := func(model any, where string, args ...any) int64 {
		var n int64
		if err := lab.db.Model(model).Where(where, args...).Count(&n).Error; err != nil {
			t.Fatal(err)
		}
		return n
	}
	if n := count(&entity.IngestionTask{}, "id = ?", newerTask) + count(&entity.PipelineOperationLog{}, "id = ?", newerLog) +
		count(&entity.IngestionTaskLog{}, "task_id = ?", newerTask); n != 3 {
		t.Fatalf("the newer run lost rows (%d of 3 left)", n)
	}
	// The manual recovery: delete the newer run, then roll back.
	for _, del := range []struct {
		model any
		where string
		arg   string
	}{{&entity.IngestionTaskLog{}, "task_id = ?", newerTask}, {&entity.IngestionTask{}, "id = ?", newerTask}, {&entity.PipelineOperationLog{}, "id = ?", newerLog}} {
		if err := lab.db.Where(del.where, del.arg).Delete(del.model).Error; err != nil {
			t.Fatal(err)
		}
	}
	if err := lab.run(t, ModeRollback); err != nil {
		t.Fatalf("rollback after the newer run was removed: %v", err)
	}
	lab.assertEmpty(t)
	if n := count(&entity.IngestionTaskLog{}, "1 = 1"); n != 0 {
		t.Fatalf("%d task events survived the rollback", n)
	}
}

// Rollback refuses while the lab holds any one kind of work on the imported
// tenant: a task or run log of an imported document that is not the
// import's, a document added to an imported dataset, a dataset added to the
// imported tenant, a sidecar task row on an imported dataset (visual graph)
// or document (purge).
func TestImportRollbackRefusesOverLabWork(t *testing.T) {
	foreign, runCount := "cccccccccccccccccccccccccccccccc", 2
	for _, c := range []struct {
		name  string
		model any
		want  string
	}{
		{"task", &entity.IngestionTask{ID: foreign, UserID: fixtureTenant, DocumentID: fixtureDoc, DatasetID: fixtureKB, Status: common.RUNNING}, "ingestion_task " + foreign},
		{"run log", &entity.PipelineOperationLog{ID: foreign, DocumentID: fixtureDoc, RunCount: &runCount, TenantID: fixtureTenant, KbID: fixtureKB, ParserID: "naive",
			DSL: entity.JSONMap{}, TaskType: string(entity.PipelineTaskTypeParse), OperationStatus: string(entity.TaskStatusRunning)}, "pipeline_operation_log " + foreign},
		{"visual-graph task", &entity.Task{ID: foreign, DocID: fixtureKB, TaskType: "visual_graph"}, "task " + foreign},
		{"purge task", &entity.Task{ID: foreign, DocID: fixtureDoc, TaskType: "purge"}, "task " + foreign},
		{"document", &entity.Document{ID: foreign, KbID: fixtureKB, ParserID: "naive", ParserConfig: entity.JSONMap{}, Type: "pdf", CreatedBy: fixtureTenant, Suffix: "pdf"}, "document " + foreign},
		{"dataset", &entity.Knowledgebase{ID: foreign, TenantID: fixtureTenant, Name: "lab dataset", EmbdID: "e", CreatedBy: fixtureTenant, ParserConfig: entity.JSONMap{}}, "knowledgebase " + foreign},
	} {
		t.Run(c.name, func(t *testing.T) {
			lab := newLabFixture(t)
			if err := lab.run(t, ModeImport); err != nil {
				t.Fatal(err)
			}
			if _, ok := c.model.(*entity.IngestionTask); ok {
				// One task per document: the foreign task replaces the import's.
				if err := lab.db.Where("document_id = ?", fixtureDoc).Delete(&entity.IngestionTask{}).Error; err != nil {
					t.Fatal(err)
				}
			}
			if err := lab.db.Create(c.model).Error; err != nil {
				t.Fatal(err)
			}
			lab.assertRollbackRefused(t, c.want)
			if err := lab.db.Delete(c.model).Error; err != nil {
				t.Fatal(err)
			}
			if err := lab.run(t, ModeRollback); err != nil {
				t.Fatalf("rollback after the lab work was removed: %v", err)
			}
			lab.assertEmpty(t)
		})
	}
}

// A second importer on the same state directory refuses while the first
// holds the journal; the lock is released on close.
func TestJournalLockExcludesASecondImporter(t *testing.T) {
	dir := fastTempDir(t)
	path := filepath.Join(dir, journalName)
	first, err := openJournal(path, ModeImport, "a")
	if err != nil {
		t.Fatal(err)
	}
	size := func() int64 {
		info, err := os.Stat(path)
		if err != nil {
			t.Fatal(err)
		}
		return info.Size()
	}
	held := size()
	for _, mode := range []ImportMode{ModeImport, ModeResume, ModeRollback} {
		if _, err := openJournal(path, mode, "a"); err == nil || !strings.Contains(err.Error(), "another importer") {
			t.Fatalf("%s while the journal is held: %v", mode, err)
		}
	}
	if size() != held {
		t.Fatal("a refused importer changed the journal")
	}
	if err := first.close(); err != nil {
		t.Fatal(err)
	}
	second, err := openJournal(path, ModeResume, "a")
	if err != nil {
		t.Fatalf("resume after the first importer closed: %v", err)
	}
	second.close()
}

// On resume, an object group the journal never began is uploaded only when
// none of its keys exists.
func TestImportResumeChecksObjectGroupsItNeverBegan(t *testing.T) {
	lab := newLabFixture(t)
	lab.qdrant.failUpsertAt = 1
	if err := lab.run(t, ModeImport); err == nil {
		t.Fatal("injected failure did not fail")
	}
	// The journal never began the object group, and its objects are gone.
	rewriteJournal(t, lab, func(e journalEntry) bool { return e.Kind != "objects" })
	keys, _ := lab.objects.ListKeys(t.Context(), fixtureKB)
	for _, k := range keys {
		_ = lab.objects.Remove(t.Context(), fixtureKB, k)
	}
	if lab.objects.count() != 0 {
		t.Fatalf("%d objects left", lab.objects.count())
	}
	// One key of the group written by someone else.
	if err := lab.objects.Put(t.Context(), fixtureKB, "img1", []byte("not this import's")); err != nil {
		t.Fatal(err)
	}
	if err := lab.run(t, ModeResume); err == nil || !strings.Contains(err.Error(), "did not write it") {
		t.Fatalf("resume over an object it did not write: %v", err)
	}
	if data, err := lab.objects.Get(t.Context(), fixtureKB, "img1"); err != nil || string(data) != "not this import's" {
		t.Fatalf("the foreign object was overwritten: %q %v", data, err)
	}
	// With every key of the group absent, resume uploads the group.
	_ = lab.objects.Remove(t.Context(), fixtureKB, "img1")
	if err := lab.run(t, ModeResume); err != nil {
		t.Fatalf("resume of a never-begun group with its keys absent: %v", err)
	}
	if lab.objects.count() != 4 {
		t.Fatalf("%d objects after resume", lab.objects.count())
	}
}

func TestImportResumeRefusesWhatItDidNotWrite(t *testing.T) {
	lab := newLabFixture(t)
	lab.qdrant.failUpsertAt = 1
	if err := lab.run(t, ModeImport); err == nil {
		t.Fatal("injected failure did not fail")
	}
	// A collection present in the lab that the journal never began.
	meta := docMetaCollection(fixtureTenant)
	rewriteJournal(t, lab, func(e journalEntry) bool { return !(e.Kind == "collection" && e.Key == meta) })
	if err := lab.run(t, ModeResume); err == nil || !strings.Contains(err.Error(), "did not create it") {
		t.Fatalf("resume adopted a collection it did not journal: %v", err)
	}
	// A phase the journal began whose rows are partly present.
	lab = newLabFixture(t)
	if err := lab.run(t, ModeImport); err != nil {
		t.Fatal(err)
	}
	rewriteJournal(t, lab, func(e journalEntry) bool { return !(e.Kind == "sql" && e.Key == "phase2" && e.State == "done") })
	if err := lab.db.Where("document_id = ?", fixtureDoc).Delete(&entity.IngestionTask{}).Error; err != nil {
		t.Fatal(err)
	}
	if err := lab.run(t, ModeResume); err == nil || !strings.Contains(err.Error(), "roll back") {
		t.Fatalf("resume over a partly present phase: %v", err)
	}
	// The same phase fully present (the commit landed, the done entry did not).
	lab = newLabFixture(t)
	if err := lab.run(t, ModeImport); err != nil {
		t.Fatal(err)
	}
	rewriteJournal(t, lab, func(e journalEntry) bool { return !(e.Kind == "sql" && e.Key == "phase2" && e.State == "done") })
	if err := lab.run(t, ModeResume); err != nil {
		t.Fatalf("resume over a committed phase: %v", err)
	}
}

func TestImportVerifyCatchesACorruptedPoint(t *testing.T) {
	lab := newLabFixture(t)
	lab.qdrant.corrupt = func(p *Point) {
		if v, ok := p.Vectors["sparse"]; ok && len(v.Indices) == 2 && v.Indices[0] == 7 {
			v.Indices = []uint32{3, 7}
			p.Vectors["sparse"] = v
		}
	}
	err := lab.run(t, ModeImport)
	if err == nil || !strings.Contains(err.Error(), "digest") {
		t.Fatalf("a permuted sparse vector passed verification: %v", err)
	}
	var tasks, inventory int64
	lab.db.Model(&entity.IngestionTask{}).Count(&tasks)
	lab.db.Model(&entity.ForkObjectInventory{}).Count(&inventory)
	if tasks != 0 || inventory != 0 {
		t.Fatal("finished-parse records or inventory written after a failed verification")
	}
}

func TestImportRefusesPresentTargets(t *testing.T) {
	cases := map[string]func(t *testing.T, lab *labFixture){
		"object under a dataset bucket": func(t *testing.T, lab *labFixture) {
			_ = lab.objects.Put(t.Context(), fixtureKB, "stray", []byte("x"))
		},
		"collection": func(t *testing.T, lab *labFixture) {
			lab.qdrant.addPoints(t, mustVisionCollection(t, fixtureTenant, fixtureKB, 0))
		},
		"sql row": func(t *testing.T, lab *labFixture) {
			if err := lab.db.Create(&entity.SystemSettings{Name: "qdrant.text_lexical_migration.ragflow_" + fixtureTenant, Source: "x", DataType: "json", Value: "{}"}).Error; err != nil {
				t.Fatal(err)
			}
		},
	}
	for name, seed := range cases {
		t.Run(name, func(t *testing.T) {
			lab := newLabFixture(t)
			seed(t, lab)
			objects, collections := lab.objects.count(), len(lab.qdrant.collections)
			err := lab.run(t, ModeImport)
			if err == nil || !strings.Contains(err.Error(), "targets exist") {
				t.Fatalf("import over a present target: %v", err)
			}
			if lab.objects.count() != objects || len(lab.qdrant.collections) != collections || lab.qdrant.upserts != 0 {
				t.Fatal("the refused import wrote to the lab")
			}
			if _, err := os.Stat(filepath.Join(lab.state, journalName)); !os.IsNotExist(err) {
				t.Fatalf("the refused import left a journal: %v", err)
			}
		})
	}
}

func TestLoadExportRefusesWithoutProof(t *testing.T) {
	good := buildExport(t, nil, nil)
	cfg := func(e exportFixture) ImportConfig {
		return ImportConfig{Dir: e.dir, Confirm: e.sum, Mode: ModeImport, QdrantImage: fixtureQdrantImage}
	}
	if _, err := newImporter(cfg(good)); err != nil {
		t.Fatalf("the intact export was refused: %v", err)
	}
	wrong := cfg(good)
	wrong.Confirm = strings.Repeat("0", 64)
	if _, err := newImporter(wrong); err == nil || !strings.Contains(err.Error(), "LAB_IMPORT_CONFIRM") {
		t.Fatalf("a wrong LAB_IMPORT_CONFIRM was accepted: %v", err)
	}
	empty := cfg(good)
	empty.Confirm = ""
	if _, err := newImporter(empty); err == nil {
		t.Fatal("an empty LAB_IMPORT_CONFIRM was accepted")
	}
	otherImage := cfg(good)
	otherImage.QdrantImage = "sha256:other"
	if _, err := newImporter(otherImage); err == nil {
		t.Fatal("a lab Qdrant image other than production's was accepted")
	}
	tampered := buildExport(t, nil, nil)
	obj := filepath.Join(tampered.dir, "objects", objectFileName(fixtureKB, "img1"))
	if err := os.WriteFile(obj, []byte("changed"), 0o644); err != nil {
		t.Fatal(err)
	}
	if _, err := newImporter(cfg(tampered)); err == nil || !strings.Contains(err.Error(), "sha256") {
		t.Fatalf("a changed export file was accepted: %v", err)
	}
	written := buildExport(t, []Entry{{Client: "qdrant", Op: "PUT", Target: "/collections/ragflow_x"}}, nil)
	if _, err := newImporter(cfg(written)); err == nil || !strings.Contains(err.Error(), "ledger") {
		t.Fatalf("an export whose ledger holds a production write was accepted: %v", err)
	}
	// A manifest of the previous layout (no dataset tasks, no source_id
	// digests) is refused by its format name.
	previous := buildExport(t, nil, func(m *Manifest) { m.Format = "labdata-export-2" })
	if _, err := newImporter(cfg(previous)); err == nil || !strings.Contains(err.Error(), "manifest format") {
		t.Fatalf("a labdata-export-2 manifest was accepted: %v", err)
	}
	truncated := buildExport(t, nil, func(m *Manifest) { m.Ledgers["minio"] = 5 })
	if _, err := newImporter(cfg(truncated)); err == nil {
		t.Fatal("a ledger shorter than the manifest's count was accepted")
	}
	// An export whose document rows are older than its before snapshot.
	stale := buildExport(t, nil, func(m *Manifest) {
		m.Before.Documents[fixtureDoc] = DocState{Run: "0", Progress: "0", ChunkNum: "0", UpdateTime: "1789723190000"}
	})
	if _, err := newImporter(cfg(stale)); err == nil || !strings.Contains(err.Error(), "snapshot_before") {
		t.Fatalf("an export with stale document rows was accepted: %v", err)
	}
	// The exported dataset row against a before snapshot taken after
	// production moved the counters (accepted) or changed an included column
	// (refused).
	withSnapshotOf := func(change func(Row)) exportFixture {
		return buildExport(t, nil, func(m *Manifest) {
			kb := fixtureKnowledgebaseRow()
			change(kb)
			m.Before.Datasets[fixtureKB] = datasetState(kb)
		})
	}
	for name, change := range kbVolatileChanges {
		if _, err := newImporter(cfg(withSnapshotOf(change))); err != nil {
			t.Errorf("dataset %s moved by a parse elsewhere refused the import: %v", name, err)
		}
	}
	for name, change := range kbIncludedChanges {
		if _, err := newImporter(cfg(withSnapshotOf(change))); err == nil || !strings.Contains(err.Error(), "snapshot_before") {
			t.Errorf("dataset %s changed after the selection read was accepted: %v", name, err)
		}
	}
	// The import re-applies the export's own before/after and copy checks.
	for name, mutate := range map[string]func(m *Manifest){
		"dataset task moved": func(m *Manifest) {
			m.After.Tasks[fixtureVGTask] = TaskState{Progress: "0.5", UpdateTime: "1791587115396"}
		},
		"source_id digest moved": func(m *Manifest) { m.After.Sources["visual_graph/"+fixtureKB] = "x" },
		"copied source_id digest differs": func(m *Manifest) {
			for i := range m.Stores {
				if m.Stores[i].Store.Name == "visual_graph" {
					m.Stores[i].Sources = "x"
				}
			}
		},
		"document moved": func(m *Manifest) { m.After.Documents[fixtureDoc] = DocState{Run: "1"} },
	} {
		if _, err := newImporter(cfg(buildExport(t, nil, mutate))); err == nil || !strings.Contains(err.Error(), "snapshot_") {
			t.Errorf("%s: accepted (%v)", name, err)
		}
	}
}

func TestImporterRefusesABadExport(t *testing.T) {
	lab := newLabFixture(t)
	for name, mutate := range map[string]func(im *Importer){
		"no vision settings": func(im *Importer) { im.manifest.VisionSettings = nil },
		"no user row":        func(im *Importer) { im.tables["user"] = nil },
		"no root folder":     func(im *Importer) { im.tables["file"] = im.tables["file"][1:] },
		"a document missing": func(im *Importer) { im.tables["document"] = nil },
	} {
		im := lab.importer(t, ModeImport)
		mutate(im)
		if err := im.plan(); err == nil {
			t.Errorf("%s: planned", name)
		}
	}
}

func TestOrderFolders(t *testing.T) {
	root := &entity.File{ID: "r", ParentID: "r", TenantID: "t", Name: "/"}
	kb := &entity.File{ID: "k", ParentID: "r", TenantID: "t", Name: ".knowledgebase"}
	ds := &entity.File{ID: "d", ParentID: "k", TenantID: "t", Name: "TCM"}
	ordered, err := orderFolders([]*entity.File{ds, kb, root}, "t")
	if err != nil || ordered[0] != root || ordered[1] != kb || ordered[2] != ds {
		t.Fatalf("%v %v", ordered, err)
	}
	if _, err := orderFolders([]*entity.File{ds, kb, root}, "other"); err == nil {
		t.Fatal("another tenant's root accepted")
	}
	if _, err := orderFolders([]*entity.File{ds, kb}, "t"); err == nil {
		t.Fatal("dangling parent accepted")
	}
}

func TestJournalRequiresTheManifest(t *testing.T) {
	path := filepath.Join(fastTempDir(t), journalName)
	if _, err := openJournal(path, ModeResume, "a"); err == nil {
		t.Fatal("resume without a journal")
	}
	if _, err := openJournal(path, ModeRollback, "a"); err == nil {
		t.Fatal("rollback without a journal")
	}
	j, err := openJournal(path, ModeImport, "a")
	if err != nil {
		t.Fatal(err)
	}
	_ = j.write(journalEntry{Kind: "objects", Key: "000000", State: "begin", Keys: []string{"b/k"}})
	_ = j.write(journalEntry{Kind: "objects", Key: "000000", State: "done"})
	j.close()
	if _, err := openJournal(path, ModeImport, "a"); err == nil {
		t.Fatal("import over an unfinished journal")
	}
	if _, err := openJournal(path, ModeResume, "another-manifest"); err == nil {
		t.Fatal("resume accepted another manifest's journal")
	}
	again, err := openJournal(path, ModeResume, "a")
	if err != nil || !again.isDone("objects", "000000") || !again.began("objects", "000000") || again.isDone("objects", "000001") {
		t.Fatalf("resume journal %v %v", again, err)
	}
	again.close()
}
