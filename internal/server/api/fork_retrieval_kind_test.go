package api

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine/kvrocks"
	"ragflow/internal/entity"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/handler"
	"ragflow/internal/router"
	"ragflow/internal/server"
	"ragflow/internal/service"

	"github.com/alicebob/miniredis/v2"
	"github.com/gin-gonic/gin"
	"github.com/glebarez/sqlite"
	"go.uber.org/zap"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

// Pins of the kind dispatch on /api/v1/retrieval (unit 7b design §3, §4 D1,
// D1b, D1c, D6, D10, D12, D15) over the real upstream identity resolution
// (upstreamRetrievalIdentity over a real UserService: SQLite, and the secret
// key in a miniredis Kvrocks), upstream's real AuthMiddleware and the real fork
// route handler. Upstream's retrieval is a recorder: the pins are about who
// serves the request, not what upstream answers.

const kindSecretPassword = "infini_rag_flow"

var (
	kindKvrocksOnce sync.Once
	kindKvrocksAddr string
	kindKvrocksErr  error
)

// kindSecretStore points the server configuration at a process-lifetime
// miniredis (kvrocks.Init runs once per process) and connects Kvrocks, where
// server.GetSecretKey creates and keeps the secret key.
func kindSecretStore(t *testing.T) {
	t.Helper()
	kindKvrocksOnce.Do(func() {
		mr, err := miniredis.Run()
		if err != nil {
			kindKvrocksErr = err
			return
		}
		mr.RequireAuth(kindSecretPassword)
		kindKvrocksAddr = mr.Addr()
	})
	if kindKvrocksErr != nil {
		t.Fatal(kindKvrocksErr)
	}
	configPath := filepath.Join(t.TempDir(), "service_conf.yaml")
	if err := os.WriteFile(configPath, []byte(fmt.Sprintf(
		"general:\n  cache_engine: kvrocks\nkvrocks:\n  db: 1\n  password: '%s'\n  host: '%s'\n",
		kindSecretPassword, kindKvrocksAddr)), 0o644); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(server.SaveConfig())
	if err := server.Init(configPath); err != nil {
		t.Fatal(err)
	}
	if err := kvrocks.Init(context.Background()); err != nil {
		t.Fatal(err)
	}
}

func kindSecret(ctx context.Context) (string, error) { return server.GetSecretKey(ctx, kvrocks.Get()) }

// The world: an owner with an upstream and a fork-profile dataset, a team
// member with its own upstream dataset whose API key belongs to the owner's
// tenant, and a superuser with an upstream dataset.
const (
	kindOwner  = "0a0000000000000000000000000000a1"
	kindMember = "0a0000000000000000000000000000b1"
	kindSuper  = "0a0000000000000000000000000000c1"

	kindOwnerUpstream  = "0b0000000000000000000000000000a1"
	kindOwnerFork      = "0b0000000000000000000000000000a2"
	kindMemberUpstream = "0b0000000000000000000000000000b1"
	kindSuperUpstream  = "0b0000000000000000000000000000c1"

	kindOwnerKey  = "owner-api-key"
	kindMemberKey = "member-api-key"
	kindSuperKey  = "super-api-key"
)

func kindAccessToken(user string) string { return "access-token-of-" + user }

type kindWorld struct {
	db       *gorm.DB
	fork     *route.Handler
	store    *kindCountingStore
	engine   *gin.Engine
	upstream []kindUpstreamCall
}

// kindUpstreamCall is what upstream's retrieval received.
type kindUpstreamCall struct {
	userID string
	body   []byte
}

// kindCountingStore counts the dataset reads of the fork route's store.
type kindCountingStore struct {
	route.Store
	reads int
}

func (s *kindCountingStore) Accessible(ctx context.Context, kbID, userID string) (bool, error) {
	s.reads++
	return s.Store.Accessible(ctx, kbID, userID)
}

func (s *kindCountingStore) KnowledgebasesByIDs(ctx context.Context, ids []string) ([]route.Knowledgebase, error) {
	s.reads++
	return s.Store.KnowledgebasesByIDs(ctx, ids)
}

func newKindWorld(t *testing.T) *kindWorld {
	t.Helper()
	gin.SetMode(gin.TestMode)
	previousLogger := common.Logger
	common.Logger = zap.NewNop()
	t.Cleanup(func() { common.Logger = previousLogger })
	kindSecretStore(t)

	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{Logger: logger.Default.LogMode(logger.Silent)})
	if err != nil {
		t.Fatal(err)
	}
	sqlDB, _ := db.DB()
	sqlDB.SetMaxOpenConns(1)
	t.Cleanup(func() { _ = sqlDB.Close() })
	if err := db.AutoMigrate(&entity.User{}, &entity.APIToken{}, &entity.UserTenant{}, &entity.Knowledgebase{},
		&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	previousDB := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previousDB })

	create := func(row any) {
		t.Helper()
		if err := db.Create(row).Error; err != nil {
			t.Fatalf("seed %T: %v", row, err)
		}
	}
	valid := string(entity.StatusValid)
	superuser := true
	for _, user := range []string{kindOwner, kindMember, kindSuper} {
		token := kindAccessToken(user)
		row := &entity.User{ID: user, Nickname: user, Email: user + "@example.test", AccessToken: &token,
			IsAuthenticated: "1", IsActive: "1", IsAnonymous: "0", Status: &valid}
		if user == kindSuper {
			row.IsSuperuser = &superuser
		}
		create(row)
		// Each user owns its tenant: the tag's checker needs an active owner (L29 M6).
		create(&entity.UserTenant{ID: "ut-owner-" + user, UserID: user, TenantID: user, Role: "owner",
			InvitedBy: user, Status: &valid})
	}
	create(&entity.UserTenant{ID: "ut-member", UserID: kindMember, TenantID: kindOwner, Role: "normal",
		InvitedBy: kindOwner, Status: &valid})
	for _, key := range []struct{ token, user, tenant string }{
		{kindOwnerKey, kindOwner, kindOwner},
		{kindMemberKey, kindMember, kindOwner},
		{kindSuperKey, kindSuper, kindSuper},
	} {
		user := key.user
		create(&entity.APIToken{Token: key.token, UserID: &user, TenantID: key.tenant})
	}
	language := "English"
	for _, kb := range []struct {
		id, tenant string
		profile    bool
	}{
		{kindOwnerUpstream, kindOwner, false},
		{kindOwnerFork, kindOwner, true},
		{kindMemberUpstream, kindMember, false},
		{kindSuperUpstream, kindSuper, false},
	} {
		embd := "jina-embeddings-v4@default@HuggingFace"
		create(&entity.Knowledgebase{ID: kb.id, TenantID: kb.tenant, Name: "kb-" + kb.id[:8], Language: &language,
			EmbdID: embd, TenantEmbdID: &embd, Permission: string(entity.TenantPermissionMe), CreatedBy: kb.tenant,
			ParserID: "naive", Status: &valid})
		if kb.profile {
			create(&entity.ForkDatasetProfile{KbID: kb.id, Profile: entity.ForkProfileV1, ParserConfig: entity.JSONMap{}})
		}
	}

	w := &kindWorld{db: db, store: &kindCountingStore{Store: route.DBStore{DB: db}}}
	w.fork = &route.Handler{Shell: &route.Shell{Store: w.store}, Auth: route.DBStore{DB: db}, Secret: kindSecret,
		MaxContentLength: 1 << 20}
	w.engine = gin.New()
	w.engine.POST("/api/v1/retrieval", w.handler())
	return w
}

// handler is the dispatch as server.go composes it, with upstream's retrieval
// recorded.
func (w *kindWorld) handler() gin.HandlerFunc {
	return retrievalByKind(w.fork, upstreamRetrievalIdentity(service.NewUserService()),
		handler.NewAuthHandler().AuthMiddleware(), w.recordUpstream)
}

func (w *kindWorld) recordUpstream(c *gin.Context) {
	body, _ := io.ReadAll(c.Request.Body)
	w.upstream = append(w.upstream, kindUpstreamCall{userID: c.GetString("user_id"), body: body})
	c.String(http.StatusTeapot, "upstream")
}

// sessionToken is the Go session (access) token of user: upstream resolves it,
// the fork's login_required does not.
func sessionToken(t *testing.T, user string) string {
	t.Helper()
	secret, err := kindSecret(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	token, err := common.DumpAccessToken(kindAccessToken(user), "", secret)
	if err != nil {
		t.Fatal(err)
	}
	return token
}

func kindBody(t *testing.T, ids ...string) []byte {
	t.Helper()
	raw, err := json.Marshal(map[string]any{"dataset_ids": ids, "question": "what is it"})
	if err != nil {
		t.Fatal(err)
	}
	return raw
}

// countingBody counts the bytes read of a request body.
type countingBody struct {
	io.Reader
	n int
}

func (b *countingBody) Read(p []byte) (int, error) {
	n, err := b.Reader.Read(p)
	b.n += n
	return n, err
}

func (b *countingBody) Close() error { return nil }

func kindRequest(method, path, authorization string, body []byte) (*http.Request, *countingBody) {
	counted := &countingBody{Reader: bytes.NewReader(body)}
	r := httptest.NewRequest(method, path, nil)
	r.Body = counted
	r.ContentLength = int64(len(body))
	r.Header.Set("Content-Type", "application/json")
	if authorization != "" {
		r.Header.Set("Authorization", authorization)
	}
	return r, counted
}

func (w *kindWorld) serve(engine http.Handler, method, path, authorization string, body []byte) (*httptest.ResponseRecorder, *countingBody) {
	r, counted := kindRequest(method, path, authorization, body)
	rec := httptest.NewRecorder()
	engine.ServeHTTP(rec, r)
	return rec, counted
}

// alone is the fork route's own answer to the request, without the dispatch.
func (w *kindWorld) alone(authorization string, body []byte) *httptest.ResponseRecorder {
	r, _ := kindRequest(http.MethodPost, "/api/v1/retrieval", authorization, body)
	rec := httptest.NewRecorder()
	w.fork.ServeHTTP(rec, r)
	return rec
}

func (w *kindWorld) wantUpstream(t *testing.T, rec *httptest.ResponseRecorder, user string, body []byte) {
	t.Helper()
	if rec.Code != http.StatusTeapot || len(w.upstream) != 1 {
		t.Fatalf("answer %d %s, upstream called %d times; want upstream's retrieval once", rec.Code, rec.Body.String(), len(w.upstream))
	}
	if got := w.upstream[0]; got.userID != user || !bytes.Equal(got.body, body) {
		t.Errorf("upstream ran as %q with body %q; want %q after AuthMiddleware and the body %q", got.userID, got.body, user, body)
	}
}

func (w *kindWorld) wantForkAlone(t *testing.T, rec *httptest.ResponseRecorder, authorization string, body []byte) {
	t.Helper()
	if len(w.upstream) != 0 {
		t.Fatalf("upstream called %d times", len(w.upstream))
	}
	alone := w.alone(authorization, body)
	if rec.Code != alone.Code || rec.Body.String() != alone.Body.String() {
		t.Errorf("answer %d %s; the fork route alone answers %d %s", rec.Code, rec.Body.String(), alone.Code, alone.Body.String())
	}
}

// D1: the owner's API key on its upstream dataset: upstream's AuthMiddleware,
// then upstream's retrieval with the request's bytes.
func TestRetrievalByKindOwnerAPIKeyIsUpstream(t *testing.T) {
	w := newKindWorld(t)
	body := kindBody(t, kindOwnerUpstream)
	rec, _ := w.serve(w.engine, http.MethodPost, "/api/v1/retrieval", "Bearer "+kindOwnerKey, body)
	w.wantUpstream(t, rec, kindOwner, body)
}

// D1b: a Go session token, which only upstream's identity resolution knows, on
// the owner's upstream dataset: upstream.
func TestRetrievalByKindSessionTokenIsUpstream(t *testing.T) {
	w := newKindWorld(t)
	token := sessionToken(t, kindOwner)
	if route.Authenticate(context.Background(), route.DBStore{DB: w.db}, kindSecret, token) != "" {
		t.Fatal("the fork's login_required resolves the session token; the pin needs one it does not")
	}
	body := kindBody(t, kindOwnerUpstream)
	rec, _ := w.serve(w.engine, http.MethodPost, "/api/v1/retrieval", token, body)
	w.wantUpstream(t, rec, kindOwner, body)
}

// D1c: a team member's API key (its user is the member, its tenant the
// owner's) on the member's own dataset, which the token's tenant cannot
// access: upstream, as the member. The fork route's login_required reads the
// same user (RV-2: api_token.user_id, not its tenant).
func TestRetrievalByKindMemberAPIKeyIsUpstreamAsTheMember(t *testing.T) {
	w := newKindWorld(t)
	ok, err := route.DBStore{DB: w.db}.Accessible(context.Background(), kindMemberUpstream, kindOwner)
	if err != nil || ok {
		t.Fatalf("the token's tenant can access the member's dataset (%v, %v); the pin needs one it cannot", ok, err)
	}
	if got := route.Authenticate(context.Background(), route.DBStore{DB: w.db}, kindSecret, "Bearer "+kindMemberKey); got != kindMember {
		t.Fatalf("the fork route authenticates the member's key as %q, want the member", got)
	}
	body := kindBody(t, kindMemberUpstream)
	rec, _ := w.serve(w.engine, http.MethodPost, "/api/v1/retrieval", "Bearer "+kindMemberKey, body)
	w.wantUpstream(t, rec, kindMember, body)
}

// D15: the session token on the owner's fork-profile dataset: the fork route,
// which does not know the token, answers its unauthenticated envelope as it
// does alone.
func TestRetrievalByKindSessionTokenOnForkDatasetsIsTheForksUnauthenticated(t *testing.T) {
	w := newKindWorld(t)
	token := sessionToken(t, kindOwner)
	body := kindBody(t, kindOwnerFork)
	rec, _ := w.serve(w.engine, http.MethodPost, "/api/v1/retrieval", token, body)
	w.wantForkAlone(t, rec, token, body)
	if rec.Code != http.StatusUnauthorized {
		t.Errorf("answer %d %s; want the fork's 401 envelope", rec.Code, rec.Body.String())
	}
}

// D6: no Authorization and an unknown one, on an upstream dataset: the fork
// route's unauthenticated envelope; the dispatch reads neither the body nor
// the datasets.
func TestRetrievalByKindUnauthenticatedReadsNothing(t *testing.T) {
	for _, authorization := range []string{"", "Bearer not-a-key"} {
		w := newKindWorld(t)
		body := kindBody(t, kindOwnerUpstream)
		rec, counted := w.serve(w.engine, http.MethodPost, "/api/v1/retrieval", authorization, body)
		if counted.n != 0 || w.store.reads != 0 {
			t.Errorf("%q: %d body bytes and %d dataset reads before the fork route", authorization, counted.n, w.store.reads)
		}
		w.wantForkAlone(t, rec, authorization, body)
		if rec.Code != http.StatusUnauthorized {
			t.Errorf("%q: answer %d %s; want the fork's 401 envelope", authorization, rec.Code, rec.Body.String())
		}
	}
}

// D10: upstream's AuthMiddleware refuses a superuser on its upstream dataset:
// its 403 answers, upstream's retrieval does not run.
func TestRetrievalByKindUpstreamAuthRefusalStops(t *testing.T) {
	w := newKindWorld(t)
	rec, _ := w.serve(w.engine, http.MethodPost, "/api/v1/retrieval", "Bearer "+kindSuperKey, kindBody(t, kindSuperUpstream))
	if len(w.upstream) != 0 {
		t.Fatalf("upstream's retrieval ran after AuthMiddleware refused")
	}
	if rec.Code != http.StatusForbidden || !strings.Contains(rec.Body.String(), "Super user shouldn't access the URL") {
		t.Errorf("answer %d %s; want AuthMiddleware's superuser 403", rec.Code, rec.Body.String())
	}
}

// D12: the router's registrations of the fork retrieval (/api/v1/retrieval,
// /api/v1/retrieval/ and the NoRoute path) all reach the dispatch.
func TestRetrievalByKindThroughTheRouter(t *testing.T) {
	w := newKindWorld(t)
	server.InitLocalVariables()
	server.SetServerName("test")
	r := router.NewRouter(handler.NewAuthHandler(), nil, nil, nil, handler.NewDatasetsHandler(nil, nil),
		nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil,
		nil, nil, nil, nil, nil, nil)
	r.SetForkRetrieval(w.handler())
	engine := gin.New()
	engine.RemoveExtraSlash = true
	r.Setup(engine)

	body := kindBody(t, kindOwnerUpstream)
	for _, path := range []string{"/api/v1/retrieval", "/api/v1/retrieval/"} {
		w.upstream = nil
		rec, _ := w.serve(engine, http.MethodPost, path, "Bearer "+kindOwnerKey, body)
		if rec.Code != http.StatusTeapot || len(w.upstream) != 1 || w.upstream[0].userID != kindOwner {
			t.Errorf("POST %s: %d %s, upstream calls %v; want the dispatch to upstream", path, rec.Code, rec.Body.String(), w.upstream)
		}
	}
	// NoRoute: a method no route registers reaches the dispatch, which leaves
	// it to the fork route's MethodNotAllowed.
	w.upstream = nil
	rec, _ := w.serve(engine, http.MethodTrace, "/api/v1/retrieval", "Bearer "+kindOwnerKey, body)
	want := `{"code":100,"data":null,"message":"<MethodNotAllowed '405: Method Not Allowed'>"}` + "\n"
	if rec.Code != http.StatusOK || rec.Body.String() != want || len(w.upstream) != 0 {
		t.Errorf("TRACE: %d %q, upstream calls %d; want the fork route's MethodNotAllowed", rec.Code, rec.Body.String(), len(w.upstream))
	}
}
