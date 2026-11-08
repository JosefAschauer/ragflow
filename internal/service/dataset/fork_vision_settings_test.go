package dataset

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"maps"
	"reflect"
	"strings"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/forksettings"
	"ragflow/internal/forksettings/validate"
	"ragflow/internal/ingestion/forkrun"

	"gorm.io/gorm"
)

const (
	visionRef        = "jina@runtime@HuggingFace"
	perDatasetVision = "ragflow_tenant-1_kb-f_vision"
	legacyVision     = "ragflow_tenant-1_vision"
)

// visionFakes journal the tenant lock and the vision store calls in order,
// each store call with the settings generation the database holds at that
// moment (a store step must run before the config transaction).
type visionFakes struct {
	journal  []string
	existing map[string]bool
	// points are the collections that hold points of the dataset.
	points map[string]bool
	fail   map[string]error
	busy   bool
	// busySlot is a key of the slotted tenant lock that another holder has.
	busySlot string
	tenants  []string
	// beforeExists runs inside the first CollectionExists call (a concurrent
	// writer between the two passes); onAcquire runs when the lock is taken.
	beforeExists func()
	onAcquire    func()
}

func (f *visionFakes) generation() int64 {
	g, err := dao.NewForkProfileDAO().SettingsGeneration(context.Background(), dao.DB, "kb-f")
	if err != nil {
		return -1
	}
	return g
}

func (f *visionFakes) note(op, target string) error {
	f.journal = append(f.journal, fmt.Sprintf("%s %s gen=%d", op, target, f.generation()))
	return f.fail[op+" "+target]
}

func (f *visionFakes) CollectionExists(_ context.Context, collection string) (bool, error) {
	if f.beforeExists != nil {
		hook := f.beforeExists
		f.beforeExists = nil
		hook()
	}
	if err := f.note("exists", collection); err != nil {
		return false, err
	}
	return f.existing[collection], nil
}

func (f *visionFakes) DeleteSparseVectorsByDataset(_ context.Context, collection, datasetID string) (int, error) {
	if datasetID != "kb-f" {
		return 0, fmt.Errorf("dataset %s", datasetID)
	}
	return 3, f.note("wipe", collection)
}

func (f *visionFakes) SetVisionQuantization(_ context.Context, collection, mode string) error {
	return f.note("quantize", collection+" "+mode)
}

func (f *visionFakes) ScrollPoints(_ context.Context, collection string, scope qdrant.Scope, opts qdrant.ScrollOptions) (qdrant.ScrollPage, error) {
	if scope.DatasetID != "kb-f" || scope.DocID != "" || opts.Limit != 1 {
		return qdrant.ScrollPage{}, fmt.Errorf("scroll %+v %+v", scope, opts)
	}
	if err := f.note("points", collection); err != nil {
		return qdrant.ScrollPage{}, err
	}
	if f.points[collection] {
		return qdrant.ScrollPage{Points: []qdrant.PointRecord{{ID: "1"}}}, nil
	}
	return qdrant.ScrollPage{}, nil
}

func (f *visionFakes) DropVisionCollection(_ context.Context, tenantID, datasetID string) error {
	collection := "ragflow_" + tenantID + "_" + datasetID + "_vision"
	if err := f.note("drop", collection); err != nil {
		return err
	}
	delete(f.existing, collection)
	return nil
}

type fakeSettingsLock struct{ f *visionFakes }

func (l fakeSettingsLock) AcquireWithin(context.Context) (bool, error) {
	l.f.journal = append(l.f.journal, fmt.Sprintf("lock gen=%d", l.f.generation()))
	if l.f.onAcquire != nil && !l.f.busy {
		l.f.onAcquire()
	}
	return !l.f.busy, nil
}
func (l fakeSettingsLock) Renew(context.Context) bool { return true }
func (l fakeSettingsLock) Release(context.Context) bool {
	l.f.journal = append(l.f.journal, fmt.Sprintf("unlock gen=%d", l.f.generation()))
	return true
}

// visionFixture is a fork dataset with the stored config, chunk count and
// vision record, the given collections existing, and the fakes installed:
// the vision store, the tenant lock, and a vision resolver answering tm-1.
func visionFixture(t *testing.T, stored string, chunks int64, record map[string]string, existing ...string) (*DatasetService, *gorm.DB, *visionFakes) {
	t.Helper()
	svc, db := forkUpdateFixture(t, stored, chunks)
	if record != nil {
		if err := dao.NewForkProfileDAO().SetVisionSettings(t.Context(), db, "kb-f", record); err != nil {
			t.Fatal(err)
		}
	}
	fakes := installVisionFakes(t, existing...)
	previousModel := forkVisionModelID
	t.Cleanup(func() { forkVisionModelID = previousModel })
	forkVisionModelID = func(context.Context, string, string) (string, error) { return "tm-1", nil }
	return svc, db, fakes
}

// installVisionFakes replaces the vision store and the tenant lock with
// journalling fakes; existing are the collections that exist.
func installVisionFakes(t *testing.T, existing ...string) *visionFakes {
	t.Helper()
	fakes := &visionFakes{existing: map[string]bool{}, points: map[string]bool{}, fail: map[string]error{}}
	for _, c := range existing {
		fakes.existing[c] = true
	}
	previousStore, previousLock := forkVisionStoreOf, forkSettingsLock
	t.Cleanup(func() { forkVisionStoreOf, forkSettingsLock = previousStore, previousLock })
	forkVisionStoreOf = func(engine.DocEngine) forkVisionStore { return fakes }
	forkSettingsLock = func(tenantID string) forkrun.SlotLock {
		fakes.tenants = append(fakes.tenants, tenantID)
		return fakeSettingsSlots(fakes)
	}
	return fakes
}

// fakeSettingsSlots is the route's slotted tenant lock whose slot 0 is the
// journalling fakeSettingsLock; the intent and the other slots are free and
// silent.
func fakeSettingsSlots(fakes *visionFakes) forkrun.SlotLock {
	return forkrun.SlotLock{Key: "forkindex_t", Locks: func(key string, _ time.Duration) forkrun.Lock {
		if key == "forkindex_t" {
			return fakeSettingsLock{f: fakes}
		}
		return freeLock{busy: key == fakes.busySlot}
	}, TTL: time.Minute, RenewEvery: time.Minute}
}

type freeLock struct{ busy bool }

func (l freeLock) AcquireWithin(context.Context) (bool, error) { return !l.busy, nil }
func (freeLock) Renew(context.Context) bool                    { return true }
func (freeLock) Release(context.Context) bool                  { return true }

// visionStored is a full stored config of a vision dataset (production's
// sparse defaults, the reference already rewritten by F13, every
// run-deciding key set) with keys over it.
func visionStored(t *testing.T, over map[string]any) string {
	t.Helper()
	base := map[string]any{"enable_vision_rag": true, "vision_retrieval_id": visionRef, "tenant_vision_retrieval_id": "tm-1",
		"vision_quantization": "none", "vision_adaptive_scope": false}
	maps.Copy(base, over)
	maps.DeleteFunc(base, func(_ string, v any) bool { return v == absentKey })
	return fullForkConfig(t, base)
}

// absentKey in visionStored's overrides removes the key.
const absentKey = "\x00absent"

func visionRecord(over map[string]string) map[string]string {
	record := map[string]string{"vision_quantization": "none", "vision_sparse_mode": "sentence_transformers",
		"vision_sparse_model_id": forksettings.SPLADEModel, "vision_retrieval_id": visionRef}
	maps.Copy(record, over)
	return record
}

func visionState(t *testing.T) dao.VisionState {
	t.Helper()
	state, err := dao.NewForkProfileDAO().ReadVisionState(t.Context(), dao.DB, "kb-f")
	if err != nil {
		t.Fatal(err)
	}
	return state
}

func storedKey(t *testing.T, key string) any {
	t.Helper()
	config, err := forksettings.DecodeConfig([]byte(forkProfileText(t, "kb-f")))
	if err != nil {
		t.Fatal(err)
	}
	return config[key]
}

// TestVisionFixtureRecordIsTheRunsSnapshot pins the fixtures: the record the
// tests start from is what the run computes from the stored config.
func TestVisionFixtureRecordIsTheRunsSnapshot(t *testing.T) {
	config, _ := forksettings.DecodeConfig([]byte(visionStored(t, nil)))
	if enabled, refused, settings := forksettings.VisionAdmission(config); !enabled || refused != nil || !maps.Equal(settings, visionRecord(nil)) {
		t.Fatalf("admission = %v %v %v", enabled, refused, settings)
	}
}

// TestUpdateForkDatasetVisionStoreSteps pins plan v2 F5 / v2.2 / v2.3 on the
// update route: the tenant index lock is taken first (the dataset's tenant),
// every step is decided by an explicit CollectionExists (an absent
// collection is done), the steps run before the config transaction
// (generation still 0 at every store call), the record is reconciled with
// what the collection holds, the generation is bumped once, the config is
// stored, and the lock is released after the commit.
func TestUpdateForkDatasetVisionStoreSteps(t *testing.T) {
	for name, c := range map[string]struct {
		stored   map[string]any
		chunks   int64
		existing []string
		body     string
		journal  []string
		record   map[string]string
		// before is the record the dataset starts with (visionRecord(nil)
		// when nil).
		before map[string]string
		setup  func(t *testing.T, db *gorm.DB)
	}{
		"F13 rewrite alone passes over a stored null quantization": {stored: map[string]any{"vision_quantization": nil, "tenant_vision_retrieval_id": nil},
			chunks: 5, existing: []string{perDatasetVision}, before: visionRecord(map[string]string{"vision_quantization": "int8"}),
			body:    `{"chunk_token_num":64}`,
			journal: []string{"lock gen=0", "unlock gen=1"},
			record:  visionRecord(map[string]string{"vision_quantization": "int8"})},
		"vision off over an unrecorded collection keeps it": {stored: map[string]any{"enable_vision_rag": false}, chunks: 5,
			existing: []string{perDatasetVision}, before: map[string]string{}, body: `{"vision_topk":7}`,
			journal: []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "unlock gen=1"}},
		"sparse off, per-dataset collection only": {chunks: 5, existing: []string{perDatasetVision},
			body: `{"vision_sparse_mode":"off"}`,
			journal: []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "exists " + legacyVision + " gen=0",
				"wipe " + perDatasetVision + " gen=0", "unlock gen=1"},
			record: visionRecord(map[string]string{"vision_sparse_mode": "off", "vision_sparse_model_id": ""})},
		"sparse off, both collections": {chunks: 5, existing: []string{perDatasetVision, legacyVision},
			body: `{"vision_sparse_mode":"off"}`,
			journal: []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "exists " + legacyVision + " gen=0",
				"wipe " + perDatasetVision + " gen=0", "wipe " + legacyVision + " gen=0", "unlock gen=1"},
			record: visionRecord(map[string]string{"vision_sparse_mode": "off", "vision_sparse_model_id": ""})},
		"sparse off, no collection": {chunks: 5,
			body:    `{"vision_sparse_mode":"off"}`,
			journal: []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "exists " + legacyVision + " gen=0", "unlock gen=1"}},
		"quantization in place": {chunks: 5, existing: []string{perDatasetVision},
			body:    `{"vision_quantization":"int8"}`,
			journal: []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "quantize " + perDatasetVision + " int8 gen=0", "unlock gen=1"},
			record:  visionRecord(map[string]string{"vision_quantization": "int8"})},
		"quantization and sparse off: quantization first, the wipes last (F-SET-16)": {chunks: 5,
			existing: []string{perDatasetVision, legacyVision}, body: `{"vision_quantization":"int8","vision_sparse_mode":"off"}`,
			journal: []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "exists " + legacyVision + " gen=0",
				"quantize " + perDatasetVision + " int8 gen=0", "wipe " + perDatasetVision + " gen=0", "wipe " + legacyVision + " gen=0",
				"unlock gen=1"},
			record: visionRecord(map[string]string{"vision_quantization": "int8", "vision_sparse_mode": "off", "vision_sparse_model_id": ""})},
		"quantization, no collection": {chunks: 5,
			body:    `{"vision_quantization":"binary"}`,
			journal: []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "unlock gen=1"}},
		"model change with no chunks drops the collection": {chunks: 0, existing: []string{perDatasetVision},
			body: `{"vision_retrieval_id":"other@runtime@HuggingFace"}`,
			journal: []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "points " + perDatasetVision + " gen=0",
				"drop " + perDatasetVision + " gen=0", "unlock gen=1"}},
		"adaptive scope is admitted and keeps the collection": {chunks: 5, existing: []string{perDatasetVision},
			body:    `{"vision_adaptive_scope":true}`,
			journal: []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "unlock gen=1"},
			record:  visionRecord(nil)},
		"retrieval-only key keeps the collection": {chunks: 0, existing: []string{perDatasetVision},
			body:    `{"vision_topk":7}`,
			journal: []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "unlock gen=1"},
			record:  visionRecord(nil)},
		"vision off with no chunks drops the collection": {chunks: 0, existing: []string{perDatasetVision},
			body: `{"enable_vision_rag":false}`,
			journal: []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "points " + perDatasetVision + " gen=0",
				"drop " + perDatasetVision + " gen=0", "unlock gen=1"}},
	} {
		t.Run(name, func(t *testing.T) {
			before := c.before
			if before == nil {
				before = visionRecord(nil)
			}
			svc, db, fakes := visionFixture(t, visionStored(t, c.stored), c.chunks, before, c.existing...)
			if c.setup != nil {
				c.setup(t, db)
			}
			useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":`+c.body+`}`, `{}`)}})
			if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`)); err != nil {
				t.Fatalf("PUT = %v", err)
			}
			if !reflect.DeepEqual(fakes.journal, c.journal) {
				t.Fatalf("journal =\n%s\nwant\n%s", strings.Join(fakes.journal, "\n"), strings.Join(c.journal, "\n"))
			}
			if !reflect.DeepEqual(fakes.tenants, []string{"tenant-1"}) {
				t.Fatalf("lock tenants = %v", fakes.tenants)
			}
			state := visionState(t)
			if state.Generation != 1 || !maps.Equal(state.Record, c.record) || (state.Record == nil) != (c.record == nil) {
				t.Fatalf("state = %+v, want record %v and generation 1", state, c.record)
			}
			var body map[string]any
			_ = json.Unmarshal([]byte(c.body), &body)
			for key, want := range body {
				if got := fmt.Sprint(storedKey(t, key)); got != fmt.Sprint(want) {
					t.Fatalf("stored %s = %v, want %v", key, got, want)
				}
			}
		})
	}
}

// TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect pins "all refusals
// before any side effect" (plan v2 principles, F5 step 1): an ordinary
// refusal of the update answers before the tenant lock and the store; the
// lab's refusals (active ingestion task V22-8, settings the vision run
// refuses, a busy lock, an unrecorded collection, a collection of another
// model, no vision store) write nothing; a failing store step refuses with
// no config, record or generation written.
func TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect(t *testing.T) {
	for name, c := range map[string]struct {
		body     string
		chunks   int64
		record   map[string]string
		existing []string
		setup    func(t *testing.T, db *gorm.DB, f *visionFakes)
		message  string
		journal  []string
		stored   map[string]any
	}{
		"name taken": {body: `{"name":"other","parser_config":{"vision_quantization":"int8"}}`,
			message: "Dataset name 'other' already exists"},
		"active ingestion task": {body: `{"parser_config":{"vision_quantization":"int8"}}`,
			setup: func(t *testing.T, db *gorm.DB, _ *visionFakes) {
				if err := db.Create(&entity.IngestionTask{ID: "it-1", UserID: "tenant-1", DocumentID: "doc-1", DatasetID: "kb-f", Status: common.SCHEDULED}).Error; err != nil {
					t.Fatal(err)
				}
			},
			message: "fork_vision_settings_running"},
		"sparse mode the run refuses": {body: `{"parser_config":{"vision_sparse_mode":"bm25"}}`,
			message: "vision:sparse_mode"},
		"ingestion task created before the lock": {body: `{"parser_config":{"vision_quantization":"int8"}}`, existing: []string{perDatasetVision},
			setup: func(t *testing.T, db *gorm.DB, f *visionFakes) {
				f.onAcquire = func() {
					if err := db.Create(&entity.IngestionTask{ID: "it-2", UserID: "tenant-1", DocumentID: "doc-2", DatasetID: "kb-f", Status: common.CREATED}).Error; err != nil {
						t.Fatal(err)
					}
				}
			},
			message: "fork_vision_settings_running", journal: []string{"lock gen=0", "unlock gen=0"}},
		"null quantization through ext": {body: `{"parser_config":{"ext":{"vision_quantization":null}}}`, chunks: 5,
			stored: map[string]any{"vision_quantization": "int8"}, record: visionRecord(map[string]string{"vision_quantization": "int8"}),
			existing: []string{perDatasetVision}, message: "vision_quantization is null or unset"},
		"null enable flag": {body: `{"parser_config":{"enable_vision_rag":null}}`, message: "enable_vision_rag is null or unset"},
		"null adaptive scope": {body: `{"parser_config":{"ext":{"vision_adaptive_scope":null}}}`, stored: map[string]any{"vision_adaptive_scope": false},
			message: "vision_adaptive_scope is null or unset"},
		"points with a zero chunk count": {body: `{"parser_config":{"vision_retrieval_id":"other@runtime@HuggingFace"}}`,
			existing: []string{perDatasetVision},
			setup:    func(_ *testing.T, _ *gorm.DB, f *visionFakes) { f.points[perDatasetVision] = true },
			message:  "fork_vision_settings_model",
			journal: []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "points " + perDatasetVision + " gen=0",
				"unlock gen=0"}},
		"name taken while waiting for the lock": {body: `{"name":"later","parser_config":{"vision_quantization":"int8"}}`, chunks: 5,
			existing: []string{perDatasetVision},
			setup: func(t *testing.T, db *gorm.DB, f *visionFakes) {
				f.onAcquire = func() {
					if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-o").Update("name", "later").Error; err != nil {
						t.Fatal(err)
					}
				}
			},
			message: "Dataset name 'later' already exists", journal: []string{"lock gen=0", "unlock gen=0"}},
		"stored null sparse mode, a sparse model change (review_f_f_fix2 F1)": {body: `{"parser_config":{"vision_sparse_model_id":"other/model"}}`,
			chunks: 5, stored: map[string]any{"vision_sparse_mode": nil}, existing: []string{perDatasetVision},
			setup: func(t *testing.T, db *gorm.DB, _ *visionFakes) {
				if err := db.Exec("INSERT INTO fork_document_config (doc_id, kb_id, parser_config) VALUES (?, ?, ?)", "d-st", "kb-f",
					`{"vision_sparse_mode":"sentence_transformers"}`).Error; err != nil {
					t.Fatal(err)
				}
			},
			message: "vision_sparse_mode is null or unset"},
		"unset dataset flag with a document that enables vision": {body: `{"parser_config":{"vision_quantization":"binary"}}`,
			chunks: 5, stored: map[string]any{"enable_vision_rag": nil}, existing: []string{perDatasetVision},
			setup: func(t *testing.T, db *gorm.DB, _ *visionFakes) {
				if err := db.Exec("INSERT INTO fork_document_config (doc_id, kb_id, parser_config) VALUES (?, ?, ?)", "d-on", "kb-f",
					`{"enable_vision_rag":true}`).Error; err != nil {
					t.Fatal(err)
				}
			},
			message: "enable_vision_rag is null or unset"},
		"stored null quantization and tenant id, a vision-key save": {body: `{"parser_config":{"vision_topk":7}}`,
			stored: map[string]any{"vision_quantization": nil, "tenant_vision_retrieval_id": nil}, existing: []string{perDatasetVision},
			message: "vision_quantization is null or unset"},
		"null dataset flag, a caller-sent tenant id": {body: `{"parser_config":{"tenant_vision_retrieval_id":"x"}}`,
			stored: map[string]any{"enable_vision_rag": nil}, message: "enable_vision_rag is null or unset"},
		"absent adaptive scope (a default-created dataset)": {body: `{"parser_config":{"vision_topk":7}}`,
			stored: map[string]any{"vision_adaptive_scope": absentKey}, message: "vision_adaptive_scope is null or unset"},
		"lock busy": {body: `{"parser_config":{"vision_quantization":"int8"}}`, existing: []string{perDatasetVision},
			setup:   func(_ *testing.T, _ *gorm.DB, f *visionFakes) { f.busy = true },
			message: "fork_vision_settings_busy", journal: []string{"lock gen=0"}},
		// Rebase invariant L26: the route holds every slot, so a shared index
		// call on a slot above 0 refuses it too, and slot 0 is released again.
		"a shared index call holds slot 2": {body: `{"parser_config":{"vision_quantization":"int8"}}`, existing: []string{perDatasetVision},
			setup:   func(_ *testing.T, _ *gorm.DB, f *visionFakes) { f.busySlot = "forkindex_t#2" },
			message: "fork_vision_settings_busy", journal: []string{"lock gen=0", "unlock gen=0"}},
		"unrecorded collection": {body: `{"parser_config":{"vision_quantization":"int8"}}`, chunks: 5, record: map[string]string{},
			existing: []string{perDatasetVision}, message: "fork_vision_settings_unrecorded",
			journal: []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "unlock gen=0"}},
		"collection of another model": {body: `{"parser_config":{"vision_quantization":"int8"}}`, chunks: 5,
			record: visionRecord(map[string]string{"vision_retrieval_id": "older@runtime@HuggingFace"}), existing: []string{perDatasetVision},
			message: "fork_vision_settings_model",
			journal: []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "unlock gen=0"}},
		"store step fails": {body: `{"parser_config":{"vision_sparse_mode":"off"}}`, chunks: 5, existing: []string{perDatasetVision},
			setup: func(_ *testing.T, _ *gorm.DB, f *visionFakes) {
				f.fail["wipe "+perDatasetVision] = errors.New("qdrant 500")
			},
			message: "Vision sparse settings were not applied: clearing the old sparse vectors in " + perDatasetVision +
				" failed (qdrant 500); 0 sparse vector(s) were already cleared, retry to finish.",
			journal: []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "exists " + legacyVision + " gen=0",
				"wipe " + perDatasetVision + " gen=0", "unlock gen=0"}},
		"the second wipe fails: the refusal names the vectors already cleared": {body: `{"parser_config":{"vision_sparse_mode":"off"}}`,
			chunks: 5, existing: []string{perDatasetVision, legacyVision},
			setup: func(_ *testing.T, _ *gorm.DB, f *visionFakes) {
				f.fail["wipe "+legacyVision] = errors.New("qdrant 500")
			},
			message: "Vision sparse settings were not applied: clearing the old sparse vectors in " + legacyVision +
				" failed (qdrant 500); 3 sparse vector(s) were already cleared, retry to finish.",
			journal: []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "exists " + legacyVision + " gen=0",
				"wipe " + perDatasetVision + " gen=0", "wipe " + legacyVision + " gen=0", "unlock gen=0"}},
		"quantization fails: no sparse vector is wiped (F-SET-16)": {
			body: `{"parser_config":{"vision_quantization":"int8","vision_sparse_mode":"off"}}`, chunks: 5,
			existing: []string{perDatasetVision, legacyVision},
			setup: func(_ *testing.T, _ *gorm.DB, f *visionFakes) {
				f.fail["quantize "+perDatasetVision+" int8"] = errors.New("qdrant 500")
			},
			message: "Vision quantization 'int8' was not applied to " + perDatasetVision + " (qdrant 500).",
			journal: []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "exists " + legacyVision + " gen=0",
				"quantize " + perDatasetVision + " int8 gen=0", "unlock gen=0"}},
		"the empty-dataset reset fails": {body: `{"parser_config":{"vision_retrieval_id":"other@runtime@HuggingFace"}}`,
			existing: []string{perDatasetVision},
			setup: func(_ *testing.T, _ *gorm.DB, f *visionFakes) {
				f.fail["drop "+perDatasetVision] = errors.New("qdrant 500")
			},
			message: "Vision settings were not applied: the dataset's vision collection " + perDatasetVision + " could not be reset (qdrant 500).",
			journal: []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "points " + perDatasetVision + " gen=0",
				"drop " + perDatasetVision + " gen=0", "unlock gen=0"}},
		"existence check fails": {body: `{"parser_config":{"vision_quantization":"int8"}}`,
			setup: func(_ *testing.T, _ *gorm.DB, f *visionFakes) {
				f.fail["exists "+perDatasetVision] = errors.New("qdrant down")
			},
			message: "could not be checked: qdrant down",
			journal: []string{"lock gen=0", "exists " + perDatasetVision + " gen=0", "unlock gen=0"}},
	} {
		t.Run(name, func(t *testing.T) {
			record := c.record
			if record == nil {
				record = visionRecord(nil)
			}
			svc, db, fakes := visionFixture(t, visionStored(t, c.stored), c.chunks, record, c.existing...)
			insertDatasetUpdateKB(t, "kb-o", "tenant-1", "Other")
			if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-o").Update("name", "other").Error; err != nil {
				t.Fatal(err)
			}
			if c.setup != nil {
				c.setup(t, db, fakes)
			}
			useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(c.body, `{}`)}})
			beforeKB, _ := json.Marshal(kbRow(t, db, "kb-f"))
			beforeProfile := forkProfileText(t, "kb-f")
			beforeState := visionState(t)
			_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`))
			if r := routeError(t, err); r.Code != common.CodeDataError || !strings.Contains(r.Message, c.message) {
				t.Fatalf("answer = %+v; want one containing %q", r, c.message)
			}
			if !reflect.DeepEqual(fakes.journal, c.journal) {
				t.Fatalf("journal =\n%s\nwant\n%s", strings.Join(fakes.journal, "\n"), strings.Join(c.journal, "\n"))
			}
			afterKB, _ := json.Marshal(kbRow(t, db, "kb-f"))
			if string(afterKB) != string(beforeKB) || forkProfileText(t, "kb-f") != beforeProfile || !reflect.DeepEqual(visionState(t), beforeState) {
				t.Fatal("the refusal wrote")
			}
		})
	}
}

// TestUpdateForkDatasetVisionRefusesWithoutAVisionStore pins fail-closed:
// an engine without a vision store cannot apply the rules, so the change is
// refused under the lock with nothing written.
func TestUpdateForkDatasetVisionRefusesWithoutAVisionStore(t *testing.T) {
	svc, _, _ := visionFixture(t, visionStored(t, nil), 0, visionRecord(nil))
	forkVisionStoreOf = func(engine.DocEngine) forkVisionStore { return nil }
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":{"vision_quantization":"int8"}}`, `{}`)}})
	before := forkProfileText(t, "kb-f")
	_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`))
	if r := routeError(t, err); !strings.Contains(r.Message, "fork_vision_store") {
		t.Fatalf("answer = %+v", r)
	}
	if forkProfileText(t, "kb-f") != before || visionState(t).Generation != 0 {
		t.Fatal("the refusal wrote")
	}
}

// TestUpdateForkDatasetVisionReplansUnderTheLock pins the locked re-plan: a
// config written between the first pass and the locked transaction changes
// the vision decision, so the change is refused by name and the concurrent
// write stays (the steps already run are idempotent; a retry completes).
func TestUpdateForkDatasetVisionReplansUnderTheLock(t *testing.T) {
	svc, db, fakes := visionFixture(t, visionStored(t, nil), 5, visionRecord(nil), perDatasetVision)
	concurrent := visionStored(t, map[string]any{"vision_quantization": "binary"})
	fakes.beforeExists = func() {
		if err := db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", concurrent, "kb-f").Error; err != nil {
			t.Fatal(err)
		}
	}
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":{"vision_sparse_mode":"off"}}`, `{}`)}})
	_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`))
	if r := routeError(t, err); !strings.Contains(r.Message, "fork_vision_settings_concurrent") ||
		!strings.Contains(r.Message, "the vision store steps already ran: sparse vectors cleared in "+perDatasetVision) {
		t.Fatalf("answer = %+v", r)
	}
	if forkProfileText(t, "kb-f") != concurrent {
		t.Fatal("the refused change overwrote the concurrent config")
	}
	if state := visionState(t); state.Generation != 0 || !maps.Equal(state.Record, visionRecord(nil)) {
		t.Fatalf("state = %+v", state)
	}
}

// TestUpdateForkDatasetWithoutVisionChangeTakesNoLock pins that an update
// that changes no VISION_PARSER_CONFIG_KEYS key neither takes the tenant
// lock nor touches the store, the record or the generation.
func TestUpdateForkDatasetWithoutVisionChangeTakesNoLock(t *testing.T) {
	svc, _, fakes := visionFixture(t, visionStored(t, nil), 5, visionRecord(nil), perDatasetVision)
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"description":"d","parser_config":{"chunk_token_num":64}}`, `{}`)}})
	if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`)); err != nil {
		t.Fatal(err)
	}
	if len(fakes.journal) != 0 || storedKey(t, "chunk_token_num") != json.Number("64") {
		t.Fatalf("journal %v; chunk_token_num %v", fakes.journal, storedKey(t, "chunk_token_num"))
	}
	if state := visionState(t); state.Generation != 0 || !maps.Equal(state.Record, visionRecord(nil)) {
		t.Fatalf("state = %+v", state)
	}
}

// TestUpdateForkDatasetVisionPropagatesToUnparsedDocuments pins the fork's
// change-only propagation (_propagate_vision_settings_to_unparsed_documents)
// with Go's progress convention: a document without chunks whose progress is
// 0 (never run, reset) or -1 (failed, stopped) gets the changed keys; one
// that completed (progress 1) or has chunks keeps its snapshot; one already
// holding the value is not rewritten; one without a fork row is left alone
// (its runs read the dataset config). A document with an active ingestion
// task refuses the whole change (TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect).
func TestUpdateForkDatasetVisionPropagatesToUnparsedDocuments(t *testing.T) {
	svc, db, _ := visionFixture(t, visionStored(t, map[string]any{"vision_page_dpi": json.Number("150")}), 0, nil)
	docs := []struct {
		id       string
		chunks   int64
		progress float64
		row      string
		want     string
	}{
		{"d-new", 0, 0, `{"vision_page_dpi":150,"keep":1}`, `{"keep":1,"vision_page_dpi":200}`},
		{"d-failed", 0, -1, `{"vision_page_dpi":150}`, `{"vision_page_dpi":200}`},
		{"d-done-empty", 0, 1, `{"vision_page_dpi":150}`, `{"vision_page_dpi":150}`},
		{"d-parsed", 3, 1, `{"vision_page_dpi":150}`, `{"vision_page_dpi":150}`},
		{"d-chunks-failed", 3, -1, `{"vision_page_dpi":150}`, `{"vision_page_dpi":150}`},
		{"d-same", 0, 0, `{"vision_page_dpi":200,"x":"y"}`, `{"vision_page_dpi":200,"x":"y"}`},
		{"d-norow", 0, 0, "", ""},
	}
	for _, d := range docs {
		name := d.id + ".pdf"
		if err := db.Create(&entity.Document{ID: d.id, KbID: "kb-f", ParserID: "general", Name: &name, Type: "pdf", Suffix: "pdf",
			CreatedBy: "tenant-1", ChunkNum: d.chunks, Progress: d.progress, ParserConfig: entity.JSONMap{}}).Error; err != nil {
			t.Fatal(err)
		}
		if d.row != "" {
			if err := db.Exec("INSERT INTO fork_document_config (doc_id, kb_id, parser_config) VALUES (?, ?, ?)", d.id, "kb-f", d.row).Error; err != nil {
				t.Fatal(err)
			}
		}
	}
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":{"vision_page_dpi":200}}`, `{}`)}})
	if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`)); err != nil {
		t.Fatal(err)
	}
	for _, d := range docs {
		var texts []string
		if err := db.Table("fork_document_config").Where("doc_id = ?", d.id).Pluck("parser_config", &texts).Error; err != nil {
			t.Fatal(err)
		}
		got := ""
		if len(texts) == 1 {
			got = texts[0]
		}
		if got != d.want {
			t.Fatalf("%s: row %q, want %q", d.id, got, d.want)
		}
	}
	if visionState(t).Generation != 1 {
		t.Fatal("generation not bumped")
	}
}

// TestUpdateForkDatasetVisionPropagationFailureRefuses pins the lab's
// all-or-nothing propagation (the fork logs and keeps the saved config): a
// document row that cannot be read fails the whole update, so neither the
// config nor the record and generation are stored.
func TestUpdateForkDatasetVisionPropagationFailureRefuses(t *testing.T) {
	svc, db, _ := visionFixture(t, visionStored(t, map[string]any{"vision_page_dpi": json.Number("150")}), 0, nil)
	name := "bad.pdf"
	if err := db.Create(&entity.Document{ID: "d-bad", KbID: "kb-f", ParserID: "general", Name: &name, Type: "pdf", Suffix: "pdf",
		CreatedBy: "tenant-1", ParserConfig: entity.JSONMap{}}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("INSERT INTO fork_document_config (doc_id, kb_id, parser_config) VALUES (?, ?, ?)", "d-bad", "kb-f", `"not an object"`).Error; err != nil {
		t.Fatal(err)
	}
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":{"vision_page_dpi":200}}`, `{}`)}})
	before := forkProfileText(t, "kb-f")
	_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`))
	if r := routeError(t, err); !strings.Contains(r.Message, "could not be propagated") {
		t.Fatalf("answer = %+v", r)
	}
	if forkProfileText(t, "kb-f") != before || visionState(t).Generation != 0 {
		t.Fatal("a failed propagation stored the update")
	}
}

// The route's lock is the tenant's slotted index lock with the short wait
// (rebase invariant L26); the route holds it exclusive.
func TestForkSettingsLockIsTheTenantSlotLock(t *testing.T) {
	lock := forkSettingsLock("t1")
	if lock.Key != "forkindex_ragflow_t1" || lock.Wait != forkrun.SettingsLockWait || lock.TTL != forkSettingsLockTTL ||
		lock.RenewEvery != forkSettingsLockRenew || lock.Locks == nil {
		t.Fatalf("settings lock = %+v", lock)
	}
}
