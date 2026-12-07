//go:build integration

package dataset

import (
	"context"
	"maps"
	"net/http"
	"os"
	"regexp"
	"strconv"
	"strings"
	"testing"
	"time"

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

// The isolated lab Qdrant and a throwaway prefix only, as the qdrant
// package's conformance run guards them (its collections are created and
// dropped here).
const visionStepsEndpoint = "http://qdrant-go:6333"

var visionStepsPrefix = regexp.MustCompile(`^ragflow_conformance_([a-z0-9]{12,24})$`)

// qdrantVisionRoute is the update route of one throwaway fork dataset on the
// lab Qdrant: the opt-in guard, the client, the collection names and their
// cleanup, the SQL side (SQLite in memory) and the route's fakes (the
// tenant lock, the vision model resolver).
type qdrantVisionRoute struct {
	t                                  *testing.T
	client                             *qdrant.Client
	ctx                                context.Context
	run                                string
	db                                 *gorm.DB
	svc                                *DatasetService
	tenantID, kbID, perDataset, legacy string
}

// newQdrantVisionRoute skips without QDRANT_CONFORMANCE_ENDPOINT and
// QDRANT_CONFORMANCE_PREFIX and refuses any endpoint but the lab Qdrant's
// and any prefix but a conformance one; the dataset id is kbPrefix plus the
// prefix's run id.
func newQdrantVisionRoute(t *testing.T, kbPrefix string) *qdrantVisionRoute {
	t.Helper()
	endpoint, prefix := os.Getenv("QDRANT_CONFORMANCE_ENDPOINT"), os.Getenv("QDRANT_CONFORMANCE_PREFIX")
	if endpoint == "" && prefix == "" {
		t.Skip("QDRANT_CONFORMANCE_ENDPOINT and QDRANT_CONFORMANCE_PREFIX are unset")
	}
	match := visionStepsPrefix.FindStringSubmatch(prefix)
	if endpoint != visionStepsEndpoint || match == nil {
		t.Fatalf("refusing endpoint %q / prefix %q", endpoint, prefix)
	}
	client, err := qdrant.NewClient(endpoint, &http.Client{Timeout: 30 * time.Second})
	if err != nil {
		t.Fatal(err)
	}
	r := &qdrantVisionRoute{t: t, client: client, run: match[1], tenantID: "conformance_" + match[1], kbID: kbPrefix + match[1]}
	if r.perDataset, r.legacy, err = qdrant.VisionCollectionNames(r.tenantID, r.kbID, 0); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
	r.ctx = ctx
	t.Cleanup(cancel)
	// The collision check runs before the drop is registered: a collection that
	// existed before the test is never dropped by it.
	for _, c := range []string{r.perDataset, r.legacy} {
		if exists, err := client.CollectionExists(ctx, c); err != nil || exists {
			t.Fatalf("%s exists before the test: %v, %v", c, exists, err)
		}
	}
	t.Cleanup(func() {
		_ = client.DropVisionCollection(context.Background(), r.tenantID, r.kbID, 0)
		// The legacy tenant-wide name is never dropped by the client; this
		// throwaway one goes by a plain DELETE.
		if req, err := http.NewRequest(http.MethodDelete, endpoint+"/collections/"+r.legacy, nil); err == nil {
			if resp, err := http.DefaultClient.Do(req); err == nil {
				resp.Body.Close()
			}
		}
	})

	r.db = setupDatasetUpdateTestDB(t)
	pushServiceDB(t, r.db)
	insertDatasetUpdateKB(t, r.kbID, r.tenantID, "Vision steps")
	if err := r.db.Create(&entity.ForkDatasetProfile{KbID: r.kbID, Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	r.svc = testDatasetUpdateService(t)
	r.svc.docEngine = qdrantTypedDocEngine{}
	forkmodetest.On(t)
	previousStore, previousLock, previousModel := forkVisionStoreOf, forkSettingsLock, forkVisionModelID
	t.Cleanup(func() {
		forkVisionStoreOf, forkSettingsLock, forkVisionModelID = previousStore, previousLock, previousModel
	})
	forkVisionStoreOf = func(engine.DocEngine) forkVisionStore { return client }
	fakes := &visionFakes{}
	forkSettingsLock = func(string) forkrun.SlotLock { return fakeSettingsSlots(fakes) }
	forkVisionModelID = func(context.Context, string, string) (string, error) { return "tm-1", nil }
	return r
}

// updateErr sets the chunk count, the stored config and the record, then
// runs the update route with body as the parser_config.
func (r *qdrantVisionRoute) updateErr(chunks int64, config string, record map[string]string, body string) error {
	t := r.t
	t.Helper()
	if err := r.db.Model(&entity.Knowledgebase{}).Where("id = ?", r.kbID).Updates(map[string]any{"parser_id": "general", "chunk_num": chunks}).Error; err != nil {
		t.Fatal(err)
	}
	if err := r.db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", config, r.kbID).Error; err != nil {
		t.Fatal(err)
	}
	if err := dao.NewForkProfileDAO().SetVisionSettings(r.ctx, r.db, r.kbID, record); err != nil {
		t.Fatal(err)
	}
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":`+body+`}`, `{}`)}})
	_, err := r.svc.UpdateForkDataset(withDatasetTestContext(r.ctx, r.tenantID, r.tenantID), r.kbID, r.tenantID, nil, []byte(`{}`))
	return err
}

func (r *qdrantVisionRoute) update(chunks int64, config string, record map[string]string, body string) {
	r.t.Helper()
	if err := r.updateErr(chunks, config, record, body); err != nil {
		r.t.Fatalf("PUT %s = %v", body, err)
	}
}

// seed writes one point of datasetID into collection.
func (r *qdrantVisionRoute) seed(collection, datasetID, id string) {
	r.t.Helper()
	token := []float64{1, 0, 0, 0, 0, 0, 0, 0}
	vectors := map[string]any{qdrant.VisionDenseVector: [][]float64{token}, qdrant.VisionLateVector: [][]float64{token},
		qdrant.SparseVectorName: qdrant.Sparse{Indices: []uint32{1, 7}, Values: []float64{0.5, 0.25}}}
	if err := r.client.UpsertPoints(r.ctx, collection, []qdrant.Point{{ID: id, DatasetID: datasetID, DocID: "doc" + r.run,
		Payload: map[string]any{"kb_id": datasetID, "doc_id": "doc" + r.run}, Vectors: vectors}}); err != nil {
		r.t.Fatalf("seed %s/%s: %v", collection, datasetID, err)
	}
}

// record is the dataset's stored vision record.
func (r *qdrantVisionRoute) record() map[string]string {
	r.t.Helper()
	state, err := dao.NewForkProfileDAO().ReadVisionState(r.ctx, r.db, r.kbID)
	if err != nil {
		r.t.Fatal(err)
	}
	return state.Record
}

// TestIntegrationForkVisionStoreStepsOnQdrant runs the update route's vision
// store steps against a real Qdrant (plan v2 acceptance tier 2): with no
// collection every step is done and the record cleared; an existing
// per-dataset collection gets its quantization set in place and the record
// reconciled; a sparse change wipes the dataset's sparse vectors; a model
// change on a dataset without chunks drops the collection. Set
// QDRANT_CONFORMANCE_ENDPOINT to the lab instance and
// QDRANT_CONFORMANCE_PREFIX to a throwaway conformance prefix. The SQL side
// is SQLite in memory.
func TestIntegrationForkVisionStoreStepsOnQdrant(t *testing.T) {
	r := newQdrantVisionRoute(t, "kb")
	client, ctx, kbID, perDataset, legacy := r.client, r.ctx, r.kbID, r.perDataset, r.legacy
	stored := visionStored(t, nil)
	otherKB := "kbother" + r.run
	// sparseLeft counts the dataset's points in the collection with and
	// without a sparse vector.
	sparseLeft := func(collection, datasetID string) (with, without int) {
		t.Helper()
		page, err := client.ScrollPoints(ctx, collection, qdrant.Scope{DatasetID: datasetID},
			qdrant.ScrollOptions{Limit: 64, Vectors: []string{qdrant.SparseVectorName}})
		if err != nil {
			t.Fatal(err)
		}
		for _, p := range page.Points {
			if _, ok := p.Vector[qdrant.SparseVectorName]; ok {
				with++
			} else {
				without++
			}
		}
		return with, without
	}

	// No collection (and no legacy one): every step is done.
	r.update(5, stored, visionRecord(nil), `{"vision_sparse_mode":"off"}`)
	if r.record() != nil {
		t.Fatal("record kept without a collection")
	}

	// An existing per-dataset collection: quantization in place, sparse wipe.
	if err := client.CreateVisionCollection(ctx, perDataset, qdrant.VisionSchema{DenseSize: 8, LateSize: 8, Quantization: "none"}); err != nil {
		t.Fatal(err)
	}
	r.update(5, stored, visionRecord(nil), `{"vision_quantization":"int8"}`)
	if schema, exists, err := client.InspectVisionCollection(ctx, perDataset); err != nil || !exists || schema.Quantization != "int8" {
		t.Fatalf("collection after the quantization change = %+v, %v, %v", schema, exists, err)
	}
	if got := r.record(); !maps.Equal(got, visionRecord(map[string]string{"vision_quantization": "int8"})) {
		t.Fatalf("record = %v", got)
	}
	// The sparse wipe on real points (review_f_f finding 7): this dataset's
	// and another dataset's points in the per-dataset and the legacy
	// collection; only this dataset's sparse vectors go.
	if err := client.CreateVisionCollection(ctx, legacy, qdrant.VisionSchema{DenseSize: 8, LateSize: 8, Quantization: "none"}); err != nil {
		t.Fatal(err)
	}
	r.seed(perDataset, kbID, "1a2b3c4d5e6f7081")
	r.seed(perDataset, otherKB, "1a2b3c4d5e6f7082")
	r.seed(legacy, kbID, "1a2b3c4d5e6f7083")
	r.seed(legacy, otherKB, "1a2b3c4d5e6f7084")
	r.update(5, visionStored(t, map[string]any{"vision_quantization": "int8"}), visionRecord(map[string]string{"vision_quantization": "int8"}),
		`{"vision_sparse_mode":"off"}`)
	if got := r.record(); got["vision_sparse_mode"] != "off" {
		t.Fatalf("record after the sparse change = %v", got)
	}
	for _, c := range []string{perDataset, legacy} {
		if with, without := sparseLeft(c, kbID); with != 0 || without != 1 {
			t.Fatalf("%s: this dataset's points with/without sparse = %d/%d, want 0/1", c, with, without)
		}
		if with, without := sparseLeft(c, otherKB); with != 1 || without != 0 {
			t.Fatalf("%s: the other dataset's points with/without sparse = %d/%d, want 1/0", c, with, without)
		}
	}

	// Points of the dataset with a zero chunk count (a lost count write): the
	// collection is populated, so a model change is refused, not dropped.
	if err := r.updateErr(0, stored, visionRecord(nil), `{"vision_retrieval_id":"other@runtime@HuggingFace"}`); err == nil ||
		!strings.Contains(err.Error(), "fork_vision_settings_model") {
		t.Fatalf("model change over points = %v; want the populated-collection refusal", err)
	}
	if exists, err := client.CollectionExists(ctx, perDataset); err != nil || !exists {
		t.Fatalf("populated collection after the refused change: %v, %v", exists, err)
	}
	for _, datasetID := range []string{kbID, otherKB} {
		if _, err := client.DeletePoints(ctx, perDataset, datasetID, "doc"+r.run); err != nil {
			t.Fatal(err)
		}
	}

	// A model change on a dataset without chunks or points drops the collection.
	r.update(0, stored, visionRecord(nil), `{"vision_retrieval_id":"other@runtime@HuggingFace"}`)
	if exists, err := client.CollectionExists(ctx, perDataset); err != nil || exists {
		t.Fatalf("collection after the model change: %v, %v; want dropped", exists, err)
	}
	if r.record() != nil {
		t.Fatal("record kept after the drop")
	}
	if config, _ := forksettings.DecodeConfig([]byte(forkProfileText(t, kbID))); config["vision_retrieval_id"] != "other@runtime@HuggingFace" {
		t.Fatalf("stored config = %v", config)
	}
}

// TestIntegrationForkVisionStageStepOnQdrant pins P-S-int (RC-247, plan
// U-S) on a real Qdrant: VisionCollectionState answers absent, with the
// global vector, without it and empty, and without it with points (an exact
// count of the whole collection, another dataset's points included); the
// route's stage step allows 2 -> 3 without a collection and with the global
// vector, drops an empty collection without it, and refuses one holding a
// point of no document of the dataset, which the empty-dataset drop of a
// zero chunk count keeps too (sol F1).
func TestIntegrationForkVisionStageStepOnQdrant(t *testing.T) {
	r := newQdrantVisionRoute(t, "kbs")
	client, ctx, perDataset := r.client, r.ctx, r.perDataset
	otherKB := "kbsother" + r.run
	at2 := visionStored(t, map[string]any{"vision_search_stages": 2})
	state := func(wantExists, wantGlobal bool, wantPoints int) {
		t.Helper()
		exists, global, points, err := client.VisionCollectionState(ctx, perDataset)
		if err != nil || exists != wantExists || global != wantGlobal || points != wantPoints {
			t.Fatalf("state = %v %v %d %v; want %v %v %d", exists, global, points, err, wantExists, wantGlobal, wantPoints)
		}
	}
	present := func(want bool) {
		t.Helper()
		if exists, err := client.CollectionExists(ctx, perDataset); err != nil || exists != want {
			t.Fatalf("collection exists = %v, %v; want %v", exists, err, want)
		}
	}
	create := func(global int) {
		t.Helper()
		if err := client.CreateVisionCollection(ctx, perDataset, qdrant.VisionSchema{DenseSize: 8, LateSize: 8, GlobalSize: global, Quantization: "none"}); err != nil {
			t.Fatal(err)
		}
	}

	// Absent: the change goes on, nothing is created.
	state(false, false, 0)
	r.update(5, at2, visionRecord(nil), `{"vision_search_stages":3}`)
	present(false)
	if r.record() != nil {
		t.Fatal("record kept without a collection")
	}

	// With the global vector: the change goes on over the collection.
	create(8)
	state(true, true, 0)
	r.update(5, at2, visionRecord(nil), `{"vision_search_stages":3}`)
	present(true)
	if got := r.record(); !maps.Equal(got, visionRecord(nil)) {
		t.Fatalf("record = %v", got)
	}
	if err := client.DropVisionCollection(ctx, r.tenantID, r.kbID, 0); err != nil {
		t.Fatal(err)
	}

	// Without it and empty: dropped, the record cleared.
	create(0)
	state(true, false, 0)
	r.update(5, at2, visionRecord(nil), `{"vision_search_stages":3}`)
	present(false)
	if r.record() != nil {
		t.Fatal("record kept after the drop")
	}

	// Without it, one point of another dataset only: the exact count of the
	// whole collection is 1, so the stage change refuses and the point stays.
	create(0)
	r.seed(perDataset, otherKB, "2a2b3c4d5e6f7081")
	state(true, false, 1)
	want := stageRefusal(perDataset, "1")
	if err := r.updateErr(5, at2, visionRecord(nil), `{"vision_search_stages":3}`); err == nil || err.Error() != want {
		t.Fatalf("2 -> 3 over a point of another dataset = %v; want %q", err, want)
	}
	state(true, false, 1)
	// The empty-dataset drop of a zero chunk count counts the whole
	// collection too: a model change keeps it as populated (the model
	// refusal), with or without the stage change.
	if err := r.updateErr(0, at2, visionRecord(nil), `{"vision_retrieval_id":"other@runtime@HuggingFace"}`); err == nil ||
		!strings.Contains(err.Error(), "fork_vision_settings_model") {
		t.Fatalf("model change over a point of another dataset = %v; want the populated-collection refusal", err)
	}
	if err := r.updateErr(0, at2, visionRecord(nil), `{"vision_retrieval_id":"other@runtime@HuggingFace","vision_search_stages":3}`); err == nil || err.Error() != want {
		t.Fatalf("model and stage change over a point of another dataset = %v; want %q", err, want)
	}
	state(true, false, 1)

	// The count is exact over every dataset's points.
	r.seed(perDataset, r.kbID, "2a2b3c4d5e6f7082")
	state(true, false, 2)
	if err := r.updateErr(5, at2, visionRecord(nil), `{"vision_search_stages":3}`); err == nil || err.Error() != stageRefusal(perDataset, strconv.Itoa(2)) {
		t.Fatalf("2 -> 3 over two points = %v", err)
	}
}
