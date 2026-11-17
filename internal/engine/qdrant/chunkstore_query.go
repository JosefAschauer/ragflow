package qdrant

import (
	"fmt"
	"strconv"
	"strings"
)

// The query_string subset QueryBuilder.Question emits (nlp/query_builder.go),
// parsed into the clauses the lexical filter and the sparse query need:
//
//	query   := clause ( [OR] clause )*
//	clause  := term [^n] | "phrase words" [~n] [^n] | ( query ) [^n]
//
// OR between clauses is Lucene's default should; inside a group every item is
// optional, so a group matches when any item matches. A phrase matches when
// all its words are terms of the chunk (slop is not checked), or when the
// whole phrase is one keyword term (a *_kwd value, which Elasticsearch
// matches whole). Terms are ASCII-lowercased as lowerCaseQueryText does.
// Every other query_string construct (AND, NOT, +/-, field:, wildcards,
// fuzzy, ranges, regexps, a boost that is not digits[.digits][e[+-]digits]) is an error
// naming the position: the parser never approximates.
type queryNode struct {
	term     string      // a term
	words    []string    // a phrase
	children []queryNode // a group
	boost    float64
	boosted  bool
}

type queryParser struct {
	s   string
	pos int
}

func (p *queryParser) fail(format string, args ...any) error {
	return fmt.Errorf("%w: query_string at position %d: %s", ErrUnsupported, p.pos, fmt.Sprintf(format, args...))
}

func (p *queryParser) skipSpace() {
	for p.pos < len(p.s) && isQuerySpace(p.s[p.pos]) {
		p.pos++
	}
}

func isQuerySpace(c byte) bool { return c == ' ' || c == '\t' || c == '\n' || c == '\r' }

// parseQueryString returns the top-level clauses. When the whole query is one
// unboosted group, its items are the top level: Lucene's parser returns the
// single clause itself, so minimum_should_match applies to that group's items.
func parseQueryString(s string) ([]queryNode, error) {
	p := &queryParser{s: s}
	clauses, err := p.sequence(false)
	if err != nil {
		return nil, err
	}
	if len(clauses) == 0 {
		return nil, p.fail("empty query")
	}
	for len(clauses) == 1 && clauses[0].children != nil && !clauses[0].boosted {
		clauses = clauses[0].children
	}
	return clauses, nil
}

func (p *queryParser) sequence(inGroup bool) ([]queryNode, error) {
	var out []queryNode
	expectClause := true // after start or OR
	sawOR := false
	for {
		p.skipSpace()
		if p.pos >= len(p.s) {
			if inGroup {
				return nil, p.fail("unclosed group")
			}
			break
		}
		if p.s[p.pos] == ')' {
			if !inGroup {
				return nil, p.fail("unbalanced )")
			}
			break
		}
		if word := p.peekWord(); word == "OR" {
			if expectClause {
				return nil, p.fail("OR without a left clause")
			}
			p.pos += 2
			expectClause, sawOR = true, true
			continue
		} else if word == "AND" || word == "NOT" {
			return nil, p.fail("operator %s", word)
		}
		node, err := p.clause()
		if err != nil {
			return nil, err
		}
		out = append(out, node)
		expectClause, sawOR = false, false
	}
	if sawOR {
		return nil, p.fail("OR without a right clause")
	}
	return out, nil
}

// peekWord returns the bare word at pos when it is delimited like an operator.
func (p *queryParser) peekWord() string {
	end := p.pos
	for end < len(p.s) && p.s[end] >= 'A' && p.s[end] <= 'Z' {
		end++
	}
	if end == p.pos || (end < len(p.s) && !isQuerySpace(p.s[end]) && p.s[end] != '(' && p.s[end] != '"') {
		return ""
	}
	return p.s[p.pos:end]
}

func (p *queryParser) clause() (queryNode, error) {
	var node queryNode
	switch c := p.s[p.pos]; c {
	case '(':
		p.pos++
		children, err := p.sequence(true)
		if err != nil {
			return node, err
		}
		if len(children) == 0 {
			return node, p.fail("empty group")
		}
		p.pos++ // ')'
		node.children = children
	case '"':
		words, err := p.phrase()
		if err != nil {
			return node, err
		}
		node.words = words
		if p.pos < len(p.s) && p.s[p.pos] == '~' {
			p.pos++
			if _, err := p.number(); err != nil {
				return node, err
			}
		}
	default:
		term, err := p.term()
		if err != nil {
			return node, err
		}
		node.term = term
		if p.pos < len(p.s) && p.s[p.pos] == '~' {
			return node, p.fail("fuzzy term")
		}
	}
	node.boost = 1
	if p.pos < len(p.s) && p.s[p.pos] == '^' {
		p.pos++
		b, err := p.number()
		if err != nil {
			return node, err
		}
		node.boost, node.boosted = b, b != 1
	}
	if p.pos < len(p.s) && !isQuerySpace(p.s[p.pos]) && p.s[p.pos] != ')' && p.s[p.pos] != '(' && p.s[p.pos] != '"' {
		return node, p.fail("unexpected %q", p.s[p.pos])
	}
	return node, nil
}

// number is a boost: digits, optionally "." digits, optionally an exponent
// ("e" or "E", a sign, digits). Lucene's NUMBER token has no exponent, but
// QueryBuilder prints a weight with %v (query_builder.go:565), which writes a
// small weight as 9e-05; Elasticsearch takes the boost as a float.
func (p *queryParser) number() (float64, error) {
	start := p.pos
	digits := func() int {
		n := 0
		for p.pos < len(p.s) && p.s[p.pos] >= '0' && p.s[p.pos] <= '9' {
			p.pos++
			n++
		}
		return n
	}
	if digits() == 0 {
		return 0, p.fail("number expected")
	}
	if p.pos < len(p.s) && p.s[p.pos] == '.' {
		p.pos++
		if digits() == 0 {
			return 0, p.fail("digits expected after .")
		}
	}
	if p.pos < len(p.s) && (p.s[p.pos] == 'e' || p.s[p.pos] == 'E') {
		p.pos++
		if p.pos < len(p.s) && (p.s[p.pos] == '+' || p.s[p.pos] == '-') {
			p.pos++
		}
		if digits() == 0 {
			return 0, p.fail("digits expected in the exponent")
		}
	}
	return strconv.ParseFloat(p.s[start:p.pos], 64)
}

// reservedTermChars start an unsupported construct when unescaped.
const reservedTermChars = `:!{}[]/*?&|~^`

func (p *queryParser) term() (string, error) {
	var b strings.Builder
	if c := p.s[p.pos]; c == '+' || c == '-' {
		return "", p.fail("required or prohibited clause %q", c)
	}
	for p.pos < len(p.s) {
		c := p.s[p.pos]
		if isQuerySpace(c) || c == '(' || c == ')' || c == '"' || c == '^' || c == '~' {
			break
		}
		if c == '\\' {
			if p.pos+1 >= len(p.s) {
				return "", p.fail("dangling escape")
			}
			b.WriteByte(p.s[p.pos+1])
			p.pos += 2
			continue
		}
		if strings.IndexByte(reservedTermChars, c) >= 0 {
			return "", p.fail("reserved character %q", c)
		}
		b.WriteByte(asciiLower(c))
		p.pos++
	}
	if b.Len() == 0 {
		return "", p.fail("empty term")
	}
	return b.String(), nil
}

func (p *queryParser) phrase() ([]string, error) {
	p.pos++ // opening quote
	var b strings.Builder
	for {
		if p.pos >= len(p.s) {
			return nil, p.fail("unclosed phrase")
		}
		c := p.s[p.pos]
		if c == '"' {
			p.pos++
			break
		}
		if c == '\\' && p.pos+1 < len(p.s) {
			b.WriteByte(p.s[p.pos+1])
			p.pos += 2
			continue
		}
		b.WriteByte(asciiLower(c))
		p.pos++
	}
	words := strings.Fields(b.String())
	if len(words) == 0 {
		return nil, p.fail("empty phrase")
	}
	return words, nil
}

func asciiLower(c byte) byte {
	if c >= 'A' && c <= 'Z' {
		return c + ('a' - 'A')
	}
	return c
}

// lexicalCondition is a clause's condition on lex_terms.
func lexicalCondition(n queryNode) map[string]any {
	match := func(term string) map[string]any {
		return map[string]any{"key": lexTermsField, "match": map[string]any{"value": term}}
	}
	switch {
	case n.children != nil:
		var anyTerms []any
		var should []any
		for _, c := range n.children {
			if c.term != "" {
				anyTerms = append(anyTerms, c.term)
				continue
			}
			should = append(should, lexicalCondition(c))
		}
		if len(anyTerms) > 0 {
			should = append([]any{map[string]any{"key": lexTermsField, "match": map[string]any{"any": anyTerms}}}, should...)
		}
		if len(should) == 1 {
			return should[0].(map[string]any)
		}
		return map[string]any{"should": should}
	case n.words != nil:
		if len(n.words) == 1 {
			return match(n.words[0])
		}
		all := make([]any, len(n.words))
		for i, w := range n.words {
			all[i] = match(w)
		}
		return map[string]any{"should": []any{map[string]any{"must": all}, match(strings.Join(n.words, " "))}}
	default:
		return match(n.term)
	}
}

// minShouldCount is Lucene's minimum_should_match for a fraction over n
// optional clauses: the percent FormatMinimumShouldMatchPercent writes,
// n*pct/100 truncated, and at least one clause (a query of only optional
// clauses needs one to match).
func minShouldCount(n int, fraction float64) int {
	pct := int(fraction*100 + 0.5 + 1e-9)
	m := n * pct / 100
	return max(1, min(m, n))
}

// lexicalFilter is the min_should condition of the clauses.
func lexicalFilter(clauses []queryNode, fraction float64) map[string]any {
	conds := make([]any, len(clauses))
	for i, c := range clauses {
		conds[i] = lexicalCondition(c)
	}
	return map[string]any{"min_should": map[string]any{"conditions": conds, "min_count": minShouldCount(len(clauses), fraction)}}
}

// querySparse is the sparse query: each term the filter can match on, with
// the product of its enclosing boosts; a phrase adds its words and its whole.
func querySparse(clauses []queryNode) Sparse {
	weights := map[string]float64{}
	var walk func(n queryNode, mult float64)
	walk = func(n queryNode, mult float64) {
		w := mult * n.boost
		switch {
		case n.children != nil:
			for _, c := range n.children {
				walk(c, w)
			}
		case n.words != nil:
			for _, word := range n.words {
				weights[word] += w
			}
			if len(n.words) > 1 {
				weights[strings.Join(n.words, " ")] += w
			}
		default:
			weights[n.term] += w
		}
	}
	for _, c := range clauses {
		walk(c, 1)
	}
	return sparseOf(weights)
}
