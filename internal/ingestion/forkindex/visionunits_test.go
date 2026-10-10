package forkindex

import (
	"encoding/json"
	"os"
	"sort"
	"strconv"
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

// int() and repr() of a str answer as production's Python (Unicode 15.1),
// not as Go's newer tables: int() does not skip U+001C..U+001F and refuses
// U+11BF1 (a digit only from 16.0 on); repr() escapes U+1C89 (unassigned in
// 15.1) and a lone surrogate.
func TestPythonIntAndReprOfStr(t *testing.T) {
	for in, want := range map[string]string{" 12\t": "12", "\U00000665": "5", "\U0000ff11_0": "10",
		"\x1c5": "", "5\x1f": "", "\U00011bf1": "", "\xed\xa0\x80": "", "1__0": ""} {
		n, ok := pyInt(in)
		switch {
		case want == "" && ok:
			t.Errorf("pyInt(%+q) = %v, want ValueError", in, n)
		case want != "" && (!ok || n.String() != want):
			t.Errorf("pyInt(%+q) = %v, %v; want %s", in, n, ok, want)
		}
	}
	for in, want := range map[string]string{"\U00001c89": `'\` + `u1c89'`, "\U00011bf1": `'\U00011bf1'`,
		"\xed\xa0\x80": `'\` + `ud800'`, "\U000000e9\U000000a0": `'` + "\U000000e9" + `\xa0'`} {
		if got := pyStringRepr(in); got != want {
			t.Errorf("pyStringRepr(%+q) = %s, want %s", in, got, want)
		}
	}
}

// Structural units exist only for pages inside (fromPage, toPage]: the fork
// builds them from the rendered pages only, and each id records the chunk,
// block and page it was derived from.
func TestClassifyVisionUnitsFiltersStructuralPagesToTheRange(t *testing.T) {
	chunks := []visionChunk{{ID: "c1", SourceBlocks: []byte(`[{"id":"b","positions":[[1,0,0,1,1],[2,0,0,1,1],[3,0,0,1,1],[0,0,0,1,1],[7,0,0,1,1]]}]`)}}
	set := classifyVisionUnits("d", 1, 3, chunks)
	if len(set.structural) != 2 {
		t.Fatalf("structural = %v, want pages 2 and 3 only", set.structural)
	}
	for _, page := range []int{2, 3} {
		id := visionUnitHash("vision::d::block::c1::b::" + strconv.Itoa(page))
		if got := set.structural[id]; got != (structuralUnit{chunkID: "c1", blockID: "b", page: page}) {
			t.Fatalf("page %d unit = %+v", page, got)
		}
	}
}
