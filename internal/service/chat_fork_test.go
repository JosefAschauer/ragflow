package service

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"

	"github.com/gin-gonic/gin"
	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

func refusingChatGuard(calls *int) dao.ForkGuard {
	return func(_ context.Context, _ *gorm.DB, kbIDs []string) error {
		*calls++
		return dao.ErrForkChat
	}
}

func forkDialog() *entity.Chat {
	valid := "1"
	return &entity.Chat{ID: "dialog-fork", TenantID: "tenant-1", LLMID: "chat@factory", LLMSetting: entity.JSONMap{},
		PromptConfig: entity.JSONMap{"system": "x", "parameters": []interface{}{}}, KBIDs: entity.JSONSlice{"kb-fork"},
		Status: &valid, DoRefer: "1", TopN: 6, RerankCandidatesCount: 64}
}

// AsyncChat refuses a chat over fork-profile datasets by name before the
// goroutine, so no model is called (plan q1d3 v4 C3); a no-KB chat never
// reaches the guard.
func TestAsyncChatRefusesForkProfileChats(t *testing.T) {
	calls := 0
	s := &ChatPipelineService{forkGuard: refusingChatGuard(&calls)}
	messages := []map[string]interface{}{{"role": "user", "content": "hi"}}
	_, err := s.AsyncChat(t.Context(), "user-1", forkDialog(), messages, true, nil)
	if !errors.Is(err, dao.ErrForkChat) || calls != 1 {
		t.Fatalf("error %v (guard calls %d), want ErrForkChat", err, calls)
	}
	var coded *common.CodedError
	if !errors.As(err, &coded) || coded.Code != common.CodeDataError {
		t.Fatalf("refusal is not a code-102 CodedError: %#v", err)
	}
	// A pipeline without a guard refuses to serve a KB chat: never a silent skip.
	if _, err := (&ChatPipelineService{}).AsyncChat(t.Context(), "user-1", forkDialog(), messages, false, nil); err == nil || errors.Is(err, dao.ErrForkChat) {
		t.Fatalf("a pipeline without a guard: %v", err)
	}
}

// The smart-reasoning agent searches the datasets through its own corpus
// tools, so the chat guard refuses before it: on the agentic reasoning level
// and on an explicit agent_mode (v4 C5). A pipeline without a model factory
// or an agent fails differently, so ErrForkChat proves the guard answered first.
func TestAgenticChatIsRefusedBeforeTheAgent(t *testing.T) {
	for name, kwargs := range map[string]map[string]interface{}{
		"reasoning level": {"reasoning": reasoningLevelAgentic},
		"agent_mode":      {"agent_mode": "smart"},
	} {
		t.Run(name, func(t *testing.T) {
			calls := 0
			s := &ChatPipelineService{forkGuard: refusingChatGuard(&calls)}
			_, err := s.AsyncChat(t.Context(), "user-1", forkDialog(), []map[string]interface{}{{"role": "user", "content": "why"}}, true, kwargs)
			if !errors.Is(err, dao.ErrForkChat) || calls != 1 {
				t.Fatalf("error %v after %d guard calls, want ErrForkChat from one", err, calls)
			}
		})
	}
}

func forkSessionService(pipeline chatPipelineRunner) *ChatSessionService {
	store := newFakeSessionStore()
	store.dialogExists["user-1|dialog-fork"] = true
	store.dialogs["dialog-fork"] = forkDialog()
	store.sessions["session-1"] = &entity.ChatSession{ID: "session-1", DialogID: "dialog-fork", UserID: strPtr("user-1"),
		Message: json.RawMessage(`[{"role":"assistant","content":"Welcome!"}]`), Reference: json.RawMessage(`[]`)}
	return &ChatSessionService{chatSessionDAO: store, permissionChecker: store, pipeline: pipeline}
}

var forkQuestion = []map[string]interface{}{{"id": "msg-1", "role": "user", "content": "hi"}}

// /chat/completions, streaming: the refusal is one named frame with the
// error's code and text as the answer, never **ERROR**, then the stream ends.
func TestChatCompletionsStreamRefusesForkChatByName(t *testing.T) {
	svc := forkSessionService(&fakePipeline{err: dao.ErrForkChat})
	streamChan := make(chan string, 8)
	_, err := svc.ChatCompletions(t.Context(), "user-1", "dialog-fork", "session-1", forkQuestion, "", nil, "", nil, nil, false, true, streamChan)
	if !errors.Is(err, dao.ErrForkChat) {
		t.Fatalf("error %v", err)
	}
	if len(streamChan) != 1 {
		t.Fatalf("%d frames, want exactly one", len(streamChan))
	}
	frame := <-streamChan
	want := `data:{"code": 102, "message": "` + dao.ErrForkChat.Message + `", "data": {"answer": "` + dao.ErrForkChat.Message + `", "reference": []}}` + "\n\n"
	if frame != want {
		t.Errorf("frame\n got %q\nwant %q", frame, want)
	}
	// Any other error keeps upstream's frame.
	svc = forkSessionService(&fakePipeline{err: errors.New("boom")})
	streamChan = make(chan string, 8)
	_, _ = svc.ChatCompletions(t.Context(), "user-1", "dialog-fork", "session-1", forkQuestion, "", nil, "", nil, nil, false, true, streamChan)
	if frame := <-streamChan; !strings.Contains(frame, `"code": 500`) || !strings.Contains(frame, "**ERROR**: boom") {
		t.Errorf("other error frame %q", frame)
	}
}

// /chat/completions, non-streaming: the handler's CodedError branch answers
// HTTP 200 code 102 with the text (asserted here as the error it maps).
func TestChatCompletionsNonStreamRefusesForkChatByName(t *testing.T) {
	svc := forkSessionService(&fakePipeline{err: dao.ErrForkChat})
	_, err := svc.ChatCompletions(t.Context(), "user-1", "dialog-fork", "session-1", forkQuestion, "", nil, "", nil, nil, false, false, nil)
	var coded *common.CodedError
	if !errors.As(err, &coded) || coded.Code != common.CodeDataError || coded.Message != dao.ErrForkChat.Message {
		t.Fatalf("error %#v, want the code-102 refusal", err)
	}
}

func forkChatDB(t *testing.T) *gorm.DB {
	t.Helper()
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{TranslateError: true})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.Chat{}, &entity.UserTenant{}, &entity.API4Conversation{}, &entity.API4ConversationMessage{},
		&entity.API4ConversationReference{}); err != nil {
		t.Fatal(err)
	}
	valid := "1"
	if err := db.Create(forkDialog()).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.UserTenant{ID: "ut-1", UserID: "tenant-1", TenantID: "tenant-1", Role: "owner", Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	return db
}

// /chatbots/:dialog_id/completions: the refusal keeps its code 102 and text
// as the JSON answer before any SSE frame (never the sanitized in-stream
// frame).
func TestChatbotCompletionRefusesForkChatByName(t *testing.T) {
	forkChatDB(t)
	calls := 0
	svc := &BotService{chatDAO: dao.NewChatSessionDAO(), api4ConversationDAO: dao.NewAPI4ConversationDAO(),
		pipeline: &ChatPipelineService{forkGuard: refusingChatGuard(&calls)}}
	frames, code, err := svc.ChatbotCompletion(t.Context(), "tenant-1", "dialog-fork", ChatbotCompletionRequest{Question: "hi"})
	if frames != nil || code != common.CodeDataError || !errors.Is(err, dao.ErrForkChat) {
		t.Fatalf("frames %v code %d err %v, want code 102 and ErrForkChat before any frame", frames, code, err)
	}
	if calls != 1 {
		t.Errorf("guard calls %d", calls)
	}
}

// /openai/:chat_id/chat/completions, stream and non-stream: the pre-stream
// JSON envelope HTTP 200 code 102 with the text (no SSE event).
func TestOpenAIChatCompletionsRefusesForkChatByName(t *testing.T) {
	forkChatDB(t)
	gin.SetMode(gin.TestMode)
	for _, stream := range []bool{true, false} {
		calls := 0
		svc := &OpenAIChatService{chatSvc: NewChatService(), tenantLLMSvc: NewTenantLLMService(),
			pipeline: &ChatPipelineService{forkGuard: refusingChatGuard(&calls)}}
		w := httptest.NewRecorder()
		c, _ := gin.CreateTestContext(w)
		body := `{"model":"model","messages":[{"role":"user","content":"hi"}],"stream":` + map[bool]string{true: "true", false: "false"}[stream] + `}`
		c.Request = httptest.NewRequest(http.MethodPost, "/api/v1/openai/dialog-fork/chat/completions", strings.NewReader(body))
		c.Request.Header.Set("Content-Type", "application/json")
		svc.OpenAIChatCompletions(c, "tenant-1", "dialog-fork", []byte(body))
		var resp map[string]interface{}
		if err := json.Unmarshal(w.Body.Bytes(), &resp); err != nil {
			t.Fatalf("stream=%v: body %q: %v", stream, w.Body.String(), err)
		}
		if w.Code != http.StatusOK || resp["code"] != float64(common.CodeDataError) || resp["message"] != dao.ErrForkChat.Message {
			t.Errorf("stream=%v: %d %s", stream, w.Code, w.Body.String())
		}
		if calls != 1 {
			t.Errorf("stream=%v: guard calls %d", stream, calls)
		}
	}
}
