package handler

import (
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"testing"

	"ragflow/internal/service"
)

// The upstream create and update goldens (unit 7 G1) are the web's request
// bodies: the lab web's Jest tests assert the upstream create dialog, the
// settings save and the list rename send exactly these, and
// internal/service/dataset runs them through the services. This tier pins the
// route's own half: every key passes the route's allow-list and survives the
// decode into the request the service receives, unchanged.
var upstreamGoldens = map[string]bool{ // name -> create route
	"upstream_create_builtin.json":  true,
	"upstream_create_pipeline.json": true,
	"upstream_update_builtin.json":  false,
	"upstream_update_pipeline.json": false,
	"upstream_rename.json":          false,
}

func TestUpstreamGoldensPassTheRoutes(t *testing.T) {
	for name, create := range upstreamGoldens {
		t.Run(name, func(t *testing.T) {
			body, err := os.ReadFile(filepath.Join("..", "service", "dataset", "testdata", name))
			if err != nil {
				t.Fatal(err)
			}
			var raw map[string]any
			if err := json.Unmarshal(body, &raw); err != nil {
				t.Fatal(err)
			}
			allowed := updateDatasetAllowedFields
			var req any = &service.UpdateDatasetRequest{}
			if create {
				allowed, req = createDatasetAllowedFields, &service.CreateDatasetRequest{}
			}
			for key := range raw {
				if !allowed[key] {
					t.Errorf("%s is refused by the route's allow-list", key)
				}
			}
			if err := json.Unmarshal(body, req); err != nil {
				t.Fatalf("decode: %v", err)
			}
			// What the service receives, rendered back: every golden key, same value.
			again, err := json.Marshal(req)
			if err != nil {
				t.Fatal(err)
			}
			var got map[string]any
			if err := json.Unmarshal(again, &got); err != nil {
				t.Fatal(err)
			}
			for key, want := range raw {
				if !reflect.DeepEqual(got[key], want) {
					t.Errorf("%s reaches the service as %#v; want %#v", key, got[key], want)
				}
			}
		})
	}
}
