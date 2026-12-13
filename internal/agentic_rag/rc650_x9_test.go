package agentic_rag

import (
	"context"
	"errors"
	"os"
	"strings"
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	"ragflow/internal/service/nav"
)

// RC-650 X9 (rc650_x9_cell_table.md, C3 and C6): navigate_structure and
// navigate_tree refuse a fork-profile dataset in their entry, once per call,
// before any structure reader, router or engine call. The pins swap process
// globals (fork mode, dao.DB, the nav service, the structure reader): no
// t.Parallel.

// TestMain turns fork mode off for the package: a process that never decided
// its mode answers "on", and the navigate tests that predate C3 and C6 bind
// datasets with no profile database. The X9 pins turn it on per test.
func TestMain(m *testing.M) {
	restore := forkmode.Set(false)
	code := m.Run()
	restore()
	os.Exit(code)
}

// x9ForkDB installs a process database holding a fork profile for "kb-fork"
// and none for "kb-plain", and fork mode on, both restored in the cleanup.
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

// x9RecordingReader counts every structure read.
type x9RecordingReader struct{ calls int }

func (r *x9RecordingReader) ReadStructure(context.Context, string, string, string) ([]structureRow, error) {
	r.calls++
	return nil, nil
}

// x9Recorders installs a counting structure reader and a nav service that
// counts its searches and routes every query to one document, so a call that
// slips past a late guard reaches both.
func x9Recorders(t *testing.T) (reader *x9RecordingReader, navCalls *int) {
	t.Helper()
	reader = &x9RecordingReader{}
	installFakeStructureReader(t, reader)
	n := 0
	installFakeNavService(t, fakeNavService{search: func(context.Context, string, string, string, []float32, []string, int) ([]nav.NavHit, error) {
		n++
		return []nav.NavHit{{Type: "nav_doc", DocID: "d1"}}, nil
	}})
	return reader, &n
}

// X9P97a: navigate_structure over a fork dataset (alone, and bound beside an
// upstream one) is refused by name, with and without doc_id, through the
// private run and once through the public run.
func TestRC650X9P97a_NavigateStructureRefusesAForkDataset(t *testing.T) {
	x9ForkDB(t)
	reader, navCalls := x9Recorders(t)
	for _, bound := range [][]string{{"kb-fork"}, {"kb-plain", "kb-fork"}, {"kb-fork", "kb-plain"}} {
		tool := NewNavigateStructureTool("tenant-1", bound)
		for _, args := range []string{`{"query":"q"}`, `{"query":"q","doc_id":"d1"}`} {
			out, err := tool.invokableRun(t.Context(), args)
			if !errors.Is(err, dao.ErrForkNavigation) || out != "" {
				t.Errorf("%v %s: invokableRun = %q, %v; want dao.ErrForkNavigation and no output", bound, args, out, err)
			}
		}
		out, err := tool.InvokableRun(t.Context(), `{"query":"q"}`)
		if err != nil || !strings.Contains(out, "<tool_error") || !strings.Contains(out, dao.ErrForkNavigation.Error()) {
			t.Errorf("%v: InvokableRun = %q, %v; want the tool_error notice carrying the refusal and a nil error", bound, out, err)
		}
	}
	if reader.calls != 0 || *navCalls != 0 {
		t.Errorf("a refused call made %d reader calls and %d nav searches; want none", reader.calls, *navCalls)
	}
}

// X9P97c: navigate_tree over a fork dataset (alone, and bound beside an
// upstream one) answers the same refusal as a tool_error notice and never
// routes; without the guard C1's refusal would be read as a descent failure.
func TestRC650X9P97c_NavigateTreeRefusesAForkDataset(t *testing.T) {
	x9ForkDB(t)
	_, navCalls := x9Recorders(t)
	for _, bound := range [][]string{{"kb-fork"}, {"kb-plain", "kb-fork"}, {"kb-fork", "kb-plain"}} {
		out, err := NewNavigateTreeTool(bound).InvokableRun(t.Context(), `{"query":"q"}`)
		if err != nil || !strings.Contains(out, "<tool_error") || !strings.Contains(out, dao.ErrForkNavigation.Error()) {
			t.Errorf("%v: InvokableRun = %q, %v; want the tool_error notice carrying the refusal and a nil error", bound, out, err)
		}
	}
	if *navCalls != 0 {
		t.Errorf("a refused navigate_tree made %d nav searches; want none", *navCalls)
	}
}
