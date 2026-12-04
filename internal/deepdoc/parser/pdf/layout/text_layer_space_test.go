package layout

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strconv"
	"testing"
)

// testdata/text_layer_space_cells.json holds the fork pin's 56 vectors
// (test_text_layer_space_rc129c1.py, fork 11db0f569) and six lab cells.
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
	if len(golden.Cells) != 62 {
		t.Fatalf("cells = %d, want 62 (56 fork vectors + 6 lab cells)", len(golden.Cells))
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

// testdata/rc408_wrap_cells.json holds the fork pin's 40 separator cells
// (test_rc408_wrap_separator.py, fork e167b23bc) and row 11 (an empty right
// side). vision_sidecar/test_rc408_wrap_separator.py runs the same cells
// against the vendored RAGFlowPdfParser._wrap_separator.
func TestWrapSeparatorCells(t *testing.T) {
	data, err := os.ReadFile(filepath.Join("testdata", "rc408_wrap_cells.json"))
	if err != nil {
		t.Fatal(err)
	}
	var golden struct {
		Cells []struct {
			ID    string `json:"id"`
			Left  string `json:"left"`
			Right string `json:"right"`
			Sep   string `json:"sep"`
		} `json:"cells"`
	}
	if err := json.Unmarshal(data, &golden); err != nil {
		t.Fatal(err)
	}
	spaced := 0
	for _, c := range golden.Cells {
		if c.Sep == " " {
			spaced++
		}
	}
	if len(golden.Cells) != 41 || spaced != 16 {
		t.Fatalf("cells = %d with %d spaced, want 41 (40 fork cells + row 11) with 16 spaced", len(golden.Cells), spaced)
	}
	for _, c := range golden.Cells {
		t.Run(c.ID, func(t *testing.T) {
			if got := wrapSeparator(c.Left, c.Right); got != c.Sep {
				t.Errorf("wrapSeparator(%s, %s) = %q, want %q", strconv.QuoteToASCII(c.Left), strconv.QuoteToASCII(c.Right), got, c.Sep)
			}
		})
	}
}
