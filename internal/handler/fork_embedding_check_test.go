package handler

import (
	"encoding/json"
	"io"
	"math/big"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/gin-gonic/gin"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	dataset "ragflow/internal/service/dataset"
)

var jsonType = "application/json"

func forkCheck(t *testing.T, routes *fakeForkDatasetRoutes, body string, contentType *string) envelope {
	t.Helper()
	h := &DatasetsHandler{forkDatasetRoutes: routes}
	c, w := forkContext(http.MethodPost, "/api/v1/datasets/kb-1/embedding/check", []byte(body), contentType)
	c.Params = gin.Params{{Key: "dataset_id", Value: "kb-1"}}
	h.CheckEmbedding(c)
	return decodeEnvelope(t, w)
}

// R1, R2, R3: the fork route's reading of the body (dataset_api.py
// :1457-1461): no JSON body (no JSON content type), a falsy body or a falsy
// embd_id is "`embd_id` is required.";
// a body json.loads rejects, a truthy non-object body (req.get raises) and a
// truthy non-str embd_id (lab gap) are the route's except. None reaches
// check_embedding.
func TestForkCheckRouteReadsTheBodyAsTheFork(t *testing.T) {
	required := []string{"null", "{}", "[]", "0", "false", `""`, `{"embd_id":""}`, `{"embd_id":null}`, `{"embd_id":0}`,
		`{"embd_id":false}`, `{"embd_id":[]}`, `{"embd_id":{}}`, `{"check_num":3}`}
	// An empty body with a JSON content type is json.loads("") raising
	// (quart/wrappers/request.py get_json): the route's except.
	internal := []string{"", "{", `{"embd_id":"m"`, "[1]", `"abc"`, "5", "true", `{"embd_id":5}`, `{"embd_id":["m"]}`}
	routes := &fakeForkDatasetRoutes{mode: true}
	for _, body := range required {
		if e := forkCheck(t, routes, body, &jsonType); e.Code != common.CodeDataError || e.Message != "`embd_id` is required." {
			t.Errorf("%q: answer %+v", body, e)
		}
	}
	for _, body := range internal {
		if e := forkCheck(t, routes, body, &jsonType); e.Code != common.CodeDataError || e.Message != "Internal server error" {
			t.Errorf("%q: answer %+v", body, e)
		}
	}
	// get_json() is None without a JSON content type.
	text := "text/plain"
	if e := forkCheck(t, routes, `{"embd_id":"m"}`, &text); e.Message != "`embd_id` is required." {
		t.Errorf("text/plain: answer %+v", e)
	}
	for _, body := range []string{`{"embd_id":"m"}`, ""} {
		if e := forkCheck(t, routes, body, nil); e.Message != "`embd_id` is required." {
			t.Errorf("no content type, body %q: answer %+v", body, e)
		}
	}
	if len(routes.checks) != 0 {
		t.Fatalf("check_embedding ran %d times", len(routes.checks))
	}
}

// The route hands embd_id and check_num (its JSON value, present or not) to
// check_embedding with the path id as given, and answers as the route maps
// the result: data on success and not_effective, the message otherwise.
func TestForkCheckRouteHandsOverAndAnswers(t *testing.T) {
	data := json.RawMessage(`{"summary":{"avg_cos_sim":0.95},"results":[]}`)
	routes := &fakeForkDatasetRoutes{mode: true, checkAnswer: dataset.ForkCheckAnswer{Code: common.CodeSuccess, Data: data}}
	plusJSON := "application/vnd.api+json; charset=utf-8"
	e := forkCheck(t, routes, `{"embd_id":"m@i@p","check_num":12345678901234567890}`, &plusJSON)
	if e.Code != common.CodeSuccess || string(e.Data) != string(data) {
		t.Fatalf("success: %+v", e)
	}
	call := routes.checks[0]
	if n, ok := call.checkNum.(*big.Int); call.datasetID != "kb-1" || call.userID != "user-1" || call.embdID != "m@i@p" || !call.present ||
		!ok || n.String() != "12345678901234567890" {
		t.Fatalf("call %+v", call)
	}
	forkCheck(t, routes, `{"embd_id":"m@i@p"}`, &jsonType)
	if routes.checks[1].present {
		t.Fatal("absent check_num handed over as present")
	}
	routes.checkAnswer = dataset.ForkCheckAnswer{Code: common.CodeNotEffective, Message: "below 0.9", Data: data, NotEffective: true}
	if e := forkCheck(t, routes, `{"embd_id":"m"}`, &jsonType); e.Code != common.CodeNotEffective || e.Message != "below 0.9" || string(e.Data) != string(data) {
		t.Fatalf("not_effective: %+v", e)
	}
	routes.checkAnswer = dataset.ForkCheckAnswer{Code: common.CodeDataError, Message: "No embedded chunks are available to compare."}
	if e := forkCheck(t, routes, `{"embd_id":"m"}`, &jsonType); e.Code != common.CodeDataError || e.Message != routes.checkAnswer.Message || e.Data != nil {
		t.Fatalf("false: %+v", e)
	}
}

// D1: with the query workers configured, the check route and the fork PUT
// lift the server's ReadTimeout and WriteTimeout: a body delivered past the
// ReadTimeout is read, an answer past the WriteTimeout reaches the client, and
// the check's context ends at its budget.
func TestForkCheckRoutesOutliveTheServerDeadlines(t *testing.T) {
	gin.SetMode(gin.TestMode)
	routes := &fakeForkDatasetRoutes{mode: true, timeout: time.Minute, delay: 400 * time.Millisecond,
		checkAnswer: dataset.ForkCheckAnswer{Code: common.CodeSuccess, Data: json.RawMessage(`{}`)}, result: map[string]interface{}{"id": "kb-1"}}
	h := &DatasetsHandler{forkDatasetRoutes: routes}
	engine := gin.New()
	engine.Use(func(c *gin.Context) { c.Set("user", &entity.User{ID: "user-1"}) })
	engine.POST("/datasets/:dataset_id/embedding/check", h.CheckEmbedding)
	engine.PUT("/datasets/:dataset_id", h.UpdateDataset)
	server := httptest.NewUnstartedServer(engine)
	server.Config.ReadTimeout = 200 * time.Millisecond
	server.Config.WriteTimeout = 200 * time.Millisecond
	server.Start()
	t.Cleanup(server.Close)

	do := func(method, path, body string) (int, string) {
		t.Helper()
		reader, writer := io.Pipe()
		go func() {
			half := len(body) / 2
			_, _ = writer.Write([]byte(body[:half]))
			time.Sleep(300 * time.Millisecond)
			_, _ = writer.Write([]byte(body[half:]))
			_ = writer.Close()
		}()
		req, _ := http.NewRequest(method, server.URL+path, reader)
		req.Header.Set("Content-Type", "application/json")
		resp, err := server.Client().Do(req)
		if err != nil {
			t.Fatalf("%s %s: %v", method, path, err)
		}
		defer resp.Body.Close()
		raw, _ := io.ReadAll(resp.Body)
		return resp.StatusCode, string(raw)
	}
	before := time.Now()
	if status, body := do(http.MethodPost, "/datasets/kb-1/embedding/check", `{"embd_id":"m@i@p"}`); status != http.StatusOK || !strings.Contains(body, `"code":0`) {
		t.Fatalf("check: %d %s", status, body)
	}
	if d := routes.checks[0].deadline; d.Before(before.Add(time.Minute)) || d.After(time.Now().Add(time.Minute)) {
		t.Fatalf("check deadline %v is not the budget after the body read", d)
	}
	if status, body := do(http.MethodPut, "/datasets/kb-1", `{"embedding_model":"m@i@p"}`); status != http.StatusOK || !strings.Contains(body, `"code":0`) {
		t.Fatalf("PUT: %d %s", status, body)
	}

	// Without the query workers nothing is lifted: the server's WriteTimeout
	// cuts the slow answer.
	routes.timeout = 0
	req, _ := http.NewRequest(http.MethodPost, server.URL+"/datasets/kb-1/embedding/check", strings.NewReader(`{"embd_id":"m"}`))
	req.Header.Set("Content-Type", "application/json")
	if resp, err := server.Client().Do(req); err == nil {
		raw, _ := io.ReadAll(resp.Body)
		resp.Body.Close()
		if len(raw) > 0 {
			t.Fatalf("without the lift the answer reached the client: %s", raw)
		}
	}
}
