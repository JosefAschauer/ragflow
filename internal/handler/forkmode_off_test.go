package handler

import (
	"net/http"
	"net/url"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// Off fork mode the dify retrieval's default classifier (design §2 row 11)
// takes the upstream path for a dataset holding a fork profile (a state the
// startup check forbids then), without a fork-table read.
func TestDifyRetrievalOffForkModeTakesTheUpstreamPath(t *testing.T) {
	// The helper installs its own handle on the same shared-cache database;
	// the guarded handle below replaces it, so every handler read is checked.
	h, _ := setupDifyTest(t, "user1")
	db, err := gorm.Open(sqlite.Open("file:"+url.QueryEscape(t.Name())+"?mode=memory&cache=shared"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb1", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)

	h.forkScope = classifyForkScope
	fork := &difyForkRetrieval{}
	h.SetForkRetrieval(fork)
	status, resp := difyPost(t, h, `{"knowledge_id": "kb1", "query": "q", "retrieval_setting": {"top_k": 5}}`)
	if status != http.StatusOK || len(fork.reqs) != 0 {
		t.Errorf("status %d body %v, fork calls %d; want the upstream path", status, resp, len(fork.reqs))
	}
}
