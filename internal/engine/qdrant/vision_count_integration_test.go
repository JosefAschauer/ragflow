//go:build integration

package qdrant

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"net/http"
	"os"
	"testing"
	"time"
)

// B18 (P-RC267 U7, R1): on the lab Qdrant, CountVisionPoints answers 0 for an
// absent collection, counts a per-dataset collection whole and the legacy
// collection by kb_id: of two datasets' points there, only the asked one's.
// The 32-hex ids the codec requires are derived from the run's prefix; every
// collection is checked absent before it is created, and cleanup removes only
// what this test created. This also settles R1's open point: a filtered exact
// count on a legacy collection without a kb_id payload index.
func TestCountVisionPointsOnLabQdrant(t *testing.T) {
	endpoint, prefix := os.Getenv("QDRANT_CONFORMANCE_ENDPOINT"), os.Getenv("QDRANT_CONFORMANCE_PREFIX")
	if endpoint == "" && prefix == "" {
		t.Skip("QDRANT_CONFORMANCE_ENDPOINT and QDRANT_CONFORMANCE_PREFIX are unset")
	}
	if endpoint != conformanceEndpoint || conformancePrefix.FindStringSubmatch(prefix) == nil {
		t.Fatalf("refusing endpoint %q / prefix %q", endpoint, prefix)
	}
	id := func(role string) string {
		sum := sha256.Sum256([]byte(prefix + "/" + role))
		return hex.EncodeToString(sum[:])[:32]
	}
	tenant, kb, otherKB := id("tenant"), id("kb"), id("other-kb")
	perDataset, err := VisionName(tenant, kb, 4)
	if err != nil {
		t.Fatal(err)
	}
	legacy := LegacyVisionName(tenant)
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
	defer cancel()
	client, err := NewClient(endpoint, &http.Client{Timeout: 30 * time.Second})
	if err != nil {
		t.Fatal(err)
	}
	for _, c := range []string{perDataset, legacy} {
		if exists, err := client.CollectionExists(ctx, c); err != nil || exists {
			t.Fatalf("%s exists before the test: %v, %v; nothing created", c, exists, err)
		}
	}
	var created []string
	t.Cleanup(func() {
		cleanupCtx, cleanupCancel := context.WithTimeout(context.Background(), 30*time.Second)
		defer cleanupCancel()
		for _, c := range created {
			req, err := http.NewRequestWithContext(cleanupCtx, http.MethodDelete, endpoint+"/collections/"+c, nil)
			if err != nil {
				t.Error(err)
				continue
			}
			if resp, err := http.DefaultClient.Do(req); err != nil {
				t.Errorf("cleanup of %s: %v", c, err)
			} else {
				resp.Body.Close()
			}
		}
	})
	count := func(collection, datasetID string, want int) {
		t.Helper()
		if n, err := client.CountVisionPoints(ctx, collection, datasetID); err != nil || n != want {
			t.Fatalf("count %s/%q = %d, %v; want %d", collection, datasetID, n, err, want)
		}
	}
	count(perDataset, "", 0)
	count(legacy, kb, 0)

	token := []float64{1, 0, 0, 0, 0, 0, 0, 0}
	point := func(id, datasetID string) Point {
		return Point{ID: id, DatasetID: datasetID, DocID: "doc-" + datasetID,
			Payload: map[string]any{"kb_id": datasetID, "doc_id": "doc-" + datasetID},
			Vectors: map[string]any{VisionDenseVector: [][]float64{token}, VisionLateVector: [][]float64{token},
				SparseVectorName: Sparse{Indices: []uint32{1, 7}, Values: []float64{0.5, 0.25}}}}
	}
	for _, c := range []string{perDataset, legacy} {
		if err := client.CreateVisionCollection(ctx, c, VisionSchema{DenseSize: 8, LateSize: 8, Quantization: "none"}); err != nil {
			t.Fatalf("create %s: %v", c, err)
		}
		created = append(created, c)
		if err := client.UpsertPoints(ctx, c, []Point{point("3a2b3c4d5e6f7081", kb), point("3a2b3c4d5e6f7082", kb),
			point("3a2b3c4d5e6f7083", otherKB)}); err != nil {
			t.Fatalf("seed %s: %v", c, err)
		}
	}
	count(perDataset, "", 3)
	count(legacy, kb, 2)
	count(legacy, otherKB, 1)
}
