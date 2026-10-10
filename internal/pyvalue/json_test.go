package pyvalue

import (
	"errors"
	"strings"
	"testing"
)

// repr(json.loads(text)) as production's CPython 3.13.11 answers.
func TestJSONLoadsIsPythonJSONLoads(t *testing.T) {
	for text, want := range map[string]string{
		`{"b": 1, "a": 2, "b": [3, {}]}`:                           "{'b': [3, {}], 'a': 2}",
		`[1e400, -1e400, 1e-400, NaN, -Infinity, -0, 0.5e1, 1E+2]`: "[inf, -inf, 0.0, nan, -inf, 0, 5.0, 100.0]",
		`"` + bs + `ud800` + bs + `ud800` + bs + `udc00"`:          "'" + bs + "ud800\U00010000'",
		`["` + bs + `udc00", "` + bs + `ud83d` + bs + `ude00", "` + bs + `u00e9` + bs + `/` + bs + `b"]`: "['" + bs +
			"udc00', '\U0001f600', '\U000000e9/" + bs + "x08']",
		`{"it` + bs + `u0027s": "x` + bs + `"y", "k": [true, false, null]}`: `{"it's": 'x"y', 'k': [True, False, None]}`,
		" \t\n\r[ 1 , 2 ]\r\n":           "[1, 2]",
		strings.Repeat("1", 4301) + ".0": "inf",
	} {
		value, err := JSONLoads(text, 8, SurrogatePass)
		if err != nil {
			t.Errorf("json.loads(%.40q): %v", text, err)
			continue
		}
		if got := Repr(value); got != want {
			t.Errorf("json.loads(%.40q) = %s, want %s", text, got, want)
		}
	}
	for _, text := range []string{strings.Repeat("1", 4300), "-" + strings.Repeat("1", 4300)} {
		if _, err := JSONLoads(text, 8, SurrogatePass); err != nil {
			t.Errorf("json.loads of %d characters: %v", len(text), err)
		}
	}
	for text, want := range map[string]error{
		"01": ErrJSONSyntax, "[1,]": ErrJSONSyntax, `{"a" 1}`: ErrJSONSyntax, "\"\x01\"": ErrJSONSyntax,
		"-": ErrJSONSyntax, "-a": ErrJSONSyntax, "1.": ErrJSONSyntax, ".5": ErrJSONSyntax, "1e": ErrJSONSyntax,
		"[": ErrJSONSyntax, "nan": ErrJSONSyntax, "tru": ErrJSONSyntax, "": ErrJSONSyntax,
		`"` + bs + `x41"`: ErrJSONSyntax, `"` + bs + `u12"`: ErrJSONSyntax, `"` + bs + `ud800` + bs + `uZZZZ"`: ErrJSONSyntax,
		// A plain ValueError, not a JSONDecodeError.
		strings.Repeat("1", 4301): ErrIntDigits, "[" + strings.Repeat("1", 4301) + ", x]": ErrIntDigits,
	} {
		if _, err := JSONLoads(text, 8, SurrogatePass); !errors.Is(err, want) {
			t.Errorf("json.loads(%.40q) error %v, want %v", text, err, want)
		}
	}
}

// SurrogatePass keeps a lone surrogate as its 3-byte form; SurrogateRefuse
// refuses a value holding one, escaped or raw, after json.loads' own errors.
func TestJSONLoadsSurrogates(t *testing.T) {
	lone, raw := `["`+bs+`ud800", "`+bs+`udc00`+bs+`ud800"]`, "[\"\xed\xa0\x80\"]"
	value, err := JSONLoads(lone, 8, SurrogatePass)
	if got := Repr(value); err != nil || got != "['"+bs+"ud800', '"+bs+"udc00"+bs+"ud800']" {
		t.Errorf("pass %s = %s, %v", lone, got, err)
	}
	if list, _ := value.([]any); len(list) != 2 || list[0] != "\xed\xa0\x80" || list[1] != "\xed\xb0\x80\xed\xa0\x80" {
		t.Errorf("pass %s bytes = %+q", lone, value)
	}
	if value, err := JSONLoads(raw, 8, SurrogatePass); err != nil || value.([]any)[0] != "\xed\xa0\x80" {
		t.Errorf("pass raw = %+q, %v", value, err)
	}
	for text, want := range map[string]error{
		lone: ErrLoneSurrogate, raw: ErrLoneSurrogate, `{"` + bs + `udbff": 1}`: ErrLoneSurrogate,
		`"` + bs + `ud800` + bs + `ud800` + bs + `udc00"`: ErrLoneSurrogate,
		// json.loads raises for the rest of the text: its error comes first.
		`["` + bs + `ud800", x]`:                                 ErrJSONSyntax,
		`["` + bs + `ud800", ` + strings.Repeat("1", 4301) + `]`: ErrIntDigits,
	} {
		if _, err := JSONLoads(text, 8, SurrogateRefuse); !errors.Is(err, want) {
			t.Errorf("refuse %.40q error %v, want %v", text, err, want)
		}
	}
	if value, err := JSONLoads(`"`+bs+`ud83d`+bs+`ude00"`, 8, SurrogateRefuse); err != nil || value != "\U0001f600" {
		t.Errorf("refuse pair = %+q, %v", value, err)
	}
	// Only a surrogate in the result counts: a later duplicate key replaces the
	// value that held one; the key itself stays (production's CPython 3.13.11).
	for text, want := range map[string]string{
		`{"question":"` + bs + `ud800","question":"x"}`: "{'question': 'x'}",
		`{"a":{"` + bs + `ud800":1},"a":0}`:             "{'a': 0}",
		`{"a":["` + bs + `udc00"],"a":0}`:               "{'a': 0}",
		"{\"a\":\"\xed\xa0\x80\",\"a\":\"\"}":           "{'a': ''}",
	} {
		if value, err := JSONLoads(text, 8, SurrogateRefuse); err != nil || Repr(value) != want {
			t.Errorf("refuse %s = %s, %v; want %s", text, Repr(value), err, want)
		}
	}
	for _, text := range []string{
		`{"question":"x","question":"` + bs + `ud800"}`,
		`{"` + bs + `ud800":1,"` + bs + `ud800":2}`,
		`[{"a":[0, {"b":"` + bs + `udfff"}]}]`,
	} {
		if _, err := JSONLoads(text, 8, SurrogateRefuse); !errors.Is(err, ErrLoneSurrogate) {
			t.Errorf("refuse %s error %v, want %v", text, err, ErrLoneSurrogate)
		}
	}
}

// maxDepth bounds the depth of every value, the top-level one at 0.
func TestJSONLoadsDepth(t *testing.T) {
	for text, ok := range map[string]bool{"[[0]]": true, "[[[]]]": true, `{"a": {"b": {}}}`: true,
		"[[[0]]]": false, `{"a": {"b": {"c": 1}}}`: false, "[[[[": false} {
		_, err := JSONLoads(text, 2, SurrogatePass)
		if ok != (err == nil) || (!ok && !errors.Is(err, ErrJSONDepth)) {
			t.Errorf("depth of %s: %v", text, err)
		}
	}
}

// json.dumps(json.loads(text), ensure_ascii=False) as production's CPython
// 3.13.11 answers (a lone surrogate in its 3-byte surrogatepass form).
func TestJSONDumpsIsPythonJSONDumps(t *testing.T) {
	for text, want := range map[string]string{
		`{"b": 1, "a": [1.5, 1e16, -0, 10000000000000000, 1e400, NaN, -Infinity, null, true, false, 1234567.5], "c": {}, "b": 2}`: `{"b": 2, "a": [1.5, 1e+16, 0, 10000000000000000, Infinity, NaN, -Infinity, null, true, false, 1234567.5], "c": {}}`,
		`"<&>` + bs + `u2028` + bs + `u2029` + bs + `b` + bs + `f` + bs + `u007f` + bs + `u0001` + bs + `u00e9` + bs + `ud83d` + bs + `ude00` +
			bs + `t` + bs + `"` + bs + bs + `/` + bs + `u001f"`: `"<&>` + "\U00002028\U00002029" + bs + `b` + bs + `f` + "\x7f" + bs + `u0001` +
			"\U000000e9\U0001f600" + bs + `t` + bs + `"` + bs + bs + `/` + bs + `u001f"`,
		`["` + bs + `ud800x", {"` + bs + `udc00": []}]`: `["` + "\xed\xa0\x80" + `x", {"` + "\xed\xb0\x80" + `": []}]`,
	} {
		value, err := JSONLoads(text, 8, SurrogatePass)
		if err != nil {
			t.Fatalf("json.loads(%.40q): %v", text, err)
		}
		if got := JSONDumps(value); got != want {
			t.Errorf("json.dumps(%.40q) = %q, want %q", text, got, want)
		}
	}
}
