package forkindex

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

// abstainHarness is a gateway over attempt with a recording Qdrant and the
// object reads answered from objects (absent → read error, exists false).
type abstainHarness struct {
	harness
	reads []string
}

func newAbstainHarness(t *testing.T, attempt Attempt, objects map[string][]byte, existsErr bool) *abstainHarness {
	t.Helper()
	h := &abstainHarness{harness: harness{qdrant: &fakeQdrant{}, state: &memState{rows: map[string]StateRow{}},
		tasks: &memTasks{ids: map[string]*string{}}}}
	upstream := httptest.NewServer(h.qdrant)
	t.Cleanup(upstream.Close)
	g, err := New(attempt, upstream.URL, upstream.Client(), h.state, h.tasks,
		func(context.Context, string, string) error {
			t.Error("an abstain or export attempt removed an object")
			return nil
		}, nil)
	if err != nil {
		t.Fatal(err)
	}
	g.GetObject = func(_ context.Context, bucket, key string) ([]byte, error) {
		h.reads = append(h.reads, "get "+bucket+"/"+key)
		if data, ok := objects[key]; ok {
			return data, nil
		}
		return nil, errors.New("no such key")
	}
	g.ObjectExists = func(_ context.Context, bucket, key string) (bool, error) {
		h.reads = append(h.reads, "exists "+bucket+"/"+key)
		if existsErr {
			return false, errors.New("storage down")
		}
		_, ok := objects[key]
		return ok, nil
	}
	h.gateway = g
	h.server = httptest.NewServer(g)
	t.Cleanup(h.server.Close)
	return h
}

func abstainAttempt() Attempt {
	return Attempt{TenantID: testTenant, Collection: testCollection, KBID: "kb1", TaskID: "abstain-ab-kb1-1", Abstain: true,
		ObjectKeys: [][2]string{{"kb1", "crop-1"}, {"kb1", "crop-2"}}}
}

// AG-1: an Abstain attempt refuses every route but its two object reads with a
// 403 before any route runs: nothing reaches Qdrant, the state store or the
// checkpoint, and the refusal is recorded.
func TestAbstainAttemptAdmitsObjectReadsOnly(t *testing.T) {
	for _, c := range []struct{ method, path, body string }{
		{http.MethodGet, "/qdrant/collections/" + testCollection + "/exists", ""},
		{http.MethodPost, "/qdrant/collections/" + testCollection + "/points/scroll", `{}`},
		{http.MethodGet, "/state/" + StatePrefix + testCollection, ""},
		{http.MethodGet, "/enrichment/decisions/f1", ""},
		{http.MethodPut, "/enrichment/decisions/f1", `{"decision":"merge","ids":null}`},
		{http.MethodPost, "/objects/put?bucket=kb1&key=crop-1", "x"},
		{http.MethodPost, "/objects/delete", `{"bucket":"kb1","key":"crop-1"}`},
		{http.MethodGet, "/task/chunk_ids?task_id=abstain-ab-kb1-1", ""},
		{http.MethodPut, "/task/chunk_ids", `{"task_id":"abstain-ab-kb1-1","chunk_ids":"[]"}`},
		{http.MethodPost, "/objects/get?bucket=kb1&key=crop-1", ""},
		{http.MethodGet, "/document/status", ""},
	} {
		h := newAbstainHarness(t, abstainAttempt(), map[string][]byte{"crop-1": []byte("png")}, false)
		if got := h.do(t, c.method, c.path, c.body); got != http.StatusForbidden {
			t.Errorf("%s %s: %d, want 403", c.method, c.path, got)
		}
		var refusal *Refusal
		if !errors.As(h.gateway.Refusal(), &refusal) || !strings.Contains(refusal.Reason, "abstain attempt admits object reads only") {
			t.Errorf("%s %s: refusal %v", c.method, c.path, h.gateway.Refusal())
		}
		if len(h.qdrant.requests) != 0 || len(h.state.rows) != 0 || len(h.tasks.ids) != 0 || len(h.reads) != 0 {
			t.Errorf("%s %s reached a route: qdrant %v reads %v", c.method, c.path, h.qdrant.requests, h.reads)
		}
	}
}

// AG-3: /objects/exists and /objects/get answer the admitted keys; a key
// outside them is a recorded 403 without a read; a failed get is a 500 and a
// failed exists a 502 backend note, neither a refusal.
func TestAbstainAttemptObjectReads(t *testing.T) {
	h := newAbstainHarness(t, abstainAttempt(), map[string][]byte{"crop-1": []byte("png")}, false)
	if status, body := h.read(t, http.MethodGet, "/objects/exists?bucket=kb1&key=crop-1"); status != http.StatusOK || body != `{"exists":true}` {
		t.Fatalf("exists in set: %d %q", status, body)
	}
	if status, body := h.read(t, http.MethodGet, "/objects/exists?bucket=kb1&key=crop-2"); status != http.StatusOK || body != `{"exists":false}` {
		t.Fatalf("exists missing: %d %q", status, body)
	}
	if status, body := h.read(t, http.MethodGet, "/objects/get?bucket=kb1&key=crop-1"); status != http.StatusOK || body != "png" {
		t.Fatalf("get in set: %d %q", status, body)
	}
	if status, _ := h.read(t, http.MethodGet, "/objects/get?bucket=kb1&key=crop-2"); status != http.StatusInternalServerError {
		t.Fatalf("failed get: %d, want 500", status)
	}
	if h.gateway.Refusal() != nil {
		t.Fatalf("an in-set read was a refusal: %v", h.gateway.Refusal())
	}
	for _, path := range []string{"/objects/exists?bucket=kb1&key=crop-9", "/objects/get?bucket=kb2&key=crop-1"} {
		if status, _ := h.read(t, http.MethodGet, path); status != http.StatusForbidden {
			t.Fatalf("%s: %d, want 403", path, status)
		}
	}
	if h.gateway.Refusal() == nil {
		t.Fatal("an out-of-set key was not recorded as a refusal")
	}
	if strings.Join(h.reads, ",") != "exists kb1/crop-1,exists kb1/crop-2,get kb1/crop-1,get kb1/crop-2" {
		t.Fatalf("reads %v", h.reads)
	}
	down := newAbstainHarness(t, abstainAttempt(), nil, true)
	if status, _ := down.read(t, http.MethodGet, "/objects/exists?bucket=kb1&key=crop-1"); status != http.StatusBadGateway {
		t.Fatalf("exists backend failure: %d, want 502", status)
	}
	if down.gateway.Refusal() != nil || !strings.Contains(down.gateway.BackendFailure(), "object exists read failed") {
		t.Fatalf("refusal %v backend %q", down.gateway.Refusal(), down.gateway.BackendFailure())
	}
}

// AG-2: New's scope rule: an Abstain attempt is dataset-scoped (no DocID) and
// carries no enrichment, visual graph, chunks, objects, chat model, vision or
// object key outside its dataset's bucket;
// with the request id as TaskID and the tenant's text collection it is
// accepted, and so is the export's dry-run attempt under the same rule.
func TestNewValidatesTheAbstainAttempt(t *testing.T) {
	for name, edit := range map[string]func(*Attempt){
		"doc id":            func(a *Attempt) { a.DocID = "doc1" },
		"enrichment":        func(a *Attempt) { a.Enrichment = &EnrichmentAttempt{Generation: "g", DryRun: true} },
		"visual graph":      func(a *Attempt) { a.VisualGraph = &VisualGraphAttempt{} },
		"chunks":            func(a *Attempt) { a.Chunks = []Chunk{{ID: "aa"}} },
		"objects":           func(a *Attempt) { a.Objects = [][2]string{{"kb1", "x"}} },
		"chat":              func(a *Attempt) { a.Chat = &ChatModel{Mode: "stub", Name: "m", InputLimit: 1} },
		"vision collection": func(a *Attempt) { a.VisionCollection = "ragflow_tenant1_kb1_vision" },
		"vision settings":   func(a *Attempt) { a.VisionSettings = map[string]string{} },
		"task id":           func(a *Attempt) { a.TaskID = "" },
		"collection":        func(a *Attempt) { a.Collection = "ragflow_tenant1_kb1_vision" },
		"foreign bucket":    func(a *Attempt) { a.ObjectKeys = append(a.ObjectKeys, [2]string{"kb2", "crop-1"}) },
	} {
		attempt := abstainAttempt()
		edit(&attempt)
		if _, err := New(attempt, "http://qdrant:6333", http.DefaultClient, nil, nil, nil, nil); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
	if _, err := New(abstainAttempt(), "http://qdrant:6333", http.DefaultClient, nil, nil, nil, nil); err != nil {
		t.Fatalf("abstain attempt: %v", err)
	}
	export := Attempt{TenantID: testTenant, Collection: testCollection, KBID: "kb1", DocID: "doc1", TaskID: "abstain-export-kb1-doc1-1",
		DocEnabled: true, Enrichment: &EnrichmentAttempt{Generation: "log-1", DryRun: true}}
	h := newAbstainHarness(t, export, nil, false)
	if got := h.do(t, http.MethodPut, "/task/chunk_ids", `{"task_id":"abstain-export-kb1-doc1-1","chunk_ids":"[]"}`); got != http.StatusForbidden {
		t.Fatalf("export checkpoint write: %d, want 403", got)
	}
	if status, _ := h.read(t, http.MethodGet, "/task/chunk_ids?task_id=abstain-export-kb1-doc1-1"); status != http.StatusForbidden {
		t.Fatalf("export checkpoint read: %d, want 403", status)
	}
	if len(h.tasks.ids) != 0 {
		t.Fatalf("a task row was touched: %v", h.tasks.ids)
	}
}

// Design §8: the export's dry-run attempt with no text id set forwards the
// loader's reads (exists, scroll) to Qdrant: the id sets gate writes only.
func TestAbstainExportAttemptForwardsTheLoadersReads(t *testing.T) {
	export := Attempt{TenantID: testTenant, Collection: testCollection, KBID: "kb1", DocID: "doc1", TaskID: "abstain-export-kb1-doc1-1",
		DocEnabled: true, Enrichment: &EnrichmentAttempt{Generation: "log-1", DryRun: true}}
	h := newAbstainHarness(t, export, nil, false)
	if got := h.do(t, http.MethodGet, "/qdrant/collections/"+testCollection+"/exists", ""); got != http.StatusOK {
		t.Fatalf("exists: %d", got)
	}
	scroll := `{"filter":{"must":[{"key":"doc_id","match":{"any":["doc1"]}}]},"limit":128,"with_payload":true}`
	if got := h.do(t, http.MethodPost, "/qdrant/collections/"+testCollection+"/points/scroll", scroll); got != http.StatusOK {
		t.Fatalf("scroll: %d (refusal %v)", got, h.gateway.Refusal())
	}
	if len(h.qdrant.requests) != 2 || h.qdrant.requests[1].Path != "/collections/"+testCollection+"/points/scroll" {
		t.Fatalf("forwarded %v", h.qdrant.requests)
	}
}
