package layout

import (
	_ "embed"
	"encoding/json"
	"fmt"
	"unicode/utf8"
)

// text_layer_space_classes.json is generated in the lab image by
// vision_sidecar/gen_text_layer_space_classes.py from Python's str.isspace,
// unicodedata and the regex module's Line_Break property, the data the
// vendored RAGFlowPdfParser._keeps_text_layer_space decides with. The sidecar
// test test_text_layer_space fails when the committed file drifts from that
// derivation. Go's own unicode tables are never consulted for this rule.
//
//go:embed text_layer_space_classes.json
var textLayerSpaceClassesJSON []byte

// runeRanges is a sorted list of disjoint inclusive [lo, hi] code point ranges.
type runeRanges [][2]rune

func (rs runeRanges) has(r rune) bool {
	lo, hi := 0, len(rs)
	for lo < hi {
		mid := (lo + hi) / 2
		switch {
		case r < rs[mid][0]:
			hi = mid
		case r > rs[mid][1]:
			lo = mid + 1
		default:
			return true
		}
	}
	return false
}

type textLayerSpaceTable struct {
	Regex       string `json:"regex"`
	Unicodedata string `json:"unicodedata"`
	Classes     struct {
		Space     runeRanges `json:"space"`
		Skip      runeRanges `json:"skip"`
		PunctKeep runeRanges `json:"punct_keep"`
		Unspaced  runeRanges `json:"unspaced"`
	} `json:"classes"`
}

var textLayerSpace = loadTextLayerSpaceTable(textLayerSpaceClassesJSON)

func loadTextLayerSpaceTable(data []byte) textLayerSpaceTable {
	var t textLayerSpaceTable
	if err := json.Unmarshal(data, &t); err != nil {
		panic(fmt.Sprintf("text_layer_space_classes.json: %v", err))
	}
	for name, rs := range map[string]runeRanges{
		"space": t.Classes.Space, "skip": t.Classes.Skip,
		"punct_keep": t.Classes.PunctKeep, "unspaced": t.Classes.Unspaced,
	} {
		if len(rs) == 0 {
			panic("text_layer_space_classes.json: empty class " + name)
		}
		for i, r := range rs {
			if r[0] < 0 || r[0] > r[1] || r[1] > utf8.MaxRune || (i > 0 && r[0] <= rs[i-1][1]) {
				panic(fmt.Sprintf("text_layer_space_classes.json: class %s range %d %v is not sorted, disjoint and in 0..0x10FFFF", name, i, r))
			}
		}
	}
	return t
}

// IsTextLayerSpace reports whether r is whitespace by Python's str.isspace,
// the whitespace test of the text-layer space rule.
func IsTextLayerSpace(r rune) bool {
	return textLayerSpace.Classes.Space.has(r)
}

// KeepsTextLayerSpace reports whether a space glyph the PDF text layer encodes
// after prev (the box text built so far) is kept (fork invariant 286, the
// vendored RAGFlowPdfParser._keeps_text_layer_space). The space is dropped
// after whitespace (no doubles) and when the last base character belongs to a
// script written without word spaces: Unicode Line_Break ID, SA or CJ. Marks,
// format characters and wide / full-width punctuation are skipped when finding
// that base; narrow punctuation keeps the space.
func KeepsTextLayerSpace(prev string) bool {
	if prev == "" {
		return false
	}
	if last, _ := utf8.DecodeLastRuneInString(prev); IsTextLayerSpace(last) {
		return false
	}
	c := &textLayerSpace.Classes
	for i := len(prev); i > 0; {
		r, size := utf8.DecodeLastRuneInString(prev[:i])
		i -= size
		switch {
		case c.Space.has(r):
			return true
		case c.Skip.has(r):
			continue
		case c.PunctKeep.has(r):
			return true
		default:
			return !c.Unspaced.has(r)
		}
	}
	return true
}

// wrapSeparator is the separator written between two wrapped lines of one
// layout block (fork invariant 297, the vendored
// RAGFlowPdfParser._wrap_separator). left is the upper text after trimming,
// right the lower one. A wrap encodes no space glyph, so a space is inferred
// only where words are spaced: none when the last base character of left
// (the invariant-286 left side of KeepsTextLayerSpace: marks, format
// characters and wide punctuation skipped) or the first character of right
// is of a script written without word spaces (Line_Break ID, SA or CJ).
// Hangul syllables and conjoining jamo are not in that class and keep their
// wrap space until RC-351; compatibility jamo (Line_Break ID) do not.
// Upstream's mergeTwoBoxes writes " " in every script; this departs from it.
func wrapSeparator(left, right string) string {
	if !KeepsTextLayerSpace(left) {
		return ""
	}
	if first, _ := utf8.DecodeRuneInString(right); right != "" && textLayerSpace.Classes.Unspaced.has(first) {
		return ""
	}
	return " "
}
