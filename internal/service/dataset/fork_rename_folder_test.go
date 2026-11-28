package dataset

import (
	"fmt"
	"slices"
	"testing"

	mysqldriver "github.com/go-sql-driver/mysql"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/forksettings/validate"
)

// forkRename runs the fork update route with a name change of kb-f.
func forkRename(t *testing.T, svc *DatasetService, name string) error {
	t.Helper()
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"name":"`+name+`"}`, `{}`)}})
	_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`))
	return err
}

// forkRenameFolders writes the tenant root, .knowledgebase and, when
// dataset, kb-f's dataset folder "Fork".
func forkRenameFolders(t *testing.T, dataset bool) {
	t.Helper()
	insertRenameTestFolder(t, "root", "root", "tenant-1", "/", "")
	insertRenameTestFolder(t, "kb-root", "root", "tenant-1", ".knowledgebase", "knowledgebase")
	if dataset {
		insertRenameTestFolder(t, "fork-folder", "kb-root", "tenant-1", "Fork", "knowledgebase")
	}
}

func folderName(t *testing.T, db *gorm.DB, id string) string {
	t.Helper()
	var folder entity.File
	if err := db.Where("id = ?", id).Take(&folder).Error; err != nil {
		t.Fatal(err)
	}
	return folder.Name
}

// Register finding F-R (handover unit 5): the fork update route renames the
// dataset folder with the dataset, in the same transaction, as upstream's
// rename does; otherwise ensureKBFolder, which finds the folder by name,
// creates a second one. Cells: folder present (renamed, same id), case-only
// change (renamed), no dataset folder (none created), same name (untouched).
func TestUpdateForkDatasetRenamesTheDatasetFolder(t *testing.T) {
	for _, test := range []struct {
		name, newName, wantFolder string
		folder                    bool
	}{
		{name: "R1 folder present", newName: "Renamed", wantFolder: "Renamed", folder: true},
		{name: "R2 case only", newName: "FORK", wantFolder: "FORK", folder: true},
		{name: "R3 no dataset folder", newName: "Renamed"},
		{name: "R4 same name", newName: "Fork", wantFolder: "Fork", folder: true},
	} {
		t.Run(test.name, func(t *testing.T) {
			svc, db := forkUpdateFixture(t, `{}`, 0)
			forkRenameFolders(t, test.folder)
			files := countRows(t, db, &entity.File{})
			if err := forkRename(t, svc, test.newName); err != nil {
				t.Fatalf("UpdateForkDataset = %v", err)
			}
			if kb := kbRow(t, db, "kb-f"); kb.Name != test.newName {
				t.Fatalf("dataset name = %q, want %q", kb.Name, test.newName)
			}
			if test.folder {
				if got := folderName(t, db, "fork-folder"); got != test.wantFolder {
					t.Fatalf("dataset folder = %q, want %q (same row)", got, test.wantFolder)
				}
			}
			if got := countRows(t, db, &entity.File{}); got != files {
				t.Fatalf("File rows = %d, want %d (no folder created or removed)", got, files)
			}
		})
	}
}

// R5-R7: a rename the folder refuses rolls the whole update back. Another
// entry of .knowledgebase with the new name answers the folder's refusal; a
// lock conflict on the folder (a dataset-file link holds it) answers
// CodeConflict; another failure answers the database failure.
func TestUpdateForkDatasetRenameRollsBackWhenTheFolderRefuses(t *testing.T) {
	for _, test := range []struct {
		name    string
		setup   func(*testing.T, *gorm.DB)
		code    common.ErrorCode
		message string
	}{
		{name: "R5 name taken in .knowledgebase", code: common.CodeDataError, message: "Dataset folder name 'Renamed' already exists",
			setup: func(t *testing.T, db *gorm.DB) {
				insertRenameTestFolder(t, "taken", "kb-root", "tenant-1", "Renamed", "knowledgebase")
			}},
		{name: "R6 lock conflict", code: common.CodeConflict, message: datasetChangedMessage,
			setup: func(t *testing.T, db *gorm.DB) {
				failFileUpdates(t, db, &mysqldriver.MySQLError{Number: 1213, Message: "injected"})
			}},
		{name: "R7 folder update fails", code: common.CodeDataError, message: "Database operation failed",
			setup: func(t *testing.T, db *gorm.DB) { failFileUpdates(t, db, gorm.ErrInvalidDB) }},
	} {
		t.Run(test.name, func(t *testing.T) {
			svc, db := forkUpdateFixture(t, `{}`, 0)
			forkRenameFolders(t, true)
			test.setup(t, db)
			r := routeError(t, forkRename(t, svc, "Renamed"))
			if r.Code != test.code || r.Message != test.message {
				t.Fatalf("refusal = %d %q, want %d %q", r.Code, r.Message, test.code, test.message)
			}
			if kb := kbRow(t, db, "kb-f"); kb.Name != "Fork" {
				t.Fatalf("dataset name = %q, want it rolled back", kb.Name)
			}
			if got := folderName(t, db, "fork-folder"); got != "Fork" {
				t.Fatalf("dataset folder = %q, want it rolled back", got)
			}
		})
	}
}

func failFileUpdates(t *testing.T, db *gorm.DB, err error) {
	t.Helper()
	inject := func(tx *gorm.DB) {
		if tx.Statement.Table == "file" {
			_ = tx.AddError(err)
		}
	}
	if regErr := db.Callback().Update().Before("gorm:update").Register("test:fail-file-update", inject); regErr != nil {
		t.Fatal(regErr)
	}
	t.Cleanup(func() { _ = db.Callback().Update().Remove("test:fail-file-update") })
}

// R8: the folder rename runs in the update's transaction after the
// knowledgebase row lock, upstream rename's order.
func TestUpdateForkDatasetRenamesTheFolderAfterTheDatasetLock(t *testing.T) {
	svc, db := forkUpdateFixture(t, `{}`, 0)
	forkRenameFolders(t, true)
	type event struct {
		what string
		pool gorm.ConnPool
	}
	var events []event
	record := func(kind string) func(*gorm.DB) {
		return func(tx *gorm.DB) {
			if _, locking := tx.Statement.Clauses["FOR"]; kind == "lock" && (!locking || tx.Statement.Table != "knowledgebase") {
				return
			}
			if kind == "update" && tx.Statement.Table != "file" {
				return
			}
			events = append(events, event{what: kind + " " + tx.Statement.Table, pool: tx.Statement.ConnPool})
		}
	}
	if err := db.Callback().Query().Before("gorm:query").Register("test:record-lock", record("lock")); err != nil {
		t.Fatal(err)
	}
	if err := db.Callback().Update().Before("gorm:update").Register("test:record-update", record("update")); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_ = db.Callback().Query().Remove("test:record-lock")
		_ = db.Callback().Update().Remove("test:record-update")
	})
	if err := forkRename(t, svc, "Renamed"); err != nil {
		t.Fatalf("UpdateForkDataset = %v", err)
	}
	var got []string
	for _, e := range events {
		if _, inTx := e.pool.(gorm.TxCommitter); !inTx || e.pool != events[0].pool {
			t.Fatalf("events %v: %q outside the update's transaction", events, e.what)
		}
		got = append(got, e.what)
	}
	lock, update := slices.Index(got, "lock knowledgebase"), slices.Index(got, "update file")
	if lock != 0 || update < 0 || slices.Index(got[update+1:], "update file") >= 0 {
		t.Fatalf("statements = %v, want the knowledgebase lock first and one folder update after it", got)
	}
}

// R9-R11 (RC-126): the updates that run the transaction more than once rename
// the folder once, in the pass that commits. R9, a vision change: the first
// pass and the pass under the tenant lock roll back with the vision pending
// (fork_vision_settings.go:283), the steps run, the third pass commits (two
// rollbacks). R10, an embedding change of a dataset with chunks: the first
// pass rolls back at the guard, the re-run with the verdict commits (one
// rollback). R11, both: the guard's rollback, then R9's three passes with the
// verdict (three rollbacks, the fourth pass commits).
func TestUpdateForkDatasetRenamesTheFolderOnTheRerunPasses(t *testing.T) {
	vision := []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "unlock gen=1"}
	for _, test := range []struct {
		name, fields string
		world        func(*testing.T) (*DatasetService, *gorm.DB, *visionFakes, *fakeCheckWorker)
		journal      []string
		checks       int
	}{
		{name: "R9 vision second pass", fields: `{"name":"Renamed","parser_config":{"vision_use_toolkit":false}}`, journal: vision,
			world: func(t *testing.T) (*DatasetService, *gorm.DB, *visionFakes, *fakeCheckWorker) {
				svc, db, fakes := visionFixture(t, visionStored(t, map[string]any{"vision_use_toolkit": true}), 0, nil)
				return svc, db, fakes, nil
			}},
		{name: "R10 embedding verdict re-run", fields: `{"name":"Renamed","embd_id":"` + checkRef + `"}`, checks: 1,
			world: func(t *testing.T) (*DatasetService, *gorm.DB, *visionFakes, *fakeCheckWorker) {
				svc, db, w, _ := checkWorld(t, 5)
				return svc, db, nil, w
			}},
		{name: "R11 embedding check then vision", checks: 1,
			fields:  `{"name":"Renamed","embd_id":"` + checkRef + `","parser_config":{"vision_quantization":"int8"}}`,
			journal: []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "quantize " + perDatasetVision + " int8 gen=0", "unlock gen=1"},
			world: func(t *testing.T) (*DatasetService, *gorm.DB, *visionFakes, *fakeCheckWorker) {
				svc, db, fakes := visionFixture(t, visionStored(t, nil), 5, visionRecord(nil), perDatasetVision)
				forkModelWorld(t, db, svc)
				w, _ := useCheck(t, svc)
				return svc, db, fakes, w
			}},
	} {
		t.Run(test.name, func(t *testing.T) {
			svc, db, fakes, worker := test.world(t)
			forkRenameFolders(t, true)
			files := countRows(t, db, &entity.File{})
			if err := putEmbedding(t, svc, test.fields); err != nil {
				t.Fatalf("UpdateForkDataset = %v", err)
			}
			// The cell is the re-run path only when the passes ran.
			if fakes != nil && !slices.Equal(fakes.journal, test.journal) {
				t.Fatalf("journal = %v, want the vision path %v", fakes.journal, test.journal)
			}
			if worker != nil && len(worker.frames) != test.checks {
				t.Fatalf("%d embedding checks, want %d", len(worker.frames), test.checks)
			}
			if kb := kbRow(t, db, "kb-f"); kb.Name != "Renamed" {
				t.Fatalf("dataset name = %q, want Renamed", kb.Name)
			}
			if got := folderName(t, db, "fork-folder"); got != "Renamed" {
				t.Fatalf("dataset folder = %q, want Renamed (same row)", got)
			}
			if got := countRows(t, db, &entity.File{}); got != files {
				t.Fatalf("File rows = %d, want %d (no folder created or removed)", got, files)
			}
		})
	}
}

// R12 (review F1): the folder's refusal answers in the first pass, before any
// vision store step. R5's shape (the new name is taken in .knowledgebase) with
// a vision change: the vision fakes' journal stays empty and the name and
// folder stay as they were.
func TestUpdateForkDatasetFolderRefusalAnswersBeforeTheVisionSteps(t *testing.T) {
	svc, db, fakes := visionFixture(t, visionStored(t, map[string]any{"vision_use_toolkit": true}), 0, nil)
	forkRenameFolders(t, true)
	insertRenameTestFolder(t, "taken", "kb-root", "tenant-1", "Renamed", "knowledgebase")
	r := routeError(t, putEmbedding(t, svc, `{"name":"Renamed","parser_config":{"vision_use_toolkit":false}}`))
	if want := "Dataset folder name 'Renamed' already exists"; r.Code != common.CodeDataError || r.Message != want {
		t.Fatalf("refusal = %d %q, want %d %q", r.Code, r.Message, common.CodeDataError, want)
	}
	if len(fakes.journal) != 0 {
		t.Fatalf("vision journal = %v, want empty (the refusal precedes the steps)", fakes.journal)
	}
	if kb := kbRow(t, db, "kb-f"); kb.Name != "Fork" {
		t.Fatalf("dataset name = %q, want it unchanged", kb.Name)
	}
	if got := folderName(t, db, "fork-folder"); got != "Fork" {
		t.Fatalf("dataset folder = %q, want it unchanged", got)
	}
}

// R13 (review F2): a name change whose embedding check is refused saves
// nothing: the dataset and its folder keep the old name.
func TestUpdateForkDatasetRenameRollsBackWhenTheEmbeddingCheckRefuses(t *testing.T) {
	svc, db, w, _ := checkWorld(t, 5)
	w.answer = &route.CheckAnswer{OK: true, Verdict: &route.Verdict{Status: "false", Message: "Embedding failure. boom"}}
	forkRenameFolders(t, true)
	if r := routeError(t, putEmbedding(t, svc, `{"name":"Renamed","embd_id":"`+checkRef+`"}`)); r.Message != fmt.Sprintf(guardText, 5, "Embedding failure. boom") {
		t.Fatalf("refusal %q, want the embedding guard's", r.Message)
	}
	if len(w.frames) != 1 {
		t.Fatalf("%d embedding checks, want 1 (the refusal came from the check)", len(w.frames))
	}
	if kb := kbRow(t, db, "kb-f"); kb.Name != "Fork" {
		t.Fatalf("dataset name = %q, want it rolled back", kb.Name)
	}
	if got := folderName(t, db, "fork-folder"); got != "Fork" {
		t.Fatalf("dataset folder = %q, want it rolled back", got)
	}
}
