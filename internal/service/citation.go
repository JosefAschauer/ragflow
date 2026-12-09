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
	"regexp"
	"strconv"
	"strings"
	"unicode/utf8"

	"ragflow/internal/common"
	"ragflow/internal/service/nlp"
	"ragflow/internal/tokenizer"

	"go.uber.org/zap"
)

// citationSplitPattern is the fork's sentence boundary (rag/nlp/search.py:1883,
// insert_citations): a CJK/Arabic terminator or newline after any character
// but a table pipe, or a Latin/Arabic letter followed by an ASCII or Arabic
// terminator and a space or newline. ASCII "," and "." alone never split.
const citationSplitPattern = `[^\|][；。？!！،؛؟۔\n]|[a-z\x{0600}-\x{06FF}][.?;!،؛؟][ \n]`

var (
	citationSplitRE = regexp.MustCompile(citationSplitPattern)
	// citationSplitPrefixRE is the same boundary anchored at the start, as the
	// fork's fix-up loop tests it with re.match.
	citationSplitPrefixRE = regexp.MustCompile(`^(?:` + citationSplitPattern + `)`)
)

// minCitationPieceRunes is the fork's `len(t) < 5` filter: characters, untrimmed.
const minCitationPieceRunes = 5

// Embedder abstracts embedding-model access so InsertCitations is testable.
type Embedder interface {
	Encode(ctx context.Context, texts []string) ([][]float64, error)
}

// citationScorer is the token side of citation scoring: the query builder that
// weighs terms and the tokenizer that splits text into them (the fork's
// qryr.rmWWW and rag_tokenizer.tokenize).
type citationScorer struct {
	qb       *nlp.QueryBuilder
	tokenize func(string) (string, error)
}

// processCitationScorer is the process-wide scorer: the query builder and the
// tokenizer the API server initialises at startup.
func processCitationScorer() citationScorer {
	return citationScorer{qb: nlp.GetQueryBuilder(), tokenize: tokenizer.Tokenize}
}

// scorerOrProcess returns *override, or the process-wide scorer when it is nil.
func scorerOrProcess(override *citationScorer) citationScorer {
	if override != nil {
		return *override
	}
	return processCitationScorer()
}

// tokens is the fork's rag_tokenizer.tokenize(qryr.rmWWW(text)).split().
func (c citationScorer) tokens(text string) ([]string, error) {
	tokenized, err := c.tokenize(c.qb.RmWWW(text))
	if err != nil {
		return nil, err
	}
	return strings.Fields(tokenized), nil
}

// CitationMarkerPattern matches "[ID:N]" or bare "[N]" with Arabic digit support,
// allowing optional whitespace after "ID:" (e.g. "[ID: 12]").
var CitationMarkerPattern = regexp.MustCompile(`\[(?:ID:\s*)?([0-9\x{0660}-\x{0669}\x{06F0}-\x{06F9}]+)\]`)

// badCitationPatterns match malformed citation shapes that LLMs sometimes emit
var badCitationPatterns = []*regexp.Regexp{
	regexp.MustCompile(`\(\s*ID\s*[:： ]*\s*([0-9\x{0660}-\x{0669}\x{06F0}-\x{06F9}]+)\s*\)`),            // (ID: 12)
	regexp.MustCompile(`\[\s*ID\s*[:： ]*\s*([0-9\x{0660}-\x{0669}\x{06F0}-\x{06F9}]+)\s*\]`),            // [ID: 12]
	regexp.MustCompile(`【\s*ID\s*[:： ]*\s*([0-9\x{0660}-\x{0669}\x{06F0}-\x{06F9}]+)\s*】`),              // 【ID: 12】
	regexp.MustCompile(`(?i)\[\s*ref\s*(?:[:=]\s*|\s+)([0-9\x{0660}-\x{0669}\x{06F0}-\x{06F9}]+)\s*\]`), // [ref=12], [ref: 12], [ref 12]
	regexp.MustCompile(`(?i)\[\s*ref\s*([0-9\x{0660}-\x{0669}\x{06F0}-\x{06F9}]+)\s*\]`),                // [ref12]
	regexp.MustCompile(`(?i)\bref\s*([0-9\x{0660}-\x{0669}\x{06F0}-\x{06F9}]+)\b`),                      // ref12
	// (**ID:5**) / (*ID: 5*) — markdown-asterisk-wrapped parenthetical cites that
	// models sometimes emit instead of [ID:5]. Mirrors Python agentic_rag.py:885
	// `re.sub(r"\(\**(ID:\d+)\**\)", r"[\1]", ...)`, which deep-research runs over
	// its final answer before it reaches the UI.
	regexp.MustCompile(`\(\s*\**\s*ID\s*[:： ]*\s*([0-9\x{0660}-\x{0669}\x{06F0}-\x{06F9}]+)\s*\**\s*\)`), // (**ID: 12**)
}

// standaloneRefCitationPattern covers the unbracketed ref=12/ref:12 forms.
// It is applied separately so URL query parameters such as ?ref=12 are left
// untouched.
var standaloneRefCitationPattern = regexp.MustCompile(`(?i)\bref\s*[:=]\s*([0-9\x{0660}-\x{0669}\x{06F0}-\x{06F9}]+)\b`)
var citationURLPattern = regexp.MustCompile(`(?i)\bhttps?://[^\s<>()]+`)

func citationIndexInsideURL(text string, index int) bool {
	for _, span := range citationURLPattern.FindAllStringIndex(text, -1) {
		if index >= span[0] && index < span[1] {
			return true
		}
	}
	return false
}

func replaceStandaloneRefCitations(text string, replacement func(string) string) string {
	matches := standaloneRefCitationPattern.FindAllStringSubmatchIndex(text, -1)
	if len(matches) == 0 {
		return text
	}
	var b strings.Builder
	b.Grow(len(text))
	last := 0
	for _, m := range matches {
		b.WriteString(text[last:m[0]])
		if citationIndexInsideURL(text, m[0]) {
			b.WriteString(text[m[0]:m[1]])
		} else {
			b.WriteString(replacement(normalizeArabicDigits(text[m[2]:m[3]])))
		}
		last = m[1]
	}
	b.WriteString(text[last:])
	return b.String()
}

// InsertCitations decorates answer with [ID:n] citation markers, as the fork's
// Dealer.insert_citations (rag/nlp/search.py:1862-1945):
//  1. Split the answer into pieces; a ``` block is one piece.
//  2. Score the pieces of at least five characters against every chunk with
//     the hybrid similarity tkWeight·token + vtWeight·cosine, which is the
//     token similarity alone when every cosine is 0 (nlp.HybridSimilarity).
//  3. Threshold descent (0.63 → 0.3, ×0.8 per round): a piece cites the chunks
//     scoring above 0.99 of its best, at most 4.
//  4. Rebuild the answer with " [ID:n]" after each citing piece, each chunk once.
//
// citationTexts[n] is chunk n's citation text (citationTextForChunk) and n its
// position in the list the caller returns as the reference. chunkVectors[n] is
// its vector; a missing one, or one whose length differs from the answer
// encoding, scores cosine 0 (the fork substitutes zeros). A nil embedder, an
// encode error or an empty encoding scores on the token term alone.
//
// Returns the rebuilt answer and the cited positions. With no citation texts,
// no piece long enough, or no usable scorer it returns answer unchanged.
func InsertCitations(ctx context.Context, scorer citationScorer, answer string, citationTexts []string, embedder Embedder, chunkVectors [][]float64, tkWeight, vtWeight float64) (string, []int) {
	if len(citationTexts) == 0 {
		return answer, nil
	}
	pieces, idx := splitAnswer(answer)
	if len(idx) == 0 {
		return answer, nil
	}
	if !scorer.qb.WeighsTerms() || scorer.tokenize == nil {
		common.Warn("citation scoring unavailable: no query builder term weights")
		return answer, nil
	}
	chunkTokens := make([][]string, len(citationTexts))
	for i, text := range citationTexts {
		tks, err := scorer.tokens(text)
		if err != nil {
			common.Warn("citation scoring unavailable: tokenizer failed", zap.Error(err))
			return answer, nil
		}
		chunkTokens[i] = tks
	}
	scored := make([]string, len(idx))
	pieceTokens := make([][]string, len(idx))
	for k, i := range idx {
		scored[k] = pieces[i]
		tks, err := scorer.tokens(pieces[i])
		if err != nil {
			common.Warn("citation scoring unavailable: tokenizer failed", zap.Error(err))
			return answer, nil
		}
		pieceTokens[k] = tks
	}

	pieceVecs := encodeCitationPieces(ctx, embedder, scored)
	chunkVecs := make([][]float64, len(citationTexts))
	copy(chunkVecs, chunkVectors)

	sims := make([][]float64, len(idx))
	for k := range idx {
		var pieceVec []float64
		if pieceVecs != nil {
			pieceVec = pieceVecs[k]
		}
		sims[k], _, _ = nlp.HybridSimilarity(pieceVec, chunkVecs, pieceTokens[k], chunkTokens, tkWeight, vtWeight, scorer.qb, "")
	}
	return applyCitations(pieces, idx, findCitations(sims), len(citationTexts))
}

// encodeCitationPieces encodes the scored pieces, or returns nil (token term
// only) for a nil embedder, an encode error, or an encoding that does not give
// one vector per piece.
func encodeCitationPieces(ctx context.Context, embedder Embedder, pieces []string) [][]float64 {
	if embedder == nil {
		return nil
	}
	vecs, err := embedder.Encode(ctx, pieces)
	if err != nil {
		common.Warn("citation encode failed; scoring on tokens only", zap.Error(err))
		return nil
	}
	if len(vecs) != len(pieces) {
		common.Warn("citation encode returned the wrong vector count; scoring on tokens only",
			zap.Int("pieces", len(pieces)), zap.Int("vectors", len(vecs)))
		return nil
	}
	return vecs
}

// splitAnswer splits answer into the fork's pieces (search.py:1866-1890) and
// returns them with the positions of the pieces long enough to be scored.
// Joining pieces gives the answer back, plus a "\n" after each ``` block.
func splitAnswer(answer string) ([]string, []int) {
	parts := splitKeepingFences(answer)
	var pieces []string
	if len(parts) >= 3 {
		for i := 0; i < len(parts); {
			if parts[i] != "```" {
				pieces = append(pieces, splitCitationSentences(parts[i])...)
				i++
				continue
			}
			// A ``` block runs to its closing fence, or to the end when unclosed.
			st := i
			i++
			for i < len(parts) && parts[i] != "```" {
				i++
			}
			if i < len(parts) {
				i++
			}
			pieces = append(pieces, strings.Join(parts[st:i], "")+"\n")
		}
	} else {
		pieces = splitCitationSentences(answer)
	}
	// Each separator gives its first character back to the piece before it.
	for i := 1; i < len(pieces); i++ {
		if citationSplitPrefixRE.MatchString(pieces[i]) {
			_, size := utf8.DecodeRuneInString(pieces[i])
			pieces[i-1] += pieces[i][:size]
			pieces[i] = pieces[i][size:]
		}
	}
	var idx []int
	for i, p := range pieces {
		if utf8.RuneCountInString(p) >= minCitationPieceRunes {
			idx = append(idx, i)
		}
	}
	return pieces, idx
}

// splitKeepingFences is Python's re.split(r"(```)", s): the text between
// fences with each fence kept as its own element.
func splitKeepingFences(s string) []string {
	texts := strings.Split(s, "```")
	parts := make([]string, 0, 2*len(texts)-1)
	for i, t := range texts {
		if i > 0 {
			parts = append(parts, "```")
		}
		parts = append(parts, t)
	}
	return parts
}

// splitCitationSentences is Python's re.split over the fork's boundary with the
// separator captured: text, separator, text, …, text (empty texts kept).
func splitCitationSentences(text string) []string {
	var out []string
	prev := 0
	for _, m := range citationSplitRE.FindAllStringIndex(text, -1) {
		out = append(out, text[prev:m[0]], text[m[0]:m[1]])
		prev = m[1]
	}
	return append(out, text[prev:])
}

// applyCitations rebuilds the answer from pieces with " [ID:n]" after each
// citing piece, each chunk once (search.py:1925-1943). cites maps a position in
// idx to the chunks it cites.
//
// n is the cited chunk's POSITION in the caller's chunk list, not its chunk id:
// the caller returns that same list as the reference, and the client resolves a
// marker by indexing it with the number the marker carries. A chunk id (opaque
// text, only digits parse) would come back as a dead marker on both consumers.
func applyCitations(pieces []string, idx []int, cites map[int][]int, chunkCount int) (string, []int) {
	markers := make(map[int]string, len(cites))
	seen := make(map[int]bool)
	var cited []int
	for k, i := range idx {
		var b strings.Builder
		for _, c := range cites[k] {
			if c < 0 || c >= chunkCount || seen[c] {
				continue
			}
			seen[c] = true
			cited = append(cited, c)
			b.WriteString(" [ID:" + strconv.Itoa(c) + "]")
		}
		markers[i] = b.String()
	}
	var out strings.Builder
	for i, p := range pieces {
		out.WriteString(p)
		out.WriteString(markers[i])
	}
	return out.String(), cited
}

// findCitations is the fork's threshold descent over sim[piece][chunk].
func findCitations(sim [][]float64) map[int][]int {
	cites := make(map[int][]int)
	thr := 0.63
	for thr > 0.3 && len(cites) == 0 {
		for i := range sim {
			mx := maxRow(sim[i]) * 0.99
			if mx < thr {
				continue
			}
			var matches []int
			for j, s := range sim[i] {
				if s > mx {
					matches = append(matches, j)
				}
			}
			if len(matches) > 4 {
				matches = matches[:4]
			}
			if len(matches) > 0 {
				cites[i] = matches
			}
		}
		thr *= 0.8
	}
	return cites
}

func maxRow(row []float64) float64 {
	if len(row) == 0 {
		return 0
	}
	mx := row[0]
	for _, v := range row[1:] {
		if v > mx {
			mx = v
		}
	}
	return mx
}

// normalizeArabicDigits converts Arabic-Indic (U+0660-0669) and
// Eastern Arabic-Indic (U+06F0-06F9) digits to ASCII.
func normalizeArabicDigits(s string) string {
	if s == "" {
		return s
	}
	var b strings.Builder
	b.Grow(len(s))
	for _, r := range s {
		switch {
		case r >= 0x0660 && r <= 0x0669:
			b.WriteRune(r - 0x0660 + '0')
		case r >= 0x06F0 && r <= 0x06F9:
			b.WriteRune(r - 0x06F0 + '0')
		default:
			b.WriteRune(r)
		}
	}
	return b.String()
}

// HasCitationMarkers reports whether answer already contains canonical citation markers.
func HasCitationMarkers(answer string) bool {
	if answer == "" {
		return false
	}
	return CitationMarkerPattern.MatchString(normalizeArabicDigits(answer))
}

// ExtractCitationMarkers returns chunk indices from citation markers within [0, maxIndex).
// Preserves first-seen order, no duplicates.
func ExtractCitationMarkers(answer string, maxIndex int) []int {
	if answer == "" || maxIndex <= 0 {
		return nil
	}
	seen := make(map[int]struct{})
	var out []int
	for _, m := range CitationMarkerPattern.FindAllStringSubmatch(normalizeArabicDigits(answer), -1) {
		if len(m) < 2 {
			continue
		}
		var n int
		for _, r := range m[1] {
			if r < '0' || r > '9' {
				n = 0
				break
			}
			n = n*10 + int(r-'0')
		}
		if n < 0 || n >= maxIndex {
			continue
		}
		if _, ok := seen[n]; ok {
			continue
		}
		seen[n] = struct{}{}
		out = append(out, n)
	}
	return out
}

// RepairBadCitationFormats rewrites bad citation shapes into canonical "[ID:N]" form
func RepairBadCitationFormats(answer string) string {
	if answer == "" {
		return answer
	}
	working := answer
	for _, pat := range badCitationPatterns {
		matches := pat.FindAllStringSubmatchIndex(working, -1)
		if len(matches) == 0 {
			continue
		}
		var b strings.Builder
		b.Grow(len(working))
		last := 0
		for _, m := range matches {
			b.WriteString(working[last:m[0]])
			digits := normalizeArabicDigits(working[m[2]:m[3]])
			b.WriteString("[ID:")
			b.WriteString(digits)
			b.WriteString("]")
			last = m[1]
		}
		b.WriteString(working[last:])
		working = b.String()
	}
	working = replaceStandaloneRefCitations(working, func(digits string) string { return "[ID:" + digits + "]" })
	return working
}

// slotCitationPattern matches slot-table citations that leak into the final
// answer. The compose prompt's Research Summary renders the slot draft
// ("- slot 0 [entity]: ..."), and models occasionally cite those internal
// lines with the citation format instead of the evidence blocks:
// "[ID:Slot 0]", "[ID: slot 0]", "[Slot 0]". Such markers index the internal
// slot table — no chunk the user can open — so they must be rewritten into
// citations of the chunk the slot was filled from, or dropped.
var slotCitationPattern = regexp.MustCompile(`(?i)\[\s*(?:ID\s*[:： ]*\s*)?slot\s*([0-9]+)\s*\]`)

// rangeCitationPattern matches range-merged citations: "[ID:1-3]", "[ID: 1 - 3]",
// "[ID:1~3]". Models sometimes compress consecutive individual citations
// ([ID:1][ID:2][ID:3]) into such a range on their own — no code path produces
// it, and no chunk resolves through it, so it must be normalized defensively.
var rangeCitationPattern = regexp.MustCompile(`(?i)\[\s*ID\s*[:： ]*\s*([0-9]+)\s*[-–—~～]\s*([0-9]+)\s*\]`)

// Keep an unfinished citation until its closing delimiter arrives. Retaining
// the trailing word also preserves the word boundaries used by refN markers.
var citationStreamTailPattern = regexp.MustCompile(`(?i)[\[(【][\s*idslotref:=：0-9\x{0660}-\x{0669}\x{06F0}-\x{06F9}–—~～-]*$|#{1,2}(?:[0-9]+\$?)?$|\bref\s*[:=]?\s*[0-9\x{0660}-\x{0669}\x{06F0}-\x{06F9}]*$|\w+$`)

func stripCitations(text string) string {
	text = cleanCitationMarkers(text)
	text = canonicalIDMarkerPattern.ReplaceAllString(text, "")
	text = slotCitationPattern.ReplaceAllString(text, "")
	text = rangeCitationPattern.ReplaceAllString(text, "")
	for _, pattern := range badCitationPatterns {
		text = pattern.ReplaceAllString(text, "")
	}
	text = replaceStandaloneRefCitations(text, func(string) string { return "" })
	return text
}

type citationStreamFilter struct {
	pending string
}

func (f *citationStreamFilter) write(delta string) string {
	f.pending += delta
	end := len(f.pending)
	if tail := citationStreamTailPattern.FindStringIndex(f.pending); tail != nil {
		// A complete URL can end in a query parameter such as `?ref=12`.
		// Keep that span together so URL context is still available when
		// stripCitations checks the standalone ref marker.
		if !citationIndexInsideURL(f.pending, tail[0]) {
			end = tail[0]
		}
	}
	text := stripCitations(f.pending[:end])
	f.pending = f.pending[end:]
	return text
}

func (f *citationStreamFilter) flush() string {
	text := stripCitations(f.pending)
	f.pending = ""
	return text
}

// canonicalIDMarkerPattern matches a citation marker that carries the literal
// "ID:" prefix — the form the citation rules prescribe, and the only one that can
// be removed from the answer without risking ordinary text like "[2024]".
var canonicalIDMarkerPattern = regexp.MustCompile(
	`(?i)\[\s*ID\s*[:： ]*\s*[0-9\x{0660}-\x{0669}\x{06F0}-\x{06F9}]+\s*\]`)
