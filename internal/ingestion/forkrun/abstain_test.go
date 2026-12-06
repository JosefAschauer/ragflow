package forkrun

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"

	"ragflow/internal/entity"
	"ragflow/internal/pyvalue"
	"ragflow/internal/visioncanonical"
)

const abstainHelperEnv = "FORKRUN_ABSTAIN_HELPER"

// abstainNamesEnv lists the collections "export_vision" asks exists of: the
// first must be admitted, every other refused.
const abstainNamesEnv = "FORKRUN_ABSTAIN_NAMES"

// TestForkAbstainHelperProcess is the fake abstain-mode sidecar. "export"
// reads through the dry-run gateway (collection exists, a scroll), tries a
// checkpoint write (refused) and reports zero records; "ab" reads one admitted
// crop and its existence and reports a decision; "ab_outside" asks for a key
// outside the admitted set (refused) and still reports; "export_vision" asks
// exists of the abstainNamesEnv collections and reports zero records.
func TestForkAbstainHelperProcess(t *testing.T) {
	mode := os.Getenv(abstainHelperEnv)
	if mode == "" {
		return
	}
	var request map[string]any
	if err := json.NewDecoder(os.Stdin).Decode(&request); err != nil {
		os.Exit(3)
	}
	base := request["gateway_url"].(string)
	do := func(method, path, body string) (int, string) {
		req, _ := http.NewRequest(method, base+path, strings.NewReader(body))
		resp, err := http.DefaultClient.Do(req)
		if err != nil {
			os.Exit(4)
		}
		data, _ := io.ReadAll(resp.Body)
		resp.Body.Close()
		return resp.StatusCode, string(data)
	}
	result := map[string]any{"schema": request["schema"], "request_id": request["request_id"], "op": request["op"],
		"scope": request["scope"]}
	switch mode {
	case "export":
		if s, _ := do(http.MethodGet, "/qdrant/collections/ragflow_t1/exists", ""); s != http.StatusOK {
			os.Exit(5)
		}
		if s, _ := do(http.MethodPost, "/qdrant/collections/ragflow_t1/points/scroll", `{"limit":1}`); s != http.StatusOK {
			os.Exit(6)
		}
		if s, _ := do(http.MethodPut, "/task/chunk_ids", `{"task_id":"x","chunk_ids":"[]"}`); s != http.StatusForbidden {
			os.Exit(7)
		}
		result["records"] = []any{}
	case "export_vision":
		for i, name := range strings.Split(os.Getenv(abstainNamesEnv), ",") {
			want := http.StatusForbidden
			if i == 0 {
				want = http.StatusOK
			}
			if s, _ := do(http.MethodGet, "/qdrant/collections/"+name+"/exists", ""); s != want {
				os.Exit(10 + i)
			}
		}
		result["records"] = []any{}
	case "ab", "ab_outside":
		if s, body := do(http.MethodGet, "/objects/get?bucket=kb1&key=crop-1", ""); s != http.StatusOK || body != "png" {
			os.Exit(5)
		}
		if s, body := do(http.MethodGet, "/objects/exists?bucket=kb1&key=crop-1", ""); s != http.StatusOK || !strings.Contains(body, "true") {
			os.Exit(6)
		}
		if mode == "ab_outside" {
			if s, _ := do(http.MethodGet, "/objects/get?bucket=kb1&key=crop-9", ""); s != http.StatusForbidden {
				os.Exit(7)
			}
		}
		result["decisions"] = map[string]any{"k1": "merge"}
		result["ab_result"] = map[string]any{"deltas": map[string]any{}}
		result["all_lane_off"] = false
	default:
		os.Exit(9)
	}
	_ = json.NewEncoder(os.Stdout).Encode(result)
	os.Exit(0)
}

// failLock fails the test when any lock is asked for (AG-5).
type failLock struct{ t *testing.T }

func (l failLock) AcquireWithin(context.Context) (bool, error) {
	l.t.Error("an abstain call asked for a lock")
	return false, fmt.Errorf("no lock")
}
func (l failLock) Renew(context.Context) bool   { return false }
func (l failLock) Release(context.Context) bool { return false }

func abstainProcess(t *testing.T, mode string, q http.Handler) *ProcessSidecar {
	t.Helper()
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	upstream := httptest.NewServer(q)
	t.Cleanup(upstream.Close)
	return &ProcessSidecar{Command: visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkAbstainHelperProcess$"},
		Env: []string{abstainHelperEnv + "=" + mode}}, Limits: Limits{Abstain: testIndexLimits()}, QdrantURL: upstream.URL,
		HTTPClient: upstream.Client(), State: noState{}, Tasks: noTasks{},
		RemoveObj:      func(context.Context, string, string) error { t.Error("an abstain call removed an object"); return nil },
		CollectionLock: func(string, time.Duration) Lock { return failLock{t} },
		VisionLock:     func(string, time.Duration) Lock { return failLock{t} }, StopTimeout: 5 * time.Second}
}

// AG-5, AG-2 (export): the export call reads through the dry-run attempt
// (the scroll reaches Qdrant with no text id set) without the tenant lock; a
// checkpoint write is refused and recorded; the result is validated.
func TestAbstainExportReadsWithoutTheLock(t *testing.T) {
	q := &enrichQdrant{pages: map[string][][]map[string]any{"ragflow_t1": {{textPoint("aaaaaaaaaaaaaaa1", nil)}}}}
	request := visioncanonical.AbstainExportRequest{RequestID: "abstain-export-kb1-doc1-1", Scope: visioncanonical.AbstainExportScope{
		TenantID: "t1", KBID: "kb1", DocID: "doc1"}, ParserConfig: json.RawMessage(`{}`), KBParserConfig: json.RawMessage(`{}`),
		Name: "x.pdf", ParseGeneration: "log-1"}
	call, err := abstainProcess(t, "export", q).AbstainExport(context.Background(), request, AbstainExportAttempt{
		TenantID: "t1", Collection: "ragflow_t1", KBID: "kb1", DocID: "doc1", TaskID: request.RequestID, Generation: "log-1"})
	if err != nil || call.Err != nil || call.Result == nil || len(call.Result.Records) != 0 {
		t.Fatalf("call %+v, %v", call, err)
	}
	if call.Refusal == nil || !strings.Contains(call.Refusal.Error(), "dry run admits reads only") {
		t.Fatalf("checkpoint write refusal %v", call.Refusal)
	}
	if !strings.Contains(strings.Join(q.paths, ","), "POST /collections/ragflow_t1/points/scroll") {
		t.Fatalf("the scroll did not reach Qdrant: %v", q.paths)
	}
}

func abRequest() visioncanonical.AbstainABRequest {
	record := pyvalue.NewDict()
	record.Set("candidate_key", "k1")
	canonical := pyvalue.NewDict()
	canonical.Set("member_ids", []any{"a", "b"})
	record.Set("canonical", canonical)
	record.Set("crop_member_ids", []any{"b", "a"})
	record.Set("label", "merge")
	return visioncanonical.AbstainABRequest{RequestID: "abstain-ab-kb1-1", Scope: visioncanonical.AbstainABScope{TenantID: "t1", KBID: "kb1"},
		ModelID: "  ", Language: "English", ObjectKeys: [][2]string{{"kb1", "crop-1"}}, Records: []*pyvalue.Dict{record}}
}

func abAttempt() AbstainABAttempt {
	return AbstainABAttempt{TenantID: "t1", Collection: "ragflow_t1", KBID: "kb1", TaskID: "abstain-ab-kb1-1",
		GetObject:    func(context.Context, string, string) ([]byte, error) { return []byte("png"), nil },
		ObjectExists: func(context.Context, string, string) (bool, error) { return true, nil }}
}

// AG-5, AG-3: the A/B call reads the admitted crop through the Abstain
// attempt with the store's reads, takes no lock, and returns the decisions.
func TestAbstainABReadsTheAdmittedKeys(t *testing.T) {
	call, err := abstainProcess(t, "ab", http.NotFoundHandler()).AbstainAB(context.Background(), abRequest(), abAttempt())
	if err != nil || call.Err != nil || call.Refusal != nil || call.Result == nil {
		t.Fatalf("call %+v, %v", call, err)
	}
	if got := pyvalue.JSONDumps(call.Result.Decisions); got != `{"k1": "merge"}` {
		t.Fatalf("decisions %s", got)
	}
}

// The gateway admits the request's object keys, the one slice the sidecar is
// sent (review r1 binding): without crop-1 in the request the helper's read of
// it is refused; a request naming another dataset than the attempt is refused
// before any process.
func TestAbstainABAdmitsTheRequestsKeys(t *testing.T) {
	request := abRequest()
	request.ObjectKeys = [][2]string{{"kb1", "crop-2"}}
	call, err := abstainProcess(t, "ab", http.NotFoundHandler()).AbstainAB(context.Background(), request, abAttempt())
	if err != nil || call.Refusal == nil || call.Err == nil {
		t.Fatalf("crop-1 outside the request's keys was read: %+v, %v", call, err)
	}
	other := abRequest()
	other.Scope.KBID = "kb2"
	if _, err := abstainProcess(t, "ab", http.NotFoundHandler()).AbstainAB(context.Background(), other, abAttempt()); err == nil {
		t.Fatal("a request for another dataset was run")
	}
}

// AB-16 (process half): a key outside the admitted set is a recorded refusal
// on the call, which the runner reads as a wiring failure.
func TestAbstainABRecordsAnOutOfSetRead(t *testing.T) {
	call, err := abstainProcess(t, "ab_outside", http.NotFoundHandler()).AbstainAB(context.Background(), abRequest(), abAttempt())
	if err != nil || call.Refusal == nil || !strings.Contains(call.Refusal.Error(), "outside this attempt's readable set") {
		t.Fatalf("call %+v, %v", call, err)
	}
}

// DatasetObjectInventory lists every document's inventoried objects of the
// dataset once (an object two documents share appears once: the sidecar
// refuses repeated keys), in bucket and key order, and none of another
// dataset.
func TestDatasetObjectInventory(t *testing.T) {
	db, _ := purgeFixture(t)
	for _, row := range []*entity.ForkObjectInventory{
		{DocID: "doc-3", Bucket: "kb1", Key: "a-first", KbID: "kb1", TaskID: "r3"},
		{DocID: "doc-5", Bucket: "kb1", Key: "a-first", KbID: "kb1", TaskID: "r5"},
		{DocID: "doc-4", Bucket: "kb2", Key: "elsewhere", KbID: "kb2", TaskID: "r4"},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	keys, err := SQLStore{DB: db}.DatasetObjectInventory(context.Background(), "kb1")
	if err != nil || fmt.Sprint(keys) != "[[kb1 a-first] [kb1 inv-only] [kb1 other-doc]]" {
		t.Fatalf("keys %v, %v", keys, err)
	}
}
