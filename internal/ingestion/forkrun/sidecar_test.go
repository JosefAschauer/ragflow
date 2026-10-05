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
