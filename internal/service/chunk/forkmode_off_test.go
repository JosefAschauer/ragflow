package chunk

import (
	"errors"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/permission"
	"ragflow/internal/service"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// Off fork mode RetrievalTest (design §2 row 8) classifies a dataset holding
// a fork profile (a state the startup check forbids then) as plain without
// a fork-table read: no fork refusal answers.
func TestRetrievalTestOffForkModeReadsNoProfile(t *testing.T) {
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.UserTenant{}, &entity.Knowledgebase{}, &entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	pushChunkTestDB(t, db)
	valid := string(entity.StatusValid)
	if err := db.Create(&entity.UserTenant{ID: "ut-1", UserID: "user-1", TenantID: "user-1", Role: "owner", Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.Knowledgebase{ID: "kb-fork", TenantID: "user-1", Name: "fork", EmbdID: "embed@x",
		Permission: string(entity.TenantPermissionMe), CreatedBy: "user-1", ParserID: string(entity.ParserTypeNaive),
		ParserConfig: entity.JSONMap{}, Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-fork", Profile: "fork", ParserConfig: entity.JSONMap{}}).Error; err != nil {
		t.Fatal(err)
	}
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
	svc := &ChunkService{docEngine: &parseTestDocEngine{}, kbDAO: dao.NewKnowledgebaseDAO()}
	owner := permission.WithIdentity(t.Context(), "user-1", "user-1")
	_, err = svc.RetrievalTest(owner, &service.RetrievalTestRequest{Datasets: []string{"kb-fork"}, Question: "q"})
	if errors.Is(err, dao.ErrForkRetrieval) || errors.Is(err, dao.ErrForkMixedRetrieval) {
		t.Fatalf("RetrievalTest = %v; want the upstream path", err)
	}
}

// Off fork mode the parse route's re-parse preparation (design §2 row 23,
// the method value document.DocumentService.PrepareForkReparse the chunk
// service calls) guards and admits nothing over a fork-profile dataset, and
// the documents start as upstream starts them, with no fork-table read.
func TestParseOffForkModePreparesNoForkReparse(t *testing.T) {
	f := newForkParseFixture(t)
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, dao.DB)
	if code, err := f.parse(t); code != common.CodeSuccess || err != nil {
		t.Fatalf("Parse = %v, %v", code, err)
	}
	if len(f.admitter.calls) != 0 || len(f.purger.docs) != 0 || len(f.held) != 0 {
		t.Fatalf("admissions %v, purges %v, leases %v; want none", f.admitter.calls, f.purger.docs, f.held)
	}
	if len(f.started) != 2 {
		t.Fatalf("started %v; want both documents", f.started)
	}
	for _, s := range f.started {
		if s.opts.Admission != nil {
			t.Errorf("start %s carries an admission token off fork mode", s.doc)
		}
	}
}
