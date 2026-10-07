package forkrun

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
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
	body := fmt.Sprintf(`{"points":[{"id":%q,"vector":{"dense":[0.1]},"payload":{"id":%q,"kb_id":%q,"doc_id":%q,"available_int":1}}]}`,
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
		Command: visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkIndexHelperProcess$"},
			Env: []string{indexHelperEnv}},
		Limits:     Limits{Index: testIndexLimits()},
		QdrantURL:  upstream.URL,
		HTTPClient: upstream.Client(),
		State:      noState{},
		Tasks:      noTasks{},
		RemoveObj:  func(context.Context, string, string) error { return nil },
		CollectionLock: func(string) Lock {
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
		IndexAttempt{Collection: "ragflow_t1", KBID: "kb1", DocID: "doc1", TaskID: "task1", DocEnabled: true,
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
		Command: visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkIndexRefuseHelperProcess$"},
			Env: []string{"FORKRUN_INDEX_HELPER=refuse"}},
		Limits: Limits{Index: testIndexLimits()}, QdrantURL: upstream.URL, HTTPClient: upstream.Client(),
		State: noState{}, Tasks: noTasks{}, RemoveObj: func(context.Context, string, string) error { return nil },
		CollectionLock: func(string) Lock { return lock },
		LockTTL:        time.Minute, LockRenewEvery: 20 * time.Second, StopTimeout: 5 * time.Second,
	}
	row, _ := json.Marshal(map[string]any{"id": "89ec5e71634ee480"})
	scope := visioncanonical.Scope{TenantID: "t1", KBID: "kb1", DocID: "doc1", Generation: "g1"}
	_, err = sidecar.Index(context.Background(), visioncanonical.IndexRequest{Schema: visioncanonical.IndexSchema, RequestID: "r1",
		Scope: scope, Profile: "p", Task: json.RawMessage(`{}`), Chunks: []json.RawMessage{row}, Collection: "ragflow_t1"},
		IndexAttempt{Collection: "ragflow_t1", KBID: "kb1", DocID: "doc1", TaskID: "task1", DocEnabled: true,
			Chunks: []json.RawMessage{bytes.Clone(row)}})
	var refusal *forkindex.Refusal
	if !errors.As(err, &refusal) || refusal.Reason != "point id outside this attempt" {
		t.Fatalf("Index error = %v; want the gateway's refusal", err)
	}
	if msg := err.Error(); !strings.HasPrefix(msg, "gateway refused: point id outside this attempt (sidecar: ") {
		t.Fatalf("message = %q; want the named refusal first and the sidecar's failure appended", msg)
	}
	if puts := q.deletes(); len(puts) != 0 {
		t.Fatalf("refused request reached Qdrant: %v", puts)
	}
}

// TestIndexRefusesChangedVisionSettingsBeforeAnyCall pins D-1: a range whose
// settings differ from the dataset's record fails with the named mismatch
// before the gateway or the sidecar process is touched.
func TestIndexRefusesChangedVisionSettingsBeforeAnyCall(t *testing.T) {
	server := existsServer(t, func() (int, bool) { return http.StatusOK, true })
	recorded := visionSettings().Map()
	requested := visionSettings().Map()
	requested["vision_quantization"] = "binary"
	rec := &settingsRecord{record: recorded}
	vision := rec.attempt()
	vision.Settings = requested
	// The command does not exist: reaching the sidecar would fail with another error.
	newLock := func() *flakyLock {
		l := &flakyLock{}
		l.renew.Store(true)
		return l
	}
	sidecar := &ProcessSidecar{QdrantURL: server.URL, HTTPClient: server.Client(), Command: visioncanonical.Command{Executable: "/nonexistent/sidecar"},
		Limits: Limits{Index: testIndexLimits()}, State: noState{}, Tasks: noTasks{}, RemoveObj: func(context.Context, string, string) error { return nil },
		VisionLock: func() Lock { return newLock() }, CollectionLock: func(string) Lock { return newLock() },
		LockTTL: time.Minute, LockRenewEvery: 20 * time.Second, StopTimeout: time.Second}
	_, err := sidecar.Index(context.Background(),
		visioncanonical.IndexRequest{VisionModelConfig: &visioncanonical.VisionModelConfig{}}, IndexAttempt{Vision: vision})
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
	// Equal settings pass the early check (and then stop at the missing lease).
	vision.Settings = recorded
	if _, err := sidecar.Index(context.Background(),
		visioncanonical.IndexRequest{VisionModelConfig: &visioncanonical.VisionModelConfig{}}, IndexAttempt{Vision: vision}); errors.As(err, &mismatch) {
		t.Fatalf("matching settings refused: %v", err)
	}
}
