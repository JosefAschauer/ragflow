//go:build integration

package dataset

import (
	"context"
	"maps"
	"net/http"
	"os"
	"regexp"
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
)

// The isolated lab Qdrant and a throwaway prefix only, as the qdrant
// package's conformance run guards them (its collections are created and
// dropped here).
const visionStepsEndpoint = "http://qdrant-go:6333"

var visionStepsPrefix = regexp.MustCompile(`^ragflow_conformance_([a-z0-9]{12,24})$`)

// TestIntegrationForkVisionStoreStepsOnQdrant runs the update route's vision
// store steps against a real Qdrant (plan v2 acceptance tier 2): with no
// collection every step is done and the record cleared; an existing
// per-dataset collection gets its quantization set in place and the record
// reconciled; a sparse change wipes the dataset's sparse vectors; a model
// change on a dataset without chunks drops the collection. Set
// QDRANT_CONFORMANCE_ENDPOINT to the lab instance and
// QDRANT_CONFORMANCE_PREFIX to a throwaway conformance prefix. Not run in
// Gate F-f (compile only); the SQL side is SQLite in memory.
func TestIntegrationForkVisionStoreStepsOnQdrant(t *testing.T) {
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
	tenantID, kbID := "conformance_"+match[1], "kb"+match[1]
	perDataset, legacy, err := qdrant.VisionCollectionNames(tenantID, kbID)
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
	defer cancel()
	t.Cleanup(func() {
		_ = client.DropVisionCollection(context.Background(), tenantID, kbID)
		// The legacy tenant-wide name is never dropped by the client; this
		// throwaway one goes by a plain DELETE.
		if req, err := http.NewRequest(http.MethodDelete, endpoint+"/collections/"+legacy, nil); err == nil {
			if resp, err := http.DefaultClient.Do(req); err == nil {
				resp.Body.Close()
			}
		}
	})

	db := setupDatasetUpdateTestDB(t)
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, kbID, tenantID, "Vision steps")
	stored := visionStored(t, nil)
	if err := db.Create(&entity.ForkDatasetProfile{KbID: kbID, Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	svc := testDatasetUpdateService(t)
	svc.docEngine = qdrantTypedDocEngine{}
	forkmodetest.On(t)
	previousStore, previousLock, previousModel := forkVisionStoreOf, forkSettingsLock, forkVisionModelID
	t.Cleanup(func() {
		forkVisionStoreOf, forkSettingsLock, forkVisionModelID = previousStore, previousLock, previousModel
	})
	forkVisionStoreOf = func(engine.DocEngine) forkVisionStore { return client }
	fakes := &visionFakes{}
	forkSettingsLock = func(string) forkrun.SlotLock { return fakeSettingsSlots(fakes) }
	forkVisionModelID = func(context.Context, string, string) (string, error) { return "tm-1", nil }

	updateErr := func(chunks int64, config string, record map[string]string, body string) error {
		t.Helper()
		if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", kbID).Updates(map[string]any{"parser_id": "general", "chunk_num": chunks}).Error; err != nil {
			t.Fatal(err)
		}
		if err := db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", config, kbID).Error; err != nil {
			t.Fatal(err)
		}
		if err := dao.NewForkProfileDAO().SetVisionSettings(ctx, db, kbID, record); err != nil {
			t.Fatal(err)
		}
		useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":`+body+`}`, `{}`)}})
		_, err := svc.UpdateForkDataset(withDatasetTestContext(ctx, tenantID, tenantID), kbID, tenantID, nil, []byte(`{}`))
		return err
	}
	update := func(chunks int64, config string, record map[string]string, body string) {
		t.Helper()
		if err := updateErr(chunks, config, record, body); err != nil {
			t.Fatalf("PUT %s = %v", body, err)
		}
	}
	otherKB := "kbother" + match[1]
	vectors := func() map[string]any {
		token := []float64{1, 0, 0, 0, 0, 0, 0, 0}
		return map[string]any{qdrant.VisionDenseVector: [][]float64{token}, qdrant.VisionLateVector: [][]float64{token},
			qdrant.SparseVectorName: qdrant.Sparse{Indices: []uint32{1, 7}, Values: []float64{0.5, 0.25}}}
	}
	seed := func(collection, datasetID, id string) {
		t.Helper()
		if err := client.UpsertPoints(ctx, collection, []qdrant.Point{{ID: id, DatasetID: datasetID, DocID: "doc" + match[1],
			Payload: map[string]any{"kb_id": datasetID, "doc_id": "doc" + match[1]}, Vectors: vectors()}}); err != nil {
			t.Fatalf("seed %s/%s: %v", collection, datasetID, err)
		}
	}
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
	record := func() map[string]string {
		t.Helper()
		state, err := dao.NewForkProfileDAO().ReadVisionState(ctx, db, kbID)
		if err != nil {
			t.Fatal(err)
		}
		return state.Record
	}

	// No collection (and no legacy one): every step is done.
	for _, c := range []string{perDataset, legacy} {
		if exists, err := client.CollectionExists(ctx, c); err != nil || exists {
			t.Fatalf("%s exists before the test: %v, %v", c, exists, err)
		}
	}
	update(5, stored, visionRecord(nil), `{"vision_sparse_mode":"off"}`)
	if record() != nil {
		t.Fatal("record kept without a collection")
	}

	// An existing per-dataset collection: quantization in place, sparse wipe.
	if err := client.CreateVisionCollection(ctx, perDataset, qdrant.VisionSchema{DenseSize: 8, LateSize: 8, Quantization: "none"}); err != nil {
		t.Fatal(err)
	}
	update(5, stored, visionRecord(nil), `{"vision_quantization":"int8"}`)
	if schema, exists, err := client.InspectVisionCollection(ctx, perDataset); err != nil || !exists || schema.Quantization != "int8" {
		t.Fatalf("collection after the quantization change = %+v, %v, %v", schema, exists, err)
	}
	if got := record(); !maps.Equal(got, visionRecord(map[string]string{"vision_quantization": "int8"})) {
		t.Fatalf("record = %v", got)
	}
	// The sparse wipe on real points (review_f_f finding 7): this dataset's
	// and another dataset's points in the per-dataset and the legacy
	// collection; only this dataset's sparse vectors go.
	if err := client.CreateVisionCollection(ctx, legacy, qdrant.VisionSchema{DenseSize: 8, LateSize: 8, Quantization: "none"}); err != nil {
		t.Fatal(err)
	}
	seed(perDataset, kbID, "1a2b3c4d5e6f7081")
	seed(perDataset, otherKB, "1a2b3c4d5e6f7082")
	seed(legacy, kbID, "1a2b3c4d5e6f7083")
	seed(legacy, otherKB, "1a2b3c4d5e6f7084")
	update(5, visionStored(t, map[string]any{"vision_quantization": "int8"}), visionRecord(map[string]string{"vision_quantization": "int8"}),
		`{"vision_sparse_mode":"off"}`)
	if got := record(); got["vision_sparse_mode"] != "off" {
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
	if err := updateErr(0, stored, visionRecord(nil), `{"vision_retrieval_id":"other@runtime@HuggingFace"}`); err == nil ||
		!strings.Contains(err.Error(), "fork_vision_settings_model") {
		t.Fatalf("model change over points = %v; want the populated-collection refusal", err)
	}
	if exists, err := client.CollectionExists(ctx, perDataset); err != nil || !exists {
		t.Fatalf("populated collection after the refused change: %v, %v", exists, err)
	}
	for _, datasetID := range []string{kbID, otherKB} {
		if _, err := client.DeletePoints(ctx, perDataset, datasetID, "doc"+match[1]); err != nil {
			t.Fatal(err)
		}
	}

	// A model change on a dataset without chunks or points drops the collection.
	update(0, stored, visionRecord(nil), `{"vision_retrieval_id":"other@runtime@HuggingFace"}`)
	if exists, err := client.CollectionExists(ctx, perDataset); err != nil || exists {
		t.Fatalf("collection after the model change: %v, %v; want dropped", exists, err)
	}
	if record() != nil {
		t.Fatal("record kept after the drop")
	}
	if config, _ := forksettings.DecodeConfig([]byte(forkProfileText(t, kbID))); config["vision_retrieval_id"] != "other@runtime@HuggingFace" {
		t.Fatalf("stored config = %v", config)
	}
}
