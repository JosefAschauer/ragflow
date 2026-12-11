package datasetartifact

import (
	"errors"
	"testing"
)

// The structure keyword fallback's MatchingText (RC-644 F1): the stripped
// keyword text is tokenized like the content it is searched in, then every term
// passes the literal-term guard. These pins inject the tokenizer; the real
// analyzer is exercised by the rc644 integration pins (P11b, P11c, P11g).

// cannedTokenizer answers one fixed output per input and records what it saw.
type cannedTokenizer struct {
	out  map[string]string
	err  error
	seen []string
}

func (c *cannedTokenizer) tokenize(text string) (string, error) {
	c.seen = append(c.seen, text)
	if c.err != nil {
		return "", c.err
	}
	return c.out[text], nil
}

// U1: the terms are the tokenizer's output, and the guard runs after the
// tokenizer: an upper-case word and a leading minus in that output still come
// out as literal terms.
func TestGraphFallbackMatchTextUsesTokenizerOutputThenGuard(t *testing.T) {
	tok := &cannedTokenizer{out: map[string]string{"keyword": "Mixed AND -bar"}}
	got := graphFallbackMatchText("keyword", tok.tokenize)
	if want := `mixed and \-bar`; got != want {
		t.Fatalf("MatchingText = %q, want %q (the tokenizer output, guarded)", got, want)
	}
	if len(tok.seen) != 1 || tok.seen[0] != "keyword" {
		t.Fatalf("tokenizer saw %q, want the stripped keyword text once", tok.seen)
	}
}

// U2: the review's shapes; each output is what the rag analyzer makes of the
// input (\W+ to a space, lower-cased), so the MatchingText is the indexed
// terms, never the untokenized `-foo` / `foo-bar`.
func TestGraphFallbackMatchTextShapesFromTokenizer(t *testing.T) {
	cases := []struct{ in, tokenized, want string }{
		{"-foo", "foo", "foo"},
		{"foo-bar", "foo bar", "foo bar"},
		{"+x AND y", "x and y", "x and y"},
		{"西湖龙井　好茶", "西湖 龙井 好 茶", "西湖 龙井 好 茶"},
	}
	for _, c := range cases {
		tok := &cannedTokenizer{out: map[string]string{c.in: c.tokenized}}
		if got := graphFallbackMatchText(c.in, tok.tokenize); got != c.want {
			t.Errorf("MatchingText(%q) = %q, want %q", c.in, got, c.want)
		}
	}
}

// U3: a failing tokenizer (no pool) leaves the untokenized text, and the
// guard still makes every term literal: no operator word, no leading sign, no
// non-ASCII word break reaches the engine's parser.
func TestGraphFallbackMatchTextTokenizerErrorKeepsGuard(t *testing.T) {
	tok := &cannedTokenizer{err: errors.New("tokenizer pool not initialized")}
	cases := []struct{ in, want string }{
		{"-foo", `\-foo`},
		{"foo-bar", "foo-bar"},
		{"+x AND y", `\+x and y`},
		{"西湖　龙井", "西湖 龙井"},
	}
	for _, c := range cases {
		if got := graphFallbackMatchText(c.in, tok.tokenize); got != c.want {
			t.Errorf("MatchingText(%q) with a failing tokenizer = %q, want %q", c.in, got, c.want)
		}
	}
}

// U4: a keyword the tokenizer reduces to nothing keeps its own text, guarded
// (the writer stores the raw text in the same case).
func TestGraphFallbackMatchTextEmptyTokenizationKeepsGuardedText(t *testing.T) {
	tok := &cannedTokenizer{out: map[string]string{"---": ""}}
	if got, want := graphFallbackMatchText("---", tok.tokenize), `\---`; got != want {
		t.Fatalf("MatchingText(---) = %q, want %q", got, want)
	}
}
