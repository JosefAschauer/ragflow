//go:build integration

package handler

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"reflect"
	"regexp"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/permission"
	"ragflow/internal/service/chunk"

	"github.com/gin-gonic/gin"
	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// RC-736 handler pins on the real router and the lab's qdrant-go: the HTTP
// handler, the service, the router and the bounded engine are real; only the
// database is SQLite and Qdrant holds the rows the test seeds in throwaway
// collections under tenant u7it<run>.... The endpoint and the run id come from
// the gate's runner (U7IT_QDRANT_URL, U7IT_RUN): a private container address,
// never localhost:6333 (production's Qdrant).

var rc736HandlerRun = regexp.MustCompile(`^[a-z0-9]{8,24}$`)

type rc736HandlerEnv struct {
	t        *testing.T
	endpoint string
	tenant   string
	dataset  string
	userID   string
}

func newRC736HandlerEnv(t *testing.T, suffix string) *rc736HandlerEnv {
	t.Helper()
	endpoint, run := os.Getenv("U7IT_QDRANT_URL"), os.Getenv("U7IT_RUN")
	if endpoint == "" && run == "" {
		t.Skip("U7IT_QDRANT_URL and U7IT_RUN are unset (the lab qdrant-go runner sets them)")
	}
	if !rc736HandlerRun.MatchString(run) {
		t.Fatalf("refusing run id %q", run)
	}
	u, err := url.Parse(endpoint)
	if err != nil || u.Scheme != "http" || u.Port() != "6333" {
		t.Fatalf("refusing qdrant endpoint %q", endpoint)
	}
	if ip := net.ParseIP(u.Hostname()); ip == nil || ip.To4() == nil || ip.IsLoopback() || !ip.IsPrivate() {
		t.Fatalf("refusing qdrant endpoint %q: not a private IPv4 container address", endpoint)
	}
	forkmodetest.On(t)
	env := &rc736HandlerEnv{t: t, endpoint: endpoint, tenant: "u7it" + run + suffix, dataset: "kb-" + suffix, userID: "user-" + suffix}
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{TranslateError: true})
	if err != nil {
		t.Fatal(err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	sqlDB.SetMaxOpenConns(1)
	if err := db.AutoMigrate(&entity.UserTenant{}, &entity.Knowledgebase{}, &entity.Document{}, &entity.Task{},
		&entity.IngestionTask{}, &entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	original := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = original })
	active := string(entity.StatusValid)
	member := "1"
	for _, row := range []any{
		&entity.UserTenant{ID: "ut-" + suffix, UserID: env.userID, TenantID: env.tenant, Role: "owner", InvitedBy: env.userID, Status: &member},
		&entity.Knowledgebase{ID: env.dataset, UserID: env.userID, TenantID: env.tenant, Name: env.dataset, EmbdID: "embedding-model",
			Permission: string(entity.TenantPermissionTeam), CreatedBy: env.userID, ParserConfig: entity.JSONMap{}, Status: &active},
		&entity.ForkDatasetProfile{KbID: env.dataset, Profile: entity.ForkProfileV1},
		&entity.Document{ID: "doc-" + suffix, KbID: env.dataset, UserID: env.userID, ParserID: string(entity.ParserTypeNaive),
			ParserConfig: entity.JSONMap{}, SourceType: string(entity.FileSourceLocal), Type: "txt", CreatedBy: env.userID,
			Suffix: ".txt", Status: &active},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	eng, err := engine.NewQdrantEngineForIntegration(endpoint, func() *gorm.DB { return db })
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(engine.InstallForIntegration(eng))
	return env
}

func (e *rc736HandlerEnv) raw(method, path string, body any) (int, []byte) {
	e.t.Helper()
	var data []byte
	if body != nil {
		var err error
		if data, err = json.Marshal(body); err != nil {
			e.t.Fatal(err)
		}
	}
	req, err := http.NewRequestWithContext(context.Background(), method, e.endpoint+path, bytes.NewReader(data))
	if err != nil {
		e.t.Fatal(err)
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := (&http.Client{Timeout: 30 * time.Second}).Do(req)
	if err != nil {
		e.t.Fatal(err)
	}
	defer resp.Body.Close()
	out, err := io.ReadAll(resp.Body)
	if err != nil {
		e.t.Fatal(err)
	}
	return resp.StatusCode, out
}

// textCollection creates the tenant text collection and drops it in the cleanup.
func (e *rc736HandlerEnv) textCollection(rows ...map[string]any) {
	e.t.Helper()
	name := "ragflow_" + e.tenant
	drop := func() {
		if code, body := e.raw(http.MethodDelete, "/collections/"+name, nil); code/100 != 2 && code != http.StatusNotFound {
			e.t.Errorf("drop %s = %d %s", name, code, body)
		}
	}
	drop()
	if code, body := e.raw(http.MethodPut, "/collections/"+name, map[string]any{"vectors": map[string]any{"dense": map[string]any{"size": 2, "distance": "Cosine"}}}); code/100 != 2 {
		e.t.Fatalf("create %s = %d %s", name, code, body)
	}
	e.t.Cleanup(drop)
	points := make([]any, len(rows))
	for i, row := range rows {
		points[i] = map[string]any{"id": i + 1, "vector": map[string]any{"dense": []float64{0.1, 0.2}}, "payload": row}
	}
	if code, body := e.raw(http.MethodPut, "/collections/"+name+"/points?wait=true", map[string]any{"points": points}); code/100 != 2 {
		e.t.Fatalf("upsert %s = %d %s", name, code, body)
	}
}

func (e *rc736HandlerEnv) row(id string, extra map[string]any) map[string]any {
	row := map[string]any{"kb_id": e.dataset, "doc_id": "doc-" + e.dataset[3:], "id": id, "content_with_weight": "text " + id}
	for k, v := range extra {
		row[k] = v
	}
	return row
}

// get serves GET path through the real ChunkHandler over the real service.
func (e *rc736HandlerEnv) get(path string) (int, map[string]any) {
	e.t.Helper()
	h := &ChunkHandler{chunkService: chunk.NewChunkService(), dispatchAsync: inlineChunkDispatch}
	gin.SetMode(gin.TestMode)
	r := gin.New()
	r.Use(func(c *gin.Context) {
		c.Request = c.Request.WithContext(permission.WithIdentity(c.Request.Context(), e.userID, e.tenant))
	})
	r.GET("/api/v1/datasets/:dataset_id/documents/:document_id/chunks", h.ListChunks)
	w := httptest.NewRecorder()
	r.ServeHTTP(w, httptest.NewRequest(http.MethodGet, path, nil))
	var payload map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &payload); err != nil {
		e.t.Fatalf("response %q: %v", w.Body.String(), err)
	}
	return w.Code, payload
}

// H1: the chunk page of a seeded fork document through the HTTP handler: the
// rows of L1 in the list order, formatted by the list's own mapping.
func TestRC736H1_ChunkPageOfAForkDocument(t *testing.T) {
	e := newRC736HandlerEnv(t, "h1")
	e.textCollection(
		e.row("compile", map[string]any{"compile_kwd": "wiki", "chunk_order_int": 1}),
		e.row("group", map[string]any{"artifact_group_kind": "figure", "chunk_order_int": 2}),
		e.row("plain-b", map[string]any{"chunk_order_int": 6, "available_int": 1}),
		e.row("plain-a", map[string]any{"chunk_order_int": 5, "available_int": 0}),
		e.row("nav", map[string]any{"navigation_kind_kwd": "document_index", "chunk_order_int": 4, "available_int": 1}),
	)
	code, payload := e.get("/api/v1/datasets/" + e.dataset + "/documents/doc-" + e.dataset[3:] + "/chunks")
	if code != http.StatusOK || payload["code"] != float64(common.CodeSuccess) {
		t.Fatalf("HTTP %d %v", code, payload)
	}
	data, _ := payload["data"].(map[string]any)
	chunks, _ := data["chunks"].([]any)
	var ids []string
	available := map[string]any{}
	for _, item := range chunks {
		row, _ := item.(map[string]any)
		id, _ := row["id"].(string)
		ids = append(ids, id)
		available[id] = row["available"]
		if row["chunk_id"] != id || row["content"] != "text "+id || row["document_id"] != "doc-"+e.dataset[3:] || row["dataset_id"] != e.dataset {
			t.Errorf("row %v is not formatted as the list formats a row", row)
		}
	}
	if want := []string{"nav", "plain-a", "plain-b"}; !reflect.DeepEqual(ids, want) || data["total"] != float64(3) {
		t.Fatalf("ids %v total %v; want %v total 3", ids, data["total"], want)
	}
	if available["plain-a"] != false || available["plain-b"] != true {
		t.Errorf("available %v; want plain-a false and plain-b true", available)
	}
}

// L11: keywords on a fork document answer the coded data error through the
// handler, not a server error and not the plain list.
func TestRC736L11_KeywordsOnAForkDocument(t *testing.T) {
	e := newRC736HandlerEnv(t, "l11")
	e.textCollection(e.row("c1", map[string]any{"chunk_order_int": 1}))
	code, payload := e.get("/api/v1/datasets/" + e.dataset + "/documents/doc-" + e.dataset[3:] + "/chunks?keywords=invoice")
	want := "keyword search in the chunk list of fork dataset " + e.dataset + " is not available yet"
	if code != http.StatusOK || payload["code"] != float64(common.CodeDataError) || payload["message"] != want || payload["data"] != nil {
		t.Fatalf("HTTP %d %v; want 200, code %d, message %q and no data", code, payload, common.CodeDataError, want)
	}
}
