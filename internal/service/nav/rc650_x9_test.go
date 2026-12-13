package nav_test

import (
	"context"
	"errors"
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	"ragflow/internal/service/nav"
	"ragflow/internal/service/nlp"
)

// RC-650 X9 (rc650_x9_cell_table.md, X9P93n): the nav router callers reach
// NavService.Search, which refuses a fork-profile dataset (C1); Route returns
// that error to its caller, and nothing embeds the topic first. The pin swaps
// process globals (fork mode, dao.DB, the installed nav service): no t.Parallel.

type x9FailingEmbedder struct{ t *testing.T }

func (e x9FailingEmbedder) Encode(context.Context, string, []string) ([][]float32, error) {
	e.t.Error("a refused navigation embedded the topic")
	return nil, errors.New("embedder reached")
}

func TestRC650X9P93n_RouteReturnsTheForkRefusal(t *testing.T) {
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
	previousNav := nav.GetNavService()
	t.Cleanup(func() { nav.SetNavService(previousNav) })
	nav.SetNavService(nlp.NewNavService(x9FailingEmbedder{t: t}))

	routed, err := nav.NewNavServiceRouter().Route(t.Context(), "tenant-1", "kb-fork", "topic", nil, 5)
	if !errors.Is(err, dao.ErrForkNavigation) || len(routed) != 0 {
		t.Fatalf("Route = %v, %v; want dao.ErrForkNavigation and nothing routed", routed, err)
	}
}
