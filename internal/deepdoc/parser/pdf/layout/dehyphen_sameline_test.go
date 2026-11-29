package layout

import (
	"math"
	"slices"
	"testing"

	pdf "ragflow/internal/deepdoc/parser/pdf/type"
)

// RC-343: LineToTextBox records the whitespace it writes between two
// same-line content glyphs in SameLineSpaces, and Dehyphenate leaves a hyphen
// before such a space alone. Whitespace without that evidence is rejoined as
// before. One cell per input shape (design audits/rc343_inbox_hyphen_20261129).
func TestLineToTextBoxSameLineSpaces(t *testing.T) {
	word := func(s string, x0, top, bottom float64) []pdf.TextChar {
		var out []pdf.TextChar
		for _, r := range s {
			out = append(out, g(string(r), x0, x0+5, top, bottom))
			x0 += 5
		}
		return out
	}
	for _, tc := range []struct {
		name      string
		chars     []pdf.TextChar
		wantText  string
		wantSpace []int
		wantDehyp string
	}{
		{
			name:      "P1 encoded space between same-line glyphs",
			chars:     slices.Concat(word("pre-", 10, 20, 30), []pdf.TextChar{l(" ", 30, 33)}, word("and", 33, 20, 30)),
			wantText:  "pre- and",
			wantSpace: []int{4},
			wantDehyp: "pre- and",
		},
		{
			name:      "P2 geometric gap between same-line glyphs",
			chars:     slices.Concat(word("pre-", 10, 20, 30), word("and", 40, 20, 30)),
			wantText:  "pre- and",
			wantSpace: []int{4},
			wantDehyp: "pre- and",
		},
		{
			name:      "P4 tab glyph on one line",
			chars:     slices.Concat(word("a-", 10, 20, 30), []pdf.TextChar{l("\t", 20, 23)}, word("b", 23, 20, 30)),
			wantText:  "a-\tb",
			wantSpace: []int{2},
			wantDehyp: "a-\tb",
		},
		{
			name:      "P4b newline glyph is not same-line evidence",
			chars:     slices.Concat(word("re-", 10, 20, 30), []pdf.TextChar{l("\n", 25, 26)}, word("covery", 26, 20, 30)),
			wantText:  "re-\ncovery",
			wantSpace: nil,
			wantDehyp: "recovery",
		},
		{
			name: "P4c zero-height glyph before the space gives no evidence",
			chars: slices.Concat(word("pre", 10, 20, 30), []pdf.TextChar{g("-", 25, 30, 25, 25), l(" ", 30, 33)},
				word("and", 33, 20, 30)),
			wantText:  "pre- and",
			wantSpace: nil,
			wantDehyp: "preand",
		},
		{
			name: "P4d below-half overlap gives no evidence",
			// "-" spans 20..30, "a" 27..37: overlap 3 < 5.
			chars:     slices.Concat(word("pre-", 10, 20, 30), []pdf.TextChar{l(" ", 30, 33)}, word("and", 33, 27, 37)),
			wantText:  "pre- and",
			wantSpace: nil,
			wantDehyp: "preand",
		},
		{
			name:      "P5 leading and trailing whitespace glyphs",
			chars:     slices.Concat([]pdf.TextChar{l(" ", 5, 8)}, word("a-", 10, 20, 30), []pdf.TextChar{l(" ", 20, 23)}),
			wantText:  " a- ",
			wantSpace: nil,
			wantDehyp: " a- ",
		},
		{
			name:      "P5 offset after a multi-byte rune",
			chars:     slices.Concat(word("é-", 10, 20, 30), []pdf.TextChar{l(" ", 20, 23)}, word("b", 23, 20, 30)),
			wantText:  "é- b",
			wantSpace: []int{len("é-")},
			wantDehyp: "é- b",
		},
	} {
		t.Run(tc.name, func(t *testing.T) {
			box := LineToTextBox(tc.chars)
			if box.Text != tc.wantText || !slices.Equal(box.SameLineSpaces, tc.wantSpace) {
				t.Fatalf("LineToTextBox = %q %v, want %q %v", box.Text, box.SameLineSpaces, tc.wantText, tc.wantSpace)
			}
			if out := Dehyphenate([]pdf.TextBox{box}); out[0].Text != tc.wantDehyp {
				t.Fatalf("Dehyphenate = %q, want %q", out[0].Text, tc.wantDehyp)
			}
		})
	}
}

func TestSameLineGlyphsDegenerateGeometry(t *testing.T) {
	ok := g("a", 0, 5, 20, 30)
	for _, tc := range []struct {
		name string
		b    pdf.TextChar
	}{
		{"zero height", g("b", 6, 9, 25, 25)},
		{"negative height", g("b", 6, 9, 30, 20)},
		{"NaN", g("b", 6, 9, math.NaN(), 30)},
		{"Inf", g("b", 6, 9, 20, math.Inf(1))},
		{"touching", g("b", 6, 9, 30, 40)},
	} {
		if sameLineGlyphs(ok, tc.b) {
			t.Errorf("%s: sameLineGlyphs = true, want false", tc.name)
		}
	}
	// Finite coordinates whose height overflows to +Inf.
	huge := g("a", 0, 5, -1e308, 1e308)
	if sameLineGlyphs(huge, huge) {
		t.Error("overflowing height: sameLineGlyphs = true, want false")
	}
}

// P6: TextMerge shifts nxt's LineToTextBox offsets with its text and keeps
// cur's; the restored separator sits between them.
func TestTextMergeCarriesLineToTextBoxOffsets(t *testing.T) {
	merged := mergeLine([][]pdf.TextChar{
		{l("a", 10, 15), l(" ", 15, 18), l("b", 18, 23)},
		{l("c", 30, 35), l(" ", 35, 38), l("d", 38, 43)},
	}, l(" ", 25, 28))
	if len(merged) != 1 || merged[0].Text != "a b c d" || !slices.Equal(merged[0].SameLineSpaces, []int{1, 3, 5}) {
		t.Fatalf("merged = %q %v, want \"a b c d\" [1 3 5]", boxTexts(merged), merged[0].SameLineSpaces)
	}
}

// P8: a join whose whitespace already sits at a box edge carries no glyph
// evidence (TextMerge compares box centres), so the hyphen before it is
// rejoined as today (design v3, recorded residual).
func TestDehyphenateJoinEdgeWhitespaceResidual(t *testing.T) {
	for _, tc := range []struct {
		name string
		cur  pdf.TextBox
		nxt  pdf.TextBox
	}{
		{"space at cur's end", pdf.TextBox{Text: "pre- "}, pdf.TextBox{Text: "and"}},
		{"space at nxt's start", pdf.TextBox{Text: "pre-"}, pdf.TextBox{Text: " and"}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			boxes := []pdf.TextBox{tc.cur, tc.nxt}
			for i := range boxes {
				boxes[i].LayoutType, boxes[i].LayoutNo = pdf.LayoutTypeText, "1"
				boxes[i].Top, boxes[i].Bottom = 20, 30
				boxes[i].X0, boxes[i].X1 = float64(10+30*i), float64(30+30*i)
			}
			merged := TextMerge(boxes, map[int]float64{0: 10})
			if len(merged) != 1 || merged[0].Text != "pre- and" || len(merged[0].SameLineSpaces) != 0 {
				t.Fatalf("merged = %q %v, want \"pre- and\" none", boxTexts(merged), merged[0].SameLineSpaces)
			}
			if out := Dehyphenate(merged); out[0].Text != "preand" {
				t.Fatalf("Dehyphenate = %q, want \"preand\"", out[0].Text)
			}
		})
	}
}
