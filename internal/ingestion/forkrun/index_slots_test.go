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
	"reflect"
	"strings"
	"sync"
	"testing"
	"time"

	"ragflow/internal/engine/qdrant"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/visioncanonical"
)

// Rebase invariant L26 (operator decision 2026-11-08): with index_slots > 1
// an index call holds the tenant lock shared on a ready collection and
// exclusive otherwise; vision ranges share vision_slots slots of the vision
// lease.

const completeState = `{"collection":"ragflow_t1","phase":"complete"}`

// slotState answers the migration state read with get.
type slotState struct {
	noState
	get func() ([]forkindex.StateRow, error)
}

func (s slotState) Get(context.Context, string) ([]forkindex.StateRow, error) { return s.get() }

func stateRows(values ...string) func() ([]forkindex.StateRow, error) {
	return func() ([]forkindex.StateRow, error) {
		rows := make([]forkindex.StateRow, 0, len(values))
		for _, v := range values {
			rows = append(rows, forkindex.StateRow{Name: forkindex.StatePrefix + "ragflow_t1", Value: v})
		}
		return rows, nil
	}
}

// slotQdrant answers the exists reads from exists, GET /collections/<c> with
// info, every other request 200; it records the paths.
type slotQdrant struct {
	mu     sync.Mutex
	exists map[string]bool
	info   string
	paths  []string
}

func (q *slotQdrant) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	_, _ = io.Copy(io.Discard, r.Body)
	q.mu.Lock()
	q.paths = append(q.paths, r.Method+" "+r.URL.Path)
	q.mu.Unlock()
	w.Header().Set("Content-Type", "application/json")
	if name, ok := strings.CutSuffix(strings.TrimPrefix(r.URL.Path, "/collections/"), "/exists"); ok {
		_, _ = fmt.Fprintf(w, `{"result":{"exists":%t},"status":"ok"}`, q.exists[name])
		return
	}
	if r.Method == http.MethodGet && strings.Count(r.URL.Path, "/") == 2 && q.info != "" {
		_, _ = w.Write([]byte(q.info))
		return
	}
	_, _ = w.Write([]byte(`{"result":{"status":"ok"},"status":"ok"}`))
}

func (q *slotQdrant) snapshot() []string {
	q.mu.Lock()
	defer q.mu.Unlock()
	return append([]string(nil), q.paths...)
}

func readyCollections() map[string]bool {
	return map[string]bool{"ragflow_t1": true, "ragflow_t1_kb1_vision": true}
}

// tenantEvents are the tenant lock's events of a shared or an exclusive hold
// inside the vision lease's.
func tenantEvents(shared bool) []string {
	const key = "forkindex_ragflow_t1"
	events := []string{"acquire " + VisionRuntimeLease, "acquire " + key + "#intent"}
	if shared {
		events = append(events, "acquire "+key, "release "+key+"#intent", "release "+key)
	} else {
		for slot := range MaxSlots {
			events = append(events, "acquire "+SlotKey(key, slot))
		}
		events = append(events, "release "+key+"#intent")
		for slot := MaxSlots - 1; slot >= 0; slot-- {
			events = append(events, "release "+SlotKey(key, slot))
		}
	}
	return append(events, "release "+VisionRuntimeLease)
}

// TestIndexHoldsTheTenantLockByReadiness pins the predicate: every part of a
// ready collection (text collection, complete migration state, vision
// collection with recorded settings) gives a shared hold; any missing or
// unreadable part an exclusive one.
func TestIndexHoldsTheTenantLockByReadiness(t *testing.T) {
	recorded := visionSettings().Map()
	for name, c := range map[string]struct {
		exists   map[string]bool
		state    func() ([]forkindex.StateRow, error)
		recorded map[string]string
		shared   bool
	}{
		"ready":                      {readyCollections(), stateRows(completeState), recorded, true},
		"text collection missing":    {map[string]bool{"ragflow_t1_kb1_vision": true}, stateRows(completeState), recorded, false},
		"no migration state":         {readyCollections(), stateRows(), recorded, false},
		"migration running":          {readyCollections(), stateRows(`{"collection":"ragflow_t1","phase":"backfilling"}`), recorded, false},
		"duplicate migration state":  {readyCollections(), stateRows(completeState, completeState), recorded, false},
		"state unreadable":           {readyCollections(), func() ([]forkindex.StateRow, error) { return nil, errors.New("db down") }, recorded, false},
		"vision collection missing":  {map[string]bool{"ragflow_t1": true}, stateRows(completeState), recorded, false},
		"vision settings unrecorded": {readyCollections(), stateRows(completeState), nil, false},
	} {
		t.Run(name, func(t *testing.T) {
			q := &slotQdrant{exists: c.exists}
			server := httptest.NewServer(q)
			t.Cleanup(server.Close)
			reg := newMemLocks()
			sidecar := leaseSidecar(t, reg, server.URL, "/nonexistent/sidecar", time.Second)
			sidecar.IndexSlots, sidecar.State = 3, slotState{get: c.state}
			request, attempt := visionIndexInputs("t1")
			attempt.Vision.Recorded = func(context.Context) (map[string]string, error) { return c.recorded, nil }
			if _, err := sidecar.Index(context.Background(), request, attempt); err == nil {
				t.Fatal("the fake sidecar cannot start; Index must report it")
			}
			if got, want := reg.snapshot(), tenantEvents(c.shared); !reflect.DeepEqual(got, want) {
				t.Fatalf("lock events =\n%v\nwant\n%v", got, want)
			}
		})
	}
}

// F7: a collection that stops being ready between the first read and the
// shared hold is held exclusive: the shared slot is released first.
func TestIndexEscalatesWhenTheCollectionStopsBeingReady(t *testing.T) {
	q := &slotQdrant{exists: readyCollections()}
	server := httptest.NewServer(q)
	t.Cleanup(server.Close)
	reg := newMemLocks()
	sidecar := leaseSidecar(t, reg, server.URL, "/nonexistent/sidecar", time.Second)
	reads := 0
	sidecar.IndexSlots, sidecar.State = 3, slotState{get: func() ([]forkindex.StateRow, error) {
		reads++
		if reads == 1 {
			return stateRows(completeState)()
		}
		return stateRows(`{"collection":"ragflow_t1","phase":"backfilling"}`)()
	}}
	request, attempt := visionIndexInputs("t1")
	recorded := visionSettings().Map()
	attempt.Vision.Recorded = func(context.Context) (map[string]string, error) { return recorded, nil }
	if _, err := sidecar.Index(context.Background(), request, attempt); err == nil {
		t.Fatal("the fake sidecar cannot start; Index must report it")
	}
	shared := tenantEvents(true)
	exclusive := tenantEvents(false)
	want := append(append(shared[:len(shared)-1:len(shared)-1], exclusive[1:len(exclusive)-1]...), "release "+VisionRuntimeLease)
	if got := reg.snapshot(); !reflect.DeepEqual(got, want) {
		t.Fatalf("lock events =\n%v\nwant\n%v", got, want)
	}
}

// Under a shared hold the fork's vision create is refused by name before the
// settings record, and the range fails.
func TestSharedIndexRefusesTheVisionCreateBeforeTheRecord(t *testing.T) {
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	q := &slotQdrant{exists: readyCollections()}
	server := httptest.NewServer(q)
	t.Cleanup(server.Close)
	sidecar := leaseSidecar(t, newMemLocks(), server.URL, executable, time.Second)
	sidecar.Command = visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkIndexSettingsHelperProcess$"},
		Env: []string{"FORKRUN_INDEX_HELPER=settings"}}
	sidecar.LockTTL, sidecar.LockRenewEvery = time.Minute, 20*time.Second
	sidecar.IndexSlots, sidecar.State = 3, slotState{get: stateRows(completeState)}
	request, attempt := visionIndexInputs("t1")
	rec := &settingsRecord{record: visionSettings().Map()}
	attempt.Vision.Recorded, attempt.Vision.Record = rec.attempt().Recorded, rec.attempt().Record
	_, err = sidecar.Index(context.Background(), request, attempt)
	if !errors.Is(err, forkindex.ErrSharedSchemaMutation) {
		t.Fatalf("Index error = %v; want the shared-schema refusal", err)
	}
	if len(rec.writes) != 0 {
		t.Fatalf("the refused create recorded settings: %v", rec.writes)
	}
	for _, path := range q.snapshot() {
		if strings.HasPrefix(path, "PUT ") {
			t.Fatalf("the refused create reached Qdrant: %v", q.snapshot())
		}
	}
}

// TestForkIndexEnsureHelperProcess is a fake index-mode sidecar that sends the
// fork's ensure PUT for the text index and ignores its answer (the fork turns
// any error into a warning), upserts its row and reports success.
func TestForkIndexEnsureHelperProcess(t *testing.T) {
	if os.Getenv("FORKRUN_INDEX_ENSURE_HELPER") != "1" {
		return
	}
	var request visioncanonical.IndexRequest
	if err := json.NewDecoder(os.Stdin).Decode(&request); err != nil {
		os.Exit(3)
	}
	send := func(method, path, body string) int {
		req, _ := http.NewRequest(method, request.GatewayURL+"/qdrant/collections/"+request.Collection+path, strings.NewReader(body))
		req.Header.Set("Content-Type", "application/json")
		resp, err := http.DefaultClient.Do(req)
		if err != nil {
			os.Exit(4)
		}
		resp.Body.Close()
		return resp.StatusCode
	}
	send(http.MethodPut, "/index?wait=true",
		`{"field_name":"content_with_weight","field_schema":{"type":"text","tokenizer":"multilingual","lowercase":true,"on_disk":true}}`)
	var row struct {
		ID string `json:"id"`
	}
	_ = json.Unmarshal(request.Chunks[0], &row)
	storage, _ := qdrant.StorageID(row.ID)
	if send(http.MethodPut, "/points?wait=true", fmt.Sprintf(`{"points":[{"id":%q,"vector":{"dense":[0.1],"sparse":{"indices":[],"values":[]},"text_lexical":{"indices":[],"values":[]}},"payload":{"id":%q,"kb_id":%q,"doc_id":%q,"available_int":1}}]}`,
		fmt.Sprint(storage), row.ID, request.Scope.KBID, request.Scope.DocID)) != http.StatusOK {
		os.Exit(5)
	}
	fmt.Println(`{"schema":"fork-index.v1","request_id":"r1","scope":{"tenant_id":"t1","kb_id":"kb1","doc_id":"doc1","generation":"g1"},` +
		`"profile":"p","token_count":4,"vector_size":2048,"chunk_count":1,"embedding_events":[{"texts":1,"outcome":"ok"}],` +
		`"accounting":{"token_count":4,"chunk_count":1,"duration":0}}`)
	os.Exit(0)
}

// Under a shared hold the ensure PUT is answered from the live collection, so
// a matching index lets the range succeed without forwarding it; a mismatching
// one fails the range (compensated) although the fork carried on. With one
// slot the PUT is forwarded as before.
func TestSharedIndexAnswersTheEnsureFromTheLiveIndex(t *testing.T) {
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	params := `{"type":"text","tokenizer":"multilingual","lowercase":true,"on_disk":true}`
	info := func(params string) string {
		return `{"result":{"payload_schema":{"content_with_weight":{"data_type":"text","params":` + params + `,"points":1}}},"status":"ok"}`
	}
	for name, c := range map[string]struct {
		slots     int
		params    string
		fails     bool
		forwarded bool
	}{
		"matching index":    {slots: 3, params: params},
		"mismatching index": {slots: 3, params: strings.Replace(params, "multilingual", "word", 1), fails: true},
		"one slot forwards": {slots: 1, params: params, forwarded: true},
	} {
		t.Run(name, func(t *testing.T) {
			q := &slotQdrant{exists: map[string]bool{"ragflow_t1": true}, info: info(c.params)}
			server := httptest.NewServer(q)
			t.Cleanup(server.Close)
			lock := &flakyLock{}
			lock.renew.Store(true)
			sidecar := &ProcessSidecar{
				Admission: permissiveAdmission(),
				Command: visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkIndexEnsureHelperProcess$"},
					Env: []string{"FORKRUN_INDEX_ENSURE_HELPER=1"}},
				Limits: Limits{Index: testIndexLimits()}, QdrantURL: server.URL, HTTPClient: server.Client(),
				State: slotState{get: stateRows(completeState)}, Tasks: noTasks{}, RemoveObj: func(context.Context, string, string) error { return nil },
				CollectionLock: func(string, time.Duration) Lock { return lock }, IndexSlots: c.slots,
				LockTTL: time.Minute, LockRenewEvery: 20 * time.Second, StopTimeout: 5 * time.Second,
			}
			row, _ := json.Marshal(map[string]any{"id": "89ec5e71634ee480"})
			scope := visioncanonical.Scope{TenantID: "t1", KBID: "kb1", DocID: "doc1", Generation: "g1"}
			result, err := sidecar.Index(context.Background(), visioncanonical.IndexRequest{Schema: visioncanonical.IndexSchema, RequestID: "r1",
				Scope: scope, Profile: "p", Task: json.RawMessage(`{}`), Chunks: []json.RawMessage{row}, Collection: "ragflow_t1"},
				IndexAttempt{CurrentGeneration: noSettingsChange, TenantID: "t1", Collection: "ragflow_t1", KBID: "kb1", DocID: "doc1", TaskID: "task1",
					DocEnabled: true, Chunks: []json.RawMessage{bytes.Clone(row)}})
			if c.fails != errors.Is(err, forkindex.ErrSharedSchemaMutation) || c.fails != (result == nil) {
				t.Fatalf("result %v, err %v; want failed %v", result, err, c.fails)
			}
			forwarded, deleted := false, false
			for _, path := range q.snapshot() {
				forwarded = forwarded || path == "PUT /collections/ragflow_t1/index"
				deleted = deleted || strings.HasSuffix(path, "/points/delete")
			}
			if forwarded != c.forwarded || deleted != c.fails {
				t.Fatalf("qdrant %v; want ensure forwarded %v, compensated %v", q.snapshot(), c.forwarded, c.fails)
			}
		})
	}
}

// vision_slots admits that many vision ranges at once, of any tenant.
func TestVisionSlotsAdmitConcurrentRanges(t *testing.T) {
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	shortSlotPoll(t)
	reg := newMemLocks()
	serverA, qA := idleQdrant(t)
	serverB, _ := idleQdrant(t)
	first := leaseSidecar(t, reg, serverA.URL, executable, time.Second)
	second := leaseSidecar(t, reg, serverB.URL, "/nonexistent/sidecar", 150*time.Millisecond)
	first.VisionSlots, second.VisionSlots = 2, 2
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	firstDone := make(chan error, 1)
	requestA, attemptA := visionIndexInputs("t1")
	go func() { _, err := first.Index(ctx, requestA, attemptA); firstDone <- err }()
	select {
	case <-qA.upserted:
	case <-time.After(20 * time.Second):
		t.Fatal("the first range never reached the gateway")
	}
	requestB, attemptB := visionIndexInputs("t2")
	if _, err := second.Index(context.Background(), requestB, attemptB); err == nil || errors.Is(err, ErrVisionRuntimeBusy) {
		t.Fatalf("second range beside the first with two vision slots: err = %v; want the later failure at the process start", err)
	}
	if !containsEvent(reg.snapshot(), "acquire forkindex_ragflow_t2") || !containsEvent(reg.snapshot(), "acquire "+VisionRuntimeLease+"#1") {
		t.Fatalf("lock events = %v; want the second range on vision slot 1 and its tenant lock", reg.snapshot())
	}
	cancel()
	<-firstDone
}
