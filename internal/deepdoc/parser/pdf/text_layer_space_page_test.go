package pdf

import (
	"fmt"
	"image"
	"slices"
	"testing"

	lyt "ragflow/internal/deepdoc/parser/pdf/layout"
	pdf "ragflow/internal/deepdoc/parser/pdf/type"
)

// Pins for the encoded word space at a same-line box boundary (RC-329): a
// space glyph the PDF encodes between two boxes that no box consumed is
// restored where the boxes merge, from the glyph's position, and only there.
// Each case runs one page through processPageBoxes (detection path, mock
// analyzer), then TextMerge, FinalReadingOrderMerge and Dehyphenate as
// buildLayout does.

const spaceLineTop, spaceLineBottom = 20.0, 30.0

// spaceGlyph places one glyph of text on the fixture line at x0..x1.
func spaceGlyph(text string, x0, x1 float64) pdf.TextChar {
	return pdf.TextChar{X0: x0, X1: x1, Top: spaceLineTop, Bottom: spaceLineBottom, Text: text}
}

// spaceWord places the runes of word on the fixture line from x0, each w wide.
func spaceWord(word string, x0, w float64) []pdf.TextChar {
	var out []pdf.TextChar
	for _, r := range word {
		out = append(out, spaceGlyph(string(r), x0, x0+w))
		x0 += w
	}
	return out
}

// spaceDetect is a detection on the fixture line from x0 to x1 (PDF points).
type spaceDetect struct{ x0, x1, top, bottom float64 }

func onLine(x0, x1 float64) spaceDetect {
	return spaceDetect{x0, x1, spaceLineTop, spaceLineBottom}
}

type spacePageResult struct {
	page   []pdf.TextBox // processPageBoxes output
	merged []pdf.TextBox // after TextMerge, FinalReadingOrderMerge, Dehyphenate
}

func runSpacePage(t *testing.T, pg int, detect []spaceDetect, ocrText string, chars ...[]pdf.TextChar) spacePageResult {
	t.Helper()
	s := pdf.DlaScale
	mock := &MockDocAnalyzer{Healthy: true}
	for _, d := range detect {
		mock.OCRBoxes = append(mock.OCRBoxes, pdf.OCRBox{
			X0: d.x0 * s, Y0: d.top * s, X1: d.x1 * s, Y1: d.top * s,
			X2: d.x1 * s, Y2: d.bottom * s, X3: d.x0 * s, Y3: d.bottom * s,
		})
	}
	if ocrText != "" {
		mock.OCRTexts = []pdf.OCRText{{Text: ocrText, Confidence: 0.9}}
	}
	var all []pdf.TextChar
	for _, cs := range chars {
		all = append(all, cs...)
	}
	for i := range all {
		all[i].PageNumber = pg
	}
	img := image.NewRGBA(image.Rect(0, 0, int(200*s), int(100*s)))
	p := NewParser(pdf.DefaultParserConfig())
	boxes, _, used := p.processPageBoxes(t.Context(), img, all, pg, nil, false, mock, s)
	if !used {
		t.Fatalf("detection path not taken; boxes %+v", boxes)
	}
	page := slices.Clone(boxes)
	for i := range boxes {
		boxes[i].LayoutType, boxes[i].LayoutNo = pdf.LayoutTypeText, "1"
	}
	merged := lyt.TextMerge(boxes, map[int]float64{pg: 10})
	merged = lyt.FinalReadingOrderMerge(merged)
	merged = lyt.Dehyphenate(merged)
	return spacePageResult{page: page, merged: merged}
}

func (r spacePageResult) texts() []string {
	var out []string
	for _, b := range r.merged {
		out = append(out, b.Text)
	}
	return out
}

func (r spacePageResult) pageTexts() []string {
	var out []string
	for _, b := range r.page {
		out = append(out, b.Text)
	}
	return out
}

// expectSpaceMerge checks the page boxes before the merge (so each case
// exercises the boundary it names) and the merged line with its restored
// separator offsets.
func expectSpaceMerge(t *testing.T, r spacePageResult, wantPage []string, wantText string, wantRestored []int) {
	t.Helper()
	if got := r.pageTexts(); !slices.Equal(got, wantPage) {
		t.Fatalf("page boxes = %q, want %q", got, wantPage)
	}
	if len(r.merged) != 1 {
		t.Fatalf("merged = %q, want one line", r.texts())
	}
	if r.merged[0].Text != wantText {
		t.Errorf("merged text = %q, want %q", r.merged[0].Text, wantText)
	}
	if !slices.Equal(r.merged[0].SameLineSpaces, wantRestored) {
		t.Errorf("SameLineSpaces = %v, want %v", r.merged[0].SameLineSpaces, wantRestored)
	}
}

var (
	ukLeft  = func() []pdf.TextChar { return spaceWord("рукописної", 10, 5) } // 10..60
	ukRight = func() []pdf.TextChar { return spaceWord("па", 63, 5) }         // 63..73
	ukGap   = func() []pdf.TextChar { return []pdf.TextChar{spaceGlyph(" ", 60, 63)} }
)

// P7: the space glyph sits in the gap between two detections; neither box
// consumes it. On page index 0 and 1 (boxes and glyphs are page-local).
func TestTextLayerSpaceGapBetweenDetections(t *testing.T) {
	for _, pg := range []int{0, 1} {
		t.Run(fmt.Sprintf("page index %d", pg), func(t *testing.T) {
			r := runSpacePage(t, pg, []spaceDetect{onLine(9, 60), onLine(63, 74)}, "", ukLeft(), ukGap(), ukRight())
			expectSpaceMerge(t, r, []string{"рукописної", "па"}, "рукописної па", []int{len("рукописної")})
		})
	}
}

// P8: the glyph overlaps the left detection more: it is that box's trailing
// in-box space, kept by the rule; the merge adds none.
func TestTextLayerSpaceInLeftBoxEdge(t *testing.T) {
	r := runSpacePage(t, 0, []spaceDetect{onLine(9, 61.5), onLine(62, 74)}, "", ukLeft(), ukGap(), ukRight())
	expectSpaceMerge(t, r, []string{"рукописної ", "па"}, "рукописної па", nil)
}

// P9: the glyph is the right box's leading in-box space (kept as today); the
// merge adds none.
func TestTextLayerSpaceInRightBoxEdge(t *testing.T) {
	r := runSpacePage(t, 0, []spaceDetect{onLine(9, 60), onLine(61, 74)}, "", ukLeft(), ukGap(), ukRight())
	expectSpaceMerge(t, r, []string{"рукописної", " па"}, "рукописної па", nil)
}

// P10: detection on the left, the right word uncovered by any detection.
func TestTextLayerSpaceDetectionToUncoveredRun(t *testing.T) {
	r := runSpacePage(t, 0, []spaceDetect{onLine(9, 60)}, "", ukLeft(), ukGap(), ukRight())
	expectSpaceMerge(t, r, []string{"рукописної", "па"}, "рукописної па", []int{len("рукописної")})
}

// P11 (uncovered runs): both words outside every detection; the uncovered
// stream drops the glyph (decision 3) and splits at the column-size gap. A
// detection on another line keeps the page on the detection path.
func TestTextLayerSpaceUncoveredRunToUncoveredRun(t *testing.T) {
	other := []pdf.TextChar{{X0: 10, X1: 15, Top: 50, Bottom: 60, Text: "x"}}
	r := runSpacePage(t, 0, []spaceDetect{{9, 16, 50, 60}}, "",
		spaceWord("абвгде", 10, 5), []pdf.TextChar{spaceGlyph(" ", 55, 58)}, spaceWord("жзийкл", 73, 5), other)
	if got := r.pageTexts(); !slices.Equal(got, []string{"абвгде", "жзийкл", "x"}) {
		t.Fatalf("page boxes = %q, want the two runs split and the other line", got)
	}
	if got := r.texts(); !slices.Equal(got, []string{"абвгде жзийкл", "x"}) {
		t.Errorf("merged = %q, want [\"абвгде жзийкл\" \"x\"]", got)
	}
	if got := r.merged[0].SameLineSpaces; !slices.Equal(got, []int{len("абвгде")}) {
		t.Errorf("SameLineSpaces = %v", got)
	}
}

// P12: an encoded space after Han is dropped by the rule at the boundary too.
func TestTextLayerSpaceGapAfterHanDropped(t *testing.T) {
	r := runSpacePage(t, 0, []spaceDetect{onLine(9, 30), onLine(33, 44)}, "",
		spaceWord("漢字", 10, 10), []pdf.TextChar{spaceGlyph(" ", 30, 33)}, spaceWord("文", 33, 10))
	expectSpaceMerge(t, r, []string{"漢字", "文"}, "漢字文", nil)
}

// P13: a split with no encoded space stays unspaced (RC-129 control).
func TestTextLayerSpaceNoGlyphNoSpace(t *testing.T) {
	r := runSpacePage(t, 0, []spaceDetect{onLine(9, 25), onLine(30, 41)}, "",
		spaceWord("(1+", 10, 5), spaceWord("2)", 30, 5))
	expectSpaceMerge(t, r, []string{"(1+", "2)"}, "(1+2)", nil)
}

// P14: the glyph lies outside Z's detection but inside Z's text extent (Z's
// last glyph pokes out of the detection). It belongs to Z's text, not to the
// Z|A boundary: no space, although it lies between the two detections.
func TestTextLayerSpaceGlyphInsideTextExtentNotBetween(t *testing.T) {
	z := []pdf.TextChar{spaceGlyph("(", 10, 15), spaceGlyph("1", 15, 20), spaceGlyph("+", 20, 26)}
	r := runSpacePage(t, 0, []spaceDetect{onLine(9, 24), onLine(30, 41)}, "",
		z, []pdf.TextChar{spaceGlyph(" ", 24, 27)}, spaceWord("2)", 30, 5))
	expectSpaceMerge(t, r, []string{"(1+", "2)"}, "(1+2)", nil)
}

// P14 (review r1 F3a shape): the glyph straddles A's right edge with Z to
// A's left. It overlaps A, so it is A's trailing in-box space; Z|A stays
// unspaced and A|B gets no second space.
func TestTextLayerSpaceGlyphStraddlingRightEdge(t *testing.T) {
	r := runSpacePage(t, 0, []spaceDetect{onLine(9, 25), onLine(30, 36), onLine(40, 46)}, "",
		spaceWord("(1+", 10, 5), spaceWord("2", 30, 5), []pdf.TextChar{spaceGlyph(" ", 35, 38)}, spaceWord("x", 40, 5))
	expectSpaceMerge(t, r, []string{"(1+", "2 ", "x"}, "(1+2 x", nil)
}

// P15: detection a, uncovered run b with the glyph after it, detection c:
// the space lands at b|c only.
func TestTextLayerSpaceRunBetweenDetections(t *testing.T) {
	r := runSpacePage(t, 0, []spaceDetect{onLine(9, 15.5), onLine(29.5, 36)}, "",
		spaceWord("a", 10, 5), spaceWord("b", 20, 5), []pdf.TextChar{spaceGlyph(" ", 25, 28)}, spaceWord("c", 30, 5))
	expectSpaceMerge(t, r, []string{"a", "b", "c"}, "ab c", []int{2})
}

// P17: an OCR-filled neighbour's text extent is its detection. A glyph in the
// gap gives the space; a padded detection that covers the glyph rejects it
// (today's text).
func TestTextLayerSpaceOCRFilledNeighbour(t *testing.T) {
	t.Run("gap", func(t *testing.T) {
		r := runSpacePage(t, 0, []spaceDetect{onLine(9, 60), onLine(63, 74)}, "па", ukLeft(), ukGap())
		expectSpaceMerge(t, r, []string{"рукописної", "па"}, "рукописної па", []int{len("рукописної")})
	})
	t.Run("padded", func(t *testing.T) {
		r := runSpacePage(t, 0, []spaceDetect{onLine(9, 60), onLine(61, 74)}, "па", ukLeft(), ukGap())
		expectSpaceMerge(t, r, []string{"рукописної", "па"}, "рукописноїпа", nil)
	})
}

// P24: wiring through processPageBoxes → TextMerge → FinalReadingOrderMerge →
// Dehyphenate on page index 1: the restored space after a same-line hyphen
// is not rejoined as a line break. SameLineSpaces also holds the encoded
// same-line space inside "and post-" (offset 8, RC-343).
func TestTextLayerSpaceWiringDehyphenate(t *testing.T) {
	r := runSpacePage(t, 1, []spaceDetect{onLine(9, 30), onLine(33, 79)}, "",
		spaceWord("pre-", 10, 5), []pdf.TextChar{spaceGlyph(" ", 30, 33)}, spaceWord("and", 33, 5),
		[]pdf.TextChar{spaceGlyph(" ", 48, 51)}, spaceWord("post-", 51, 5))
	expectSpaceMerge(t, r, []string{"pre-", "and post-"}, "pre- and post-", []int{4, 8})
}
