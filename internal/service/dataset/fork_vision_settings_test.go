package dataset

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"maps"
	"net/http"
	"net/http/httptest"
	"reflect"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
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

// visionFakes journal the tenant lock and the vision store's counts, each
// with the settings generation the database holds at that moment (the plan
// runs before the config transaction). The route counts concurrently; the
// fake answers the legacy count only after the current one, so the journal
// has one order (B16 pins the concurrency with its own store).
type visionFakes struct {
	mu      sync.Mutex
	journal []string
	// points are the counts: the current collection's under its name, the
	// legacy collection's by dataset under "<collection> kb=<dataset id>".
	points map[string]int
	// fail keys are the journal targets ("count <collection>[ kb=<id>]").
	fail map[string]error
	busy bool
	// busySlot is a key of the slotted tenant lock that another holder has.
	busySlot string
	tenants  []string
	// beforeCount runs inside the plan's first count (a concurrent writer
	// between the plan and the second pass); onAcquire runs when the lock is
	// taken.
	beforeCount func()
	onAcquire   func()
	// onRelease runs when the lock is released.
	onRelease func()
	// currentDone and currentFailed order the legacy count after the
	// current one.
	currentDone, currentFailed bool

	// The converge's side (P-RC267 U8 R10, Q7), journalled in converge with
	// the settings generation and kb-f's vision generation at that moment.
	// collections holds a vision collection's quantization state by name; a
	// missing name is absent (the default: the converge ends CONVERGED with
	// no write). writes are the writes the row expects ("<collection>
	// <mode>"): any other write fails the test through t. A scripted write
	// sets the collection's state unless stuck. readErr fails every read;
	// beforeRead runs before each read, and its error is the read's.
	converge    []string
	collections map[string]string
	writes      []string
	stuck       bool
	readErr     error
	beforeRead  func(ctx context.Context) error
	t           *testing.T
}

func (f *visionFakes) noteConverge(entry string) {
	gen := f.generation()
	var vision []int32
	_ = dao.DB.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-f").Pluck("vision_generation", &vision).Error
	vg := int32(-1)
	if len(vision) == 1 {
		vg = vision[0]
	}
	f.mu.Lock()
	defer f.mu.Unlock()
	f.converge = append(f.converge, fmt.Sprintf("%s gen=%d vg=%d", entry, gen, vg))
}

func (f *visionFakes) convergeJournal() []string {
	f.mu.Lock()
	defer f.mu.Unlock()
	return slices.Clone(f.converge)
}

func (f *visionFakes) VisionQuantizationState(ctx context.Context, collection string) (string, bool, error) {
	if f.beforeRead != nil {
		if err := f.beforeRead(ctx); err != nil {
			f.noteConverge("read " + collection)
			return "", false, err
		}
	}
	f.noteConverge("read " + collection)
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.readErr != nil {
		return "", false, f.readErr
	}
	state, exists := f.collections[collection]
	return state, exists, nil
}

func (f *visionFakes) SetVisionQuantization(_ context.Context, collection, mode string) error {
	f.noteConverge("write " + collection + " " + mode)
	f.mu.Lock()
	defer f.mu.Unlock()
	if !slices.Contains(f.writes, collection+" "+mode) {
		f.t.Errorf("a converge write that no row scripted: %s %s", collection, mode)
		return errors.New("unscripted converge write")
	}
	if !f.stuck {
		f.collections[collection] = mode
	}
	return nil
}

// countOnlyConverge is the converge's side of a store that only counts:
// every vision collection is absent, and a write fails the test (Q7).
type countOnlyConverge struct{ t *testing.T }

func (countOnlyConverge) VisionQuantizationState(context.Context, string) (string, bool, error) {
	return "", false, nil
}

func (c countOnlyConverge) SetVisionQuantization(_ context.Context, collection, mode string) error {
	c.t.Errorf("a converge write that no row scripted: %s %s", collection, mode)
	return errors.New("unscripted converge write")
}

func (f *visionFakes) generation() int64 {
	g, err := dao.NewForkProfileDAO().SettingsGeneration(context.Background(), dao.DB, "kb-f")
	if err != nil {
		return -1
	}
	return g
}

func (f *visionFakes) note(entry string) {
	gen := f.generation()
	f.mu.Lock()
	defer f.mu.Unlock()
	f.journal = append(f.journal, fmt.Sprintf("%s gen=%d", entry, gen))
}

func (f *visionFakes) CountVisionPoints(ctx context.Context, collection, datasetID string) (int, error) {
	target := "count " + collection
	if datasetID == "" {
		if hook := f.beforeCount; hook != nil {
			f.beforeCount = nil
			hook()
		}
	} else {
		target += " kb=" + datasetID
		for {
			f.mu.Lock()
			done, failed := f.currentDone, f.currentFailed
			f.mu.Unlock()
			if failed {
				return 0, errors.New("abandoned after the current count failed")
			}
			if done {
				break
			}
			select {
			case <-ctx.Done():
				return 0, ctx.Err()
			case <-time.After(time.Millisecond):
			}
		}
	}
	f.note(target)
	f.mu.Lock()
	defer f.mu.Unlock()
	err := f.fail[target]
	if datasetID == "" {
		f.currentDone, f.currentFailed = true, err != nil
	}
	if err != nil {
		return 0, err
	}
	return f.points[strings.TrimPrefix(target, "count ")], nil
}

type fakeSettingsLock struct{ f *visionFakes }

func (l fakeSettingsLock) AcquireWithin(context.Context) (bool, error) {
	l.f.note("lock")
	if l.f.onAcquire != nil && !l.f.busy {
		l.f.onAcquire()
	}
	return !l.f.busy, nil
}
func (l fakeSettingsLock) Renew(context.Context) bool { return true }
func (l fakeSettingsLock) Release(context.Context) bool {
	l.f.note("unlock")
	if l.f.onRelease != nil {
		l.f.onRelease()
	}
	return true
}

// visionFixture is a fork dataset with the stored config, chunk count and
// vision record, and the fakes installed: the vision store, the tenant
// lock, and a vision resolver answering tm-1.
func visionFixture(t *testing.T, stored string, chunks int64, record map[string]string) (*DatasetService, *gorm.DB, *visionFakes) {
	t.Helper()
	svc, db := forkUpdateFixture(t, stored, chunks)
	if record != nil {
		if err := dao.NewForkProfileDAO().SetVisionSettings(t.Context(), db, "kb-f", record); err != nil {
			t.Fatal(err)
		}
	}
	fakes := installVisionFakes(t)
	previousModel := forkVisionModelID
	t.Cleanup(func() { forkVisionModelID = previousModel })
	forkVisionModelID = func(context.Context, string, string) (string, error) { return "tm-1", nil }
	return svc, db, fakes
}

// installVisionFakes replaces the vision store and the tenant lock with
// journalling fakes, and drains the converges before they are restored
// (P-RC267 U8 §7 F3). A test that blocks a converge releases it in a
// cleanup registered after this one, so the release runs first.
func installVisionFakes(t *testing.T) *visionFakes {
	t.Helper()
	fakes := &visionFakes{points: map[string]int{}, fail: map[string]error{}, collections: map[string]string{}, t: t}
	previousStore, previousLock := forkVisionStoreOf, forkSettingsLock
	t.Cleanup(func() { forkVisionStoreOf, forkSettingsLock = previousStore, previousLock })
	drainForkVisionConverges(t)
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

// countJournal is the journal of a plan that counts: the lock, the current
// generation's collection whole, the legacy collection by kb-f, and the
// unlock at the given settings generation.
func countJournal(current, unlockGen string) []string {
	return []string{"lock gen=0", "count " + current + " gen=0", "count " + legacyVision + " kb=kb-f gen=0", "unlock gen=" + unlockGen}
}

// stepZeroJournal is the journal of a saved change whose plan reads nothing.
var stepZeroJournal = []string{"lock gen=0", "unlock gen=1"}

func currentPoints(n int) map[string]int { return map[string]int{perDatasetVision: n} }
func legacyPoints(n int) map[string]int  { return map[string]int{legacyVision + " kb=kb-f": n} }

// TestVisionFixtureRecordIsTheRunsSnapshot pins the fixtures: the record the
// tests start from is what the run computes from the stored config.
func TestVisionFixtureRecordIsTheRunsSnapshot(t *testing.T) {
	config, _ := forksettings.DecodeConfig([]byte(visionStored(t, nil)))
	if enabled, refused, settings := forksettings.VisionAdmission(config); !enabled || refused != nil || !maps.Equal(settings, visionRecord(nil)) {
		t.Fatalf("admission = %v %v %v", enabled, refused, settings)
	}
}

// TestUpdateForkDatasetVisionDecision pins the route's decision (P-RC267 U7
// R3; cells B1, B2, B4, B7, B9, B10, B11): under the tenant lock (the
// dataset's tenant), a change of no V7 input, or an inert one, reads nothing
// and keeps the record (step 0); any other change counts the current
// generation's collection whole and the legacy one by kb_id, then bumps on
// an empty current generation (vision_generation + 1, the record cleared) or
// goes on in place (the record is the change's settings; kept while vision
// is off after the change). Every save stores the config and the settings
// generation + 1.
func TestUpdateForkDatasetVisionDecision(t *testing.T) {
	const (
		bump = iota + 1
		inPlace
		keep
	)
	sparseOff := map[string]any{"vision_sparse_mode": "off", "vision_sparse_model_id": nil}
	sparseOffRecord := visionRecord(map[string]string{"vision_sparse_mode": "off", "vision_sparse_model_id": ""})
	sparseOn := `{"vision_sparse_mode":"sentence_transformers","vision_sparse_model_id":"` + forksettings.SPLADEModel + `"}`
	bumped := countJournal(perDatasetVision, "1")
	for name, c := range map[string]struct {
		stored  map[string]any
		chunks  int64
		before  map[string]string
		points  map[string]int
		body    string
		journal []string
		outcome int
		// after, when set, is the stored keys to check instead of the body's.
		after map[string]any
		// quant, when set, is the in-place record's vision_quantization.
		quant string
		// collections and writes script the converge (visionFakes);
		// converge, when set, is its journal.
		collections map[string]string
		writes      []string
		converge    []string
	}{
		// P-RC267 U8 Binding 5 (e1, e2, e6): a null or absent quantization
		// is admitted and reads none.
		"e1: quantization set to null through ext over int8 with points": {stored: map[string]any{"vision_quantization": "int8"},
			chunks: 5, before: visionRecord(map[string]string{"vision_quantization": "int8"}), points: currentPoints(3),
			body: `{"ext":{"vision_quantization":null}}`, journal: bumped, outcome: inPlace,
			after: map[string]any{"vision_quantization": nil}, quant: "none",
			// The converge writes none over the int8 collection.
			collections: map[string]string{perDatasetVision: "int8"}, writes: []string{perDatasetVision + " none"},
			converge: []string{"read " + perDatasetVision + " gen=1 vg=0", "write " + perDatasetVision + " none gen=1 vg=0",
				"read " + perDatasetVision + " gen=1 vg=0"}},
		"e2: stored null quantization and tenant id, a vision-key save": {stored: map[string]any{"vision_quantization": nil,
			"tenant_vision_retrieval_id": nil}, body: `{"vision_topk":7}`, journal: stepZeroJournal, outcome: keep},
		"e6: absent quantization, stored and sent, a stages change with points": {stored: map[string]any{"vision_quantization": absentKey,
			"vision_search_stages": 3}, chunks: 5, points: currentPoints(4), body: `{"vision_search_stages":2}`, journal: bumped,
			outcome: inPlace, after: map[string]any{"vision_search_stages": 2, "vision_quantization": absentKey}, quant: "none"},
		// B2: step 0.
		"F13 rewrite alone over a stored null quantization": {stored: map[string]any{"vision_quantization": nil, "tenant_vision_retrieval_id": nil},
			chunks: 5, before: visionRecord(map[string]string{"vision_quantization": "int8"}), points: currentPoints(3),
			body: `{"chunk_token_num":64}`, journal: stepZeroJournal, outcome: keep},
		"vision off over an unrecorded collection": {stored: map[string]any{"enable_vision_rag": false}, chunks: 5, before: map[string]string{},
			points: currentPoints(3), body: `{"vision_topk":7}`, journal: stepZeroJournal, outcome: keep},
		"adaptive scope":     {chunks: 5, points: currentPoints(3), body: `{"vision_adaptive_scope":true}`, journal: stepZeroJournal, outcome: keep},
		"retrieval-only key": {points: currentPoints(3), body: `{"vision_topk":7}`, journal: stepZeroJournal, outcome: keep},
		// B10: an inert change reads nothing; an off/off model change reads.
		"inert: vision off, quantization": {stored: map[string]any{"enable_vision_rag": false}, chunks: 5, points: currentPoints(3),
			body: `{"vision_quantization":"int8"}`, journal: stepZeroJournal, outcome: keep},
		"inert: vision off, stages": {stored: map[string]any{"enable_vision_rag": false, "vision_search_stages": 2}, chunks: 5,
			points: currentPoints(3), body: `{"vision_search_stages":3}`, journal: stepZeroJournal, outcome: keep},
		"vision off, a model change on an empty generation": {stored: map[string]any{"enable_vision_rag": false}, chunks: 5,
			body: `{"vision_retrieval_id":"other@runtime@HuggingFace"}`, journal: bumped, outcome: bump},
		// B1: each V7 input on 0 current points bumps.
		"enable on to off": {body: `{"enable_vision_rag":false}`, journal: bumped, outcome: bump},
		"enable off to on": {stored: map[string]any{"enable_vision_rag": false}, body: `{"enable_vision_rag":true}`, journal: bumped, outcome: bump},
		"model":            {body: `{"vision_retrieval_id":"other@runtime@HuggingFace"}`, journal: bumped, outcome: bump},
		"quantization":     {chunks: 5, body: `{"vision_quantization":"binary"}`, journal: bumped, outcome: bump},
		"sparse mode":      {chunks: 5, body: `{"vision_sparse_mode":"off"}`, journal: bumped, outcome: bump},
		"sparse model": {stored: sparseOff, before: sparseOffRecord, chunks: 5, body: `{"vision_sparse_model_id":"x/y"}`,
			journal: bumped, outcome: bump},
		"stages 2 to 3": {stored: map[string]any{"vision_search_stages": 2}, chunks: 5, body: `{"vision_search_stages":3}`,
			journal: bumped, outcome: bump},
		"stages 3 to 2": {stored: map[string]any{"vision_search_stages": 3}, chunks: 5, body: `{"vision_search_stages":2}`,
			journal: bumped, outcome: bump},
		// B4: legacy points without current points: what the model and S2
		// rules let through bumps.
		"quantization over legacy points": {chunks: 5, points: legacyPoints(4), body: `{"vision_quantization":"int8"}`, journal: bumped, outcome: bump},
		"stages over legacy points": {stored: map[string]any{"vision_search_stages": 2}, chunks: 5, points: legacyPoints(4),
			body: `{"vision_search_stages":3}`, journal: bumped, outcome: bump},
		"enable off over legacy points": {points: legacyPoints(4), body: `{"enable_vision_rag":false}`, journal: bumped, outcome: bump},
		"sparse from off over legacy points": {stored: sparseOff, before: sparseOffRecord, chunks: 5, points: legacyPoints(4), body: sparseOn,
			journal: bumped, outcome: bump},
		// B9 decoy: another dataset's legacy points are not this dataset's.
		"another dataset's legacy points": {points: map[string]int{legacyVision + " kb=kb-other": 5},
			body: `{"vision_retrieval_id":"other@runtime@HuggingFace"}`, journal: bumped, outcome: bump},
		// B7, B11: in place with current points.
		"sparse off to on with points": {stored: sparseOff, before: sparseOffRecord, chunks: 5, points: currentPoints(3), body: sparseOn,
			journal: bumped, outcome: inPlace},
		"quantization with points": {chunks: 5, points: currentPoints(2), body: `{"vision_quantization":"int8"}`, journal: bumped, outcome: inPlace},
		"stages 3 to 2 with points": {stored: map[string]any{"vision_search_stages": 3}, chunks: 5, points: currentPoints(4),
			body: `{"vision_search_stages":2}`, journal: bumped, outcome: inPlace},
		"vision off with points keeps the record": {points: currentPoints(2), body: `{"enable_vision_rag":false}`, journal: bumped, outcome: keep},
	} {
		t.Run(name, func(t *testing.T) {
			before := c.before
			if before == nil {
				before = visionRecord(nil)
			}
			svc, db, fakes := visionFixture(t, visionStored(t, c.stored), c.chunks, before)
			maps.Copy(fakes.points, c.points)
			maps.Copy(fakes.collections, c.collections)
			fakes.writes = c.writes
			useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":`+c.body+`}`, `{}`)}})
			if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`)); err != nil {
				t.Fatalf("PUT = %v", err)
			}
			if !reflect.DeepEqual(fakes.journal, c.journal) {
				t.Fatalf("journal =\n%s\nwant\n%s", strings.Join(fakes.journal, "\n"), strings.Join(c.journal, "\n"))
			}
			if got := fakes.convergeJournal(); c.converge != nil && !slices.Equal(got, c.converge) {
				t.Fatalf("converge journal =\n%s\nwant\n%s", strings.Join(got, "\n"), strings.Join(c.converge, "\n"))
			}
			if !reflect.DeepEqual(fakes.tenants, []string{"tenant-1"}) {
				t.Fatalf("lock tenants = %v", fakes.tenants)
			}
			state := visionState(t)
			wantVision := int32(0)
			switch c.outcome {
			case bump:
				wantVision = 1
				if state.Record != nil {
					t.Fatalf("record after a bump = %v, want none", state.Record)
				}
			case inPlace:
				stored, _ := forksettings.DecodeConfig([]byte(forkProfileText(t, "kb-f")))
				_, _, settings := forksettings.VisionAdmission(stored)
				if settings == nil || !maps.Equal(state.Record, settings) {
					t.Fatalf("record = %v, want the change's settings %v", state.Record, settings)
				}
				if c.quant != "" && state.Record["vision_quantization"] != c.quant {
					t.Fatalf("record quantization = %q, want %q", state.Record["vision_quantization"], c.quant)
				}
			case keep:
				if !maps.Equal(state.Record, before) {
					t.Fatalf("record = %v, want it kept (%v)", state.Record, before)
				}
			}
			if state.Generation != 1 {
				t.Fatalf("settings generation = %d, want 1", state.Generation)
			}
			if got := kbRow(t, db, "kb-f").VisionGeneration; got != wantVision {
				t.Fatalf("vision generation = %d, want %d", got, wantVision)
			}
			body := c.after
			if body == nil {
				_ = json.Unmarshal([]byte(c.body), &body)
			}
			// absentKey: the key is not stored; any other value (null too):
			// the key is stored with that value.
			stored, err := forksettings.DecodeConfig([]byte(forkProfileText(t, "kb-f")))
			if err != nil {
				t.Fatal(err)
			}
			for key, want := range body {
				got, present := stored[key]
				if want == absentKey {
					if present {
						t.Fatalf("stored %s = %v, want it absent", key, got)
					}
					continue
				}
				if !present || fmt.Sprint(got) != fmt.Sprint(want) {
					t.Fatalf("stored %s = %v (present %v), want %v", key, got, present, want)
				}
			}
		})
	}
}

// modelRefusal is the fork's point-count model refusal
// (_vision_change_decision), verbatim.
func modelRefusal(from, to string, points int) string {
	return fmt.Sprintf("Cannot change vision retrieval model from '%s' to '%s' while the dataset holds %d vision point(s). "+
		"Delete all documents first or create a new dataset.", from, to, points)
}

// sparseRefusal is the fork's S2 refusal (_vision_change_decision), verbatim.
func sparseRefusal(from, to string, points int) string {
	return fmt.Sprintf("Vision sparse settings cannot change from %s to %s while the dataset holds %d vision point(s): the stored "+
		"sparse vectors use the old vocabulary. Delete all documents first or create a new dataset.", from, to, points)
}

const spladePair = "('sentence_transformers', 'naver/splade-v3-distilbert')"

// TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect pins "all refusals
// before any side effect": an ordinary refusal of the update answers before
// the tenant lock and the store; the lab's refusals (B14 an active
// ingestion task, before the lock and created while waiting for it;
// settings the vision run refuses; a null run key; a busy lock), the
// decision's refusals (B3, B5's point rule, B6, B10: the model and S2 rules
// on the dataset's current plus legacy points, on the full id), the record
// refusals of an in-place change, a failing count (B16) and the generation
// limit write nothing: no config, record, settings or vision generation.
func TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect(t *testing.T) {
	maxName, err := qdrant.VisionName("tenant-1", "kb-f", qdrant.MaxVisionGeneration)
	if err != nil {
		t.Fatal(err)
	}
	refused := countJournal(perDatasetVision, "0")
	for name, c := range map[string]struct {
		body    string
		chunks  int64
		record  map[string]string
		points  map[string]int
		setup   func(t *testing.T, db *gorm.DB, f *visionFakes)
		message string
		// exact: message is the whole answer.
		exact   bool
		journal []string
		stored  map[string]any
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
		"ingestion task created before the lock": {body: `{"parser_config":{"vision_quantization":"int8"}}`,
			setup: func(t *testing.T, db *gorm.DB, f *visionFakes) {
				f.onAcquire = func() {
					if err := db.Create(&entity.IngestionTask{ID: "it-2", UserID: "tenant-1", DocumentID: "doc-2", DatasetID: "kb-f", Status: common.CREATED}).Error; err != nil {
						t.Fatal(err)
					}
				}
			},
			message: "fork_vision_settings_running", journal: []string{"lock gen=0", "unlock gen=0"}},
		"null enable flag": {body: `{"parser_config":{"enable_vision_rag":null}}`, message: "enable_vision_rag is null or unset"},
		// P-RC267 U8 e3: a null quantization next to a null run key is not
		// named; the run keys alone are.
		"null enable flag over a null quantization": {body: `{"parser_config":{"vision_topk":7}}`,
			stored:  map[string]any{"enable_vision_rag": nil, "vision_quantization": nil},
			message: fmt.Sprintf(refusalVisionUnset, "enable_vision_rag"), exact: true},
		"null adaptive scope": {body: `{"parser_config":{"ext":{"vision_adaptive_scope":null}}}`, stored: map[string]any{"vision_adaptive_scope": false},
			message: "vision_adaptive_scope is null or unset"},
		"name taken while waiting for the lock": {body: `{"name":"later","parser_config":{"vision_quantization":"int8"}}`, chunks: 5,
			setup: func(t *testing.T, db *gorm.DB, f *visionFakes) {
				f.onAcquire = func() {
					if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-o").Update("name", "later").Error; err != nil {
						t.Fatal(err)
					}
				}
			},
			message: "Dataset name 'later' already exists", journal: []string{"lock gen=0", "unlock gen=0"}},
		"stored null sparse mode, a sparse model change (review_f_f_fix2 F1)": {body: `{"parser_config":{"vision_sparse_model_id":"other/model"}}`,
			chunks: 5, stored: map[string]any{"vision_sparse_mode": nil},
			setup: func(t *testing.T, db *gorm.DB, _ *visionFakes) {
				if err := db.Exec("INSERT INTO fork_document_config (doc_id, kb_id, parser_config) VALUES (?, ?, ?)", "d-st", "kb-f",
					`{"vision_sparse_mode":"sentence_transformers"}`).Error; err != nil {
					t.Fatal(err)
				}
			},
			message: "vision_sparse_mode is null or unset"},
		"unset dataset flag with a document that enables vision": {body: `{"parser_config":{"vision_quantization":"binary"}}`,
			chunks: 5, stored: map[string]any{"enable_vision_rag": nil},
			setup: func(t *testing.T, db *gorm.DB, _ *visionFakes) {
				if err := db.Exec("INSERT INTO fork_document_config (doc_id, kb_id, parser_config) VALUES (?, ?, ?)", "d-on", "kb-f",
					`{"enable_vision_rag":true}`).Error; err != nil {
					t.Fatal(err)
				}
			},
			message: "enable_vision_rag is null or unset"},
		"null dataset flag, a caller-sent tenant id": {body: `{"parser_config":{"tenant_vision_retrieval_id":"x"}}`,
			stored: map[string]any{"enable_vision_rag": nil}, message: "enable_vision_rag is null or unset"},
		"absent adaptive scope (a default-created dataset)": {body: `{"parser_config":{"vision_topk":7}}`,
			stored: map[string]any{"vision_adaptive_scope": absentKey}, message: "vision_adaptive_scope is null or unset"},
		"lock busy": {body: `{"parser_config":{"vision_quantization":"int8"}}`,
			setup:   func(_ *testing.T, _ *gorm.DB, f *visionFakes) { f.busy = true },
			message: "fork_vision_settings_busy", journal: []string{"lock gen=0"}},
		// Rebase invariant L26: the route holds every slot, so a shared index
		// call on a slot above 0 refuses it too, and slot 0 is released again.
		"a shared index call holds slot 2": {body: `{"parser_config":{"vision_quantization":"int8"}}`,
			setup:   func(_ *testing.T, _ *gorm.DB, f *visionFakes) { f.busySlot = "forkindex_t#2" },
			message: "fork_vision_settings_busy", journal: []string{"lock gen=0", "unlock gen=0"}},
		// B5's point rule and B3: the model rule counts current and legacy
		// points and compares full ids, whatever the chunk count.
		"points with a zero chunk count": {body: `{"parser_config":{"vision_retrieval_id":"other@runtime@HuggingFace"}}`,
			points: currentPoints(1), message: modelRefusal(visionRef, "other@runtime@HuggingFace", 1), exact: true, journal: refused},
		"a provider part change with points": {body: `{"parser_config":{"vision_retrieval_id":"jina@runtime@Other"}}`,
			points: currentPoints(1), message: modelRefusal(visionRef, "jina@runtime@Other", 1), exact: true, journal: refused},
		"legacy points refuse a model change": {body: `{"parser_config":{"vision_retrieval_id":"other@runtime@HuggingFace"}}`,
			points: legacyPoints(2), message: modelRefusal(visionRef, "other@runtime@HuggingFace", 2), exact: true, journal: refused},
		"current and legacy points add up": {body: `{"parser_config":{"vision_retrieval_id":"other@runtime@HuggingFace"}}`,
			points: map[string]int{perDatasetVision: 3, legacyVision + " kb=kb-f": 2}, message: modelRefusal(visionRef, "other@runtime@HuggingFace", 5),
			exact: true, journal: refused},
		// B10: an off/off model change is not inert.
		"vision off, a model change with points": {body: `{"parser_config":{"vision_retrieval_id":"other@runtime@HuggingFace"}}`, chunks: 5,
			stored: map[string]any{"enable_vision_rag": false}, points: currentPoints(2),
			message: modelRefusal(visionRef, "other@runtime@HuggingFace", 2), exact: true, journal: refused},
		// B6 and B3: S2, with the tuple repr.
		"sparse off with points": {body: `{"parser_config":{"vision_sparse_mode":"off"}}`, chunks: 5, points: currentPoints(4),
			message: sparseRefusal(spladePair, "('off', 'naver/splade-v3-distilbert')", 4), exact: true, journal: refused},
		"legacy points refuse a sparse change": {body: `{"parser_config":{"vision_sparse_mode":"off"}}`, chunks: 5, points: legacyPoints(2),
			message: sparseRefusal(spladePair, "('off', 'naver/splade-v3-distilbert')", 2), exact: true, journal: refused},
		// Vision off: the run's admission refuses an unknown sparse model
		// while vision is on.
		"a sparse model change with points, vision off": {body: `{"parser_config":{"vision_sparse_model_id":"other/model"}}`, chunks: 5,
			stored: map[string]any{"enable_vision_rag": false}, points: currentPoints(4),
			message: sparseRefusal(spladePair, "('sentence_transformers', 'other/model')", 4), exact: true, journal: refused},
		// The record refusals of an in-place change.
		"unrecorded collection": {body: `{"parser_config":{"vision_quantization":"int8"}}`, chunks: 5, record: map[string]string{},
			points: currentPoints(1), message: "fork_vision_settings_unrecorded", journal: refused},
		"collection of another model": {body: `{"parser_config":{"vision_quantization":"int8"}}`, chunks: 5,
			record: visionRecord(map[string]string{"vision_retrieval_id": "older@runtime@HuggingFace"}), points: currentPoints(1),
			message: "the dataset's recorded vision settings name 'older@runtime@HuggingFace' but its config names '" + visionRef +
				"', and its vision collection holds points (lab refusal fork_vision_settings_model)", exact: true, journal: refused},
		"a record of another provider": {body: `{"parser_config":{"vision_quantization":"int8"}}`, chunks: 5,
			record: visionRecord(map[string]string{"vision_retrieval_id": "jina@runtime@Other"}), points: currentPoints(1),
			message: "fork_vision_settings_model", journal: refused},
		// B16: a failing count refuses with the fork's text.
		"the current count fails": {body: `{"parser_config":{"vision_quantization":"int8"}}`, chunks: 5,
			setup: func(_ *testing.T, _ *gorm.DB, f *visionFakes) {
				f.fail["count "+perDatasetVision] = errors.New("qdrant 500")
			},
			message: "Vision settings were not applied: the dataset's vision collections could not be read (qdrant 500).", exact: true,
			journal: []string{"lock gen=0", "count " + perDatasetVision + " gen=0", "unlock gen=0"}},
		"the legacy count fails": {body: `{"parser_config":{"vision_quantization":"int8"}}`, chunks: 5,
			setup: func(_ *testing.T, _ *gorm.DB, f *visionFakes) {
				f.fail["count "+legacyVision+" kb=kb-f"] = errors.New("qdrant 500")
			},
			message: "Vision settings were not applied: the dataset's vision collections could not be read (qdrant 500).", exact: true,
			journal: refused},
		"the generation at its maximum": {body: `{"parser_config":{"vision_quantization":"int8"}}`, chunks: 5,
			setup: func(t *testing.T, db *gorm.DB, _ *visionFakes) {
				if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-f").Update("vision_generation", qdrant.MaxVisionGeneration).Error; err != nil {
					t.Fatal(err)
				}
			},
			message: fmt.Sprintf("the dataset's vision generation cannot advance past %d (lab refusal fork_vision_generation_limit)", qdrant.MaxVisionGeneration),
			exact:   true, journal: countJournal(maxName, "0")},
	} {
		t.Run(name, func(t *testing.T) {
			record := c.record
			if record == nil {
				record = visionRecord(nil)
			}
			svc, db, fakes := visionFixture(t, visionStored(t, c.stored), c.chunks, record)
			maps.Copy(fakes.points, c.points)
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
			r := routeError(t, err)
			if r.Code != common.CodeDataError || !strings.Contains(r.Message, c.message) || (c.exact && r.Message != c.message) {
				t.Fatalf("answer = %+v; want %q", r, c.message)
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
// write between the plan and the locked transaction refuses the change by
// name and the concurrent write stays. The writes: a config that changes the
// merged side, one that changes only the stored side (B22: equal compares
// the old inputs), and a vision generation that moved (B12 over a planned
// bump, whose compare-and-set also fails; B12b over an in-place plan, where
// the locked-generation compare is the only guard).
func TestUpdateForkDatasetVisionReplansUnderTheLock(t *testing.T) {
	for name, c := range map[string]struct {
		points map[string]int
		body   string
		// concurrent is the stored config's overrides the writer stores; nil
		// stores none.
		concurrent map[string]any
		// moveGeneration: the writer moves vision_generation to 1.
		moveGeneration bool
	}{
		"the merged side changes": {body: `{"vision_sparse_mode":"off"}`, concurrent: map[string]any{"vision_quantization": "binary"}},
		// The body overrides the stored mode, so the merged config is the
		// same: only the old inputs differ.
		"B22: only the stored side changes":              {body: `{"vision_sparse_mode":"off"}`, concurrent: map[string]any{"vision_sparse_mode": "bm25"}},
		"B12: a planned bump over a moved generation":    {body: `{"vision_quantization":"int8"}`, moveGeneration: true},
		"B12b: an in-place plan over a moved generation": {body: `{"vision_quantization":"int8"}`, points: currentPoints(2), moveGeneration: true},
	} {
		t.Run(name, func(t *testing.T) {
			svc, db, fakes := visionFixture(t, visionStored(t, nil), 5, visionRecord(nil))
			maps.Copy(fakes.points, c.points)
			want := forkProfileText(t, "kb-f")
			if c.concurrent != nil {
				want = visionStored(t, c.concurrent)
			}
			fakes.beforeCount = func() {
				if c.concurrent != nil {
					if err := db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", want, "kb-f").Error; err != nil {
						t.Error(err)
					}
				}
				if c.moveGeneration {
					if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-f").UpdateColumn("vision_generation", 1).Error; err != nil {
						t.Error(err)
					}
				}
			}
			useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":`+c.body+`}`, `{}`)}})
			_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`))
			if r := routeError(t, err); r.Message != refusalVisionConcurrent {
				t.Fatalf("answer = %+v", r)
			}
			if forkProfileText(t, "kb-f") != want {
				t.Fatal("the refused change overwrote the config")
			}
			if state := visionState(t); state.Generation != 0 || !maps.Equal(state.Record, visionRecord(nil)) {
				t.Fatalf("state = %+v", state)
			}
			wantVision := int32(0)
			if c.moveGeneration {
				wantVision = 1
			}
			if got := kbRow(t, db, "kb-f").VisionGeneration; got != wantVision {
				t.Fatalf("vision generation = %d, want %d", got, wantVision)
			}
		})
	}
}

// TestUpdateForkDatasetVisionBumpRollsBackWithTheSave pins B15 (binding 7):
// a planned bump whose propagation then fails leaves both generations, the
// config and the record unchanged.
func TestUpdateForkDatasetVisionBumpRollsBackWithTheSave(t *testing.T) {
	svc, db, fakes := visionFixture(t, visionStored(t, nil), 0, visionRecord(nil))
	name := "bad.pdf"
	if err := db.Create(&entity.Document{ID: "d-bad", KbID: "kb-f", ParserID: "general", Name: &name, Type: "pdf", Suffix: "pdf",
		CreatedBy: "tenant-1", ParserConfig: entity.JSONMap{}}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("INSERT INTO fork_document_config (doc_id, kb_id, parser_config) VALUES (?, ?, ?)", "d-bad", "kb-f", `"not an object"`).Error; err != nil {
		t.Fatal(err)
	}
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":{"vision_quantization":"int8"}}`, `{}`)}})
	before := forkProfileText(t, "kb-f")
	_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`))
	if r := routeError(t, err); !strings.Contains(r.Message, "could not be propagated") {
		t.Fatalf("answer = %+v", r)
	}
	if !reflect.DeepEqual(fakes.journal, countJournal(perDatasetVision, "0")) {
		t.Fatalf("journal = %v, want the bump planned", fakes.journal)
	}
	if forkProfileText(t, "kb-f") != before || kbRow(t, db, "kb-f").VisionGeneration != 0 {
		t.Fatal("the failed save kept the config or the bump")
	}
	if state := visionState(t); state.Generation != 0 || !maps.Equal(state.Record, visionRecord(nil)) {
		t.Fatalf("state = %+v", state)
	}
}

// rendezvousStore answers a count only once both counts have started: a plan
// that counts one after the other waits for the deadline.
type rendezvousStore struct {
	countOnlyConverge
	mu   sync.Mutex
	seen int
	both chan struct{}
}

func (s *rendezvousStore) CountVisionPoints(ctx context.Context, _, _ string) (int, error) {
	s.mu.Lock()
	if s.seen++; s.seen == 2 {
		close(s.both)
	}
	s.mu.Unlock()
	select {
	case <-s.both:
		return 0, nil
	case <-ctx.Done():
		return 0, ctx.Err()
	}
}

// blockingStore answers no count before its context ends.
type blockingStore struct{ countOnlyConverge }

func (blockingStore) CountVisionPoints(ctx context.Context, _, _ string) (int, error) {
	<-ctx.Done()
	return 0, ctx.Err()
}

// TestUpdateForkDatasetVisionCountsUnderOneDeadline pins B16: the deadline
// is the fork's 10 s; the two counts run concurrently under it (a store
// whose counts each wait for the other answers within it), and a count past
// it refuses with the fork's text, nothing saved.
func TestUpdateForkDatasetVisionCountsUnderOneDeadline(t *testing.T) {
	if forkVisionCountDeadline != 10*time.Second {
		t.Fatalf("count deadline = %v, want the fork's 10 s", forkVisionCountDeadline)
	}
	previous := forkVisionCountDeadline
	t.Cleanup(func() { forkVisionCountDeadline = previous })
	forkVisionCountDeadline = 500 * time.Millisecond
	put := func(t *testing.T, store forkVisionStore) (*gorm.DB, error) {
		svc, db, _ := visionFixture(t, visionStored(t, nil), 5, visionRecord(nil))
		forkVisionStoreOf = func(engine.DocEngine) forkVisionStore { return store }
		useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":{"vision_quantization":"int8"}}`, `{}`)}})
		_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`))
		return db, err
	}
	t.Run("concurrent", func(t *testing.T) {
		db, err := put(t, &rendezvousStore{countOnlyConverge: countOnlyConverge{t}, both: make(chan struct{})})
		if err != nil {
			t.Fatalf("PUT = %v", err)
		}
		if kbRow(t, db, "kb-f").VisionGeneration != 1 {
			t.Fatal("no bump")
		}
	})
	t.Run("past the deadline", func(t *testing.T) {
		db, err := put(t, blockingStore{countOnlyConverge{t}})
		const want = "Vision settings were not applied: the dataset's vision collections could not be read within 0.5 s. Retry."
		if r := routeError(t, err); r.Message != want {
			t.Fatalf("answer = %q, want %q", r.Message, want)
		}
		if visionState(t).Generation != 0 || kbRow(t, db, "kb-f").VisionGeneration != 0 || storedKey(t, "vision_quantization") != "none" {
			t.Fatal("the refusal wrote")
		}
	})
}

// TestUpdateForkDatasetVisionCountsThenConverges pins B13 with the converge
// (P-RC267 U8 c13): through forkVisionStoreOf on a real *qdrant.Client, the
// plan sends only POST .../points/count (the current generation's collection
// whole and the legacy one by kb_id) and no write; after the commit the
// converge reads the committed generation's collection and writes only when
// it differs. A bump: counts, then GET of the new generation (404). In place:
// counts, GET, PATCH, GET. A refused model change: counts only.
func TestUpdateForkDatasetVisionCountsThenConverges(t *testing.T) {
	const tenant, kb = "0123456789abcdef0123456789abcdef", "fedcba9876543210fedcba9876543210"
	g0, err := qdrant.VisionName(tenant, kb, 0)
	if err != nil {
		t.Fatal(err)
	}
	g1, err := qdrant.VisionName(tenant, kb, 1)
	if err != nil {
		t.Fatal(err)
	}
	legacy := qdrant.LegacyVisionName(tenant)
	var mu sync.Mutex
	var requests []string
	points := map[string]int{}
	// modes are the collections that exist, by name, with their quantization.
	modes := map[string]string{}
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var body map[string]any
		_ = json.NewDecoder(r.Body).Decode(&body)
		name := strings.TrimPrefix(r.URL.Path, "/collections/")
		mu.Lock()
		defer mu.Unlock()
		switch r.Method {
		case http.MethodGet:
			requests = append(requests, "GET "+r.URL.Path)
			mode, ok := modes[name]
			if !ok {
				w.WriteHeader(http.StatusNotFound)
				_, _ = fmt.Fprint(w, `{"status":{"error":"Not found"}}`)
				return
			}
			vector := map[string]any{"size": 8, "distance": "Cosine", "multivector_config": map[string]any{"comparator": "max_sim"}}
			switch mode {
			case "int8":
				vector["quantization_config"], vector["on_disk"] = map[string]any{"scalar": map[string]any{"type": "int8", "always_ram": true}}, true
			case "binary":
				vector["quantization_config"], vector["on_disk"] = map[string]any{"binary": map[string]any{"always_ram": true}}, true
			}
			info, _ := json.Marshal(map[string]any{"status": "ok", "result": map[string]any{"config": map[string]any{"params": map[string]any{
				"vectors": map[string]any{qdrant.VisionDenseVector: vector, qdrant.VisionLateVector: vector}}}}})
			_, _ = w.Write(info)
		case http.MethodPatch:
			dense, _ := body["vectors"].(map[string]any)[qdrant.VisionDenseVector].(map[string]any)
			mode := "none"
			if quant, ok := dense["quantization_config"].(map[string]any); ok {
				if _, ok := quant["scalar"]; ok {
					mode = "int8"
				} else if _, ok := quant["binary"]; ok {
					mode = "binary"
				}
			}
			requests = append(requests, "PATCH "+r.URL.Path+" "+mode)
			modes[name] = mode
			_, _ = fmt.Fprint(w, `{"status":"ok","result":true}`)
		default:
			text, _ := json.Marshal(body)
			requests = append(requests, r.Method+" "+r.URL.Path+" "+string(text))
			_, _ = fmt.Fprintf(w, `{"status":"ok","result":{"count":%d}}`, points[r.URL.Path])
		}
	}))
	t.Cleanup(server.Close)
	client, err := qdrant.NewClient(server.URL, nil)
	if err != nil {
		t.Fatal(err)
	}

	db := setupDatasetUpdateTestDB(t)
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, kb, tenant, "Fork")
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", kb).Updates(map[string]any{"parser_id": "general", "chunk_num": 5}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: kb, Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", visionStored(t, nil), kb).Error; err != nil {
		t.Fatal(err)
	}
	profiles := dao.NewForkProfileDAO()
	if err := profiles.SetVisionSettings(t.Context(), db, kb, visionRecord(nil)); err != nil {
		t.Fatal(err)
	}
	svc := testDatasetUpdateService(t)
	svc.docEngine = qdrantTypedDocEngine{}
	forkmodetest.On(t)
	previousStore, previousLock, previousModel := forkVisionStoreOf, forkSettingsLock, forkVisionModelID
	t.Cleanup(func() {
		forkVisionStoreOf, forkSettingsLock, forkVisionModelID = previousStore, previousLock, previousModel
	})
	drainForkVisionConverges(t)
	forkVisionStoreOf = func(engine.DocEngine) forkVisionStore { return client }
	forkSettingsLock = func(string) forkrun.SlotLock { return fakeSettingsSlots(&visionFakes{}) }
	forkVisionModelID = func(context.Context, string, string) (string, error) { return "tm-1", nil }
	update := func(body string) error {
		useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":`+body+`}`, `{}`)}})
		_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), tenant, tenant), kb, tenant, nil, []byte(`{}`))
		return err
	}
	check := func(current string, converge ...string) {
		t.Helper()
		counts := []string{"POST /collections/" + current + "/points/count {\"exact\":true}",
			"POST /collections/" + legacy + "/points/count {\"exact\":true,\"filter\":{\"must\":[{\"key\":\"kb_id\",\"match\":{\"value\":\"" + kb + "\"}}]}}"}
		mu.Lock()
		got := slices.Clone(requests)
		requests = nil
		mu.Unlock()
		// The two counts are concurrent: compare them as a set; the
		// converge's requests follow them, in order.
		if len(got) < len(counts) {
			t.Fatalf("requests =\n%s\nwant the two counts first", strings.Join(got, "\n"))
		}
		gotCounts := slices.Clone(got[:len(counts)])
		slices.Sort(gotCounts)
		slices.Sort(counts)
		if !slices.Equal(gotCounts, counts) || !slices.Equal(got[len(counts):], converge) {
			t.Fatalf("requests =\n%s\nwant the counts\n%s\nthen\n%s", strings.Join(got, "\n"), strings.Join(counts, "\n"), strings.Join(converge, "\n"))
		}
	}

	modes[g0] = "none"
	if err := update(`{"vision_quantization":"int8"}`); err != nil {
		t.Fatalf("bump: %v", err)
	}
	check(g0, "GET /collections/"+g1)
	if got := kbRow(t, db, kb).VisionGeneration; got != 1 {
		t.Fatalf("vision generation = %d, want 1", got)
	}
	points["/collections/"+g1+"/points/count"] = 3
	modes[g1] = "int8"
	if err := profiles.SetVisionSettings(t.Context(), db, kb, visionRecord(map[string]string{"vision_quantization": "int8"})); err != nil {
		t.Fatal(err)
	}
	if err := update(`{"vision_quantization":"binary"}`); err != nil {
		t.Fatalf("in place: %v", err)
	}
	check(g1, "GET /collections/"+g1, "PATCH /collections/"+g1+" binary", "GET /collections/"+g1)
	mu.Lock()
	old := modes[g0]
	mu.Unlock()
	if old != "none" {
		t.Fatalf("the old generation's collection reads %q; want it untouched", old)
	}
	// A zero chunk count: the vision guard leaves the model change to the
	// plan's point rule.
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", kb).Update("chunk_num", 0).Error; err != nil {
		t.Fatal(err)
	}
	if err := update(`{"vision_retrieval_id":"other@runtime@HuggingFace"}`); err == nil {
		t.Fatal("a model change over points was admitted")
	}
	check(g1)
	if got := kbRow(t, db, kb).VisionGeneration; got != 1 {
		t.Fatalf("vision generation = %d, want 1", got)
	}
}

// TestUpdateForkDatasetWithoutVisionChangeTakesNoLock pins that an update
// that changes no VISION_PARSER_CONFIG_KEYS key neither takes the tenant
// lock nor counts, nor touches the record or the generation; only the
// converge reads the committed generation's collection after the commit
// (P-RC267 U8 R3).
func TestUpdateForkDatasetWithoutVisionChangeTakesNoLock(t *testing.T) {
	svc, _, fakes := visionFixture(t, visionStored(t, nil), 5, visionRecord(nil))
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"description":"d","parser_config":{"chunk_token_num":64}}`, `{}`)}})
	if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`)); err != nil {
		t.Fatal(err)
	}
	if len(fakes.journal) != 0 || storedKey(t, "chunk_token_num") != json.Number("64") {
		t.Fatalf("journal %v; chunk_token_num %v", fakes.journal, storedKey(t, "chunk_token_num"))
	}
	if got := fakes.convergeJournal(); !slices.Equal(got, []string{"read " + perDatasetVision + " gen=0 vg=0"}) {
		t.Fatalf("converge journal %v; want one read of the current collection after the commit", got)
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
