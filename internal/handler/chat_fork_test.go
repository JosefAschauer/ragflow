package handler

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkanswer"
	"ragflow/internal/forkquery"
	"ragflow/internal/permission"
	"ragflow/internal/service"

	"github.com/gin-gonic/gin"
	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

type stubDelegations struct{ registered int }

func (s *stubDelegations) Register(forkquery.Delegation) (string, error) {
	s.registered++
	return "token", nil
}
func (s *stubDelegations) Extend(string, time.Time)       {}
func (s *stubDelegations) Refused(string) []string        { return nil }
func (s *stubDelegations) Admitted(string) map[string]int { return nil }
func (s *stubDelegations) Release(string)                 {}

type stubAnswerer struct{ frames int }

func (s *stubAnswerer) Stream(context.Context, *forkanswer.AnswerFrame, func(*forkanswer.Event) error,
	func(*forkanswer.Activity) error) (*forkanswer.Terminal, error) {
	s.frames++
	return nil, nil
}

// forkHandlerDB is a lab database with one fork-profile dialog of user-1 over
// kb-fork, as the real DAOs and route.DBStore read it.
func forkHandlerDB(t *testing.T) *gorm.DB {
	t.Helper()
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{TranslateError: true})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.Chat{}, &entity.UserTenant{}, &entity.Knowledgebase{}, &entity.ForkDatasetProfile{},
		&entity.ChatSession{}, &entity.ConversationMessage{}, &entity.ConversationReference{}); err != nil {
		t.Fatal(err)
	}
	valid := "1"
	dialog := &entity.Chat{ID: "dialog-fork", TenantID: "user-1", LLMID: "chat@factory", LLMSetting: entity.JSONMap{},
		PromptConfig: entity.JSONMap{"system": "x"}, KBIDs: entity.JSONSlice{"kb-fork"}, Status: &valid, DoRefer: "1", TopN: 6}
	for _, row := range []interface{}{
		dialog,
		&entity.UserTenant{ID: "ut-1", UserID: "user-1", TenantID: "user-1", Role: "owner", Status: &valid},
		&entity.Knowledgebase{ID: "kb-fork", TenantID: "user-1", Name: "fork", EmbdID: "embd@factory", Permission: "me", CreatedBy: "user-1",
			ParserConfig: entity.JSONMap{}},
		&entity.ForkDatasetProfile{KbID: "kb-fork", Profile: "vision", ParserConfig: entity.JSONMap{"enable_vision_rag": true}},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	return db
}

func postChatCompletions(t *testing.T, h *ChatSessionHandler, body string) *httptest.ResponseRecorder {
	t.Helper()
	gin.SetMode(gin.TestMode)
	recorder := httptest.NewRecorder()
	ctx, _ := gin.CreateTestContext(recorder)
	ctx.Request = httptest.NewRequest(http.MethodPost, "/api/v1/chat/completions", strings.NewReader(body))
	ctx.Request.Header.Set("Content-Type", "application/json")
	ctx.Set("user", &entity.User{ID: "user-1"})
	ctx.Request = ctx.Request.WithContext(permission.WithIdentity(ctx.Request.Context(), "user-1", "user-1"))
	h.ChatCompletions(ctx)
	return recorder
}

// B-P4 through the handler (W2d B1, review r2 N5): the served route passes
// the raw body on, a W0 §6 refusal of a non-stream fork turn is answered
// HTTP 200 code 102 with the lab text through the CodedError branch, and no
// conversation row exists afterwards. A scalar `messages` item never reaches
// the service (the typed bind refuses it, B-P7).
func TestChatCompletionsForkRefusalAnswersCode102(t *testing.T) {
	db := forkHandlerDB(t)
	svc := service.NewChatSessionService()
	answerer := &stubAnswerer{}
	svc.SetForkAnswer(forkanswer.Service{TenantDefaults: ownerDefaults, Answerer: answerer, Delegations: &stubDelegations{}, Timeout: time.Minute})
	h := NewChatSessionHandler(svc, nil)

	recorder := postChatCompletions(t, h, `{"chat_id":"dialog-fork","question":"x","messages":[{"role":"user","content":"hi"}],"stream":false}`)
	var body map[string]interface{}
	if err := json.Unmarshal(recorder.Body.Bytes(), &body); err != nil {
		t.Fatalf("body %q: %v", recorder.Body.String(), err)
	}
	if recorder.Code != http.StatusOK || body["code"] != float64(common.CodeDataError) ||
		!strings.HasPrefix(body["message"].(string), "lab refused question_and_messages: ") {
		t.Fatalf("%d %s", recorder.Code, recorder.Body.String())
	}
	var sessions int64
	db.Model(&entity.ChatSession{}).Count(&sessions)
	if sessions != 0 || answerer.frames != 0 {
		t.Errorf("%d conversation rows, %d frames after the refusal", sessions, answerer.frames)
	}

	// Review r1 #6: the body is read as gin's ShouldBindJSON read it: one
	// Decoder.Decode, so a trailing value after the object is ignored and the
	// body still reaches the fork branch; an empty body is the "EOF" bind error.
	recorder = postChatCompletions(t, h, `{"chat_id":"dialog-fork","question":"x","messages":[{"role":"user","content":"hi"}],"stream":false} 7`)
	body = nil
	if err := json.Unmarshal(recorder.Body.Bytes(), &body); err != nil {
		t.Fatalf("body %q: %v", recorder.Body.String(), err)
	}
	if body["code"] != float64(common.CodeDataError) || !strings.HasPrefix(body["message"].(string), "lab refused question_and_messages: ") {
		t.Errorf("trailing value: %s", recorder.Body.String())
	}
	recorder = postChatCompletions(t, h, ``)
	body = nil
	if err := json.Unmarshal(recorder.Body.Bytes(), &body); err != nil {
		t.Fatalf("body %q: %v", recorder.Body.String(), err)
	}
	if body["code"] != float64(common.CodeBadRequest) || body["message"] != "EOF" {
		t.Errorf("empty body: %s", recorder.Body.String())
	}

	recorder = postChatCompletions(t, h, `{"chat_id":"dialog-fork","messages":[1],"stream":false}`)
	body = nil
	if err := json.Unmarshal(recorder.Body.Bytes(), &body); err != nil {
		t.Fatalf("body %q: %v", recorder.Body.String(), err)
	}
	if body["code"] != float64(common.CodeBadRequest) {
		t.Errorf("scalar messages item: %s", recorder.Body.String())
	}
	db.Model(&entity.ChatSession{}).Count(&sessions)
	if sessions != 0 {
		t.Errorf("%d conversation rows after the bind error", sessions)
	}
}

type scriptedAnswerer struct{ terminal *forkanswer.Terminal }

func (s *scriptedAnswerer) Stream(_ context.Context, frame *forkanswer.AnswerFrame, _ func(*forkanswer.Event) error,
	_ func(*forkanswer.Activity) error) (*forkanswer.Terminal, error) {
	t := *s.terminal
	t.RequestID = frame.RequestID
	t.Seq = 1
	return &t, nil
}

// C-P3, C-P6 through the handler: a non-stream fork final is written as the
// route's bytes (c.Data, application/json) with the worker's data intact; a
// route error is written with the frame's status and body verbatim.
func TestChatCompletionsForkRouteBodies(t *testing.T) {
	forkHandlerDB(t)
	body := `{"chat_id":"dialog-fork","messages":[{"role":"user","content":"hi"}],"stream":false}`
	svc := service.NewChatSessionService()
	svc.SetForkAnswer(forkanswer.Service{TenantDefaults: ownerDefaults, Answerer: &scriptedAnswerer{terminal: &forkanswer.Terminal{Type: "final",
		Data: json.RawMessage(`{"answer":"<think>t</think> ü & 9007199254740993","reference":{"chunks":[]}}`)}},
		Delegations: &stubDelegations{}, Timeout: time.Minute})
	recorder := postChatCompletions(t, NewChatSessionHandler(svc, nil), body)
	want := `{"code": 0, "message": "success", "data": {"answer": "<think>t</think> ü & 9007199254740993", "reference": {"chunks": []}}}`
	if recorder.Code != http.StatusOK || recorder.Body.String() != want || !strings.HasPrefix(recorder.Header().Get("Content-Type"), "application/json") {
		t.Errorf("final: %d %q %q", recorder.Code, recorder.Body.String(), recorder.Header().Get("Content-Type"))
	}

	status := 401
	svc = service.NewChatSessionService()
	svc.SetForkAnswer(forkanswer.Service{TenantDefaults: ownerDefaults, Answerer: &scriptedAnswerer{terminal: &forkanswer.Terminal{Type: "error", Phase: "generate",
		Data: json.RawMessage(`{"code":401,"message":"Unauthorized","data":null}`), HTTPStatus: &status}},
		Delegations: &stubDelegations{}, Timeout: time.Minute})
	recorder = postChatCompletions(t, NewChatSessionHandler(svc, nil), body)
	if recorder.Code != 401 || recorder.Body.String() != `{"code":401,"message":"Unauthorized","data":null}` {
		t.Errorf("route error: %d %q", recorder.Code, recorder.Body.String())
	}
}

// ownerDefaults is the frame's tenant-defaults reader over a tenant whose
// owner row sets no default model.
func ownerDefaults(_ context.Context, tenantID string) (*entity.UserTenant, error) {
	return &entity.UserTenant{TenantID: tenantID, Role: "owner"}, nil
}
