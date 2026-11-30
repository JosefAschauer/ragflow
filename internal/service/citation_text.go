//
//  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
//  Licensed under the Apache License, Version 2.0 (the "License");
//  you may not use this file except in compliance with the License.
//  You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
//  Unless required by applicable law or agreed to in writing, software
//  distributed under the License is distributed on an "AS IS" BASIS,
//  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
//  See the License for the specific language governing permissions and
//  limitations under the License.
//

package service

import (
	"html"
	"regexp"
	"strings"
)

// citationTextForChunk is the text a chunk is scored with for citations, as the
// fork's citation_text_for_chunk (api/db/services/reference_payload.py:167-175):
// the first non-empty of content_with_weight, content and vision_expansion with
// markup removed, else content_ltks as it is.
func citationTextForChunk(chunk map[string]interface{}) string {
	for _, key := range []string{"content_with_weight", "content", "vision_expansion"} {
		if v, ok := chunk[key].(string); ok && v != "" {
			return stripMarkup(v)
		}
	}
	ltks, _ := chunk["content_ltks"].(string)
	return ltks
}

// HTML element names, the HTML5 element set the fork's strip_markup gates tag
// removal on (common/string_utils.py), so prose such as "a < b" or "List<T>"
// stays intact.
var (
	markupBlockElements = elementSet(`address article aside blockquote body br caption col colgroup dd details div dl dt
    fieldset figcaption figure footer form h1 h2 h3 h4 h5 h6 head header hgroup hr html li
    main nav ol p pre section table tbody td tfoot th thead tr ul`)
	markupInlineElements = elementSet(`a abbr b bdi bdo button cite code data dfn em i img input kbd label mark meta object
    option output picture q rp rt ruby s samp select small span strong sub summary sup
    template textarea time u var wbr`)
)

func elementSet(names string) map[string]struct{} {
	set := make(map[string]struct{})
	for _, n := range strings.Fields(names) {
		set[n] = struct{}{}
	}
	return set
}

// pySpace is the character class of Python's Unicode \s (str.isspace).
const pySpace = `\t\n\v\f\r \x{1c}-\x{1f}\x{85}\x{a0}\x{1680}\x{2000}-\x{200a}\x{2028}\x{2029}\x{202f}\x{205f}\x{3000}`

var (
	// markupTagRE is the fork's `</?([A-Za-z][A-Za-z0-9]*)\b[^>]*>`. Python's \b
	// is Unicode: the name must not run on into a letter, digit or underscore
	// of any script, which RE2's ASCII \b does not check.
	markupTagRE       = regexp.MustCompile(`</?([A-Za-z][A-Za-z0-9]*)(?:[^\p{L}\p{N}_>][^>]*)?>`)
	markupBlankRunRE  = regexp.MustCompile(`[ \t]+`)
	markupLineBreakRE = regexp.MustCompile(`[` + pySpace + `]*\n[` + pySpace + `]*`)
	markupNewlinesRE  = regexp.MustCompile(`\n{2,}`)
)

// stripMarkup is the fork's strip_markup (common/string_utils.py:42-76): HTML
// block elements become line breaks, inline elements spaces, entities are
// unescaped and blank space is collapsed, keeping one line per row. Tags that
// are not HTML elements stay.
func stripMarkup(text string) string {
	if text == "" {
		return ""
	}
	stripped := markupTagRE.ReplaceAllStringFunc(text, func(tag string) string {
		name := strings.ToLower(markupTagRE.FindStringSubmatch(tag)[1])
		if _, ok := markupBlockElements[name]; ok {
			return "\n"
		}
		if _, ok := markupInlineElements[name]; ok {
			return " "
		}
		return tag
	})
	stripped = html.UnescapeString(stripped)
	stripped = markupBlankRunRE.ReplaceAllString(stripped, " ")
	stripped = markupLineBreakRE.ReplaceAllString(stripped, "\n")
	stripped = markupNewlinesRE.ReplaceAllString(stripped, "\n")
	return strings.TrimFunc(stripped, isPySpace)
}

// isPySpace reports Python's str.isspace for one character.
func isPySpace(r rune) bool {
	switch {
	case r >= '\t' && r <= '\r', r == ' ', r >= 0x1c && r <= 0x1f, r == 0x85, r == 0xa0, r == 0x1680,
		r >= 0x2000 && r <= 0x200a, r == 0x2028, r == 0x2029, r == 0x202f, r == 0x205f, r == 0x3000:
		return true
	}
	return false
}
