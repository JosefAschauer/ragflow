package service

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"reflect"
	"strings"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkanswer"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/forkquery"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/permission"

	"github.com/gin-gonic/gin"
	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// ownerDefaults is the frame's tenant-defaults reader over a tenant whose
// owner row sets only the default chat model.
func ownerDefaults(_ context.Context, tenantID string) (*entity.UserTenant, error) {
	return &entity.UserTenant{TenantID: tenantID, Role: "owner", LLMID: "chat@factory"}, nil
}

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
// reaches the guard. It is the backstop behind the callers' own refusals.
func TestAsyncChatRefusesForkProfileChats(t *testing.T) {
	forkChatDB(t)
	calls := 0
	s := &ChatPipelineService{forkGuard: refusingChatGuard(&calls)}
	messages := []map[string]interface{}{{"role": "user", "content": "hi"}}
	ctx := permission.WithIdentity(t.Context(), "user-1", "user-1")
	_, err := s.AsyncChat(ctx, forkDialog(), messages, true, nil)
	if !errors.Is(err, dao.ErrForkChat) || calls != 1 {
		t.Fatalf("error %v (guard calls %d), want ErrForkChat", err, calls)
	}
	var coded *common.CodedError
	if !errors.As(err, &coded) || coded.Code != common.CodeDataError {
		t.Fatalf("refusal is not a code-102 CodedError: %#v", err)
	}
	// A pipeline without a guard refuses to serve a KB chat: never a silent skip.
	if _, err := (&ChatPipelineService{}).AsyncChat(ctx, forkDialog(), messages, false, nil); err == nil || err.Error() != "chat: fork guard is not configured" {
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
			forkChatDB(t)
			calls := 0
			s := &ChatPipelineService{forkGuard: refusingChatGuard(&calls)}
			_, err := s.AsyncChat(permission.WithIdentity(t.Context(), "user-1", "user-1"), forkDialog(), []map[string]interface{}{{"role": "user", "content": "why"}}, true, kwargs)
			if !errors.Is(err, dao.ErrForkChat) || calls != 1 {
				t.Fatalf("error %v after %d guard calls, want ErrForkChat from one", err, calls)
			}
		})
	}
}

// --- fixtures of the fork branch -------------------------------------------

// forkRow is a dataset row as route.DBStore reads it.
func forkRow(id, tenant string, profile bool, parserConfig string) route.Knowledgebase {
	return route.Knowledgebase{ID: id, TenantID: tenant, Status: "1", EmbdID: "embd@factory", Permission: "me", Name: id,
		Language: "English", Profile: profile, ParserConfig: parserConfig}
}

type fakeForkKBs struct {
	rows  []route.Knowledgebase
	err   error
	calls [][]string
}

func (f *fakeForkKBs) KnowledgebasesByIDs(_ context.Context, ids []string) ([]route.Knowledgebase, error) {
	f.calls = append(f.calls, ids)
	return f.rows, f.err
}

type fakeDelegations struct {
	log        *[]string
	err        error
	registered []forkquery.Delegation
	extended   []time.Time // the deadlines Extend set, in order
	released   []string
	refused    []string       // the ledger Refused answers
	admitted   map[string]int // the counters Admitted answers
}

func (f *fakeDelegations) Register(d forkquery.Delegation) (string, error) {
	*f.log = append(*f.log, "register")
	if f.err != nil {
		return "", f.err
	}
	f.registered = append(f.registered, d)
	return "token-1", nil
}

func (f *fakeDelegations) Extend(_ string, deadline time.Time) {
	f.extended = append(f.extended, deadline)
}

func (f *fakeDelegations) Refused(string) []string { return f.refused }

func (f *fakeDelegations) Admitted(string) map[string]int { return f.admitted }

func (f *fakeDelegations) Release(token string) {
	*f.log = append(*f.log, "release")
	f.released = append(f.released, token)
}

// forkStep is one step of a scripted answer worker: a wait (ended early by
// the stream context, as the pool's kill ends a silent worker), an event, a
// liveness frame, a hook.
type forkStep struct {
	delay    time.Duration
	event    string // the event's data bytes; "" sends none
	activity *forkanswer.Activity
	hook     func()
}

// fakeAnswerer plays a script: the lease wait, the steps, then the terminal
// (default: final without persist) or err. It calls onEvent and onActivity
// synchronously and returns their error as Pool.Stream would after the
// kill; a context that ends while it waits is the watchdog's ErrDeadline.
type fakeAnswerer struct {
	log       *[]string
	frames    []*forkanswer.AnswerFrame
	deadlines []bool // whether each stream context had a deadline
	leaseWait time.Duration
	leaseHook func() // runs before the lease wait (the queue phase)
	script    []forkStep
	terminal  *forkanswer.Terminal
	err       error
	eventErrs []error
}

func (f *fakeAnswerer) Stream(ctx context.Context, frame *forkanswer.AnswerFrame, onEvent func(*forkanswer.Event) error,
	onActivity func(*forkanswer.Activity) error) (*forkanswer.Terminal, error) {
	*f.log = append(*f.log, "stream")
	f.frames = append(f.frames, frame)
	_, hasDeadline := ctx.Deadline()
	f.deadlines = append(f.deadlines, hasDeadline)
	if f.leaseHook != nil {
		f.leaseHook()
	}
	if !forkWait(ctx, f.leaseWait) {
		return nil, worker.ErrDeadline
	}
	seq := int64(0)
	for _, step := range f.script {
		if !forkWait(ctx, step.delay) {
			return nil, worker.ErrDeadline
		}
		if step.event != "" {
			seq++
			err := onEvent(&forkanswer.Event{Type: "event", RequestID: frame.RequestID, Seq: seq, Data: json.RawMessage(step.event)})
			f.eventErrs = append(f.eventErrs, err)
			if err != nil {
				return nil, err
			}
		}
		if step.activity != nil {
			seq++
			if err := onActivity(step.activity); err != nil {
				return nil, err
			}
		}
		if step.hook != nil {
			step.hook()
		}
	}
	if f.err != nil {
		return nil, f.err
	}
	if f.terminal != nil {
		t := *f.terminal
		t.RequestID = frame.RequestID
		if t.Seq == 0 {
			t.Seq = seq + 1
		}
		return &t, nil
	}
	return &forkanswer.Terminal{Type: "final", RequestID: frame.RequestID, Seq: seq + 1, RerankFallback: []route.RerankFallback{}}, nil
}

func forkWait(ctx context.Context, d time.Duration) bool {
	if d == 0 {
		return true
	}
	select {
	case <-time.After(d):
		return true
	case <-ctx.Done():
		return false
	}
}

// loggingStore records the order of the fork turn's writes beside the fake
// store's own records.
type loggingStore struct {
	*fakeSessionStore
	log *[]string
	// failUpdate makes the n-th UpdateByID (1-based) fail (the persist write
	// is the second of a turn).
	failUpdate int
}

func (s *loggingStore) Create(ctx context.Context, db *gorm.DB, conv *entity.ChatSession) error {
	*s.log = append(*s.log, "create")
	return s.fakeSessionStore.Create(ctx, db, conv)
}

func (s *loggingStore) UpdateByID(ctx context.Context, db *gorm.DB, id string, updates map[string]interface{}) error {
	*s.log = append(*s.log, "update")
	if s.failUpdate > 0 && len(s.fakeSessionStore.updateCalled)+1 == s.failUpdate {
		return errors.New("disk full")
	}
	return s.fakeSessionStore.UpdateByID(ctx, db, id, updates)
}

var forkNow = time.Date(2026, 10, 23, 12, 0, 0, 0, time.UTC)

type forkFixture struct {
	chanCap    int             // the stream channel's capacity (the handler's 32)
	ctx        context.Context // nil: the test's
	streamChan chan string     // nil: run makes one of chanCap
	log        []string
	store      *loggingStore
	kbs        *fakeForkKBs
	reg        *fakeDelegations
	ans        *fakeAnswerer
	pipe       *fakePipeline
	svc        *ChatSessionService
}

// newForkFixture is a session service over the fakes: the dialog with
// session-1, rows as given, the pipeline refusing to run, and (unless off)
// answer workers with a 900 s budget (B-P13 sets the fixed clock).
func newForkFixture(t *testing.T, dialog *entity.Chat, rows []route.Knowledgebase, answerOn bool) *forkFixture {
	t.Helper()
	f := &forkFixture{chanCap: 32}
	store := newFakeSessionStore()
	store.dialogExists["user-1|"+dialog.ID] = true
	store.dialogs[dialog.ID] = dialog
	store.sessions["session-1"] = &entity.ChatSession{ID: "session-1", DialogID: dialog.ID, UserID: strPtr("user-1"), Name: strPtr("First"),
		Message: json.RawMessage(`[{"role":"assistant","content":"Welcome!"}]`)}
	f.store = &loggingStore{fakeSessionStore: store, log: &f.log}
	f.kbs = &fakeForkKBs{rows: rows}
	f.reg = &fakeDelegations{log: &f.log}
	f.ans = &fakeAnswerer{log: &f.log}
	f.pipe = &fakePipeline{err: errors.New("the upstream pipeline must not run")}
	f.svc = &ChatSessionService{chatSessionDAO: f.store, permissionChecker: store, pipeline: f.pipe, forkKBs: f.kbs}
	if answerOn {
		f.svc.SetForkAnswer(forkanswer.Service{Answerer: f.ans, Delegations: f.reg, TenantDefaults: ownerDefaults, Timeout: 900 * time.Second})
	}
	return f
}

// run calls ChatCompletions as the handler would from body: the typed fields
// decoded with float64, the remaining keys as kwargs, the body itself as
// forkBody (nil when served is false, the channel's shape).
func (f *forkFixture) run(t *testing.T, body string, served, stream bool) (chan string, error) {
	t.Helper()
	var raw map[string]interface{}
	if err := json.Unmarshal([]byte(body), &raw); err != nil {
		t.Fatal(err)
	}
	var req struct {
		ChatID    string                   `json:"chat_id"`
		SessionID string                   `json:"session_id"`
		Messages  []map[string]interface{} `json:"messages"`
		Question  string                   `json:"question"`
		Query     string                   `json:"query"`
		Files     []interface{}            `json:"files"`
		LLMID     string                   `json:"llm_id"`
		Legacy    bool                     `json:"legacy"`
	}
	if err := json.Unmarshal([]byte(body), &req); err != nil {
		t.Fatal(err)
	}
	if req.Question == "" {
		req.Question = req.Query
	}
	for _, key := range []string{"chat_id", "session_id", "conversation_id", "messages", "question", "query", "files", "llm_id",
		"legacy", "stream", "thinking", "temperature", "top_p", "frequency_penalty", "presence_penalty", "max_tokens"} {
		delete(raw, key)
	}
	var forkBody json.RawMessage
	if served {
		forkBody = json.RawMessage(body)
	}
	var streamChan chan string
	var sendTo chan<- string
	if stream {
		streamChan = f.streamChan
		if streamChan == nil {
			streamChan = make(chan string, f.chanCap)
		}
		sendTo = streamChan
	}
	ctx := f.ctx
	if ctx == nil {
		ctx = t.Context()
	}
	_, err := f.svc.ChatCompletions(permission.WithIdentity(ctx, "user-1", "user-1"), req.ChatID, req.SessionID, req.Messages, req.Question, req.Files,
		req.LLMID, nil, raw, req.Legacy, stream, sendTo, forkBody)
	return streamChan, err
}

// drain reads every frame the turn left in the channel (the turn has returned).
func drain(streamChan chan string) []string {
	var frames []string
	for {
		select {
		case frame := <-streamChan:
			frames = append(frames, frame)
		default:
			return frames
		}
	}
}

// assertServed is a served turn's outcome: stream → no error and the end
// frame last; non-stream → the RouteSuccess carrier; one frame to the worker.
func (f *forkFixture) assertServed(t *testing.T, err error, streamChan chan string, stream bool) {
	t.Helper()
	if len(f.ans.frames) != 1 {
		t.Fatalf("%d answer frames, want one (error %v)", len(f.ans.frames), err)
	}
	if stream {
		if err != nil {
			t.Fatalf("stream turn error %v", err)
		}
		frames := drain(streamChan)
		if len(frames) == 0 || frames[len(frames)-1] != forkEndFrame {
			t.Fatalf("stream frames %q, want the end frame last", frames)
		}
		return
	}
	var success *forkanswer.RouteSuccess
	if !errors.As(err, &success) {
		t.Fatalf("non-stream turn error %v, want RouteSuccess", err)
	}
}

func (f *forkFixture) assertNoWrite(t *testing.T) {
	t.Helper()
	if n := len(f.store.createCalled); n != 0 {
		t.Errorf("%d session rows created, want none", n)
	}
	if n := len(f.store.updateCalled); n != 0 {
		t.Errorf("%d session updates, want none", n)
	}
	if f.pipe.messages != nil {
		t.Errorf("the upstream pipeline ran")
	}
	if n := len(f.ans.frames); n != 0 {
		t.Errorf("%d answer frames sent, want none", n)
	}
}

func modeName(stream bool) string {
	if stream {
		return "stream"
	}
	return "non-stream"
}

const forkBodyExisting = `{"chat_id":"dialog-fork","session_id":"session-1","messages":[{"role":"user","content":"hi"}]}`
const forkBodyNew = `{"chat_id":"dialog-fork","messages":[{"role":"user","content":"hi"}]}`

// B-P1: a fork dialog without the served body (the channel's shape) or
// without answer workers is refused by name before any write, whether the
// session exists or the turn would create one, in both modes; the stream
// gets one coded frame and never **ERROR**.
func TestChatCompletionsUnservedForkChatRefusesBeforeAnyWrite(t *testing.T) {
	rows := []route.Knowledgebase{forkRow("kb-fork", "tenant-1", true, "{}")}
	for _, cell := range []struct {
		name     string
		body     string
		served   bool
		answerOn bool
	}{
		{"unserved existing session", forkBodyExisting, false, true},
		{"unserved new session", forkBodyNew, false, true},
		{"answer off existing session", forkBodyExisting, true, false},
		{"answer off new session", forkBodyNew, true, false},
	} {
		for _, stream := range []bool{true, false} {
			t.Run(cell.name+" "+modeName(stream), func(t *testing.T) {
				f := newForkFixture(t, forkDialog(), rows, cell.answerOn)
				streamChan, err := f.run(t, cell.body, cell.served, stream)
				if !errors.Is(err, dao.ErrForkChat) {
					t.Fatalf("error %v, want ErrForkChat", err)
				}
				f.assertNoWrite(t)
				if stream {
					if len(streamChan) != 1 {
						t.Fatalf("%d frames, want exactly one", len(streamChan))
					}
					if frame := <-streamChan; frame != codedSSEFrame(dao.ErrForkChat) || strings.Contains(frame, "**ERROR**") {
						t.Errorf("frame %q", frame)
					}
				}
			})
		}
	}
}

// B-P2: datasets without a fork profile keep the upstream path with the
// served body present: the pipeline runs, the question is written, the
// answer workers are never touched; a pipeline error keeps upstream's frame.
func TestChatCompletionsNonForkDatasetsKeepTheUpstreamPath(t *testing.T) {
	for name, rows := range map[string][]route.Knowledgebase{
		"plain rows":  {forkRow("kb-fork", "tenant-1", false, "")},
		"missing row": nil,
	} {
		t.Run(name, func(t *testing.T) {
			f := newForkFixture(t, forkDialog(), rows, true)
			f.pipe = &fakePipeline{resultChan: makeResultChan(AsyncChatResult{Answer: "Hello", Final: true, Reference: map[string]interface{}{"chunks": []interface{}{}}})}
			f.svc.pipeline = f.pipe
			if _, err := f.run(t, forkBodyExisting, true, false); err != nil {
				t.Fatal(err)
			}
			if f.pipe.messages == nil {
				t.Error("the upstream pipeline did not run")
			}
			if len(f.store.updateCalled) == 0 {
				t.Error("the question was not written")
			}
			if len(f.ans.frames) != 0 || len(f.reg.registered) != 0 {
				t.Error("the answer workers were touched")
			}
			if len(f.kbs.calls) != 1 {
				t.Errorf("kb reads %v, want one", f.kbs.calls)
			}
		})
	}
	// Any other error keeps upstream's frame.
	f := newForkFixture(t, forkDialog(), []route.Knowledgebase{forkRow("kb-fork", "tenant-1", false, "")}, true)
	f.pipe = &fakePipeline{err: errors.New("boom")}
	f.svc.pipeline = f.pipe
	streamChan, _ := f.run(t, forkBodyExisting, true, true)
	if frame := <-streamChan; !strings.Contains(frame, `"code": 500`) || !strings.Contains(frame, "**ERROR**: boom") {
		t.Errorf("other error frame %q", frame)
	}
}

// B-P3: a dialog mixing fork and non-fork datasets (or a fork dataset beside
// an id without a row) is refused fork_profile on the served route, with no
// write; without the served body it stays ErrForkChat.
func TestChatCompletionsMixedDatasetsRefuseForkProfile(t *testing.T) {
	dialog := forkDialog()
	dialog.KBIDs = entity.JSONSlice{"kb-fork", "kb-plain"}
	for name, rows := range map[string][]route.Knowledgebase{
		"fork and plain":   {forkRow("kb-fork", "tenant-1", true, "{}"), forkRow("kb-plain", "tenant-1", false, "")},
		"fork and missing": {forkRow("kb-fork", "tenant-1", true, "{}")},
	} {
		for _, stream := range []bool{true, false} {
			t.Run(name+" "+modeName(stream), func(t *testing.T) {
				f := newForkFixture(t, dialog, rows, true)
				streamChan, err := f.run(t, forkBodyExisting, true, stream)
				var lab *forkanswer.LabError
				if !errors.As(err, &lab) || !lab.Refusal || lab.Code != forkanswer.RefuseProfile {
					t.Fatalf("error %v, want the fork_profile refusal", err)
				}
				f.assertNoWrite(t)
				if stream {
					if frame := <-streamChan; frame != codedSSEFrame(lab.Coded()) {
						t.Errorf("frame %q", frame)
					}
				}
			})
		}
	}
	f := newForkFixture(t, dialog, []route.Knowledgebase{forkRow("kb-fork", "tenant-1", true, "{}"), forkRow("kb-plain", "tenant-1", false, "")}, true)
	if _, err := f.run(t, forkBodyExisting, false, false); !errors.Is(err, dao.ErrForkChat) {
		t.Errorf("unserved mixed set: %v, want ErrForkChat", err)
	}
	f.assertNoWrite(t)
}

// B-P4, B-P4b, B-P5, B-P6, B-P7: every W0 §6 refusal on its trigger source
// (body key, dialog config, dataset row, last message) before any write, as a
// LabError whose coded form is 102 with the lab text (the handler's non-stream
// branch) and whose stream frame is the coded frame, never **ERROR**; the
// served controls reach the answer workers.
func TestForkRefusals(t *testing.T) {
	type cell struct {
		name   string
		body   string
		dialog func(*entity.Chat)
		rows   []route.Knowledgebase
		want   string // refusal code; "" = served
		reason string // the fork's own text when not the table's
	}
	msgs := `"messages":[{"role":"user","content":"hi"}]`
	existing := `"chat_id":"dialog-fork","session_id":"session-1",`
	forkRows := []route.Knowledgebase{forkRow("kb-fork", "tenant-1", true, "{}")}
	cells := []cell{
		{name: "question_and_messages", body: `{` + existing + `"question":"x",` + msgs + `}`, want: forkanswer.RefuseQuestionAndMessages},
		{name: "question_and_messages via query", body: `{` + existing + `"query":"x",` + msgs + `}`, want: forkanswer.RefuseQuestionAndMessages},
		{name: "flag store_history no", body: `{` + existing + `"store_history":"no",` + msgs + `}`, want: forkanswer.RefuseNoStoreHistory},
		{name: "flag store_history_messages false", body: `{` + existing + `"store_history_messages":false,` + msgs + `}`, want: forkanswer.RefuseNoStoreHistory},
		{name: "flag pass_all_history 1", body: `{` + existing + `"pass_all_history":1,` + msgs + `}`, want: forkanswer.RefusePassAllHistory},
		{name: "flag pass_all_history_messages on", body: `{` + existing + `"pass_all_history_messages":"on",` + msgs + `}`, want: forkanswer.RefusePassAllHistory},
		{name: "flag pass_all_history 0 served", body: `{` + existing + `"pass_all_history":0,` + msgs + `}`},
		{name: "flag store_history yes served", body: `{` + existing + `"store_history":"yes",` + msgs + `}`},
		{name: "chat_model_override", body: `{` + existing + `"llm_id":"other@factory",` + msgs + `}`, want: forkanswer.RefuseChatModelOverride},
		// RC-258: either key present refuses, whatever its value (async_chat binds both when truthy).
		{name: "client_tools tools and session", body: `{` + existing + `"tools":[{"type":"function","function":{"name":"f"}}],"toolcall_session":"s",` + msgs + `}`, want: forkanswer.RefuseClientTools},
		{name: "client_tools tools only", body: `{` + existing + `"tools":[{"type":"function","function":{"name":"f"}}],` + msgs + `}`, want: forkanswer.RefuseClientTools},
		{name: "client_tools session only", body: `{` + existing + `"toolcall_session":{"id":"s"},` + msgs + `}`, want: forkanswer.RefuseClientTools},
		{name: "client_tools empty list", body: `{` + existing + `"tools":[],` + msgs + `}`, want: forkanswer.RefuseClientTools},
		{name: "client_tools null session", body: `{` + existing + `"toolcall_session":null,` + msgs + `}`, want: forkanswer.RefuseClientTools},
		{name: "client_tools null tools", body: `{` + existing + `"tools":null,` + msgs + `}`, want: forkanswer.RefuseClientTools},
		{name: "client_tools new session", body: `{"chat_id":"dialog-fork","tools":[{"type":"function","function":{"name":"f"}}],` + msgs + `}`, want: forkanswer.RefuseClientTools},
		{name: "client_tools other key spelling served", body: `{` + existing + `"Tools":[1],` + msgs + `}`},
		{name: "tts", dialog: func(d *entity.Chat) { d.PromptConfig["tts"] = true }, want: forkanswer.RefuseTTS},
		{name: "use_kg", dialog: func(d *entity.Chat) { d.PromptConfig["use_kg"] = true }, want: forkanswer.RefuseUseKG},
		{name: "keyword", dialog: func(d *entity.Chat) { d.PromptConfig["keyword"] = true }, want: forkanswer.RefuseKeyword},
		// P-XLANG U1: cross_languages is served (the answer worker translates);
		// beside keyword the keyword refusal still decides.
		{name: "cross_languages served", dialog: func(d *entity.Chat) { d.PromptConfig["cross_languages"] = []interface{}{"German"} }},
		{name: "cross_languages and keyword", dialog: func(d *entity.Chat) {
			d.PromptConfig["cross_languages"] = []interface{}{"German"}
			d.PromptConfig["keyword"] = true
		}, want: forkanswer.RefuseKeyword},
		{name: "cross_languages empty served", dialog: func(d *entity.Chat) { d.PromptConfig["cross_languages"] = []interface{}{} }},
		{name: "toc_enhance", dialog: func(d *entity.Chat) { d.PromptConfig["toc_enhance"] = true }, want: forkanswer.RefuseTocEnhance},
		// RC-251 (fork reasoning_enabled): the body key wins when present, else the
		// dialog's value; on when truthy and not "0" after trimming.
		{name: "reasoning body 0 string served", body: `{` + existing + `"reasoning":"0",` + msgs + `}`},
		{name: "reasoning body 0 number served", body: `{` + existing + `"reasoning":0,` + msgs + `}`},
		{name: "reasoning body true", body: `{` + existing + `"reasoning":true,` + msgs + `}`, want: forkanswer.RefuseReasoning},
		{name: "reasoning body 1 over config off", body: `{` + existing + `"reasoning":1,` + msgs + `}`,
			dialog: func(d *entity.Chat) { d.PromptConfig["reasoning"] = false }, want: forkanswer.RefuseReasoning},
		{name: "reasoning body 2 string over config 0 string", body: `{` + existing + `"reasoning":"2",` + msgs + `}`,
			dialog: func(d *entity.Chat) { d.PromptConfig["reasoning"] = "0" }, want: forkanswer.RefuseReasoning},
		{name: "reasoning body 0 string over config on served", body: `{` + existing + `"reasoning":"0",` + msgs + `}`,
			dialog: func(d *entity.Chat) { d.PromptConfig["reasoning"] = true }},
		{name: "reasoning body padded 0 string over config on served", body: `{` + existing + `"reasoning":" 0 ",` + msgs + `}`,
			dialog: func(d *entity.Chat) { d.PromptConfig["reasoning"] = true }},
		{name: "reasoning body false over config on served", body: `{` + existing + `"reasoning":false,` + msgs + `}`,
			dialog: func(d *entity.Chat) { d.PromptConfig["reasoning"] = true }},
		{name: "reasoning body null over config on served", body: `{` + existing + `"reasoning":null,` + msgs + `}`,
			dialog: func(d *entity.Chat) { d.PromptConfig["reasoning"] = true }},
		{name: "reasoning body 0 string over config off served", body: `{` + existing + `"reasoning":"0",` + msgs + `}`,
			dialog: func(d *entity.Chat) { d.PromptConfig["reasoning"] = false }},
		{name: "reasoning config", dialog: func(d *entity.Chat) { d.PromptConfig["reasoning"] = true }, want: forkanswer.RefuseReasoning},
		{name: "reasoning config 0 string served", dialog: func(d *entity.Chat) { d.PromptConfig["reasoning"] = "0" }},
		{name: "reasoning config padded 0 string served", dialog: func(d *entity.Chat) { d.PromptConfig["reasoning"] = " 0 " }},
		{name: "reasoning body 0.0 served", body: `{` + existing + `"reasoning":0.0,` + msgs + `}`},
		{name: "reasoning body 1e21", body: `{` + existing + `"reasoning":1e21,` + msgs + `}`, want: forkanswer.RefuseReasoning},
		{name: "reasoning body list of 0 string", body: `{` + existing + `"reasoning":["0"],` + msgs + `}`, want: forkanswer.RefuseReasoning},
		{name: "reasoning body empty object served", body: `{` + existing + `"reasoning":{},` + msgs + `}`,
			dialog: func(d *entity.Chat) { d.PromptConfig["reasoning"] = true }},
		{name: "reasoning config number 1", dialog: func(d *entity.Chat) { d.PromptConfig["reasoning"] = float64(1) }, want: forkanswer.RefuseReasoning},
		{name: "reasoning config number 0 served", dialog: func(d *entity.Chat) { d.PromptConfig["reasoning"] = float64(0) }},
		{name: "web_search body internet 1", body: `{` + existing + `"internet":1,` + msgs + `}`,
			dialog: func(d *entity.Chat) { d.PromptConfig["tavily_api_key"] = "tvly-x" }, want: forkanswer.RefuseWebSearch},
		{name: "web_search provider without body key served", dialog: func(d *entity.Chat) { d.PromptConfig["tavily_api_key"] = "tvly-x" }},
		{name: "web_search internet without provider served", body: `{` + existing + `"internet":true,` + msgs + `}`},
		{name: "web_search querit", body: `{` + existing + `"internet":true,` + msgs + `}`,
			dialog: func(d *entity.Chat) {
				d.PromptConfig["web_search_provider"] = "querit"
				d.PromptConfig["querit_api_key"] = "q-x"
			}, want: forkanswer.RefuseWebSearch},
		{name: "web_search youcom keyless", body: `{` + existing + `"internet":true,` + msgs + `}`,
			dialog: func(d *entity.Chat) { d.PromptConfig["web_search_provider"] = "youcom" }, want: forkanswer.RefuseWebSearch},
		{name: "web_search brave unknown to the fork served", body: `{` + existing + `"internet":true,` + msgs + `}`,
			dialog: func(d *entity.Chat) {
				d.PromptConfig["web_search_provider"] = "brave"
				d.PromptConfig["brave_api_key"] = "b-x"
			}},
		{name: "web_search tavily without key served", body: `{` + existing + `"internet":true,` + msgs + `}`,
			dialog: func(d *entity.Chat) {
				d.PromptConfig["web_search_provider"] = "tavily"
				d.PromptConfig["tavily_api_key"] = "  "
			}},
		{name: "sql_retrieval field_map", rows: []route.Knowledgebase{forkRow("kb-fork", "tenant-1", true, `{"field_map": {"title": "text"}}`)}, want: forkanswer.RefuseSQLRetrieval},
		{name: "tag_kb_ids", rows: []route.Knowledgebase{forkRow("kb-fork", "tenant-1", true, `{"tag_kb_ids": ["kb-tags"]}`)}, want: forkanswer.RefuseTagKBs},
		{name: "attachments last message files", body: `{` + existing + `"messages":[{"role":"user","content":"hi","files":[{"id":"f1"}]}]}`, want: forkanswer.RefuseAttachments},
		{name: "attachments question files", body: `{` + existing + `"question":"hi","files":[{"id":"f1"}]}`, want: forkanswer.RefuseAttachments},
		{name: "vision_rerank", dialog: func(d *entity.Chat) { d.LLMSetting["vision_rerank_id"] = "jina-m0@factory" }, want: forkanswer.RefuseVisionRerank},
		{name: "vision_rerank tenant", dialog: func(d *entity.Chat) { d.LLMSetting["tenant_vision_rerank_id"] = "tm-1" }, want: forkanswer.RefuseVisionRerank},
		{name: "meta_data_filter auto", dialog: func(d *entity.Chat) { d.MetaDataFilter = &entity.JSONMap{"method": "auto"} }, want: forkanswer.RefuseMetaFilterAuto},
		{name: "meta_data_filter semi_auto", dialog: func(d *entity.Chat) { d.MetaDataFilter = &entity.JSONMap{"method": "semi_auto"} }, want: forkanswer.RefuseMetaFilterAuto},
		{name: "meta_data_filter manual served", dialog: func(d *entity.Chat) {
			d.MetaDataFilter = &entity.JSONMap{"method": "manual", "manual": []interface{}{map[string]interface{}{"key": "a", "op": "=", "value": "b"}}}
		}},
		{name: "reference_metadata served", body: `{` + existing + `"reference_metadata":{"include":true},` + msgs + `}`},
		{name: "visual_graph_harvest", rows: []route.Knowledgebase{forkRow("kb-fork", "tenant-1", true, `{"visual_graph_harvest": true}`)}, want: forkanswer.RefuseVisualGraphHarvest},
		{name: "parser_config not an object", rows: []route.Knowledgebase{forkRow("kb-fork", "tenant-1", true, `[1]`)}, want: forkanswer.RefuseProfile},
		{name: "parser_config non-finite", rows: []route.Knowledgebase{forkRow("kb-fork", "tenant-1", true, `{"x": NaN}`)}, want: forkanswer.RefuseParserConfig},
		{name: "invalid_messages without content", body: `{` + existing + `"messages":[{"role":"user"}]}`,
			want: forkanswer.RefuseInvalidMessages, reason: "Every item in `messages` must include `role` and `content`."},
		{name: "invalid_messages earlier item", body: `{` + existing + `"messages":[{"role":"assistant"},{"role":"user","content":"hi"}]}`,
			want: forkanswer.RefuseInvalidMessages, reason: "Every item in `messages` must include `role` and `content`."},
	}
	for _, c := range cells {
		for _, stream := range []bool{true, false} {
			t.Run(c.name+" "+modeName(stream), func(t *testing.T) {
				dialog := forkDialog()
				if c.dialog != nil {
					c.dialog(dialog)
				}
				rows := c.rows
				if rows == nil {
					rows = forkRows
				}
				body := c.body
				if body == "" {
					body = forkBodyExisting
				}
				f := newForkFixture(t, dialog, rows, true)
				streamChan, err := f.run(t, body, true, stream)
				if c.want == "" {
					f.assertServed(t, err, streamChan, stream)
					return
				}
				var lab *forkanswer.LabError
				if !errors.As(err, &lab) || !lab.Refusal || lab.Code != c.want {
					t.Fatalf("error %v, want refusal %s", err, c.want)
				}
				f.assertNoWrite(t)
				wantText := "lab refused " + c.want + ": "
				if c.reason != "" {
					wantText += c.reason
				}
				if !strings.HasPrefix(lab.Error(), wantText) {
					t.Errorf("text %q, want prefix %q", lab.Error(), wantText)
				}
				var coded *common.CodedError
				if !errors.As(err, &coded) || coded.Code != common.CodeDataError || coded.Message != lab.Error() {
					t.Errorf("coded form %#v, want code 102 with the lab text", coded)
				}
				if stream {
					if len(streamChan) != 1 {
						t.Fatalf("%d frames, want one", len(streamChan))
					}
					frame := <-streamChan
					if frame != codedSSEFrame(lab.Coded()) || strings.Contains(frame, "**ERROR**") || !strings.Contains(frame, `"code": 102`) {
						t.Errorf("frame %q", frame)
					}
				}
			})
		}
	}
	// B-P7: a last item without role is Go's normalizer text, before any write.
	for _, stream := range []bool{true, false} {
		f := newForkFixture(t, forkDialog(), forkRows, true)
		_, err := f.run(t, `{`+existing+`"messages":[{"content":"hi"}]}`, true, stream)
		if err == nil || !strings.Contains(err.Error(), "not from user") {
			t.Errorf("%s: last item without role: %v", modeName(stream), err)
		}
		f.assertNoWrite(t)
	}
}

// sameJSON compares two JSON texts by value (the route encodes parser_config
// as the fork's compact, key-sorted json.dumps).
func sameJSON(t *testing.T, got json.RawMessage, want string) bool {
	t.Helper()
	var g, w interface{}
	if err := json.Unmarshal(got, &g); err != nil {
		t.Fatalf("%s: %v", got, err)
	}
	if err := json.Unmarshal([]byte(want), &w); err != nil {
		t.Fatal(err)
	}
	return reflect.DeepEqual(g, w)
}

// Review r1 #2: the worker reads `stream` by truth value and the handler
// streams on null, so a body whose flag the two read differently is refused
// before any write; agreeing shapes are served.
func TestForkRefusalsStreamFlag(t *testing.T) {
	rows := []route.Knowledgebase{forkRow("kb-fork", "tenant-1", true, "{}")}
	for _, c := range []struct {
		flag   string
		stream bool
		refuse bool
	}{
		{"null", true, true}, {"null", false, false}, {"false", false, false}, {"true", true, false}, {"false", true, true}, {"true", false, true},
	} {
		t.Run(c.flag+" "+modeName(c.stream), func(t *testing.T) {
			f := newForkFixture(t, forkDialog(), rows, true)
			streamChan, err := f.run(t, `{"chat_id":"dialog-fork","session_id":"session-1","stream":`+c.flag+`,"messages":[{"role":"user","content":"hi"}]}`, true, c.stream)
			if !c.refuse {
				f.assertServed(t, err, streamChan, c.stream)
				return
			}
			var lab *forkanswer.LabError
			if !errors.As(err, &lab) || !lab.Refusal || lab.Code != forkanswer.RefuseStreamFlag {
				t.Fatalf("error %v, want stream_flag", err)
			}
			f.assertNoWrite(t)
			if c.stream {
				if frame := <-streamChan; frame != codedSSEFrame(lab.Coded()) {
					t.Errorf("frame %q", frame)
				}
			}
		})
	}
	// A body without the key agrees with either mode.
	for _, stream := range []bool{true, false} {
		f := newForkFixture(t, forkDialog(), rows, true)
		streamChan, err := f.run(t, forkBodyExisting, true, stream)
		f.assertServed(t, err, streamChan, stream)
	}
}

// Review r1 #1: a dialog id that matches a fork row only under the database's
// collation (case here) is refused dataset_id_spelling before any write when
// served, ErrForkChat when not; the upstream path is never taken.
func TestChatCompletionsMisspelledDatasetIDRefusesBeforeAnyWrite(t *testing.T) {
	dialog := forkDialog()
	dialog.KBIDs = entity.JSONSlice{"KB-Fork"}
	rows := []route.Knowledgebase{forkRow("kb-fork", "tenant-1", true, "{}")}
	for _, stream := range []bool{true, false} {
		f := newForkFixture(t, dialog, rows, true)
		streamChan, err := f.run(t, forkBodyExisting, true, stream)
		var lab *forkanswer.LabError
		if !errors.As(err, &lab) || !lab.Refusal || lab.Code != forkanswer.RefuseDatasetIDSpelling {
			t.Fatalf("%s: error %v, want dataset_id_spelling", modeName(stream), err)
		}
		f.assertNoWrite(t)
		if stream {
			if frame := <-streamChan; frame != codedSSEFrame(lab.Coded()) {
				t.Errorf("frame %q", frame)
			}
		}
	}
	f := newForkFixture(t, dialog, rows, true)
	if _, err := f.run(t, forkBodyExisting, false, false); !errors.Is(err, dao.ErrForkChat) {
		t.Errorf("unserved: %v, want ErrForkChat", err)
	}
	f.assertNoWrite(t)
	// A mis-cased id beside an exact fork id is the same refusal, not fork_profile.
	dialog.KBIDs = entity.JSONSlice{"kb-fork", "KB-Other"}
	f = newForkFixture(t, dialog, []route.Knowledgebase{forkRow("kb-fork", "tenant-1", true, "{}"), forkRow("kb-other", "tenant-1", true, "{}")}, true)
	_, err := f.run(t, forkBodyExisting, true, false)
	var lab *forkanswer.LabError
	if !errors.As(err, &lab) || lab.Code != forkanswer.RefuseDatasetIDSpelling {
		t.Errorf("mixed exact and mis-cased: %v", err)
	}
	f.assertNoWrite(t)
}

// Review r1 #5: a stored row the branch cannot read fails before the question
// is written (no orphan question); the session row of a new turn exists by then.
func TestForkTurnUnreadableRowWritesNoQuestion(t *testing.T) {
	for name, mutate := range map[string]func(*entity.ChatSession){
		"message": func(s *entity.ChatSession) { s.Message = json.RawMessage(`not json`) },
	} {
		t.Run(name, func(t *testing.T) {
			f := newForkFixture(t, forkDialog(), []route.Knowledgebase{forkRow("kb-fork", "tenant-1", true, "{}")}, true)
			mutate(f.store.sessions["session-1"])
			_, err := f.run(t, forkBodyExisting, true, false)
			if err == nil || !strings.HasPrefix(err.Error(), "fork chat: stored "+name) {
				t.Fatalf("error %v", err)
			}
			if len(f.store.updateCalled) != 0 || len(f.ans.frames) != 0 {
				t.Errorf("%d question writes, %d frames after an unreadable row", len(f.store.updateCalled), len(f.ans.frames))
			}
			if len(f.reg.released) != 1 {
				t.Errorf("delegation not released: %v", f.reg.released)
			}
		})
	}
}

func decodeFrameMessage(t *testing.T, frame *forkanswer.AnswerFrame) []map[string]interface{} {
	t.Helper()
	decoder := json.NewDecoder(bytes.NewReader(frame.Conversation.Message))
	decoder.UseNumber()
	var messages []map[string]interface{}
	if err := decoder.Decode(&messages); err != nil {
		t.Fatalf("frame message %s: %v", frame.Conversation.Message, err)
	}
	return messages
}

// B-P8, B-P9, B-P9b: the frame carries the client's body as sent, the stored
// message and reference with their digits and fork fields, and the question
// row and conversation.message[-1] keep an integer above 2^53 exactly.
func TestForkTurnFrame(t *testing.T) {
	f := newForkFixture(t, forkDialog(), []route.Knowledgebase{forkRow("kb-fork", "tenant-1", true, "{}")}, true)
	// The answered turn's reference is stored on its assistant message.
	f.store.sessions["session-1"].Message = json.RawMessage(`[{"role":"assistant","content":"<b>Welcome</b> & more","big":9007199254740993},` +
		`{"role":"user","content":"q0"},{"role":"assistant","content":"a0",` +
		`"reference":{"chunks":[{"vision_scope":"page","n":9007199254740993,"image_id":"img"}],"doc_aggs":[]}}]`)
	body := `{"chat_id":"dialog-fork","session_id":"session-1","messages":[{"role":"user","content":"hi","param":9007199254740993}],` +
		`"thinking":"enabled","temperature":0.5,"quote":true,"max_tokens":9007199254740993}`
	_, err := f.run(t, body, true, false)
	f.assertServed(t, err, nil, false)
	frame := f.ans.frames[0]
	if !bytes.Equal(frame.Request, []byte(body)) {
		t.Errorf("request\n got %s\nwant %s", frame.Request, body)
	}
	if frame.Type != "answer" || frame.ChatID != "dialog-fork" || frame.SessionID != "session-1" || frame.Token != "token-1" ||
		frame.Conversation.ID != "session-1" || frame.Conversation.DialogID != "dialog-fork" || frame.Conversation.Name != "First" ||
		frame.Conversation.UserID != "user-1" || !strings.HasPrefix(frame.RequestID, "a-") {
		t.Errorf("frame head %+v", frame)
	}
	messages := decodeFrameMessage(t, frame)
	if len(messages) != 4 || messages[0]["big"] != json.Number("9007199254740993") || messages[0]["content"] != "<b>Welcome</b> & more" {
		t.Errorf("stored message in the frame: %s", frame.Conversation.Message)
	}
	if bytes.Contains(frame.Conversation.Message, []byte(`"reference"`)) {
		t.Errorf("a message in the frame carries its reference: %s", frame.Conversation.Message)
	}
	// The dialog tenant's defaults (D15 option A), never inside the request.
	if llm := frame.TenantDefaults.Values["llm_id"]; frame.TenantDefaults.TenantID != "tenant-1" || llm == nil || *llm != "chat@factory" {
		t.Errorf("tenant_defaults %+v", frame.TenantDefaults)
	}
	if bytes.Contains(frame.Conversation.Message, []byte("\\u003c")) {
		t.Errorf("HTML-escaped message: %s", frame.Conversation.Message)
	}
	question := messages[3]
	if question["param"] != json.Number("9007199254740993") || question["content"] != "hi" || question["role"] != "user" ||
		question["id"] != frame.MessageID || question["created_at"] == nil {
		t.Errorf("question in the frame: %v (message_id %s)", question, frame.MessageID)
	}
	if !bytes.Contains(frame.Conversation.Reference, []byte(`"vision_scope":"page"`)) || !bytes.Contains(frame.Conversation.Reference, []byte(`9007199254740993`)) {
		t.Errorf("reference in the frame: %s", frame.Conversation.Reference)
	}
	// The question row: the same map, with its digits.
	if len(f.store.updateCalled) != 1 || len(f.store.createCalled) != 0 {
		t.Fatalf("writes: %d updates, %d creates", len(f.store.updateCalled), len(f.store.createCalled))
	}
	row, _ := f.store.updateCalled[0].updates["message"].([]byte)
	if !bytes.Contains(row, []byte(`"param":9007199254740993`)) || !bytes.Contains(row, []byte(`"id":"`+frame.MessageID+`"`)) {
		t.Errorf("question row %s", row)
	}
	encoded, err := frame.Encode()
	if err != nil {
		t.Fatal(err)
	}
	var keys map[string]json.RawMessage
	_ = json.Unmarshal(encoded, &keys)
	if _, ok := keys["documents"]; ok || len(keys) != 12 {
		t.Errorf("frame keys %v", keys)
	}
}

// B-P10: a new session is created after Register and before the question,
// then the frame goes out with the new id and a message ending with the
// question; the delegation is released after the stream.
func TestForkTurnOrder(t *testing.T) {
	f := newForkFixture(t, forkDialog(), []route.Knowledgebase{forkRow("kb-fork", "tenant-1", true, "{}")}, true)
	_, err := f.run(t, forkBodyNew, true, false)
	f.assertServed(t, err, nil, false)
	if want := []string{"register", "create", "update", "stream", "release"}; strings.Join(f.log, ",") != strings.Join(want, ",") {
		t.Fatalf("order %v, want %v", f.log, want)
	}
	created := f.store.createCalled[0]
	frame := f.ans.frames[0]
	if frame.SessionID != created.ID || frame.Conversation.ID != created.ID || created.ID == "" || frame.Conversation.Name != "New session" {
		t.Errorf("frame session %q / %q, created %q", frame.SessionID, frame.Conversation.Name, created.ID)
	}
	messages := decodeFrameMessage(t, frame)
	if len(messages) != 2 || messages[0]["role"] != "assistant" || messages[1]["role"] != "user" || messages[1]["content"] != "hi" || messages[1]["id"] != frame.MessageID {
		t.Errorf("frame message %s", frame.Conversation.Message)
	}
	if f.store.updateCalled[0].id != created.ID {
		t.Errorf("question written to %q, want %q", f.store.updateCalled[0].id, created.ID)
	}
	if len(f.reg.released) != 1 || f.reg.released[0] != "token-1" {
		t.Errorf("released %v", f.reg.released)
	}
}

// B-P10b: a Register failure leaves no session row and no question behind.
func TestForkTurnRegisterFailureWritesNothing(t *testing.T) {
	for _, body := range []string{forkBodyNew, forkBodyExisting} {
		f := newForkFixture(t, forkDialog(), []route.Knowledgebase{forkRow("kb-fork", "tenant-1", true, "{}")}, true)
		f.reg.err = errors.New("tenant ids unsorted")
		_, err := f.run(t, body, true, false)
		var lab *forkanswer.LabError
		if !errors.As(err, &lab) || lab.Refusal || lab.Code != forkanswer.FailDelegation || lab.Error() != "lab failure delegation: the read delegation could not be registered" {
			t.Fatalf("error %v, want the delegation failure", err)
		}
		f.assertNoWrite(t)
	}
}

// B-P11, B-P12, B-P13: the delegation is dataset-scoped (Documents nil, even
// with doc_ids in the body and the message), carries the sorted distinct
// tenants, the datasets in dialog order, the vision flags from the fork
// parser_config, and the deadline now + timeout + the write margin; the
// stream context ends at now + timeout; the frame rows carry the fork
// parser_config in dialog order. P-RC267 U5 (P4): each delegated dataset and
// its frame row carry that row's vision generation.
func TestForkTurnDelegation(t *testing.T) {
	dialog := forkDialog()
	dialog.KBIDs = entity.JSONSlice{"kb-b", "kb-a", "kb-b"}
	rows := []route.Knowledgebase{ // primary-key order, as the store answers
		forkRow("kb-a", "tenant-2", true, `{"enable_vision_rag": true, "visual_graph_enabled": true, "pages": [[1, 1000000]]}`),
		forkRow("kb-b", "tenant-1", true, `{"enable_vision_rag": false}`),
	}
	rows[0].VisionGeneration, rows[1].VisionGeneration = 17, 3
	f := newForkFixture(t, dialog, rows, true)
	f.svc.forkAnswer.Now = func() time.Time { return forkNow }
	body := `{"chat_id":"dialog-fork","session_id":"session-1","doc_ids":"doc-1,doc-2","messages":[{"role":"user","content":"hi","doc_ids":["doc-1"]}]}`
	if _, err := f.run(t, body, true, false); err == nil {
		t.Fatal("no error")
	}
	if len(f.reg.registered) != 1 {
		t.Fatalf("registered %v", f.reg.registered)
	}
	d := f.reg.registered[0]
	if d.UserID != "user-1" || strings.Join(d.TenantIDs, ",") != "tenant-1,tenant-2" || d.Documents != nil || !d.Vision || !d.VisualGraph {
		t.Errorf("delegation %+v", d)
	}
	if len(d.Datasets) != 2 || d.Datasets[0] != (forkquery.Dataset{ID: "kb-b", TenantID: "tenant-1", VisionGeneration: 3}) ||
		d.Datasets[1] != (forkquery.Dataset{ID: "kb-a", TenantID: "tenant-2", VisionGeneration: 17}) {
		t.Errorf("datasets %+v", d.Datasets)
	}
	if want := forkNow.Add(900 * time.Second).Add(route.WriteMargin); !d.Deadline.Equal(want) {
		t.Errorf("deadline %v, want %v", d.Deadline, want)
	}
	// inv-199a: the stream context ends by a named cause only, never by a deadline of its own.
	if len(f.ans.deadlines) != 1 || f.ans.deadlines[0] {
		t.Errorf("stream context deadlines %v, want none", f.ans.deadlines)
	}
	frame := f.ans.frames[0]
	if strings.Join(frame.TenantIDs, ",") != "tenant-1,tenant-2" || len(frame.KBs) != 2 || frame.KBs[0].ID != "kb-b" || frame.KBs[1].ID != "kb-a" ||
		frame.KBs[1].TenantID != "tenant-2" || !sameJSON(t, frame.KBs[1].ParserConfig, rows[0].ParserConfig) || !sameJSON(t, frame.KBs[0].ParserConfig, rows[1].ParserConfig) {
		t.Errorf("frame kbs %+v", frame.KBs)
	}
	for i, ds := range d.Datasets {
		if frame.KBs[i].ID != ds.ID || frame.KBs[i].VisionGeneration != ds.VisionGeneration {
			t.Errorf("frame row %s at %d, delegated %s at %d", frame.KBs[i].ID, frame.KBs[i].VisionGeneration, ds.ID, ds.VisionGeneration)
		}
	}
	// A vision-free set admits neither vision nor the visual graph.
	f = newForkFixture(t, dialog, []route.Knowledgebase{forkRow("kb-a", "tenant-2", true, `{"visual_graph_enabled": true}`), forkRow("kb-b", "tenant-1", true, `{}`)}, true)
	_, _ = f.run(t, body, true, false)
	if d := f.reg.registered[0]; d.Vision || d.VisualGraph {
		t.Errorf("flags without enable_vision_rag: %+v", d)
	}
}

// The predicate without a reader and without a database errors by name
// (never a nil dereference), before any write.
func TestForkRouteWithoutDatabaseErrorsByName(t *testing.T) {
	previous := dao.DB
	dao.DB = nil
	t.Cleanup(func() { dao.DB = previous })
	f := newForkFixture(t, forkDialog(), nil, true)
	f.svc.forkKBs = nil
	_, err := f.run(t, forkBodyExisting, true, false)
	if err == nil || err.Error() != "fork chat: no database" {
		t.Fatalf("error %v", err)
	}
	f.assertNoWrite(t)
}

func forkChatDB(t *testing.T) *gorm.DB {
	t.Helper()
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{TranslateError: true})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.Chat{}, &entity.UserTenant{}, &entity.Knowledgebase{}, &entity.API4Conversation{},
		&entity.API4ConversationMessage{}); err != nil {
		t.Fatal(err)
	}
	valid := "1"
	// The chat's dataset, which rc3's dataset-access check (before the fork
	// guard) reads; user-1 is a member of its tenant.
	for _, row := range []any{
		forkDialog(),
		&entity.UserTenant{ID: "ut-1", UserID: "tenant-1", TenantID: "tenant-1", Role: "owner", Status: &valid},
		&entity.UserTenant{ID: "ut-2", UserID: "user-1", TenantID: "tenant-1", Role: "normal", Status: &valid},
		&entity.Knowledgebase{ID: "kb-fork", TenantID: "tenant-1", Name: "fork", EmbdID: "embd", Permission: string(entity.TenantPermissionTeam),
			CreatedBy: "tenant-1", ParserID: "naive", ParserConfig: entity.JSONMap{}, Status: &valid},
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

// B-P14: /chatbots/:dialog_id/completions refuses with code 102 and the text
// before any SSE frame and before its session row and question (no
// conversation row, no message row).
func TestChatbotCompletionRefusesForkChatByName(t *testing.T) {
	db := forkChatDB(t)
	if err := db.AutoMigrate(&entity.ChatSession{}, &entity.ConversationMessage{}); err != nil {
		t.Fatal(err)
	}
	calls := 0
	svc := &BotService{chatDAO: dao.NewChatSessionDAO(), forkGuard: refusingChatGuard(&calls)}
	frames, code, err := svc.ChatbotCompletion(permission.WithIdentity(t.Context(), "tenant-1", "tenant-1"), "dialog-fork", ChatbotCompletionRequest{Question: "hi"})
	if frames != nil || code != common.CodeDataError || !errors.Is(err, dao.ErrForkChat) {
		t.Fatalf("frames %v code %d err %v, want code 102 and ErrForkChat before any frame", frames, code, err)
	}
	if calls != 1 {
		t.Errorf("guard calls %d", calls)
	}
	var sessions, messages int64
	db.Model(&entity.ChatSession{}).Count(&sessions)
	db.Model(&entity.ConversationMessage{}).Count(&messages)
	if sessions != 0 || messages != 0 {
		t.Errorf("%d chat session rows and %d message rows written before the refusal", sessions, messages)
	}
	// Without a guard the service refuses to serve, never skips.
	svc.forkGuard = nil
	if _, _, err := svc.ChatbotCompletion(permission.WithIdentity(t.Context(), "tenant-1", "tenant-1"), "dialog-fork", ChatbotCompletionRequest{Question: "hi"}); err == nil || err.Error() != "chat: fork guard is not configured" {
		t.Errorf("a bot service without a guard: %v", err)
	}
	// Control: an admitting guard lets the opening handshake write its
	// session row to the tables counted above.
	svc.forkGuard = admitAll
	if _, _, err := svc.ChatbotCompletion(permission.WithIdentity(t.Context(), "tenant-1", "tenant-1"), "dialog-fork", ChatbotCompletionRequest{}); err != nil {
		t.Fatalf("handshake with an admitting guard: %v", err)
	}
	db.Model(&entity.ChatSession{}).Count(&sessions)
	if sessions != 1 {
		t.Errorf("%d chat session rows after the admitted handshake; want 1", sessions)
	}
}

// B-P14: a channel completion of a dialog over fork datasets is refused by
// name before the channel session exists. Cells: fork mode on with a profile
// on the dialog's dataset (refused, no session row); on without a profile
// (served, so the refusal is the guard's, not an earlier check); off with a
// profile (served without a fork-table read, design §2 row 3).
func TestChannelCompletionRefusesForkChatBeforeTheSession(t *testing.T) {
	for _, tc := range []struct {
		name          string
		forkMode      bool
		profile       bool
		wantRefusal   bool
		forbidForkSQL bool
	}{
		{name: "fork mode on, fork dataset", forkMode: true, profile: true, wantRefusal: true},
		{name: "fork mode on, upstream dataset", forkMode: true},
		{name: "fork mode off, fork dataset", profile: true, forbidForkSQL: true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			db := setupChatChannelServiceTestDB(t)
			if err := db.AutoMigrate(&entity.ChatSession{}, &entity.ConversationMessage{}, &entity.ConversationReference{}); err != nil {
				t.Fatal(err)
			}
			dialog := createServiceTestDialog(t, db, "chat", "owner", "Chat")
			createServiceTestChannel(t, db, &entity.ChatChannel{
				ID: "channel", TenantID: "owner", Config: entity.JSONMap{}, Status: 1, ChatID: new("chat"),
			})
			if tc.profile {
				kbID, _ := dialog.KBIDs[0].(string)
				if err := db.Create(&entity.ForkDatasetProfile{KbID: kbID, Profile: entity.ForkProfileV1}).Error; err != nil {
					t.Fatal(err)
				}
			}
			if tc.forkMode {
				forkmodetest.On(t)
			} else {
				forkmodetest.Off(t)
			}
			if tc.forbidForkSQL {
				forkmodetest.ForbidForkTables(t, db)
			}
			_, sessionID, err := PrepareChatChannelCompletion(serviceTestContext(t, "owner", "owner"),
				ChatChannelExecutionContext{ChannelID: "channel", ChatID: "external"}, "chat", "hi", false)
			var sessions int64
			if countErr := db.Model(&entity.ChatSession{}).Count(&sessions).Error; countErr != nil {
				t.Fatal(countErr)
			}
			if tc.wantRefusal {
				var coded *common.CodedError
				if !errors.Is(err, dao.ErrForkChat) || !errors.As(err, &coded) || coded.Code != common.CodeDataError {
					t.Fatalf("err = %v; want the code-102 ErrForkChat refusal", err)
				}
				if sessionID != "" || sessions != 0 {
					t.Fatalf("session %q and %d session rows written before the refusal", sessionID, sessions)
				}
				return
			}
			if err != nil || sessionID == "" || sessions != 1 {
				t.Fatalf("session %q, %d rows, err %v; want the channel session served", sessionID, sessions, err)
			}
		})
	}
}

// B-P15: /openai/:chat_id/chat/completions, stream and non-stream: the
// pre-stream JSON envelope HTTP 200 code 102 with the text (no SSE event),
// from the pipeline's backstop guard (the route writes nothing first).
func TestOpenAIChatCompletionsRefusesForkChatByName(t *testing.T) {
	forkChatDB(t)
	gin.SetMode(gin.TestMode)
	for _, stream := range []bool{true, false} {
		calls := 0
		svc := &OpenAIChatService{chatSvc: NewChatService(),
			pipeline: &ChatPipelineService{forkGuard: refusingChatGuard(&calls)}}
		w := httptest.NewRecorder()
		c, _ := gin.CreateTestContext(w)
		body := `{"model":"model","messages":[{"role":"user","content":"hi"}],"stream":` + map[bool]string{true: "true", false: "false"}[stream] + `}`
		c.Request = httptest.NewRequest(http.MethodPost, "/api/v1/openai/dialog-fork/chat/completions", strings.NewReader(body))
		c.Request.Header.Set("Content-Type", "application/json")
		c.Request = c.Request.WithContext(permission.WithIdentity(c.Request.Context(), "tenant-1", "tenant-1"))
		svc.OpenAIChatCompletions(c, "dialog-fork", []byte(body))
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
