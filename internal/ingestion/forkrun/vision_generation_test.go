package forkrun

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"reflect"
	"strings"
	"testing"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/visioncanonical"
)

// P-RC267 U3 pins: the run snapshot and the stamps. A run reads its vision
// generation N with the settings generation in one statement; every name and
// stamp of the run is N. The KB struct carries a live value M from another
// statement (the decoy): no site may take it.
const (
	snapshotGeneration int32 = 4 // N
	decoyGeneration    int32 = 7 // M
)

// generationNamesOf are the dataset's vision collection names at N, M and 0.
func generationNamesOf(t *testing.T, tenant, kb string) (gN, gM, g0 string) {
	t.Helper()
	names := make([]string, 0, 3)
	for _, generation := range []int32{snapshotGeneration, decoyGeneration, 0} {
		name, err := qdrant.VisionName(tenant, kb, int64(generation))
		if err != nil {
			t.Fatal(err)
		}
		names = append(names, name)
	}
	return names[0], names[1], names[2]
}

// decoyInput is testInput with the KB struct at M.
func decoyInput() Input {
	in := testInput()
	kb := *in.KB
	kb.VisionGeneration = decoyGeneration
	in.KB = &kb
	return in
}

// gatewaySidecar builds gateways only (newGateway); nothing is called.
func gatewaySidecar() *ProcessSidecar {
	return &ProcessSidecar{QdrantURL: "http://127.0.0.1:1", HTTPClient: http.DefaultClient, State: noState{}, Tasks: noTasks{},
		RemoveObj: func(context.Context, string, string) error { return nil }}
}

// TestRunCarriesTheSnapshotsVisionGeneration pins P3, P12 and P17: a run whose
// snapshot is at N (KB struct at M) writes N on every ledger row, names the gN
// vision collection on every range's attempt and returns N; the gateway built
// from the attempt admits gN and refuses gM and g0.
func TestRunCarriesTheSnapshotsVisionGeneration(t *testing.T) {
	sidecar := &fakeSidecar{plan: visionPlan(), canonical: recordedDocling(t)}
	store := visionStore()
	store.visionGeneration = snapshotGeneration
	out, err := testRunner(sidecar, store, &fakePurger{}).Run(context.Background(), decoyInput(), nil)
	if err != nil {
		t.Fatal(err)
	}
	if out.VisionGeneration == nil || *out.VisionGeneration != snapshotGeneration {
		t.Fatalf("output vision generation %v; want %d", out.VisionGeneration, snapshotGeneration)
	}
	if len(store.ledger) != 2 {
		t.Fatalf("ledger %+v", store.ledger)
	}
	for _, row := range store.ledger {
		if row.VisionGeneration != snapshotGeneration {
			t.Fatalf("ledger row %s stamp %d; want %d", row.ID, row.VisionGeneration, snapshotGeneration)
		}
	}
	gN, gM, g0 := generationNamesOf(t, "trial-tenant", "trial-kb")
	if len(sidecar.indexed) != 2 {
		t.Fatalf("index attempts %d", len(sidecar.indexed))
	}
	for i, attempt := range sidecar.indexed {
		if attempt.VisionGeneration != snapshotGeneration || attempt.Vision == nil || attempt.Vision.Collection != gN {
			t.Fatalf("range %d attempt generation %d, vision %+v; want %d and %s", i, attempt.VisionGeneration, attempt.Vision,
				snapshotGeneration, gN)
		}
	}
	attempt := sidecar.indexed[0]
	if _, err := gatewaySidecar().newGateway(attempt, func() bool { return false }); err != nil {
		t.Fatalf("the gateway refused the run's attempt: %v", err)
	}
	for _, name := range []string{gM, g0} {
		other := attempt
		vision := *attempt.Vision
		vision.Collection = name
		other.Vision = &vision
		if _, err := gatewaySidecar().newGateway(other, func() bool { return false }); err == nil {
			t.Fatalf("the gateway of a run at %d admitted %s", snapshotGeneration, name)
		}
	}
}

// TestRunSnapshotReadErrorStopsTheRun pins P11: a failed snapshot read fails
// the run before the plan call and the ledger.
func TestRunSnapshotReadErrorStopsTheRun(t *testing.T) {
	sidecar := &fakeSidecar{plan: visionPlan(), canonical: recordedDocling(t)}
	store := visionStore()
	store.snapshotErr = errors.New("snapshot read failed")
	if _, err := testRunner(sidecar, store, &fakePurger{}).Run(context.Background(), decoyInput(), nil); err == nil ||
		!strings.Contains(err.Error(), "snapshot read failed") {
		t.Fatalf("err %v; want the snapshot read's error", err)
	}
	if sidecar.planned != 0 || len(store.ledger) != 0 {
		t.Fatalf("plans %d, ledger %d; want neither", sidecar.planned, len(store.ledger))
	}
}

// TestPrepareEnrichNamesTheVerdictsVisionGeneration pins P13's setup half: a
// verdict at N, with the live snapshot and the KB struct at M, names the gN
// vision collection and carries N; PrepareEnrich reads no snapshot.
func TestPrepareEnrichNamesTheVerdictsVisionGeneration(t *testing.T) {
	store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1, SettingsGeneration: 4,
		ParserConfig: entity.JSONMap{"vision_retrieval_id": "jina-v4@default@HuggingFace"}}, docConfig: &entity.ForkDocumentConfig{},
		visionGeneration: decoyGeneration}
	r, _ := enrichRunner(t, &enrichSidecar{call: doneCall("7")}, store)
	in := enrichInput(EnrichmentVerdict{Generation: "log-1", ExpectedVersion: "7", VisionForDoc: true, VisionGeneration: snapshotGeneration})
	in.KB = decoyInput().KB
	plan, err := r.PrepareEnrich(context.Background(), in)
	if err != nil {
		t.Fatal(err)
	}
	gN, _, _ := generationNamesOf(t, "trial-tenant", "trial-kb")
	if plan.attempt.VisionCollection != gN || plan.attempt.VisionGeneration != snapshotGeneration {
		t.Fatalf("attempt vision %s at %d; want %s at %d", plan.attempt.VisionCollection, plan.attempt.VisionGeneration, gN, snapshotGeneration)
	}
	if store.snapshotReads != 0 {
		t.Fatalf("PrepareEnrich read %d snapshots; want none", store.snapshotReads)
	}
}

// TestProcessSidecarEnrichAdmitsTheAttemptsGeneration pins P13's call half:
// an existing vision collection of the attempt's generation N is admitted
// (the gateway expects gN), its points are read.
func TestProcessSidecarEnrichAdmitsTheAttemptsGeneration(t *testing.T) {
	gN, _, _ := generationNamesOf(t, "t1", "kb1")
	q := &enrichQdrant{visionExists: true, pages: map[string][][]map[string]any{
		"ragflow_t1": {{textPoint("aaaaaaaaaaaaaaa1", nil)}},
		gN:           {{textPoint("bbbbbbbbbbbbbbb1", nil)}}}}
	var written []string
	request, attempt := enrichRequestAttempt(&written)
	attempt.VisionCollection, attempt.VisionGeneration = gN, snapshotGeneration
	attempt.Recorded = func(context.Context) (map[string]string, error) {
		return map[string]string{"vision_quantization": "", "vision_sparse_mode": "off", "vision_sparse_model_id": "",
			"vision_retrieval_id": "jina@default@HuggingFace"}, nil
	}
	call, err := enrichProcess(t, "stamp", q).Enrich(context.Background(), request, attempt)
	if err != nil || call.Err != nil || call.Stamp != "7" {
		t.Fatalf("call %+v, %v", call, err)
	}
	if !strings.Contains(strings.Join(q.paths, ","), "POST /collections/"+gN+"/points/scroll") {
		t.Fatalf("paths %v; want the gN vision points read", q.paths)
	}
}

// TestProcessSidecarEnrichWithoutAVisionCollectionReadsItsGeneration pins
// P13's handoff when the vision collection does not exist yet: the gateway
// built from an attempt at N admits the gN existence probe and refuses gM
// and g0.
func TestProcessSidecarEnrichWithoutAVisionCollectionReadsItsGeneration(t *testing.T) {
	gN, gM, g0 := generationNamesOf(t, "t1", "kb1")
	q := &enrichQdrant{pages: map[string][][]map[string]any{"ragflow_t1": {{textPoint("aaaaaaaaaaaaaaa1", nil)}}}}
	var written []string
	request, attempt := enrichRequestAttempt(&written)
	attempt.VisionCollection, attempt.VisionGeneration = gN, snapshotGeneration
	mode := fmt.Sprintf("probe:%s=%d;%s=%d;%s=%d", gN, http.StatusOK, gM, http.StatusForbidden, g0, http.StatusForbidden)
	call, err := enrichProcess(t, mode, q).Enrich(context.Background(), request, attempt)
	if err != nil || call.Err != nil || call.Stamp != "7" {
		t.Fatalf("call %+v, %v; want gN admitted and gM, g0 refused", call, err)
	}
}

// TestProcessSidecarEnrichRefusesAnotherGenerationsCollection pins P13's
// refusal on an enrichment attempt: at N, an existing gM or g0 vision
// collection is refused by the gateway before the call.
func TestProcessSidecarEnrichRefusesAnotherGenerationsCollection(t *testing.T) {
	_, gM, g0 := generationNamesOf(t, "t1", "kb1")
	for _, name := range []string{gM, g0} {
		q := &enrichQdrant{visionExists: true, pages: map[string][][]map[string]any{
			"ragflow_t1": {{textPoint("aaaaaaaaaaaaaaa1", nil)}},
			name:         {{textPoint("bbbbbbbbbbbbbbb1", nil)}}}}
		var written []string
		request, attempt := enrichRequestAttempt(&written)
		attempt.VisionCollection, attempt.VisionGeneration = name, snapshotGeneration
		attempt.Recorded = func(context.Context) (map[string]string, error) {
			return map[string]string{"vision_quantization": "", "vision_sparse_mode": "off", "vision_sparse_model_id": "",
				"vision_retrieval_id": "jina@default@HuggingFace"}, nil
		}
		call, err := enrichProcess(t, "stamp", q).Enrich(context.Background(), request, attempt)
		var setup *SetupError
		if !errors.As(err, &setup) || setup.Code != CodeGateway ||
			!strings.Contains(err.Error(), "not the dataset's vision collection of this attempt") || len(written) != 0 {
			t.Fatalf("%s: call %+v, %v, written %v; want the gateway's refusal", name, call, err, written)
		}
	}
}

// TestRunWithoutVisionStampsTheSnapshotsVisionGeneration pins P3's vision-off
// cell: a run whose plan has no vision, at N, still writes N on every ledger
// row.
func TestRunWithoutVisionStampsTheSnapshotsVisionGeneration(t *testing.T) {
	sidecar := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
	store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1}, visionGeneration: snapshotGeneration}
	if _, err := testRunner(sidecar, store, &fakePurger{}).Run(context.Background(), decoyInput(), nil); err != nil {
		t.Fatal(err)
	}
	if len(store.ledger) != 2 {
		t.Fatalf("ledger %+v", store.ledger)
	}
	for _, row := range store.ledger {
		if row.VisionGeneration != snapshotGeneration {
			t.Fatalf("ledger row %s stamp %d; want %d", row.ID, row.VisionGeneration, snapshotGeneration)
		}
	}
}

// TestVisualGraphInputCarriesTheSnapshotsVisionGeneration pins P14's input
// half: the input's vision generation is the snapshot's N, not the KB
// struct's M.
func TestVisualGraphInputCarriesTheSnapshotsVisionGeneration(t *testing.T) {
	store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1,
		ParserConfig: entity.JSONMap{"visual_graph_enabled": true}}, visionGeneration: snapshotGeneration}
	r := &Runner{Store: store, Models: &fakeModels{}}
	in, err := r.VisualGraphInput(t.Context(), decoyInput().KB)
	if err != nil {
		t.Fatal(err)
	}
	if in.VisionGeneration != snapshotGeneration {
		t.Fatalf("input vision generation %d; want %d", in.VisionGeneration, snapshotGeneration)
	}
}

// TestVisualGraphInputSnapshotReadErrorIsReturned pins R3's input half
// (design §3): a failed snapshot read is VisualGraphInput's error, so the
// sweep arms nothing (the arm half is the service package's
// TestVGSweepPrepareErrorArmsNoBuild).
func TestVisualGraphInputSnapshotReadErrorIsReturned(t *testing.T) {
	readErr := errors.New("snapshot read failed")
	store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1,
		ParserConfig: entity.JSONMap{"visual_graph_enabled": true}}, snapshotErr: readErr}
	r := &Runner{Store: store, Models: &fakeModels{}}
	if _, err := r.VisualGraphInput(t.Context(), decoyInput().KB); !errors.Is(err, readErr) {
		t.Fatalf("err %v; want the snapshot read's error", err)
	}
}

// TestVisualGraphReadsItsInputsGeneration pins P14's build half: a build at N
// reads gN and the legacy collection and is refused gM and g0.
func TestVisualGraphReadsItsInputsGeneration(t *testing.T) {
	e := newVGEnv(t)
	e.in.VisionGeneration = snapshotGeneration
	gN, gM, g0 := generationNamesOf(t, "t1", "kb1")
	// The build's outcome is not this pin's: only the reads' statuses are.
	_, _ = e.run(context.Background(), existsStep(gN), existsStep(qdrant.LegacyVisionName("t1")), existsStep(gM), existsStep(g0),
		resultStep("ok", "", false))
	want := []int{http.StatusOK, http.StatusOK, http.StatusForbidden, http.StatusForbidden}
	if got := e.statuses(); len(got) != len(want)+1 || !reflect.DeepEqual(got[:len(want)], want) {
		t.Fatalf("statuses %v; want %v then the result step", got, want)
	}
}

// TestAbstainExportReadsTheAttemptsGeneration pins P15's call half: the
// export's dry run reads the dataset's vision collection of the attempt's
// generation N, and not gM or g0.
func TestAbstainExportReadsTheAttemptsGeneration(t *testing.T) {
	gN, gM, g0 := generationNamesOf(t, "t1", "kb1")
	q := &enrichQdrant{pages: map[string][][]map[string]any{"ragflow_t1": {{textPoint("aaaaaaaaaaaaaaa1", nil)}}}}
	request := visioncanonical.AbstainExportRequest{RequestID: "abstain-export-kb1-doc1-1", Scope: visioncanonical.AbstainExportScope{
		TenantID: "t1", KBID: "kb1", DocID: "doc1"}, ParserConfig: []byte(`{}`), KBParserConfig: []byte(`{}`),
		Name: "x.pdf", ParseGeneration: "log-1"}
	p := abstainProcess(t, "export_vision", q)
	p.Command.Env = append(p.Command.Env, abstainNamesEnv+"="+strings.Join([]string{gN, gM, g0}, ","))
	call, err := p.AbstainExport(context.Background(), request, AbstainExportAttempt{TenantID: "t1", Collection: "ragflow_t1", KBID: "kb1",
		DocID: "doc1", TaskID: request.RequestID, Generation: "log-1", VisionGeneration: snapshotGeneration})
	if err != nil || call.Err != nil || call.Result == nil {
		t.Fatalf("call %+v, %v; want gN read and gM, g0 refused", call, err)
	}
}

// TestDecodeEnrichmentVerdictWithoutTheVisionGeneration pins P16 (C3): a
// verdict written before the key existed decodes to generation 0.
func TestDecodeEnrichmentVerdictWithoutTheVisionGeneration(t *testing.T) {
	blob := `{"generation":"gen-1","settings_generation":5,"expected_version":"7","vlm_model":"","vision_for_doc":true,"published":true}`
	v, err := DecodeEnrichmentVerdict(&entity.Task{ID: "row", TaskType: EnrichmentTaskType, ChunkIDs: &blob})
	if err != nil || v.VisionGeneration != 0 || v.SettingsGeneration != 5 {
		t.Fatalf("verdict %+v, %v; want generation 0", v, err)
	}
}

// snapshotStore is SQLStore whose snapshot answers vision generation
// generation (the database's knowledgebase row holds another), or fails
// with err.
type snapshotStore struct {
	SQLStore
	generation int32
	err        error
	absent     bool // the read finds no row
}

func (s snapshotStore) ProfileSnapshot(ctx context.Context, kbID string) (*entity.ForkDatasetProfile, int32, error) {
	if s.err != nil {
		return nil, 0, s.err
	}
	if s.absent {
		return nil, 0, nil
	}
	profile, err := s.Profile(ctx, kbID)
	return profile, s.generation, err
}

// setKBGeneration writes kb1's knowledgebase.vision_generation.
func setKBGeneration(t *testing.T, db *gorm.DB, generation int32) {
	t.Helper()
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb1").Update("vision_generation", generation).Error; err != nil {
		t.Fatal(err)
	}
}

// setStamp writes a task row's vision_generation column.
func setStamp(t *testing.T, db *gorm.DB, id string, generation int32) {
	t.Helper()
	if err := db.Model(&entity.Task{}).Where("id = ?", id).Update("vision_generation", generation).Error; err != nil {
		t.Fatal(err)
	}
}

// stampOf is a task row's vision_generation column.
func stampOf(t *testing.T, db *gorm.DB, id string) int32 {
	t.Helper()
	var stamps []int32
	if err := db.Model(&entity.Task{}).Where("id = ?", id).Pluck("vision_generation", &stamps).Error; err != nil || len(stamps) != 1 {
		t.Fatalf("stamp of %s: %v, %v", id, stamps, err)
	}
	return stamps[0]
}

// TestEnrichmentBackfillStampsTheSnapshot pins P5: a backfill whose snapshot
// is at N (the knowledgebase row, and so the KB struct, at M) writes N into
// the verdict and the column.
func TestEnrichmentBackfillStampsTheSnapshot(t *testing.T) {
	db, backfill, _, _ := backfillFixture(t, common.COMPLETED, markerOn)
	setKBGeneration(t, db, decoyGeneration)
	backfill.Store = snapshotStore{SQLStore: backfill.Store.(SQLStore), generation: snapshotGeneration}
	outcome, id, err := backfill.Queue(context.Background(), "doc-1", "rev-1")
	if err != nil || outcome != BackfillQueued || id == "" {
		t.Fatalf("queue %q %q %v", outcome, id, err)
	}
	if _, v := enrichmentRow(t, db, id); v.VisionGeneration != snapshotGeneration {
		t.Fatalf("verdict generation %d; want %d", v.VisionGeneration, snapshotGeneration)
	}
	if got := stampOf(t, db, id); got != snapshotGeneration {
		t.Fatalf("stamp %d; want %d", got, snapshotGeneration)
	}
}

// TestEnrichmentRearmStampsTheNewVerdict pins P6: a done row at M re-armed by
// a verdict at N ends with N in the column and the verdict.
func TestEnrichmentRearmStampsTheNewVerdict(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	rows := EnrichmentRows{DB: db}
	v := EnrichmentVerdict{Generation: "gen-1", ExpectedVersion: "7", VisionGeneration: decoyGeneration}
	id, err := rows.Create(context.Background(), "doc-1", "task-1", v)
	if err != nil || stampOf(t, db, id) != decoyGeneration {
		t.Fatalf("create %q, %v; want the row at %d", id, err, decoyGeneration)
	}
	if err := db.Model(&entity.Task{}).Where("id = ?", id).Update("progress", 1).Error; err != nil {
		t.Fatal(err)
	}
	v.VisionGeneration, v.MarkerRevision = snapshotGeneration, "rev-1"
	if got, err := rows.Create(context.Background(), "doc-1", "task-1", v, RearmSupersededOrDone); err != nil || got != id {
		t.Fatalf("re-arm %q, %v; want %q", got, err, id)
	}
	if _, sv := enrichmentRow(t, db, id); sv.VisionGeneration != snapshotGeneration || stampOf(t, db, id) != snapshotGeneration {
		t.Fatalf("re-armed verdict %d, stamp %d; want %d", sv.VisionGeneration, stampOf(t, db, id), snapshotGeneration)
	}
}

// TestEnrichmentFinishRequeueStampsTheLiveGenerations pins P7: a requeue
// writes the live settings and vision generations (one read) into the
// verdict and the vision generation into the column; a finish that does not
// requeue leaves the column (seeded apart from its verdict's generation, so a
// write of either shows).
func TestEnrichmentFinishRequeueStampsTheLiveGenerations(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	addDoc(t, db, "doc-2")
	setKBGeneration(t, db, snapshotGeneration)
	rows := EnrichmentRows{DB: db}
	queuedRow(t, db, "doc-1", "row-doc-1", EnrichmentVerdict{SettingsGeneration: 3, VisionGeneration: decoyGeneration})
	setStamp(t, db, "row-doc-1", decoyGeneration)
	queuedRow(t, db, "doc-2", "row-doc-2", EnrichmentVerdict{SettingsGeneration: 3})
	setStamp(t, db, "row-doc-2", decoyGeneration)
	row, v := claim(t, rows, "row-doc-1", EnrichmentClaimed)
	if applied, err := rows.Finish(context.Background(), row, v, EnrichmentTerminal{Requeue: true, Message: "re-queued"}); err != nil || !applied {
		t.Fatalf("finish %v %v", applied, err)
	}
	if _, sv := enrichmentRow(t, db, "row-doc-1"); sv.SettingsGeneration != 5 || sv.VisionGeneration != snapshotGeneration {
		t.Fatalf("requeued verdict settings %d vision %d; want 5 and %d", sv.SettingsGeneration, sv.VisionGeneration, snapshotGeneration)
	}
	if got := stampOf(t, db, "row-doc-1"); got != snapshotGeneration {
		t.Fatalf("requeued stamp %d; want %d", got, snapshotGeneration)
	}
	row, v = claim(t, rows, "row-doc-2", EnrichmentClaimed)
	if applied, err := rows.Finish(context.Background(), row, v, EnrichmentTerminal{Progress: 1, Message: "done"}); err != nil || !applied {
		t.Fatalf("finish %v %v", applied, err)
	}
	if got := stampOf(t, db, "row-doc-2"); got != decoyGeneration {
		t.Fatalf("done row stamp %d; want %d (left)", got, decoyGeneration)
	}
}

// TestEnrichmentFinishRequeueWithoutAKnowledgebaseRow pins the absent-row
// cell of R4 (design §5): a profile without a knowledgebase row is the
// no-profile error, before any write: the claimed row's progress, message,
// verdict and stamp are unchanged, and no hold record of the row's keys (one
// of them new) is created.
func TestEnrichmentFinishRequeueWithoutAKnowledgebaseRow(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	if err := db.Where("id = ?", "kb1").Delete(&entity.Knowledgebase{}).Error; err != nil {
		t.Fatal(err)
	}
	rows := EnrichmentRows{DB: db}
	queuedRow(t, db, "doc-1", "row", EnrichmentVerdict{SettingsGeneration: 3, Resources: append(BaseEnrichmentKeys().Declared(), "lane-r4")})
	setStamp(t, db, "row", decoyGeneration)
	row, v := claim(t, rows, "row", EnrichmentClaimed)
	before, _ := enrichmentRow(t, db, "row")
	holds := func() []entity.ForkResourceHold {
		var all []entity.ForkResourceHold
		if err := db.Order("resource").Find(&all).Error; err != nil {
			t.Fatal(err)
		}
		return all
	}
	held := holds()
	for _, h := range held {
		if h.Resource == "lane-r4" {
			t.Fatalf("hold lane-r4 exists before the finish")
		}
	}
	applied, err := rows.Finish(context.Background(), row, v, EnrichmentTerminal{Requeue: true, Message: "re-queued"})
	if applied || err == nil || err.Error() != "dataset kb1 has no fork profile" {
		t.Errorf("finish %v, %v; want the no-profile error", applied, err)
	}
	after, _ := enrichmentRow(t, db, "row")
	if after.Progress != 0.01 || after.Progress != before.Progress || stringValue(after.ChunkIDs) != stringValue(before.ChunkIDs) ||
		stringValue(after.ProgressMsg) != stringValue(before.ProgressMsg) || stampOf(t, db, "row") != decoyGeneration {
		t.Errorf("row %+v; want the claimed row unchanged from %+v", after, before)
	}
	if got := holds(); !reflect.DeepEqual(got, held) {
		t.Errorf("holds %+v; want them unchanged from %+v", got, held)
	}
}

// TestEnrichmentFinishWithoutRequeueLeavesTheStamp pins F4's finish half: a
// waiting and a failed finish (no requeue) leave the vision_generation column
// (seeded apart from the verdict's generation and the live one, so a write
// of either shows).
func TestEnrichmentFinishWithoutRequeueLeavesTheStamp(t *testing.T) {
	for name, terminal := range map[string]EnrichmentTerminal{
		"waiting": waitingOnStore(1),
		"failed":  {Progress: -1, Cause: EnrichmentFailed, Code: "x", Message: "failed"},
	} {
		t.Run(name, func(t *testing.T) {
			db := sweepDB(t, common.COMPLETED)
			setKBGeneration(t, db, snapshotGeneration)
			rows := EnrichmentRows{DB: db}
			queuedRow(t, db, "doc-1", "row", EnrichmentVerdict{SettingsGeneration: 3})
			setStamp(t, db, "row", decoyGeneration)
			row, v := claim(t, rows, "row", EnrichmentClaimed)
			if applied, err := rows.Finish(context.Background(), row, v, terminal); err != nil || !applied {
				t.Fatalf("finish %v %v", applied, err)
			}
			if stored, _ := enrichmentRow(t, db, "row"); stored.Progress != -1 {
				t.Fatalf("row progress %v; want the %s terminal", stored.Progress, name)
			}
			if got := stampOf(t, db, "row"); got != decoyGeneration {
				t.Fatalf("%s row stamp %d; want %d (left)", name, got, decoyGeneration)
			}
		})
	}
}

// TestEnrichmentReleaseStampsTheLiveGenerations pins P8: a released waiting
// row carries the live settings and vision generations in its verdict and
// the vision generation in its column.
func TestEnrichmentReleaseStampsTheLiveGenerations(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	setKBGeneration(t, db, snapshotGeneration)
	waitingRow(t, db, "doc-1", "row", "store", 1, 0, 0)
	setStamp(t, db, "row", decoyGeneration)
	if got, _ := sweepOne(t, db, "row", EnrichmentSweep{}); got != EnrichmentRequeued {
		t.Fatalf("outcome %q", got)
	}
	if _, v := enrichmentRow(t, db, "row"); v.SettingsGeneration != 5 || v.VisionGeneration != snapshotGeneration {
		t.Fatalf("released verdict settings %d vision %d; want 5 and %d", v.SettingsGeneration, v.VisionGeneration, snapshotGeneration)
	}
	if got := stampOf(t, db, "row"); got != snapshotGeneration {
		t.Fatalf("released stamp %d; want %d", got, snapshotGeneration)
	}
}

// TestEnrichmentBackfillSnapshotReadErrorWritesNothing pins R2 (design §3): a
// failed snapshot read is the backfill's store error; it plans nothing and
// creates and publishes no row.
func TestEnrichmentBackfillSnapshotReadErrorWritesNothing(t *testing.T) {
	db, backfill, planner, publisher := backfillFixture(t, common.COMPLETED, markerOn)
	readErr := errors.New("snapshot read failed")
	backfill.Store = snapshotStore{SQLStore: backfill.Store.(SQLStore), generation: snapshotGeneration, err: readErr}
	outcome, id, err := backfill.Queue(context.Background(), "doc-1", "rev-1")
	var resource *ResourceError
	if !errors.As(err, &resource) || resource.Resource != forkindex.ResourceStore || !errors.Is(err, readErr) || outcome != "" || id != "" {
		t.Errorf("queue %q %q %v; want the store error of the snapshot read", outcome, id, err)
	}
	var rows int64
	if err := db.Model(&entity.Task{}).Where("task_type = ?", EnrichmentTaskType).Count(&rows).Error; err != nil {
		t.Fatal(err)
	}
	if rows != 0 || len(publisher.messages) != 0 || len(planner.calls) != 0 {
		t.Fatalf("rows %d, messages %d, plans %d; want none", rows, len(publisher.messages), len(planner.calls))
	}
}

// TestEnrichmentBackfillSnapshotWithoutARowWritesNothing pins R2's no-row
// cell (design §3): a snapshot read that finds no row is the no-fork-profile
// setup error; the backfill plans nothing and creates and publishes no row.
func TestEnrichmentBackfillSnapshotWithoutARowWritesNothing(t *testing.T) {
	db, backfill, planner, publisher := backfillFixture(t, common.COMPLETED, markerOn)
	backfill.Store = snapshotStore{SQLStore: backfill.Store.(SQLStore), generation: snapshotGeneration, absent: true}
	outcome, id, err := backfill.Queue(context.Background(), "doc-1", "rev-1")
	var setup *SetupError
	if !errors.As(err, &setup) || setup.Code != CodeNoForkProfile || outcome != "" || id != "" {
		t.Errorf("queue %q %q %v; want the no-fork-profile setup error", outcome, id, err)
	}
	var rows int64
	if err := db.Model(&entity.Task{}).Where("task_type = ?", EnrichmentTaskType).Count(&rows).Error; err != nil {
		t.Fatal(err)
	}
	if rows != 0 || len(publisher.messages) != 0 || len(planner.calls) != 0 {
		t.Fatalf("rows %d, messages %d, plans %d; want none", rows, len(publisher.messages), len(planner.calls))
	}
}

// TestEnrichmentReleaseGenerationsReadErrorWritesNothing pins R5 (design §3):
// a release whose generations read fails (the knowledgebase row is gone)
// returns the error before any task-row write or publish: the row, its
// verdict and stamp, and the hold whose trial slot it would take are
// unchanged, and nothing is published. (ensureHolds' upsert of closed
// records precedes the read; that order predates U3 and is intended.)
func TestEnrichmentReleaseGenerationsReadErrorWritesNothing(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	now := time.Unix(10_000, 0)
	atTime(t, &now)
	past := now.Add(-time.Hour).UnixMilli()
	setHold(t, db, entity.ForkResourceHold{Resource: "store", Open: true, FailedSeconds: 1, LastEnd: past, Since: past})
	waitingRow(t, db, "doc-1", "row", "store", past, past, 0)
	setStamp(t, db, "row", decoyGeneration)
	if err := db.Where("id = ?", "kb1").Delete(&entity.Knowledgebase{}).Error; err != nil {
		t.Fatal(err)
	}
	before, _ := enrichmentRow(t, db, "row")
	hold := holdOf(t, db, "store")
	publisher := &recordingPublisher{}
	got, err := EnrichmentRows{DB: db}.SweepRow(context.Background(), publisher, "row", NewEnrichmentSweep(0, "", nil))
	if err == nil || err.Error() != "dataset kb1 has no fork profile" {
		t.Errorf("sweep %q, %v; want the no-profile error", got, err)
	}
	after, _ := enrichmentRow(t, db, "row")
	if after.Progress != before.Progress || stringValue(after.ChunkIDs) != stringValue(before.ChunkIDs) ||
		stringValue(after.ProgressMsg) != stringValue(before.ProgressMsg) || stampOf(t, db, "row") != decoyGeneration {
		t.Errorf("row %+v; want it unchanged from %+v", after, before)
	}
	if h := holdOf(t, db, "store"); !reflect.DeepEqual(h, hold) {
		t.Errorf("hold %+v; want it unchanged from %+v", h, hold)
	}
	if len(publisher.messages) != 0 {
		t.Fatalf("published %+v; want nothing", publisher.messages)
	}
}
