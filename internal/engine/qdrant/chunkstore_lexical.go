package qdrant

import (
	"fmt"
	"hash/fnv"
	"slices"
	"strconv"
	"strings"

	"ragflow/internal/engine/types"
)

// The lexical spec of a dataset collection: what ChunkStore indexes so that a
// query_string over the seven token fields of QueryBuilder can be answered.
// No tokenizer runs here; the token fields arrive tokenized (whitespace
// separated), exactly as the Elasticsearch engine receives them.
//
//   - lex_terms (payload, keyword array): the distinct terms of the seven
//     fields. The lexical filter of a text query matches on it.
//   - lexical (sparse vector, modifier idf): one index per term, the FNV-1a
//     32-bit hash of the term's bytes; weight = sum over the fields holding the
//     term of boost x tf-part, where the tf-part is min(tf, 1) for *_tks and
//     keyword fields and tf / (tf + 1.2) for *_ltks.
//   - A *_kwd value is one term, unsplit and as stored: Elasticsearch maps it
//     as a keyword and matches the whole value.
//
// lexicalSpecVersion is stamped on every point (lexical_spec_kwd), so a later
// change of any rule above is detectable in stored data.
const (
	lexicalSpecVersion = "u7-lexical-2-fnv1a32"
	lexicalVector      = "lexical"
	lexTermsField      = "lex_terms"
	lexSpecField       = "lexical_spec_kwd"
)

// lexicalField is one indexed field of the spec and its query boost.
type lexicalField struct {
	name  string
	boost float64
}

// lexicalFields is QueryBuilder's field set with its boosts
// (nlp/query_builder.go queryFields). The Elasticsearch engine's default for an
// empty Fields list (esoscommon/chunkfuncs.go) differs in the two title boosts.
var lexicalFields = []lexicalField{
	{"title_tks", 2},
	{"title_sm_tks", 2},
	{"important_kwd", 30},
	{"important_tks", 20},
	{"question_tks", 20},
	{"content_ltks", 2},
	{"content_sm_ltks", 1},
}

func isLexicalSource(field string) bool {
	for _, f := range lexicalFields {
		if f.name == field {
			return true
		}
	}
	return false
}

// lexicalTermIndex is the sparse index of one term.
func lexicalTermIndex(term string) uint32 {
	h := fnv.New32a()
	h.Write([]byte(term))
	return h.Sum32()
}

// fieldTerms returns the terms of one field value: a keyword value is one
// term per element, a token field is split on whitespace.
func fieldTerms(field string, value any) ([]string, error) {
	var parts []string
	switch v := value.(type) {
	case nil:
		return nil, nil
	case string:
		parts = []string{v}
	case []string:
		parts = v
	case []any:
		for _, item := range v {
			s, ok := item.(string)
			if !ok {
				return nil, fmt.Errorf("%w: lexical field %s holds %T", ErrUnsupported, field, item)
			}
			parts = append(parts, s)
		}
	default:
		return nil, fmt.Errorf("%w: lexical field %s holds %T", ErrUnsupported, field, value)
	}
	var terms []string
	for _, part := range parts {
		if strings.HasSuffix(field, "_kwd") {
			if part != "" {
				terms = append(terms, part)
			}
			continue
		}
		terms = append(terms, strings.Fields(part)...)
	}
	return terms, nil
}

// lexicalOf computes lex_terms and the lexical sparse vector of a payload.
func lexicalOf(payload map[string]any) ([]string, Sparse, error) {
	weights := map[string]float64{}
	for _, f := range lexicalFields {
		terms, err := fieldTerms(f.name, payload[f.name])
		if err != nil {
			return nil, Sparse{}, err
		}
		tf := map[string]int{}
		for _, t := range terms {
			tf[t]++
		}
		for t, n := range tf {
			part := 1.0 // min(tf, 1) for *_tks and keyword fields
			if strings.HasSuffix(f.name, "_ltks") {
				part = float64(n) / (float64(n) + 1.2)
			}
			weights[t] += f.boost * part
		}
	}
	return sortedTerms(weights), sparseOf(weights), nil
}

func sortedTerms(weights map[string]float64) []string {
	terms := make([]string, 0, len(weights))
	for t := range weights {
		terms = append(terms, t)
	}
	slices.Sort(terms)
	return terms
}

// sparseOf hashes terms to indices; colliding terms add their weights, since
// Qdrant takes each index once.
func sparseOf(weights map[string]float64) Sparse {
	byIndex := map[uint32]float64{}
	for t, w := range weights {
		byIndex[lexicalTermIndex(t)] += w
	}
	s := Sparse{Indices: make([]uint32, 0, len(byIndex)), Values: make([]float64, 0, len(byIndex))}
	for i := range byIndex {
		s.Indices = append(s.Indices, i)
	}
	slices.Sort(s.Indices)
	for _, i := range s.Indices {
		s.Values = append(s.Values, byIndex[i])
	}
	return s
}

// sameLexicalFieldSet reports whether a MatchTextExpr field list is the
// indexed set (names and boosts, any order); an empty list is the default.
func sameLexicalFieldSet(fields []string) bool {
	if len(fields) == 0 {
		return true
	}
	if len(fields) != len(lexicalFields) {
		return false
	}
	want := map[string]float64{}
	for _, f := range lexicalFields {
		want[f.name] = f.boost
	}
	for _, field := range fields {
		name, boostText, hasBoost := strings.Cut(field, "^")
		boost := 1.0
		if hasBoost {
			b, err := strconv.ParseFloat(boostText, 64)
			if err != nil {
				return false
			}
			boost = b
		}
		w, ok := want[name]
		if !ok || w != boost {
			return false
		}
		delete(want, name)
	}
	return len(want) == 0
}

// lexicalFieldSubset reports whether a MatchTextExpr field list is a strict
// subset of the indexed fields, each named once. The boosts must parse but are
// not served: the stored sparse vector carries the index's own boosts. The full
// set is never a subset: with boosts other than the index's it is the request
// sameLexicalFieldSet refuses, and the fields_cover_rows claim says nothing
// about weights.
func lexicalFieldSubset(fields []string) bool {
	if len(fields) == 0 || len(fields) >= len(lexicalFields) {
		return false
	}
	seen := map[string]bool{}
	for _, field := range fields {
		name, boostText, hasBoost := strings.Cut(field, "^")
		if hasBoost {
			if _, err := strconv.ParseFloat(boostText, 64); err != nil {
				return false
			}
		}
		if !isLexicalSource(name) || seen[name] {
			return false
		}
		seen[name] = true
	}
	return true
}

// fieldsCoverRows reads the caller's claim types.MatchTextFieldsCoverRows: absent
// is no claim, a bool is the claim, any other value is refused.
func fieldsCoverRows(options map[string]any) (bool, error) {
	value, ok := options[types.MatchTextFieldsCoverRows]
	if !ok {
		return false, nil
	}
	claim, ok := value.(bool)
	if !ok {
		return false, unsupported(fmt.Sprintf("%s=%T", types.MatchTextFieldsCoverRows, value))
	}
	return claim, nil
}
