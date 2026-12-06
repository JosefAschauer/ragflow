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

// classifyKeys are a row's resource keys in the classifier pins: embedding and
// vision on one runtime, the VLM elsewhere.
var classifyKeys = EnrichmentKeys{forkindex.ResourceEmbedding: "runtime:8000", forkindex.ResourceVision: "runtime:8000",
	forkindex.ResourceVLM: "openrouter.ai:443", forkindex.ResourceStore: "store", forkindex.ResourceObjects: "objects",
	forkindex.ResourceMemory: "memory"}

// classified is what a classifier pin compares: the write's kind, never its
// message.
type classified struct {
	Progress                     float64
	Cause, Code, Class, Resource string
	Lane                         *EnrichmentLane
	Requeue                      bool
}

func classifiedOf(t *EnrichmentTerminal) *classified {
	if t == nil {
		return nil
	}
	return &classified{Progress: t.Progress, Cause: t.Cause, Code: t.Code, Class: t.Class, Resource: t.Resource, Lane: t.Lane, Requeue: t.Requeue}
}

func waitingOn(class, resource string) *classified {
	return &classified{Progress: -1, Cause: EnrichmentWaiting, Class: class, Resource: resource}
}

func failedWith(cause, code string) *classified {
	return &classified{Progress: -1, Cause: cause, Code: code}
}

// TestClassifyEnrichmentFollowsTheResultOrder pins unit 4 design §4.3, one row
// per input shape (pins 15, 17, 18, 19, 20): the lease gate; a stamp the
// gateway wrote is done whatever the outcome; the refusals; setup errors by
// their type (a backend read waits on store, a validation fails with its
// code, a settings change re-queues); the process result (a backend failure
// waits on its resource, resource codes, other codes, an OOM kill, a kill
// during a resource call or outside one, the transport limit); the outcome
// and the lane's error facts.
func TestClassifyEnrichmentFollowsTheResultOrder(t *testing.T) {
	refusal := &forkindex.Refusal{Status: http.StatusForbidden, Reason: "point id outside this attempt"}
	exit := func(code string) error { return &visioncanonical.ProcessError{Code: code} }
	killed := errors.New("signal: killed")
	inFlight := func(resource string) forkindex.ResourceJournal { return forkindex.ResourceJournal{InFlight: resource} }
	lane := func(vlm visioncanonical.EnrichVLMStats) *EnrichCall { return laneCall(vlm, 4) }
	cases := []struct {
		name string
		in   ClassifyInput
		want *classified
	}{
		{"lease lost, sidecar done", ClassifyInput{LeaseLost: true, Call: doneCall("7")}, nil},
		{"lease lost, setup failed", ClassifyInput{LeaseLost: true, SetupErr: errors.New("collection lock: down")}, nil},
		{"done with the gateway's stamp", ClassifyInput{Call: doneCall("7")}, &classified{Progress: 1}},
		{"stamp written, outcome abandoned (F16)", ClassifyInput{Call: &EnrichCall{Stamp: "7",
			Result: &visioncanonical.EnrichResult{Outcome: visioncanonical.EnrichAbandoned}}}, &classified{Progress: 1}},
		{"stamp written, then killed", ClassifyInput{Call: &EnrichCall{Stamp: "7", Err: killed}}, &classified{Progress: 1}},
		{"stamp written behind a refusal", ClassifyInput{Call: &EnrichCall{Refusal: refusal, Stamp: "7", Result: doneCall("7").Result}},
			&classified{Progress: 1}},
		{"done without a stamp", ClassifyInput{Call: &EnrichCall{Result: doneCall("7").Result}}, failedWith(EnrichmentRefused, CodeStampMissing)},
		{"child too large", ClassifyInput{SetupErr: &ChildTooLarge{Kind: "enrich"}}, failedWith(EnrichmentRefused, CodeChildTooLarge)},
		{"settings changed", ClassifyInput{SetupErr: ErrSettingsChanged}, &classified{Requeue: true}},
		{"backend read at setup", ClassifyInput{SetupErr: storeError("enrich: text points: %w", errors.New("qdrant down"))},
			waitingOn(WaitUnavailable, "store")},
		{"validation at setup", ClassifyInput{SetupErr: setupError(CodeObjectOutside, errors.New("outside"))}, failedWith(EnrichmentFailed, CodeObjectOutside)},
		{"runner not loaded", ClassifyInput{SetupErr: &SetupError{Code: CodeRunner, Err: errors.New("no fork_sidecar")}}, failedWith(EnrichmentFailed, CodeRunner)},
		{"handler panic", ClassifyInput{SetupErr: &SetupError{Code: CodePanic, Err: errors.New("panic: x")}}, failedWith(EnrichmentFailed, CodePanic)},
		{"admission ended by the context", ClassifyInput{SetupErr: context.Canceled}, waitingOn(WaitInterrupted, "")},
		{"untyped setup error", ClassifyInput{SetupErr: errors.New("boom")}, failedWith(EnrichmentFailed, CodeSetup)},
		{"no call and no error", ClassifyInput{}, failedWith(EnrichmentFailed, CodeNoCall)},
		{"gateway refusal, process exited", ClassifyInput{Call: &EnrichCall{Refusal: refusal, Err: exit("gateway_refused")}},
			failedWith(EnrichmentRefused, CodeGatewayRefused)},
		{"stale exit", ClassifyInput{Call: &EnrichCall{Err: exit("document_stale")}}, failedWith(EnrichmentAbandoned, "")},
		{"backend failure on objects, with a child error (pin 17)", ClassifyInput{Call: &EnrichCall{Err: exit("runtime_failure:KeyError:x"),
			Backend: "object read failed: down", BackendResource: forkindex.ResourceObjects}}, waitingOn(WaitUnavailable, "objects")},
		{"backend failure behind a lane error, exit 0 (pin 17)", ClassifyInput{Call: &EnrichCall{CapUsed: 4, Backend: "object read failed: down",
			BackendResource: forkindex.ResourceObjects, Result: lane(visioncanonical.EnrichVLMStats{Errors: 1, Candidates: 2}).Result}},
			waitingOn(WaitUnavailable, "objects")},
		{"backend failure without a resource", ClassifyInput{Call: &EnrichCall{Backend: "decision read failed"}}, waitingOn(WaitUnavailable, "store")},
		{"embedding unavailable", ClassifyInput{Call: &EnrichCall{Err: exit("resource_unavailable_embedding")}},
			waitingOn(WaitUnavailable, "runtime:8000")},
		{"vision unavailable", ClassifyInput{Call: &EnrichCall{Err: exit("resource_unavailable_vision")}}, waitingOn(WaitUnavailable, "runtime:8000")},
		{"embedding rejected", ClassifyInput{Call: &EnrichCall{Err: exit("resource_rejected_embedding")}},
			failedWith(EnrichmentFailed, "resource_rejected_embedding")},
		{"boundary code", ClassifyInput{Call: &EnrichCall{Err: exit("vlm_model_ref")}}, failedWith(EnrichmentFailed, "vlm_model_ref")},
		{"runtime failure", ClassifyInput{Call: &EnrichCall{Err: exit("runtime_failure:KeyError:rag.x")}},
			failedWith(EnrichmentFailed, "runtime_failure:KeyError:rag.x")},
		{"missing dependency", ClassifyInput{Call: &EnrichCall{Err: exit("missing_dependency:xxhash")}},
			failedWith(EnrichmentFailed, "missing_dependency:xxhash")},
		{"OOM-killed, not alone", ClassifyInput{Call: &EnrichCall{Err: killed, OOMKilled: true}}, waitingOn(WaitUnavailable, "memory")},
		{"killed during a vision call (pin 15)", ClassifyInput{Call: &EnrichCall{Err: context.DeadlineExceeded, Journal: inFlight("vision")}},
			waitingOn(WaitUnavailable, "runtime:8000")},
		{"killed after begin, ok (pin 15)", ClassifyInput{Call: &EnrichCall{Err: killed, Journal: inFlight("")}}, waitingOn(WaitInterrupted, "")},
		{"killed after a failed VLM call ended (R2-6)", ClassifyInput{Call: &EnrichCall{Err: killed}}, waitingOn(WaitInterrupted, "")},
		{"output over the limit", ClassifyInput{Call: &EnrichCall{Err: visioncanonical.ErrLimit}}, failedWith(EnrichmentFailed, CodeLimit)},
		{"lane: the model was unavailable", ClassifyInput{Call: lane(visioncanonical.EnrichVLMStats{Calls: 2, Errors: 1, ErrorsUnavailable: 1})},
			waitingOn(WaitUnavailable, "openrouter.ai:443")},
		{"lane: an unusable reply", ClassifyInput{Call: lane(visioncanonical.EnrichVLMStats{Calls: 2, Errors: 1, ErrorsUnusable: 1})},
			waitingOn(WaitUnusable, "vlm")},
		{"lane: the model rejected a request", ClassifyInput{Call: lane(visioncanonical.EnrichVLMStats{Calls: 1, Errors: 1, ErrorsRejected: 1})},
			failedWith(EnrichmentFailed, CodeLaneRejected)},
		{"lane: a local error (unreadable crop, no call)", ClassifyInput{Call: lane(visioncanonical.EnrichVLMStats{Errors: 1, Candidates: 2})},
			failedWith(EnrichmentFailed, CodeLaneLocal)},
		{"lane: capped", ClassifyInput{Call: lane(visioncanonical.EnrichVLMStats{Calls: 3, StoppedAtCap: true, Candidates: 5})},
			&classified{Progress: -1, Cause: EnrichmentLaneFailed, Lane: &EnrichmentLane{Cause: LaneCapped, CapUsed: 4}}},
		{"lane: model refused in Go", ClassifyInput{Call: lane(visioncanonical.EnrichVLMStats{Candidates: 2})},
			&classified{Progress: -1, Cause: EnrichmentLaneFailed, Lane: &EnrichmentLane{Cause: LaneUnresolvableModel, CapUsed: 4}}},
		{"abandoned by the fork", ClassifyInput{Call: &EnrichCall{Result: &visioncanonical.EnrichResult{Outcome: visioncanonical.EnrichAbandoned}}},
			failedWith(EnrichmentAbandoned, "")},
		{"lease_lost while Go's lease holds", ClassifyInput{Call: &EnrichCall{Result: &visioncanonical.EnrichResult{Outcome: visioncanonical.EnrichLeaseLost}}},
			failedWith(EnrichmentFailed, CodeOutcome)},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			tc.in.Keys, tc.in.Expected = classifyKeys, "7"
			got, _ := json.Marshal(classifiedOf(ClassifyEnrichment(tc.in)))
			want, _ := json.Marshal(tc.want)
			if string(got) != string(want) {
				t.Fatalf("terminal = %s\nwant       %s", got, want)
			}
		})
	}
}

// TestClassifyEnrichmentReadsTheEvidence pins what a run proves of its
// resources (design §5.3 rule 4, review r2 R2-2/R2-3): the journal's ok
// times per hold key (embedding and vision on one key keep the latest), the
// bind's ok as Any only, and memory when the child exited without an OOM kill.
func TestClassifyEnrichmentReadsTheEvidence(t *testing.T) {
	t0 := time.Unix(1000, 0)
	call := doneCall("7")
	call.Journal = forkindex.ResourceJournal{OK: map[string]forkindex.ResourceCall{
		"embedding": {Any: t0.Add(2 * time.Second)}, "vision": {Any: t0.Add(time.Second), Work: t0.Add(time.Second)},
		"store": {Any: t0, Work: t0}}}
	call.ChildExited, call.Ended = true, t0.Add(3*time.Second)
	got := ClassifyEnrichment(ClassifyInput{Call: call, Keys: classifyKeys, Expected: "7"}).Evidence
	want := map[string]forkindex.ResourceCall{"runtime:8000": {Any: t0.Add(2 * time.Second), Work: t0.Add(time.Second)},
		"store": {Any: t0, Work: t0}, "memory": {Any: t0.Add(3 * time.Second), Work: t0.Add(3 * time.Second)}}
	if fmt.Sprint(got) != fmt.Sprint(want) {
		t.Fatalf("evidence %v\nwant     %v", got, want)
	}
	call.OOMKilled = true
	if _, ok := ClassifyEnrichment(ClassifyInput{Call: call, Keys: classifyKeys, Expected: "7"}).Evidence["memory"]; ok {
		t.Fatal("an OOM-killed child proved memory")
	}
}

// TestEnrichResourceWireGolden pins forkrun's half of the resource wire: every
// golden code is read as its kind and resource (pin 14).
func TestEnrichResourceWireGolden(t *testing.T) {
	raw, err := os.ReadFile("../../../vision_sidecar/testdata/enrich_resource_wire.json")
	if err != nil {
		t.Fatal(err)
	}
	var golden struct {
		Codes []string `json:"codes"`
	}
	if err := json.Unmarshal(raw, &golden); err != nil {
		t.Fatal(err)
	}
	for _, code := range golden.Codes {
		kind, resource, ok := resourceCode(code)
		if !ok || code != map[string]string{WaitUnavailable: resourceUnavailableOf, "rejected": resourceRejectedOf}[kind]+resource {
			t.Errorf("code %q read as %q %q %v", code, kind, resource, ok)
		}
	}
	if _, _, ok := resourceCode("resource_unavailable_disk"); ok {
		t.Error("a code naming no resource was read")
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

// TestPrepareEnrichDeclaresEveryResource pins pin 25's declaration half
// (design §5.3 rule 2, F4): a row declares all six resource kinds, its model
// endpoints by host:port (embedding and vision on one runtime are one key).
func TestPrepareEnrichDeclaresEveryResource(t *testing.T) {
	store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1, SettingsGeneration: 4,
		ParserConfig: entity.JSONMap{"vision_retrieval_id": "jina-v4@default@HuggingFace"}}, docConfig: &entity.ForkDocumentConfig{}}
	r, _ := enrichRunner(t, &enrichSidecar{call: doneCall("7")}, store)
	plan, err := r.PrepareEnrich(context.Background(), enrichInput(EnrichmentVerdict{Generation: "log-1", ExpectedVersion: "7.vlm1.0123456789",
		VLMModel: "62812a38b00c11f1b27127838a5dd4f4", VisionForDoc: true}))
	if err != nil {
		t.Fatal(err)
	}
	for _, kind := range forkindex.Resources {
		if plan.Keys[kind] == "" {
			t.Errorf("kind %s not declared: %v", kind, plan.Keys)
		}
	}
	if plan.Keys[forkindex.ResourceVLM] != "chat-stub:8080" || plan.Keys[forkindex.ResourceMemory] != "memory" {
		t.Fatalf("keys %v", plan.Keys)
	}
}

// runEnrich prepares and runs one row as the handler does.
func runEnrich(r *Runner, in EnrichInput) (*EnrichCall, error) {
	plan, err := r.PrepareEnrich(context.Background(), in)
	if err != nil {
		return nil, err
	}
	return r.Enrich(context.Background(), plan)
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
		call, err := runEnrich(r, enrichInput(v))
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
			attempt.VisionCollection != "ragflow_trial-tenant_trial-kb_vision" || attempt.TaskID != "row-1" ||
			attempt.TenantID != "trial-tenant" || attempt.Collection != TenantCollection(attempt.TenantID) {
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
		call, err := runEnrich(r, enrichInput(EnrichmentVerdict{Generation: "log-1", ExpectedVersion: "7"}))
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
		if _, err := runEnrich(r, enrichInput(v)); err != nil {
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
		if _, err := runEnrich(r, enrichInput(v)); err == nil || len(missing.requests) != 0 {
			t.Fatalf("cloud without a key: err %v, calls %d; want a refusal before any call", err, len(missing.requests))
		}
	})
	// T3a P13: the lane follows chat_model, never image_model.
	t.Run("lane on, image_model cloud", func(t *testing.T) {
		sidecar := &enrichSidecar{call: doneCall("7.vlm1.0123456789")}
		r, _ := enrichRunner(t, sidecar, store)
		r.ImageMode, r.ImageKeyFile = "cloud", filepath.Join(t.TempDir(), "absent")
		if _, err := runEnrich(r, enrichInput(EnrichmentVerdict{Generation: "log-1", ExpectedVersion: "7.vlm1.0123456789",
			VLMModel: "62812a38b00c11f1b27127838a5dd4f4"})); err != nil {
			t.Fatal(err)
		}
		req := sidecar.requests[0]
		if req.VLMModelConfig == nil || req.VLMModelConfig.Mode != visioncanonical.ChatModeStub ||
			req.VLMModelConfig.APIBase != "http://chat-stub:8080" || sidecar.attempts[0].VLM.Mode != "stub" {
			t.Fatalf("lane slot %+v, gateway VLM %+v; want stub", req.VLMModelConfig, sidecar.attempts[0].VLM)
		}
	})
	// r1 F1: a lane model the rows refuse still runs the enrichment, with the lane
	// marked unresolvable (no slot, cap 0, no gateway VLM): the fork's own code
	// writes the deterministic groups and fails the lane only with candidates.
	t.Run("lane model refused", func(t *testing.T) {
		sidecar := &enrichSidecar{call: doneCall("7.vlm1.0123456789")}
		r, models := enrichRunner(t, sidecar, store)
		models.vlmErr = fmt.Errorf("%w: image2text model %q cannot be used as a image2text model", ErrVLMModelRefused, "m")
		call, err := runEnrich(r, enrichInput(EnrichmentVerdict{Generation: "log-1", ExpectedVersion: "7.vlm1.0123456789",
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
		_, err := runEnrich(r, enrichInput(EnrichmentVerdict{Generation: "log-1", ExpectedVersion: "7",
			VLMModel: "62812a38b00c11f1b27127838a5dd4f4"}))
		if err == nil || len(sidecar.requests) != 0 {
			t.Fatalf("err %v, calls %d; want a setup error before any call", err, len(sidecar.requests))
		}
		// Unit 4: a model that cannot be resolved is the dataset's configuration.
		if got := ClassifyEnrichment(ClassifyInput{SetupErr: err}); got.Cause != EnrichmentFailed || got.Code != CodeModel {
			t.Fatalf("classified %+v; want failed, code model", got)
		}
	})
	t.Run("resolvable lane carries no unresolvable flag", func(t *testing.T) {
		sidecar := &enrichSidecar{call: doneCall("7.vlm1.0123456789")}
		r, _ := enrichRunner(t, sidecar, store)
		if _, err := runEnrich(r, enrichInput(EnrichmentVerdict{Generation: "log-1", ExpectedVersion: "7.vlm1.0123456789",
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
	// "probe:<name>=<status>;..." first reads each name's vision collection
	// existence through the gateway and exits with probe_mismatch unless every
	// answer has its status, then runs as "stamp".
	if spec, ok := strings.CutPrefix(mode, "probe:"); ok {
		for _, pair := range strings.Split(spec, ";") {
			name, want, _ := strings.Cut(pair, "=")
			if got := do(http.MethodGet, "/qdrant/collections/"+name+"/exists", ""); fmt.Sprint(got) != want {
				fmt.Fprintf(os.Stderr, "canonical: probe_mismatch %s %d\n", name, got)
				os.Exit(1)
			}
		}
		mode = "stamp"
	}
	switch mode {
	case "stamp":
		if do(http.MethodPut, "/enrichment/version", `{"version":"7"}`) != http.StatusOK {
			os.Exit(6)
		}
		result := map[string]any{"schema": request.Schema, "request_id": request.RequestID, "scope": request.Scope, "profile": request.Profile,
			"outcome": "done", "progress_msg": "Done", "stamp_version": "7", "stats": map[string]any{"chunks": 2, "unplaced": 0, "groups": 1,
				"vlm_groups": 0, "vision_written": 0, "ordinary_written": 1, "gc_removed": 0, "stamps_cleared": 0,
				"vlm": map[string]any{"calls": 0, "reused": 0, "errors": 0, "stopped_at_cap": false, "candidates": 0,
					"errors_unavailable": 0, "errors_rejected": 0, "errors_unusable": 0}}}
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
	return &ProcessSidecar{Admission: permissiveAdmission(), Command: visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkEnrichHelperProcess$"},
		Env: []string{enrichHelperEnv + "=" + mode}}, Limits: Limits{Enrich: limits}, QdrantURL: upstream.URL, HTTPClient: upstream.Client(),
		State: noState{}, Tasks: noTasks{}, RemoveObj: func(context.Context, string, string) error { return nil },
		CollectionLock: func(string, time.Duration) Lock { return lock }, LockTTL: time.Minute, LockRenewEvery: 20 * time.Second, StopTimeout: 5 * time.Second}
}

func enrichRequestAttempt(written *[]string) (visioncanonical.EnrichRequest, EnrichAttempt) {
	scope := visioncanonical.Scope{TenantID: "t1", KBID: "kb1", DocID: "doc1", Generation: "g1"}
	request := visioncanonical.EnrichRequest{Schema: visioncanonical.EnrichSchema, RequestID: "enrich-row-1", Scope: scope,
		Profile: visioncanonical.Profile, Task: json.RawMessage(`{}`), Collection: "ragflow_t1", ObjectKeys: [][2]string{},
		EmbeddingBatchSize: 16, DocBulkSize: 4, ParseGeneration: "g1"}
	attempt := EnrichAttempt{TenantID: "t1", Collection: "ragflow_t1", KBID: "kb1", DocID: "doc1", TaskID: "row-1", Generation: "g1", ExpectedVersion: "7",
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
	if got := ClassifyEnrichment(ClassifyInput{Call: call, Expected: "7"}); got == nil || got.Progress != 1 {
		t.Fatalf("terminal %+v; want done", got)
	}
	if !call.ChildExited || call.OOMKilled || call.Ended.IsZero() {
		t.Fatalf("child observation %+v; want an exit without an OOM kill", call)
	}
}

// TestProcessSidecarEnrichRefusesTheCheckpoint pins the enrichment attempt's
// task checkpoint: the row's chunk_ids is Go's verdict, so a checkpoint write of
// the row is never admitted (the fork's enrichment run makes none); the
// sidecar's exit code reaches the call, and the row fails with it.
func TestProcessSidecarEnrichRefusesTheCheckpoint(t *testing.T) {
	q := &enrichQdrant{pages: map[string][][]map[string]any{"ragflow_t1": {{textPoint("aaaaaaaaaaaaaaa1", nil)}}}}
	var written []string
	request, attempt := enrichRequestAttempt(&written)
	call, err := enrichProcess(t, "checkpoint", q).Enrich(context.Background(), request, attempt)
	if err != nil || visioncanonical.FailureCode(call.Err) != "gateway_refused" || len(written) != 0 {
		t.Fatalf("call %+v, %v; want the checkpoint not admitted and the exit code kept", call, err)
	}
	if got := ClassifyEnrichment(ClassifyInput{Call: call, Expected: "7"}); got == nil || got.Cause != EnrichmentFailed ||
		got.Code != "gateway_refused" {
		t.Fatalf("terminal %+v; want the failed row with the sidecar's code", got)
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

// TestProcessSidecarEnrichAdmitsTheWholeInventory pins that a document with
// more inventoried objects than a range's parse or index request admits still
// enriches: the allow-list is the document's inventory, bounded by the request
// bytes only (TCM documents hold up to about 19k objects).
func TestProcessSidecarEnrichAdmitsTheWholeInventory(t *testing.T) {
	q := &enrichQdrant{pages: map[string][][]map[string]any{"ragflow_t1": {{textPoint("aaaaaaaaaaaaaaa1", nil)}}}}
	var written []string
	request, attempt := enrichRequestAttempt(&written)
	for i := 0; i <= testIndexLimits().MaxObjects; i++ {
		request.ObjectKeys = append(request.ObjectKeys, [2]string{"kb1", fmt.Sprintf("crop-%d", i)})
	}
	attempt.ObjectKeys = request.ObjectKeys
	call, err := enrichProcess(t, "stamp", q).Enrich(context.Background(), request, attempt)
	if err != nil || call.Err != nil || call.Refusal != nil || call.Result == nil || call.Result.Outcome != visioncanonical.EnrichDone {
		t.Fatalf("call %+v, err %v", call, err)
	}
}
