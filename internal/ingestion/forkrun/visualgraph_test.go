package forkrun

import (
	"bytes"
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"reflect"
	"slices"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/dao"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/visioncanonical"
)

// The visual-graph coordinator's tests run the real gateway, the real fence
// keys (miniredis), an in-memory SQLite ledger, the real Qdrant wipe primitive
// against an in-memory Qdrant, and a scripted stand-in for the fork-vg.v1
// sidecar (TestForkVGHelperProcess): each step is one HTTP call the fork's
// build makes, and barriers hand control back to the test between them.

// vgStep is one scripted call of the helper sidecar.
type vgStep struct {
	Op        string           `json:"op"`
	N         int              `json:"n,omitempty"`
	Source    string           `json:"source,omitempty"`
	Name      string           `json:"name,omitempty"`
	Status    string           `json:"status,omitempty"`
	Error     string           `json:"error,omitempty"`
	LeaseLost bool             `json:"lease_lost,omitempty"`
	Rows      map[string]int64 `json:"rows,omitempty"`
}

// vgReport is the helper's account of one step: the HTTP status and body.
type vgReport struct {
	Op     string `json:"op"`
	Status int    `json:"status"`
	Body   string `json:"body"`
}

func acquireStep() vgStep                 { return vgStep{Op: "acquire"} }
func existsStep(name string) vgStep       { return vgStep{Op: "exists", Name: name} }
func upsertStep(n int, src string) vgStep { return vgStep{Op: "upsert", N: n, Source: src} }
func barrierStep(name string) vgStep      { return vgStep{Op: "barrier", Name: name} }
func resultStep(status, message string, leaseLost bool) vgStep {
	return vgStep{Op: "result", Status: status, Error: message, LeaseLost: leaseLost}
}

// TestForkVGHelperProcess is the scripted fork-vg.v1 sidecar.
func TestForkVGHelperProcess(t *testing.T) {
	if os.Getenv("FORKRUN_VG_HELPER") != "1" {
		return
	}
	var request visioncanonical.VisualGraphRequest
	if err := json.NewDecoder(os.Stdin).Decode(&request); err != nil || request.Task.ID == "" {
		os.Exit(3)
	}
	var steps []vgStep
	if err := json.Unmarshal([]byte(os.Getenv("FORKRUN_VG_SCRIPT")), &steps); err != nil {
		os.Exit(4)
	}
	control := os.Getenv("FORKRUN_VG_CONTROL")
	call := func(method, url, body string) (int, string) {
		var reader io.Reader
		if body != "" {
			reader = strings.NewReader(body)
		}
		req, _ := http.NewRequest(method, url, reader)
		if body != "" {
			req.Header.Set("Content-Type", "application/json")
		}
		resp, err := http.DefaultClient.Do(req)
		if err != nil {
			return 0, err.Error()
		}
		defer resp.Body.Close()
		out, _ := io.ReadAll(resp.Body)
		return resp.StatusCode, strings.TrimSpace(string(out))
	}
	result := map[string]any{"schema": visioncanonical.VisualGraphSchema, "status": "ok", "rows_by_family": map[string]int64{},
		"lease_lost": false, "image_encodes": 0}
	var report []vgReport
	for _, step := range steps {
		var status int
		var body string
		switch step.Op {
		case "acquire", "extend", "release":
			status, body = call(http.MethodPost, request.GatewayURL+"/vg-lease/"+step.Op, "")
		case "owned":
			status, body = call(http.MethodGet, request.GatewayURL+"/vg-lease/owned", "")
		case "exists":
			status, body = call(http.MethodGet, request.GatewayURL+"/qdrant/collections/"+step.Name+"/exists", "")
		case "upsert":
			status, body = call(http.MethodPut, request.GatewayURL+"/qdrant/collections/"+request.Collection+"/points?wait=true",
				helperUpsert(request.Scope.KBID, step.N, step.Source))
		case "barrier":
			status, body = call(http.MethodGet, control+"/barrier/"+step.Name, "")
		case "result":
			result["status"], result["lease_lost"] = step.Status, step.LeaseLost
			if step.Status == "error" {
				result["error"] = step.Error
			}
			if step.Rows != nil {
				result["rows_by_family"] = step.Rows
			}
		}
		report = append(report, vgReport{Op: step.Op, Status: status, Body: body})
	}
	raw, _ := json.Marshal(report)
	if status, _ := call(http.MethodPost, control+"/report", string(raw)); status != http.StatusOK {
		os.Exit(6)
	}
	_ = json.NewEncoder(os.Stdout).Encode(result)
	os.Exit(0)
}

// helperUpsert is the fork's insert of one entity:text_chunk row with the
// golden field set, owned by source.
func helperUpsert(kb string, n int, source string) string {
	raw, err := os.ReadFile("../forkindex/testdata/vg_point_fields.json")
	if err != nil {
		os.Exit(5)
	}
	var golden struct {
		Families map[string]struct {
			Discriminators map[string]any `json:"discriminators"`
			PayloadFields  []string       `json:"payload_fields"`
		} `json:"families"`
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	if decoder.Decode(&golden) != nil {
		os.Exit(5)
	}
	family := golden.Families["entity:text_chunk"]
	payload := map[string]any{}
	for _, field := range family.PayloadFields {
		payload[field] = "x"
	}
	for key, value := range family.Discriminators {
		payload[key] = value
	}
	id := fmt.Sprintf("%016x", 0xabc000+n)
	payload["id"], payload["kb_id"], payload["source_id"] = id, kb, []any{source}
	storage, _ := qdrant.StorageID(id)
	body, _ := json.Marshal(map[string]any{"points": []any{map[string]any{"id": storage, "payload": payload,
		"vector": map[string]any{"dense": []any{0.5, 0.25}, "sparse": map[string]any{"indices": []any{1}, "values": []any{0.5}},
			"text_lexical": map[string]any{"indices": []any{2}, "values": []any{1.0}}}}}})
	return string(body)
}

// vgStore is an in-memory Qdrant for the tenant text collection: upsert,
// retrieve, scroll and delete by filter (must, has_id, key/match) or by ids.
type vgStore struct {
	mu     sync.Mutex
	points map[string]map[string]any
	sticky map[string]bool // points a filtered delete leaves
	puts   int
	onPut  func(n int) // runs before put n (1-based) is stored, outside the lock
}

func (s *vgStore) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	raw, _ := io.ReadAll(r.Body)
	var body map[string]any
	_ = json.Unmarshal(raw, &body)
	w.Header().Set("Content-Type", "application/json")
	reply := func(result any) { _ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": result}) }
	rest := r.URL.Path[strings.LastIndex(r.URL.Path, "ragflow_t1")+len("ragflow_t1"):]
	switch {
	case r.Method == http.MethodGet && rest == "/exists":
		reply(map[string]any{"exists": true})
	case r.Method == http.MethodPut && rest == "/points":
		s.mu.Lock()
		s.puts++
		n, hook := s.puts, s.onPut
		s.mu.Unlock()
		if hook != nil {
			hook(n)
		}
		s.mu.Lock()
		for _, item := range body["points"].([]any) {
			point := item.(map[string]any)
			s.points[fmt.Sprint(point["id"])] = point["payload"].(map[string]any)
		}
		s.mu.Unlock()
		reply(map[string]any{"status": "completed"})
	case r.Method == http.MethodPost && rest == "/points/scroll":
		filter, _ := body["filter"].(map[string]any)
		s.mu.Lock()
		out := []any{}
		for key, payload := range s.points {
			if filter == nil || vgMatches(filter, key, payload) {
				out = append(out, map[string]any{"id": key, "payload": payload})
			}
		}
		s.mu.Unlock()
		reply(map[string]any{"points": out, "next_page_offset": nil})
	case r.Method == http.MethodPost && rest == "/points/delete":
		s.mu.Lock()
		if filter, ok := body["filter"].(map[string]any); ok {
			for key, payload := range s.points {
				if vgMatches(filter, key, payload) && !s.sticky[key] {
					delete(s.points, key)
				}
			}
		}
		for _, id := range asList(body["points"]) {
			delete(s.points, fmt.Sprint(id))
		}
		s.mu.Unlock()
		reply(map[string]any{"status": "completed"})
	default:
		reply(map[string]any{"status": "acknowledged"})
	}
}

func asList(v any) []any {
	list, _ := v.([]any)
	return list
}

func vgMatches(cond map[string]any, key string, payload map[string]any) bool {
	if must, ok := cond["must"]; ok {
		for _, c := range asList(must) {
			sub, _ := c.(map[string]any)
			if !vgMatches(sub, key, payload) {
				return false
			}
		}
		return true
	}
	if ids, ok := cond["has_id"]; ok {
		return slices.ContainsFunc(asList(ids), func(id any) bool { return fmt.Sprint(id) == key })
	}
	field, _ := cond["key"].(string)
	match, _ := cond["match"].(map[string]any)
	want, value := match["value"], payload[field]
	if list, ok := value.([]any); ok {
		return slices.Contains(list, want)
	}
	return value != nil && value == want
}

func (s *vgStore) put(key string, payload map[string]any) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.points[key] = payload
}

// graphRows are the stored vg1 rows of kb1, by key.
func (s *vgStore) graphRows() []string {
	s.mu.Lock()
	defer s.mu.Unlock()
	var keys []string
	for key, payload := range s.points {
		if payload["kb_id"] == "kb1" && payload["visual_graph_kwd"] == "vg1" {
			keys = append(keys, key)
		}
	}
	slices.Sort(keys)
	return keys
}

func (s *vgStore) putCount() int {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.puts
}

// vgCollLock is the tenant collection lock: held by another holder or by the
// build, waited for up to wait, renewals failing on demand.
type vgCollLock struct {
	mu        sync.Mutex
	held      bool
	wait      time.Duration
	failRenew atomic.Bool
}

func (l *vgCollLock) AcquireWithin(ctx context.Context) (bool, error) {
	deadline := time.Now().Add(l.wait)
	for {
		l.mu.Lock()
		if !l.held {
			l.held = true
			l.mu.Unlock()
			return true, nil
		}
		l.mu.Unlock()
		if time.Now().After(deadline) {
			return false, nil
		}
		select {
		case <-ctx.Done():
			return false, ctx.Err()
		case <-time.After(5 * time.Millisecond):
		}
	}
}
func (l *vgCollLock) Renew(context.Context) bool { return !l.failRenew.Load() }
func (l *vgCollLock) Release(context.Context) bool {
	l.setHeld(false)
	return true
}
func (l *vgCollLock) setHeld(held bool) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.held = held
}
func (l *vgCollLock) heldNow() bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.held
}

// vgEvents is an ordered log shared by the fence lock and the database.
type vgEvents struct {
	mu     sync.Mutex
	events []string
}

func (e *vgEvents) add(event string) {
	e.mu.Lock()
	defer e.mu.Unlock()
	e.events = append(e.events, event)
}

func (e *vgEvents) snapshot() []string {
	e.mu.Lock()
	defer e.mu.Unlock()
	return append([]string(nil), e.events...)
}

// beginLogPool logs every transaction begin of the database.
type beginLogPool struct {
	*sql.DB
	log func(string)
}

func (p *beginLogPool) BeginTx(ctx context.Context, opts *sql.TxOptions) (*sql.Tx, error) {
	p.log("begin")
	return p.DB.BeginTx(ctx, opts)
}

// fenceLogLock logs the fence lock's acquire and release.
type fenceLogLock struct {
	Lock
	log func(string)
}

func (l fenceLogLock) AcquireWithin(ctx context.Context) (bool, error) {
	ok, err := l.Lock.AcquireWithin(ctx)
	if ok {
		l.log("fence acquire")
	}
	return ok, err
}
func (l fenceLogLock) Release(ctx context.Context) bool {
	l.log("fence release")
	return l.Lock.Release(ctx)
}

var vgDBs atomic.Int64

// vgEnv is one build's world.
type vgEnv struct {
	t        *testing.T
	db       *gorm.DB
	store    *vgStore
	lock     *vgCollLock
	events   *vgEvents
	sidecar  *ProcessSidecar
	in       VisualGraphInput
	gen      atomic.Int64
	genMu    sync.Mutex
	genHeld  []bool
	barriers map[string]func()
	report   []vgReport
	control  *httptest.Server
}

func newVGEnv(t *testing.T) *vgEnv {
	t.Helper()
	return newVGEnvPurged(t, true)
}

// newVGEnvPurged is newVGEnv; with purged false the dataset has no marker and
// the build is armed on the empty token, as the sweep arms a dataset never
// purged.
func newVGEnvPurged(t *testing.T, purged bool) *vgEnv {
	t.Helper()
	withVGKvrocks(t)
	e := &vgEnv{t: t, store: &vgStore{points: map[string]map[string]any{}, sticky: map[string]bool{}},
		lock: &vgCollLock{wait: 2 * time.Second}, events: &vgEvents{}, barriers: map[string]func(){}}
	sqlDB, err := sql.Open(sqlite.DriverName, fmt.Sprintf("file:vg_%s_%d?mode=memory&cache=shared",
		strings.ReplaceAll(t.Name(), "/", "_"), vgDBs.Add(1)))
	if err != nil {
		t.Fatal(err)
	}
	sqlDB.SetMaxOpenConns(1)
	t.Cleanup(func() { _ = sqlDB.Close() })
	e.db, err = gorm.Open(&sqlite.Dialector{Conn: &beginLogPool{DB: sqlDB, log: e.events.add}}, &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := e.db.AutoMigrate(&entity.Task{}, &entity.Knowledgebase{}); err != nil {
		t.Fatal(err)
	}
	if err := e.db.Create(&entity.Knowledgebase{ID: "kb1", TenantID: "t1", Name: "kb", EmbdID: "e",
		ParserConfig: entity.JSONMap{"visual_graph_enabled": true}}).Error; err != nil {
		t.Fatal(err)
	}
	ctx := context.Background()
	token := ""
	if purged {
		if err := e.db.Transaction(func(tx *gorm.DB) error { return dao.BumpPurgeToken(ctx, tx, "kb1", "") }); err != nil {
			t.Fatal(err)
		}
		token = purgeToken(t, e.db, "kb1")
	}
	upstream := httptest.NewServer(e.store)
	t.Cleanup(upstream.Close)
	client, err := qdrant.NewClient(upstream.URL, upstream.Client())
	if err != nil {
		t.Fatal(err)
	}
	e.control = httptest.NewServer(http.HandlerFunc(e.serveControl))
	t.Cleanup(e.control.Close)
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	e.sidecar = &ProcessSidecar{
		Admission: permissiveAdmission(),
		Command:   visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkVGHelperProcess$"}},
		Limits:    Limits{VisualGraph: testIndexLimits()}, QdrantURL: upstream.URL, HTTPClient: upstream.Client(),
		State: noState{}, Tasks: noTasks{}, RemoveObj: func(context.Context, string, string) error { return nil },
		// Slot 0 is the contended lock; the intent and the other slots are
		// free.
		CollectionLock: func(key string, _ time.Duration) Lock {
			if key == "forkindex_ragflow_t1" {
				return e.lock
			}
			if !strings.HasPrefix(key, "forkindex_ragflow_t1#") {
				t.Errorf("collection lock key %q", key)
			}
			free := &flakyLock{}
			free.renew.Store(true)
			return free
		},
		VisionLock: func(string, time.Duration) Lock {
			t.Error("a visual-graph build took the vision runtime lease")
			return e.lock
		},
		LockTTL: 150 * time.Millisecond, LockRenewEvery: 50 * time.Millisecond, StopTimeout: 5 * time.Second,
	}
	e.gen.Store(1)
	e.in = VisualGraphInput{TenantID: "t1", KBID: "kb1", BuildID: "build1", Token: token, Documents: []string{"doc1", "docA"},
		Language: "English", KBParserConfig: map[string]any{"visual_graph_enabled": true},
		ModelConfig: visioncanonical.IndexModelConfig{LLMFactory: "f", LLMName: "m", ModelType: "embedding",
			APIBase: "http://egress:1", MaxTokens: 1},
		SettingsGeneration: 1, CurrentGeneration: e.currentGeneration, DB: e.db,
		Engine: qdrant.NewDocEngine(client, func(context.Context, string) error { return nil })}
	return e
}

func (e *vgEnv) currentGeneration(context.Context) (int64, error) {
	e.genMu.Lock()
	defer e.genMu.Unlock()
	e.genHeld = append(e.genHeld, e.lock.heldNow())
	return e.gen.Load(), nil
}

func (e *vgEnv) serveControl(w http.ResponseWriter, r *http.Request) {
	switch {
	case strings.HasPrefix(r.URL.Path, "/barrier/"):
		name := strings.TrimPrefix(r.URL.Path, "/barrier/")
		fn, ok := e.barriers[name]
		if !ok {
			e.t.Errorf("unknown barrier %q", name)
		} else {
			fn()
		}
	case r.URL.Path == "/report":
		raw, _ := io.ReadAll(r.Body)
		if err := json.Unmarshal(raw, &e.report); err != nil {
			e.t.Errorf("report: %v", err)
		}
	}
	w.WriteHeader(http.StatusOK)
}

// run runs the build with the scripted sidecar.
func (e *vgEnv) run(ctx context.Context, script ...vgStep) (VisualGraphRun, error) {
	raw, _ := json.Marshal(script)
	e.sidecar.Command.Env = []string{"FORKRUN_VG_HELPER=1", "FORKRUN_VG_SCRIPT=" + string(raw),
		"FORKRUN_VG_CONTROL=" + e.control.URL}
	return e.sidecar.VisualGraph(ctx, e.in)
}

// statuses are the helper's HTTP statuses per step.
func (e *vgEnv) statuses() []int {
	out := make([]int, 0, len(e.report))
	for _, r := range e.report {
		out = append(out, r.Status)
	}
	return out
}

// purge moves the dataset's token as a document purge does.
func (e *vgEnv) purge(docID string) {
	if err := BumpPurgeTokenUnderFence(context.Background(), e.db, "kb1", docID, "purge-"+docID); err != nil {
		e.t.Errorf("purge: %v", err)
	}
}

// ledger is every task row's id, digest and verdict.
func (e *vgEnv) ledger() []string {
	var rows []entity.Task
	if err := e.db.Order("id").Find(&rows).Error; err != nil {
		e.t.Fatal(err)
	}
	var out []string
	for _, row := range rows {
		out = append(out, fmt.Sprintf("%s|%s|%v|%v|%v", row.ID, row.TaskType, deref(row.Digest), deref(row.ChunkIDs), deref(row.UpdateTime)))
	}
	return out
}

func deref[T any](p *T) any {
	if p == nil {
		return nil
	}
	return *p
}

// oldRow stores a vg1 row of a previous build.
func (e *vgEnv) oldRow() string {
	key := "11111111-1111-5111-8111-111111111111"
	e.store.put(key, map[string]any{"id": "old", "kb_id": "kb1", "visual_graph_kwd": "vg1", "source_id": []any{"doc1"}})
	return key
}

func wantOutcome(t *testing.T, run VisualGraphRun, want VisualGraphOutcome) {
	t.Helper()
	if run.Outcome != want {
		t.Fatalf("outcome %s, want %s (refusal %v, backend %q)", run.Outcome, want, run.Refusal, run.Backend)
	}
}

func wantStatuses(t *testing.T, e *vgEnv, want ...int) {
	t.Helper()
	if got := e.statuses(); !reflect.DeepEqual(got, want) {
		t.Fatalf("step statuses %v, want %v (report %+v)", got, want, e.report)
	}
}

// TestVisualGraphSuccess pins the success outcome: the result passes through,
// nothing is wiped, the written rows stay, the hold is released at the end and
// no vision runtime lease is taken (V10; VisionLock fails the test).
func TestVisualGraphSuccess(t *testing.T) {
	e := newVGEnv(t)
	run, err := e.run(context.Background(), acquireStep(), upsertStep(1, "doc1"),
		vgStep{Op: "result", Status: "ok", Rows: map[string]int64{"entity:text_chunk": 1}})
	if err != nil {
		t.Fatal(err)
	}
	wantOutcome(t, run, VisualGraphSuccess)
	wantStatuses(t, e, 200, 200, 0)
	if run.Wiped || !run.Mutated || len(e.store.graphRows()) != 1 || run.Result == nil ||
		run.Result.RowsByFamily["entity:text_chunk"] != 1 || run.Result.ImageEncodes != 0 {
		t.Fatalf("run %+v rows %v", run, e.store.graphRows())
	}
	if e.lock.heldNow() {
		t.Fatal("the collection lock outlived the call")
	}
}

// TestVisualGraphAcquireWaitsForARelease pins P16 (released within the wait):
// the lock is held elsewhere when acquire() asks and released during its wait;
// the build proceeds.
func TestVisualGraphAcquireWaitsForARelease(t *testing.T) {
	e := newVGEnv(t)
	e.lock.setHeld(true)
	time.AfterFunc(300*time.Millisecond, func() { e.lock.setHeld(false) })
	run, err := e.run(context.Background(), acquireStep(), upsertStep(1, "doc1"), resultStep("ok", "", false))
	if err != nil {
		t.Fatal(err)
	}
	wantOutcome(t, run, VisualGraphSuccess)
	wantStatuses(t, e, 200, 200, 0)
	if run.LeaseRefusal != "" {
		t.Fatalf("refusal %q", run.LeaseRefusal)
	}
}

// TestVisualGraphAcquireTimeoutIsContended pins P16 (wait timed out): the
// fork's acquire() gets 409 contended, the outcome is contended with the
// reason recorded, and nothing was written or wiped.
func TestVisualGraphAcquireTimeoutIsContended(t *testing.T) {
	e := newVGEnv(t)
	e.lock.wait = 200 * time.Millisecond
	e.lock.setHeld(true)
	old := e.oldRow()
	run, err := e.run(context.Background(), acquireStep(), resultStep("error", "RuntimeError: another build holds the lease", false))
	if !errors.Is(err, errVisualGraphContended) {
		t.Fatalf("err %v", err)
	}
	wantOutcome(t, run, VisualGraphContended)
	wantStatuses(t, e, 409, 0)
	if e.report[0].Body != `{"reason":"contended"}` || run.LeaseRefusal != forkindex.VisualGraphLeaseContended {
		t.Fatalf("acquire answered %q, recorded %q", e.report[0].Body, run.LeaseRefusal)
	}
	if run.Mutated || run.Wiped || !reflect.DeepEqual(e.store.graphRows(), []string{old}) {
		t.Fatalf("run %+v rows %v", run, e.store.graphRows())
	}
}

// TestVisualGraphAcquireHoldsTheLockAfterReturning pins P16 / R3-3: the lock
// is still held after acquire() has returned (the hold is on the build lease,
// not on the request), the settings fence ran under it, and release() frees
// it, after which owned() is false.
func TestVisualGraphAcquireHoldsTheLockAfterReturning(t *testing.T) {
	e := newVGEnv(t)
	var heldAtBarrier bool
	e.barriers["held"] = func() {
		time.Sleep(200 * time.Millisecond) // past the lock TTL: the hold is renewed
		heldAtBarrier = e.lock.heldNow()
	}
	run, err := e.run(context.Background(), acquireStep(), barrierStep("held"), upsertStep(1, "doc1"),
		vgStep{Op: "release"}, vgStep{Op: "owned"}, resultStep("ok", "", false))
	if err != nil {
		t.Fatal(err)
	}
	wantOutcome(t, run, VisualGraphSuccess)
	wantStatuses(t, e, 200, 200, 200, 200, 200, 0)
	if !heldAtBarrier || !reflect.DeepEqual(e.genHeld, []bool{true}) {
		t.Fatalf("held after acquire %v; settings fence calls under the lock %v", heldAtBarrier, e.genHeld)
	}
	if e.report[4].Body != `{"owned":false}` {
		t.Fatalf("owned after release: %s", e.report[4].Body)
	}
}

// TestVisualGraphSettingsFenceRefusal pins D-e's settings refusal: a moved
// settings generation answers 409 settings, frees the lock, and the build is
// superseded with ErrSettingsChanged (its inputs changed: no retry counted,
// the dataset stays due).
func TestVisualGraphSettingsFenceRefusal(t *testing.T) {
	e := newVGEnv(t)
	e.gen.Store(2)
	var heldAfter bool
	e.barriers["after"] = func() { heldAfter = e.lock.heldNow() }
	run, err := e.run(context.Background(), acquireStep(), barrierStep("after"), resultStep("error", "RuntimeError: lease", false))
	if !errors.Is(err, ErrSettingsChanged) || !errors.Is(err, forkindex.ErrVisualGraphSuperseded) {
		t.Fatalf("err %v", err)
	}
	wantOutcome(t, run, VisualGraphSuperseded)
	if run.Mutated || run.Wiped {
		t.Fatalf("nothing was written, nothing is wiped: %+v", run)
	}
	wantStatuses(t, e, 409, 200, 0)
	if e.report[0].Body != `{"reason":"settings"}` || run.LeaseRefusal != forkindex.VisualGraphLeaseSettings || heldAfter {
		t.Fatalf("acquire answered %q, recorded %q, lock held after %v", e.report[0].Body, run.LeaseRefusal, heldAfter)
	}
}

// loseRenewal makes the collection lock's renewals fail and waits past its
// TTL, so the hold ends with a lost lease.
func (e *vgEnv) loseRenewal() {
	e.lock.failRenew.Store(true)
	time.Sleep(400 * time.Millisecond)
}

// TestVisualGraphLostCollectionHoldRefusesTheNextWrite pins P16 (renewal
// lost) and P17 (lease lost after the first mutation): the next write is
// refused, owned() and extend() are false, the outcome is lease_lost and
// nothing is wiped (another holder may be writing).
func TestVisualGraphLostCollectionHoldRefusesTheNextWrite(t *testing.T) {
	e := newVGEnv(t)
	e.barriers["lose"] = e.loseRenewal
	run, err := e.run(context.Background(), acquireStep(), upsertStep(1, "docA"), barrierStep("lose"), upsertStep(2, "docA"),
		vgStep{Op: "owned"}, vgStep{Op: "extend"}, resultStep("error", "RuntimeError: lease lost", true))
	if !LeaseLost(context.Background(), err) {
		t.Fatalf("err %v", err)
	}
	wantOutcome(t, run, VisualGraphLeaseLost)
	wantStatuses(t, e, 200, 200, 200, 409, 200, 409, 0)
	if e.report[4].Body != `{"owned":false}` || e.store.putCount() != 1 {
		t.Fatalf("owned %s, puts %d", e.report[4].Body, e.store.putCount())
	}
	if run.Wiped || len(e.store.graphRows()) != 1 {
		t.Fatalf("a lost lease must not wipe: run %+v rows %v", run, e.store.graphRows())
	}
}

// TestVisualGraphHoldEndingDuringTheFenceWaitRefuses pins the fence's last
// check: a hold that ends while the mutation waits for the fence lock is not
// forwarded.
func TestVisualGraphHoldEndingDuringTheFenceWaitRefuses(t *testing.T) {
	e := newVGEnv(t)
	e.barriers["block"] = func() {
		lock, err := VGFenceLocks("kb1", "test")
		if err != nil {
			t.Fatal(err)
		}
		if ok, err := lock.AcquireWithin(context.Background()); !ok || err != nil {
			t.Fatalf("fence lock: %v %v", ok, err)
		}
		e.lock.failRenew.Store(true)
		time.AfterFunc(600*time.Millisecond, func() { lock.Release(context.Background()) })
	}
	run, _ := e.run(context.Background(), acquireStep(), barrierStep("block"), upsertStep(1, "doc1"),
		resultStep("error", "boom", true))
	wantOutcome(t, run, VisualGraphLeaseLost)
	wantStatuses(t, e, 200, 200, 403, 0)
	if e.store.putCount() != 0 || run.Mutated {
		t.Fatalf("puts %d, mutated %v", e.store.putCount(), run.Mutated)
	}
}

// TestVisualGraphFailureAfterAMutationWipes pins P17 (failure after the first
// mutation): the dataset's vg1 rows are wiped, the old graph's included, and
// none is left.
func TestVisualGraphFailureAfterAMutationWipes(t *testing.T) {
	e := newVGEnv(t)
	e.oldRow()
	run, err := e.run(context.Background(), acquireStep(), upsertStep(1, "docA"), resultStep("error", "RuntimeError: boom", false))
	if err == nil || !strings.Contains(err.Error(), "boom") {
		t.Fatalf("err %v", err)
	}
	wantOutcome(t, run, VisualGraphFailed)
	if !run.Mutated || !run.Wiped || len(e.store.graphRows()) != 0 {
		t.Fatalf("run %+v rows %v", run, e.store.graphRows())
	}
}

// TestVisualGraphWipeFailureIsFailed pins the wipe's verification: a row the
// wipe leaves fails the build with the wipe's error.
func TestVisualGraphWipeFailureIsFailed(t *testing.T) {
	e := newVGEnv(t)
	e.store.sticky[e.oldRow()] = true
	run, err := e.run(context.Background(), acquireStep(), upsertStep(1, "doc1"), resultStep("error", "boom", false))
	if err == nil || !strings.Contains(err.Error(), "wipe left") {
		t.Fatalf("err %v", err)
	}
	wantOutcome(t, run, VisualGraphFailed)
	if run.Wiped {
		t.Fatal("a failed wipe reported as wiped")
	}
}

// TestVisualGraphLostBuildLeaseDoesNotWipe pins P17 (the build lease lost
// after a mutation): lease_lost, no wipe, no ledger write.
func TestVisualGraphLostBuildLeaseDoesNotWipe(t *testing.T) {
	e := newVGEnv(t)
	ctx, cancel := context.WithCancelCause(context.Background())
	defer cancel(nil)
	e.barriers["lose"] = func() { cancel(errLeaseLost) }
	before := e.ledger()
	run, err := e.run(ctx, acquireStep(), upsertStep(1, "docA"), barrierStep("lose"), upsertStep(2, "docA"),
		resultStep("error", "boom", false))
	if !LeaseLost(ctx, err) {
		t.Fatalf("err %v", err)
	}
	wantOutcome(t, run, VisualGraphLeaseLost)
	if run.Wiped || len(e.store.graphRows()) != 1 || !reflect.DeepEqual(e.ledger(), before) {
		t.Fatalf("run %+v rows %v ledger %v", run, e.store.graphRows(), e.ledger())
	}
}

// TestVisualGraphShutdownIsReturnedNotWritten pins the shutdown outcome: the
// context ends (not a lost lease) after a mutation; the outcome is shutdown,
// nothing is wiped and no ledger row is written (U11 writes ended: shutdown).
func TestVisualGraphShutdownIsReturnedNotWritten(t *testing.T) {
	e := newVGEnv(t)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	e.barriers["stop"] = cancel
	before := e.ledger()
	run, err := e.run(ctx, acquireStep(), upsertStep(1, "docA"), barrierStep("stop"), upsertStep(2, "docA"),
		resultStep("ok", "", false))
	if !errors.Is(err, context.Canceled) {
		t.Fatalf("err %v", err)
	}
	wantOutcome(t, run, VisualGraphShutdown)
	if run.Wiped || len(e.store.graphRows()) != 1 || !reflect.DeepEqual(e.ledger(), before) {
		t.Fatalf("run %+v rows %v ledger %v", run, e.store.graphRows(), e.ledger())
	}
}

// TestVisualGraphShutdownBeforeAnyWrite pins the shutdown outcome without a
// mutation: the context ends during the compute; shutdown, not failed.
func TestVisualGraphShutdownBeforeAnyWrite(t *testing.T) {
	e := newVGEnv(t)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	e.barriers["stop"] = cancel
	before := e.ledger()
	run, err := e.run(ctx, barrierStep("stop"), acquireStep(), resultStep("ok", "", false))
	if !errors.Is(err, context.Canceled) {
		t.Fatalf("err %v", err)
	}
	wantOutcome(t, run, VisualGraphShutdown)
	if run.Mutated || run.Wiped || !reflect.DeepEqual(e.ledger(), before) {
		t.Fatalf("run %+v ledger %v", run, e.ledger())
	}
}

// TestVisualGraphPurgeDuringTheComputeSupersedes pins P9 and "superseded
// without mutations": a purge moves the token before the first mutation, which
// is refused; the old graph stays (no wipe).
func TestVisualGraphPurgeDuringTheComputeSupersedes(t *testing.T) {
	e := newVGEnv(t)
	old := e.oldRow()
	e.barriers["purge"] = func() { e.purge("docA") }
	run, err := e.run(context.Background(), acquireStep(), barrierStep("purge"), upsertStep(1, "doc1"),
		resultStep("error", "boom", false))
	if !errors.Is(err, forkindex.ErrVisualGraphSuperseded) {
		t.Fatalf("err %v", err)
	}
	wantOutcome(t, run, VisualGraphSuperseded)
	wantStatuses(t, e, 200, 200, 403, 0)
	if run.Mutated || run.Wiped || e.store.putCount() != 0 || !reflect.DeepEqual(e.store.graphRows(), []string{old}) {
		t.Fatalf("run %+v puts %d rows %v", run, e.store.putCount(), e.store.graphRows())
	}
}

// TestVisualGraphPurgeBetweenBatchesWipes pins P10's coordinator half: a purge
// between two insert batches refuses the later batch; the coordinator wipes
// vg1 and verifies 0, so no row names the purged document.
func TestVisualGraphPurgeBetweenBatchesWipes(t *testing.T) {
	e := newVGEnv(t)
	e.oldRow()
	e.barriers["purge"] = func() { e.purge("docA") }
	run, err := e.run(context.Background(), acquireStep(), upsertStep(1, "docA"), barrierStep("purge"), upsertStep(2, "docA"),
		resultStep("error", "boom", false))
	if !errors.Is(err, forkindex.ErrVisualGraphSuperseded) {
		t.Fatalf("err %v", err)
	}
	wantOutcome(t, run, VisualGraphSuperseded)
	wantStatuses(t, e, 200, 200, 200, 403, 0)
	if !run.Mutated || !run.Wiped || e.store.putCount() != 1 || len(e.store.graphRows()) != 0 {
		t.Fatalf("run %+v puts %d rows %v", run, e.store.putCount(), e.store.graphRows())
	}
}

// TestVisualGraphEmptyTokenBuilds pins review r1 B-F1: a build armed on the
// empty token (no marker, or a marker without a token: never purged, or
// recreated by MarkVisualGraphDue after a published build) runs through the
// real gateway and fence and succeeds.
func TestVisualGraphEmptyTokenBuilds(t *testing.T) {
	for _, tc := range []struct {
		name   string
		marker bool
	}{{"no marker", false}, {"marker without a token", true}} {
		t.Run(tc.name, func(t *testing.T) {
			e := newVGEnvPurged(t, false)
			if tc.marker {
				if err := e.db.AutoMigrate(&entity.ForkDatasetProfile{}); err != nil {
					t.Fatal(err)
				}
				if err := e.db.Create(&entity.ForkDatasetProfile{KbID: "kb1", Profile: entity.ForkProfileV1}).Error; err != nil {
					t.Fatal(err)
				}
				if err := dao.MarkVisualGraphDue(context.Background(), e.db, []string{"kb1"}); err != nil {
					t.Fatal(err)
				}
			}
			token, exists, err := dao.ReadFence(context.Background(), e.db, "kb1")
			if err != nil || !exists || token != "" || e.in.Token != "" {
				t.Fatalf("fence %q %v %v, armed %q; want an existing dataset and both tokens empty", token, exists, err, e.in.Token)
			}
			run, err := e.run(context.Background(), acquireStep(), upsertStep(1, "doc1"), upsertStep(2, "docA"),
				vgStep{Op: "result", Status: "ok", Rows: map[string]int64{"entity:text_chunk": 2}})
			if err != nil {
				t.Fatal(err)
			}
			wantOutcome(t, run, VisualGraphSuccess)
			wantStatuses(t, e, 200, 200, 200, 0)
			if run.Wiped || len(e.store.graphRows()) != 2 {
				t.Fatalf("run %+v rows %v; want both rows kept", run, e.store.graphRows())
			}
		})
	}
}

// TestVisualGraphEmptyTokenThenPurgeSupersedes pins B-F1's fence half: a
// build armed on the empty token is superseded by the first purge's token at
// its next mutation, and its rows are wiped.
func TestVisualGraphEmptyTokenThenPurgeSupersedes(t *testing.T) {
	e := newVGEnvPurged(t, false)
	e.barriers["purge"] = func() { e.purge("docA") }
	run, err := e.run(context.Background(), acquireStep(), upsertStep(1, "docA"), barrierStep("purge"), upsertStep(2, "docA"),
		resultStep("error", "boom", false))
	if !errors.Is(err, forkindex.ErrVisualGraphSuperseded) {
		t.Fatalf("err %v", err)
	}
	wantOutcome(t, run, VisualGraphSuperseded)
	wantStatuses(t, e, 200, 200, 200, 403, 0)
	if !run.Mutated || !run.Wiped || e.store.putCount() != 1 || len(e.store.graphRows()) != 0 {
		t.Fatalf("run %+v puts %d rows %v", run, e.store.putCount(), e.store.graphRows())
	}
}

// TestVisualGraphDatasetGoneSupersedes pins the fence's dataset-row check.
func TestVisualGraphDatasetGoneSupersedes(t *testing.T) {
	e := newVGEnv(t)
	e.barriers["drop"] = func() {
		if err := e.db.Where("id = ?", "kb1").Delete(&entity.Knowledgebase{}).Error; err != nil {
			t.Error(err)
		}
	}
	run, _ := e.run(context.Background(), acquireStep(), barrierStep("drop"), upsertStep(1, "doc1"), resultStep("error", "boom", false))
	wantOutcome(t, run, VisualGraphSuperseded)
	wantStatuses(t, e, 200, 200, 403, 0)
}

// TestVisualGraphBumpPendingSupersedes pins the fence's first check (moved
// from U8 by D-g): with a purge waiting to bump, the mutation is refused and
// nothing is forwarded; the token is about to move, so the attempt is
// superseded, and with no mutation before it the old graph stays.
func TestVisualGraphBumpPendingSupersedes(t *testing.T) {
	e := newVGEnv(t)
	old := e.oldRow()
	e.barriers["pending"] = func() {
		if err := RaiseBumpPending(context.Background(), "kb1"); err != nil {
			t.Error(err)
		}
	}
	run, err := e.run(context.Background(), acquireStep(), barrierStep("pending"), upsertStep(1, "doc1"),
		resultStep("error", "boom", false))
	if !errors.Is(err, errVisualGraphPurgePending) || !errors.Is(err, forkindex.ErrVisualGraphSuperseded) {
		t.Fatalf("err %v", err)
	}
	wantOutcome(t, run, VisualGraphSuperseded)
	wantStatuses(t, e, 200, 200, 403, 0)
	if run.Mutated || run.Wiped || e.store.putCount() != 0 || !reflect.DeepEqual(e.store.graphRows(), []string{old}) {
		t.Fatalf("run %+v puts %d rows %v", run, e.store.putCount(), e.store.graphRows())
	}
}

// TestVisualGraphBumpPendingAfterAMutationWipes keeps the wipe rule for the
// pending-purge supersession: a batch landed, a purge then waits to bump, the
// next batch is refused, and the dataset's vg1 rows are wiped.
func TestVisualGraphBumpPendingAfterAMutationWipes(t *testing.T) {
	e := newVGEnv(t)
	e.oldRow()
	e.barriers["pending"] = func() {
		if err := RaiseBumpPending(context.Background(), "kb1"); err != nil {
			t.Error(err)
		}
	}
	run, _ := e.run(context.Background(), acquireStep(), upsertStep(1, "doc1"), barrierStep("pending"), upsertStep(2, "doc1"),
		resultStep("error", "boom", false))
	wantOutcome(t, run, VisualGraphSuperseded)
	wantStatuses(t, e, 200, 200, 200, 403, 0)
	if !run.Mutated || !run.Wiped || len(e.store.graphRows()) != 0 {
		t.Fatalf("run %+v rows %v", run, e.store.graphRows())
	}
}

// TestRunnerVisualGraphInput pins the build's resolved inputs, one cell per
// vision shape: the profile's parser_config as the dataset's, the dataset's
// language, the profile's settings generation and the live one, the
// embedding model, the fork's text sparse settings, and the vision model of
// the dataset's vision_retrieval_id exactly when VisualGraphNeedsVision; a
// dataset without a fork profile and a model that does not resolve are
// errors.
func TestRunnerVisualGraphInput(t *testing.T) {
	lang := "English"
	kb := &entity.Knowledgebase{ID: "trial-kb", TenantID: "trial-tenant", EmbdID: "embd", Language: &lang}
	for name, c := range map[string]struct {
		config     entity.JSONMap
		wantVision bool
	}{
		"no vision":   {entity.JSONMap{"visual_graph_enabled": true, "vision_retrieval_id": "v@i@p"}, false},
		"align_k":     {entity.JSONMap{"visual_graph_enabled": true, "visual_graph_align_k": 8, "vision_retrieval_id": "v@i@p"}, true},
		"text budget": {entity.JSONMap{"visual_graph_enabled": true, "visual_graph_text_vision_budget": "2000", "vision_retrieval_id": "v@i@p"}, true},
	} {
		t.Run(name, func(t *testing.T) {
			store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1, ParserConfig: c.config,
				SettingsGeneration: 4}, generations: []int64{5}}
			models := &fakeModels{}
			r := &Runner{Store: store, Models: models, QdrantTextSparse: worker.QdrantSettings{SparseModel: "x"}}
			in, err := r.VisualGraphInput(t.Context(), kb)
			if err != nil {
				t.Fatal(err)
			}
			if in.TenantID != "trial-tenant" || in.KBID != "trial-kb" || in.Language != "English" ||
				!reflect.DeepEqual(in.KBParserConfig, map[string]any(c.config)) || in.SettingsGeneration != 4 ||
				in.ModelConfig.LLMName != "m" || models.embedAsked != 1 || !reflect.DeepEqual(in.Settings.Qdrant, worker.QdrantSettings{SparseModel: "x"}) {
				t.Fatalf("input %+v (embeddings asked %d)", in, models.embedAsked)
			}
			if live, err := in.CurrentGeneration(t.Context()); err != nil || live != 5 {
				t.Fatalf("live generation %d, %v", live, err)
			}
			if got := in.VisionModelConfig != nil; got != c.wantVision {
				t.Fatalf("vision slot %v, want %v (asked %v)", got, c.wantVision, models.asked)
			}
			if c.wantVision && (in.VisionModelConfig.Ref != "v@i@p" || !reflect.DeepEqual(models.asked, []string{"trial-tenant|v@i@p"})) {
				t.Fatalf("vision model %+v asked %v", in.VisionModelConfig, models.asked)
			}
		})
	}
	if _, err := (&Runner{Store: &fakeStore{}, Models: &fakeModels{}}).VisualGraphInput(t.Context(), kb); err == nil {
		t.Fatal("a dataset without a fork profile must be refused")
	}
	profile := &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1}
	if _, err := (&Runner{Store: &fakeStore{profile: profile}, Models: &fakeModels{embeddingErr: errors.New("down")}}).
		VisualGraphInput(t.Context(), kb); err == nil {
		t.Fatal("an unresolved embedding model must be an error")
	}
}

// TestVisualGraphFenceBackendErrorIsAFailure pins the fence's backend arm: a
// Kvrocks error is a 502, never a refusal.
func TestVisualGraphFenceBackendErrorIsAFailure(t *testing.T) {
	e := newVGEnv(t)
	previous := BumpPending
	t.Cleanup(func() { BumpPending = previous })
	BumpPending = func(context.Context, string) (bool, error) { return false, errors.New("kvrocks down") }
	run, _ := e.run(context.Background(), acquireStep(), upsertStep(1, "doc1"), resultStep("error", "boom", false))
	wantOutcome(t, run, VisualGraphFailed)
	wantStatuses(t, e, 200, 502, 0)
	if !strings.Contains(run.Backend, "kvrocks down") || run.Refusal != nil {
		t.Fatalf("backend %q refusal %v", run.Backend, run.Refusal)
	}
}

// TestVisualGraphTokenReadOpensItsTransactionUnderTheFence pins §10.1 row 4's
// mutation side: each mutation's token read runs in a transaction begun after
// the fence lock is held and before it is released.
func TestVisualGraphTokenReadOpensItsTransactionUnderTheFence(t *testing.T) {
	e := newVGEnv(t)
	previous := vgBuildFenceLocks
	t.Cleanup(func() { vgBuildFenceLocks = previous })
	vgBuildFenceLocks = func(kbID, owner string) (Lock, error) {
		lock, err := previous(kbID, owner)
		return fenceLogLock{Lock: lock, log: e.events.add}, err
	}
	e.barriers["mark"] = func() { e.events.add("mark") }
	run, err := e.run(context.Background(), acquireStep(), barrierStep("mark"), upsertStep(1, "doc1"), upsertStep(2, "doc1"),
		resultStep("ok", "", false))
	if err != nil {
		t.Fatal(err)
	}
	wantOutcome(t, run, VisualGraphSuccess)
	events := e.events.snapshot()
	mark := slices.Index(events, "mark")
	if got := events[mark+1:]; !reflect.DeepEqual(got, []string{"fence acquire", "begin", "fence release", "fence acquire",
		"begin", "fence release"}) {
		t.Fatalf("events after the mark: %v", got)
	}
}

// TestVGBuildFenceBoundsTheWaitTheReadAndTheForward pins review r1 B-F2 on
// the real fence: a mutation waits for the fence lock at most
// vgBuildFenceWait (not the purges' wait), and its token read and its forward
// run under one deadline at most vgBuildForwardTimeout away.
func TestVGBuildFenceBoundsTheWaitTheReadAndTheForward(t *testing.T) {
	e := newVGEnv(t)
	fence := &vgFence{db: e.db, kb: "kb1", token: e.in.Token, owner: "vg-test", alive: func() bool { return true }}
	var readDeadline []bool
	if err := e.db.Callback().Query().Before("gorm:query").Register("test:deadline", func(tx *gorm.DB) {
		_, ok := tx.Statement.Context.Deadline()
		readDeadline = append(readDeadline, ok)
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = e.db.Callback().Query().Remove("test:deadline") })
	var forwardDeadline time.Time
	start := time.Now()
	if err := fence.run(context.Background(), func(ctx context.Context) error {
		forwardDeadline, _ = ctx.Deadline()
		return nil
	}); err != nil {
		t.Fatal(err)
	}
	if forwardDeadline.IsZero() || forwardDeadline.After(start.Add(vgBuildForwardTimeout+time.Second)) {
		t.Fatalf("forward deadline %v, want within %v", forwardDeadline, vgBuildForwardTimeout)
	}
	if len(readDeadline) == 0 || slices.Contains(readDeadline, false) {
		t.Fatalf("token read deadlines %v, want every query bounded", readDeadline)
	}

	previousBuild, previousFence := vgBuildFenceWait, vgFenceWait
	t.Cleanup(func() { vgBuildFenceWait, vgFenceWait = previousBuild, previousFence })
	vgBuildFenceWait, vgFenceWait = 300*time.Millisecond, 10*time.Second
	holder, err := VGFenceLocks("kb1", "purge")
	if err != nil {
		t.Fatal(err)
	}
	if ok, err := holder.AcquireWithin(context.Background()); !ok || err != nil {
		t.Fatalf("fence held elsewhere: %v %v", ok, err)
	}
	start = time.Now()
	err = fence.run(context.Background(), func(context.Context) error {
		t.Error("forwarded while the fence was held elsewhere")
		return nil
	})
	if !errors.Is(err, ErrLeaseUnavailable) || time.Since(start) > 3*time.Second {
		t.Fatalf("contended mutation: %v after %v; want ErrLeaseUnavailable within the build wait", err, time.Since(start))
	}
}

// TestVisualGraphPendingPurgeGetsTheFenceWithinOneMutation pins P25d's
// gateway half: a purge that starts waiting while a mutation holds the fence
// is not overtaken by the next back-to-back mutation; it bumps, and every later
// mutation is refused.
func TestVisualGraphPendingPurgeGetsTheFenceWithinOneMutation(t *testing.T) {
	e := newVGEnv(t)
	purged := make(chan struct{})
	e.store.onPut = func(n int) {
		if n != 1 {
			return
		}
		go func() {
			defer close(purged)
			e.purge("docA")
		}()
		deadline := time.Now().Add(5 * time.Second)
		for {
			if pending, err := BumpPending(context.Background(), "kb1"); err == nil && pending {
				return
			}
			if time.Now().After(deadline) {
				t.Error("the purge never counted itself pending")
				return
			}
			time.Sleep(time.Millisecond)
		}
	}
	e.barriers["purged"] = func() {
		select {
		case <-purged:
		case <-time.After(10 * time.Second):
			t.Error("the purge did not get the fence")
		}
	}
	run, err := e.run(context.Background(), acquireStep(), upsertStep(1, "docA"), upsertStep(2, "docA"), barrierStep("purged"),
		upsertStep(3, "docA"), resultStep("error", "boom", false))
	if err == nil {
		t.Fatal("want a refused build")
	}
	wantStatuses(t, e, 200, 200, 403, 200, 403, 0)
	if e.store.putCount() != 1 {
		t.Fatalf("puts %d: a mutation overtook the pending purge", e.store.putCount())
	}
	wantOutcome(t, run, VisualGraphSuperseded)
	if !run.Wiped || len(e.store.graphRows()) != 0 {
		t.Fatalf("run %+v rows %v", run, e.store.graphRows())
	}
}

// TestVisualGraphSidecarStartFailureIsFailed pins the start failure: failed,
// no mutation, no wipe, the old graph intact.
func TestVisualGraphSidecarStartFailureIsFailed(t *testing.T) {
	e := newVGEnv(t)
	old := e.oldRow()
	e.sidecar.Command.Executable = "relative/python"
	run, err := e.sidecar.VisualGraph(context.Background(), e.in)
	if !errors.Is(err, visioncanonical.ErrConfig) {
		t.Fatalf("err %v", err)
	}
	wantOutcome(t, run, VisualGraphFailed)
	if run.Mutated || run.Wiped || !reflect.DeepEqual(e.store.graphRows(), []string{old}) {
		t.Fatalf("run %+v rows %v", run, e.store.graphRows())
	}
}

// TestVisualGraphServerLetsAcquireWaitPastTheReadTimeout pins the gateway
// server's bounds: no whole-request ReadTimeout (net/http would cancel an
// acquire() request's context when it passes, long before IndexBudget), a
// bounded header read.
func TestVisualGraphServerLetsAcquireWaitPastTheReadTimeout(t *testing.T) {
	server := visualGraphServer(http.NotFoundHandler())
	if server.ReadTimeout != 0 || server.ReadHeaderTimeout <= 0 || server.WriteTimeout != 0 {
		t.Fatalf("read %v, header %v, write %v", server.ReadTimeout, server.ReadHeaderTimeout, server.WriteTimeout)
	}
}

// TestVisualGraphRefusesAnEngineWithoutTheWipe pins the precondition: a build
// whose engine cannot wipe never starts.
func TestVisualGraphRefusesAnEngineWithoutTheWipe(t *testing.T) {
	e := newVGEnv(t)
	e.in.Engine = nil
	run, err := e.run(context.Background(), acquireStep(), upsertStep(1, "doc1"), resultStep("ok", "", false))
	if err == nil || run.Outcome != VisualGraphFailed || e.report != nil {
		t.Fatalf("run %+v err %v report %v", run, err, e.report)
	}
}
