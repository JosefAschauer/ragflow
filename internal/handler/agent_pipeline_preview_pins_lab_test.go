package handler

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"sync/atomic"
	"testing"

	"github.com/alicebob/miniredis/v2"
	"github.com/gin-gonic/gin"
	goredis "github.com/redis/go-redis/v9"
	"gorm.io/gorm"

	"ragflow/internal/agent/canvas"
	"ragflow/internal/agent/runlog"
	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/kvrocks"
	"ragflow/internal/entity"
	pipelinepkg "ragflow/internal/ingestion/pipeline"
	"ragflow/internal/ingestion/task"
	"ragflow/internal/license"
	"ragflow/internal/permission"
	"ragflow/internal/permission/testsupport"
	"ragflow/internal/service"
)

// mixedCanvas is an agent canvas holding an ingestion component.
func mixedCanvas(id string) *entity.UserCanvas {
	return &entity.UserCanvas{ID: id, UserID: "u-1", CanvasCategory: "agent_canvas", DSL: entity.JSONMap{
		"components": map[string]any{"parser": map[string]any{"obj": map[string]any{"component_name": "Parser"}}},
	}}
}

// builtinPipelineID returns an id of the built-in pipeline registry.
func builtinPipelineID(t *testing.T) string {
	t.Helper()
	registry, err := pipelinepkg.DefaultRegistry()
	if err != nil || len(registry.Refs()) == 0 {
		t.Fatalf("built-in pipeline registry: %v", err)
	}
	return registry.Refs()[0]
}

// countingLoader records whether the canvas loader was consulted.
type countingLoader struct {
	fakeCanvasLoader
	loads atomic.Int32
}

func (l *countingLoader) LoadCanvasByID(ctx context.Context, id string) (*entity.UserCanvas, error) {
	l.loads.Add(1)
	return l.fakeCanvasLoader.LoadCanvasByID(ctx, id)
}

// recordingFileService records the download id and the user it saw in ctx.
type recordingFileService struct {
	fakeAgentFileService
	gotID     string
	gotUser   string
	downloads atomic.Int32
}

func (f *recordingFileService) DownloadAgentFile(ctx context.Context, id string) ([]byte, error) {
	f.downloads.Add(1)
	f.gotID = id
	f.gotUser = permission.UserIDFromContext(ctx)
	if f.gotUser == "" {
		return nil, permission.ErrUnauthenticated
	}
	return f.fakeAgentFileService.DownloadAgentFile(ctx, id)
}

func previewHandler(loader canvasLoader, files agentFileService, runner chatAgentService) (*AgentHandler, *atomic.Int32) {
	var execCalls atomic.Int32
	h := &AgentHandler{loader: loader, fileService: files, chatRunner: runner}
	h.WithRedisStore(&capturedStore{})
	h.WithNewExecutor(func(*task.TaskContext, string, int) (debugExecutor, error) {
		execCalls.Add(1)
		return &fakeDebugExecutor{result: previewResult("", []map[string]any{{"text": "dbg-chunk"}})}, nil
	})
	return h, &execCalls
}

func decodePreviewEnvelope(t *testing.T, body []byte) (int, string, map[string]any) {
	t.Helper()
	var resp struct {
		Code    int            `json:"code"`
		Message string         `json:"message"`
		Data    map[string]any `json:"data"`
	}
	if err := json.Unmarshal(body, &resp); err != nil {
		t.Fatalf("decode response: %v (body=%s)", err, body)
	}
	return resp.Code, resp.Message, resp.Data
}

// TestAgentChatCompletions_PreviewRouteByCanvasKind pins P-H1: the preview
// runs on a dataflow canvas only; a mixed canvas is refused by the lab (R3)
// without running; a built-in pipeline id keeps the stub refusal (R4) without
// touching the loader or the executor; an agent canvas reaches the agent run.
func TestAgentChatCompletions_PreviewRouteByCanvasKind(t *testing.T) {
	const fileBody = `{"agent_id":"c1","query":"hi","stream":false,"files":[[{"id":"f1","name":"doc.txt"}]]}`

	t.Run("agent", func(t *testing.T) {
		runner := &stubChatRunner{events: []canvas.RunEvent{{Type: "done"}}}
		agent := &entity.UserCanvas{ID: "c1", CanvasCategory: "agent_canvas", DSL: entity.JSONMap{"components": map[string]any{}}}
		h, execCalls := previewHandler(&fakeCanvasLoader{canvas: agent}, &fakeAgentFileService{blob: []byte("x")}, runner)
		c, _ := webhookCtx("POST", "/api/v1/agents/chat/completions", fileBody, "application/json")
		h.AgentChatCompletions(c)
		if runner.sessionID == "" {
			t.Fatal("agent canvas did not reach the agent run path")
		}
		if execCalls.Load() != 0 {
			t.Fatal("agent canvas invoked the preview executor")
		}
	})

	t.Run("dataflow", func(t *testing.T) {
		h, execCalls := previewHandler(&fakeCanvasLoader{canvas: dataflowCanvas("c1", "u-1")}, &fakeAgentFileService{blob: []byte("x")}, &stubChatRunner{})
		c, w := webhookCtx("POST", "/api/v1/agents/chat/completions", fileBody, "application/json")
		h.AgentChatCompletions(c)
		code, _, data := decodePreviewEnvelope(t, w.Body.Bytes())
		if w.Code != http.StatusOK || code != int(common.CodeSuccess) || data["message_id"] == "" || execCalls.Load() != 1 {
			t.Fatalf("dataflow preview: status=%d code=%d data=%v exec=%d", w.Code, code, data, execCalls.Load())
		}
		chunks, _ := data["chunks"].([]any)
		if len(chunks) != 1 {
			t.Fatalf("dataflow preview chunks = %v", data["chunks"])
		}
	})

	t.Run("mixed", func(t *testing.T) {
		fs := &recordingFileService{fakeAgentFileService: fakeAgentFileService{blob: []byte("x")}}
		h, execCalls := previewHandler(&fakeCanvasLoader{canvas: mixedCanvas("c1")}, fs, &stubChatRunner{})
		c, w := webhookCtx("POST", "/api/v1/agents/chat/completions", fileBody, "application/json")
		h.AgentChatCompletions(c)
		code, msg, _ := decodePreviewEnvelope(t, w.Body.Bytes())
		if w.Code != http.StatusForbidden || code != int(common.CodeForbidden) {
			t.Fatalf("mixed canvas: status=%d code=%d, want 403/%d", w.Code, code, common.CodeForbidden)
		}
		// R3 refuses before the upload is read: no download for a refused run.
		if n := fs.downloads.Load(); n != 0 {
			t.Fatalf("mixed canvas downloaded the upload %d time(s) before the R3 refusal", n)
		}
		if msg == license.ErrFeatureDisabled.Error() {
			t.Fatalf("mixed canvas answered the stub refusal, want the lab R3 refusal: %q", msg)
		}
		if execCalls.Load() != 0 {
			t.Fatal("mixed canvas invoked the preview executor")
		}
	})

	t.Run("builtin", func(t *testing.T) {
		id := builtinPipelineID(t)
		loader := &countingLoader{fakeCanvasLoader: fakeCanvasLoader{canvas: dataflowCanvas(id, "u-1")}}
		h, execCalls := previewHandler(loader, &fakeAgentFileService{blob: []byte("x")}, &stubChatRunner{})
		body := strings.Replace(fileBody, `"agent_id":"c1"`, `"agent_id":"`+id+`"`, 1)
		c, w := webhookCtx("POST", "/api/v1/agents/chat/completions", body, "application/json")
		h.AgentChatCompletions(c)
		code, msg, _ := decodePreviewEnvelope(t, w.Body.Bytes())
		if w.Code != http.StatusForbidden || code != int(common.CodeForbidden) {
			t.Fatalf("built-in pipeline: status=%d code=%d, want 403", w.Code, code)
		}
		if msg != license.ErrFeatureDisabled.Error() {
			t.Fatalf("built-in pipeline message = %q, want the stub refusal %q", msg, license.ErrFeatureDisabled.Error())
		}
		if execCalls.Load() != 0 || loader.loads.Load() != 0 {
			t.Fatalf("built-in pipeline reached the lab: exec=%d loads=%d", execCalls.Load(), loader.loads.Load())
		}
	})
}

// TestAgentChatCompletions_PreviewFileExtraction pins P-H6: both wire shapes
// of `files` yield the first file's id and name, the downloader sees the user
// in ctx, and a run with no file or an empty download answers CodeDataError
// without invoking the executor.
func TestAgentChatCompletions_PreviewFileExtraction(t *testing.T) {
	for name, files := range map[string]string{
		"2d":   `[[{"id":"f1","name":"doc.txt"},{"id":"f2","name":"other.txt"}]]`,
		"flat": `[{"id":"f1","name":"doc.txt"},{"id":"f2","name":"other.txt"}]`,
	} {
		t.Run(name, func(t *testing.T) {
			fs := &recordingFileService{fakeAgentFileService: fakeAgentFileService{blob: []byte("bytes")}}
			h, execCalls := previewHandler(&fakeCanvasLoader{canvas: dataflowCanvas("c1", "u-1")}, fs, &stubChatRunner{})
			var gotName string
			h.WithNewExecutor(func(taskCtx *task.TaskContext, _ string, _ int) (debugExecutor, error) {
				execCalls.Add(1)
				gotName = *taskCtx.Doc.Name
				return &fakeDebugExecutor{result: previewResult("", nil)}, nil
			})
			c, w := webhookCtx("POST", "/api/v1/agents/chat/completions", `{"agent_id":"c1","files":`+files+`}`, "application/json")
			h.AgentChatCompletions(c)
			code, _, _ := decodePreviewEnvelope(t, w.Body.Bytes())
			if code != int(common.CodeSuccess) || execCalls.Load() != 1 {
				t.Fatalf("code=%d exec=%d body=%s", code, execCalls.Load(), w.Body.String())
			}
			if fs.gotID != "f1" || fs.gotUser != "u-1" || gotName != "doc.txt" {
				t.Fatalf("download id=%q user=%q name=%q, want f1/u-1/doc.txt", fs.gotID, fs.gotUser, gotName)
			}
		})
	}

	for name, tc := range map[string]struct {
		files string
		blob  []byte
	}{
		"no file":        {files: `[]`, blob: []byte("bytes")},
		"empty download": {files: `[{"id":"f1","name":"doc.txt"}]`, blob: nil},
	} {
		t.Run(name, func(t *testing.T) {
			fs := &recordingFileService{fakeAgentFileService: fakeAgentFileService{blob: tc.blob}}
			h, execCalls := previewHandler(&fakeCanvasLoader{canvas: dataflowCanvas("c1", "u-1")}, fs, &stubChatRunner{})
			c, w := webhookCtx("POST", "/api/v1/agents/chat/completions", `{"agent_id":"c1","files":`+tc.files+`}`, "application/json")
			h.AgentChatCompletions(c)
			code, _, _ := decodePreviewEnvelope(t, w.Body.Bytes())
			if code != int(common.CodeDataError) || execCalls.Load() != 0 {
				t.Fatalf("code=%d exec=%d, want %d and no run (body=%s)", code, execCalls.Load(), common.CodeDataError, w.Body.String())
			}
		})
	}
}

// TestFeatureDisabledResponses_DebugParse is the "debug parse" case of
// TestFeatureDisabledResponses: a wrapped feature-disabled error from a
// preview run answers HTTP 403 with CodeForbidden and the cause text.
func TestFeatureDisabledResponses_DebugParse(t *testing.T) {
	cause := fmt.Errorf("WPS is not enabled: %w", license.ErrFeatureDisabled)
	recorder := httptest.NewRecorder()
	c, _ := gin.CreateTestContext(recorder)
	c.Request = httptest.NewRequest(http.MethodPost, "/parse", nil)
	labRespondWithDebugResult(c, nil, fmt.Errorf("parse upload: %w", cause))
	if recorder.Code != http.StatusForbidden {
		t.Fatalf("status=%d body=%s", recorder.Code, recorder.Body.String())
	}
	code, msg, _ := decodePreviewEnvelope(t, recorder.Body.Bytes())
	if code != int(common.CodeForbidden) || !strings.Contains(msg, "WPS is not enabled") {
		t.Fatalf("code=%d message=%q", code, msg)
	}
}

// TestGetAgentLogs_PreviewGateByCanvasKind pins P-H2: the logs route opens for
// every canvas row (agent, dataflow, mixed) and merges the separate result
// payload into END for a pipeline canvas; a built-in pipeline id answers 403.
func TestGetAgentLogs_PreviewGateByCanvasKind(t *testing.T) {
	gin.SetMode(gin.TestMode)
	ctx := t.Context()
	db := setupHandlerAgentsTestDB(t)
	orig := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = orig })
	if err := testsupport.PrepareEnterprisePermissionFixture(db, "u1", "u1"); err != nil {
		t.Fatalf("permission fixture: %v", err)
	}
	ctx = permission.WithIdentity(ctx, "u1", "u1")
	db.Create(&entity.UserCanvas{ID: "agent", UserID: "u1", Title: sptr("A"), CanvasCategory: "agent_canvas", DSL: entity.JSONMap{"components": map[string]any{}}})
	db.Create(&entity.UserCanvas{ID: "flow", UserID: "u1", Title: sptr("F"), CanvasCategory: "dataflow_canvas", DSL: entity.JSONMap{"components": map[string]any{}}})
	mixed := mixedCanvas("mixed")
	mixed.UserID, mixed.Title = "u1", sptr("M")
	db.Create(mixed)

	mr, err := miniredis.Run()
	if err != nil {
		t.Fatalf("miniredis: %v", err)
	}
	t.Cleanup(mr.Close)
	rdb := goredis.NewClient(&goredis.Options{Addr: mr.Addr()})
	t.Cleanup(func() { _ = rdb.Close() })
	timeline := `[{"component_id":"File","trace":[{"progress":1,"message":"File Done"}]},` +
		`{"component_id":"END","trace":[{"progress":1,"message":"Debug run completed"}]}]`
	result := `{"message":"{\"merged\":true}"}`
	for _, id := range []string{"agent", "flow", "mixed"} {
		rdb.Set(ctx, runlog.Key(id, "m1"), timeline, 0)
		rdb.Set(ctx, task.DebugResultKey(id, "m1"), result, 0)
	}

	h := NewAgentHandler(ctx, service.NewAgentService(), nil).
		WithRedisGetter(func(_ context.Context, key string) (string, error) { return rdb.Get(ctx, key).Result() })
	run := func(canvasID string) (*httptest.ResponseRecorder, string) {
		w := httptest.NewRecorder()
		c, _ := gin.CreateTestContext(w)
		c.Request = httptest.NewRequest("GET", "/api/v1/agents/"+canvasID+"/logs/m1", nil).WithContext(ctx)
		c.Set("user", &entity.User{ID: "u1"})
		c.Params = gin.Params{{Key: "canvas_id", Value: canvasID}, {Key: "message_id", Value: "m1"}}
		h.GetAgentLogs(c)
		var resp struct {
			Code int              `json:"code"`
			Data []map[string]any `json:"data"`
		}
		_ = json.Unmarshal(w.Body.Bytes(), &resp)
		endMsg := ""
		if n := len(resp.Data); n > 0 {
			if tr, _ := resp.Data[n-1]["trace"].([]any); len(tr) > 0 {
				endMsg, _ = tr[0].(map[string]any)["message"].(string)
			}
		}
		if resp.Code != int(common.CodeSuccess) {
			return w, ""
		}
		return w, endMsg
	}

	for id, wantEnd := range map[string]string{
		"agent": "Debug run completed",
		"flow":  `{"merged":true}`,
		"mixed": `{"merged":true}`,
	} {
		w, endMsg := run(id)
		if w.Code != http.StatusOK || endMsg != wantEnd {
			t.Errorf("%s: status=%d END message=%q, want %q (body=%s)", id, w.Code, endMsg, wantEnd, w.Body.String())
		}
	}
	if w, _ := run(builtinPipelineID(t)); w.Code != http.StatusForbidden {
		t.Errorf("built-in pipeline logs: status=%d, want 403 (body=%s)", w.Code, w.Body.String())
	}
}

// TestDebugComponent_PreviewGateOpen pins P-H3: component debug on a dataflow
// or mixed canvas passes the preview gate to the next step, the component
// lookup, which answers CodeDataError "component not found: missing".
func TestDebugComponent_PreviewGateOpen(t *testing.T) {
	for name, cv := range map[string]*entity.UserCanvas{
		"agent":    {ID: "c1", CanvasCategory: "agent_canvas", DSL: entity.JSONMap{"components": map[string]any{}}},
		"dataflow": dataflowCanvas("c1", "u-1"),
		"mixed":    mixedCanvas("c1"),
	} {
		t.Run(name, func(t *testing.T) {
			h := &AgentHandler{loader: &fakeCanvasLoader{canvas: cv}}
			c, w := webhookCtx("POST", "/api/v1/agents/c1/components/missing/debug", `{"params":{}}`, "application/json")
			c.Params = append(c.Params, gin.Param{Key: "component_id", Value: "missing"})
			h.DebugComponent(c)
			code, msg, _ := decodePreviewEnvelope(t, w.Body.Bytes())
			if code != int(common.CodeDataError) || msg != "component not found: missing" {
				t.Fatalf("component debug: status=%d code=%d message=%q, want the component lookup's CodeDataError %q", w.Code, code, msg, "component not found: missing")
			}
		})
	}
}

// sentinelEngine and sentinelMQ give labPreviewDeps distinguishable values.
type sentinelEngine struct {
	engine.DocEngine
	id int
}

type sentinelMQ struct {
	engine.MessageQueue
	id int
}

// TestLabPreviewDeps_BuildsFullBundle pins P-H5: the default preview executor
// gets all four dependencies, each from its own getter, and the factory passes
// that bundle.
func TestLabPreviewDeps_BuildsFullBundle(t *testing.T) {
	eng, db, mq, kv := &sentinelEngine{id: 1}, &gorm.DB{}, &sentinelMQ{id: 2}, &kvrocks.Client{}
	prevE, prevD, prevM, prevK := labPreviewEngine, labPreviewDB, labPreviewMQ, labPreviewKV
	t.Cleanup(func() { labPreviewEngine, labPreviewDB, labPreviewMQ, labPreviewKV = prevE, prevD, prevM, prevK })
	labPreviewEngine = func() engine.DocEngine { return eng }
	labPreviewDB = func() *gorm.DB { return db }
	labPreviewMQ = func() engine.MessageQueue { return mq }
	labPreviewKV = func() *kvrocks.Client { return kv }

	deps := labPreviewDeps()
	if deps.Engine != engine.DocEngine(eng) || deps.DB != db || deps.MQ != engine.MessageQueue(mq) || deps.KV != kv {
		t.Fatalf("labPreviewDeps = %+v, want the four sentinels in their own fields", deps)
	}

	src, err := os.ReadFile("agent_pipeline_preview_lab.go")
	if err != nil {
		t.Fatalf("read factory source: %v", err)
	}
	if !strings.Contains(string(src), "task.NewPipelineExecutor(taskCtx, canvasID, docBulkSize, labPreviewDeps())") {
		t.Fatal("the default preview factory must build its executor over labPreviewDeps()")
	}
}
