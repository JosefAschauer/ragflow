package route

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"strings"
	"testing"
	"time"

	"ragflow/internal/entity"
	"ragflow/internal/forkquery"
	"ragflow/internal/pyvalue"

	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

// TestFrameKBsCarryEachRowsVisionGeneration pins Q11 (P-RC267 U4): each
// frame dataset row carries its own row's vision generation, for a frame of
// two datasets at different generations, and the row's JSON names it as the
// core reads it (kb.vision_generation).
func TestFrameKBsCarryEachRowsVisionGeneration(t *testing.T) {
	rows := []Knowledgebase{
		{ID: "kb-a", TenantID: "t1", Status: "1", EmbdID: "e", Permission: "me", Name: "a", Language: "English", VisionGeneration: 17},
		{ID: "kb-b", TenantID: "t1", Status: "1", EmbdID: "e", Permission: "me", Name: "b", Language: "English", VisionGeneration: 3},
	}
	kbs, _, err := FrameKBs(rows, map[string]*pyvalue.Dict{"kb-a": pyvalue.NewDict(), "kb-b": pyvalue.NewDict()})
	if err != nil {
		t.Fatal(err)
	}
	for i, want := range []int64{17, 3} {
		raw, err := json.Marshal(kbs[i])
		if err != nil {
			t.Fatal(err)
		}
		var fields map[string]any
		if err := json.Unmarshal(raw, &fields); err != nil {
			t.Fatal(err)
		}
		if got, ok := fields["vision_generation"].(float64); !ok || int64(got) != want {
			t.Fatalf("row %s vision_generation %v; want %d", rows[i].ID, fields["vision_generation"], want)
		}
	}
}

// The P-RC267 U5 cells of the route (u5_design.md §4 P1-P3, P16; P15 is
// probeT1). The expected generations are constants or the test's own row
// writes, never a DBStore read (§8 R2-3).

// setVisionGeneration writes a dataset row's vision generation after seed, as
// a bump does (the golden world seeds every dataset at 0).
func setVisionGeneration(t *testing.T, db *gorm.DB, kbID string, generation int32) {
	t.Helper()
	res := db.Exec("UPDATE knowledgebase SET vision_generation = ? WHERE id = ?", generation, kbID)
	if res.Error != nil || res.RowsAffected != 1 {
		t.Fatalf("set %s to generation %d: %v, %d rows", kbID, generation, res.Error, res.RowsAffected)
	}
}

// statementLog records the SQL of every statement a session traces.
type statementLog struct{ statements *[]string }

func (l statementLog) LogMode(logger.LogLevel) logger.Interface      { return l }
func (l statementLog) Info(context.Context, string, ...interface{})  {}
func (l statementLog) Warn(context.Context, string, ...interface{})  {}
func (l statementLog) Error(context.Context, string, ...interface{}) {}
func (l statementLog) Trace(_ context.Context, _ time.Time, fc func() (string, int64), _ error) {
	sql, _ := fc()
	*l.statements = append(*l.statements, sql)
}

var (
	kbAt17 = strings.Repeat("c0ffee17", 4)
	kbAt3  = strings.Repeat("c0ffee03", 4)
)

// checkStoreVisionGenerations is P1 on db (P1m on MySQL): two datasets seeded
// at 17 and 3 read back at their own generation through both store reads, and
// the dataset rows are one SELECT that names the column.
func checkStoreVisionGenerations(t *testing.T, db *gorm.DB) {
	t.Helper()
	if err := db.AutoMigrate(seededTables...); err != nil {
		t.Fatal(err)
	}
	want := map[string]int32{kbAt17: 17, kbAt3: 3}
	for id, generation := range want {
		if err := db.Create(&entity.Knowledgebase{ID: id, TenantID: "tenant-1", Name: "kb-" + id[:8], Language: strp("English"),
			EmbdID: "e", Permission: "me", CreatedBy: "tenant-1", ParserID: "naive", Status: strp("1"),
			VisionGeneration: generation}).Error; err != nil {
			t.Fatal(err)
		}
	}
	store := DBStore{DB: db}
	ctx := context.Background()
	rows, err := store.KnowledgebasesByIDs(ctx, []string{kbAt17, kbAt3})
	if err != nil || len(rows) != 2 {
		t.Fatalf("KnowledgebasesByIDs: %v, %d rows", err, len(rows))
	}
	for _, row := range rows {
		if row.VisionGeneration != want[row.ID] {
			t.Errorf("KnowledgebasesByIDs row %s at generation %d, want %d", row.ID, row.VisionGeneration, want[row.ID])
		}
	}
	for id, generation := range want {
		row, err := store.KnowledgebaseByID(ctx, id)
		if err != nil || row == nil || row.VisionGeneration != generation {
			t.Errorf("KnowledgebaseByID %s: %+v %v, want generation %d", id, row, err, generation)
		}
	}
	var statements []string
	probe := DBStore{DB: db.Session(&gorm.Session{DryRun: true, Logger: statementLog{&statements}})}
	if _, err := probe.KnowledgebasesByIDs(ctx, []string{kbAt17, kbAt3}); !errors.Is(err, gorm.ErrDryRunModeUnsupported) {
		t.Fatalf("dry run: %v", err)
	}
	if len(statements) != 1 || !strings.Contains(statements[0], "k.vision_generation") {
		t.Fatalf("the dataset read is %d statements %q, want one SELECT naming k.vision_generation", len(statements), statements)
	}
}

// P1: DBStore reads each row's vision generation (SQLite).
func TestDBStoreReadsEachRowsVisionGeneration(t *testing.T) {
	checkStoreVisionGenerations(t, openTestDB(t))
}

// P2: FrameKBs gives each delegated dataset its own row's generation, equal
// to the frame row built from the same row.
func TestFrameKBsDelegateEachRowsVisionGeneration(t *testing.T) {
	rows := []Knowledgebase{
		{ID: "kb-a", TenantID: "t1", Status: "1", EmbdID: "e", Permission: "me", Name: "a", Language: "English", VisionGeneration: 17},
		{ID: "kb-b", TenantID: "t1", Status: "1", EmbdID: "e", Permission: "me", Name: "b", Language: "English", VisionGeneration: 3},
	}
	kbs, datasets, err := FrameKBs(rows, map[string]*pyvalue.Dict{"kb-a": pyvalue.NewDict(), "kb-b": pyvalue.NewDict()})
	if err != nil {
		t.Fatal(err)
	}
	want := []forkquery.Dataset{{ID: "kb-a", TenantID: "t1", VisionGeneration: 17}, {ID: "kb-b", TenantID: "t1", VisionGeneration: 3}}
	if len(datasets) != 2 || datasets[0] != want[0] || datasets[1] != want[1] {
		t.Fatalf("datasets %+v, want %+v", datasets, want)
	}
	for i := range datasets {
		if kbs[i].ID != datasets[i].ID || kbs[i].VisionGeneration != datasets[i].VisionGeneration {
			t.Errorf("frame row %s at %d, delegated %s at %d", kbs[i].ID, kbs[i].VisionGeneration, datasets[i].ID,
				datasets[i].VisionGeneration)
		}
	}
}

// P3: the query route delegates and frames each dataset at its own row's
// generation, in a vision request of two datasets of one tenant. The request
// names KBV3 (at 3) first, so a generation taken from serve's read of
// kbIDs[0] gives KBV 3 and fails the cell.
func TestRetrieveCarriesEachRowsVisionGeneration(t *testing.T) {
	v := newT1(t, "two vision datasets, one vision model, other per-dataset settings, request order reversed")
	kbv, kbv3 := v.g.IDMap["KBV"], v.g.IDMap["KBV3"]
	body, _ := base64.StdEncoding.DecodeString(v.c.Request.Body.B64)
	var request struct {
		DatasetIDs []string `json:"dataset_ids"`
	}
	if err := json.Unmarshal(body, &request); err != nil || len(request.DatasetIDs) != 2 || request.DatasetIDs[0] != kbv3 {
		t.Fatalf("the case's dataset_ids %v, want KBV3 first: %v", request.DatasetIDs, err)
	}
	setVisionGeneration(t, v.db, kbv, 17)
	setVisionGeneration(t, v.db, kbv3, 3)
	var registered []forkquery.Delegation
	v.deleg.register = func(d forkquery.Delegation) { registered = append(registered, d) }
	assertGolden(t, v.g, v.c, v.serve(t))
	if len(registered) != 1 || len(v.worker.frames) != 1 {
		t.Fatalf("registered %d, frames %d", len(registered), len(v.worker.frames))
	}
	d, frame := registered[0], v.worker.frames[0]
	if !d.Vision {
		t.Fatalf("the delegation is not a vision delegation: %+v", d)
	}
	want := map[string]int32{kbv: 17, kbv3: 3}
	if len(d.Datasets) != 2 || len(frame.KBs) != 2 {
		t.Fatalf("datasets %+v, frame rows %d", d.Datasets, len(frame.KBs))
	}
	for i, ds := range d.Datasets {
		if ds.VisionGeneration != want[ds.ID] {
			t.Errorf("delegated %s at %d, want %d", ds.ID, ds.VisionGeneration, want[ds.ID])
		}
		if kb := frame.KBs[i]; kb.ID != ds.ID || kb.VisionGeneration != want[kb.ID] {
			t.Errorf("frame row %s at %d, want %s at %d", kb.ID, kb.VisionGeneration, ds.ID, want[ds.ID])
		}
	}
}

// P16: the route golden's frame check takes each row's generation from the
// test's own row write; the golden case run at 17 passes.
func TestGoldenFrameCarriesTheRowsVisionGeneration(t *testing.T) {
	v := newT1(t, "V1 vision")
	kbv := v.g.IDMap["KBV"]
	setVisionGeneration(t, v.db, kbv, 17)
	assertGolden(t, v.g, v.c, v.serve(t))
	if len(v.worker.frames) != 1 {
		t.Fatalf("worker called %d times", len(v.worker.frames))
	}
	assertFrame(t, v.g, v.c, v.worker.frames[0], map[string]int32{kbv: 17})
}
