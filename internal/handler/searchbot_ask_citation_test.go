package handler

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/permission"
	"ragflow/internal/service"
)

// /searchbots/ask over datasets with different embedding models: the Ask
// binding refuses before retrieval, and the SSE error frame carries the fork's
// text with one "**ERROR**: " prefix (sseError adds it).
func TestSearchBotAskRefusesMixedEmbeddingModels(t *testing.T) {
	db := askForkDB(t)
	valid := "1"
	if err := db.Create(&entity.Knowledgebase{ID: "kb-other", TenantID: "user-1", Name: "other", EmbdID: "other@y",
		Permission: string(entity.TenantPermissionMe), CreatedBy: "user-1", ParserID: string(entity.ParserTypeNaive),
		ParserConfig: entity.JSONMap{}, Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
	ret := &fakeChunkRetriever{}
	factory := service.NewModelFactory()
	h := NewSearchBotHandler(nil, service.NewTenantService(), factory, ret)
	h.SetAskService(service.NewAskService(ret, service.NewAskEmbeddingResolver(factory), 0, 0))
	buf := &bufferSSEWriter{}
	h.sseWriter = buf
	c, _ := cw()
	c.Request = httptest.NewRequest(http.MethodPost, "/api/v1/searchbots/ask",
		strings.NewReader(`{"question": "q", "kb_ids": ["kb-fork", "kb-other"]}`))
	c.Request.Header.Set("Content-Type", "application/json")
	c.Set("user", &entity.User{ID: "user-1"})
	c.Request = c.Request.WithContext(permission.WithIdentity(c.Request.Context(), "user-1", "user-1"))
	h.Ask(c)
	stream := buf.String()
	if !strings.Contains(stream, `"answer":"**ERROR**: Knowledge bases use different embedding models."`) {
		t.Fatalf("stream %q lacks the refusal frame", stream)
	}
	if strings.Contains(stream, "**ERROR**: **ERROR**") || strings.Contains(stream, "no relevant information") {
		t.Errorf("stream %q doubles the prefix or reached retrieval", stream)
	}
}
