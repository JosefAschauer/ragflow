package engine

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"reflect"
	"strings"
	"sync"
	"testing"

	"ragflow/internal/engine/qdrant"
	"ragflow/internal/forkmode/forkmodetest"
)

// S9 (RC-731): the maps SwitchChunks sends for a fork dataset, read from the
// shared golden, reach the bounded engine through the real router and succeed;
// the upstream store is never called.
func TestRC731S9_SwitchMapsThroughTheRouterReachTheBoundedEngine(t *testing.T) {
	forkmodetest.On(t)
	raw, err := os.ReadFile("qdrant/testdata/rc731_switch_maps.json")
	if err != nil {
		t.Fatal(err)
	}
	var golden struct {
		Switch struct {
			Condition map[string]interface{} `json:"condition"`
			Value     map[string]interface{} `json:"value"`
		} `json:"switch"`
	}
	if err := json.Unmarshal(raw, &golden); err != nil {
		t.Fatal(err)
	}

	var mu sync.Mutex
	var calls []string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		mu.Lock()
		calls = append(calls, r.Method+" "+r.URL.Path)
		mu.Unlock()
		w.Header().Set("Content-Type", "application/json")
		if strings.HasSuffix(r.URL.Path, "/exists") {
			_, _ = w.Write([]byte(`{"status":"ok","result":{"exists":true}}`))
			return
		}
		_, _ = w.Write([]byte(`{"status":"ok","result":{"status":"completed"}}`))
	}))
	t.Cleanup(server.Close)
	client, err := qdrant.NewClient(server.URL, server.Client())
	if err != nil {
		t.Fatal(err)
	}
	f := newRouterFixture(t)
	f.router.bounded = qdrant.NewDocEngine(client, func(context.Context, string) error { return nil })

	if err := f.router.UpdateChunks(t.Context(), golden.Switch.Condition, golden.Switch.Value, routerIndex, routerFork); err != nil {
		t.Fatalf("router UpdateChunks of the switch maps: %v", err)
	}
	mu.Lock()
	defer mu.Unlock()
	if want := []string{"GET /collections/ragflow_t1/exists", "POST /collections/ragflow_t1/points/payload"}; !reflect.DeepEqual(calls, want) {
		t.Fatalf("bounded requests %v, want %v", calls, want)
	}
	if got := f.store.recorded(); len(got) != 0 {
		t.Fatalf("upstream store called: %v", got)
	}
}
