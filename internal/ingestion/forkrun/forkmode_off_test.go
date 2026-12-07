package forkrun

import (
	"context"
	"net/http"
	"net/http/httptest"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/forkmode/forkmodetest"
)

// Off fork mode the guards upstream deletes, re-parses and moves take
// (GuardForkDocuments, GuardDocumentsByID) are the no-op guard without a
// lock or a fork-table read, and the vision probes (engineVision behind
// SetVisionDocAvailability, DeleteDatasetLegacyVision and
// DropDatasetVisionCollections) never reach the store, for
// a dataset holding a fork profile (a state the startup check forbids then).
func TestGuardsAndVisionOffForkModeReadNothing(t *testing.T) {
	forkProfileDB(t)
	locks := 0
	previous := RunLocks
	RunLocks = func(string, string) (Lock, error) {
		locks++
		return nil, context.Canceled
	}
	t.Cleanup(func() { RunLocks = previous })
	var calls []string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls = append(calls, r.Method+" "+r.URL.Path)
		w.WriteHeader(http.StatusInternalServerError)
	}))
	t.Cleanup(server.Close)
	client, err := qdrant.NewClient(server.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	eng := visionEngine{purgeEngine: &purgeEngine{}, client: client}
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, dao.DB)
	ctx := t.Context()

	for name, guard := range map[string]func() (*Guard, error){
		"GuardForkDocuments": func() (*Guard, error) { return GuardForkDocuments(ctx, "t1", "kb1", "doc-1") },
		"GuardDocumentsByID": func() (*Guard, error) { return GuardDocumentsByID(ctx, []string{"doc-1"}) },
	} {
		g, err := guard()
		if err != nil || g == nil || g.Holds("doc-1") || g.Context(ctx) != ctx {
			t.Errorf("%s = %+v, %v; want the non-nil no-op guard", name, g, err)
			continue
		}
		if err := g.Purge(); err != nil {
			t.Errorf("%s: no-op guard purge = %v", name, err)
		}
		g.Release()
	}
	if locks != 0 {
		t.Errorf("%d run locks taken off fork mode", locks)
	}
	if err := SetVisionDocAvailability(ctx, eng, "t1", "kb1", "doc-1", 0); err != nil {
		t.Errorf("SetVisionDocAvailability = %v", err)
	}
	if err := DeleteDatasetLegacyVision(ctx, eng, "t1", "kb1"); err != nil {
		t.Errorf("DeleteDatasetLegacyVision = %v", err)
	}
	if messages := DropDatasetVisionCollections(ctx, eng, "t1", "kb1"); messages != nil {
		t.Errorf("DropDatasetVisionCollections = %v", messages)
	}
	if len(calls) != 0 {
		t.Errorf("the vision store was reached off fork mode: %v", calls)
	}
}

// The engine's vision-store probe (design D1) answers none off fork mode and
// the store in fork mode.
func TestEngineVisionFollowsForkMode(t *testing.T) {
	client, err := qdrant.NewClient("http://127.0.0.1:1", nil)
	if err != nil {
		t.Fatal(err)
	}
	eng := visionEngine{purgeEngine: &purgeEngine{}, client: client}
	forkmodetest.On(t)
	if engineVision(eng) == nil {
		t.Error("fork mode on: no vision store")
	}
	forkmodetest.Off(t)
	if store := engineVision(eng); store != nil {
		t.Errorf("fork mode off: vision store %v", store)
	}
}
