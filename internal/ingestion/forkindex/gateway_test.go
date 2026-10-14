package forkindex

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"reflect"
	"strings"
	"sync"
	"testing"
	"time"

	"ragflow/internal/engine/qdrant"
)

type recordedRequest struct{ Method, Path, Query, Body string }

type fakeQdrant struct {
	mu       sync.Mutex
	requests []recordedRequest
}

func (f *fakeQdrant) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	body, _ := io.ReadAll(r.Body)
	f.mu.Lock()
	f.requests = append(f.requests, recordedRequest{r.Method, r.URL.Path, r.URL.RawQuery, string(body)})
	f.mu.Unlock()
	w.Header().Set("Content-Type", "application/json")
	_, _ = w.Write([]byte(`{"result":{"status":"ok"},"status":"ok"}`))
}

type memState struct{ rows map[string]StateRow }

func (m *memState) Get(_ context.Context, name string) ([]StateRow, error) {
	if row, ok := m.rows[name]; ok {
		return []StateRow{row}, nil
	}
	return nil, nil
}
func (m *memState) Insert(_ context.Context, row StateRow) error {
	if _, ok := m.rows[row.Name]; ok {
		return errors.New("duplicate")
	}
	m.rows[row.Name] = row
	return nil
}
func (m *memState) Update(_ context.Context, row StateRow) error {
	if _, ok := m.rows[row.Name]; ok {
		m.rows[row.Name] = row
	}
	return nil
}
func (m *memState) Delete(_ context.Context, name string) error { delete(m.rows, name); return nil }

type memTasks struct{ ids map[string]*string }

func (m *memTasks) ChunkIDs(_ context.Context, id string) (*string, error) { return m.ids[id], nil }
func (m *memTasks) SetChunkIDs(_ context.Context, id string, v *string) error {
	m.ids[id] = v
	return nil
}

type harness struct {
	gateway  *Gateway
	server   *httptest.Server
	qdrant   *fakeQdrant
	state    *memState
	tasks    *memTasks
	removed  []string
	canceled bool
}

const testCollection = "ragflow_tenant1"

func newHarness(t *testing.T, enabled bool) *harness {
	t.Helper()
	h := &harness{qdrant: &fakeQdrant{}, state: &memState{rows: map[string]StateRow{}}, tasks: &memTasks{ids: map[string]*string{}}}
	upstream := httptest.NewServer(h.qdrant)
	t.Cleanup(upstream.Close)
	g, err := New(Attempt{Collection: testCollection, KBID: "kb1", DocID: "doc1", TaskID: "task1", DocEnabled: enabled,
		Chunks:  []Chunk{{ID: "89ec5e71634ee480"}, {ID: "aa"}, {ID: "hidden", AvailableInt: "0"}, {ID: "compiled", Compiled: true}},
		Objects: [][2]string{{"kb1", "89ec.jpg"}}},
		upstream.URL, upstream.Client(), h.state, h.tasks,
		func(_ context.Context, bucket, key string) error {
			h.removed = append(h.removed, bucket+"/"+key)
			return nil
		},
		func() bool { return h.canceled })
	if err != nil {
		t.Fatal(err)
	}
	h.gateway = g
	h.server = httptest.NewServer(g)
	t.Cleanup(h.server.Close)
	return h
}

func (h *harness) do(t *testing.T, method, path, body string) int {
	t.Helper()
	req, _ := http.NewRequest(method, h.server.URL+path, strings.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	resp, err := h.server.Client().Do(req)
	if err != nil {
		t.Fatal(err)
	}
	_, _ = io.Copy(io.Discard, resp.Body)
	resp.Body.Close()
	return resp.StatusCode
}

// read returns the status and body of a request without a body.
func (h *harness) read(t *testing.T, method, path string) (int, string) {
	t.Helper()
	req, _ := http.NewRequest(method, h.server.URL+path, nil)
	resp, err := h.server.Client().Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(resp.Body)
	return resp.StatusCode, strings.TrimSpace(string(body))
}

func storage(t *testing.T, id string) string {
	t.Helper()
	s, err := qdrant.StorageID(id)
	if err != nil {
		t.Fatal(err)
	}
	return fmt.Sprint(s)
}

// upsertFor builds an upsert for canonical chunk id with the given payload fields.
func upsertFor(t *testing.T, chunk, kb, doc, available string) string {
	t.Helper()
	return fmt.Sprintf(`{"points":[{"id":%q,"vector":{"dense":[0.1,0.2]},"payload":{"id":%q,"kb_id":%q,"doc_id":%q,"available_int":%s,"n":1.50}}]}`,
		storage(t, chunk), chunk, kb, doc, available)
}

func TestGatewayForwardsAdmittedRequestsByteForByte(t *testing.T) {
	h := newHarness(t, true)
	body := upsertFor(t, "89ec5e71634ee480", "kb1", "doc1", "1")
	if code := h.do(t, http.MethodPut, "/qdrant/collections/"+testCollection+"/points?wait=true", body); code != 200 {
		t.Fatalf("upsert = %d", code)
	}
	if code := h.do(t, http.MethodGet, "/qdrant/collections/"+testCollection, ""); code != 200 {
		t.Fatalf("get = %d", code)
	}
	got := h.qdrant.requests[0]
	if got.Method != http.MethodPut || got.Path != "/collections/"+testCollection+"/points" || got.Query != "wait=true" || got.Body != body {
		t.Fatalf("forwarded %+v", got)
	}
	if len(h.gateway.Upserted()) != 1 {
		t.Fatalf("journal = %v", h.gateway.Upserted())
	}
}

func TestGatewayRefusesUnadmittedRequests(t *testing.T) {
	h := newHarness(t, true)
	good := storage(t, "89ec5e71634ee480")
	cases := map[string][3]string{
		"foreign collection":   {http.MethodGet, "/qdrant/collections/ragflow_other", ""},
		"vision collection":    {http.MethodGet, "/qdrant/collections/" + testCollection + "_vision", ""},
		"drop collection":      {http.MethodDelete, "/qdrant/collections/" + testCollection, ""},
		"set payload":          {http.MethodPost, "/qdrant/collections/" + testCollection + "/points/payload", "{}"},
		"other named vector":   {http.MethodPut, "/qdrant/collections/" + testCollection + "/vectors/dense", `{"sparse":{}}`},
		"foreign point":        {http.MethodPut, "/qdrant/collections/" + testCollection + "/points", upsertFor(t, "zz", "kb1", "doc1", "1")},
		"foreign dataset":      {http.MethodPut, "/qdrant/collections/" + testCollection + "/points", upsertFor(t, "89ec5e71634ee480", "kb2", "doc1", "1")},
		"foreign document":     {http.MethodPut, "/qdrant/collections/" + testCollection + "/points", upsertFor(t, "89ec5e71634ee480", "kb1", "doc2", "1")},
		"wrong availability":   {http.MethodPut, "/qdrant/collections/" + testCollection + "/points", upsertFor(t, "89ec5e71634ee480", "kb1", "doc1", "0")},
		"batch form":           {http.MethodPut, "/qdrant/collections/" + testCollection + "/points", `{"batch":{"ids":[1]}}`},
		"case-variant points":  {http.MethodPut, "/qdrant/collections/" + testCollection + "/points", `{"points":[],"POINTS":[]}`},
		"case-variant id":      {http.MethodPut, "/qdrant/collections/" + testCollection + "/points", strings.Replace(upsertFor(t, "89ec5e71634ee480", "kb1", "doc1", "1"), `"vector"`, `"Id":"x","vector"`, 1)},
		"mismatched chunk id":  {http.MethodPut, "/qdrant/collections/" + testCollection + "/points", strings.Replace(upsertFor(t, "89ec5e71634ee480", "kb1", "doc1", "1"), `"id":"89ec5e71634ee480"`, `"id":"aa"`, 1)},
		"multivector create":   {http.MethodPut, "/qdrant/collections/" + testCollection, `{"vectors":{"dense":{"size":2,"distance":"Cosine","multivector_config":{"comparator":"max_sim"}}},"sparse_vectors":{"sparse":{}}}`},
		"extra create vector":  {http.MethodPut, "/qdrant/collections/" + testCollection, `{"vectors":{"dense":{"size":2,"distance":"Cosine"},"late":{"size":2,"distance":"Cosine"}},"sparse_vectors":{"sparse":{}}}`},
		"strict mode patch":    {http.MethodPatch, "/qdrant/collections/" + testCollection, `{"strict_mode_config":{"enabled":true}}`},
		"foreign index field":  {http.MethodPut, "/qdrant/collections/" + testCollection + "/index", `{"field_name":"doc_id","field_schema":"keyword"}`},
		"delete unwritten":     {http.MethodPost, "/qdrant/collections/" + testCollection + "/points/delete", fmt.Sprintf(`{"points":[%q]}`, good)},
		"duplicate delete key": {http.MethodPost, "/qdrant/collections/" + testCollection + "/points/delete", fmt.Sprintf(`{"points":[%q],"Points":[]}`, good)},
		"unknown endpoint":     {http.MethodGet, "/admin", ""},
		"foreign state":        {http.MethodGet, "/state/" + StatePrefix + "ragflow_other", ""},
		"foreign task":         {http.MethodPut, "/task/chunk_ids", `{"task_id":"task2","chunk_ids":"a"}`},
		"foreign object":       {http.MethodPost, "/objects/delete", `{"bucket":"kb1","key":"other.jpg"}`},
	}
	for name, c := range cases {
		t.Run(name, func(t *testing.T) {
			if code := h.do(t, c[0], c[1], c[2]); code/100 == 2 {
				t.Fatalf("admitted %s %s", c[0], c[1])
			}
		})
	}
	if len(h.qdrant.requests) != 0 {
		t.Fatalf("refused requests reached Qdrant: %+v", h.qdrant.requests)
	}
}

func TestGatewayDisabledDocumentRequiresUnavailablePoints(t *testing.T) {
	h := newHarness(t, false)
	if code := h.do(t, http.MethodPut, "/qdrant/collections/"+testCollection+"/points", upsertFor(t, "89ec5e71634ee480", "kb1", "doc1", "1")); code/100 == 2 {
		t.Fatal("available point admitted for a disabled document")
	}
	if code := h.do(t, http.MethodPut, "/qdrant/collections/"+testCollection+"/points", upsertFor(t, "89ec5e71634ee480", "kb1", "doc1", "0")); code != 200 {
		t.Fatalf("unavailable point refused: %d", code)
	}
}

func TestGatewayCancellationBlocksMutationsNotReads(t *testing.T) {
	h := newHarness(t, true)
	h.canceled = true
	if code := h.do(t, http.MethodPut, "/qdrant/collections/"+testCollection+"/points", upsertFor(t, "aa", "kb1", "doc1", "1")); code != http.StatusConflict {
		t.Fatalf("mutation after cancel = %d", code)
	}
	if code := h.do(t, http.MethodPost, "/qdrant/collections/"+testCollection+"/points/count", `{"exact":true}`); code != 200 {
		t.Fatalf("read after cancel = %d", code)
	}
}

func TestGatewayStateFollowsForkStoreSemantics(t *testing.T) {
	h := newHarness(t, true)
	name := StatePrefix + testCollection
	value := fmt.Sprintf(`{"collection":%q,"phase":"creating"}`, testCollection)
	record := func(v, source string) string {
		return fmt.Sprintf(`{"value":%q,"source":%q,"data_type":"json"}`, v, source)
	}
	if code := h.do(t, http.MethodPost, "/state/"+name, record(value, "qdrant_text_lexical_migration")); code != 200 {
		t.Fatalf("insert = %d", code)
	}
	if code := h.do(t, http.MethodPost, "/state/"+name, record(value, "qdrant_text_lexical_migration")); code == 200 {
		t.Fatal("duplicate insert must fail as in the fork")
	}
	if code := h.do(t, http.MethodPut, "/state/"+name, record(`{"collection":"ragflow_other"}`, "qdrant_text_lexical_migration")); code == 200 {
		t.Fatal("state naming another collection admitted")
	}
	if code := h.do(t, http.MethodPut, "/state/"+name, record(value, "other_source")); code == 200 {
		t.Fatal("state with a foreign source admitted")
	}
	complete := fmt.Sprintf(`{"collection":%q,"phase":"complete"}`, testCollection)
	if code := h.do(t, http.MethodPut, "/state/"+name, record(complete, "qdrant_text_lexical_migration")); code != 200 {
		t.Fatalf("update = %d", code)
	}
	if h.state.rows[name].Value != complete {
		t.Fatalf("state = %+v", h.state.rows[name])
	}
}

func TestCompensateDeletesWrittenPointsAndRestoresCheckpoint(t *testing.T) {
	for _, prior := range []*string{nil, ptr("old")} {
		h := newHarness(t, true)
		h.tasks.ids["task1"] = prior
		id := storage(t, "89ec5e71634ee480")
		h.do(t, http.MethodPut, "/qdrant/collections/"+testCollection+"/points", upsertFor(t, "89ec5e71634ee480", "kb1", "doc1", "1"))
		if code := h.do(t, http.MethodPut, "/task/chunk_ids", `{"task_id":"task1","chunk_ids":"89ec5e71634ee480"}`); code != 200 {
			t.Fatalf("checkpoint = %d", code)
		}
		if err := h.gateway.Compensate(context.Background()); err != nil {
			t.Fatal(err)
		}
		last := h.qdrant.requests[len(h.qdrant.requests)-1]
		if last.Path != "/collections/"+testCollection+"/points/delete" || !strings.Contains(last.Body, id) || last.Query != "wait=true" {
			t.Fatalf("compensation request = %+v", last)
		}
		if got := h.tasks.ids["task1"]; (prior == nil) != (got == nil) || (prior != nil && *got != *prior) {
			t.Fatalf("checkpoint restored to %v, want %v", got, prior)
		}
		if len(h.gateway.Upserted()) != 1 {
			t.Fatal("the journal only grows; compensation is idempotent")
		}
	}
}

func TestGatewayRollbackDeleteOfWrittenPointsAndObjects(t *testing.T) {
	h := newHarness(t, true)
	id := storage(t, "89ec5e71634ee480")
	h.do(t, http.MethodPut, "/qdrant/collections/"+testCollection+"/points", upsertFor(t, "89ec5e71634ee480", "kb1", "doc1", "1"))
	if code := h.do(t, http.MethodPost, "/qdrant/collections/"+testCollection+"/points/delete?wait=true", fmt.Sprintf(`{"points":[%q]}`, id)); code != 200 {
		t.Fatalf("rollback delete = %d", code)
	}
	if code := h.do(t, http.MethodPost, "/objects/delete", `{"bucket":"kb1","key":"89ec.jpg"}`); code != 200 || len(h.removed) != 1 {
		t.Fatalf("object delete = %d %v", code, h.removed)
	}
}

// A rollback delete must not drop an id whose upsert is still being
// forwarded: Qdrant may apply the delete first and commit the upsert after it.
func TestRollbackDeleteKeepsInFlightUpsertInJournal(t *testing.T) {
	release := make(chan struct{})
	var releaseOnce sync.Once
	unblock := func() { releaseOnce.Do(func() { close(release) }) }
	slow := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasSuffix(r.URL.Path, "/points") {
			<-release // the upsert is held; the delete is applied first
		}
		_, _ = io.Copy(io.Discard, r.Body)
		_, _ = w.Write([]byte(`{"status":"ok"}`))
	}))
	t.Cleanup(slow.Close)
	h := newHarness(t, true)
	t.Cleanup(unblock) // registered last so it runs first: a failure never blocks the servers' Close
	h.gateway.qdrantURL, _ = h.gateway.qdrantURL.Parse(slow.URL)
	id := storage(t, "89ec5e71634ee480")
	upserted := make(chan int, 1)
	go func() {
		upserted <- h.do(t, http.MethodPut, "/qdrant/collections/"+testCollection+"/points", upsertFor(t, "89ec5e71634ee480", "kb1", "doc1", "1"))
	}()
	deadline := time.Now().Add(5 * time.Second)
	for len(h.gateway.Upserted()) == 0 && time.Now().Before(deadline) {
		time.Sleep(5 * time.Millisecond) // wait until the upsert is journalled and forwarding
	}
	if code := h.do(t, http.MethodPost, "/qdrant/collections/"+testCollection+"/points/delete?wait=true", fmt.Sprintf(`{"points":[%q]}`, id)); code != 200 {
		t.Fatalf("rollback delete = %d", code)
	}
	unblock()
	if code := <-upserted; code != 200 {
		t.Fatalf("upsert = %d", code)
	}
	if err := h.gateway.Stop(context.Background()); err != nil {
		t.Fatal(err)
	}
	if got := h.gateway.Upserted(); len(got) != 1 || got[0] != id {
		t.Fatalf("journal %v lost the id committed after the delete", got)
	}
}

func ptr(s string) *string { return &s }

func TestGatewayAdmitsTheForkSchemaBodies(t *testing.T) {
	h := newHarness(t, true)
	for _, c := range [][3]string{
		{http.MethodPut, "/qdrant/collections/" + testCollection, `{"vectors":{"dense":{"size":2048,"distance":"Cosine"}},"sparse_vectors":{"sparse":{"index":{"on_disk":true},"modifier":"idf"},"text_lexical":{"index":{"on_disk":true},"modifier":"idf"}},"on_disk_payload":true}`},
		{http.MethodPatch, "/qdrant/collections/" + testCollection, `{"sparse_vectors":{"sparse":{"index":{"on_disk":true},"modifier":"idf"}}}`},
		{http.MethodPut, "/qdrant/collections/" + testCollection + "/index?wait=true", `{"field_name":"content_with_weight","field_schema":{"type":"text","tokenizer":"multilingual","lowercase":true,"on_disk":true}}`},
		{http.MethodPut, "/qdrant/collections/" + testCollection + "/index?wait=true", `{"field_name":"text_lexical_generation_kwd","field_schema":"keyword"}`},
		{http.MethodPut, "/qdrant/collections/" + testCollection + "/vectors/text_lexical?wait=true", `{"sparse":{"modifier":"idf"}}`},
	} {
		if code := h.do(t, c[0], c[1], c[2]); code != 200 {
			t.Fatalf("%s %s = %d", c[0], c[1], code)
		}
	}
}

func TestGatewayRefusesNonForkSchemaValues(t *testing.T) {
	h := newHarness(t, true)
	params := `{"index":{"on_disk":true},"modifier":"idf"}`
	for name, c := range map[string][3]string{
		"patch modifier none":      {http.MethodPatch, "/qdrant/collections/" + testCollection, `{"sparse_vectors":{"text_lexical":{"modifier":"none"}}}`},
		"patch in-memory index":    {http.MethodPatch, "/qdrant/collections/" + testCollection, `{"sparse_vectors":{"sparse":{"index":{"on_disk":false},"modifier":"idf"}}}`},
		"keyword text index":       {http.MethodPut, "/qdrant/collections/" + testCollection + "/index", `{"field_name":"content_with_weight","field_schema":"keyword"}`},
		"text index without lower": {http.MethodPut, "/qdrant/collections/" + testCollection + "/index", `{"field_name":"content_with_weight","field_schema":{"type":"text","tokenizer":"multilingual","lowercase":false,"on_disk":true}}`},
		"marker as text":           {http.MethodPut, "/qdrant/collections/" + testCollection + "/index", `{"field_name":"text_lexical_generation_kwd","field_schema":{"type":"text"}}`},
		"create without disk":      {http.MethodPut, "/qdrant/collections/" + testCollection, `{"vectors":{"dense":{"size":8,"distance":"Cosine"}},"sparse_vectors":{"sparse":` + params + `,"text_lexical":` + params + `}}`},
		"create one sparse":        {http.MethodPut, "/qdrant/collections/" + testCollection, `{"vectors":{"dense":{"size":8,"distance":"Cosine"}},"sparse_vectors":{"sparse":` + params + `},"on_disk_payload":true}`},
		"create quantized":         {http.MethodPut, "/qdrant/collections/" + testCollection, `{"vectors":{"dense":{"size":8,"distance":"Cosine","quantization_config":{"scalar":{"type":"int8"}}}},"sparse_vectors":{"sparse":` + params + `,"text_lexical":` + params + `},"on_disk_payload":true}`},
		"named vector non-idf":     {http.MethodPut, "/qdrant/collections/" + testCollection + "/vectors/text_lexical", `{"sparse":{}}`},
	} {
		t.Run(name, func(t *testing.T) {
			if code := h.do(t, c[0], c[1], c[2]); code/100 == 2 {
				t.Fatalf("admitted %s", name)
			}
		})
	}
	if len(h.qdrant.requests) != 0 {
		t.Fatalf("refused requests reached Qdrant: %+v", h.qdrant.requests)
	}
}

func TestGatewayKeepsOpenPayloadKeysUnchanged(t *testing.T) {
	h := newHarness(t, true)
	body := strings.Replace(upsertFor(t, "89ec5e71634ee480", "kb1", "doc1", "1"), `"n":1.50`, `"n":1.50,"meta":{"Name":"A","name":"a"}`, 1)
	if code := h.do(t, http.MethodPut, "/qdrant/collections/"+testCollection+"/points", body); code != 200 {
		t.Fatalf("payload with case-distinct open keys refused: %d", code)
	}
	if h.qdrant.requests[0].Body != body {
		t.Fatal("payload not forwarded byte for byte")
	}
}

func TestGatewayFailsClosedOnOversizedResponse(t *testing.T) {
	h := newHarness(t, true)
	big := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write(bytes.Repeat([]byte("x"), maxRequestBytes+1))
	}))
	defer big.Close()
	h.gateway.qdrantURL, _ = h.gateway.qdrantURL.Parse(big.URL)
	if code := h.do(t, http.MethodGet, "/qdrant/collections/"+testCollection, ""); code != http.StatusBadGateway {
		t.Fatalf("oversized response = %d, want 502", code)
	}
}

func TestGatewayAvailabilityFollowsTheFork(t *testing.T) {
	enabled := newHarness(t, true)
	for chunk, available := range map[string]string{"89ec5e71634ee480": "1", "hidden": "0", "compiled": "1"} {
		if code := enabled.do(t, http.MethodPut, "/qdrant/collections/"+testCollection+"/points", upsertFor(t, chunk, "kb1", "doc1", available)); code != 200 {
			t.Fatalf("enabled %s available=%s refused: %d", chunk, available, code)
		}
	}
	if code := enabled.do(t, http.MethodPut, "/qdrant/collections/"+testCollection+"/points", upsertFor(t, "hidden", "kb1", "doc1", "1")); code == 200 {
		t.Fatal("a row's own available_int 0 must be kept on an enabled document")
	}
	disabled := newHarness(t, false)
	if code := disabled.do(t, http.MethodPut, "/qdrant/collections/"+testCollection+"/points", upsertFor(t, "compiled", "kb1", "doc1", "1")); code != 200 {
		t.Fatalf("a compiled row keeps its availability on a disabled document: %d", code)
	}
}

func TestGatewayJournalsIntentBeforeAFailedForward(t *testing.T) {
	h := newHarness(t, true)
	h.gateway.qdrantURL, _ = h.gateway.qdrantURL.Parse("http://127.0.0.1:1")
	if code := h.do(t, http.MethodPut, "/qdrant/collections/"+testCollection+"/points", upsertFor(t, "89ec5e71634ee480", "kb1", "doc1", "1")); code != http.StatusBadGateway {
		t.Fatalf("status %d, want 502", code)
	}
	if len(h.gateway.Upserted()) != 1 {
		t.Fatalf("journal %v: a failed forward must still be compensable", h.gateway.Upserted())
	}
}

func TestGatewayObjectDeleteStopsAfterCancellation(t *testing.T) {
	h := newHarness(t, true)
	h.canceled = true
	if code := h.do(t, http.MethodPost, "/objects/delete", `{"bucket":"kb1","key":"89ec.jpg"}`); code != http.StatusConflict || len(h.removed) != 0 {
		t.Fatalf("object delete after cancel = %d, removed %v", code, h.removed)
	}
}

func TestCompensationReachesTheAuditJournal(t *testing.T) {
	h := newHarness(t, true)
	var audited []string
	h.gateway.OnForward = func(method, path, _ string, _ []byte, status int) {
		audited = append(audited, fmt.Sprintf("%s %s %d", method, path, status))
	}
	h.do(t, http.MethodPut, "/qdrant/collections/"+testCollection+"/points", upsertFor(t, "89ec5e71634ee480", "kb1", "doc1", "1"))
	if err := h.gateway.Compensate(context.Background()); err != nil {
		t.Fatal(err)
	}
	if len(audited) != 2 || !strings.HasPrefix(audited[1], "POST /collections/"+testCollection+"/points/delete") {
		t.Fatalf("audit journal = %v", audited)
	}
}

func TestStopWaitsForInFlightMutationsAndRefusesNewOnes(t *testing.T) {
	release := make(chan struct{})
	var releaseOnce sync.Once
	unblock := func() { releaseOnce.Do(func() { close(release) }) }
	slow := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		<-release
		_, _ = io.Copy(io.Discard, r.Body)
		_, _ = w.Write([]byte(`{"status":"ok"}`))
	}))
	t.Cleanup(slow.Close)
	h := newHarness(t, true)
	t.Cleanup(unblock) // registered last so it runs first: a failure never blocks the servers' Close
	h.gateway.qdrantURL, _ = h.gateway.qdrantURL.Parse(slow.URL)
	done := make(chan int, 1)
	go func() {
		done <- h.do(t, http.MethodPut, "/qdrant/collections/"+testCollection+"/points", upsertFor(t, "89ec5e71634ee480", "kb1", "doc1", "1"))
	}()
	time.Sleep(100 * time.Millisecond) // the upsert is now admitted and forwarding
	ctx, cancel := context.WithTimeout(context.Background(), 200*time.Millisecond)
	if err := h.gateway.Stop(ctx); err == nil {
		t.Fatal("Stop returned while a mutation was in flight")
	}
	cancel()
	if code := h.do(t, http.MethodPut, "/task/chunk_ids", `{"task_id":"task1","chunk_ids":"x"}`); code != http.StatusConflict {
		t.Fatalf("mutation after Stop = %d, want 409", code)
	}
	unblock()
	if code := <-done; code != 200 {
		t.Fatalf("in-flight upsert = %d", code)
	}
	if err := h.gateway.Stop(context.Background()); err != nil {
		t.Fatalf("Stop after drain: %v", err)
	}
	if len(h.gateway.Upserted()) != 1 {
		t.Fatal("the in-flight write must be in the journal before compensation")
	}
}

func TestGatewayRefusesMalformedSchemaAndDuplicates(t *testing.T) {
	h := newHarness(t, true)
	params := `{"index":{"on_disk":true},"modifier":"idf"}`
	create := func(size, extra string) string {
		return `{"vectors":{"dense":{"size":` + size + `,"distance":"Cosine"}},"sparse_vectors":{"sparse":` + params + `,"text_lexical":` + params + `},"on_disk_payload":` + extra + `}`
	}
	good := upsertFor(t, "89ec5e71634ee480", "kb1", "doc1", "1")
	points := good[len(`{"points":`) : len(good)-1]
	for name, c := range map[string][3]string{
		"exact duplicate points key": {http.MethodPut, "/qdrant/collections/" + testCollection + "/points", `{"points":` + points + `,"points":` + points + `}`},
		"size zero":                  {http.MethodPut, "/qdrant/collections/" + testCollection, create("0", "true")},
		"size negative":              {http.MethodPut, "/qdrant/collections/" + testCollection, create("-1", "true")},
		"size fractional":            {http.MethodPut, "/qdrant/collections/" + testCollection, create("1.5", "true")},
		"payload not on disk":        {http.MethodPut, "/qdrant/collections/" + testCollection, create("8", "false")},
		"unknown tokenizer":          {http.MethodPut, "/qdrant/collections/" + testCollection + "/index", `{"field_name":"content_with_weight","field_schema":{"type":"text","tokenizer":"x","lowercase":true,"on_disk":true}}`},
		"patch extra key":            {http.MethodPatch, "/qdrant/collections/" + testCollection, `{"sparse_vectors":{"sparse":` + params + `},"optimizers_config":{}}`},
	} {
		t.Run(name, func(t *testing.T) {
			if code := h.do(t, c[0], c[1], c[2]); code/100 == 2 {
				t.Fatalf("admitted %s", name)
			}
		})
	}
	if code := h.do(t, http.MethodPut, "/qdrant/collections/"+testCollection, create("8", "true")); code != 200 {
		t.Fatalf("the fork's create body refused: %d", code)
	}
}

// TestDocumentStatusIsReadLiveAndGovernsInserts pins the fork's insert-time
// availability read: the status served to the sidecar is the one its inserts
// must carry, even when it changed after the attempt began.
func TestDocumentStatusIsReadLiveAndGovernsInserts(t *testing.T) {
	h := newHarness(t, true) // the attempt began with the document enabled
	live := "0"
	h.gateway.Status = func(context.Context) (string, error) { return live, nil }
	resp, err := h.server.Client().Get(h.server.URL + "/document/status")
	if err != nil {
		t.Fatal(err)
	}
	body, _ := io.ReadAll(resp.Body)
	resp.Body.Close()
	if resp.StatusCode != 200 || strings.TrimSpace(string(body)) != `{"status":"0"}` {
		t.Fatalf("status = %d %s, want the live disabled status", resp.StatusCode, body)
	}
	path := "/qdrant/collections/" + testCollection + "/points"
	if code := h.do(t, http.MethodPut, path, upsertFor(t, "89ec5e71634ee480", "kb1", "doc1", "1")); code/100 == 2 {
		t.Fatal("an available row was admitted after the document read as disabled")
	}
	if code := h.do(t, http.MethodPut, path, upsertFor(t, "89ec5e71634ee480", "kb1", "doc1", "0")); code != 200 {
		t.Fatalf("the fork's disabled stamp was refused: %d", code)
	}
	h.gateway.Status = func(context.Context) (string, error) { return "", errors.New("db down") }
	if resp, err := h.server.Client().Get(h.server.URL + "/document/status"); err != nil || resp.StatusCode != 500 {
		t.Fatalf("a failed status read must fail closed: %v %v", resp, err)
	}
}

// TestGatewayCheckpointReadReturnsTheAttemptsRecordedIDs pins GET /task/chunk_ids:
// the read behind the fork's TaskService.get_by_id on the append path. It serves
// the attempt's own task only, reflects the attempt's replace writes, and
// changes nothing (no mutation fence, no saved prior value).
func TestGatewayCheckpointReadReturnsTheAttemptsRecordedIDs(t *testing.T) {
	h := newHarness(t, true)
	if code, body := h.read(t, http.MethodGet, "/task/chunk_ids?task_id=task1"); code != 200 || body != `{"chunk_ids":null}` {
		t.Fatalf("NULL checkpoint = %d %s", code, body)
	}
	// PUT stays a replace: the second write replaces the first, it never appends.
	for _, ids := range []string{"89ec5e71634ee480", "89ec5e71634ee480 aa"} {
		if code := h.do(t, http.MethodPut, "/task/chunk_ids", fmt.Sprintf(`{"task_id":"task1","chunk_ids":%q}`, ids)); code != 200 {
			t.Fatalf("checkpoint write = %d", code)
		}
	}
	if code := h.do(t, http.MethodPut, "/task/chunk_ids", `{"task_id":"task1","chunk_ids":"aa"}`); code != 200 {
		t.Fatalf("checkpoint write = %d", code)
	}
	if code, body := h.read(t, http.MethodGet, "/task/chunk_ids?task_id=task1"); code != 200 || body != `{"chunk_ids":"aa"}` {
		t.Fatalf("after replace = %d %s, want exactly the last write", code, body)
	}
	if code, body := h.read(t, http.MethodGet, "/task/chunk_ids?task_id=task1"); code != 200 || body != `{"chunk_ids":"aa"}` {
		t.Fatalf("repeated read = %d %s", code, body)
	}
}

func TestGatewayCheckpointReadRefusals(t *testing.T) {
	h := newHarness(t, true)
	other := "other-task-ids"
	h.tasks.ids["task2"] = &other
	for name, c := range map[string][2]string{
		"foreign task":     {http.MethodGet, "/task/chunk_ids?task_id=task2"},
		"no task":          {http.MethodGet, "/task/chunk_ids"},
		"empty task":       {http.MethodGet, "/task/chunk_ids?task_id="},
		"two task ids":     {http.MethodGet, "/task/chunk_ids?task_id=task1&task_id=task2"},
		"extra parameter":  {http.MethodGet, "/task/chunk_ids?task_id=task1&x=1"},
		"case-variant key": {http.MethodGet, "/task/chunk_ids?Task_id=task1"},
		"post":             {http.MethodPost, "/task/chunk_ids?task_id=task1"},
		"delete":           {http.MethodDelete, "/task/chunk_ids?task_id=task1"},
	} {
		t.Run(name, func(t *testing.T) {
			code, body := h.read(t, c[0], c[1])
			if code/100 == 2 || strings.Contains(body, other) {
				t.Fatalf("%s %s admitted: %d %s", c[0], c[1], code, body)
			}
		})
	}
	if *h.tasks.ids["task2"] != other || h.tasks.ids["task1"] != nil {
		t.Fatalf("a read changed a checkpoint: %v", h.tasks.ids)
	}
}

// A read is not a mutation: it is served after cancellation and leaves the
// compensation baseline alone (only the first write saves a prior value).
func TestGatewayCheckpointReadIsNotAMutation(t *testing.T) {
	h := newHarness(t, true)
	prior := "prior"
	h.tasks.ids["task1"] = &prior
	h.canceled = true
	if code, body := h.read(t, http.MethodGet, "/task/chunk_ids?task_id=task1"); code != 200 || body != `{"chunk_ids":"prior"}` {
		t.Fatalf("read after cancel = %d %s", code, body)
	}
	h.tasks.ids["task1"] = nil
	if err := h.gateway.Compensate(context.Background()); err != nil {
		t.Fatal(err)
	}
	if h.tasks.ids["task1"] != nil {
		t.Fatalf("compensation restored a checkpoint the attempt never wrote: %v", *h.tasks.ids["task1"])
	}
}

// Canonical points without evidence text are admitted, forwarded byte for
// byte and counted by kind; the gateway never refuses parser output (F-Q-21).
func TestGatewayCountsBlankTextPointsWithoutRefusing(t *testing.T) {
	h := newHarness(t, true)
	cases := []struct{ chunk, fields string }{
		{"89ec5e71634ee480", `"content_with_weight":""`},
		{"aa", `"content_with_weight":"  \n"`},
		{"compiled", `"content_with_weight":"text"`},
		// with questions or a label the row is not embedded as "None": not counted
		{"89ec5e71634ee480", `"content_with_weight":"","question_kwd":["q"]`},
		{"aa", `"content_with_weight":"","artifact_label":"Figure 1"`},
		// an empty label and empty questions count as none, as in the query clause
		{"compiled", `"content_with_weight":"","question_kwd":[],"artifact_label":""`},
	}
	for _, c := range cases {
		body := strings.Replace(upsertFor(t, c.chunk, "kb1", "doc1", "1"), `"n":1.50`, `"n":1.50,`+c.fields, 1)
		if code := h.do(t, http.MethodPut, "/qdrant/collections/"+testCollection+"/points", body); code != 200 {
			t.Fatalf("%s with %s refused: %d", c.chunk, c.fields, code)
		}
		if got := h.qdrant.requests[len(h.qdrant.requests)-1].Body; got != body {
			t.Fatalf("%s not forwarded byte for byte: %s", c.chunk, got)
		}
	}
	if got := h.gateway.BlankTextRows(); !reflect.DeepEqual(got, map[string]int{"unembedded": 2, "whitespace": 1}) {
		t.Fatalf("blank text rows = %v", got)
	}
}
