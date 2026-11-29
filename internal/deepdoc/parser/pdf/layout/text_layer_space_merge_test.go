package layout

import (
	"slices"
	"strconv"
	"testing"

	pdf "ragflow/internal/deepdoc/parser/pdf/type"
)

// Pins for the text-layer space rule inside a box (LineToTextBox) and at a
// same-line box boundary (AttachLineSpaces + TextMerge), and for Dehyphenate
// leaving merge-restored spaces alone.

// g places one glyph at x0..x1 on the line top..bottom.
func g(text string, x0, x1, top, bottom float64) pdf.TextChar {
	return pdf.TextChar{X0: x0, X1: x1, Top: top, Bottom: bottom, Text: text}
}

// l places one glyph at x0..x1 on the default line 20..30.
func l(text string, x0, x1 float64) pdf.TextChar { return g(text, x0, x1, 20, 30) }

// mergeLine builds one box per glyph group with LineToTextBox, attaches the
// page's whitespace glyphs (every group plus extra) and runs TextMerge.
func mergeLine(groups [][]pdf.TextChar, extra ...pdf.TextChar) []pdf.TextBox {
	var boxes []pdf.TextBox
	var page []pdf.TextChar
	for _, cs := range groups {
		b := LineToTextBox(cs)
		b.LayoutType, b.LayoutNo = pdf.LayoutTypeText, "1"
		boxes = append(boxes, b)
		page = append(page, cs...)
	}
	page = append(page, extra...)
	AttachLineSpaces(boxes, page)
	return TextMerge(boxes, map[int]float64{0: 10})
}

func boxTexts(boxes []pdf.TextBox) []string {
	var out []string
	for _, b := range boxes {
		out = append(out, b.Text)
	}
	return out
}

func TestLineToTextBoxTextLayerSpace(t *testing.T) {
	for _, tc := range []struct {
		name  string
		chars []pdf.TextChar
		want  string
	}{
		// P3: a space after a Ukrainian letter is kept.
		{"P3 kept after ї", []pdf.TextChar{l("ї", 10, 15), l(" ", 15, 18), l("п", 18, 23)}, "ї п"},
		// P4: a space after Han is dropped.
		{"P4 dropped after Han", []pdf.TextChar{l("漢", 10, 20), l(" ", 20, 23), l("字", 23, 33)}, "漢字"},
		// P5: Thai (Line_Break SA) drops the space; the wide gap after it does
		// not bring it back (hasCJK does not cover Thai).
		{"P5 Thai dropped, no geometric space", []pdf.TextChar{l("ก", 10, 15), l(" ", 15, 18), l("ข", 30, 35)}, "กข"},
		// P6: Han + space + Latin: dropped, and no geometric space either.
		{"P6 Han then Latin", []pdf.TextChar{l("漢", 10, 20), l(" ", 20, 23), l("A", 35, 40)}, "漢A"},
		// P18: doubles collapse.
		{"P18 double collapses", []pdf.TextChar{l("a", 10, 15), l(" ", 15, 18), l(" ", 18, 21), l("b", 21, 26)}, "a b"},
		// P18b: the rule governs " " only; an NBSP after Han is kept as it is.
		{"P18b NBSP after Han kept", []pdf.TextChar{l("漢", 10, 20), l("\u00a0", 20, 23), l("字", 23, 33)}, "漢\u00a0字"},
		// A whitespace glyph before any content is kept (FilterWatermarkBoxes
		// sees today's padded text).
		{"leading space kept", []pdf.TextChar{l(" ", 5, 8), l("a", 10, 15)}, " a"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if got := LineToTextBox(tc.chars).Text; got != tc.want {
				t.Errorf("Text = %q, want %q", got, tc.want)
			}
		})
	}
}

func TestLineToTextBoxTextExtent(t *testing.T) {
	box := LineToTextBox([]pdf.TextChar{l(" ", 5, 8), l("a", 10, 15), l(" ", 15, 18), l("b", 20, 25), l(" ", 25, 28)})
	if box.Text != " a b " || box.TextX0 != 10 || box.TextX1 != 25 || box.X0 != 5 || box.X1 != 28 {
		t.Errorf("box = %q text %v..%v box %v..%v, want \" a b \" text 10..25 box 5..28",
			box.Text, box.TextX0, box.TextX1, box.X0, box.X1)
	}
	if blank := LineToTextBox([]pdf.TextChar{l(" ", 5, 8)}); blank.TextX0 != 0 || blank.TextX1 != 0 {
		t.Errorf("whitespace-only box has extent %v..%v, want none", blank.TextX0, blank.TextX1)
	}
}

// P11 (native CharsToBoxes split): the page's line splits at a column-size
// gap next to the space glyph; the glyph stays in a box's text, so the merge
// adds no second space.
func TestCharsToBoxesSplitKeepsOneSpace(t *testing.T) {
	word := func(s string, x0 float64) []pdf.TextChar {
		var out []pdf.TextChar
		for _, r := range s {
			out = append(out, l(string(r), x0, x0+5))
			x0 += 5
		}
		return out
	}
	for _, tc := range []struct {
		name      string
		chars     []pdf.TextChar
		wantBoxes []string
	}{
		{"space at the left box's edge",
			slices.Concat(word("абвгде", 10), []pdf.TextChar{l(" ", 40, 43)}, word("жзийкл", 80)),
			[]string{"абвгде ", "жзийкл"}},
		{"space alone between two gaps",
			slices.Concat(word("абвгде", 10), []pdf.TextChar{l(" ", 70, 73)}, word("жзийкл", 103)),
			[]string{"абвгде", " ", "жзийкл"}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			boxes := CharsToBoxes(slices.Clone(tc.chars), 0, false)
			if got := boxTexts(boxes); !slices.Equal(got, tc.wantBoxes) {
				t.Fatalf("CharsToBoxes = %q, want %q", got, tc.wantBoxes)
			}
			for i := range boxes {
				boxes[i].LayoutType, boxes[i].LayoutNo = pdf.LayoutTypeText, "1"
			}
			AttachLineSpaces(boxes, tc.chars)
			merged := TextMerge(boxes, map[int]float64{0: 10})
			if got := boxTexts(merged); !slices.Equal(got, []string{"абвгде жзийкл"}) {
				t.Errorf("merged = %q, want [\"абвгде жзийкл\"]", got)
			}
		})
	}
}

// P16: chains. Each join reads the glyphs between the merged text's current
// right edge and the next box.
func TestTextMergeSpaceChains(t *testing.T) {
	t.Run("a␠b␠c", func(t *testing.T) {
		out := mergeLine([][]pdf.TextChar{{l("a", 10, 15)}, {l("b", 20, 25)}, {l("c", 30, 35)}},
			l(" ", 16, 19), l(" ", 26, 29))
		if len(out) != 1 || out[0].Text != "a b c" || !slices.Equal(out[0].SameLineSpaces, []int{1, 3}) {
			t.Errorf("merged = %q restored %v, want \"a b c\" [1 3]", boxTexts(out), out[0].SameLineSpaces)
		}
	})
	t.Run("right edge only", func(t *testing.T) {
		out := mergeLine([][]pdf.TextChar{{l("a", 10, 15)}, {l("b", 16, 21)}, {l("c", 30, 35)}}, l(" ", 23, 28))
		if len(out) != 1 || out[0].Text != "ab c" || !slices.Equal(out[0].SameLineSpaces, []int{2}) {
			t.Errorf("merged = %q restored %v, want \"ab c\" [2]", boxTexts(out), out[0].SameLineSpaces)
		}
	})
	t.Run("a␠b then c without a glyph", func(t *testing.T) {
		out := mergeLine([][]pdf.TextChar{{l("a", 10, 15)}, {l("b", 20, 25)}, {l("c", 40, 45)}}, l(" ", 16, 19))
		if len(out) != 1 || out[0].Text != "a bc" || !slices.Equal(out[0].SameLineSpaces, []int{1}) {
			t.Errorf("merged = %q restored %v, want \"a bc\" [1]", boxTexts(out), out[0].SameLineSpaces)
		}
	})
}

// P18c (recorded divergence): a leading in-box space after a Han-ending
// neighbour keeps today's text; the merge adds nothing.
func TestTextMergeLeadingInBoxSpaceAfterHan(t *testing.T) {
	out := mergeLine([][]pdf.TextChar{{l("漢", 10, 20)}, {l(" ", 20, 23), l("字", 23, 33)}})
	if got := boxTexts(out); !slices.Equal(got, []string{"漢 字"}) {
		t.Errorf("merged = %q, want [\"漢 字\"]", got)
	}
}

// P18d: glyphs are points; only a glyph inside the band both boxes share at
// the join counts, not one at the same x on another line that a taller box
// spans.
func TestTextMergeSpaceBand(t *testing.T) {
	t.Run("other line's glyph under a tall box", func(t *testing.T) {
		out := mergeLine([][]pdf.TextChar{
			{g("a", 10, 15, 10, 40)}, {l("b", 20, 25)},
			{g("c", 10, 15, 30, 40)}, {g("d", 20, 25, 30, 40)},
		}, g(" ", 16, 19, 30, 40))
		if got := boxTexts(out); !slices.Equal(got, []string{"ab", "c d"}) {
			t.Errorf("merged = %q, want [\"ab\" \"c d\"]", got)
		}
	})
	t.Run("this line's glyph, other line under a tall box", func(t *testing.T) {
		out := mergeLine([][]pdf.TextChar{
			{l("a", 10, 15)}, {l("b", 20, 25)},
			{g("c", 10, 15, 20, 70)}, {g("d", 20, 25, 40, 50)},
		}, l(" ", 16, 19))
		if got := boxTexts(out); !slices.Equal(got, []string{"a b", "cd"}) {
			t.Errorf("merged = %q, want [\"a b\" \"cd\"]", got)
		}
	})
	// Code review r1 F2: two glyphs with the same x on two lines; each line's
	// boundary takes its own (an x-only dedupe would lose one).
	t.Run("same-x glyphs on two lines, both boundaries", func(t *testing.T) {
		out := mergeLine([][]pdf.TextChar{
			{l("a", 10, 15)}, {l("b", 20, 25)},
			{g("c", 10, 15, 40, 50)}, {g("d", 20, 25, 40, 50)},
		}, l(" ", 16, 19), g(" ", 16, 19, 40, 50))
		if got := boxTexts(out); !slices.Equal(got, []string{"a b", "c d"}) {
			t.Errorf("merged = %q, want [\"a b\" \"c d\"]", got)
		}
	})
}

// P20: a reversed pair (right box first) has an empty interval: no space.
func TestTextMergeReversedPairNoSpace(t *testing.T) {
	out := mergeLine([][]pdf.TextChar{{l("b", 40, 45)}, {l("a", 10, 15)}}, l(" ", 20, 23))
	if got := boxTexts(out); !slices.Equal(got, []string{"ba"}) {
		t.Errorf("merged = %q, want [\"ba\"]", got)
	}
}

// P21: neighbours that do not merge keep their texts.
func TestTextMergeNonMergingNeighboursUnchanged(t *testing.T) {
	for _, tc := range []struct {
		name            string
		layoutNo, colID [2]int
	}{
		{"other layoutno", [2]int{1, 2}, [2]int{0, 0}},
		{"other column", [2]int{1, 1}, [2]int{0, 1}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			a, b := LineToTextBox([]pdf.TextChar{l("a", 10, 15)}), LineToTextBox([]pdf.TextChar{l("b", 20, 25)})
			a.LayoutType, a.LayoutNo, a.ColID = pdf.LayoutTypeText, strconv.Itoa(tc.layoutNo[0]), tc.colID[0]
			b.LayoutType, b.LayoutNo, b.ColID = pdf.LayoutTypeText, strconv.Itoa(tc.layoutNo[1]), tc.colID[1]
			boxes := []pdf.TextBox{a, b}
			AttachLineSpaces(boxes, []pdf.TextChar{l(" ", 16, 19)})
			out := TextMerge(boxes, map[int]float64{0: 10})
			if got := boxTexts(out); !slices.Equal(got, []string{"a", "b"}) || out[0].SameLineSpaces != nil {
				t.Errorf("merged = %q restored %v, want [\"a\" \"b\"] none", got, out[0].SameLineSpaces)
			}
		})
	}
}

// nxt's own restored offsets move by the length of the text in front of it.
func TestTextMergeShiftsNextSameLineSpaces(t *testing.T) {
	a := LineToTextBox([]pdf.TextChar{l("a", 10, 15)})
	bc := LineToTextBox([]pdf.TextChar{l("b", 20, 25), l("c", 30, 35)}) // "b c" by the gap rule
	bc.SameLineSpaces = []int{1}
	a.LayoutType, a.LayoutNo = pdf.LayoutTypeText, "1"
	bc.LayoutType, bc.LayoutNo = pdf.LayoutTypeText, "1"
	boxes := []pdf.TextBox{a, bc}
	AttachLineSpaces(boxes, []pdf.TextChar{l(" ", 16, 19)})
	out := TextMerge(boxes, map[int]float64{0: 10})
	if len(out) != 1 || out[0].Text != "a b c" || !slices.Equal(out[0].SameLineSpaces, []int{1, 3}) {
		t.Errorf("merged = %q restored %v, want \"a b c\" [1 3]", boxTexts(out), out[0].SameLineSpaces)
	}
}

// A box without a recorded text extent (another producer) never gets a
// separator, and a merge with one leaves no extent to restore after.
func TestTextMergeWithoutTextExtent(t *testing.T) {
	bare := pdf.TextBox{X0: 20, X1: 25, Top: 20, Bottom: 30, Text: "b", LayoutType: pdf.LayoutTypeText, LayoutNo: "1"}
	a := LineToTextBox([]pdf.TextChar{l("a", 10, 15)})
	c := LineToTextBox([]pdf.TextChar{l("c", 30, 35)})
	for _, x := range []*pdf.TextBox{&a, &c} {
		x.LayoutType, x.LayoutNo = pdf.LayoutTypeText, "1"
	}
	boxes := []pdf.TextBox{a, bare, c}
	AttachLineSpaces(boxes, []pdf.TextChar{l(" ", 16, 19), l(" ", 26, 29)})
	out := TextMerge(boxes, map[int]float64{0: 10})
	if got := boxTexts(out); !slices.Equal(got, []string{"abc"}) {
		t.Errorf("merged = %q, want [\"abc\"]", got)
	}
}

// TextMerge must not write through to the input boxes' slices.
func TestTextMergeDoesNotAliasInput(t *testing.T) {
	a := LineToTextBox([]pdf.TextChar{l("a", 10, 15)})
	b := LineToTextBox([]pdf.TextChar{l("b", 20, 25)})
	a.LayoutType, a.LayoutNo = pdf.LayoutTypeText, "1"
	b.LayoutType, b.LayoutNo = pdf.LayoutTypeText, "1"
	a.SameLineSpaces = make([]int, 0, 4)
	boxes := []pdf.TextBox{a, b}
	AttachLineSpaces(boxes, []pdf.TextChar{l(" ", 16, 19)})
	out := TextMerge(boxes, map[int]float64{0: 10})
	if out[0].Text != "a b" || len(boxes[0].SameLineSpaces) != 0 || boxes[0].SameLineSpaces[:1][0] != 0 {
		t.Errorf("merged %q, input restored %v (backing %v)", out[0].Text, boxes[0].SameLineSpaces, boxes[0].SameLineSpaces[:1])
	}
}

// P22: Dehyphenate leaves a hyphen before a merge-restored space alone and
// rejoins every other line-break hyphen as before.
func TestDehyphenateSameLineSpaces(t *testing.T) {
	word := func(s string, x0 float64) []pdf.TextChar {
		var out []pdf.TextChar
		for _, r := range s {
			out = append(out, l(string(r), x0, x0+5))
			x0 += 5
		}
		return out
	}
	t.Run("merge-restored pre- | and post-", func(t *testing.T) {
		merged := mergeLine([][]pdf.TextChar{word("pre-", 10), slices.Concat(word("and", 33), []pdf.TextChar{l(" ", 48, 51)}, word("post-", 51))},
			l(" ", 30, 33))
		out := Dehyphenate(merged)
		if len(out) != 1 || out[0].Text != "pre- and post-" {
			t.Errorf("Dehyphenate = %q, want [\"pre- and post-\"]", boxTexts(out))
		}
	})
	t.Run("in-box encoded pre- and (RC-343: same-line evidence)", func(t *testing.T) {
		box := LineToTextBox(slices.Concat(word("pre-", 10), []pdf.TextChar{l(" ", 30, 33)}, word("and", 33)))
		out := Dehyphenate([]pdf.TextBox{box})
		if out[0].Text != "pre- and" {
			t.Errorf("Dehyphenate = %q, want \"pre- and\"", out[0].Text)
		}
	})
	for _, tc := range []struct {
		name         string
		text         string
		restored     []int
		want         string
		wantRestored []int
	}{
		// Garbage cleaning runs first and shifts the restored offset.
		{"FFFD before a restored hyphen", "a\ufffdb pre- and", []int{len("a\ufffdb pre-")}, "ab pre- and", []int{len("ab pre-")}},
		// A restored space the garbage pass consumes is dropped with it.
		{"restored space eaten by FFFD", "pre\ufffd cip", []int{len("pre\ufffd")}, "precip", nil},
		// Without restored spaces the passes behave as before, in order.
		{"line break after FFFD removal", "re- \ufffdcovery", nil, "recovery", nil},
		{"soft hyphen before a hyphen", "a\u00ad- b", nil, "ab", nil},
		{"in-box re- covery", "re- covery", nil, "recovery", nil},
		{"restored elsewhere", "re- covery and", []int{len("re- covery")}, "recovery and", []int{len("recovery")}},
		// A kept restored match frees its right letter for the next match
		// (code review r1 F1): "a-" | "b- c" → "a- bc".
		{"overlap after a kept match", "a- b- c", []int{len("a-")}, "a- bc", []int{len("a-")}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			got, gotRestored := cleanIntraWordHyphens(tc.text, tc.restored)
			if got != tc.want || !slices.Equal(gotRestored, tc.wantRestored) {
				t.Errorf("cleanIntraWordHyphens(%q, %v) = %q %v, want %q %v", tc.text, tc.restored, got, gotRestored, tc.want, tc.wantRestored)
			}
		})
	}
	t.Run("offsets follow joinBrokenHyphen", func(t *testing.T) {
		prev := mkHyphenBox("foo-", 100, 1, 1)
		curr := mkHyphenBox("bar pre- and", 112, 1, 1)
		curr.SameLineSpaces = []int{len("bar pre-")}
		out := Dehyphenate([]pdf.TextBox{prev, curr})
		if len(out) != 1 || out[0].Text != "foobar pre- and" || !slices.Equal(out[0].SameLineSpaces, []int{len("foobar pre-")}) {
			t.Errorf("Dehyphenate = %q restored %v, want \"foobar pre- and\" [%d]", boxTexts(out), out[0].SameLineSpaces, len("foobar pre-"))
		}
	})
}
