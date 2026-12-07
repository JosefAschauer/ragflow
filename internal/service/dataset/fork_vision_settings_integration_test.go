//go:build integration

package dataset

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"maps"
	"net/http"
	"os"
	"regexp"
	"testing"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/forksettings/validate"
	"ragflow/internal/ingestion/forkrun"

	"gorm.io/gorm"
)

// The isolated lab Qdrant and a throwaway prefix only, as the qdrant
// package's conformance run guards them (its collections are created and
// dropped here).
const visionRouteEndpoint = "http://qdrant-go:6333"

var visionRoutePrefix = regexp.MustCompile(`^ragflow_conformance_([a-z0-9]{12,24})$`)

// qdrantVisionRoute is the update route of one throwaway fork dataset on the
// lab Qdrant: the opt-in guard, the client, the collection names and their
// cleanup, the SQL side (SQLite in memory) and the route's fakes (the
// tenant lock, the vision model resolver).
type qdrantVisionRoute struct {
	t              *testing.T
	client         *qdrant.Client
	ctx            context.Context
	db             *gorm.DB
	svc            *DatasetService
	tenantID, kbID string
	// g0 and g1 are the dataset's collections at generations 0 and 1.
	g0, g1, legacy string
}

// newQdrantVisionRoute skips without QDRANT_CONFORMANCE_ENDPOINT and
// QDRANT_CONFORMANCE_PREFIX and refuses any endpoint but the lab Qdrant's
// and any prefix but a conformance one. The 32-hex tenant and dataset ids
// the codec requires are derived from the prefix and role; the collections
// the test may create are checked absent first, and only they are dropped.
func newQdrantVisionRoute(t *testing.T, role string) *qdrantVisionRoute {
	t.Helper()
	endpoint, prefix := os.Getenv("QDRANT_CONFORMANCE_ENDPOINT"), os.Getenv("QDRANT_CONFORMANCE_PREFIX")
	if endpoint == "" && prefix == "" {
		t.Skip("QDRANT_CONFORMANCE_ENDPOINT and QDRANT_CONFORMANCE_PREFIX are unset")
	}
	if endpoint != visionRouteEndpoint || visionRoutePrefix.FindStringSubmatch(prefix) == nil {
		t.Fatalf("refusing endpoint %q / prefix %q", endpoint, prefix)
	}
	id := func(part string) string {
		sum := sha256.Sum256([]byte(prefix + "/" + role + "/" + part))
		return hex.EncodeToString(sum[:])[:32]
	}
	client, err := qdrant.NewClient(endpoint, &http.Client{Timeout: 30 * time.Second})
	if err != nil {
		t.Fatal(err)
	}
	r := &qdrantVisionRoute{t: t, client: client, tenantID: id("tenant"), kbID: id("kb")}
	if r.g0, err = qdrant.VisionName(r.tenantID, r.kbID, 0); err != nil {
		t.Fatal(err)
	}
	if r.g1, err = qdrant.VisionName(r.tenantID, r.kbID, 1); err != nil {
		t.Fatal(err)
	}
	r.legacy = qdrant.LegacyVisionName(r.tenantID)
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
	r.ctx = ctx
	t.Cleanup(cancel)
	// The collision check runs before the cleanup is registered: a collection
	// that existed before the test is never dropped by it.
	for _, c := range []string{r.g0, r.g1, r.legacy} {
		if exists, err := client.CollectionExists(ctx, c); err != nil || exists {
			t.Fatalf("%s exists before the test: %v, %v", c, exists, err)
		}
	}
	t.Cleanup(func() {
		for _, c := range []string{r.g0, r.g1, r.legacy} {
			if req, err := http.NewRequest(http.MethodDelete, endpoint+"/collections/"+c, nil); err == nil {
				if resp, err := http.DefaultClient.Do(req); err == nil {
					resp.Body.Close()
				}
			}
		}
	})

	r.db = setupDatasetUpdateTestDB(t)
	pushServiceDB(t, r.db)
	insertDatasetUpdateKB(t, r.kbID, r.tenantID, "Vision route")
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
	// The converges end before the store, the database and the collections
	// are restored (P-RC267 U8 §7 F3).
	drainForkVisionConverges(t)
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

// create makes collection with the schema of quantization.
func (r *qdrantVisionRoute) create(collection, quantization string) {
	r.t.Helper()
	if err := r.client.CreateVisionCollection(r.ctx, collection, qdrant.VisionSchema{DenseSize: 8, LateSize: 8, Quantization: quantization}); err != nil {
		r.t.Fatal(err)
	}
}

// seed writes one point of the dataset into collection.
func (r *qdrantVisionRoute) seed(collection, id string) {
	r.t.Helper()
	token := []float64{1, 0, 0, 0, 0, 0, 0, 0}
	vectors := map[string]any{qdrant.VisionDenseVector: [][]float64{token}, qdrant.VisionLateVector: [][]float64{token},
		qdrant.SparseVectorName: qdrant.Sparse{Indices: []uint32{1, 7}, Values: []float64{0.5, 0.25}}}
	if err := r.client.UpsertPoints(r.ctx, collection, []qdrant.Point{{ID: id, DatasetID: r.kbID, DocID: "doc-" + r.kbID,
		Payload: map[string]any{"kb_id": r.kbID, "doc_id": "doc-" + r.kbID}, Vectors: vectors}}); err != nil {
		r.t.Fatalf("seed %s: %v", collection, err)
	}
}

func (r *qdrantVisionRoute) exists(collection string) bool {
	r.t.Helper()
	exists, err := r.client.CollectionExists(r.ctx, collection)
	if err != nil {
		r.t.Fatal(err)
	}
	return exists
}

func (r *qdrantVisionRoute) state() dao.VisionState {
	r.t.Helper()
	state, err := dao.NewForkProfileDAO().ReadVisionState(r.ctx, r.db, r.kbID)
	if err != nil {
		r.t.Fatal(err)
	}
	return state
}

// B20 (P-RC267 U7) on the lab Qdrant through the route: a quantization
// change over an empty generation-0 collection bumps the row to 1 and clears
// the record; the g0 collection stays (the dataset delete removes it) and no
// g1 collection is created. The SQL side is SQLite in memory.
func TestIntegrationForkVisionBumpOnQdrant(t *testing.T) {
	r := newQdrantVisionRoute(t, "bump")
	r.create(r.g0, "none")
	if err := r.updateErr(5, visionStored(t, nil), visionRecord(nil), `{"vision_quantization":"int8"}`); err != nil {
		t.Fatalf("PUT = %v", err)
	}
	if got := kbRow(t, r.db, r.kbID).VisionGeneration; got != 1 {
		t.Fatalf("vision generation = %d, want 1", got)
	}
	if state := r.state(); state.Record != nil || state.Generation != 1 {
		t.Fatalf("state = %+v, want no record at settings generation 1", state)
	}
	if !r.exists(r.g0) || r.exists(r.g1) {
		t.Fatalf("g0 exists %v, g1 exists %v; want g0 kept and no g1", r.exists(r.g0), r.exists(r.g1))
	}
	// The converge read the new generation (absent) and wrote nothing: g0
	// keeps its mode (P-RC267 U8 c14).
	if state, exists, err := r.client.VisionQuantizationState(r.ctx, r.g0); err != nil || !exists || state != "none" {
		t.Fatalf("g0 state after the bump = %q, %v, %v; want none", state, exists, err)
	}
}

// B20 (P-RC267 U7) on the lab Qdrant through the route: with a point of the
// dataset in the current collection, a sparse change is refused by S2 with
// nothing saved, and a quantization change goes on in place (the record
// written), and the converge brings the collection to the saved mode
// (P-RC267 U8 c14): the strict reader and InspectVisionCollection read int8.
func TestIntegrationForkVisionInPlaceOnQdrant(t *testing.T) {
	r := newQdrantVisionRoute(t, "inplace")
	r.create(r.g0, "none")
	r.seed(r.g0, "3a2b3c4d5e6f7081")
	stored := visionStored(t, nil)
	want := sparseRefusal(spladePair, "('off', 'naver/splade-v3-distilbert')", 1)
	if err := r.updateErr(5, stored, visionRecord(nil), `{"vision_sparse_mode":"off"}`); err == nil || err.Error() != want {
		t.Fatalf("sparse change over a point = %v; want %q", err, want)
	}
	if state := r.state(); state.Generation != 0 || !maps.Equal(state.Record, visionRecord(nil)) {
		t.Fatalf("state after the refusal = %+v", state)
	}
	if err := r.updateErr(5, stored, visionRecord(nil), `{"vision_quantization":"int8"}`); err != nil {
		t.Fatalf("PUT = %v", err)
	}
	if got := kbRow(t, r.db, r.kbID).VisionGeneration; got != 0 {
		t.Fatalf("vision generation = %d, want 0", got)
	}
	if got := r.state().Record; !maps.Equal(got, visionRecord(map[string]string{"vision_quantization": "int8"})) {
		t.Fatalf("record = %v", got)
	}
	if state, exists, err := r.client.VisionQuantizationState(r.ctx, r.g0); err != nil || !exists || state != "int8" {
		t.Fatalf("collection state after the in-place change = %q, %v, %v; want int8", state, exists, err)
	}
	if schema, exists, err := r.client.InspectVisionCollection(r.ctx, r.g0); err != nil || !exists || schema.Quantization != "int8" {
		t.Fatalf("collection after the in-place change = %+v, %v, %v; want int8", schema, exists, err)
	}
}
