package pdf

import (
	"slices"
	"testing"

	lyt "ragflow/internal/deepdoc/parser/pdf/layout"
	pdf "ragflow/internal/deepdoc/parser/pdf/type"
	util "ragflow/internal/deepdoc/parser/pdf/util"
)

// RC-343 P3: a multi-line detect box's glyphs go through the real Y-first sort
// (buildTextBoxes) and LineToTextBox. A space at the line break has no
// same-line evidence, so Dehyphenate still rejoins the line-break hyphen.
func TestSameLineSpacesMultiLineDetectBox(t *testing.T) {
	glyph := func(s string, x0, top float64) pdf.TextChar {
		return pdf.TextChar{X0: x0, X1: x0 + 5, Top: top, Bottom: top + 10, Text: s}
	}
	word := func(s string, x0, top float64) []pdf.TextChar {
		var out []pdf.TextChar
		for _, r := range s {
			out = append(out, glyph(string(r), x0, top))
			x0 += 5
		}
		return out
	}
	for _, tc := range []struct {
		name  string
		chars []pdf.TextChar
	}{
		{"encoded space at the line end", slices.Concat(word("covery", 10, 12), word("re-", 10, 0),
			[]pdf.TextChar{{X0: 25, X1: 28, Top: 0, Bottom: 10, Text: " "}})},
		{"indented second line (geometric gap across the break)", slices.Concat(word("covery", 40, 12), word("re-", 10, 0))},
	} {
		t.Run(tc.name, func(t *testing.T) {
			chars := slices.Clone(tc.chars)
			sortCharsYFirstly(chars, util.MedianCharHeight(chars))
			box := lyt.LineToTextBox(chars)
			if box.Text != "re- covery" || len(box.SameLineSpaces) != 0 {
				t.Fatalf("LineToTextBox = %q %v, want \"re- covery\" none", box.Text, box.SameLineSpaces)
			}
			if out := lyt.Dehyphenate([]pdf.TextBox{box}); out[0].Text != "recovery" {
				t.Fatalf("Dehyphenate = %q, want \"recovery\"", out[0].Text)
			}
		})
	}
}

// RC-343 P7: buildTextBoxes copies LineToTextBox's offsets onto the detect
// box; a box whose glyph text is cleared (garbled) and OCR-filled has none.
func TestSameLineSpacesBuildTextBoxes(t *testing.T) {
	ocrBox := []pdf.OCRBox{{X0: 0, Y0: 0, X1: 90, Y1: 0, X2: 90, Y2: 120, X3: 0, Y3: 120}}
	t.Run("char text keeps its offsets", func(t *testing.T) {
		p := NewParser(pdf.DefaultParserConfig())
		mock := &MockDocAnalyzer{Healthy: true, OCRBoxes: ocrBox, OCRTexts: []pdf.OCRText{{Text: "unused", Confidence: 0.9}}}
		chars := []pdf.TextChar{
			{X0: 2, X1: 8, Top: 2, Bottom: 35, Text: "a"},
			{X0: 8, X1: 12, Top: 2, Bottom: 35, Text: "-"},
			{X0: 12, X1: 16, Top: 2, Bottom: 35, Text: " "},
			{X0: 16, X1: 22, Top: 2, Bottom: 35, Text: "b"},
		}
		boxes := p.ocrMergeChars(t.Context(), testPageImg(), chars, mock, 0, pdf.DlaScale)
		if len(boxes) != 1 || boxes[0].Text != "a- b" || !slices.Equal(boxes[0].SameLineSpaces, []int{2}) {
			t.Fatalf("boxes = %+v, want one \"a- b\" [2]", boxes)
		}
	})
	t.Run("garbled glyph text OCR-filled has none", func(t *testing.T) {
		p := NewParser(pdf.DefaultParserConfig())
		mock := &MockDocAnalyzer{Healthy: true, OCRBoxes: ocrBox, OCRTexts: []pdf.OCRText{{Text: "pre- and", Confidence: 0.95}}}
		pua := func(r rune, x0 float64) pdf.TextChar {
			return pdf.TextChar{X0: x0, X1: x0 + 6, Top: 2, Bottom: 35, Text: string(r)}
		}
		chars := []pdf.TextChar{
			pua(0xF0123, 2), pua(0xF0124, 8),
			{X0: 14, X1: 17, Top: 2, Bottom: 35, Text: " "},
			pua(0xF0456, 17), {X0: 23, X1: 29, Top: 2, Bottom: 35, Text: "a"},
		}
		if lb := lyt.LineToTextBox(chars); len(lb.SameLineSpaces) == 0 {
			t.Fatalf("precondition: the glyph text carries offsets, got %q %v", lb.Text, lb.SameLineSpaces)
		}
		boxes := p.ocrMergeChars(t.Context(), testPageImg(), chars, mock, 0, pdf.DlaScale)
		if len(boxes) != 1 || boxes[0].Text != "pre- and" || boxes[0].SameLineSpaces != nil {
			t.Fatalf("boxes = %+v, want one OCR \"pre- and\" with no offsets", boxes)
		}
		if out := lyt.Dehyphenate(boxes); out[0].Text != "preand" {
			t.Fatalf("Dehyphenate = %q, want \"preand\" (OCR text: no evidence, today's rejoin)", out[0].Text)
		}
	})
}
