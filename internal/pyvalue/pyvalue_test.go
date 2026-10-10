package pyvalue

import (
	"bufio"
	"os"
	"strconv"
	"strings"
	"testing"
)

// cpython is production's behaviour as testdata/cpython_unicode151.txt
// records it, expanded to one answer per code point.
type cpython struct {
	version string
	lower   map[rune]string
	sets    map[string]map[rune]bool
	decimal map[rune]int
	counts  map[string]int
}

func loadCPython(t *testing.T) cpython {
	t.Helper()
	f, err := os.Open("testdata/cpython_unicode151.txt")
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	py := cpython{lower: map[rune]string{}, sets: map[string]map[rune]bool{}, decimal: map[rune]int{}, counts: map[string]int{}}
	hex := func(s string) rune {
		v, err := strconv.ParseUint(s, 16, 32)
		if err != nil {
			t.Fatal(err)
		}
		return rune(v)
	}
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		fields := strings.Fields(sc.Text())
		switch fields[0] {
		case "#":
			py.version = strings.Join(fields[1:], " ")
		case "count":
			n, err := strconv.Atoi(fields[2])
			if err != nil {
				t.Fatal(err)
			}
			py.counts[fields[1]] = n
		case "lower":
			var b strings.Builder
			for _, cp := range strings.Split(fields[2], ",") {
				b.WriteRune(hex(cp))
			}
			py.lower[hex(fields[1])] = b.String()
		case "decimal":
			v, err := strconv.Atoi(fields[3])
			if err != nil {
				t.Fatal(err)
			}
			for r := hex(fields[1]); r <= hex(fields[2]); r++ {
				py.decimal[r] = v
				v++
			}
		default:
			if py.sets[fields[0]] == nil {
				py.sets[fields[0]] = map[rune]bool{}
			}
			for r := hex(fields[1]); r <= hex(fields[2]); r++ {
				py.sets[fields[0]][r] = true
			}
		}
	}
	if err := sc.Err(); err != nil {
		t.Fatal(err)
	}
	// The counts are the probe's own totals, independent of the ranges.
	for name, n := range map[string]int{"lower": len(py.lower), "decimal": len(py.decimal), "space": len(py.sets["space"]),
		"intspace": len(py.sets["intspace"]), "ignorable": len(py.sets["ignorable"]), "cased": len(py.sets["cased"]),
		"printable": len(py.sets["printable"])} {
		if py.counts[name] != n || n == 0 {
			t.Fatalf("dump %s: %d entries, header counts %d", name, n, py.counts[name])
		}
	}
	return py
}

func lastRune(s string) rune {
	rs := []rune(s)
	return rs[len(rs)-1]
}

// Every code point a Go string can hold answers as production's CPython
// (Unicode 15.1.0) does: str.lower() of the character alone and in both
// Final_Sigma contexts, str.isspace(), str.isprintable(), int() of the
// character and the whitespace int() skips around a literal.
func TestEveryCodePointIsProductionPython(t *testing.T) {
	py := loadCPython(t)
	if !strings.HasSuffix(py.version, "unicode 15.1.0") {
		t.Fatalf("dump is %q, want unicode 15.1.0", py.version)
	}
	const sigma, final = "\U000003a3", '\U000003c2'
	failures := 0
	fail := func(format string, args ...any) {
		if failures++; failures <= 20 {
			t.Errorf(format, args...)
		}
	}
	for r := rune(0); r <= 0x10ffff; r++ {
		if r >= 0xd800 && r <= 0xdfff {
			// A Go string cannot hold a surrogate; CPython gives them no
			// property and no mapping.
			if _, ok := py.lower[r]; ok || py.sets["space"][r] || py.sets["intspace"][r] || py.sets["ignorable"][r] || py.sets["cased"][r] || py.sets["printable"][r] {
				fail("surrogate U+%04X has a property in the dump", r)
			}
			if IsPrintable(r) {
				fail("IsPrintable(surrogate U+%04X) = true", r)
			}
			if _, ok := py.decimal[r]; ok {
				fail("surrogate U+%04X is a digit in the dump", r)
			}
			continue
		}
		c := string(r)
		want, ok := py.lower[r]
		if !ok {
			want = c
		}
		if got := Lower(c); got != want {
			fail("Lower(U+%04X) = %+q, want %+q", r, got, want)
		}
		ignorable, cased := py.sets["ignorable"][r], py.sets["cased"][r]
		if got := lastRune(Lower("A"+c+sigma)) == final; got != (ignorable || cased) {
			fail("Lower(A U+%04X SIGMA) final = %v, want %v", r, got, ignorable || cased)
		}
		if got := lastRune(Lower(c+sigma)) == final; got != cased {
			fail("Lower(U+%04X SIGMA) final = %v, want %v", r, got, cased)
		}
		if got := []rune(Lower("A" + sigma + c))[1] == final; got != (ignorable || !cased) {
			fail("Lower(A SIGMA U+%04X) final = %v, want %v", r, got, ignorable || !cased)
		}
		if got := IsSpace(r); got != py.sets["space"][r] {
			fail("IsSpace(U+%04X) = %v", r, got)
		}
		if got := IsNumberSpace(r); got != py.sets["intspace"][r] {
			fail("IsNumberSpace(U+%04X) = %v", r, got)
		}
		if got := IsPrintable(r); got != py.sets["printable"][r] {
			fail("IsPrintable(U+%04X) = %v", r, got)
		}
		wantDigit, isDigit := py.decimal[r]
		if d, ok := Decimal(r); ok != isDigit || d != wantDigit {
			fail("Decimal(U+%04X) = %d, %v; want %d, %v", r, d, ok, wantDigit, isDigit)
		}
		if n, ok := ParseInt(c); ok != isDigit || (ok && n.Int64() != int64(wantDigit)) {
			fail("ParseInt(U+%04X) = %v, %v", r, n, ok)
		}
		if n, ok := ParseInt(c + "5" + c); (ok && n.Int64() == 5) != py.sets["intspace"][r] {
			fail("ParseInt(U+%04X 5 U+%04X) = %v, %v", r, r, n, ok)
		}
	}
	if failures > 20 {
		t.Errorf("%d failures in all", failures)
	}
}

// The review's probes of the Unicode gap: U+0295 is cased in 15.1 (Lo in
// later versions), U+1C89 is unassigned in 15.1 (an uppercase letter later,
// so not printable), U+11BF1 is a digit only from 16.0 on (int() raises
// ValueError).
func TestUnicodeVersionGapProbes(t *testing.T) {
	if got, want := Lower("\U00000295\U000003a3"), "\U00000295\U000003c2"; got != want {
		t.Errorf("Lower(U+0295 SIGMA) = %+q, want %+q", got, want)
	}
	if got := Lower("\U00001c89"); got != "\U00001c89" {
		t.Errorf("Lower(U+1C89) = %+q, want it unchanged", got)
	}
	if IsPrintable('\U00001c89') {
		t.Error("IsPrintable(U+1C89) = true, want false")
	}
	if n, ok := ParseInt("\U00011bf1"); ok {
		t.Errorf("ParseInt(U+11BF1) = %v, want ValueError", n)
	}
}

func TestParseIntDigitLimit(t *testing.T) {
	// sys.get_int_max_str_digits() is 4300: digits count, leading zeros
	// included; a sign, whitespace and underscores do not.
	cases := []struct {
		s  string
		ok bool
	}{
		{strings.Repeat("1", 4300), true},
		{strings.Repeat("1_", 4299) + "1", true},
		{" " + strings.Repeat("1", 4300), true},
		{"-" + strings.Repeat("1", 4300), true},
		{strings.Repeat("1", 4301), false},
		{strings.Repeat("0", 4300) + "1", false},
		{strings.Repeat("1_", 4300) + "1", false},
	}
	for _, c := range cases {
		if _, ok := ParseInt(c.s); ok != c.ok {
			t.Errorf("ParseInt(%d chars) ok = %v, want %v", len(c.s), ok, c.ok)
		}
	}
}

func TestParseIntIsPythonInt(t *testing.T) {
	// want "" is int()'s ValueError.
	cases := map[string]string{
		"4096": "4096", " 12\t\n": "12", "\v12\f": "12", "\U000000a012\U00003000": "12", "\U000000857": "7",
		"\x1c12\x1f": "", "1_000": "1000", "1\U000020002": "", "+5": "5", "-0": "0", "007": "7",
		"_1": "", "1_": "", "1__0": "", "+_1": "", "+-1": "", "- 1": "", "1.5": "", "": "", "x": "", "0x10": "",
		"\U0000ff11\U0000ff12": "12", "\U00000661\U00000662\U00000663": "123", "\U0000ff112": "12",
		"1_\U0000ff12": "12", "-\U0000ff11\U0000ff12": "-12", "\U000000b2": "", "\U00002460": "",
		"9223372036854775808": "9223372036854775808",
	}
	for in, want := range cases {
		n, ok := ParseInt(in)
		switch {
		case want == "" && ok:
			t.Errorf("ParseInt(%+q) = %v, want ValueError", in, n)
		case want != "" && (!ok || n.String() != want):
			t.Errorf("ParseInt(%+q) = %v, %v; want %s", in, n, ok, want)
		}
	}
}

func TestLowerIsStrLower(t *testing.T) {
	// str.lower: the full mapping (U+0130) and Final_Sigma, case-ignorable
	// characters skipped on both sides.
	cases := [][2]string{
		{"\U00000130", "i\U00000307"},
		{"KELV\U00000130N", "kelvi\U00000307n"},
		{"new.G\U00000130F", "new.gi\U00000307f"},
		{"\U000003a3", "\U000003c3"},
		{"A\U000003a3", "a\U000003c2"},
		{"A\U000003a3B", "a\U000003c3b"},
		{"A'\U000003a3", "a'\U000003c2"},
		{"A\U000003a3'B", "a\U000003c3'b"},
		{"a\U00000345\U000003a3", "a\U00000345\U000003c2"},
		{"1\U000003a3", "1\U000003c3"},
		{"\U000003a3\U00000391\U000003a3.", "\U000003c3\U000003b1\U000003c2."},
		{"\U0000038c\U000003a3\U0000039f\U000003a3", "\U000003cc\U000003c3\U000003bf\U000003c2"},
		{"INT8", "int8"},
	}
	for _, c := range cases {
		in, want := c[0], c[1]
		if got := Lower(in); got != want {
			t.Errorf("Lower(%q) = %q, want %q", in, got, want)
		}
	}
}

func TestStripIsStrStrip(t *testing.T) {
	cases := map[string]string{"\x1c a \x1f": "a", "\U00000085a ": "a", " \t a b \n": "a b", "": ""}
	for in, want := range cases {
		if got := Strip(in); got != want {
			t.Errorf("Strip(%q) = %q, want %q", in, got, want)
		}
	}
}
