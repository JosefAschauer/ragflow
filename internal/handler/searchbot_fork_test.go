package handler

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/permission"
	"ragflow/internal/service"

	"github.com/gin-gonic/gin"
	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// askForkDB holds tenant user-1 with a default chat model and a saved search
// over the fork-profile dataset kb-fork.
func askForkDB(t *testing.T) *gorm.DB {
	t.Helper()
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{TranslateError: true})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.Tenant{}, &entity.Search{}, &entity.Knowledgebase{}, &entity.UserTenant{},
		&entity.TenantModelProvider{}, &entity.TenantModelInstance{}, &entity.TenantModel{}); err != nil {
		t.Fatal(err)
	}
	valid := "1"
	chatModelID := "tm-chat"
	// The owner's default chat model resolves (upstream's ModelFactory reads
	// it before the retrieval), so the stream reaches the retriever.
	for _, row := range []any{
		&entity.Tenant{ID: "user-1", Status: &valid},
		&entity.UserTenant{ID: "user-1-owner", UserID: "user-1", TenantID: "user-1", Role: "owner", InvitedBy: "user-1", Status: &valid,
			LLMID: "chat@factory", TenantLLMID: &chatModelID},
		&entity.TenantModelProvider{ID: "prov-chat", UserID: "user-1", TenantID: "user-1", ProviderName: "OpenAI"},
		&entity.TenantModelInstance{ID: "inst-chat", ProviderID: "prov-chat", InstanceName: "default", Status: "active", Extra: "{}"},
		&entity.TenantModel{ID: chatModelID, ProviderID: "prov-chat", InstanceID: "inst-chat", ModelName: "gpt-4o",
			ModelType: int(entity.ModelTypeChat), Status: "active", Extra: "{}"},
		&entity.Search{ID: "search-1", TenantID: "user-1", Name: "s", CreatedBy: "user-1", Status: &valid,
			SearchConfig: entity.JSONMap{"kb_ids": []interface{}{"kb-fork"}, "chat_id": "chat@factory"}},
		&entity.Knowledgebase{ID: "kb-fork", TenantID: "user-1", Name: "fork", EmbdID: "embed@x", Permission: string(entity.TenantPermissionMe),
			CreatedBy: "user-1", ParserID: string(entity.ParserTypeNaive), ParserConfig: entity.JSONMap{}, Status: &valid},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatalf("seed %T: %v", row, err)
		}
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	return db
}

const successFrame = `{"code": 0, "message": "", "data": true}`

// /searchbots/ask carries the fork refusal's text and sends no code-0 success
// frame after it (plan q1d3 v4 C2).
func TestSearchBotAskNamesTheForkRefusal(t *testing.T) {
	askForkDB(t)
	ret := &fakeChunkRetriever{err: dao.ErrForkRetrieval}
	h := NewSearchBotHandler(nil, service.NewTenantService(), service.NewModelFactory(), ret)
	h.SetAskService(service.NewAskService(ret, nil, 0, 0))
	buf := &bufferSSEWriter{}
	h.sseWriter = buf
	c, w := cw()
	c.Request = httptest.NewRequest(http.MethodPost, "/api/v1/searchbots/ask", strings.NewReader(`{"question": "q", "kb_ids": ["kb-fork"]}`))
	c.Request.Header.Set("Content-Type", "application/json")
	c.Set("user", &entity.User{ID: "user-1"})
	c.Request = c.Request.WithContext(permission.WithIdentity(c.Request.Context(), "user-1", "user-1"))
	h.Ask(c)
	if !strings.Contains(buf.String(), dao.ErrForkRetrieval.Error()) {
		t.Errorf("stream %q lacks the named refusal", buf.String())
	}
	if strings.Contains(buf.String(), "retrieval failed") {
		t.Errorf("stream %q carries the generic text", buf.String())
	}
	if strings.Contains(w.Body.String(), successFrame) || strings.Contains(buf.String(), successFrame) {
		t.Errorf("a success frame followed the error: %q %q", w.Body.String(), buf.String())
	}
}

// /searches/:id/completion carries the text too and keeps its no-success-frame rule.
func TestSearchCompletionNamesTheForkRefusal(t *testing.T) {
	askForkDB(t)
	ret := &fakeChunkRetriever{err: dao.ErrForkRetrieval}
	h := NewSearchHandler(service.NewSearchService(), nil)
	h.SetCompletionDependencies(service.NewModelFactory(), service.NewAskService(ret, nil, 0, 0))
	buf := &bufferSSEWriter{}
	h.sseWriter = buf
	c, w := cw()
	c.Request = httptest.NewRequest(http.MethodPost, "/api/v1/searches/search-1/completion", strings.NewReader(`{"question": "q"}`))
	c.Request.Header.Set("Content-Type", "application/json")
	c.Params = gin.Params{{Key: "search_id", Value: "search-1"}}
	c.Set("user", &entity.User{ID: "user-1"})
	c.Request = c.Request.WithContext(permission.WithIdentity(c.Request.Context(), "user-1", "user-1"))
	h.Completion(c)
	if w.Code != http.StatusOK || !strings.Contains(buf.String(), dao.ErrForkRetrieval.Error()) {
		t.Errorf("status %d body %q stream %q; want the named refusal", w.Code, w.Body.String(), buf.String())
	}
	if strings.Contains(buf.String(), successFrame) {
		t.Errorf("a success frame followed the error: %q", buf.String())
	}
}

// forkAnswer runs a handler over a retriever that refuses the fork-profile
// dataset and returns the JSON answer.
func forkAnswer(t *testing.T, serve func(c *gin.Context), path, body string) (int, map[string]interface{}) {
	t.Helper()
	c, w := cw()
	c.Request = httptest.NewRequest(http.MethodPost, path, strings.NewReader(body))
	c.Request.Header.Set("Content-Type", "application/json")
	c.Set("user", &entity.User{ID: "user-1"})
	c.Request = c.Request.WithContext(permission.WithIdentity(c.Request.Context(), "user-1", "user-1"))
	serve(c)
	var resp map[string]interface{}
	if err := json.Unmarshal(w.Body.Bytes(), &resp); err != nil {
		t.Fatalf("%s: body %q: %v", path, w.Body.String(), err)
	}
	return w.Code, resp
}

// The routes that answer the retrieval's error directly carry the guard's
// text with their own code (plan q1d3 v4 C4, C12): both mindmaps code 103
// (they are not chat routes), /searchbots/retrieval_test and dataset search
// code 102. No model is reached: the mindmap's model call follows the
// retrieval, and the fake LLM services are empty.
func TestRetrievalRoutesAnswerTheForkRefusal(t *testing.T) {
	refusing := &fakeChunkRetriever{err: dao.ErrForkRetrieval}
	chat := NewChatHandler(nil, nil)
	chat.SetMindMapDependencies(nil, nil, service.NewModelFactory(), refusing)
	bot := NewSearchBotHandler(nil, nil, service.NewModelFactory(), refusing)
	datasets := &DatasetsHandler{searchDatasetsService: &fakeSearchDatasetsService{err: dao.ErrForkRetrieval}}
	for _, tc := range []struct {
		name  string
		serve func(*gin.Context)
		path  string
		body  string
		code  common.ErrorCode
	}{
		{"chat mindmap", chat.MindMap, "/api/v1/chat/mindmap", `{"question":"q","kb_ids":["kb-fork"]}`, common.CodeOperatingError},
		{"searchbot mindmap", bot.MindMap, "/api/v1/searchbots/mindmap", `{"question":"q","kb_ids":["kb-fork"]}`, common.CodeOperatingError},
		{"searchbot retrieval_test", bot.RetrievalTest, "/api/v1/searchbots/retrieval_test", `{"question":"q","kb_ids":["kb-fork"]}`, common.CodeDataError},
		{"dataset search", datasets.SearchDatasets, "/api/v1/datasets/search", `{"question":"q","dataset_ids":["kb-fork"]}`, common.CodeDataError},
	} {
		t.Run(tc.name, func(t *testing.T) {
			status, resp := forkAnswer(t, tc.serve, tc.path, tc.body)
			if status != http.StatusOK || resp["code"] != float64(tc.code) || resp["message"] != dao.ErrForkRetrieval.Error() {
				t.Errorf("answer %d %v, want HTTP 200 code %d with the named refusal", status, resp, tc.code)
			}
		})
	}
}
