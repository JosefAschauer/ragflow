package dao

import (
	"encoding/json"
	"errors"
	"testing"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/entity"
)

// vgLedgerDB is the task-table fixture plus the tables the ledger reads.
func vgLedgerDB(t *testing.T) *gorm.DB {
	t.Helper()
	db := setupTaskTestDB(t)
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.Document{}, &entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	for _, kb := range []string{"kb-1", "kb-2"} {
		if err := db.Create(&entity.Knowledgebase{ID: kb, TenantID: "t", Name: kb, CreatedBy: "u"}).Error; err != nil {
			t.Fatal(err)
		}
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	return db
}

func vgTask(t *testing.T, db *gorm.DB, id, taskType string) *entity.Task {
	t.Helper()
	row, err := findTask(t.Context(), db, id, taskType)
	if err != nil {
		t.Fatal(err)
	}
	return row
}

func vgMarker(t *testing.T, db *gorm.DB, kb string) *entity.Task {
	return vgTask(t, db, visualGraphDueID(kb), VisualGraphDueTaskType)
}

func vgBuild(t *testing.T, db *gorm.DB, kb string) (*entity.Task, visualGraphVerdict) {
	t.Helper()
	row, verdict, err := readBuild(t.Context(), db, kb)
	if err != nil {
		t.Fatal(err)
	}
	return row, verdict
}

func vgCompleted(t *testing.T, db *gorm.DB, id, kb, status string, updateMs int64) {
	t.Helper()
	row := entity.IngestionTask{ID: id, UserID: "u", DocumentID: id, DatasetID: kb, Status: status,
		BaseModel: entity.BaseModel{UpdateTime: &updateMs, CreateTime: &updateMs}}
	if err := db.Create(&row).Error; err != nil {
		t.Fatal(err)
	}
}

func vgDue(t *testing.T, db *gorm.DB, kb string) bool {
	t.Helper()
	due, err := Due(t.Context(), db, kb)
	if err != nil {
		t.Fatal(err)
	}
	return due
}

// vgArmEnd arms an attempt and, unless ended is "", ends it.
func vgArmEnd(t *testing.T, db *gorm.DB, kb string, snapshot int64, ended string) {
	t.Helper()
	token, _, err := ReadFence(t.Context(), db, kb)
	if err != nil {
		t.Fatal(err)
	}
	if err := ArmBuild(t.Context(), db, kb, token, snapshot, "owner", 0); err != nil {
		t.Fatalf("arm at %d: %v", snapshot, err)
	}
	if ended != "" {
		if _, err := EndBuild(t.Context(), db, kb, "owner", ended, 1); err != nil {
			t.Fatalf("end %s at %d: %v", ended, snapshot, err)
		}
	}
}

func TestVisualGraphDue(t *testing.T) {
	db := vgLedgerDB(t)
	if !vgDue(t, db, "kb-1") {
		t.Fatal("no build row, no marker: want due (R2-1)")
	}
	vgArmEnd(t, db, "kb-1", 1000, VisualGraphEndedSuccess)
	if vgDue(t, db, "kb-1") {
		t.Fatal("published build, nothing since: want not due")
	}
	vgCompleted(t, db, "it-old", "kb-1", common.COMPLETED, 1000)
	vgCompleted(t, db, "it-failed", "kb-1", common.FAILED, 2000)
	vgCompleted(t, db, "it-other", "kb-2", common.COMPLETED, 2000)
	if vgDue(t, db, "kb-1") {
		t.Fatal("completion at the snapshot, a FAILED task after it, another dataset's completion: want not due")
	}
	vgCompleted(t, db, "it-new", "kb-1", common.COMPLETED, 1001)
	if !vgDue(t, db, "kb-1") {
		t.Fatal("P6: a COMPLETED parse after built_through_ms with no marker: want due")
	}
	t.Run("P22", func(t *testing.T) {
		db := vgLedgerDB(t)
		vgArmEnd(t, db, "kb-1", 1000, VisualGraphEndedSuccess)
		if err := MarkVisualGraphDue(t.Context(), db, []string{"kb-1"}); err != nil {
			t.Fatal(err)
		}
		if !vgDue(t, db, "kb-1") {
			t.Fatal("P22: the marker (a removed COMPLETED task's writer) exists: want due")
		}
	})
}

func TestVisualGraphMarkDueWritesOnlyForkProfilesAndKeepsTheToken(t *testing.T) {
	db := vgLedgerDB(t)
	ctx := t.Context()
	if err := MarkVisualGraphDue(ctx, db, []string{"kb-1", "kb-2"}); err != nil {
		t.Fatal(err)
	}
	if vgMarker(t, db, "kb-2") != nil {
		t.Fatal("a dataset with no fork profile got a marker")
	}
	first := vgMarker(t, db, "kb-1")
	if first == nil || first.Digest != nil || first.DocID != "kb-1" {
		t.Fatalf("new marker = %+v; want doc_id kb-1 and no token", first)
	}
	if err := BumpPurgeToken(ctx, db, "kb-1", ""); err != nil {
		t.Fatal(err)
	}
	bumped := vgMarker(t, db, "kb-1")
	if err := MarkVisualGraphDue(ctx, db, []string{"kb-1"}); err != nil {
		t.Fatal(err)
	}
	again := vgMarker(t, db, "kb-1")
	if stringOf(again.ChunkIDs) == stringOf(bumped.ChunkIDs) {
		t.Fatal("a second marker write kept the revision")
	}
	if stringOf(again.Digest) == "" || stringOf(again.Digest) != stringOf(bumped.Digest) {
		t.Fatalf("marker write changed the purge token: %q -> %q", stringOf(bumped.Digest), stringOf(again.Digest))
	}
}

func TestVisualGraphBumpPurgeTokenAndOpenPurges(t *testing.T) {
	db := vgLedgerDB(t)
	ctx := t.Context()
	for doc, kb := range map[string]string{"doc-a": "kb-1", "doc-b": "kb-1", "doc-x": "kb-2"} {
		if err := db.Create(&entity.Document{ID: doc, KbID: kb, ParserConfig: entity.JSONMap{}}).Error; err != nil {
			t.Fatal(err)
		}
	}
	if token, exists, err := ReadFence(ctx, db, "kb-1"); err != nil || token != "" || !exists {
		t.Fatalf("fence before any purge = %q, %v, %v; want \"\", true", token, exists, err)
	}
	if err := BumpPurgeToken(ctx, db, "kb-1", "doc-a"); err != nil {
		t.Fatal(err)
	}
	first := vgMarker(t, db, "kb-1")
	token, _, _ := ReadFence(ctx, db, "kb-1")
	if first == nil || token == "" || token != stringOf(first.Digest) {
		t.Fatalf("fence token %q; marker %+v", token, first)
	}
	if err := BumpPurgeToken(ctx, db, "kb-1", "doc-a"); err != nil {
		t.Fatal(err)
	}
	second := vgMarker(t, db, "kb-1")
	if stringOf(second.Digest) == token || stringOf(second.ChunkIDs) == stringOf(first.ChunkIDs) {
		t.Fatal("a second bump kept the token or the revision")
	}
	var n int64
	db.Model(&entity.Task{}).Where("task_type = ? AND doc_id = ?", VisualGraphPurgingTaskType, "doc-a").Count(&n)
	if n != 1 {
		t.Fatalf("purge-open rows of doc-a = %d; want 1 (upsert on the stable id)", n)
	}
	if err := BumpPurgeToken(ctx, db, "kb-1", ""); err != nil {
		t.Fatal(err)
	}
	if err := BumpPurgeToken(ctx, db, "kb-2", "doc-x"); err != nil {
		t.Fatal(err)
	}
	open, err := OpenPurges(ctx, db, "kb-1")
	if err != nil || len(open) != 1 || open[0] != "doc-a" {
		t.Fatalf("open purges of kb-1 = %v, %v; want [doc-a] (no row for a document-less bump, none of kb-2)", open, err)
	}
	if err := db.Where("id = ?", "kb-2").Delete(&entity.Knowledgebase{}).Error; err != nil {
		t.Fatal(err)
	}
	if _, exists, err := ReadFence(ctx, db, "kb-2"); err != nil || exists {
		t.Fatalf("fence of a deleted dataset: exists %v, %v", exists, err)
	}
}

// TestVisualGraphArmCounting pins P21 at the DAO: arm-time counting.
func TestVisualGraphArmCounting(t *testing.T) {
	retries := func(t *testing.T, db *gorm.DB) int64 {
		row, _ := vgBuild(t, db, "kb-1")
		return row.RetryCount
	}
	t.Run("three shutdowns are not exhausted", func(t *testing.T) {
		db := vgLedgerDB(t)
		for i := int64(1); i <= 4; i++ {
			vgArmEnd(t, db, "kb-1", i, VisualGraphEndedShutdown)
		}
		vgArmEnd(t, db, "kb-1", 5, "")
		if got := retries(t, db); got != 0 {
			t.Fatalf("retry_count after 4 shutdowns = %d; want 0", got)
		}
	})
	t.Run("a crash counts once", func(t *testing.T) {
		db := vgLedgerDB(t)
		vgArmEnd(t, db, "kb-1", 1, "")
		vgArmEnd(t, db, "kb-1", 2, VisualGraphEndedShutdown)
		vgArmEnd(t, db, "kb-1", 3, VisualGraphEndedShutdown)
		if got := retries(t, db); got != 1 {
			t.Fatalf("retry_count after a crash = %d; want 1", got)
		}
	})
	t.Run("a failure counts once", func(t *testing.T) {
		db := vgLedgerDB(t)
		vgArmEnd(t, db, "kb-1", 1, VisualGraphEndedFailed)
		if got := retries(t, db); got != 0 {
			t.Fatalf("retry_count after the failed end = %d; want 0 (counted at arm only)", got)
		}
		vgArmEnd(t, db, "kb-1", 2, VisualGraphEndedShutdown)
		vgArmEnd(t, db, "kb-1", 3, "")
		if got := retries(t, db); got != 1 {
			t.Fatalf("retry_count after a failure = %d; want 1", got)
		}
	})
	for _, ended := range []string{VisualGraphEndedContended, VisualGraphEndedSuperseded, VisualGraphEndedSuccess} {
		t.Run(ended+" does not count", func(t *testing.T) {
			db := vgLedgerDB(t)
			vgArmEnd(t, db, "kb-1", 1, "")
			vgArmEnd(t, db, "kb-1", 2, ended) // counts the crash: 1
			vgArmEnd(t, db, "kb-1", 3, "")
			want := int64(1)
			if ended == VisualGraphEndedSuccess {
				want = 0 // a success resets
			}
			if got := retries(t, db); got != want {
				t.Fatalf("retry_count after %s = %d; want %d", ended, got, want)
			}
		})
	}
	t.Run("the third crash exhausts the next arm, which does not count again", func(t *testing.T) {
		db := vgLedgerDB(t)
		for i := int64(1); i <= 3; i++ {
			vgArmEnd(t, db, "kb-1", i, "")
		}
		if got := retries(t, db); got != 2 {
			t.Fatalf("retry_count after two counted crashes = %d; want 2", got)
		}
		err := ArmBuild(t.Context(), db, "kb-1", "", 4, "owner", 0)
		if !errors.Is(err, ErrBuildExhausted) {
			t.Fatalf("arm after the third crash = %v; want ErrBuildExhausted", err)
		}
		row, verdict := vgBuild(t, db, "kb-1")
		if row.RetryCount != 3 || verdict.Ended != VisualGraphEndedExhausted || verdict.SnapshotMs != 3 {
			t.Fatalf("exhausted row = retry %d, %+v; want 3, exhausted, the last attempt's snapshot", row.RetryCount, verdict)
		}
		updates := 0
		if err := db.Callback().Update().Before("gorm:update").Register("vgtest:count", func(*gorm.DB) { updates++ }); err != nil {
			t.Fatal(err)
		}
		if err := ArmBuild(t.Context(), db, "kb-1", "", 5, "owner", 0); !errors.Is(err, ErrBuildExhausted) {
			t.Fatalf("second arm of an exhausted row = %v; want ErrBuildExhausted", err)
		}
		if updates != 0 {
			t.Fatalf("an exhausted arm wrote the row (%d updates); want no write", updates)
		}
		if got := retries(t, db); got != 3 {
			t.Fatalf("an exhausted arm counted: retry_count %d", got)
		}
	})
	t.Run("a deleted marker is not new evidence", func(t *testing.T) {
		db := vgLedgerDB(t)
		if err := MarkVisualGraphDue(t.Context(), db, []string{"kb-1"}); err != nil {
			t.Fatal(err)
		}
		vgArmEnd(t, db, "kb-1", 1, "")
		if err := db.Where("id = ?", visualGraphDueID("kb-1")).Delete(&entity.Task{}).Error; err != nil {
			t.Fatal(err)
		}
		vgArmEnd(t, db, "kb-1", 2, "")
		if got := retries(t, db); got != 1 {
			t.Fatalf("retry_count after a crash and a marker delete = %d; want 1", got)
		}
	})
	for _, evidence := range []string{"marker", "completion"} {
		t.Run("new evidence resets: "+evidence, func(t *testing.T) {
			db := vgLedgerDB(t)
			for i := int64(1); i <= 4; i++ {
				token, _, _ := ReadFence(t.Context(), db, "kb-1")
				_ = ArmBuild(t.Context(), db, "kb-1", token, i, "owner", 0)
			}
			if _, verdict := vgBuild(t, db, "kb-1"); verdict.Ended != VisualGraphEndedExhausted {
				t.Fatalf("setup: not exhausted: %+v", verdict)
			}
			if evidence == "marker" {
				if err := MarkVisualGraphDue(t.Context(), db, []string{"kb-1"}); err != nil {
					t.Fatal(err)
				}
			} else {
				vgCompleted(t, db, "it-new", "kb-1", common.COMPLETED, 4)
			}
			vgArmEnd(t, db, "kb-1", 10, "")
			if got := retries(t, db); got != 0 {
				t.Fatalf("retry_count after new evidence = %d; want 0", got)
			}
		})
	}
}

// casRace registers an update hook that rewrites the build row's verdict just
// before the next statement updates it: the compare-and-set must lose.
func casRace(t *testing.T, db *gorm.DB) {
	t.Helper()
	fired := false
	if err := db.Callback().Update().Before("gorm:update").Register("vgtest:race", func(tx *gorm.DB) {
		if fired {
			return
		}
		fired = true
		if err := tx.Session(&gorm.Session{NewDB: true}).Exec("UPDATE task SET chunk_ids = ? WHERE id = ?",
			`{"owner":"other"}`, VisualGraphBuildID("kb-1")).Error; err != nil {
			t.Error(err)
		}
	}); err != nil {
		t.Fatal(err)
	}
}

func TestVisualGraphCompareAndSet(t *testing.T) {
	t.Run("arm", func(t *testing.T) {
		db := vgLedgerDB(t)
		vgArmEnd(t, db, "kb-1", 1, VisualGraphEndedShutdown)
		casRace(t, db)
		if err := ArmBuild(t.Context(), db, "kb-1", "", 2, "owner", 0); !errors.Is(err, ErrBuildRowChanged) {
			t.Fatalf("arm over a concurrent rewrite = %v; want ErrBuildRowChanged", err)
		}
	})
	t.Run("end", func(t *testing.T) {
		db := vgLedgerDB(t)
		vgArmEnd(t, db, "kb-1", 1, "")
		casRace(t, db)
		if _, err := EndBuild(t.Context(), db, "kb-1", "owner", VisualGraphEndedFailed, -1); !errors.Is(err, ErrBuildRowChanged) {
			t.Fatalf("end over a concurrent rewrite = %v; want ErrBuildRowChanged", err)
		}
	})
	t.Run("create", func(t *testing.T) {
		db := vgLedgerDB(t)
		if err := db.Callback().Create().Before("gorm:create").Register("vgtest:race", func(tx *gorm.DB) {
			if task, ok := tx.Statement.Dest.(*entity.Task); ok && task.TaskType == VisualGraphTaskType {
				_ = tx.Session(&gorm.Session{NewDB: true}).Exec("INSERT INTO task (id, doc_id, task_type, chunk_ids) VALUES (?, ?, ?, ?)",
					task.ID, "kb-1", VisualGraphTaskType, `{"owner":"other"}`).Error
			}
		}); err != nil {
			t.Fatal(err)
		}
		if err := ArmBuild(t.Context(), db, "kb-1", "", 1, "owner", 0); !errors.Is(err, ErrBuildRowChanged) {
			t.Fatalf("first arm over a concurrent first arm = %v; want ErrBuildRowChanged", err)
		}
	})
}

func TestVisualGraphEndBuild(t *testing.T) {
	ctx := t.Context()
	t.Run("published success deletes the marker iff its revision is the armed one", func(t *testing.T) {
		db := vgLedgerDB(t)
		if err := MarkVisualGraphDue(ctx, db, []string{"kb-1"}); err != nil {
			t.Fatal(err)
		}
		vgArmEnd(t, db, "kb-1", 1, "")
		vgCompleted(t, db, "it-1", "kb-1", common.COMPLETED, 2)
		if err := ArmBuild(ctx, db, "kb-1", "", 3, "owner", 0); err != nil { // re-arm: completion is new evidence
			t.Fatal(err)
		}
		ended, err := EndBuild(ctx, db, "kb-1", "owner", VisualGraphEndedSuccess, 1)
		if err != nil || ended != VisualGraphEndedSuccess {
			t.Fatalf("end = %q, %v; want success", ended, err)
		}
		row, verdict := vgBuild(t, db, "kb-1")
		if verdict.BuiltThroughMs != 3 || row.RetryCount != 0 || row.Progress != 1 {
			t.Fatalf("published row = retry %d progress %v %+v", row.RetryCount, row.Progress, verdict)
		}
		if vgMarker(t, db, "kb-1") != nil || vgDue(t, db, "kb-1") {
			t.Fatal("the armed marker revision survived a published success")
		}
	})
	t.Run("P8: a marker written during the build stays", func(t *testing.T) {
		db := vgLedgerDB(t)
		for _, armedWithMarker := range []bool{true, false} {
			_ = db.Where("task_type IN ?", []string{VisualGraphDueTaskType, VisualGraphTaskType}).Delete(&entity.Task{}).Error
			if armedWithMarker {
				if err := MarkVisualGraphDue(ctx, db, []string{"kb-1"}); err != nil {
					t.Fatal(err)
				}
			}
			vgArmEnd(t, db, "kb-1", 1, "")
			if err := MarkVisualGraphDue(ctx, db, []string{"kb-1"}); err != nil {
				t.Fatal(err)
			}
			if ended, err := EndBuild(ctx, db, "kb-1", "owner", VisualGraphEndedSuccess, 1); err != nil || ended != VisualGraphEndedSuccess {
				t.Fatalf("end = %q, %v", ended, err)
			}
			if vgMarker(t, db, "kb-1") == nil || !vgDue(t, db, "kb-1") {
				t.Fatalf("armed with a marker %v: the marker written during the build was deleted", armedWithMarker)
			}
		}
	})
	t.Run("P25a: the token moved, success is written superseded", func(t *testing.T) {
		db := vgLedgerDB(t)
		vgArmEnd(t, db, "kb-1", 1, VisualGraphEndedSuccess)
		vgArmEnd(t, db, "kb-1", 5, "")
		if err := BumpPurgeToken(ctx, db, "kb-1", "doc-a"); err != nil {
			t.Fatal(err)
		}
		ended, err := EndBuild(ctx, db, "kb-1", "owner", VisualGraphEndedSuccess, 1)
		if err != nil || ended != VisualGraphEndedSuperseded {
			t.Fatalf("end = %q, %v; want superseded", ended, err)
		}
		row, verdict := vgBuild(t, db, "kb-1")
		if verdict.BuiltThroughMs != 1 || verdict.Ended != VisualGraphEndedSuperseded || row.Progress != -1 {
			t.Fatalf("superseded row = progress %v %+v; want built_through_ms 1 unchanged", row.Progress, verdict)
		}
		if !vgDue(t, db, "kb-1") {
			t.Fatal("superseded: want still due")
		}
	})
	t.Run("the dataset is gone, success is written superseded", func(t *testing.T) {
		db := vgLedgerDB(t)
		vgArmEnd(t, db, "kb-1", 1, "")
		if err := db.Where("id = ?", "kb-1").Delete(&entity.Knowledgebase{}).Error; err != nil {
			t.Fatal(err)
		}
		if ended, err := EndBuild(ctx, db, "kb-1", "owner", VisualGraphEndedSuccess, 1); err != nil || ended != VisualGraphEndedSuperseded {
			t.Fatalf("end = %q, %v; want superseded", ended, err)
		}
		if _, verdict := vgBuild(t, db, "kb-1"); verdict.BuiltThroughMs != 0 {
			t.Fatalf("built_through_ms moved: %+v", verdict)
		}
	})
	t.Run("another owner, an ended attempt, no row", func(t *testing.T) {
		db := vgLedgerDB(t)
		if _, err := EndBuild(ctx, db, "kb-1", "owner", VisualGraphEndedFailed, -1); !errors.Is(err, ErrBuildRowChanged) {
			t.Fatalf("no row: %v", err)
		}
		vgArmEnd(t, db, "kb-1", 1, "")
		if _, err := EndBuild(ctx, db, "kb-1", "intruder", VisualGraphEndedFailed, -1); !errors.Is(err, ErrBuildRowChanged) {
			t.Fatalf("other owner: %v", err)
		}
		if _, err := EndBuild(ctx, db, "kb-1", "owner", VisualGraphEndedShutdown, 0.5); err != nil {
			t.Fatal(err)
		}
		if _, err := EndBuild(ctx, db, "kb-1", "owner", VisualGraphEndedFailed, -1); !errors.Is(err, ErrBuildRowChanged) {
			t.Fatalf("second end: %v", err)
		}
		vgArmEnd(t, db, "kb-1", 2, "")
		if _, err := EndBuild(ctx, db, "kb-1", "owner", VisualGraphEndedExhausted, -1); err == nil || errors.Is(err, ErrBuildRowChanged) {
			t.Fatalf("exhausted as an attempt end = %v; want a refusal of the end value", err)
		}
		if _, verdict := vgBuild(t, db, "kb-1"); verdict.Ended != "" {
			t.Fatalf("a refused end wrote the row: %+v", verdict)
		}
	})
}

func TestVisualGraphDeleteDatasetRows(t *testing.T) {
	db := vgLedgerDB(t)
	ctx := t.Context()
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-2", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	for _, kb := range []string{"kb-1", "kb-2"} {
		if err := BumpPurgeToken(ctx, db, kb, "doc-"+kb); err != nil {
			t.Fatal(err)
		}
		vgArmEnd(t, db, kb, 1, "")
	}
	if err := DeleteDatasetRows(ctx, db, []string{"kb-1"}); err != nil {
		t.Fatal(err)
	}
	if row, _ := vgBuild(t, db, "kb-1"); row != nil || vgMarker(t, db, "kb-1") != nil {
		t.Fatal("a dataset row of kb-1 survived")
	}
	if row, _ := vgBuild(t, db, "kb-2"); row == nil || vgMarker(t, db, "kb-2") == nil {
		t.Fatal("kb-2's rows were deleted")
	}
	if vgTask(t, db, visualGraphPurgingID("doc-kb-1"), VisualGraphPurgingTaskType) == nil {
		t.Fatal("the purge-open row is the document deleters' to remove, not the dataset rows'")
	}
}

// TestVisualGraphDeleteMarker pins DeleteVisualGraphMarker: the dataset's
// marker goes; its build row, its purge-open rows and another dataset's
// marker stay.
func TestVisualGraphDeleteMarker(t *testing.T) {
	db := vgLedgerDB(t)
	ctx := t.Context()
	for _, kb := range []string{"kb-1", "kb-2"} {
		if err := BumpPurgeToken(ctx, db, kb, "doc-"+kb); err != nil {
			t.Fatal(err)
		}
		vgArmEnd(t, db, kb, 1, "")
	}
	if err := DeleteVisualGraphMarker(ctx, db, "kb-1"); err != nil {
		t.Fatal(err)
	}
	if vgMarker(t, db, "kb-1") != nil || vgMarker(t, db, "kb-2") == nil {
		t.Fatal("want kb-1's marker gone and kb-2's kept")
	}
	if row, _ := vgBuild(t, db, "kb-1"); row == nil || vgTask(t, db, visualGraphPurgingID("doc-kb-1"), VisualGraphPurgingTaskType) == nil {
		t.Fatal("the build row and the purge-open row are not the marker")
	}
}

// TestVisualGraphLedgerIDs pins the row ids (VG design §1, R2-3).
func TestVisualGraphLedgerIDs(t *testing.T) {
	for _, c := range []struct{ got, key string }{
		{visualGraphDueID("kb"), "kb:visual-graph-due"},
		{VisualGraphBuildID("kb"), "kb:visual-graph"},
		{visualGraphPurgingID("doc"), "doc:visual-graph-purging"},
	} {
		if len(c.got) != 16 || c.got != vgID(c.key) {
			t.Fatalf("id %q for %q", c.got, c.key)
		}
	}
	data, _ := json.Marshal(visualGraphVerdict{})
	var keys map[string]any
	_ = json.Unmarshal(data, &keys)
	for _, k := range []string{"due_revision", "purge_token", "snapshot_ms", "owner", "built_through_ms", "ended"} {
		if _, ok := keys[k]; !ok {
			t.Fatalf("verdict lacks %q: %s", k, data)
		}
	}
}

// TestVisualGraphArmStampsTheVisionGeneration pins P9 (P-RC267 U3, G5): the
// create and every re-arm write ArmBuild's vision generation on the build row;
// EndBuild and the exhausted write leave it.
func TestVisualGraphArmStampsTheVisionGeneration(t *testing.T) {
	ctx := t.Context()
	db := vgLedgerDB(t)
	stamp := func() int32 {
		row, _ := vgBuild(t, db, "kb-1")
		return row.VisionGeneration
	}
	if err := ArmBuild(ctx, db, "kb-1", "", 1, "owner", 3); err != nil {
		t.Fatal(err)
	}
	if got := stamp(); got != 3 {
		t.Fatalf("created row stamp %d; want 3", got)
	}
	if _, err := EndBuild(ctx, db, "kb-1", "owner", VisualGraphEndedShutdown, 1); err != nil {
		t.Fatal(err)
	}
	if got := stamp(); got != 3 {
		t.Fatalf("stamp after EndBuild %d; want 3 (left)", got)
	}
	// Re-arms at 5 (after the shutdown, then two crashes), then the arm that
	// exhausts the row at 9.
	for i := int64(2); i <= 4; i++ {
		if err := ArmBuild(ctx, db, "kb-1", "", i, "owner", 5); err != nil {
			t.Fatal(err)
		}
		if got := stamp(); got != 5 {
			t.Fatalf("re-armed row stamp %d; want 5", got)
		}
	}
	if err := ArmBuild(ctx, db, "kb-1", "", 5, "owner", 9); !errors.Is(err, ErrBuildExhausted) {
		t.Fatalf("arm = %v; want ErrBuildExhausted", err)
	}
	if got := stamp(); got != 5 {
		t.Fatalf("stamp after the exhausted write %d; want 5 (left)", got)
	}
}

// TestVisualGraphFailedEndLeavesTheVisionGeneration pins F4's build half: a
// failed EndBuild leaves the build row's vision_generation.
func TestVisualGraphFailedEndLeavesTheVisionGeneration(t *testing.T) {
	ctx := t.Context()
	db := vgLedgerDB(t)
	if err := ArmBuild(ctx, db, "kb-1", "", 1, "owner", 3); err != nil {
		t.Fatal(err)
	}
	if ended, err := EndBuild(ctx, db, "kb-1", "owner", VisualGraphEndedFailed, -1); err != nil || ended != VisualGraphEndedFailed {
		t.Fatalf("end %q, %v; want failed", ended, err)
	}
	if row, _ := vgBuild(t, db, "kb-1"); row.VisionGeneration != 3 || row.Progress != -1 {
		t.Fatalf("failed build row stamp %d, progress %v; want 3 (left) and -1", row.VisionGeneration, row.Progress)
	}
}
