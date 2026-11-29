package layout

import (
	"math"
	"sort"
	"strings"

	pdf "ragflow/internal/deepdoc/parser/pdf/type"
	util "ragflow/internal/deepdoc/parser/pdf/util"
)

// hasUnspacedScript reports whether a geometric gap next to a glyph of s must
// not become a space: s holds a rune of the text-layer space rule's unspaced
// class (Line_Break ID, SA, CJ, fork invariant 286, the same runes after which
// an encoded space is dropped; RC-344 brought in Thai, Lao, Khmer, Myanmar and
// the ID pictographs and fullwidth forms), or a pdf.IsCJK rune. The pdf.IsCJK
// half keeps Hangul as the fork's _CJK_PATTERN guard has it, although Korean
// is written with word spaces (register RC-351).
func hasUnspacedScript(s string) bool {
	for _, r := range s {
		if pdf.IsCJK(r) || textLayerSpace.Classes.Unspaced.has(r) {
			return true
		}
	}
	return false
}

// CharsToBoxes converts raw characters to initial text boxes by grouping
// characters into lines based on vertical overlap.
//
// Python: pdf_parser.__images__ producing self.boxes
func CharsToBoxes(chars []pdf.TextChar, pageNum int, sortByTop bool) []pdf.TextBox {
	if len(chars) == 0 {
		return nil
	}

	lines := GroupCharsToLines(chars, sortByTop)

	// Page-level column gap threshold from ALL inter-char gaps.
	// Falls back to per-line threshold when page has too few gaps.
	threshold := pageXGapThreshold(lines)

	boxes := make([]pdf.TextBox, 0, len(lines))
	for _, line := range lines {
		// GroupCharsToLines sorts by Bottom (or Top), so a raised superscript
		// arrives before the base line and LineToTextBox would prepend it
		// ("2I C" instead of "I2C"). Re-order each line X-first within fuzzy Y
		// bands before assembling text and splitting columns.
		sortLineByXY(line)
		thr := threshold
		if thr > 100 {
			// No significant column gaps on this page → use per-line threshold.
			thr = perLineXGapThreshold(line)
		}
		subLines := splitLineByXGap(line, thr)
		for _, sub := range subLines {
			box := LineToTextBox(sub)
			box.PageNumber = pageNum
			box.HasPageNumber = true
			boxes = append(boxes, box)
		}
	}
	return boxes
}

// sortLineByXY orders one line's glyphs by X inside fuzzy Y bands (half the
// median glyph height), falling back to Y across clearly different baselines.
// Superscripts/subscripts stay at their text position instead of sorting to
// the start of the line.
//
// Bands are assigned before sorting: a pairwise |Top difference| comparator is
// not transitive (Top 0/4/8 with band 5 forms a cycle), and sort.SliceStable
// requires a strict weak ordering.
func sortLineByXY(chars []pdf.TextChar) {
	if len(chars) < 2 {
		return
	}
	band := util.MedianCharHeight(chars) * 0.5
	if band <= 0 {
		return
	}
	type glyph struct {
		char pdf.TextChar
		band int
	}
	glyphs := make([]glyph, len(chars))
	for i, c := range chars {
		glyphs[i] = glyph{char: c}
	}
	sort.SliceStable(glyphs, func(i, j int) bool { return glyphs[i].char.Top < glyphs[j].char.Top })
	bandIdx := 0
	for i := 1; i < len(glyphs); i++ {
		if math.Abs(glyphs[i].char.Top-glyphs[i-1].char.Top) >= band {
			bandIdx++
		}
		glyphs[i].band = bandIdx
	}
	sort.SliceStable(glyphs, func(i, j int) bool {
		if glyphs[i].band != glyphs[j].band {
			return glyphs[i].band < glyphs[j].band
		}
		return glyphs[i].char.X0 < glyphs[j].char.X0
	})
	for i := range chars {
		chars[i] = glyphs[i].char
	}
}

// perLineXGapThreshold computes a dynamic X-gap threshold for column
// splitting within a single line (fallback when page has few gaps).
func perLineXGapThreshold(chars []pdf.TextChar) float64 {
	if len(chars) <= 1 {
		return 1e9
	}
	var gaps []float64
	for i := 1; i < len(chars); i++ {
		g := chars[i].X0 - chars[i-1].X1
		gaps = append(gaps, g)
	}
	if len(gaps) == 0 {
		return 1e9
	}
	sort.Float64s(gaps)
	medianGap := gaps[len(gaps)/2]
	if medianGap < 6 {
		medianGap = 6
	}
	return medianGap * 2.5
}

// pageXGapThreshold computes a global X-gap column threshold from all
// inter-char gaps across all lines on the page.  95th percentile catches
// column boundaries while excluding word-level gaps.
// Returns a value > 100 when there are too few gaps for reliable p95,
// signalling the caller to fall back to perLineXGapThreshold.
func pageXGapThreshold(lines [][]pdf.TextChar) float64 {
	var allGaps []float64
	for _, line := range lines {
		for i := 1; i < len(line); i++ {
			g := line[i].X0 - line[i-1].X1
			allGaps = append(allGaps, g)
		}
	}
	if len(allGaps) < 10 {
		return 1e9 // too few gaps for reliable p95 → fall back to per-line
	}
	sort.Float64s(allGaps)
	// 95th percentile: only the largest 5% of gaps are column boundaries.
	p95 := allGaps[len(allGaps)*95/100]
	if p95 < 30 {
		p95 = 30 // floor: column gaps are ≥30pt in practice
	}
	return p95
}

// splitLineByXGap splits a character line into sub-lines where X gaps
// meet or exceed the threshold (column boundaries).  Uses >= to match the
// p95 boundary value — a gap exactly at the 95th percentile is a column gap,
// not a word gap.
func splitLineByXGap(chars []pdf.TextChar, threshold float64) [][]pdf.TextChar {
	if len(chars) <= 1 {
		return [][]pdf.TextChar{chars}
	}
	var result [][]pdf.TextChar
	start := 0
	for i := 1; i < len(chars); i++ {
		gap := chars[i].X0 - chars[i-1].X1
		if gap >= threshold {
			result = append(result, chars[start:i])
			start = i
		}
	}
	result = append(result, chars[start:])
	return result
}

// ---- internal helpers ----

// GroupCharsToLines groups characters into horizontal lines based on vertical
// overlap, and returns each line in reading order. The input slice is sorted in
// place.
//
// The vertical key (Top, or Bottom when sortByTop is false) only decides which
// line a character joins; it must not decide the character order inside a line.
// Superscripts and subscripts share their line's vertical band but sit above or
// below the baseline, so keeping the vertical-first order moves them to the front
// (or the back) of the assembled text — `图 3. I²C 时序图` came out as
// `2图 3. IC 时序图` — and leaves splitLineByXGap and LineToTextBox, which both
// measure the gap between consecutive characters, with non-monotonic X positions
// and therefore negative gaps. Each line is re-sorted by X0 once grouping is done;
// the sort is stable, so characters sharing an X0 keep the order the vertical pass
// left them in (their own relative X is undefined, so the pass decides). X0 is
// assumed finite: a NaN X0 defeats the gap measurement whichever key orders it.
func GroupCharsToLines(chars []pdf.TextChar, sortByTop bool) [][]pdf.TextChar {
	if len(chars) == 0 {
		return nil
	}

	key := func(c pdf.TextChar) float64 { return c.Bottom }
	if sortByTop {
		key = func(c pdf.TextChar) float64 { return c.Top }
	}

	// Sort by vertical key (Bottom or Top) then x0 using sort.SliceStable.
	// Guard against NaN: a NaN key sorts after everything else.
	sort.SliceStable(chars, func(i, j int) bool {
		ki, kj := key(chars[i]), key(chars[j])
		if ki != kj && !math.IsNaN(ki) && !math.IsNaN(kj) {
			return ki < kj
		}
		if math.IsNaN(ki) != math.IsNaN(kj) {
			return !math.IsNaN(ki) // non-NaN before NaN
		}
		return chars[i].X0 < chars[j].X0
	})

	var lines [][]pdf.TextChar
	var currentLine []pdf.TextChar

	for _, c := range chars {
		if len(currentLine) == 0 {
			currentLine = append(currentLine, c)
			continue
		}
		if verticalOverlap(currentLine[len(currentLine)-1], c) {
			currentLine = append(currentLine, c)
		} else {
			if len(currentLine) > 0 {
				lines = append(lines, currentLine)
			}
			currentLine = []pdf.TextChar{c}
		}
	}
	if len(currentLine) > 0 {
		lines = append(lines, currentLine)
	}
	for _, line := range lines {
		sort.SliceStable(line, func(i, j int) bool { return line[i].X0 < line[j].X0 })
	}
	return lines
}

// verticalOverlap checks if two characters are on the same horizontal line.
func verticalOverlap(a, b pdf.TextChar) bool {
	mh := math.Max(util.CharHeight(a), util.CharHeight(b))
	if mh <= 0 {
		mh = 1.0
	}
	return math.Abs(a.Top-b.Top) < mh*0.5
}

// LineToTextBox converts a line of characters to a single pdf.TextBox.
func LineToTextBox(chars []pdf.TextChar) pdf.TextBox {
	if len(chars) == 0 {
		return pdf.TextBox{}
	}
	box := pdf.TextBox{
		X0:     chars[0].X0,
		X1:     chars[0].X1,
		Top:    chars[0].Top,
		Bottom: chars[0].Bottom,
	}
	// Recover missing spaces from geometry: many PDFs encode no space glyphs and
	// separate words by positioning alone. For a script that separates words with
	// spaces, a gap wider than a fraction of the mean char width is a word
	// boundary; intra-word kerns fall well below it. A glyph hasUnspacedScript
	// matches (see there) is excluded on either side: a gap next to it is not
	// taken as a word boundary.
	var sumWidth float64
	var nWidth int
	for _, c := range chars {
		if strings.TrimSpace(c.Text) != "" {
			sumWidth += c.X1 - c.X0
			nWidth++
		}
	}
	var spaceGap float64
	if nWidth > 0 {
		spaceGap = (sumWidth / float64(nWidth)) * 0.25
	}
	// An encoded " " glyph after content is kept only where the text-layer
	// space rule keeps it (KeepsTextLayerSpace: no doubles, none after a
	// script written without word spaces). A dropped one also skips the gap
	// test of the next glyph, so geometry cannot put it back. A whitespace
	// glyph before any content, and every other whitespace glyph, is appended
	// as it is.
	//
	// SameLineSpaces (RC-343): the offset of every ' ' or '\t' byte written
	// after content (a geometric space or a whitespace glyph) is held pending
	// and recorded only when the next content glyph is on one line with the
	// content glyph before it (sameLineGlyphs). A Y-first run of a multi-line
	// detect box (buildTextBoxes) can put such a space at a line break; that
	// one is not recorded, so Dehyphenate still rejoins a hyphen before it.
	var text strings.Builder
	hasContent, suppressGap := false, false
	var lastContent pdf.TextChar
	var pending []int
	for i, c := range chars {
		if i > 0 && spaceGap > 0 && !suppressGap {
			prev := chars[i-1]
			if strings.TrimSpace(prev.Text) != "" && strings.TrimSpace(c.Text) != "" &&
				!hasUnspacedScript(prev.Text) && !hasUnspacedScript(c.Text) &&
				c.X0-prev.X1 > spaceGap {
				if hasContent {
					pending = append(pending, text.Len())
				}
				text.WriteString(" ")
			}
		}
		suppressGap = false
		box.X0 = math.Min(box.X0, c.X0)
		box.X1 = math.Max(box.X1, c.X1)
		box.Top = math.Min(box.Top, c.Top)
		box.Bottom = math.Max(box.Bottom, c.Bottom)
		content := hasTextLayerContent(c.Text)
		if c.Text == " " && hasContent && !KeepsTextLayerSpace(text.String()) {
			suppressGap = true
		} else {
			if hasContent && !content {
				for j := 0; j < len(c.Text); j++ {
					if c.Text[j] == ' ' || c.Text[j] == '\t' {
						pending = append(pending, text.Len()+j)
					}
				}
			}
			text.WriteString(c.Text)
		}
		if content {
			if hasContent && len(pending) > 0 && sameLineGlyphs(lastContent, c) {
				box.SameLineSpaces = append(box.SameLineSpaces, pending...)
			}
			pending = pending[:0]
			lastContent = c
			if !hasContent {
				box.TextX0, box.TextX1 = c.X0, c.X1
				hasContent = true
			}
			box.TextX0 = math.Min(box.TextX0, c.X0)
			box.TextX1 = math.Max(box.TextX1, c.X1)
		}
		if c.LayoutType != "" {
			box.LayoutType = c.LayoutType
		}
		if c.LayoutNo != "" {
			box.LayoutNo = c.LayoutNo
		}
	}
	box.Text = text.String()
	return box
}

// sameLineGlyphs reports whether glyphs a and b sit on one physical line:
// their vertical overlap is positive and at least half the smaller glyph
// height. A glyph with no height or non-finite geometry gives no evidence.
func sameLineGlyphs(a, b pdf.TextChar) bool {
	for _, v := range [...]float64{a.Top, a.Bottom, b.Top, b.Bottom} {
		if math.IsNaN(v) || math.IsInf(v, 0) {
			return false
		}
	}
	h := math.Min(a.Bottom-a.Top, b.Bottom-b.Top)
	ov := math.Min(a.Bottom, b.Bottom) - math.Max(a.Top, b.Top)
	if math.IsInf(h, 0) || math.IsInf(ov, 0) {
		return false
	}
	return h > 0 && ov > 0 && ov >= 0.5*h
}

// hasTextLayerContent reports whether s holds a character that is not
// whitespace by the text-layer space rule (IsTextLayerSpace).
func hasTextLayerContent(s string) bool {
	for _, r := range s {
		if !IsTextLayerSpace(r) {
			return true
		}
	}
	return false
}

// isTextLayerSpaceGlyph reports whether a glyph's text is whitespace only.
// An empty glyph is neither content nor a space.
func isTextLayerSpaceGlyph(s string) bool {
	return s != "" && !hasTextLayerContent(s)
}

// AttachLineSpaces records on every box the centres of the page's encoded
// whitespace glyphs whose centre y lies in the box's Top..Bottom. boxes and
// chars belong to one page and share its page-local frame. TextMerge reads
// them to restore an encoded word space that fell between two boxes.
func AttachLineSpaces(boxes []pdf.TextBox, chars []pdf.TextChar) {
	var points []pdf.TextPoint
	for _, c := range chars {
		if isTextLayerSpaceGlyph(c.Text) {
			points = append(points, pdf.TextPoint{X: (c.X0 + c.X1) / 2, Y: (c.Top + c.Bottom) / 2})
		}
	}
	if len(points) == 0 {
		return
	}
	sort.Slice(points, func(i, j int) bool { return lessTextPoint(points[i], points[j]) })
	for i := range boxes {
		var own []pdf.TextPoint
		for _, pt := range points {
			if pt.Y >= boxes[i].Top && pt.Y <= boxes[i].Bottom {
				own = append(own, pt)
			}
		}
		boxes[i].LineSpaces = own
	}
}

func lessTextPoint(a, b pdf.TextPoint) bool {
	if a.X != b.X {
		return a.X < b.X
	}
	return a.Y < b.Y
}
