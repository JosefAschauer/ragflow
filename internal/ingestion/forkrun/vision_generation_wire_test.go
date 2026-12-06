package forkrun

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/pyvalue"
	"ragflow/internal/visioncanonical"
)

// P-RC267 U4 pins: the vision generation on every wire the fork reads it
// from (the task dict, the plan request, the visual-graph scope, the query
// frame's dataset row). Each case is at wireGeneration with the KB struct at
// wireDecoy, so a dropped value (0) or the KB struct's value fails it.
const (
	wireGeneration int32 = 17 // N
	wireDecoy      int32 = 3  // M, the KB struct's live value
)

// goldenVisionGenerationWire is the cross-boundary golden of the four wire
// shapes (Q15): Go writes it (FORKRUN_UPDATE_GOLDEN=1) and compares it; the
// sidecar feeds each shape through its real reader.
const goldenVisionGenerationWire = "../../../vision_sidecar/testdata/go_vision_generation_wire.json"

// wireDecoyInput is testInput with the KB struct at M.
func wireDecoyInput() Input {
	in := testInput()
	kb := *in.KB
	kb.VisionGeneration = wireDecoy
	in.KB = &kb
	return in
}

// taskGeneration is a task dict's vision_generation as JSON carries it.
func taskGeneration(t *testing.T, task []byte) (int64, bool) {
	t.Helper()
	var fields map[string]json.RawMessage
	if err := json.Unmarshal(task, &fields); err != nil {
		t.Fatal(err)
	}
	raw, ok := fields["vision_generation"]
	if !ok {
		return 0, false
	}
	var n int64
	if err := json.Unmarshal(raw, &n); err != nil {
		t.Fatalf("vision_generation %s: %v", raw, err)
	}
	return n, true
}

// TestRunSendsTheSnapshotsGenerationOnEveryWire pins Q1 (the index task and
// the parse request's task) and Q6 (the plan request): a run whose snapshot
// is at N, the KB struct at M, sends N on each.
func TestRunSendsTheSnapshotsGenerationOnEveryWire(t *testing.T) {
	sidecar := &fakeSidecar{plan: visionPlan(), canonical: recordedDocling(t)}
	store := visionStore()
	store.visionGeneration = wireGeneration
	if _, err := testRunner(sidecar, store, &fakePurger{}).Run(context.Background(), wireDecoyInput(), nil); err != nil {
		t.Fatal(err)
	}
	if len(sidecar.planCalls) != 1 || sidecar.planCalls[0].VisionGeneration != wireGeneration {
		t.Fatalf("plan requests %d, generation %v; want one at %d", len(sidecar.planCalls), sidecar.planCalls, wireGeneration)
	}
	if len(sidecar.canonRequests) != 2 || len(sidecar.requests) != 2 {
		t.Fatalf("parse requests %d, index requests %d; want 2 each", len(sidecar.canonRequests), len(sidecar.requests))
	}
	for i, request := range sidecar.canonRequests {
		var r struct {
			Task json.RawMessage `json:"task"`
		}
		if err := json.Unmarshal(request, &r); err != nil {
			t.Fatal(err)
		}
		if n, ok := taskGeneration(t, r.Task); !ok || n != int64(wireGeneration) {
			t.Fatalf("parse request %d task generation %d (present %v); want %d", i, n, ok, wireGeneration)
		}
	}
	for i, request := range sidecar.requests {
		if n, ok := taskGeneration(t, request.Task); !ok || n != int64(wireGeneration) {
			t.Fatalf("index request %d task generation %d (present %v); want %d", i, n, ok, wireGeneration)
		}
	}
}

// TestAdmissionEstimatesTheTaskItSends pins Q1's admission cell: the
// pre-purge estimate measures the task dict at N (the size of the dict the
// child gets), through the parent bytes a refusal reports.
func TestAdmissionEstimatesTheTaskItSends(t *testing.T) {
	in := wireDecoyInput()
	store := pipeStore()
	source, _ := store.SourceBytes(context.Background(), in.Doc)
	holder := newSourceHolder(in.Doc, store, source)
	plan := twoRanges()
	scope := visioncanonical.Scope{TenantID: in.Tenant.ID, KBID: in.KB.ID, DocID: in.Doc.ID, Generation: "log-1"}
	src, err := holder.src(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	largest := func(generation int32) int64 {
		var n int64
		for i, rng := range plan.Ranges {
			task, err := json.Marshal(forkTask(in, scope, src, ledgerID(in.Task.ID, scope.Generation, i, rng), rng, map[string]any{},
				map[string]any{}, holder.size, generation))
			if err != nil {
				t.Fatal(err)
			}
			n = max(n, int64(len(task)))
		}
		return n
	}
	if largest(wireGeneration) == largest(0) {
		t.Fatal("the task's size does not show its generation; the pin cannot tell")
	}
	a := permissiveAdmission()
	a.record.killed("canonical", holder.bytes, true, costRefusal{peak: 3 * gib})
	runner := testRunner(&fakeSidecar{plan: plan}, store, &fakePurger{})
	err = runner.checkAdmission(context.Background(), a, in, scope, holder, plan, map[string]any{}, map[string]any{}, wireGeneration)
	var refusal *ChildTooLarge
	if !errors.As(err, &refusal) || refusal.Parent != canonicalParentBytes(holder.bytes+largest(wireGeneration)) {
		t.Fatalf("err %v; want a refusal at parent %d", err, canonicalParentBytes(holder.bytes+largest(wireGeneration)))
	}
}

// TestRunAdmitsAtTheSnapshotsGeneration pins the value run passes to
// checkAdmission (sol r1 F3): a run whose snapshot is at N, with the KB struct
// at a decoy of another digit count, is refused at the parent bytes of the
// largest task at N. Passing 0 or the KB struct's value moves the estimate.
func TestRunAdmitsAtTheSnapshotsGeneration(t *testing.T) {
	const decoy int32 = 123 // three digits: neither 17 nor 0 has its JSON size
	a := permissiveAdmission()
	sidecar, runner := admittingRunner(t, a, 2, newMemLocks())
	store := pipeStore()
	store.visionGeneration = wireGeneration
	runner.Store, runner.Purger = store, &fakePurger{}
	in := testInput()
	kb := *in.KB
	kb.VisionGeneration = decoy
	in.KB = &kb
	source, _ := store.SourceBytes(context.Background(), in.Doc)
	holder := newSourceHolder(in.Doc, nil, source)
	src, err := holder.src(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	scope := visioncanonical.Scope{TenantID: in.Tenant.ID, KBID: in.KB.ID, DocID: in.Doc.ID, Generation: *in.Task.PipelineLogID}
	parent := func(generation int32) int64 {
		var largest int64
		for i, rng := range sidecar.plan.Ranges {
			task, err := json.Marshal(forkTask(in, scope, src, ledgerID(in.Task.ID, scope.Generation, i, rng), rng, map[string]any{},
				map[string]any{}, holder.size, generation))
			if err != nil {
				t.Fatal(err)
			}
			largest = max(largest, int64(len(task)))
		}
		return canonicalParentBytes(holder.bytes + largest)
	}
	if parent(wireGeneration) == parent(0) || parent(wireGeneration) == parent(decoy) {
		t.Fatal("the estimate does not show the generation; the pin cannot tell")
	}
	a.record.killed("canonical", holder.bytes, true, costRefusal{peak: 3 * gib})
	_, err = runner.Run(context.Background(), in, nil)
	var refusal *ChildTooLarge
	if !errors.As(err, &refusal) || refusal.Parent != parent(wireGeneration) {
		t.Fatalf("err %v; want a refusal at parent %d (0 gives %d, the KB struct's %d gives %d)", err, parent(wireGeneration),
			parent(0), decoy, parent(decoy))
	}
}

// TestPrepareEnrichSendsTheVerdictsGeneration pins Q1's enrich cell (O2): the
// enrich request's task carries the verdict's N, not the live snapshot's or
// the KB struct's M.
func TestPrepareEnrichSendsTheVerdictsGeneration(t *testing.T) {
	store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1, SettingsGeneration: 4,
		ParserConfig: entity.JSONMap{"vision_retrieval_id": "jina-v4@default@HuggingFace"}}, docConfig: &entity.ForkDocumentConfig{},
		visionGeneration: wireDecoy}
	r, _ := enrichRunner(t, &enrichSidecar{call: doneCall("7")}, store)
	in := enrichInput(EnrichmentVerdict{Generation: "log-1", ExpectedVersion: "7", VisionForDoc: true, VisionGeneration: wireGeneration})
	in.KB = wireDecoyInput().KB
	plan, err := r.PrepareEnrich(context.Background(), in)
	if err != nil {
		t.Fatal(err)
	}
	if n, ok := taskGeneration(t, plan.request.Task); !ok || n != int64(wireGeneration) {
		t.Fatalf("enrich task generation %d (present %v); want %d", n, ok, wireGeneration)
	}
}

// TestEnrichmentBackfillPlansAtTheSnapshot pins Q7: a backfill whose snapshot
// is at N (the knowledgebase row, and so the KB struct, at M) sends N in its
// plan request, the value its verdict carries.
func TestEnrichmentBackfillPlansAtTheSnapshot(t *testing.T) {
	db, backfill, planner, _ := backfillFixture(t, common.COMPLETED, markerOn)
	setKBGeneration(t, db, wireDecoy)
	backfill.Store = snapshotStore{SQLStore: backfill.Store.(SQLStore), generation: wireGeneration}
	outcome, id, err := backfill.Queue(context.Background(), "doc-1", "rev-1")
	if err != nil || outcome != BackfillQueued {
		t.Fatalf("queue %q %q %v", outcome, id, err)
	}
	if len(planner.calls) != 1 || planner.calls[0].VisionGeneration != wireGeneration {
		t.Fatalf("plan requests %+v; want one at %d", planner.calls, wireGeneration)
	}
	if _, v := enrichmentRow(t, db, id); v.VisionGeneration != planner.calls[0].VisionGeneration {
		t.Fatalf("verdict generation %d, plan request %d; want equal", v.VisionGeneration, planner.calls[0].VisionGeneration)
	}
}

// TestVisualGraphRequestScopeCarriesTheInputsGeneration pins Q9's Go half:
// the build's scope carries the input's N.
func TestVisualGraphRequestScopeCarriesTheInputsGeneration(t *testing.T) {
	in := VisualGraphInput{TenantID: "t1", KBID: "kb1", BuildID: "build1", Language: "English", KBParserConfig: map[string]any{},
		VisionGeneration: wireGeneration}
	if got := visualGraphRequest(in, "ragflow_t1").Scope; got.VisionGeneration != wireGeneration {
		t.Fatalf("scope %+v; want generation %d", got, wireGeneration)
	}
}

// TestVisionGenerationWireGolden pins Q15's Go half: the four wire shapes at
// N, each built by the code that sends it (the plan request, the
// visual-graph scope, a task dict, a query frame's dataset row), are byte for
// byte the golden the sidecar feeds through its readers
// (FORKRUN_UPDATE_GOLDEN=1 rewrites it).
func TestVisionGenerationWireGolden(t *testing.T) {
	in := wireDecoyInput()
	language := "English" // the readers refuse an empty language
	in.KB.Language = &language
	scope := visioncanonical.Scope{TenantID: in.Tenant.ID, KBID: in.KB.ID, DocID: in.Doc.ID, Generation: "log-1"}
	src := visioncanonical.Source{Name: "doc.pdf", SHA256: "x", BytesB64: "QUJD"}
	// The plan request's source is the document's own bytes (testInput's Doc.Size is len("%PDF-fixture")), so
	// the sidecar feeds the recorded request to read_plan_request whole (sol r1 F2).
	body := []byte("%PDF-fixture")
	sum := sha256.Sum256(body)
	planSrc := visioncanonical.Source{Name: docName(in.Doc), SHA256: hex.EncodeToString(sum[:]), BytesB64: base64.StdEncoding.EncodeToString(body)}
	plan, err := json.Marshal(planRequest(in, scope, planSrc, map[string]any{}, map[string]any{}, wireGeneration))
	if err != nil {
		t.Fatal(err)
	}
	vg, err := json.Marshal(visualGraphRequest(VisualGraphInput{TenantID: in.Tenant.ID, KBID: in.KB.ID, BuildID: "build1",
		Language: "English", KBParserConfig: map[string]any{}, VisionGeneration: wireGeneration}, TenantCollection(in.Tenant.ID)).Scope)
	if err != nil {
		t.Fatal(err)
	}
	task, err := json.Marshal(forkTask(in, scope, src, "0123456789abcdef0123456789abcdef", twoRanges().Ranges[0], map[string]any{},
		map[string]any{}, 3, wireGeneration))
	if err != nil {
		t.Fatal(err)
	}
	kbs, _, err := route.FrameKBs([]route.Knowledgebase{{ID: in.KB.ID, TenantID: in.Tenant.ID, Status: "1", EmbdID: "embd",
		Permission: "me", Name: "kb", Language: "English", VisionGeneration: wireGeneration}},
		map[string]*pyvalue.Dict{in.KB.ID: pyvalue.NewDict()})
	if err != nil {
		t.Fatal(err)
	}
	row, err := json.Marshal(kbs[0])
	if err != nil {
		t.Fatal(err)
	}
	got, err := json.MarshalIndent(map[string]json.RawMessage{"plan_request": plan, "vg_scope": vg, "task": task, "frame_kb": row}, "", " ")
	if err != nil {
		t.Fatal(err)
	}
	got = append(got, '\n')
	if os.Getenv("FORKRUN_UPDATE_GOLDEN") == "1" {
		must(t, os.WriteFile(goldenVisionGenerationWire, got, 0o644))
	}
	want, err := os.ReadFile(goldenVisionGenerationWire)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(got, want) {
		t.Fatalf("the wire shapes differ from %s (the sidecar's readers are pinned against that file)", goldenVisionGenerationWire)
	}
}
