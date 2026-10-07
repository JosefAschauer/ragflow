package forkindex

import (
	"encoding/json"
	"os"
	"sort"
	"testing"
)

type visionUnitFixture struct {
	Cases []struct {
		Name   string `json:"name"`
		DocID  string `json:"doc_id"`
		From   int    `json:"from_page"`
		To     int    `json:"to_page"`
		Chunks []struct {
			ID           string `json:"id"`
			SourceBlocks string `json:"source_blocks_raw"` // JSON text of the row value
		} `json:"chunks"`
		UnitIDs    []string          `json:"unit_ids"`
		StorageIDs map[string]string `json:"storage_ids"`
	} `json:"cases"`
}

// The fixture is produced by the vendored fork code
// (docs/develop/audits/go_vision_points_20261007/gen_unit_ids.py).
func TestExpectedVisionUnitsMatchForkFixture(t *testing.T) {
	data, err := os.ReadFile("testdata/vision_unit_ids.json")
	if err != nil {
		t.Fatal(err)
	}
	var fx visionUnitFixture
	if err := json.Unmarshal(data, &fx); err != nil {
		t.Fatal(err)
	}
	if len(fx.Cases) < 30 {
		t.Fatalf("fixture has %d cases", len(fx.Cases))
	}
	for _, c := range fx.Cases {
		t.Run(c.Name, func(t *testing.T) {
			chunks := make([]visionChunk, len(c.Chunks))
			for i, ch := range c.Chunks {
				chunks[i] = visionChunk{ID: ch.ID, SourceBlocks: []byte(ch.SourceBlocks)}
			}
			got := expectedVisionUnits(c.DocID, c.From, c.To, chunks)
			var ids []string
			for id := range got {
				ids = append(ids, id)
			}
			sort.Strings(ids)
			want := append([]string(nil), c.UnitIDs...)
			sort.Strings(want)
			if len(ids) != len(want) {
				t.Fatalf("got %d ids %v, want %d %v", len(ids), ids, len(want), want)
			}
			for i := range ids {
				if ids[i] != want[i] {
					t.Fatalf("id %d: got %s want %s\ngot  %v\nwant %v", i, ids[i], want[i], ids, want)
				}
			}
			for id, storage := range c.StorageIDs {
				if g := visionStorageID(id); g != storage {
					t.Fatalf("storage id of %s: got %s want %s", id, g, storage)
				}
			}
		})
	}
}
