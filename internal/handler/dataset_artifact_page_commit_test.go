package handler

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"

	"ragflow/internal/common"
	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	componentpkg "ragflow/internal/ingestion/component"
	"ragflow/internal/permission"
	dataset "ragflow/internal/service/dataset"
	"ragflow/internal/service/datasetartifact"
	"ragflow/internal/service/file"
	"ragflow/internal/storage"
)

// wikiPageEngine holds one merged wiki page: Search answers it, UpdateChunks
// writes its body.
type wikiPageEngine struct {
	engine.DocEngine
	body string
}

func (e *wikiPageEngine) Search(context.Context, *types.SearchRequest) (*types.SearchResult, error) {
	return &types.SearchResult{Chunks: []map[string]interface{}{{
		"id": "page-row", "slug_kwd": "topic/page-a", "title_kwd": "Page A", "page_type_kwd": "topic",
		"content_with_weight": e.body,
	}}, Total: 1}, nil
}

func (e *wikiPageEngine) UpdateChunks(_ context.Context, _ map[string]interface{}, update map[string]interface{}, _, _ string) error {
	if body, ok := update["content_with_weight"].(string); ok {
		e.body = body
	}
	return nil
}

// Q-D1H: a page edit through UpdateArtifact records one audit commit when the
// body changed, none when it did not, and a commit write failure does not
// fail the edit (the commit is best-effort).
func TestUpdateArtifactRecordsThePageEditCommit(t *testing.T) {
	gin.SetMode(gin.TestMode)
	previousResolver := componentpkg.DefaultEmbedderResolver
	componentpkg.DefaultEmbedderResolver = nil // pages are stored without vectors
	t.Cleanup(func() { componentpkg.DefaultEmbedderResolver = previousResolver })
	previousStorage := storage.GetStorageFactory().GetStorage()
	storage.GetStorageFactory().SetStorage(storage.NewMemoryStorage())
	t.Cleanup(func() { storage.GetStorageFactory().SetStorage(previousStorage) })

	const kbID = "33333333333343338333333333333333"
	for _, tc := range []struct {
		name        string
		commitTable bool
		body        string
		wantCommits int64
	}{
		{name: "changed body records one commit", commitTable: true, body: "edited body", wantCommits: 1},
		{name: "unchanged body records none", commitTable: true, body: "original body", wantCommits: 0},
		{name: "commit write failure keeps the edit", commitTable: false, body: "edited body"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			db := setupArtifactGraphDB(t)
			insertArtifactGraphKB(t, db, kbID, "user-1")
			if tc.commitTable {
				if err := db.AutoMigrate(&entity.FileCommit{}, &entity.FileCommitItem{}); err != nil {
					t.Fatal(err)
				}
			}
			pages := &wikiPageEngine{body: "original body"}
			h := NewDatasetArtifactHandler(datasetartifact.NewWithEngine(pages), dataset.NewDatasetService(), file.NewFileCommitService())

			w := httptest.NewRecorder()
			c, _ := gin.CreateTestContext(w)
			req := httptest.NewRequest(http.MethodPut, "/api/v1/datasets/"+kbID+"/artifacts/topic/page-a",
				strings.NewReader(`{"content_md":"`+tc.body+`"}`))
			req.Header.Set("Content-Type", "application/json")
			c.Request = req.WithContext(permission.WithIdentity(req.Context(), "user-1", "user-1"))
			c.Set("user", &entity.User{ID: "user-1"})
			c.Params = gin.Params{{Key: "dataset_id", Value: kbID}, {Key: "page_type", Value: "topic"}, {Key: "slug", Value: "/page-a"}}
			h.UpdateArtifact(c)

			var resp struct {
				Code int `json:"code"`
			}
			if err := json.Unmarshal(w.Body.Bytes(), &resp); err != nil || resp.Code != int(common.CodeSuccess) || pages.body != tc.body {
				t.Fatalf("edit answer %s (body now %q); want success with body %q", w.Body.String(), pages.body, tc.body)
			}
			if !tc.commitTable {
				return
			}
			var commits int64
			if err := db.Model(&entity.FileCommit{}).Where("folder_id = ?", kbID).Count(&commits).Error; err != nil {
				t.Fatal(err)
			}
			if commits != tc.wantCommits {
				t.Fatalf("page edit commits %d, want %d", commits, tc.wantCommits)
			}
		})
	}
}
