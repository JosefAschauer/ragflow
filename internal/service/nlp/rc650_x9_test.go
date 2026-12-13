package nlp

import (
	"errors"
	"os"
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	"ragflow/internal/service/nav"
)

// RC-650 X9 (rc650_x9_cell_table.md, C1 and C2): NavService.Search and
// SummariesByDocIDs refuse a fork-profile dataset before any embedding or engine
// call, because the nav view reads nothing from the fork store. Process globals
// (fork mode, dao.DB) are swapped and restored: no t.Parallel.

// TestMain turns fork mode off for the package: a process that never decided
// its mode answers "on", and the nav tests that predate C1 and C2 build a
// NavService with no profile database. The X9 pins turn it on per test.
func TestMain(m *testing.M) {
	restore := forkmode.Set(false)
	code := m.Run()
	restore()
	os.Exit(code)
}

// x9ForkDB installs a process database holding a fork profile for "kb-fork" and
// none for "kb-plain", and fork mode on, both restored in the cleanup.
func x9ForkDB(t *testing.T) {
	t.Helper()
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-fork", Profile: "fork", ParserConfig: entity.JSONMap{}}).Error; err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	t.Cleanup(forkmode.Set(true))
}

// x9Nav is a NavService over a recording engine and a recording embedder; the
// engine already holds one nav_doc row for each of the two datasets.
func x9Nav(t *testing.T) (*NavService, *memNavEngine, *recordingNavEmbedder) {
	t.Helper()
	eng := newMemNavEngine()
	emb := &recordingNavEmbedder{}
	ns := NewNavService(emb)
	ns.engine = eng
	for _, kb := range []string{"kb-fork", "kb-plain"} {
		if err := ns.UpsertDoc(t.Context(), navUpsertInput("t1", kb, "d-"+kb, "summary of "+kb)); err != nil {
			t.Fatal(err)
		}
	}
	// The setup upserts embed and search; the pins count only what follows.
	eng.searches = nil
	emb.texts = nil
	return ns, eng, emb
}

// X9P94a: a fork dataset is refused by name; a nil vector makes the embed call
// reachable, so "zero embed calls" shows the guard runs before it.
func TestRC650X9P94a_SearchRefusesAForkDatasetBeforeEmbedAndEngine(t *testing.T) {
	x9ForkDB(t)
	ns, eng, emb := x9Nav(t)
	hits, err := ns.Search(t.Context(), "t1", "kb-fork", "topic", nil, nil, 5)
	if !errors.Is(err, dao.ErrForkNavigation) || len(hits) != 0 {
		t.Fatalf("Search = %v, %v; want dao.ErrForkNavigation and no hits", hits, err)
	}
	if len(eng.searches) != 0 || len(emb.texts) != 0 {
		t.Errorf("a refused search made %d engine searches and embedded %v; want none", len(eng.searches), emb.texts)
	}
}

// X9P94b: control, an upstream dataset (no profile row) takes the existing path.
func TestRC650X9P94b_SearchServesAnUpstreamDataset(t *testing.T) {
	x9ForkDB(t)
	ns, eng, _ := x9Nav(t)
	hits, err := ns.Search(t.Context(), "t1", "kb-plain", "topic", []float32{1, 0, 0}, nil, 5)
	if err != nil {
		t.Fatalf("Search = %v; want nil", err)
	}
	if len(eng.searches) == 0 {
		t.Fatal("the upstream search never reached the engine")
	}
	_ = hits
}

// X9P94c: SummariesByDocIDs answers empty for a fork dataset and never reads.
func TestRC650X9P94c_SummariesRefuseAForkDataset(t *testing.T) {
	x9ForkDB(t)
	ns, eng, _ := x9Nav(t)
	got := ns.SummariesByDocIDs(t.Context(), "t1", "kb-fork", []string{"d-kb-fork"})
	if got == nil || len(got) != 0 {
		t.Fatalf("SummariesByDocIDs = %#v; want an empty, non-nil map", got)
	}
	if len(eng.searches) != 0 {
		t.Errorf("a refused summaries read made %d engine searches; want none", len(eng.searches))
	}
}

// X9P94d: control, an upstream dataset's nav_doc summary is returned.
func TestRC650X9P94d_SummariesServeAnUpstreamDataset(t *testing.T) {
	x9ForkDB(t)
	ns, _, _ := x9Nav(t)
	got := ns.SummariesByDocIDs(t.Context(), "t1", "kb-plain", []string{"d-kb-plain"})
	if got["d-kb-plain"] != "summary of kb-plain" {
		t.Fatalf("SummariesByDocIDs = %#v; want the planted summary", got)
	}
}

var _ nav.NavService = (*NavService)(nil)
