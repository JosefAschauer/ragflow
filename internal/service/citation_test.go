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
	"context"
	"errors"
	"reflect"
	"strings"
	"testing"
	"unicode"

	"ragflow/internal/agentic_rag"
	"ragflow/internal/service/nlp"
)

func TestBuildAgenticReferenceRetainsWebChunkCitations(t *testing.T) {
	for _, answer := range []string{
		"Public facts. [ID:1]",
		"Public facts. [Public source](https://example.com/source)",
	} {
		t.Run(answer, func(t *testing.T) {
			registry := agentic_rag.NewEvidenceRegistry()
			registry.Stamp("uncited-corpus-chunk")
			web := agentic_rag.WebResult{Title: "Public source", URL: "https://example.com/source", Content: "Public facts."}
			registry.StampWebResult(web)
			registry.StampWebResult(agentic_rag.WebResult{URL: "https://example.com/uncited", Content: "Other facts."})
			s := &ChatPipelineService{}
			reference, marked := s.buildAgenticReference(t.Context(), []string{"kb"}, answer, registry)
			if !strings.Contains(marked, "[ID:0]") || strings.Contains(marked, "[ID:1]") {
				t.Errorf("citation was not compacted to its reference position: %q", marked)
			}
			chunks, ok := reference["chunks"].([]map[string]interface{})
			if !ok || len(chunks) != 1 {
				t.Fatalf("expected only the cited web chunk: %v", reference)
			}
			chunk := chunks[0]
			if chunk["id"] != registry.IDs()[1] || chunk["document_id"] != web.URL || chunk["document_name"] != web.Title || chunk["content"] != web.Content || chunk["url"] != web.URL {
				t.Errorf("web reference lost its source metadata: %v", chunk)
			}
			aggs, ok := reference["doc_aggs"].([]interface{})
			if !ok || len(aggs) != 1 {
				t.Fatalf("expected one web source card: %v", reference["doc_aggs"])
			}
			agg, ok := aggs[0].(map[string]interface{})
			if !ok || agg["url"] != web.URL || agg["doc_name"] != web.Title || agg["count"] != 1 {
				t.Errorf("web source card lost its URL or snippet count: %v", agg)
			}
		})
	}
}

// ---- citation scoring seam ----

// wordTokenize stands in for the analyzer at the unit tier, which has no
// tokenizer dictionaries: lower-cased runs of letters and digits. The pins below
// prove the wiring; real-token parity with the fork is pinned at the manual tier.
func wordTokenize(s string) (string, error) {
	return strings.Join(strings.FieldsFunc(strings.ToLower(s), func(r rune) bool {
		return !unicode.IsLetter(r) && !unicode.IsNumber(r)
	}), " "), nil
}

// testCitationScorer weighs terms with a dealer built in-test (no dictionaries).
func testCitationScorer() citationScorer {
	return citationScorer{qb: nlp.NewQueryBuilder(), tokenize: wordTokenize}
}

// Neutral fixture texts: the answer quotes coldWinds verbatim.
const (
	coldWinds  = "Cold winds bring a fever and a stiff neck in early spring."
	sleepCalm  = "Sound sleep depends on a calm mind and a regular evening routine."
	fencedTail = "\n```\ncode block\n```"
)

// fakeEmbedder returns the same vector for every text, or an error.
type fakeEmbedder struct {
	vec   []float64
	count int // vectors returned when vec is set; 0 means one per text
	err   error
	calls int
}

func (f *fakeEmbedder) Encode(_ context.Context, texts []string) ([][]float64, error) {
	f.calls++
	if f.err != nil {
		return nil, f.err
	}
	n := len(texts)
	if f.count != 0 {
		n = f.count
	}
	if f.count < 0 {
		n = 0
	}
	out := make([][]float64, n)
	for i := range out {
		out[i] = append([]float64(nil), f.vec...)
	}
	return out, nil
}

// ---- U1: splitter, rebuild, citation text (fork goldens) ----

// TestSplitAnswerMatchesFork pins splitAnswer and applyCitations to the fork's
// insert_citations (rag/nlp/search.py:1862-1945). Recorded by running the
// vendor copy's own function source with python3 -B -I: pieces and idx are its
// locals before the encode; rebuilt is its return value when every scored piece
// k cites chunk k.
func TestSplitAnswerMatchesFork(t *testing.T) {
	for _, tc := range []struct {
		answer  string
		pieces  []string
		idx     []int
		rebuilt string
	}{
		{
			answer:  "Hello world. This is a test.",
			pieces:  []string{"Hello world", ". ", "This is a test."},
			idx:     []int{0, 2},
			rebuilt: "Hello world [ID:0]. This is a test. [ID:1]",
		},
		{
			answer:  "你好世界。这是一个测试。",
			pieces:  []string{"你好世界", "。", "这是一个测试", "。", ""},
			idx:     []int{2},
			rebuilt: "你好世界。这是一个测试 [ID:0]。",
		},
		{
			answer:  "In his life, a plague struck the town, and he wrote 3.5 books about it.",
			pieces:  []string{"In his life, a plague struck the town, and he wrote 3.5 books about it."},
			idx:     []int{0},
			rebuilt: "In his life, a plague struck the town, and he wrote 3.5 books about it. [ID:0]",
		},
		{
			answer:  "The dose is 3.5 g daily. Take it with water.",
			pieces:  []string{"The dose is 3.5 g daily", ". ", "Take it with water."},
			idx:     []int{0, 2},
			rebuilt: "The dose is 3.5 g daily [ID:0]. Take it with water. [ID:1]",
		},
		{
			answer:  "مرحبا بالعالم، هذا اختبار. نعم۔ لا؟ حسنا",
			pieces:  []string{"مرحبا بالعالم", "،", " هذا اختبار", ". ", "نعم", "۔", " لا", "؟", " حسنا"},
			idx:     []int{0, 2, 8},
			rebuilt: "مرحبا بالعالم [ID:0]، هذا اختبار [ID:1]. نعم۔ لا؟ حسنا [ID:2]",
		},
		{
			answer:  "Intro text here.\n```python\nx = 1. y = 2.\n```\nAfter the block.",
			pieces:  []string{"Intro text here", ".\n", "", "```python\nx = 1. y = 2.\n```\n", "\nAfter the block."},
			idx:     []int{0, 3, 4},
			rebuilt: "Intro text here [ID:0].\n```python\nx = 1. y = 2.\n```\n [ID:1]\nAfter the block. [ID:2]",
		},
		{
			answer:  "Before fence. ```unterminated code. still code",
			pieces:  []string{"Before fence", ". ", "", "```unterminated code. still code\n"},
			idx:     []int{0, 3},
			rebuilt: "Before fence [ID:0]. ```unterminated code. still code\n [ID:1]",
		},
		{
			answer:  "The answer is here [ID:0]. More text follows!",
			pieces:  []string{"The answer is here [ID:0]. More text follows", "!", ""},
			idx:     []int{0},
			rebuilt: "The answer is here [ID:0]. More text follows [ID:0]!",
		},
		{
			answer:  "Short. Hi! A longer sentence goes here?",
			pieces:  []string{"Short", ". ", "Hi", "!", " A longer sentence goes here?"},
			idx:     []int{0, 4},
			rebuilt: "Short [ID:0]. Hi! A longer sentence goes here? [ID:1]",
		},
		{
			answer:  "| a | b |\n| c | d |\nTable done.",
			pieces:  []string{"| a | b |\n| c | d |\nTable done."},
			idx:     []int{0},
			rebuilt: "| a | b |\n| c | d |\nTable done. [ID:0]",
		},
		{
			answer:  "Line one\nLine two\nLine three",
			pieces:  []string{"Line one", "\n", "Line two", "\n", "Line three"},
			idx:     []int{0, 2, 4},
			rebuilt: "Line one [ID:0]\nLine two [ID:1]\nLine three [ID:2]",
		},
		{
			answer:  "Is it? yes; no! ok.",
			pieces:  []string{"Is it", "? ", "yes", "; ", "no", "!", " ok."},
			idx:     []int{0},
			rebuilt: "Is it [ID:0]? yes; no! ok.",
		},
	} {
		t.Run(tc.answer, func(t *testing.T) {
			pieces, idx := splitAnswer(tc.answer)
			if !reflect.DeepEqual(pieces, tc.pieces) || !reflect.DeepEqual(idx, tc.idx) {
				t.Fatalf("splitAnswer = %q %v, want %q %v", pieces, idx, tc.pieces, tc.idx)
			}
			cites := make(map[int][]int, len(idx))
			for k := range idx {
				cites[k] = []int{k}
			}
			rebuilt, cited := applyCitations(pieces, idx, cites, len(idx))
			if rebuilt != tc.rebuilt || len(cited) != len(idx) {
				t.Fatalf("applyCitations = %q %v, want %q", rebuilt, cited, tc.rebuilt)
			}
		})
	}
}

// Each chunk is cited once, at its first citing piece, in first-seen order.
func TestApplyCitationsCitesEachChunkOnce(t *testing.T) {
	pieces, idx := splitAnswer("First claim here. Second claim here.")
	got, cited := applyCitations(pieces, idx, map[int][]int{0: {1, 0}, 1: {0, 1}}, 2)
	if got != "First claim here [ID:1] [ID:0]. Second claim here." || !reflect.DeepEqual(cited, []int{1, 0}) {
		t.Fatalf("applyCitations = %q %v", got, cited)
	}
}

// TestStripMarkupMatchesFork pins stripMarkup to the fork's strip_markup
// (common/string_utils.py), outputs recorded from the vendor copy with
// python3 -B -I. Python's \s, \b and strip() are Unicode-aware.
func TestStripMarkupMatchesFork(t *testing.T) {
	for _, tc := range []struct{ in, want string }{
		{in: "", want: ""},
		{in: "plain prose stays", want: "plain prose stays"},
		{in: "<table><tr><td>Herb</td><td>Dose</td></tr><tr><td>Ma Huang</td><td>9 g</td></tr></table>", want: "Herb\nDose\nMa Huang\n9 g"},
		{in: "<p>First   para</p>\n\n\n<p>Second\tpara</p>", want: "First para\nSecond para"},
		{in: "a < b and List<T> and x <- y", want: "a < b and List<T> and x <- y"},
		{in: "<b>bold</b> and <i>it</i>alic", want: "bold and it alic"},
		{in: "<foo>unknown</foo> element", want: "<foo>unknown</foo> element"},
		{in: "Fish &amp; chips &lt;tag&gt; &quot;q&quot; &#39;s &#x41; &copy; &nbsp;x", want: "Fish & chips <tag> \"q\" 's A ©  x"},
		{in: "line one&nbsp;\n&nbsp;line two", want: "line one\nline two"},
		{in: "<bé>not a tag</bé> <bé>x", want: "<bé>not a tag</bé> <bé>x"},
		{in: "<br/>break<br />again<BR>", want: "break\nagain"},
		{in: "<div class=\"x\">　 wide  space </div>", want: "wide  space"},
		{in: "  \n  lead and trail  \n ", want: "lead and trail"},
		{in: "<span>a</span><span>b</span>", want: "a b"},
		{in: "&amp text &unknown; &#128512;", want: "& text &unknown; 😀"},
		{in: "<td١>arabic digit after name</td>", want: "<td١>arabic digit after name"},
		{in: "<h1_x>underscore</h1_x>", want: "<h1_x>underscore</h1_x>"},
		{in: "\u001cedge text\u001f", want: "edge text"},
		{in: "a\u001c\nb", want: "a\nb"},
		// Numeric references: Python's html.unescape drops _invalid_codepoints
		// (recorded in the lab api container's Python 3.13 fork environment).
		{in: "wind&#11;storm", want: "windstorm"},
		{in: "a&#x7F;b", want: "ab"},
		{in: "&#xFDD0;x&#x1FFFF;y&#xFFFE;z", want: "xyz"},
		{in: "c&#x81;d&#128;e", want: "c\u0081d€e"},
		{in: "keep\u000bliteral", want: "keep\u000bliteral"},
		{in: "&&#11;amp;", want: "&amp;"},
		{in: "e&#13;f", want: "e\rf"},
		{in: "g&#0;h", want: "g�h"},
		{in: "i&#xD800;j", want: "i�j"},
		{in: "k&#1114112;l", want: "k�l"},
		{in: "m&#9;n&#x1f;o", want: "m no"},
		{in: "p&#x10FFFF;q&#x10FFFD;r", want: "pq\U0010FFFDr"},
		{in: "s&#11t", want: "st"},
		{in: "&amptext", want: "&text"},
	} {
		if got := stripMarkup(tc.in); got != tc.want {
			t.Errorf("stripMarkup(%q) = %q, want %q", tc.in, got, tc.want)
		}
	}
}

// TestCitationTextForChunkMatchesFork pins the source order of the fork's
// citation_text_for_chunk (reference_payload.py:167-175), recorded from the
// vendor copy: page text with markup removed, content_ltks as it is, never the
// cited_content_with_weight.
func TestCitationTextForChunkMatchesFork(t *testing.T) {
	for _, tc := range []struct {
		chunk map[string]interface{}
		want  string
	}{
		{map[string]interface{}{"content_with_weight": "<p>Body</p>", "content": "other", "vision_expansion": "v", "content_ltks": "t"}, "Body"},
		{map[string]interface{}{"content_with_weight": "", "content": "<td>Cell</td>", "content_ltks": "t"}, "Cell"},
		{map[string]interface{}{"content": "", "vision_expansion": "<b>Vision</b> text", "content_ltks": "t"}, "Vision text"},
		{map[string]interface{}{"content_with_weight": "", "content": "", "vision_expansion": "", "content_ltks": "<b>raw</b> ltks"}, "<b>raw</b> ltks"},
		{map[string]interface{}{"cited_content_with_weight": "cited", "content_ltks": ""}, ""},
		{map[string]interface{}{}, ""},
	} {
		if got := citationTextForChunk(tc.chunk); got != tc.want {
			t.Errorf("citationTextForChunk(%v) = %q, want %q", tc.chunk, got, tc.want)
		}
	}
}

// ---- U1: InsertCitations scoring cells ----

// No embedder and no chunk vectors (the fork-profile shape): the verbatim
// sentence is cited on the token term alone.
func TestInsertCitationsCitesOnTokensWithoutVectors(t *testing.T) {
	got, cited := InsertCitations(t.Context(), testCitationScorer(), coldWinds, []string{sleepCalm, coldWinds}, nil, nil, 0.7, 0.3)
	if got != coldWinds+" [ID:1]" || !reflect.DeepEqual(cited, []int{1}) {
		t.Fatalf("InsertCitations = %q %v, want the quoted chunk cited", got, cited)
	}
}

// The weights decide between a token match (chunk 0, orthogonal vector) and a
// vector match (chunk 1, no shared tokens).
func TestInsertCitationsWeightsPickTheWinner(t *testing.T) {
	vectors := [][]float64{{0, 1}, {1, 0}}
	for _, tc := range []struct {
		tk, vt float64
		want   string
	}{
		{0.7, 0.3, coldWinds + " [ID:0]"},
		{0.1, 0.9, coldWinds + " [ID:1]"},
	} {
		got, _ := InsertCitations(t.Context(), testCitationScorer(), coldWinds, []string{coldWinds, sleepCalm},
			&fakeEmbedder{vec: []float64{1, 0}}, vectors, tc.tk, tc.vt)
		if got != tc.want {
			t.Errorf("weights %v/%v: got %q, want %q", tc.tk, tc.vt, got, tc.want)
		}
	}
}

// A chunk vector of another width than the answer encoding scores cosine 0 (the
// fork substitutes zeros, search.py:1902-1911), so it cannot win on a shared
// prefix: here all cosines are 0 and the token match is cited.
func TestInsertCitationsDimensionMismatchScoresZero(t *testing.T) {
	got, _ := InsertCitations(t.Context(), testCitationScorer(), coldWinds, []string{coldWinds, sleepCalm},
		&fakeEmbedder{vec: []float64{1, 0}}, [][]float64{{0, 1}, {1, 0, 0}}, 0.3, 0.7)
	if got != coldWinds+" [ID:0]" {
		t.Fatalf("got %q, want the token match cited, not the mis-sized vector", got)
	}
}

// An encode failure scores on the token term alone (design r3), whatever the
// failure: an error, no vectors, or a vector count that does not match.
func TestInsertCitationsEncodeFailureScoresTokens(t *testing.T) {
	for name, emb := range map[string]*fakeEmbedder{
		"error":       {err: errors.New("offline")},
		"no vectors":  {vec: []float64{1, 0}, count: -1},
		"short count": {vec: []float64{1, 0}, count: 1},
	} {
		answer := "Sleep came late that night again. " + coldWinds
		got, cited := InsertCitations(t.Context(), testCitationScorer(), answer, []string{sleepCalm, coldWinds},
			emb, [][]float64{{1, 0}, {0, 1}}, 0.7, 0.3)
		if !strings.HasSuffix(got, coldWinds+" [ID:1]") || len(cited) == 0 {
			t.Errorf("%s: got %q %v, want the token match cited", name, got, cited)
		}
	}
}

// Without a usable scorer the answer comes back unchanged and nothing is cited:
// no query builder, a builder without a term-weight dealer (TokenSimilarity
// would score 0 silently), or a tokenizer error. The fenced answer would come
// back with a "\n" if it were rebuilt.
func TestInsertCitationsScoringUnavailable(t *testing.T) {
	answer := coldWinds + fencedTail
	for name, scorer := range map[string]citationScorer{
		"nil query builder": {qb: nil, tokenize: wordTokenize},
		"no term weights":   {qb: &nlp.QueryBuilder{}, tokenize: wordTokenize},
		"tokenizer error": {qb: nlp.NewQueryBuilder(), tokenize: func(string) (string, error) {
			return "", errors.New("tokenizer pool not initialized")
		}},
	} {
		got, cited := InsertCitations(t.Context(), scorer, answer, []string{coldWinds}, nil, nil, 0.7, 0.3)
		if got != answer || cited != nil {
			t.Errorf("%s: got %q %v, want the answer unchanged", name, got, cited)
		}
	}
}

// Nothing to score returns the answer as given (fork: `if not chunks` and
// `if not pieces_`), not the rebuilt text.
func TestInsertCitationsNothingToScore(t *testing.T) {
	for name, tc := range map[string]struct {
		answer string
		texts  []string
	}{
		"no chunks":         {coldWinds + fencedTail, nil},
		"no piece of 5+":    {"```", []string{coldWinds}},
		"empty answer text": {"", []string{coldWinds}},
	} {
		got, cited := InsertCitations(t.Context(), testCitationScorer(), tc.answer, tc.texts, nil, nil, 0.7, 0.3)
		if got != tc.answer || cited != nil {
			t.Errorf("%s: got %q %v, want %q", name, got, cited, tc.answer)
		}
	}
}

// ---- threshold descent ----

func TestFindCitations(t *testing.T) {
	// Sentence 0 is very similar to chunk 0.
	// Sentence 1 is similar to chunk 1.
	sim := [][]float64{
		{0.9, 0.1},
		{0.1, 0.85},
	}
	cites := findCitations(sim)
	if len(cites) == 0 {
		t.Fatal("expected citations found")
	}
	if c, ok := cites[0]; !ok || len(c) == 0 || c[0] != 0 {
		t.Errorf("sentence 0 should cite chunk 0: %v", cites[0])
	}
	if c, ok := cites[1]; !ok || len(c) == 0 || c[0] != 1 {
		t.Errorf("sentence 1 should cite chunk 1: %v", cites[1])
	}
}

func TestFindCitations_ThresholdDescent(t *testing.T) {
	// All similarities are moderate (0.5) — none above 0.63*0.99=0.62
	// After 0.63*0.8=0.504, still below
	// After 0.504*0.8=0.403, 0.5 > 0.403*0.99=0.399 → found!
	sim := [][]float64{{0.5}}
	cites := findCitations(sim)
	if len(cites) == 0 {
		t.Fatal("expected citations after threshold descent")
	}
}

func TestFindCitations_NoMatch(t *testing.T) {
	sim := [][]float64{{0.1}}
	cites := findCitations(sim)
	if len(cites) != 0 {
		t.Errorf("expected no citations for low similarity")
	}
}

func TestMaxRow(t *testing.T) {
	if maxRow([]float64{1, 3, 2}) != 3 {
		t.Error("max should be 3")
	}
	if maxRow(nil) != 0 {
		t.Error("max of nil should be 0")
	}
}

// TestRepairBadCitationFormats covers the malformed-citation shapes
// RepairBadCitationFormats rewrites to "[ID:N]", including the
// markdown-asterisk-wrapped parenthetical form (**ID:5**) that mirrors Python
// agentic_rag.py:885's re.sub(r"\(\**(ID:\d+)\**\)", r"[\1]", ...).
func TestRepairBadCitationFormats(t *testing.T) {
	cases := []struct{ in, want string }{
		{"(**ID:5**)", "[ID:5]"}, // Python deep-research asterisk form
		{"(*ID: 5*)", "[ID:5]"},  // single star, spaced
		{"(ID:12)", "[ID:12]"},   // plain parenthetical (existing pattern)
		{"[ID: 12]", "[ID:12]"},  // already canonical-ish but spaced
		{"[ref=14] [ref: 15] [ref 16] [ref17]", "[ID:14] [ID:15] [ID:16] [ID:17]"},
		{"ref=18 ref:19 ref20", "[ID:18] [ID:19] [ID:20]"},
		{"[reference 31] prefer=32", "[reference 31] prefer=32"},
		{"https://example.com/?ref=12", "https://example.com/?ref=12"},
		{"Built in 1865 (**ID:1**).", "Built in 1865 [ID:1]."},
		{"plain text no cites", "plain text no cites"},
	}
	for _, c := range cases {
		if got := RepairBadCitationFormats(c.in); got != c.want {
			t.Errorf("RepairBadCitationFormats(%q) = %q, want %q", c.in, got, c.want)
		}
	}
}

func TestCitationStreamFilterPreservesURLRefQuery(t *testing.T) {
	var filter citationStreamFilter
	got := filter.write("See https://example.com/?ref=") + filter.write("12 now.") + filter.flush()
	if got != "See https://example.com/?ref=12 now." {
		t.Fatalf("URL query parameter changed by citation filtering: %q", got)
	}
}

// -----------------------------------------------------------------------

func TestCitationStreamFilter(t *testing.T) {
	var filter citationStreamFilter
	want := "Answer\n## Heading\n[2024][guide](https://example.com) end"
	got := ""
	for _, delta := range []string{"Answer[", "ID:0][ID:1-", "3][ID:Slot 0](ID: 2)#", "#0", "$", "$\n#", "# Heading\n[2024][guide](https://example.com) end"} {
		got += filter.write(delta)
		if !strings.HasPrefix(want, got) {
			t.Fatalf("stream leaked citation text: %q", got)
		}
	}
	got += filter.flush()
	if got != want {
		t.Fatalf("filtered answer=%q, want %q", got, want)
	}
}

func TestCitationStreamFilterHoldsRefMarkersAcrossDeltas(t *testing.T) {
	var filter citationStreamFilter
	if got := filter.write("Answer [ref="); got != "Answer " {
		t.Fatalf("partial ref marker leaked into stream: %q", got)
	}
	if got := filter.write("14] continues."); got != " continues." {
		t.Fatalf("completed ref marker leaked into stream: %q", got)
	}
}
