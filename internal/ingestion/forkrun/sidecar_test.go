package forkrun

import (
	"bytes"
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"reflect"
	"strings"
	"sync"
	"testing"
	"time"

	"ragflow/internal/engine/qdrant"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/visioncanonical"
)

const indexHelperEnv = "FORKRUN_INDEX_HELPER=1"

// TestForkIndexHelperProcess is the fake index-mode sidecar the Index tests
// run as a child process: it upserts the request's first row through the
// gateway, then waits to be killed.
func TestForkIndexHelperProcess(t *testing.T) {
	if os.Getenv("FORKRUN_INDEX_HELPER") != "1" {
		return
	}
	var request visioncanonical.IndexRequest
	if err := json.NewDecoder(os.Stdin).Decode(&request); err != nil {
		os.Exit(3)
	}
	var row struct {
		ID string `json:"id"`
	}
	_ = json.Unmarshal(request.Chunks[0], &row)
	storage, _ := qdrant.StorageID(row.ID)
	body := fmt.Sprintf(`{"points":[{"id":%q,"vector":{"dense":[0.1],"sparse":{"indices":[],"values":[]},"text_lexical":{"indices":[],"values":[]}},"payload":{"id":%q,"kb_id":%q,"doc_id":%q,"available_int":1}}]}`,
		fmt.Sprint(storage), row.ID, request.Scope.KBID, request.Scope.DocID)
	req, _ := http.NewRequest(http.MethodPut, request.GatewayURL+"/qdrant/collections/"+request.Collection+"/points?wait=true",
		strings.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	resp, err := http.DefaultClient.Do(req)
	if err != nil || resp.StatusCode != http.StatusOK {
		os.Exit(4)
	}
	time.Sleep(time.Minute)
	os.Exit(5)
}

type recordingQdrant struct {
	mu       sync.Mutex
	paths    []string
	upserted chan struct{}
	once     sync.Once
}

func (q *recordingQdrant) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	_, _ = io.Copy(io.Discard, r.Body)
	q.mu.Lock()
	q.paths = append(q.paths, r.Method+" "+r.URL.Path)
	q.mu.Unlock()
	if r.Method == http.MethodPut {
		q.once.Do(func() { close(q.upserted) })
	}
	w.Header().Set("Content-Type", "application/json")
	_, _ = w.Write([]byte(`{"result":{"status":"ok"},"status":"ok"}`))
}

func (q *recordingQdrant) snapshot() []string {
	q.mu.Lock()
	defer q.mu.Unlock()
	return append([]string(nil), q.paths...)
}

func (q *recordingQdrant) deletes() []string {
	q.mu.Lock()
	defer q.mu.Unlock()
	var out []string
	for _, p := range q.paths {
		if strings.HasSuffix(p, "/points/delete") {
			out = append(out, p)
		}
	}
	return out
}

type noState struct{}

func (noState) Get(context.Context, string) ([]forkindex.StateRow, error) { return nil, nil }
func (noState) Insert(context.Context, forkindex.StateRow) error          { return nil }
func (noState) Update(context.Context, forkindex.StateRow) error          { return nil }
func (noState) Delete(context.Context, string) error                      { return nil }

type noTasks struct{}

func (noTasks) ChunkIDs(context.Context, string) (*string, error)  { return nil, nil }
func (noTasks) SetChunkIDs(context.Context, string, *string) error { return nil }

func testIndexLimits() visioncanonical.Limits {
	return visioncanonical.Limits{MaxRequestBytes: 1 << 20, MaxResultBytes: 1 << 20, MaxSourceBytes: 1 << 20,
		MaxObjectBytes: 1 << 20, MaxTotalObjectBytes: 1 << 20, MaxChunks: 10, MaxObjects: 10, MaxIdentifierBytes: 255,
		MaxJSONDepth: 32, MaxNumberBytes: 64, MaxStderrBytes: 1 << 10, Timeout: 30 * time.Second}
}

// runIndexUntilCancelled runs Index with the helper sidecar; once its upsert
// reached Qdrant, end is called to stop the call.
func runIndexUntilCancelled(t *testing.T, ctx context.Context, lock *flakyLock, end func()) (*recordingQdrant, error) {
	t.Helper()
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	q := &recordingQdrant{upserted: make(chan struct{})}
	upstream := httptest.NewServer(q)
	t.Cleanup(upstream.Close)
	sidecar := &ProcessSidecar{
		Admission: permissiveAdmission(),
		Command: visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkIndexHelperProcess$"},
			Env: []string{indexHelperEnv}},
		Limits:     Limits{Index: testIndexLimits()},
		QdrantURL:  upstream.URL,
		HTTPClient: upstream.Client(),
		State:      noState{},
		Tasks:      noTasks{},
		RemoveObj:  func(context.Context, string, string) error { return nil },
		CollectionLock: func(string, time.Duration) Lock {
			return lock
		},
		LockTTL:        150 * time.Millisecond,
		LockRenewEvery: 50 * time.Millisecond,
		StopTimeout:    5 * time.Second,
	}
	go func() {
		select {
		case <-q.upserted:
			end()
		case <-time.After(20 * time.Second):
		}
	}()
	row, _ := json.Marshal(map[string]any{"id": "89ec5e71634ee480"})
	scope := visioncanonical.Scope{TenantID: "t1", KBID: "kb1", DocID: "doc1", Generation: "g1"}
	_, err = sidecar.Index(ctx, visioncanonical.IndexRequest{Schema: visioncanonical.IndexSchema, RequestID: "r1", Scope: scope,
		Profile: "p", Task: json.RawMessage(`{}`), Chunks: []json.RawMessage{row}, Collection: "ragflow_t1"},
		IndexAttempt{CurrentGeneration: noSettingsChange, TenantID: "t1", Collection: "ragflow_t1", KBID: "kb1", DocID: "doc1", TaskID: "task1", DocEnabled: true,
			Chunks: []json.RawMessage{bytes.Clone(row)}})
	return q, err
}

// TestIndexSkipsCompensationAfterALostLease pins L24: once the lease is lost
// another owner may be writing the same point ids, so the attempt's points are
// left to the next owner's purge instead of compensated.
func TestIndexSkipsCompensationAfterALostLease(t *testing.T) {
	lock := &flakyLock{}
	lock.renew.Store(true)
	q, err := runIndexUntilCancelled(t, context.Background(), lock, func() { lock.renew.Store(false) })
	if !LeaseLost(context.Background(), err) {
		t.Fatalf("Index error = %v; want a lost lease", err)
	}
	if deletes := q.deletes(); len(deletes) != 0 {
		t.Fatalf("compensated after a lost lease: %v", deletes)
	}
}

// TestIndexCompensatesACancelledAttempt is the counterpart: a cancelled call
// whose lease was held removes the points it wrote.
func TestIndexCompensatesACancelledAttempt(t *testing.T) {
	lock := &flakyLock{}
	lock.renew.Store(true)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	q, err := runIndexUntilCancelled(t, ctx, lock, cancel)
	if err == nil || LeaseLost(context.Background(), err) || !errors.Is(err, context.Canceled) {
		t.Fatalf("Index error = %v; want a plain cancellation", err)
	}
	if deletes := q.deletes(); len(deletes) != 1 {
		t.Fatalf("compensating deletes = %v; want one", deletes)
	}
}

// TestForkIndexRefuseHelperProcess is a fake index-mode sidecar that sends the
// gateway a point outside the attempt, is refused, and fails with a bare code
// as the real sidecar's failure_code does.
func TestForkIndexRefuseHelperProcess(t *testing.T) {
	if os.Getenv("FORKRUN_INDEX_HELPER") != "refuse" {
		return
	}
	var request visioncanonical.IndexRequest
	if err := json.NewDecoder(os.Stdin).Decode(&request); err != nil {
		os.Exit(3)
	}
	body := fmt.Sprintf(`{"points":[{"id":"ffffffff-ffff-ffff-ffff-ffffffffffff","vector":{"dense":[0.1]},"payload":{"id":"foreign","kb_id":%q,"doc_id":%q,"available_int":1}}]}`,
		request.Scope.KBID, request.Scope.DocID)
	req, _ := http.NewRequest(http.MethodPut, request.GatewayURL+"/qdrant/collections/"+request.Collection+"/points?wait=true",
		strings.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	resp, err := http.DefaultClient.Do(req)
	if err != nil || resp.StatusCode != http.StatusForbidden {
		os.Exit(4)
	}
	os.Exit(7)
}

// TestIndexNamesTheGatewayRefusal pins D-1: when the sidecar's call fails
// after the gateway refused a request, Index returns the refusal (typed, named)
// together with the sidecar's own failure.
func TestIndexNamesTheGatewayRefusal(t *testing.T) {
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	q := &recordingQdrant{upserted: make(chan struct{})}
	upstream := httptest.NewServer(q)
	t.Cleanup(upstream.Close)
	lock := &flakyLock{}
	lock.renew.Store(true)
	sidecar := &ProcessSidecar{
		Admission: permissiveAdmission(),
		Command: visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkIndexRefuseHelperProcess$"},
			Env: []string{"FORKRUN_INDEX_HELPER=refuse"}},
		Limits: Limits{Index: testIndexLimits()}, QdrantURL: upstream.URL, HTTPClient: upstream.Client(),
		State: noState{}, Tasks: noTasks{}, RemoveObj: func(context.Context, string, string) error { return nil },
		CollectionLock: func(string, time.Duration) Lock { return lock },
		LockTTL:        time.Minute, LockRenewEvery: 20 * time.Second, StopTimeout: 5 * time.Second,
	}
	row, _ := json.Marshal(map[string]any{"id": "89ec5e71634ee480"})
	scope := visioncanonical.Scope{TenantID: "t1", KBID: "kb1", DocID: "doc1", Generation: "g1"}
	_, err = sidecar.Index(context.Background(), visioncanonical.IndexRequest{Schema: visioncanonical.IndexSchema, RequestID: "r1",
		Scope: scope, Profile: "p", Task: json.RawMessage(`{}`), Chunks: []json.RawMessage{row}, Collection: "ragflow_t1"},
		IndexAttempt{CurrentGeneration: noSettingsChange, TenantID: "t1", Collection: "ragflow_t1", KBID: "kb1", DocID: "doc1", TaskID: "task1", DocEnabled: true,
			Chunks: []json.RawMessage{bytes.Clone(row)}})
	var refusal *forkindex.Refusal
	if !errors.As(err, &refusal) || refusal.Reason != "point id outside this attempt" {
		t.Fatalf("Index error = %v; want the gateway's refusal", err)
	}
	if msg := err.Error(); strings.HasPrefix(msg, "gateway refused") || !strings.Contains(msg, " (after gateway refusal: gateway refused: point id outside this attempt)") {
		t.Fatalf("message = %q; want the sidecar's failure first and the refusal named as context", msg)
	}
	for _, path := range q.snapshot() {
		if strings.HasPrefix(path, "PUT ") && strings.HasSuffix(path, "/points") {
			t.Fatalf("refused request reached Qdrant: %v", q.snapshot())
		}
	}
}

// earlyCheckSidecar is a sidecar whose command does not exist, so a range that
// passes the early check fails at the process start with another error, after
// the locks events show.
func earlyCheckSidecar(t *testing.T, qdrantURL string, reg *memLocks) *ProcessSidecar {
	t.Helper()
	return &ProcessSidecar{Admission: permissiveAdmission(), QdrantURL: qdrantURL, HTTPClient: http.DefaultClient, Command: visioncanonical.Command{Executable: "/nonexistent/sidecar"},
		Limits: Limits{Index: testIndexLimits()}, State: noState{}, Tasks: noTasks{}, RemoveObj: func(context.Context, string, string) error { return nil },
		VisionLock:     func(key string, _ time.Duration) Lock { return reg.lock(key, time.Second) },
		CollectionLock: func(key string, _ time.Duration) Lock { return reg.lock(key, time.Second) },
		LockTTL:        time.Minute, LockRenewEvery: 20 * time.Second, StopTimeout: time.Second}
}

func earlyCheckIndex(sidecar *ProcessSidecar, vision *VisionAttempt) error {
	_, err := sidecar.Index(context.Background(),
		visioncanonical.IndexRequest{VisionModelConfig: &visioncanonical.VisionModelConfig{}},
		IndexAttempt{TenantID: "t1", Collection: "ragflow_t1", Vision: vision, CurrentGeneration: noSettingsChange})
	return err
}

// TestIndexRefusesChangedVisionSettingsBeforeAnyCall pins D-1: a range whose
// settings differ from the dataset's record fails with the named mismatch
// after the vision lease and before the tenant lock, the gateway and the
// sidecar process.
func TestIndexRefusesChangedVisionSettingsBeforeAnyCall(t *testing.T) {
	server := existsServer(t, func() (int, bool) { return http.StatusOK, true })
	recorded := visionSettings().Map()
	requested := visionSettings().Map()
	requested["vision_quantization"] = "binary"
	rec := &settingsRecord{record: recorded}
	vision := rec.attempt()
	vision.Settings = requested
	reg := newMemLocks()
	sidecar := earlyCheckSidecar(t, server.URL, reg)
	err := earlyCheckIndex(sidecar, vision)
	var mismatch *VisionSettingsMismatch
	if !errors.As(err, &mismatch) || mismatch.Key != "vision_quantization" || mismatch.Recorded != "int8" || mismatch.Requested != "binary" {
		t.Fatalf("Index error = %v; want the mismatch naming vision_quantization", err)
	}
	if msg := err.Error(); !strings.Contains(msg, "vision_quantization") || !strings.Contains(msg, `"binary"`) || !strings.Contains(msg, `"int8"`) {
		t.Fatalf("message = %q; want the setting and both values", msg)
	}
	if len(rec.writes) != 0 {
		t.Fatalf("the early check recorded settings: %v", rec.writes)
	}
	if want := []string{"acquire " + VisionRuntimeLease, "release " + VisionRuntimeLease}; !reflect.DeepEqual(reg.snapshot(), want) {
		t.Fatalf("lock events = %v; want the vision lease taken and released, the tenant lock never taken", reg.snapshot())
	}

	// Equal settings pass the early check and reach the tenant lock.
	reg = newMemLocks()
	sidecar = earlyCheckSidecar(t, server.URL, reg)
	vision.Settings = recorded
	if err := earlyCheckIndex(sidecar, vision); err == nil || errors.As(err, &mismatch) {
		t.Fatalf("matching settings: err = %v; want the later failure at the process start", err)
	}
	if !containsEvent(reg.snapshot(), "acquire forkindex_ragflow_t1") {
		t.Fatalf("lock events = %v; want the tenant lock taken after the early check", reg.snapshot())
	}
}

func containsEvent(events []string, want string) bool {
	for _, event := range events {
		if event == want {
			return true
		}
	}
	return false
}

// TestEarlySettingsCheckLeavesUnclearStatesToTheGateway pins that the early
// check refuses nothing it cannot prove: a missing collection, an unreachable
// Qdrant, an unreadable record and an unrecorded collection all pass to the
// tenant lock, where the gateway's own check decides. None of them records.
func TestEarlySettingsCheckLeavesUnclearStatesToTheGateway(t *testing.T) {
	requested := visionSettings().Map()
	requested["vision_quantization"] = "binary"
	other := visionSettings().Map()
	for name, c := range map[string]struct {
		status int
		exists bool
		rec    *settingsRecord
	}{
		"collection does not exist": {http.StatusOK, false, &settingsRecord{record: other}},
		"qdrant unreachable":        {http.StatusInternalServerError, true, &settingsRecord{record: other}},
		"record unreadable":         {http.StatusOK, true, &settingsRecord{readErr: errors.New("db down")}},
		"collection unrecorded":     {http.StatusOK, true, &settingsRecord{}},
	} {
		t.Run(name, func(t *testing.T) {
			server := existsServer(t, func() (int, bool) { return c.status, c.exists })
			vision := c.rec.attempt()
			vision.Settings = requested
			reg := newMemLocks()
			err := earlyCheckIndex(earlyCheckSidecar(t, server.URL, reg), vision)
			var mismatch *VisionSettingsMismatch
			if err == nil || errors.As(err, &mismatch) {
				t.Fatalf("err = %v; want the later failure at the process start", err)
			}
			if !containsEvent(reg.snapshot(), "acquire forkindex_ragflow_t1") || len(c.rec.writes) != 0 {
				t.Fatalf("lock events = %v, writes = %v; want the tenant lock reached and nothing recorded", reg.snapshot(), c.rec.writes)
			}
		})
	}
}

// TestForkIndexSettingsHelperProcess is a fake index-mode sidecar that sends
// the gateway the vision collection create; the settings check behind it
// fails or is not admitted, and the fake exits with a bare code like the real
// sidecar.
func TestForkIndexSettingsHelperProcess(t *testing.T) {
	mode := os.Getenv("FORKRUN_INDEX_HELPER")
	if mode != "settings" && mode != "settings-message" {
		return
	}
	var request visioncanonical.IndexRequest
	if err := json.NewDecoder(os.Stdin).Decode(&request); err != nil {
		os.Exit(3)
	}
	raw, err := os.ReadFile("../forkindex/testdata/vision_qdrant_bodies.json")
	if err != nil {
		os.Exit(3)
	}
	var recorded struct {
		Cases map[string][]struct{ Body json.RawMessage }
	}
	if json.Unmarshal(raw, &recorded) != nil {
		os.Exit(3)
	}
	req, _ := http.NewRequest(http.MethodPut, request.GatewayURL+"/qdrant/collections/"+request.Collection+"_kb1_vision",
		bytes.NewReader(recorded.Cases["create_none_g0"][0].Body))
	req.Header.Set("Content-Type", "application/json")
	resp, err := http.DefaultClient.Do(req)
	if err != nil || resp.StatusCode < 400 {
		os.Exit(4)
	}
	if mode == "settings-message" {
		// The real sidecar after the fork's progress(-1): the failure document
		// on stdout, the code on stderr.
		document, _ := json.Marshal(map[string]string{"schema": "fork-failure.v1", "progress_msg": "Insert chunk error: " + forkMessage})
		_, _ = os.Stdout.Write(append(document, '\n'))
		_, _ = os.Stderr.WriteString("canonical: parser_failure\n")
		os.Exit(1)
	}
	os.Exit(7)
}

// TestIndexSettingsVerdictsAreRefusals pins that the gate's verdicts (a
// changed setting, an unrecorded collection) reach the gateway as refusals: the
// typed mismatch stays reachable through Index's error. The early check sees
// the matching record on its read; the gate's read then differs.
func TestIndexSettingsVerdictsAreRefusals(t *testing.T) {
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	quantNone := visionSettings().Map()
	quantNone["vision_quantization"] = "none"
	changed := visionSettings().Map()
	changed["vision_quantization"] = "binary"
	for name, later := range map[string]map[string]string{"changed": changed, "unrecorded": nil} {
		t.Run(name, func(t *testing.T) {
			upstream := existsServer(t, func() (int, bool) { return http.StatusOK, true })
			request, attempt := visionIndexInputs("t1")
			attempt.Vision.Settings = quantNone
			reads := 0
			attempt.Vision.Recorded = func(context.Context) (map[string]string, error) {
				reads++
				if reads == 1 {
					return quantNone, nil
				}
				return later, nil
			}
			sidecar := leaseSidecar(t, newMemLocks(), upstream.URL, executable, time.Second)
			sidecar.Command = visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkIndexSettingsHelperProcess$"},
				Env: []string{"FORKRUN_INDEX_HELPER=settings"}}
			sidecar.LockTTL, sidecar.LockRenewEvery = time.Minute, 20*time.Second
			_, err := sidecar.Index(context.Background(), request, attempt)
			var refusal *forkindex.Refusal
			var mismatch *VisionSettingsMismatch
			if !errors.As(err, &refusal) || refusal.Status != http.StatusForbidden {
				t.Fatalf("Index error = %v; want the gateway's 403 refusal", err)
			}
			if name == "changed" && (!errors.As(err, &mismatch) || mismatch.Key != "vision_quantization") {
				t.Fatalf("Index error = %v; want the typed mismatch reachable", err)
			}
			if name == "unrecorded" && !errors.Is(err, ErrVisionSettingsUnrecorded) {
				t.Fatalf("Index error = %v; want ErrVisionSettingsUnrecorded reachable", err)
			}
		})
	}
}

// TestIndexServesSettingsBackendFailuresAsFailures pins D-1 review 1 and 2: a
// backend failure inside the vision settings gate (a cancelled or timed out
// context, a failing record read or write, Qdrant down) is served as a 5xx,
// never recorded as a refusal, and no context error chain reaches the Index
// error, which would make the task STOPPED "by user".
func TestIndexServesSettingsBackendFailuresAsFailures(t *testing.T) {
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	quantNone := visionSettings().Map()
	quantNone["vision_quantization"] = "none"
	for name, c := range map[string]struct {
		exists func() (int, bool)
		rec    *settingsRecord
		record error
	}{
		"record read cancelled":      {func() (int, bool) { return http.StatusOK, true }, &settingsRecord{readErr: context.Canceled}, nil},
		"record read deadline":       {func() (int, bool) { return http.StatusOK, true }, &settingsRecord{readErr: fmt.Errorf("read: %w", context.DeadlineExceeded)}, nil},
		"record write deadline":      {func() (int, bool) { return http.StatusOK, false }, &settingsRecord{}, fmt.Errorf("write: %w", context.DeadlineExceeded)},
		"exists check failed":        {func() (int, bool) { return http.StatusInternalServerError, false }, &settingsRecord{}, nil},
		"record read plain failure":  {func() (int, bool) { return http.StatusOK, true }, &settingsRecord{readErr: errors.New("db down")}, nil},
		"record write cancelled":     {func() (int, bool) { return http.StatusOK, false }, &settingsRecord{}, context.Canceled},
		"record write plain failure": {func() (int, bool) { return http.StatusOK, false }, &settingsRecord{}, errors.New("db down")},
		"exists check unavailable":   {func() (int, bool) { return http.StatusServiceUnavailable, true }, &settingsRecord{}, nil},
	} {
		t.Run(name, func(t *testing.T) {
			q := &recordingQdrant{upserted: make(chan struct{})}
			existsFront := existsServer(t, c.exists)
			// Qdrant: the exists probe goes to the exists server; every other
			// request is recorded.
			upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if strings.HasSuffix(r.URL.Path, "/exists") {
					existsFront.Config.Handler.ServeHTTP(w, r)
					return
				}
				q.ServeHTTP(w, r)
			}))
			t.Cleanup(upstream.Close)
			request, attempt := visionIndexInputs("t1")
			attempt.Vision.Settings = quantNone
			attempt.Vision.Recorded = func(context.Context) (map[string]string, error) { return c.rec.record, c.rec.readErr }
			attempt.Vision.Record = func(context.Context, map[string]string) error { return c.record }
			reg := newMemLocks()
			sidecar := leaseSidecar(t, reg, upstream.URL, executable, time.Second)
			sidecar.Command = visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkIndexSettingsHelperProcess$"},
				Env: []string{"FORKRUN_INDEX_HELPER=settings"}}
			sidecar.LockTTL, sidecar.LockRenewEvery = time.Minute, 20*time.Second
			_, err := sidecar.Index(context.Background(), request, attempt)
			if err == nil {
				t.Fatal("Index succeeded")
			}
			var refusal *forkindex.Refusal
			if !strings.Contains(err.Error(), "after gateway backend failure: ") {
				t.Fatalf("Index error = %v; the backend failure's text must reach the task log", err)
			}
			if errors.As(err, &refusal) || strings.Contains(err.Error(), "gateway refused") {
				t.Fatalf("Index error = %v; a backend failure was recorded as a gateway refusal", err)
			}
			if errors.Is(err, context.Canceled) || errors.Is(err, context.DeadlineExceeded) {
				t.Fatalf("Index error = %v; satisfies a context error, which the ingestor reads as a user stop", err)
			}
			for _, path := range q.snapshot() {
				if strings.HasPrefix(path, "PUT ") {
					t.Fatalf("a failed settings check reached Qdrant: %v", q.snapshot())
				}
			}
		})
	}
}

// TestForkIndexCacheHelperProcess is a fake index-mode sidecar with a chat model:
// it asks the cache route for a model that is not the attempt's, then reports
// one cache error like the real adapters do.
func TestForkIndexCacheHelperProcess(t *testing.T) {
	if os.Getenv("FORKRUN_INDEX_CACHE_HELPER") != "1" {
		return
	}
	var request visioncanonical.IndexRequest
	if err := json.NewDecoder(os.Stdin).Decode(&request); err != nil {
		os.Exit(3)
	}
	var body bytes.Buffer
	for _, part := range []string{"another-model", "s", "u", "{}"} {
		var size [4]byte
		binary.BigEndian.PutUint32(size[:], uint32(len(part)))
		body.Write(size[:])
		body.WriteString(part)
	}
	req, _ := http.NewRequest(http.MethodGet, request.GatewayURL+"/llm_cache", &body)
	resp, err := http.DefaultClient.Do(req)
	if err != nil || resp.StatusCode != http.StatusForbidden {
		os.Exit(4)
	}
	fmt.Println(`{"schema":"fork-index.v1","request_id":"r1","scope":{"tenant_id":"t1","kb_id":"kb1","doc_id":"doc1","generation":"g1"},` +
		`"profile":"p","token_count":4,"vector_size":2048,"chunk_count":1,"embedding_events":[{"texts":1,"outcome":"ok"}],` +
		`"accounting":{"token_count":4,"chunk_count":1,"duration":0},"cache_errors":1}`)
	os.Exit(0)
}

// The gateway's cache refusals come back with the range's result, counted by
// reason, and the sidecar's reply is otherwise untouched.
func TestIndexReturnsTheGatewayCacheRefusals(t *testing.T) {
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	upstream := httptest.NewServer(&recordingQdrant{upserted: make(chan struct{})})
	t.Cleanup(upstream.Close)
	sidecar := &ProcessSidecar{
		Admission: permissiveAdmission(),
		Command: visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkIndexCacheHelperProcess$"},
			Env: []string{"FORKRUN_INDEX_CACHE_HELPER=1"}},
		Limits: Limits{Index: testIndexLimits()}, QdrantURL: upstream.URL, HTTPClient: upstream.Client(), State: noState{}, Tasks: noTasks{},
		RemoveObj:      func(context.Context, string, string) error { return nil },
		CollectionLock: func(string, time.Duration) Lock { return &flakyLock{} },
		LockTTL:        time.Second, LockRenewEvery: 100 * time.Millisecond, StopTimeout: 5 * time.Second,
	}
	cache := newMemLLMCache()
	row, _ := json.Marshal(map[string]any{"id": "89ec5e71634ee480"})
	scope := visioncanonical.Scope{TenantID: "t1", KBID: "kb1", DocID: "doc1", Generation: "g1"}
	chat := &visioncanonical.ChatModelConfig{Ref: "chat-model@default@F", LLMFactory: "F", LLMName: "chat-model", ModelType: "chat",
		APIBase: "http://chat-stub:8080", MaxTokens: 8192, Mode: "stub"}
	result, err := sidecar.Index(context.Background(), visioncanonical.IndexRequest{Schema: visioncanonical.IndexSchema, RequestID: "r1",
		Scope: scope, Profile: "p", Task: json.RawMessage(`{}`), Chunks: []json.RawMessage{row}, Collection: "ragflow_t1", ChatModelConfig: chat},
		IndexAttempt{CurrentGeneration: noSettingsChange, TenantID: "t1", Collection: "ragflow_t1", KBID: "kb1", DocID: "doc1", TaskID: "task1", DocEnabled: true, Chunks: []json.RawMessage{bytes.Clone(row)},
			Chat: &ChatAttempt{Model: forkindex.ChatModel{Name: "chat-model", Mode: "stub", InputLimit: maxIndexRequest}, Get: cache.Get, Set: cache.Set}})
	if err != nil {
		t.Fatal(err)
	}
	if result.CacheErrors == nil || *result.CacheErrors != 1 || !reflect.DeepEqual(result.CacheRefusals, map[string]int{forkindex.CacheModel: 1}) {
		t.Fatalf("cache errors %v, refusals %v; want the sidecar's count and the gateway's wrong-model refusal", result.CacheErrors, result.CacheRefusals)
	}
}

// TestForkIndexTOCHelperProcess is a fake index-mode sidecar with a chat model: it
// upserts the one row through the gateway, then (per FORKRUN_INDEX_TOC_HELPER) the
// fork's TOC copy of it, and reports the TOC the mode names.
func TestForkIndexTOCHelperProcess(t *testing.T) {
	mode := os.Getenv("FORKRUN_INDEX_TOC_HELPER")
	if mode == "" {
		return
	}
	var request visioncanonical.IndexRequest
	if err := json.NewDecoder(os.Stdin).Decode(&request); err != nil {
		os.Exit(3)
	}
	put := func(point map[string]any) bool {
		body, _ := json.Marshal(map[string]any{"points": []any{point}})
		req, _ := http.NewRequest(http.MethodPut, request.GatewayURL+"/qdrant/collections/"+request.Collection+"/points?wait=true", bytes.NewReader(body))
		req.Header.Set("Content-Type", "application/json")
		resp, err := http.DefaultClient.Do(req)
		if err != nil {
			os.Exit(4)
		}
		return resp.StatusCode == http.StatusOK
	}
	const rowID = "89ec5e71634ee480"
	storage := func(id string) string { s, _ := qdrant.StorageID(id); return fmt.Sprint(s) }
	source := map[string]any{"id": storage(rowID), "vector": map[string]any{"dense": []any{0.1, 0.2},
		"sparse":       map[string]any{"indices": []any{7}, "values": []any{1.6931471805599454}},
		"text_lexical": map[string]any{"indices": []any{11}, "values": []any{1.5}}},
		"payload": map[string]any{"id": rowID, "kb_id": request.Scope.KBID, "doc_id": request.Scope.DocID, "available_int": 1,
			"page_num_int": []any{1}, "top_int": []any{1}, "content_with_weight": "text"}}
	if !put(source) {
		os.Exit(5)
	}
	content := `[{"level":"1","title":"Text","ids":["` + rowID + `"]}]`
	id := forkindex.TOCChunkID(content, request.Scope.DocID)
	if mode != "no-point" && mode != "no-point-no-report" {
		// The fork re-encodes the TOC row's sparse vector from its content (invariant 171).
		vector := map[string]any{"dense": []any{0.1, 0.2}, "sparse": map[string]any{"indices": []any{3, 9}, "values": []any{1.6931471805599454, 2.09861228866811}},
			"text_lexical": map[string]any{"indices": []any{11}, "values": []any{1.5}}}
		toc := map[string]any{"id": storage(id), "vector": vector, "payload": map[string]any{"id": id, "kb_id": request.Scope.KBID,
			"doc_id": request.Scope.DocID, "available_int": 0, "page_num_int": []any{100000000}, "top_int": []any{1}, "toc_kwd": "toc",
			"content_with_weight": content}}
		if !put(toc) {
			os.Exit(6)
		}
	}
	reported := id
	switch mode {
	case "other-id":
		reported = "0123456789abcdef"
	case "no-report", "no-point-no-report":
		reported = ""
	}
	toc := ""
	if reported != "" {
		toc = `"toc":{"id":"` + reported + `","chunk_num":1,"token_num":0},"credit":{"toc":{"chunk_num":1,"token_num":0}},`
	}
	fmt.Println(`{"schema":"fork-index.v1","request_id":"r1","scope":{"tenant_id":"t1","kb_id":"kb1","doc_id":"doc1","generation":"g1"},` +
		`"profile":"p","token_count":4,"vector_size":2048,"chunk_count":1,"embedding_events":[{"texts":1,"outcome":"ok"}],` +
		`"accounting":{"token_count":4,"chunk_count":1,"duration":0},` + toc + `"cache_errors":0}`)
	os.Exit(0)
}

// The result's TOC chunk is the one TOC point the gateway admitted: the same id,
// or no TOC on both sides. A mismatch fails the attempt, which is compensated
// (the admitted TOC point is deleted with the rows).
func TestIndexChecksTheResultsTOCAgainstTheAdmittedPoint(t *testing.T) {
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	row, _ := json.Marshal(map[string]any{"id": "89ec5e71634ee480", "page_num_int": []any{1}, "top_int": []any{1}})
	scope := visioncanonical.Scope{TenantID: "t1", KBID: "kb1", DocID: "doc1", Generation: "g1"}
	chat := &visioncanonical.ChatModelConfig{Ref: "chat-model@default@F", LLMFactory: "F", LLMName: "chat-model", ModelType: "chat",
		APIBase: "http://chat-stub:8080", MaxTokens: 8192, Mode: "stub"}
	content := `[{"level":"1","title":"Text","ids":["89ec5e71634ee480"]}]`
	admitted := forkindex.TOCChunkID(content, "doc1")
	cases := map[string]struct {
		wantErr   bool
		wantTOC   string
		compensed bool
	}{
		"match":                 {wantTOC: admitted},
		"other id":              {wantErr: true, compensed: true},
		"admitted not shown":    {wantErr: true, compensed: true}, // "no-report": the point went in, the result says nothing
		"reported not admitted": {wantErr: true, compensed: true}, // "no-point": a toc in the result, no point in the gateway
		"neither":               {},                               // "no-point-no-report"
	}
	modes := map[string]string{"match": "match", "other id": "other-id", "admitted not shown": "no-report",
		"reported not admitted": "no-point", "neither": "no-point-no-report"}
	for name, c := range cases {
		t.Run(name, func(t *testing.T) {
			q := &recordingQdrant{upserted: make(chan struct{})}
			upstream := httptest.NewServer(q)
			t.Cleanup(upstream.Close)
			sidecar := &ProcessSidecar{
				Admission: permissiveAdmission(),
				Command: visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkIndexTOCHelperProcess$"},
					Env: []string{"FORKRUN_INDEX_TOC_HELPER=" + modes[name]}},
				Limits: Limits{Index: testIndexLimits()}, QdrantURL: upstream.URL, HTTPClient: upstream.Client(), State: noState{}, Tasks: noTasks{},
				RemoveObj:      func(context.Context, string, string) error { return nil },
				CollectionLock: func(string, time.Duration) Lock { return &flakyLock{} },
				LockTTL:        time.Second, LockRenewEvery: 100 * time.Millisecond, StopTimeout: 5 * time.Second,
			}
			cache := newMemLLMCache()
			result, err := sidecar.Index(context.Background(), visioncanonical.IndexRequest{Schema: visioncanonical.IndexSchema, RequestID: "r1",
				Scope: scope, Profile: "p", Task: json.RawMessage(`{}`), Chunks: []json.RawMessage{row}, Collection: "ragflow_t1", ChatModelConfig: chat},
				IndexAttempt{CurrentGeneration: noSettingsChange, TenantID: "t1", Collection: "ragflow_t1", KBID: "kb1", DocID: "doc1", TaskID: "task1", DocEnabled: true, Chunks: []json.RawMessage{bytes.Clone(row)},
					Chat: &ChatAttempt{Model: forkindex.ChatModel{Name: "chat-model", Mode: "stub", InputLimit: maxIndexRequest}, Get: cache.Get, Set: cache.Set}})
			if c.wantErr {
				if !errors.Is(err, ErrTOCMismatch) && !strings.Contains(fmt.Sprint(err), "gateway refused") {
					t.Fatalf("err = %v, want a TOC mismatch or the gateway's refusal", err)
				}
			} else if err != nil {
				t.Fatalf("err = %v", err)
			}
			if c.wantErr != (result == nil) {
				t.Fatalf("result %+v with err %v", result, err)
			}
			if !c.wantErr {
				got := ""
				if result.TOC != nil {
					got = result.TOC.ID
				}
				if got != c.wantTOC {
					t.Fatalf("result TOC %q, want %q", got, c.wantTOC)
				}
			}
			deleted := len(q.deletes()) > 0
			if deleted != c.compensed {
				t.Fatalf("compensated = %v, want %v (qdrant %v)", deleted, c.compensed, q.snapshot())
			}
		})
	}
}
