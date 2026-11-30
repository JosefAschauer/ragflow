package handler

import (
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/permission"
	"ragflow/internal/service"
)

// /searchbots/ask over a dataset the caller cannot use answers what it answered
// before the Ask binding existed: retrieval's use check refused it, and Ask said
// "retrieval failed". The binding must not read the dataset first. This one
// has no embedding model, so a read before the check would answer "Embedding
// model not found for async_ask" and show that the dataset exists.
func TestSearchBotAskRefusesADatasetTheCallerCannotUse(t *testing.T) {
	db := askForkDB(t)
	valid := "1"
	// Another user's own tenant and its private dataset: user-1 is no member.
	for _, row := range []any{
		&entity.Tenant{ID: "user-2", Status: &valid},
		&entity.UserTenant{ID: "user-2-owner", UserID: "user-2", TenantID: "user-2", Role: "owner", InvitedBy: "user-2", Status: &valid},
		&entity.Knowledgebase{ID: "kb-foreign", TenantID: "user-2", Name: "foreign", EmbdID: "",
			Permission: string(entity.TenantPermissionMe), CreatedBy: "user-2", ParserID: string(entity.ParserTypeNaive),
			ParserConfig: entity.JSONMap{}, Status: &valid},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatalf("seed %T: %v", row, err)
		}
	}
	// Before the binding existed, RetrievalTest's use check refused the
	// dataset (chunk/chunk.go:192).
	ret := &fakeChunkRetriever{err: errors.New("permission denied")}
	factory := service.NewModelFactory()
	h := NewSearchBotHandler(nil, service.NewTenantService(), factory, ret)
	h.SetAskService(service.NewAskService(ret, service.NewAskEmbeddingResolver(factory), 0, 0))
	buf := &bufferSSEWriter{}
	h.sseWriter = buf
	c, _ := cw()
	c.Request = httptest.NewRequest(http.MethodPost, "/api/v1/searchbots/ask",
		strings.NewReader(`{"question": "q", "kb_ids": ["kb-foreign"]}`))
	c.Request.Header.Set("Content-Type", "application/json")
	c.Set("user", &entity.User{ID: "user-1"})
	c.Request = c.Request.WithContext(permission.WithIdentity(c.Request.Context(), "user-1", "user-1"))
	h.Ask(c)
	want := `data: {"code":500,"message":"retrieval failed","data":{"answer":"**ERROR**: retrieval failed","reference":[],"final":false}}` + "\n\n"
	if got := buf.String(); got != want {
		t.Fatalf("stream = %q, want the pre-binding refusal %q", got, want)
	}
}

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
