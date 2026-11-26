package dataset

import (
	"encoding/json"
	"errors"
	"maps"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/forksettings/validate"

	"gorm.io/gorm"
)

// stageRefusal is the fork's refusal of a change to 3 vision search stages
// over a collection built without the global vector
// (_vision_stage_change_refusal, RC-247 D-1), verbatim.
func stageRefusal(collection, points string) string {
	return "Vision search stages cannot change to 3: the dataset's vision collection " + collection + " was built " +
		"without the global vector and holds " + points + " point(s), and Qdrant cannot add a vector to an " +
		"existing collection. Empty the collection first (delete the dataset's documents; points left without " +
		"a document need an operator cleanup), or create a new dataset with 3 stages."
}

// TestUpdateForkDatasetVisionStageStep pins the planner's stage step (RC-247
// U2 table, plan U-S): a change that raises the effective stages to 3 reads
// the per-dataset collection's state once (an exact count of the whole
// collection) and allows it without a collection or with the global vector,
// drops an empty collection without it (record cleared), and refuses one
// with points by the fork's text with nothing saved; a read error refuses.
// Every other stages change reads no state. The empty-dataset drop counts
// the whole collection too (sol F1).
func TestUpdateForkDatasetVisionStageStep(t *testing.T) {
	type outcome struct {
		journal []string
		// refusal is the whole message of a refused change ("" admitted);
		// record and stages are the admitted change's.
		refusal string
		record  map[string]string
		stages  any
	}
	lockState := func(gen string, steps ...string) []string {
		out := []string{"lock gen=0", "exists " + perDatasetVision + " gen=0"}
		for _, s := range steps {
			out = append(out, s+" "+perDatasetVision+" gen=0")
		}
		return append(out, "unlock gen="+gen)
	}
	for name, c := range map[string]struct {
		stored   map[string]any
		chunks   int64
		existing bool
		global   bool
		points   int
		setup    func(t *testing.T, db *gorm.DB, f *visionFakes)
		body     string
		want     outcome
	}{
		"S-err: the state read fails": {stored: map[string]any{"vision_search_stages": 2}, chunks: 5, existing: true,
			setup: func(_ *testing.T, _ *gorm.DB, f *visionFakes) {
				f.fail["state "+perDatasetVision] = errors.New("qdrant down")
			},
			body: `{"vision_search_stages":3}`,
			want: outcome{journal: lockState("0", "state"),
				refusal: "vision collection " + perDatasetVision + " could not be read: qdrant down; nothing was saved (lab refusal fork_vision_store)"}},
		"S-abs: no collection": {stored: map[string]any{"vision_search_stages": 2}, chunks: 5,
			body: `{"vision_search_stages":3}`,
			want: outcome{journal: lockState("1"), stages: "3"}},
		"S-has: the global vector": {stored: map[string]any{"vision_search_stages": 2}, chunks: 5, existing: true, global: true, points: 4,
			body: `{"vision_search_stages":3}`,
			want: outcome{journal: lockState("1", "state"), record: visionRecord(nil), stages: "3"}},
		"S-empty: no global vector, no point": {stored: map[string]any{"vision_search_stages": 2}, chunks: 5, existing: true,
			body: `{"vision_search_stages":3}`,
			want: outcome{journal: lockState("1", "state", "drop"), stages: "3"}},
		"S-pts: no global vector, points": {stored: map[string]any{"vision_search_stages": 2}, chunks: 5, existing: true, points: 4,
			body: `{"vision_search_stages":3}`,
			want: outcome{journal: lockState("0", "state"), refusal: stageRefusal(perDatasetVision, "4")}},
		"S-noread: 3 to 2": {stored: map[string]any{"vision_search_stages": 3}, chunks: 5, existing: true, points: 4,
			body: `{"vision_search_stages":2}`,
			want: outcome{journal: lockState("1"), record: visionRecord(nil), stages: "2"}},
		"S-noread: 2 stays, another vision key": {stored: map[string]any{"vision_search_stages": 2}, chunks: 5, existing: true, points: 4,
			body: `{"vision_topk":7}`,
			want: outcome{journal: lockState("1"), record: visionRecord(nil), stages: "2"}},
		"S-noread: 3 stays, another vision key": {stored: map[string]any{"vision_search_stages": 3}, chunks: 5, existing: true, points: 4,
			body: `{"vision_topk":7}`,
			want: outcome{journal: lockState("1"), record: visionRecord(nil), stages: "3"}},
		// The vision guard refuses flipping vision on a dataset with chunks, so
		// vision stays off here, and S-on3 runs on a zero chunk count whose
		// record equals the change's settings (no empty-dataset drop).
		"S-noread: vision off, stages 2 to 3": {stored: map[string]any{"enable_vision_rag": false, "vision_search_stages": 2}, chunks: 5,
			existing: true, points: 4, body: `{"vision_search_stages":3}`,
			want: outcome{journal: lockState("1"), record: visionRecord(nil), stages: "3"}},
		"S-on3: vision turned on at 3 is checked like 2 to 3": {stored: map[string]any{"enable_vision_rag": false, "vision_search_stages": 3},
			chunks: 0, existing: true, points: 4, body: `{"enable_vision_rag":true}`,
			want: outcome{journal: lockState("0", "state"), refusal: stageRefusal(perDatasetVision, "4")}},
		"S-active: an active ingestion task refuses before any read": {stored: map[string]any{"vision_search_stages": 2}, chunks: 5,
			existing: true, points: 4, body: `{"vision_search_stages":3}`,
			setup: func(t *testing.T, db *gorm.DB, _ *visionFakes) {
				if err := db.Create(&entity.IngestionTask{ID: "it-s", UserID: "tenant-1", DocumentID: "doc-s", DatasetID: "kb-f", Status: common.RUNNING}).Error; err != nil {
					t.Fatal(err)
				}
			},
			want: outcome{refusal: refusalVisionRunning}},
		"S-predrop: the empty-dataset drop, one state read": {stored: map[string]any{"vision_search_stages": 2}, chunks: 0, existing: true,
			body: `{"vision_retrieval_id":"other@runtime@HuggingFace","vision_search_stages":3}`,
			want: outcome{journal: lockState("1", "state", "drop"), stages: "3"}},
		"S-orphan: a point of no document of the dataset keeps the collection": {stored: map[string]any{"vision_search_stages": 2},
			chunks: 0, existing: true, points: 1,
			body: `{"vision_retrieval_id":"other@runtime@HuggingFace","vision_search_stages":3}`,
			want: outcome{journal: lockState("0", "state"), refusal: stageRefusal(perDatasetVision, "1")}},
	} {
		t.Run(name, func(t *testing.T) {
			var existing []string
			if c.existing {
				existing = append(existing, perDatasetVision)
			}
			svc, db, fakes := visionFixture(t, visionStored(t, c.stored), c.chunks, visionRecord(nil), existing...)
			fakes.global[perDatasetVision], fakes.points[perDatasetVision] = c.global, c.points
			if c.setup != nil {
				c.setup(t, db, fakes)
			}
			useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":`+c.body+`}`, `{}`)}})
			beforeProfile, beforeState := forkProfileText(t, "kb-f"), visionState(t)
			_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`))
			if !reflect.DeepEqual(fakes.journal, c.want.journal) {
				t.Fatalf("journal =\n%s\nwant\n%s", strings.Join(fakes.journal, "\n"), strings.Join(c.want.journal, "\n"))
			}
			if c.want.refusal != "" {
				if r := routeError(t, err); r.Code != common.CodeDataError || r.Message != c.want.refusal {
					t.Fatalf("answer = %+v; want %q", r, c.want.refusal)
				}
				if forkProfileText(t, "kb-f") != beforeProfile || !reflect.DeepEqual(visionState(t), beforeState) {
					t.Fatal("the refusal wrote")
				}
				return
			}
			if err != nil {
				t.Fatalf("PUT = %v", err)
			}
			if state := visionState(t); state.Generation != 1 || !maps.Equal(state.Record, c.want.record) || (state.Record == nil) != (c.want.record == nil) {
				t.Fatalf("state = %+v, want record %v and generation 1", state, c.want.record)
			}
			if got := storedKey(t, "vision_search_stages"); got != json.Number(c.want.stages.(string)) {
				t.Fatalf("stored stages = %v, want %v", got, c.want.stages)
			}
		})
	}
}

// TestUpdateForkDatasetVisionStageStepReadsTheOwnersCollection pins RC-247
// D-4 on the stage step (S-owner): a team member's update reads the state of
// the owner's collection and takes the owner's tenant lock.
func TestUpdateForkDatasetVisionStageStepReadsTheOwnersCollection(t *testing.T) {
	svc, db, fakes := visionFixture(t, visionStored(t, map[string]any{"vision_search_stages": 2}), 5, visionRecord(nil), perDatasetVision)
	fakes.points[perDatasetVision] = 2
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-f").Update("permission", string(entity.TenantPermissionTeam)).Error; err != nil {
		t.Fatal(err)
	}
	insertDatasetUpdateTeamMember(t, "member-1", "tenant-1")
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":{"vision_search_stages":3}}`, `{}`)}})
	_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "member-1", "tenant-1"), "kb-f", "member-1", nil, []byte(`{}`))
	if r := routeError(t, err); r.Message != stageRefusal(perDatasetVision, "2") {
		t.Fatalf("answer = %+v", r)
	}
	want := []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "state " + perDatasetVision + " gen=0", "unlock gen=0"}
	if !reflect.DeepEqual(fakes.journal, want) || !reflect.DeepEqual(fakes.tenants, []string{"tenant-1"}) {
		t.Fatalf("journal %v, lock tenants %v", fakes.journal, fakes.tenants)
	}
}

// TestUpdateForkDatasetVisionStagesReplanUnderTheLock pins S-race (sol r2
// R2-3): a save of a different stages value between the locked first pass
// and the second pass changes the re-planned change (stages is a vision key
// after U-K, and the raise is part of the change), so the update refuses as
// concurrent and the concurrent config stays.
func TestUpdateForkDatasetVisionStagesReplanUnderTheLock(t *testing.T) {
	svc, db, fakes := visionFixture(t, visionStored(t, map[string]any{"vision_search_stages": 3}), 5, visionRecord(nil), perDatasetVision)
	concurrent := visionStored(t, map[string]any{"vision_search_stages": 2})
	fakes.beforeExists = func() {
		if err := db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", concurrent, "kb-f").Error; err != nil {
			t.Fatal(err)
		}
	}
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":{"vision_search_stages":3,"vision_topk":7}}`, `{}`)}})
	_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`))
	if r := routeError(t, err); r.Message != refusalVisionConcurrent {
		t.Fatalf("answer = %+v", r)
	}
	if forkProfileText(t, "kb-f") != concurrent {
		t.Fatal("the refused change overwrote the concurrent config")
	}
	if state := visionState(t); state.Generation != 0 || !maps.Equal(state.Record, visionRecord(nil)) {
		t.Fatalf("state = %+v", state)
	}
}

// TestUpdateForkDatasetVisionStagesOverflowRefuses pins the stage
// comparison's error: a stored stages value Python's int() cannot convert
// (an infinite float; the fork's OverflowError fails its update) refuses the
// change before the tenant lock (no lock, so no store step, record or
// generation write), with the config unchanged. The vision record is not
// set and not read here: the DAO's record and state reads scan the profile
// row through entity.JSONMap, which cannot decode such a number.
func TestUpdateForkDatasetVisionStagesOverflowRefuses(t *testing.T) {
	svc, _, fakes := visionFixture(t, visionStored(t, map[string]any{"vision_search_stages": json.Number("1e400")}), 5, nil, perDatasetVision)
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":{"vision_search_stages":3}}`, `{}`)}})
	before := forkProfileText(t, "kb-f")
	_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`))
	want := "vision_search_stages cannot be read (forksettings: number out of range: int() of an infinite float); nothing was saved (lab refusal fork_vision_settings_stages)"
	if r := routeError(t, err); r.Code != common.CodeDataError || r.Message != want {
		t.Fatalf("answer = %+v", r)
	}
	if len(fakes.journal) != 0 || forkProfileText(t, "kb-f") != before {
		t.Fatalf("the refusal took the lock or wrote: journal %v", fakes.journal)
	}
}

// TestUpdateForkDatasetVisionStagesLoweringIsReplanned pins the U-K side of
// the locked re-plan (sol F9): a concurrent save of stages 3 under a change
// that sends stages 2 makes no raise either way, so only stages being a
// vision key (its change is in `changed`) refuses it as concurrent.
func TestUpdateForkDatasetVisionStagesLoweringIsReplanned(t *testing.T) {
	svc, db, fakes := visionFixture(t, visionStored(t, map[string]any{"vision_search_stages": 2}), 5, visionRecord(nil), perDatasetVision)
	concurrent := visionStored(t, map[string]any{"vision_search_stages": 3})
	fakes.beforeExists = func() {
		if err := db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", concurrent, "kb-f").Error; err != nil {
			t.Fatal(err)
		}
	}
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":{"vision_search_stages":2,"vision_topk":7}}`, `{}`)}})
	_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`))
	if r := routeError(t, err); r.Message != refusalVisionConcurrent {
		t.Fatalf("answer = %+v", r)
	}
	if forkProfileText(t, "kb-f") != concurrent {
		t.Fatal("the refused change overwrote the concurrent config")
	}
}

// TestUpdateForkDatasetVisionStagesRaiseIsReplanned pins the raise as part
// of the re-planned change: a concurrent save that leaves the same changed
// keys (stages "x" and "3" both differ from 3) but no raise (the stored
// effective stages are 3 then) refuses as concurrent, because the steps
// were planned for a raise.
func TestUpdateForkDatasetVisionStagesRaiseIsReplanned(t *testing.T) {
	svc, db, fakes := visionFixture(t, visionStored(t, map[string]any{"vision_search_stages": "x"}), 5, visionRecord(nil), perDatasetVision)
	fakes.global[perDatasetVision], fakes.points[perDatasetVision] = true, 3
	concurrent := visionStored(t, map[string]any{"vision_search_stages": "3"})
	fakes.beforeExists = func() {
		if err := db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", concurrent, "kb-f").Error; err != nil {
			t.Fatal(err)
		}
	}
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":{"vision_search_stages":3}}`, `{}`)}})
	_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`))
	if r := routeError(t, err); r.Message != refusalVisionConcurrent {
		t.Fatalf("answer = %+v", r)
	}
	if forkProfileText(t, "kb-f") != concurrent {
		t.Fatal("the refused change overwrote the concurrent config")
	}
}

// TestUpdateForkDatasetSixKeysTakeTheVisionPath pins P-K2: a change of one
// of the six RC-247 keys (now VISION_PARSER_CONFIG_KEYS) on a vision dataset
// takes the vision write-time rules (tenant lock, generation +1) and
// propagates to an unparsed document's snapshot, an autocrop threshold of 0
// as the number 0.
func TestUpdateForkDatasetSixKeysTakeTheVisionPath(t *testing.T) {
	for _, key := range []struct{ key, stored, sent, want string }{
		{"vision_use_toolkit", `true`, `false`, `false`},
		{"vision_pool_strategy", `"auto"`, `"gaussian"`, `"gaussian"`},
		{"vision_pool_max_rows", `32`, `16`, `16`},
		{"vision_autocrop", `true`, `false`, `false`},
		{"vision_autocrop_threshold", `0.95`, `0`, `0`},
		{"vision_search_stages", `3`, `2`, `2`},
	} {
		t.Run(key.key, func(t *testing.T) {
			var stored any
			if err := json.Unmarshal([]byte(key.stored), &stored); err != nil {
				t.Fatal(err)
			}
			svc, db, fakes := visionFixture(t, visionStored(t, map[string]any{key.key: stored}), 0, nil)
			name := "d-new.pdf"
			if err := db.Create(&entity.Document{ID: "d-new", KbID: "kb-f", ParserID: "general", Name: &name, Type: "pdf", Suffix: "pdf",
				CreatedBy: "tenant-1", ParserConfig: entity.JSONMap{}}).Error; err != nil {
				t.Fatal(err)
			}
			if err := db.Exec("INSERT INTO fork_document_config (doc_id, kb_id, parser_config) VALUES (?, ?, ?)", "d-new", "kb-f",
				`{"`+key.key+`":`+key.stored+`}`).Error; err != nil {
				t.Fatal(err)
			}
			useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":{"`+key.key+`":`+key.sent+`}}`, `{}`)}})
			if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`)); err != nil {
				t.Fatal(err)
			}
			if want := []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "unlock gen=1"}; !reflect.DeepEqual(fakes.journal, want) {
				t.Fatalf("journal %v; want the vision path %v", fakes.journal, want)
			}
			if visionState(t).Generation != 1 {
				t.Fatal("generation not bumped")
			}
			var texts []string
			if err := db.Table("fork_document_config").Where("doc_id = ?", "d-new").Pluck("parser_config", &texts).Error; err != nil {
				t.Fatal(err)
			}
			if want := `{"` + key.key + `":` + key.want + `}`; len(texts) != 1 || texts[0] != want {
				t.Fatalf("document snapshot %v, want %s", texts, want)
			}
		})
	}
}
