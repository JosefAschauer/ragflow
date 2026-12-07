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

// stageRefusal is the lab's refusal of a stage raise to 3 over the
// dataset's current vision points (forksettings.VisionChangeDecision, lab
// RC-333: prod's _vision_change_decision changes in place), verbatim.
func stageRefusal(points string) string {
	return "Vision search stages cannot change to 3 while the dataset's vision collection holds " + points + " point(s): " +
		"points indexed with 2 stages carry no global vector, and Qdrant cannot add it to them. Delete the dataset's " +
		"documents first (points left without a document need an operator cleanup), or create a new dataset with 3 stages. " +
		"(lab refusal fork_vision_settings_stages_points)"
}

// TestUpdateForkDatasetVisionStageRule pins the stage rule in the route's
// decision (P-RC267 U7 R2/R3, B8; the RC-247 U2 rows migrated): a raise of
// the effective stages to 3 with points in the current generation refuses
// with the lab's text and nothing saved, whatever the collection's schema;
// on an empty current generation it bumps; a lowering with points goes on in
// place; a change of no V7 input, or one while vision stays off, reads
// nothing; a failing count refuses; the model rule answers before the stage
// rule.
func TestUpdateForkDatasetVisionStageRule(t *testing.T) {
	type outcome struct {
		journal []string
		// refusal is the whole message of a refused change ("" admitted);
		// record, vision and stages are the admitted change's.
		refusal string
		record  map[string]string
		vision  int32
		stages  string
	}
	counted, refusedAfterCounts := countJournal(perDatasetVision, "1"), countJournal(perDatasetVision, "0")
	for name, c := range map[string]struct {
		stored map[string]any
		chunks int64
		points int
		setup  func(t *testing.T, db *gorm.DB, f *visionFakes)
		body   string
		want   outcome
	}{
		"S-err: the count fails": {stored: map[string]any{"vision_search_stages": 2}, chunks: 5,
			setup: func(_ *testing.T, _ *gorm.DB, f *visionFakes) {
				f.fail["count "+perDatasetVision] = errors.New("qdrant down")
			},
			body: `{"vision_search_stages":3}`,
			want: outcome{journal: []string{"lock gen=0", "count " + perDatasetVision + " gen=0", "unlock gen=0"},
				refusal: "Vision settings were not applied: the dataset's vision collections could not be read (qdrant down)."}},
		"S-abs: no point": {stored: map[string]any{"vision_search_stages": 2}, chunks: 5,
			body: `{"vision_search_stages":3}`,
			want: outcome{journal: counted, vision: 1, stages: "3"}},
		"S-has: points, whatever the schema": {stored: map[string]any{"vision_search_stages": 2}, chunks: 5, points: 4,
			body: `{"vision_search_stages":3}`,
			want: outcome{journal: refusedAfterCounts, refusal: stageRefusal("4")}},
		"S-noread: 3 to 2 with points": {stored: map[string]any{"vision_search_stages": 3}, chunks: 5, points: 4,
			body: `{"vision_search_stages":2}`,
			want: outcome{journal: counted, record: visionRecord(nil), stages: "2"}},
		"S-noread: 2 stays, another vision key": {stored: map[string]any{"vision_search_stages": 2}, chunks: 5, points: 4,
			body: `{"vision_topk":7}`,
			want: outcome{journal: stepZeroJournal, record: visionRecord(nil), stages: "2"}},
		"S-noread: 3 stays, another vision key": {stored: map[string]any{"vision_search_stages": 3}, chunks: 5, points: 4,
			body: `{"vision_topk":7}`,
			want: outcome{journal: stepZeroJournal, record: visionRecord(nil), stages: "3"}},
		// The vision guard refuses flipping vision on a dataset with chunks, so
		// vision stays off here, and S-on3 runs on a zero chunk count.
		"S-noread: vision off, stages 2 to 3": {stored: map[string]any{"enable_vision_rag": false, "vision_search_stages": 2}, chunks: 5,
			points: 4, body: `{"vision_search_stages":3}`,
			want: outcome{journal: stepZeroJournal, record: visionRecord(nil), stages: "3"}},
		"S-on3: vision turned on at 3 is a raise from 2": {stored: map[string]any{"enable_vision_rag": false, "vision_search_stages": 3},
			points: 4, body: `{"enable_vision_rag":true}`,
			want: outcome{journal: refusedAfterCounts, refusal: stageRefusal("4")}},
		"S-active: an active ingestion task refuses before any read": {stored: map[string]any{"vision_search_stages": 2}, chunks: 5,
			points: 4, body: `{"vision_search_stages":3}`,
			setup: func(t *testing.T, db *gorm.DB, _ *visionFakes) {
				if err := db.Create(&entity.IngestionTask{ID: "it-s", UserID: "tenant-1", DocumentID: "doc-s", DatasetID: "kb-f", Status: common.RUNNING}).Error; err != nil {
					t.Fatal(err)
				}
			},
			want: outcome{refusal: refusalVisionRunning}},
		"S-predrop: a model change and a raise on an empty generation bump": {stored: map[string]any{"vision_search_stages": 2},
			body: `{"vision_retrieval_id":"other@runtime@HuggingFace","vision_search_stages":3}`,
			want: outcome{journal: counted, vision: 1, stages: "3"}},
		"S-orphan: a point of no document refuses the model change first": {stored: map[string]any{"vision_search_stages": 2},
			points: 1, body: `{"vision_retrieval_id":"other@runtime@HuggingFace","vision_search_stages":3}`,
			want: outcome{journal: refusedAfterCounts, refusal: modelRefusal(visionRef, "other@runtime@HuggingFace", 1)}},
	} {
		t.Run(name, func(t *testing.T) {
			svc, db, fakes := visionFixture(t, visionStored(t, c.stored), c.chunks, visionRecord(nil))
			fakes.points[perDatasetVision] = c.points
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
				if forkProfileText(t, "kb-f") != beforeProfile || !reflect.DeepEqual(visionState(t), beforeState) || kbRow(t, db, "kb-f").VisionGeneration != 0 {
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
			if got := kbRow(t, db, "kb-f").VisionGeneration; got != c.want.vision {
				t.Fatalf("vision generation = %d, want %d", got, c.want.vision)
			}
			if got := storedKey(t, "vision_search_stages"); got != json.Number(c.want.stages) {
				t.Fatalf("stored stages = %v, want %v", got, c.want.stages)
			}
		})
	}
}

// TestUpdateForkDatasetVisionStageRuleCountsTheOwnersCollection pins RC-247
// D-4 on the stage rule (S-owner): a team member's update counts the owner's
// collection and takes the owner's tenant lock.
func TestUpdateForkDatasetVisionStageRuleCountsTheOwnersCollection(t *testing.T) {
	svc, db, fakes := visionFixture(t, visionStored(t, map[string]any{"vision_search_stages": 2}), 5, visionRecord(nil))
	fakes.points[perDatasetVision] = 2
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-f").Update("permission", string(entity.TenantPermissionTeam)).Error; err != nil {
		t.Fatal(err)
	}
	insertDatasetUpdateTeamMember(t, "member-1", "tenant-1")
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":{"vision_search_stages":3}}`, `{}`)}})
	_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "member-1", "tenant-1"), "kb-f", "member-1", nil, []byte(`{}`))
	if r := routeError(t, err); r.Message != stageRefusal("2") {
		t.Fatalf("answer = %+v", r)
	}
	if !reflect.DeepEqual(fakes.journal, countJournal(perDatasetVision, "0")) || !reflect.DeepEqual(fakes.tenants, []string{"tenant-1"}) {
		t.Fatalf("journal %v, lock tenants %v", fakes.journal, fakes.tenants)
	}
}

// TestUpdateForkDatasetVisionStagesReplanUnderTheLock pins S-race (sol r2
// R2-3): a save of a different stages value between the plan and the second
// pass changes the re-planned change (stages is a vision key after U-K), so
// the update refuses as concurrent and the concurrent config stays. The
// quantization change makes the plan count, which is where the writer runs.
func TestUpdateForkDatasetVisionStagesReplanUnderTheLock(t *testing.T) {
	svc, db, fakes := visionFixture(t, visionStored(t, map[string]any{"vision_search_stages": 3}), 5, visionRecord(nil))
	concurrent := visionStored(t, map[string]any{"vision_search_stages": 2})
	fakes.beforeCount = func() {
		if err := db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", concurrent, "kb-f").Error; err != nil {
			t.Error(err)
		}
	}
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":{"vision_search_stages":3,"vision_quantization":"int8"}}`, `{}`)}})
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
// change before the tenant lock (no lock, so no count, record or generation
// write), with the config unchanged. The vision record is not set and not
// read here: the DAO's record and state reads scan the profile row through
// entity.JSONMap, which cannot decode such a number.
func TestUpdateForkDatasetVisionStagesOverflowRefuses(t *testing.T) {
	svc, _, fakes := visionFixture(t, visionStored(t, map[string]any{"vision_search_stages": json.Number("1e400")}), 5, nil)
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
// that sends stages 2 refuses it as concurrent (stages is a vision key, its
// change is in `changed`). The quantization change makes the plan count,
// which is where the writer runs.
func TestUpdateForkDatasetVisionStagesLoweringIsReplanned(t *testing.T) {
	svc, db, fakes := visionFixture(t, visionStored(t, map[string]any{"vision_search_stages": 2}), 5, visionRecord(nil))
	concurrent := visionStored(t, map[string]any{"vision_search_stages": 3})
	fakes.beforeCount = func() {
		if err := db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", concurrent, "kb-f").Error; err != nil {
			t.Error(err)
		}
	}
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":{"vision_search_stages":2,"vision_quantization":"int8"}}`, `{}`)}})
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
// effective stages are 3 then) refuses as concurrent, because the plan was
// decided for a raise (the old inputs differ).
func TestUpdateForkDatasetVisionStagesRaiseIsReplanned(t *testing.T) {
	svc, db, fakes := visionFixture(t, visionStored(t, map[string]any{"vision_search_stages": "x"}), 5, visionRecord(nil))
	concurrent := visionStored(t, map[string]any{"vision_search_stages": "3"})
	fakes.beforeCount = func() {
		if err := db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", concurrent, "kb-f").Error; err != nil {
			t.Error(err)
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
// takes the vision write-time rules (tenant lock, settings generation + 1)
// and propagates to an unparsed document's snapshot, an autocrop threshold
// of 0 as the number 0. Only vision_search_stages is a V7 input, so only its
// change counts the points (and bumps the empty dataset).
func TestUpdateForkDatasetSixKeysTakeTheVisionPath(t *testing.T) {
	for _, key := range []struct {
		key, stored, sent, want string
		journal                 []string
	}{
		{"vision_use_toolkit", `true`, `false`, `false`, stepZeroJournal},
		{"vision_pool_strategy", `"auto"`, `"gaussian"`, `"gaussian"`, stepZeroJournal},
		{"vision_pool_max_rows", `32`, `16`, `16`, stepZeroJournal},
		{"vision_autocrop", `true`, `false`, `false`, stepZeroJournal},
		{"vision_autocrop_threshold", `0.95`, `0`, `0`, stepZeroJournal},
		{"vision_search_stages", `3`, `2`, `2`, countJournal(perDatasetVision, "1")},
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
			if !reflect.DeepEqual(fakes.journal, key.journal) {
				t.Fatalf("journal %v; want the vision path %v", fakes.journal, key.journal)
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
