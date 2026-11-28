package layout

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strconv"
	"testing"
)

// testdata/text_layer_space_cells.json holds the fork pin's 56 vectors
// (test_text_layer_space_rc129c1.py, fork 11db0f569) and three lab cells.
// vision_sidecar/test_text_layer_space.py runs the same cells against the
// vendored Python helper.
func TestKeepsTextLayerSpaceCells(t *testing.T) {
	data, err := os.ReadFile(filepath.Join("testdata", "text_layer_space_cells.json"))
	if err != nil {
		t.Fatal(err)
	}
	var golden struct {
		Cells []struct {
			Prev string `json:"prev"`
			Keep bool   `json:"keep"`
		} `json:"cells"`
	}
	if err := json.Unmarshal(data, &golden); err != nil {
		t.Fatal(err)
	}
	if len(golden.Cells) < 59 {
		t.Fatalf("cells = %d, want at least 59 (56 fork vectors + 3 lab cells)", len(golden.Cells))
	}
	for i, c := range golden.Cells {
		t.Run(strconv.Itoa(i)+"_"+strconv.QuoteToASCII(c.Prev), func(t *testing.T) {
			if got := KeepsTextLayerSpace(c.Prev); got != c.Keep {
				t.Errorf("KeepsTextLayerSpace(%s) = %v, want %v", strconv.QuoteToASCII(c.Prev), got, c.Keep)
			}
		})
	}
}

func TestIsTextLayerSpace(t *testing.T) {
	// str.isspace: Zs, the C0/C1 whitespace controls and the line/paragraph separators; not ZWSP or U+180E.
	for r, want := range map[rune]bool{
		' ': true, '\t': true, '\n': true, 0x1c: true, 0x85: true, 0xa0: true, 0x2028: true, 0x3000: true,
		'a': false, 0x200b: false, 0x180e: false, 0xfeff: false,
	} {
		if got := IsTextLayerSpace(r); got != want {
			t.Errorf("IsTextLayerSpace(%U) = %v, want %v", r, got, want)
		}
	}
}

func TestTextLayerSpaceTableRecordsItsSource(t *testing.T) {
	if textLayerSpace.Regex == "" || textLayerSpace.Unicodedata == "" {
		t.Fatalf("table without regex / unicodedata versions: %q %q", textLayerSpace.Regex, textLayerSpace.Unicodedata)
	}
}
