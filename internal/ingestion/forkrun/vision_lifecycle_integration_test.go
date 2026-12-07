//go:build integration

package forkrun

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"net/http"
	"os"
	"regexp"
	"slices"
	"testing"
	"time"

	"ragflow/internal/engine/qdrant"
	"ragflow/internal/forkmode/forkmodetest"
)

// The isolated lab Qdrant and a throwaway prefix only, as the qdrant
// package's conformance run guards them.
const lifecycleEndpoint = "http://qdrant-go:6333"

var lifecyclePrefix = regexp.MustCompile(`^ragflow_conformance_([a-z0-9]{12,24})$`)

// E19 (P-RC267 U6): on the lab Qdrant, ListCollections names the collections
// and the dataset delete's list-and-drop drops a throwaway dataset's g0 and g1
// collections, leaving its tenant's legacy collection and another dataset's
// collection. The 32-hex ids OwnsVisionCollection requires are derived from
// the run's prefix; every collection is checked absent before it is created,
// and cleanup removes only what this test created.
func TestDropDatasetVisionCollectionsOnLabQdrant(t *testing.T) {
	endpoint, prefix := os.Getenv("QDRANT_CONFORMANCE_ENDPOINT"), os.Getenv("QDRANT_CONFORMANCE_PREFIX")
	if endpoint == "" && prefix == "" {
		t.Skip("QDRANT_CONFORMANCE_ENDPOINT and QDRANT_CONFORMANCE_PREFIX are unset")
	}
	if endpoint != lifecycleEndpoint || lifecyclePrefix.FindStringSubmatch(prefix) == nil {
		t.Fatalf("refusing endpoint %q / prefix %q", endpoint, prefix)
	}
	id := func(role string) string {
		sum := sha256.Sum256([]byte(prefix + "/" + role))
		return hex.EncodeToString(sum[:])[:32]
	}
	tenant, kb, otherKB := id("tenant"), id("kb"), id("other-kb")
	name := func(kbID string, generation int64) string {
		n, err := qdrant.VisionName(tenant, kbID, generation)
		if err != nil {
			t.Fatal(err)
		}
		return n
	}
	ownG0, ownG1, other, legacy := name(kb, 0), name(kb, 1), name(otherKB, 0), qdrant.LegacyVisionName(tenant)
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
	defer cancel()
	client, err := qdrant.NewClient(endpoint, &http.Client{Timeout: 30 * time.Second})
	if err != nil {
		t.Fatal(err)
	}
	all := []string{ownG0, ownG1, other, legacy}
	for _, c := range all {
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
	schema := qdrant.VisionSchema{DenseSize: 8, LateSize: 8, GlobalSize: 8, Quantization: "none"}
	for _, c := range all {
		if err := client.CreateVisionCollection(ctx, c, schema); err != nil {
			t.Fatalf("create %s: %v", c, err)
		}
		created = append(created, c)
	}
	listed, err := client.ListCollections(ctx)
	if err != nil {
		t.Fatal(err)
	}
	for _, c := range all {
		if !slices.Contains(listed, c) {
			t.Fatalf("ListCollections misses %s", c)
		}
	}
	forkmodetest.On(t)
	eng := visionEngine{purgeEngine: &purgeEngine{}, client: client}
	if messages := DropDatasetVisionCollections(ctx, eng, tenant, kb); len(messages) != 0 {
		t.Fatalf("messages %v", messages)
	}
	for c, want := range map[string]bool{ownG0: false, ownG1: false, other: true, legacy: true} {
		if exists, err := client.CollectionExists(ctx, c); err != nil || exists != want {
			t.Fatalf("%s exists=%v err=%v; want exists=%v", c, exists, err, want)
		}
	}
}
