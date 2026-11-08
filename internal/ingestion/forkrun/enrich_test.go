package forkrun

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/visioncanonical"
)

func stamp(v string) *string { return &v }

func doneCall(stampVersion string) *EnrichCall {
	return &EnrichCall{Stamp: stampVersion, Result: &visioncanonical.EnrichResult{Outcome: visioncanonical.EnrichDone,
		ProgressMsg: "Done: 3 groups", StampVersion: stamp(stampVersion)}}
}

func laneCall(vlm visioncanonical.EnrichVLMStats, capUsed int) *EnrichCall {
	return &EnrichCall{CapUsed: capUsed, Result: &visioncanonical.EnrichResult{Outcome: visioncanonical.EnrichLaneFailed,
		ProgressMsg: "Version not stamped", Stats: visioncanonical.EnrichStats{VLM: vlm}}}
}

// TestClassifyEnrichmentFollowsTheResultOrder pins design §3.1 step 5 on the
// row it writes: the lease gate first (P58: no row whatever the sidecar said),
// the refusal before the exit code (P62), retryable failures from the backend
// (whatever the exit code, F5) and the process, the stale exit, the stamp cross-check (P32) and the lane's
// cause from its counts (P33's handler half).
func TestClassifyEnrichmentFollowsTheResultOrder(t *testing.T) {
	refusal := &forkindex.Refusal{Status: http.StatusForbidden, Reason: "point id outside this attempt"}
	exit := &visioncanonical.ProcessError{Code: "gateway_refused"}
	cases := []struct {
		name      string
		leaseLost bool
		call      *EnrichCall
		setupErr  error
		want      *EnrichmentTerminal
	}{
		{"lease lost, sidecar done", true, doneCall("7"), nil, nil},
		{"lease lost, sidecar lease_lost", true, &EnrichCall{Result: &visioncanonical.EnrichResult{Outcome: visioncanonical.EnrichLeaseLost}}, nil, nil},
		{"lease lost, setup failed", true, nil, errors.New("collection lock: down"), nil},
		{"done with the gateway's stamp", false, doneCall("7"), nil, &EnrichmentTerminal{Progress: 1, Message: "Done: 3 groups"}},
		{"done without a stamp write (P32)", false, &EnrichCall{Result: doneCall("7").Result}, nil,
			&EnrichmentTerminal{Progress: -1, Message: `stamp mismatch: outcome done, the gateway wrote ""`, Cause: EnrichmentRefused}},
		{"done with another stamp", false, &EnrichCall{Stamp: "6", Result: doneCall("7").Result}, nil,
			&EnrichmentTerminal{Progress: -1, Message: `stamp mismatch: outcome done, the gateway wrote "6"`, Cause: EnrichmentRefused}},
		{"stamp written, outcome abandoned", false, &EnrichCall{Stamp: "7", Result: &visioncanonical.EnrichResult{Outcome: visioncanonical.EnrichAbandoned}}, nil,
			&EnrichmentTerminal{Progress: -1, Message: `stamp mismatch: outcome abandoned, the gateway wrote "7"`, Cause: EnrichmentRefused}},
		{"refused, process exited (P62)", false, &EnrichCall{Refusal: refusal, Err: exit}, nil,
			&EnrichmentTerminal{Progress: -1, Message: "gateway refused: point id outside this attempt", Cause: EnrichmentRefused}},
		{"refused, sidecar done", false, &EnrichCall{Refusal: refusal, Stamp: "7", Result: doneCall("7").Result}, nil,
			&EnrichmentTerminal{Progress: -1, Message: "gateway refused: point id outside this attempt", Cause: EnrichmentRefused}},
		{"exit without a refusal (P62)", false, &EnrichCall{Err: exit}, nil,
			&EnrichmentTerminal{Progress: -1, Message: "sidecar: gateway_refused", Cause: EnrichmentRetryable}},
		{"exit after a backend failure", false, &EnrichCall{Err: exit, Backend: "decision read failed: down"}, nil,
			&EnrichmentTerminal{Progress: -1, Message: "backend: decision read failed: down", Cause: EnrichmentRetryable}},
		{"deadline", false, &EnrichCall{Err: context.DeadlineExceeded}, nil,
			&EnrichmentTerminal{Progress: -1, Message: "sidecar: context deadline exceeded", Cause: EnrichmentRetryable}},
		{"stale exit", false, &EnrichCall{Err: &visioncanonical.ProcessError{Code: "document_stale"}}, nil,
			&EnrichmentTerminal{Progress: -1, Message: "abandoned: reparsed (the version stamp found the document stale)", Cause: EnrichmentAbandoned}},
		{"setup failed", false, nil, ErrSettingsChanged,
			&EnrichmentTerminal{Progress: -1, Message: "setup: " + ErrSettingsChanged.Error(), Cause: EnrichmentRetryable}},
		{"lane model store read failed (r1 F2)", false, nil, errors.New("fork profile: enrichment lane model: no such table"),
			&EnrichmentTerminal{Progress: -1, Message: "setup: fork profile: enrichment lane model: no such table", Cause: EnrichmentRetryable}},
		{"lane model refused in Go, candidates (r1 F1)", false, laneCall(visioncanonical.EnrichVLMStats{Candidates: 2}, 0), nil,
			&EnrichmentTerminal{Progress: -1, Message: "lane: unresolvable_model (calls 0, reused 0, errors 0, candidates 2, cap 0)", Cause: EnrichmentLaneFailed,
				Lane: &EnrichmentLane{Cause: LaneUnresolvableModel, CapUsed: 0}}},
		{"abandoned by the fork", false, &EnrichCall{Result: &visioncanonical.EnrichResult{Outcome: visioncanonical.EnrichAbandoned, ProgressMsg: "stale"}}, nil,
			&EnrichmentTerminal{Progress: -1, Message: "abandoned: stale", Cause: EnrichmentAbandoned}},
		{"lane capped", false, laneCall(visioncanonical.EnrichVLMStats{Calls: 3, StoppedAtCap: true, Candidates: 5}, 3), nil,
			&EnrichmentTerminal{Progress: -1, Message: "lane: capped (calls 3, reused 0, errors 0, candidates 5, cap 3)", Cause: EnrichmentLaneFailed,
				Lane: &EnrichmentLane{Cause: LaneCapped, CapUsed: 3}}},
		{"lane model error", false, laneCall(visioncanonical.EnrichVLMStats{Calls: 2, Errors: 1, Candidates: 5}, 10), nil,
			&EnrichmentTerminal{Progress: -1, Message: "lane: error (calls 2, reused 0, errors 1, candidates 5, cap 10)", Cause: EnrichmentLaneFailed,
				Lane: &EnrichmentLane{Cause: LaneError, CapUsed: 10}}},
		// S6 C2 and C1d, the Go half: the reports LabCallCapTests reads from the real vendored lane.
		{"S6 C2: capped on real calls, no error", false, laneCall(visioncanonical.EnrichVLMStats{Calls: 2, StoppedAtCap: true, Candidates: 4}, 2), nil,
			&EnrichmentTerminal{Progress: -1, Message: "lane: capped (calls 2, reused 0, errors 0, candidates 4, cap 2)", Cause: EnrichmentLaneFailed,
				Lane: &EnrichmentLane{Cause: LaneCapped, CapUsed: 2}}},
		{"S6 C1d: unreadable crop, no call", false, laneCall(visioncanonical.EnrichVLMStats{Errors: 1, Candidates: 2}, 2), nil,
			&EnrichmentTerminal{Progress: -1, Message: "lane: error (calls 0, reused 0, errors 1, candidates 2, cap 2)", Cause: EnrichmentLaneFailed,
				Lane: &EnrichmentLane{Cause: LaneError, CapUsed: 2}}},
		{"lane error after the cap", false, laneCall(visioncanonical.EnrichVLMStats{Calls: 3, Errors: 1, StoppedAtCap: true}, 3), nil,
			&EnrichmentTerminal{Progress: -1, Message: "lane: error (calls 3, reused 0, errors 1, candidates 0, cap 3)", Cause: EnrichmentLaneFailed,
				Lane: &EnrichmentLane{Cause: LaneError, CapUsed: 3}}},
		{"lane failed on a backend, exit 0 (F5)", false, &EnrichCall{CapUsed: 4, Backend: "object read failed: down",
			Result: laneCall(visioncanonical.EnrichVLMStats{Candidates: 2}, 4).Result}, nil,
			&EnrichmentTerminal{Progress: -1, Message: "backend: object read failed: down", Cause: EnrichmentRetryable}},
		{"lane bundle unresolvable", false, laneCall(visioncanonical.EnrichVLMStats{Candidates: 2}, 4), nil,
			&EnrichmentTerminal{Progress: -1, Message: "lane: unresolvable_model (calls 0, reused 0, errors 0, candidates 2, cap 4)", Cause: EnrichmentLaneFailed,
				Lane: &EnrichmentLane{Cause: LaneUnresolvableModel, CapUsed: 4}}},
		{"no call and no error", false, nil, nil,
			&EnrichmentTerminal{Progress: -1, Message: "sidecar: no call was made", Cause: EnrichmentRetryable}},
		{"lease_lost while Go's lease holds", false, &EnrichCall{Result: &visioncanonical.EnrichResult{Outcome: visioncanonical.EnrichLeaseLost}}, nil,
			&EnrichmentTerminal{Progress: -1, Message: "sidecar: outcome lease_lost while the run lease is held", Cause: EnrichmentRetryable}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			got := ClassifyEnrichment(tc.leaseLost, tc.call, tc.setupErr, 0)
			gotJSON, _ := json.Marshal(got)
			wantJSON, _ := json.Marshal(tc.want)
			if string(gotJSON) != string(wantJSON) {
				t.Fatalf("terminal = %s\nwant       %s", gotJSON, wantJSON)
			}
		})
	}
}

// enrichSidecar records the enrichment request and attempt and answers a call.
type enrichSidecar struct {
	requests []visioncanonical.EnrichRequest
	attempts []EnrichAttempt
	call     *EnrichCall
}

func (s *enrichSidecar) Enrich(_ context.Context, request visioncanonical.EnrichRequest, attempt EnrichAttempt) (*EnrichCall, error) {
	s.requests = append(s.requests, request)
	s.attempts = append(s.attempts, attempt)
	return s.call, nil
}

func enrichInput(v EnrichmentVerdict) EnrichInput {
	in := testInput()
	return EnrichInput{Row: &entity.Task{ID: "row-1", DocID: in.Doc.ID, TaskType: EnrichmentTaskType}, Verdict: v, Doc: in.Doc, KB: in.KB, Tenant: in.Tenant}
}

func enrichRunner(t *testing.T, sidecar *enrichSidecar, store *fakeStore) (*Runner, *fakeModels) {
	t.Helper()
	models := &fakeModels{}
	r := testRunner(&fakeSidecar{}, store, &fakePurger{})
	r.Models, r.Enricher, r.ChatMode, r.ChatStubURL, r.VLMCallCap = models, sidecar, "stub", "http://chat-stub:8080", 7
	return r, models
}

// TestRunnerEnrichBuildsTheRequest pins P54 and the lane slot: the request
// carries the text sparse settings, the inventory and the row's generation;
// vision_model_config is set exactly for a document the fork's vision writer
// runs on (vision_for_doc), resolved from the effective vision_retrieval_id;
// the lane's image2text config, the configured cap and the gateway's VLM model
// exactly when the row names a lane model, cap 0 otherwise.
func TestRunnerEnrichBuildsTheRequest(t *testing.T) {
	ref := "jina-v4@default@HuggingFace"
	store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1, SettingsGeneration: 4,
		ParserConfig: entity.JSONMap{"vision_retrieval_id": ref}},
		docConfig: &entity.ForkDocumentConfig{ParserConfig: entity.JSONMap{"vision_retrieval_id": "stale@default@HuggingFace"}},
		inventory: [][2]string{{"trial-kb", "crop-a.jpg"}, {"trial-kb", "crop-b.jpg"}}}
	t.Run("vision on, lane on", func(t *testing.T) {
		sidecar := &enrichSidecar{call: doneCall("7.vlm1.0123456789")}
		r, models := enrichRunner(t, sidecar, store)
		v := EnrichmentVerdict{Generation: "log-1", SettingsGeneration: 4, ExpectedVersion: "7.vlm1.0123456789",
			VLMModel: "62812a38b00c11f1b27127838a5dd4f4", VisionForDoc: true, Published: true}
		call, err := r.Enrich(context.Background(), enrichInput(v))
		if err != nil || call.CapUsed != 7 {
			t.Fatalf("call %+v, %v; want cap 7 recorded", call, err)
		}
		req, attempt := sidecar.requests[0], sidecar.attempts[0]
		if req.Settings.Qdrant != productionTextSparse || req.VisionModelConfig == nil || req.VisionModelConfig.Ref != ref ||
			fmt.Sprint(models.asked) != "[trial-tenant|"+ref+"]" {
			t.Fatalf("vision slot %+v asked %v, settings %+v", req.VisionModelConfig, models.asked, req.Settings)
		}
		if req.VLMModelConfig == nil || req.VLMModelConfig.Ref != v.VLMModel || req.VLMModelConfig.ModelType != visioncanonical.VLMModelType ||
			req.VLMModelConfig.Mode != "stub" || req.VLMModelConfig.APIBase != "http://chat-stub:8080" || req.VLMCallCap != 7 {
			t.Fatalf("lane slot %+v cap %d", req.VLMModelConfig, req.VLMCallCap)
		}
		if attempt.VLM == nil || attempt.VLM.Name != "vlm-model" || attempt.VLM.Mode != "stub" || attempt.VLM.InputLimit <= 0 {
			t.Fatalf("gateway VLM %+v", attempt.VLM)
		}
		if req.ParseGeneration != "log-1" || req.Scope.Generation != "log-1" || req.RequestID != "enrich-row-1" ||
			fmt.Sprint(req.ObjectKeys) != "[[trial-kb crop-a.jpg] [trial-kb crop-b.jpg]]" || req.Collection != "ragflow_trial-tenant" {
			t.Fatalf("request %+v", req)
		}
		if attempt.Generation != "log-1" || attempt.ExpectedVersion != v.ExpectedVersion || attempt.SettingsGeneration != 4 ||
			attempt.VisionCollection != "ragflow_trial-tenant_trial-kb_vision" || attempt.TaskID != "row-1" {
			t.Fatalf("attempt %+v", attempt)
		}
		var task map[string]any
		if err := json.Unmarshal(req.Task, &task); err != nil || task["id"] != "row-1" || task["generation"] != "log-1" ||
			task["from_page"] != float64(EnrichmentPage) || task["to_page"] != float64(EnrichmentPage) || task["name"] != "outline-fixture.pdf" {
			t.Fatalf("task %v (%v)", task, err)
		}
	})
	t.Run("vision off, lane off", func(t *testing.T) {
		sidecar := &enrichSidecar{call: doneCall("7")}
		r, models := enrichRunner(t, sidecar, store)
		call, err := r.Enrich(context.Background(), enrichInput(EnrichmentVerdict{Generation: "log-1", ExpectedVersion: "7"}))
		if err != nil || call.CapUsed != 0 {
			t.Fatalf("call %+v, %v", call, err)
		}
		req := sidecar.requests[0]
		if req.VisionModelConfig != nil || req.VLMModelConfig != nil || req.VLMCallCap != 0 || sidecar.attempts[0].VLM != nil ||
			len(models.asked) != 0 || len(models.vlmAsked) != 0 {
			t.Fatalf("slots %+v %+v cap %d", req.VisionModelConfig, req.VLMModelConfig, req.VLMCallCap)
		}
	})
	// E1/E2 (S5): the caller applies the lane's chat mode once. Stub mode is the
	// subtest above (stub URL, mode stub); in cloud mode the resolved endpoint is
	// kept with mode cloud, and a missing chat key refuses before any call.
	t.Run("lane on, cloud", func(t *testing.T) {
		v := EnrichmentVerdict{Generation: "log-1", ExpectedVersion: "7.vlm1.0123456789", VLMModel: "62812a38b00c11f1b27127838a5dd4f4"}
		key := filepath.Join(t.TempDir(), "chat_key")
		if err := os.WriteFile(key, []byte("sk-test\n"), 0o600); err != nil {
			t.Fatal(err)
		}
		sidecar := &enrichSidecar{call: doneCall("7.vlm1.0123456789")}
		r, _ := enrichRunner(t, sidecar, store)
		r.ChatMode, r.ChatKeyFile = "cloud", key
		if _, err := r.Enrich(context.Background(), enrichInput(v)); err != nil {
			t.Fatal(err)
		}
		req := sidecar.requests[0]
		if req.VLMModelConfig == nil || req.VLMModelConfig.Mode != visioncanonical.ChatModeCloud ||
			req.VLMModelConfig.APIBase != "https://api.cloud.example/v1" || sidecar.attempts[0].VLM.Mode != "cloud" {
			t.Fatalf("cloud lane slot %+v", req.VLMModelConfig)
		}
		missing := &enrichSidecar{call: doneCall("7.vlm1.0123456789")}
		r, _ = enrichRunner(t, missing, store)
		r.ChatMode, r.ChatKeyFile = "cloud", filepath.Join(t.TempDir(), "absent")
		if _, err := r.Enrich(context.Background(), enrichInput(v)); err == nil || len(missing.requests) != 0 {
			t.Fatalf("cloud without a key: err %v, calls %d; want a refusal before any call", err, len(missing.requests))
		}
	})
	// r1 F1: a lane model the rows refuse still runs the enrichment, with the lane
	// marked unresolvable (no slot, cap 0, no gateway VLM): the fork's own code
	// writes the deterministic groups and fails the lane only with candidates.
	t.Run("lane model refused", func(t *testing.T) {
		sidecar := &enrichSidecar{call: doneCall("7.vlm1.0123456789")}
		r, models := enrichRunner(t, sidecar, store)
		models.vlmErr = fmt.Errorf("%w: image2text model %q cannot be used as a image2text model", ErrVLMModelRefused, "m")
		call, err := r.Enrich(context.Background(), enrichInput(EnrichmentVerdict{Generation: "log-1", ExpectedVersion: "7.vlm1.0123456789",
			VLMModel: "62812a38b00c11f1b27127838a5dd4f4"}))
		if err != nil || call.CapUsed != 0 || len(sidecar.requests) != 1 {
			t.Fatalf("call %+v, err %v, calls %d; want one call", call, err, len(sidecar.requests))
		}
		req := sidecar.requests[0]
		if !req.VLMUnresolvable || req.VLMModelConfig != nil || req.VLMCallCap != 0 || sidecar.attempts[0].VLM != nil {
			t.Fatalf("lane slot %+v cap %d unresolvable %v gateway VLM %+v", req.VLMModelConfig, req.VLMCallCap, req.VLMUnresolvable, sidecar.attempts[0].VLM)
		}
	})
	// r1 F2: a failed store read is no model refusal: a setup error before any call (retryable).
	t.Run("lane model store error", func(t *testing.T) {
		sidecar := &enrichSidecar{call: doneCall("7")}
		r, models := enrichRunner(t, sidecar, store)
		models.vlmErr = errors.New("image2text model: no such table: tenant_model")
		_, err := r.Enrich(context.Background(), enrichInput(EnrichmentVerdict{Generation: "log-1", ExpectedVersion: "7",
			VLMModel: "62812a38b00c11f1b27127838a5dd4f4"}))
		if err == nil || len(sidecar.requests) != 0 {
			t.Fatalf("err %v, calls %d; want a setup error before any call", err, len(sidecar.requests))
		}
		if got := ClassifyEnrichment(false, nil, err, 0); got.Cause != EnrichmentRetryable || got.Lane != nil {
			t.Fatalf("classified %+v; want retryable setup", got)
		}
	})
	t.Run("resolvable lane carries no unresolvable flag", func(t *testing.T) {
		sidecar := &enrichSidecar{call: doneCall("7.vlm1.0123456789")}
		r, _ := enrichRunner(t, sidecar, store)
		if _, err := r.Enrich(context.Background(), enrichInput(EnrichmentVerdict{Generation: "log-1", ExpectedVersion: "7.vlm1.0123456789",
			VLMModel: "62812a38b00c11f1b27127838a5dd4f4"})); err != nil || sidecar.requests[0].VLMUnresolvable {
			t.Fatalf("err %v, request %+v", err, sidecar.requests[0])
		}
	})
}

// enrichQdrant answers the enrichment call's reads: one scroll page per
// collection and the vision collection's existence.
type enrichQdrant struct {
	mu           sync.Mutex
	visionExists bool
	pages        map[string][][]map[string]any // collection -> pages of payloads
	paths        []string
}

func (q *enrichQdrant) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	body, _ := io.ReadAll(r.Body)
	q.mu.Lock()
	q.paths = append(q.paths, r.Method+" "+r.URL.Path)
	q.mu.Unlock()
	w.Header().Set("Content-Type", "application/json")
	parts := strings.Split(strings.TrimPrefix(r.URL.Path, "/collections/"), "/")
	switch {
	case strings.HasSuffix(r.URL.Path, "/exists"):
		_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": map[string]any{"exists": q.visionExists}})
	case strings.HasSuffix(r.URL.Path, "/points/scroll"):
		var req struct {
			Offset any `json:"offset"`
		}
		_ = json.Unmarshal(body, &req)
		page := 0
		if req.Offset != nil {
			fmt.Sscan(fmt.Sprint(req.Offset), &page)
		}
		pages := q.pages[parts[0]]
		points := []map[string]any{}
		var next any
		if page < len(pages) {
			for i, payload := range pages[page] {
				points = append(points, map[string]any{"id": fmt.Sprintf("p%d-%d", page, i), "payload": payload})
			}
			if page+1 < len(pages) {
				next = page + 1
			}
		}
		_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": map[string]any{"points": points, "next_page_offset": next}})
	default:
		_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": map[string]any{}})
	}
}

func textPoint(id string, extra map[string]any) map[string]any {
	payload := map[string]any{"id": id, "kb_id": "kb1", "doc_id": "doc1"}
	for k, v := range extra {
		payload[k] = v
	}
	return payload
}

// TestDocumentPointIDsReadsTheForksMembers pins the TextChunkIDs set against
// the fork loader's filter (artifact_enrichment.py:165 must_not exists
// artifact_group_kind, compile_kwd): every page of the scroll, without group
// points and compiled products; the vision set keeps every point.
func TestDocumentPointIDsReadsTheForksMembers(t *testing.T) {
	q := &enrichQdrant{pages: map[string][][]map[string]any{"ragflow_t1": {
		{textPoint("aaaaaaaaaaaaaaa1", nil), textPoint("aaaaaaaaaaaaaaa2", map[string]any{"artifact_group_kind": "figure"})},
		{textPoint("aaaaaaaaaaaaaaa3", map[string]any{"compile_kwd": "wiki"}), textPoint("aaaaaaaaaaaaaaa4", map[string]any{"artifact_group_kind": ""})},
	}}}
	server := httptest.NewServer(q)
	defer server.Close()
	client, err := qdrant.NewClient(server.URL, server.Client())
	if err != nil {
		t.Fatal(err)
	}
	scope := qdrant.Scope{DatasetID: "kb1", DocID: "doc1"}
	ids, err := documentPointIDs(context.Background(), client, "ragflow_t1", scope, true)
	if err != nil || fmt.Sprint(ids) != "[aaaaaaaaaaaaaaa1 aaaaaaaaaaaaaaa4]" {
		t.Fatalf("text ids = %v, %v; want both pages without the group and the compiled product", ids, err)
	}
	ids, err = documentPointIDs(context.Background(), client, "ragflow_t1", scope, false)
	if err != nil || len(ids) != 4 {
		t.Fatalf("vision-style ids = %v, %v; want every point", ids, err)
	}
}

const enrichHelperEnv = "FORKRUN_ENRICH_HELPER"

// TestForkEnrichHelperProcess is the fake enrichment-mode sidecar: "stamp"
// writes the version through the gateway and reports done; "checkpoint" tries
// the task checkpoint route, which an enrichment attempt refuses, and exits
// with the sidecar's code.
func TestForkEnrichHelperProcess(t *testing.T) {
	mode := os.Getenv(enrichHelperEnv)
	if mode == "" {
		return
	}
	var request visioncanonical.EnrichRequest
	if err := json.NewDecoder(os.Stdin).Decode(&request); err != nil {
		os.Exit(3)
	}
	do := func(method, path, body string) int {
		req, _ := http.NewRequest(method, request.GatewayURL+path, strings.NewReader(body))
		req.Header.Set("Content-Type", "application/json")
		resp, err := http.DefaultClient.Do(req)
		if err != nil {
			os.Exit(4)
		}
		resp.Body.Close()
		return resp.StatusCode
	}
	switch mode {
	case "stamp":
		if do(http.MethodPut, "/enrichment/version", `{"version":"7"}`) != http.StatusOK {
			os.Exit(6)
		}
		result := map[string]any{"schema": request.Schema, "request_id": request.RequestID, "scope": request.Scope, "profile": request.Profile,
			"outcome": "done", "progress_msg": "Done", "stamp_version": "7", "stats": map[string]any{"chunks": 2, "unplaced": 0, "groups": 1,
				"vlm_groups": 0, "vision_written": 0, "ordinary_written": 1, "gc_removed": 0, "stamps_cleared": 0,
				"vlm": map[string]any{"calls": 0, "reused": 0, "errors": 0, "stopped_at_cap": false, "candidates": 0}}}
		_ = json.NewEncoder(os.Stdout).Encode(result)
		os.Exit(0)
	case "checkpoint":
		if do(http.MethodPut, "/task/chunk_ids", `{"task_id":"row-1","chunk_ids":"[]"}`) == http.StatusOK {
			fmt.Fprintln(os.Stderr, "canonical: checkpoint_admitted")
		} else {
			fmt.Fprintln(os.Stderr, "canonical: gateway_refused")
		}
		os.Exit(1)
	}
	os.Exit(9)
}

// enrichProcess is a ProcessSidecar running the helper in mode against q.
func enrichProcess(t *testing.T, mode string, q http.Handler) *ProcessSidecar {
	t.Helper()
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	upstream := httptest.NewServer(q)
	t.Cleanup(upstream.Close)
	lock := &flakyLock{}
	lock.renew.Store(true)
	limits := testIndexLimits()
	return &ProcessSidecar{Command: visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkEnrichHelperProcess$"},
		Env: []string{enrichHelperEnv + "=" + mode}}, Limits: Limits{Enrich: limits}, QdrantURL: upstream.URL, HTTPClient: upstream.Client(),
		State: noState{}, Tasks: noTasks{}, RemoveObj: func(context.Context, string, string) error { return nil },
		CollectionLock: func(string, time.Duration) Lock { return lock }, LockTTL: time.Minute, LockRenewEvery: 20 * time.Second, StopTimeout: 5 * time.Second}
}

func enrichRequestAttempt(written *[]string) (visioncanonical.EnrichRequest, EnrichAttempt) {
	scope := visioncanonical.Scope{TenantID: "t1", KBID: "kb1", DocID: "doc1", Generation: "g1"}
	request := visioncanonical.EnrichRequest{Schema: visioncanonical.EnrichSchema, RequestID: "enrich-row-1", Scope: scope,
		Profile: visioncanonical.Profile, Task: json.RawMessage(`{}`), Collection: "ragflow_t1", ObjectKeys: [][2]string{},
		EmbeddingBatchSize: 16, DocBulkSize: 4, ParseGeneration: "g1"}
	attempt := EnrichAttempt{Collection: "ragflow_t1", KBID: "kb1", DocID: "doc1", TaskID: "row-1", Generation: "g1", ExpectedVersion: "7",
		VisionCollection: "ragflow_t1_kb1_vision", ObjectKeys: [][2]string{}, CurrentGeneration: noSettingsChange,
		Document: func(context.Context) (forkindex.EnrichmentDocument, error) {
			return forkindex.EnrichmentDocument{Completed: true, Generation: "g1", Done: true}, nil
		},
		WriteVersion: func(_ context.Context, version string) (int64, error) {
			*written = append(*written, version)
			return 1, nil
		}}
	return request, attempt
}

// TestProcessSidecarEnrichCallsWithoutCompensation pins the call: the gateway
// serves the version stamp, the call reports it with the validated result, and
// a vision collection that does not exist is not admitted.
func TestProcessSidecarEnrichCallsWithoutCompensation(t *testing.T) {
	q := &enrichQdrant{pages: map[string][][]map[string]any{"ragflow_t1": {{textPoint("aaaaaaaaaaaaaaa1", nil)}}}}
	var written []string
	request, attempt := enrichRequestAttempt(&written)
	call, err := enrichProcess(t, "stamp", q).Enrich(context.Background(), request, attempt)
	if err != nil || call.Err != nil || call.Refusal != nil || call.Stamp != "7" || call.Result == nil ||
		call.Result.Outcome != visioncanonical.EnrichDone || fmt.Sprint(written) != "[7]" {
		t.Fatalf("call %+v, %v, written %v", call, err, written)
	}
	if got := ClassifyEnrichment(false, call, nil, 0); got == nil || got.Progress != 1 {
		t.Fatalf("terminal %+v; want done", got)
	}
}

// TestProcessSidecarEnrichRefusesTheCheckpoint pins the enrichment attempt's
// task checkpoint: the row's chunk_ids is Go's verdict, so a checkpoint write of
// the row is never admitted (the fork's enrichment run makes none); the
// sidecar's exit code reaches the call, and the row is retryable.
func TestProcessSidecarEnrichRefusesTheCheckpoint(t *testing.T) {
	q := &enrichQdrant{pages: map[string][][]map[string]any{"ragflow_t1": {{textPoint("aaaaaaaaaaaaaaa1", nil)}}}}
	var written []string
	request, attempt := enrichRequestAttempt(&written)
	call, err := enrichProcess(t, "checkpoint", q).Enrich(context.Background(), request, attempt)
	if err != nil || visioncanonical.FailureCode(call.Err) != "gateway_refused" || len(written) != 0 {
		t.Fatalf("call %+v, %v; want the checkpoint not admitted and the exit code kept", call, err)
	}
	if got := ClassifyEnrichment(false, call, nil, 0); got == nil || got.Cause != EnrichmentRetryable || got.Message != "sidecar: gateway_refused" {
		t.Fatalf("terminal %+v; want the retryable sidecar row", got)
	}
}

// TestProcessSidecarEnrichAdmitsAnExistingVisionCollection pins the S2 hand-off
// F4: an existing vision collection is admitted with the dataset's recorded
// settings (vision-off documents included, the fork's GC deletes there), and an
// existing collection without recorded settings fails before any call.
func TestProcessSidecarEnrichAdmitsAnExistingVisionCollection(t *testing.T) {
	q := &enrichQdrant{visionExists: true, pages: map[string][][]map[string]any{
		"ragflow_t1":            {{textPoint("aaaaaaaaaaaaaaa1", nil)}},
		"ragflow_t1_kb1_vision": {{textPoint("bbbbbbbbbbbbbbb1", nil)}}}}
	var written []string
	request, attempt := enrichRequestAttempt(&written)
	attempt.Recorded = func(context.Context) (map[string]string, error) { return nil, nil }
	if _, err := enrichProcess(t, "stamp", q).Enrich(context.Background(), request, attempt); !errors.Is(err, ErrVisionSettingsUnrecorded) {
		t.Fatalf("err %v; want ErrVisionSettingsUnrecorded before the call", err)
	}
	attempt.Recorded = func(context.Context) (map[string]string, error) {
		return map[string]string{"vision_quantization": "", "vision_sparse_mode": "off", "vision_sparse_model_id": "",
			"vision_retrieval_id": "jina@default@HuggingFace"}, nil
	}
	call, err := enrichProcess(t, "stamp", q).Enrich(context.Background(), request, attempt)
	if err != nil || call.Err != nil || call.Stamp != "7" {
		t.Fatalf("call %+v, %v", call, err)
	}
	scrolled := false
	for _, p := range q.paths {
		scrolled = scrolled || p == "POST /collections/ragflow_t1_kb1_vision/points/scroll"
	}
	if !scrolled {
		t.Fatalf("paths %v; want the vision points read", q.paths)
	}
}

// TestProcessSidecarEnrichFencesTheSettings pins the settings fence of the
// enrichment call: a settings generation that moved since the parse fails the
// call before the process starts (no stamp written).
func TestProcessSidecarEnrichFencesTheSettings(t *testing.T) {
	q := &enrichQdrant{pages: map[string][][]map[string]any{"ragflow_t1": {{textPoint("aaaaaaaaaaaaaaa1", nil)}}}}
	var written []string
	request, attempt := enrichRequestAttempt(&written)
	attempt.CurrentGeneration = func(context.Context) (int64, error) { return 1, nil }
	if _, err := enrichProcess(t, "stamp", q).Enrich(context.Background(), request, attempt); !errors.Is(err, ErrSettingsChanged) || len(written) != 0 {
		t.Fatalf("err %v, written %v; want ErrSettingsChanged before the call", err, written)
	}
}

// TestProcessSidecarEnrichNamesTheObjectBound pins that a document with more
// inventoried objects than the request admits fails before any call with the
// count and the bound named (the row's setup message), not the bare
// request error.
func TestProcessSidecarEnrichNamesTheObjectBound(t *testing.T) {
	var written []string
	request, attempt := enrichRequestAttempt(&written)
	limits := testIndexLimits()
	for i := 0; i <= limits.MaxObjects; i++ {
		request.ObjectKeys = append(request.ObjectKeys, [2]string{"kb1", fmt.Sprintf("crop-%d", i)})
	}
	attempt.ObjectKeys = request.ObjectKeys
	p := &ProcessSidecar{Limits: Limits{Enrich: limits}, QdrantURL: "http://127.0.0.1:1"}
	call, err := p.Enrich(context.Background(), request, attempt)
	want := fmt.Sprintf("enrich: the document has %d inventoried objects, over the sidecar request's bound of %d", limits.MaxObjects+1, limits.MaxObjects)
	if call != nil || err == nil || err.Error() != want {
		t.Fatalf("call %v, err %v; want %q", call, err, want)
	}
	if got := ClassifyEnrichment(false, nil, err, 0); got.Message != "setup: "+want || got.Cause != EnrichmentRetryable {
		t.Fatalf("row %+v", got)
	}
}
