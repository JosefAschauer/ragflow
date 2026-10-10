package pyvalue

import (
	"math"
	"testing"
)

// bs is a backslash, for expected reprs that hold a \u escape.
const bs = "\x5c"

// repr() of a float as production's CPython 3.13.11 prints it.
func TestFloatReprIsPythonRepr(t *testing.T) {
	tenth := 0.1 // a variable: float64 arithmetic, not exact constant arithmetic
	for f, want := range map[float64]string{
		0: "0.0", math.Copysign(0, -1): "-0.0", 1: "1.0", -1: "-1.0", 100: "100.0", 0.1: "0.1", 0.2: "0.2",
		1e16: "1e+16", 1e15: "1000000000000000.0", 1e21: "1e+21", 1e22: "1e+22",
		1e-5: "1e-05", 1e-4: "0.0001", 2.5e-4: "0.00025", -1.5e-7: "-1.5e-07", 2.5e-7: "2.5e-07",
		123.456: "123.456", 1.5e300: "1.5e+300", 123456789012345678: "1.2345678901234568e+17",
		9007199254740993: "9007199254740992.0", 5e-324: "5e-324", math.MaxFloat64: "1.7976931348623157e+308",
		tenth + 0.2: "0.30000000000000004", math.Inf(1): "inf", math.Inf(-1): "-inf",
	} {
		if got := FloatRepr(f); got != want {
			t.Errorf("repr(%v) = %s, want %s", f, got, want)
		}
	}
	if got := FloatRepr(math.NaN()); got != "nan" {
		t.Errorf("repr(nan) = %s", got)
	}
}

// repr() of a str as production's CPython 3.13.11 prints it (Unicode 15.1).
// A lone surrogate is its 3-byte form; another invalid byte reads as U+FFFD.
func TestStrReprIsPythonRepr(t *testing.T) {
	for s, want := range map[string]string{
		"a": "'a'", "it's": `"it's"`, `it's "x"`: `'it\'s "x"'`, `a'b"`: `'a\'b"'`, "a\nb\\": `'a\nb\\'`,
		"\t\r": `'\t\r'`, "\x01\x7f": `'\x01\x7f'`, "\x1c": `'\x1c'`, "\U00000085": `'\x85'`, "\U000000a0": `'\xa0'`,
		"\U000000e9\U000000a0": "'\U000000e9" + `\xa0'`, "\U00002028": "'" + bs + "u2028'",
		"\U0001f600": "'\U0001f600'", "\U000e0001": `'\U000e0001'`, "\U0000fffd": "'\U0000fffd'",
		// Not assigned in Unicode 15.1 (assigned since 16.0, so Go's
		// unicode.IsPrint calls them printable): repr() escapes them.
		"\U00001c89": "'" + bs + "u1c89'", "\U00011bf1": `'\U00011bf1'`,
		"\xed\xa0\x80": "'" + bs + "ud800'", "\xed\xbf\xbfx": "'" + bs + "udfffx'",
		"\xff": "'\U0000fffd'",
	} {
		if got := StrRepr(s); got != want {
			t.Errorf("repr(%+q) = %s, want %s", s, got, want)
		}
	}
}
