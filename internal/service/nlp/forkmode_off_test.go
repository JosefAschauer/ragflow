package nlp

import (
	"net/url"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// Off fork mode the retrieval backstop the constructor installs (design §2
// row 4) admits a dataset holding a fork profile (a state the startup check
// forbids then) without a fork-table read.
func TestRetrievalGuardOffForkModeReadsNothing(t *testing.T) {
	db, err := gorm.Open(sqlite.Open("file:"+url.QueryEscape(t.Name())+"?mode=memory&cache=shared"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-fork", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
	if err := NewRetrievalService(&retrievalCountEngine{}, nil).guardFork(t.Context(), []string{"kb-fork"}); err != nil {
		t.Fatalf("retrieval guard = %v; want nil", err)
	}
}
