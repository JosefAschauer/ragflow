package forkrun

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"reflect"
	"sort"
	"strings"
	"sync"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// The purge at the ledger's and the enrichment rows' generations (P-RC267 U9
// C1, design §8 P1-P4, P33, P34).

// generationVision is a vision store whose image ids differ per generation;
// it records the generation of every read and delete.
type generationVision struct {
	fakeVision
	namesAt map[int64][]string
}

func newGenerationVision(namesAt map[int64][]string) *generationVision {
	return &generationVision{fakeVision: fakeVision{events: &[]string{}}, namesAt: namesAt}
}

func (v *generationVision) VisionDocumentImageIDs(_ context.Context, _, _ string, generation int64, _ string) ([]string, error) {
	*v.events = append(*v.events, "read-images")
	v.readAt = append(v.readAt, generation)
	return v.namesAt[generation], nil
}

// stampLedger sets the vision generation of the fixture's ledger row range-1.
func stampLedger(t *testing.T, db *gorm.DB, generation int32) {
	t.Helper()
	if err := db.Model(&entity.Task{}).Where("id = ?", "range-1").Update("vision_generation", generation).Error; err != nil {
		t.Fatal(err)
	}
}

func purgeWith(t *testing.T, db *gorm.DB, vision VisionLifecycle) (*purgeStorage, error) {
	t.Helper()
	store := &purgeStorage{}
	err := (EnginePurger{DB: db, Engine: &purgeEngine{}, Objects: store, Vision: vision}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1")
	sort.Strings(store.removed)
	return store, err
}

// P1: a ledger at g0 under a dataset now at g1 (a bump after the run): the
// images of both generations are read and the points of both are deleted.
func TestPurgeCoversTheLedgersGeneration(t *testing.T) {
	db := purgeDB(t)
	seedVisionKB(t, db, 1)
	stampLedger(t, db, 0)
	vision := newGenerationVision(map[int64][]string{0: {"kb1-page-g0"}, 1: {"kb1-page-g1"}})
	store, err := purgeWith(t, db, vision)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(vision.readAt, []int64{1, 0}) || !reflect.DeepEqual(vision.deletedAt, []int64{1, 0}) {
		t.Fatalf("images read at %v, points deleted at %v; want both at [1 0]", vision.readAt, vision.deletedAt)
	}
	if want := []string{"kb1/inv-only", "kb1/page-g0", "kb1/page-g1"}; !reflect.DeepEqual(store.removed, want) {
		t.Fatalf("removed %v; want %v (the images of both generations)", store.removed, want)
	}
}

// P1 dedup (review r1): two ledger rows at the same non-current generation g0
// read and delete at g0 once.
func TestPurgeReadsARepeatedLedgerGenerationOnce(t *testing.T) {
	db := purgeDB(t)
	seedVisionKB(t, db, 1)
	stampLedger(t, db, 0)
	if err := db.Create(&entity.Task{ID: "range-2", DocID: "doc-1", VisionGeneration: 0}).Error; err != nil {
		t.Fatal(err)
	}
	vision := newGenerationVision(map[int64][]string{0: {"kb1-page-g0"}, 1: {"kb1-page-g1"}})
	if _, err := purgeWith(t, db, vision); err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(vision.readAt, []int64{1, 0}) || !reflect.DeepEqual(vision.deletedAt, []int64{1, 0}) {
		t.Fatalf("images read at %v, points deleted at %v; want one call per generation, [1 0]", vision.readAt, vision.deletedAt)
	}
}

// P2: ledger and dataset at the same generation: one call per method.
func TestPurgeAtOneGenerationCallsOnce(t *testing.T) {
	db := purgeDB(t)
	seedVisionKB(t, db, 1)
	stampLedger(t, db, 1)
	if err := db.Create(&entity.Task{ID: "range-2", DocID: "doc-1", VisionGeneration: 1}).Error; err != nil {
		t.Fatal(err)
	}
	vision := newGenerationVision(map[int64][]string{1: {"kb1-page-g1"}})
	if _, err := purgeWith(t, db, vision); err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(vision.readAt, []int64{1}) || !reflect.DeepEqual(vision.deletedAt, []int64{1}) {
		t.Fatalf("images read at %v, points deleted at %v; want one call each at 1", vision.readAt, vision.deletedAt)
	}
}

// P3: no ledger rows (a purge-open row only, which names no generation): the
// current generation only.
func TestPurgeWithoutALedgerUsesTheCurrentGeneration(t *testing.T) {
	db := purgeDB(t)
	seedVisionKB(t, db, 1)
	if err := db.Where("id = ?", "range-1").Delete(&entity.Task{}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.Task{ID: "purge-open-1", DocID: "doc-1", TaskType: dao.VisualGraphPurgingTaskType, VisionGeneration: 3}).Error; err != nil {
		t.Fatal(err)
	}
	vision := newGenerationVision(nil)
	if _, err := purgeWith(t, db, vision); err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(vision.readAt, []int64{1}) || !reflect.DeepEqual(vision.deletedAt, []int64{1}) {
		t.Fatalf("images read at %v, points deleted at %v; want the current generation 1 only", vision.readAt, vision.deletedAt)
	}
}

// P34: an enrichment row at a generation neither the ledger nor the dataset
// names (an enrichment after a lapse wrote group points there) is purged too;
// another document's rows name nothing.
func TestPurgeCoversTheEnrichmentRowsGeneration(t *testing.T) {
	db := purgeDB(t)
	seedVisionKB(t, db, 1)
	stampLedger(t, db, 0)
	for _, row := range []*entity.Task{
		{ID: "enrichment-1", DocID: "doc-1", TaskType: EnrichmentTaskType, VisionGeneration: 5},
		{ID: "other-range", DocID: "doc-2", VisionGeneration: 7},
		{ID: "other-enrichment", DocID: "doc-2", TaskType: EnrichmentTaskType, VisionGeneration: 8},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	vision := newGenerationVision(map[int64][]string{5: {"kb1-group-g5"}})
	store, err := purgeWith(t, db, vision)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(vision.readAt, []int64{1, 0, 5}) || !reflect.DeepEqual(vision.deletedAt, []int64{1, 0, 5}) {
		t.Fatalf("images read at %v, points deleted at %v; want [1 0 5]", vision.readAt, vision.deletedAt)
	}
	if want := []string{"kb1/group-g5", "kb1/inv-only"}; !reflect.DeepEqual(store.removed, want) {
		t.Fatalf("removed %v; want %v", store.removed, want)
	}
}

// P33: a failed read of the rows' generations fails the purge before the
// token bump and before any delete or vision call. The fault hits that one
// statement only (the bump and the last delete touch the task table too).
func TestPurgeGenerationReadFailureChangesNothing(t *testing.T) {
	db := purgeDB(t)
	seedVisionKB(t, db, 1)
	injected := errors.New("injected generation read failure")
	name := "test:generation-read-fail:" + t.Name()
	if err := db.Callback().Query().After("gorm:query").Register(name, func(tx *gorm.DB) {
		if tx.Statement.Table == "task" && strings.Contains(tx.Statement.SQL.String(), "DISTINCT `vision_generation`") {
			_ = tx.AddError(injected)
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Query().Remove(name) })
	vision := newGenerationVision(map[int64][]string{1: {"kb1-page-g1"}})
	eng := &purgeEngine{chunks: []map[string]any{{"img_id": "kb1-chunk-a"}}}
	store := &purgeStorage{}
	err := (EnginePurger{DB: db, Engine: eng, Objects: store, Vision: vision}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1")
	if !errors.Is(err, injected) {
		t.Fatalf("purge error %v; want the generation read's", err)
	}
	if len(*vision.events) != 0 || len(store.removed) != 0 || len(eng.deleted) != 0 || len(eng.metadata) != 0 {
		t.Fatalf("vision %v, removed %v, text %v, metadata %v; want nothing changed", *vision.events, store.removed, eng.deleted, eng.metadata)
	}
	if purgeToken(t, db, "kb1") != "" || purgeOpen(t, db, "doc-1") {
		t.Fatal("the token moved before the generations were read")
	}
	var ledger int64
	db.Model(&entity.Task{}).Where("doc_id = ? AND task_type = ''", "doc-1").Count(&ledger)
	if ledger != 1 {
		t.Fatalf("ledger rows %d; want kept", ledger)
	}
}

// P4: the ledger's generation has no collection any more (dropped): the real
// vision client skips it, and the purge succeeds. No request but its exists
// probe goes to the absent collection.
func TestPurgeSkipsAnAbsentLedgerGenerationCollection(t *testing.T) {
	db := purgeDB(t)
	seedVisionKB(t, db, 1)
	stampLedger(t, db, 0)
	absent, err := qdrant.VisionName("t1", "kb1", 0)
	if err != nil {
		t.Fatal(err)
	}
	var mu sync.Mutex
	var calls []string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		calls = append(calls, r.Method+" "+r.URL.Path)
		mu.Unlock()
		var result any = true
		switch {
		case strings.HasPrefix(r.URL.Path, "/collections/"+absent+"/"):
			if !strings.HasSuffix(r.URL.Path, "/exists") {
				http.Error(w, `{"status":{"error":"Not found: Collection doesn't exist"}}`, http.StatusNotFound)
				return
			}
			result = map[string]any{"exists": false}
		case strings.HasSuffix(r.URL.Path, "/exists"):
			result = map[string]any{"exists": true}
		case strings.HasSuffix(r.URL.Path, "/points/scroll"):
			result = map[string]any{"points": []any{}, "next_page_offset": nil}
		}
		_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": result})
	}))
	t.Cleanup(server.Close)
	client, err := qdrant.NewClient(server.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := purgeWith(t, db, client); err != nil {
		t.Fatalf("purge with an absent ledger-generation collection: %v", err)
	}
	mu.Lock()
	defer mu.Unlock()
	probes := 0
	for _, call := range calls {
		if strings.Contains(call, "/collections/"+absent+"/") {
			if !strings.HasSuffix(call, "/exists") {
				t.Fatalf("request %s reached the absent collection (calls %v)", call, calls)
			}
			probes++
		}
	}
	if probes != 2 {
		t.Fatalf("exists probes of %s = %d; want one for the image read and one for the delete (calls %v)", absent, probes, calls)
	}
	var ledger int64
	db.Model(&entity.Task{}).Where("doc_id = ?", "doc-1").Count(&ledger)
	if ledger != 0 {
		t.Fatalf("rows of doc-1 after the purge = %d; want none", ledger)
	}
}
