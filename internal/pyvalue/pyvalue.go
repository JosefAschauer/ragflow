// Package pyvalue is the Python semantics of production's CPython 3.13 that
// ports of fork code compare, parse and print with: str.lower(),
// str.isspace(), str.strip(), str.isprintable() and int() of a str; repr() of
// a str and of a float; json.loads (JSONLoads) and bool(), str() and repr()
// of the values it returns.
//
// A Go string stands for a Python str as UTF-8 with each lone surrogate in
// its 3-byte form, the bytes str.encode("utf-8", "surrogatepass") writes.
//
// The character properties come from production's interpreter, not from Go's
// unicode package: CPython 3.13 is Unicode 15.1.0 and Go's tables are newer,
// so code points assigned or recategorised since 15.1 would answer
// differently. unicode151.go is generated from a dump of production's
// behaviour (gen.go, testdata/cpython_unicode151.txt); the Unicode version is
// pinned to 15.1.0 until production's Python changes.
//
//go:generate go run gen.go
package pyvalue

import (
	"errors"
	"math"
	"math/big"
	"sort"
	"strconv"
	"strings"
)

type runeRange struct{ lo, hi rune }

type caseRange struct {
	lo, hi, stride rune
	delta          rune
}

type digitRange struct {
	lo, hi rune
	value  int
}

func inRanges(rs []runeRange, r rune) bool {
	i := sort.Search(len(rs), func(i int) bool { return rs[i].hi >= r })
	return i < len(rs) && rs[i].lo <= r
}

// IsSpace is str.isspace() for one character.
func IsSpace(r rune) bool { return inRanges(spaceRanges, r) }

// IsNumberSpace reports the whitespace int() and float() skip around a
// literal: str.isspace() except U+001C..U+001F.
func IsNumberSpace(r rune) bool { return inRanges(numberSpaceRanges, r) }

// IsPrintable is str.isprintable() for one character, the test repr() of a
// str uses to keep a non-ASCII character or escape it. Surrogates are not
// printable.
func IsPrintable(r rune) bool { return inRanges(printableRanges, r) }

// Strip is str.strip() without arguments.
func Strip(s string) string { return strings.TrimFunc(s, IsSpace) }

// Decimal is int() of one character: its decimal digit value, ok false where
// int() refuses it.
func Decimal(r rune) (int, bool) {
	i := sort.Search(len(decimalRanges), func(i int) bool { return decimalRanges[i].hi >= r })
	if i == len(decimalRanges) || decimalRanges[i].lo > r {
		return 0, false
	}
	return decimalRanges[i].value + int(r-decimalRanges[i].lo), true
}

// IntMaxStrDigits is sys.get_int_max_str_digits() (CPython's default): int()
// of a longer literal, str() of a longer int and json.loads of a longer
// integer token raise ValueError.
const IntMaxStrDigits = 4300

// ParseInt is int() of a str: surrounding whitespace (IsNumberSpace), a sign,
// decimal digits of any script (Decimal), single underscores between digits,
// at most IntMaxStrDigits digits. Signs, whitespace and underscores do not
// count as digits; leading zeros do. ok is false where Python raises
// ValueError.
func ParseInt(s string) (*big.Int, bool) {
	s = strings.TrimFunc(s, IsNumberSpace)
	negative := false
	if strings.HasPrefix(s, "+") || strings.HasPrefix(s, "-") {
		negative, s = s[0] == '-', s[1:]
	}
	if s == "" || s[0] == '_' || s[len(s)-1] == '_' || strings.Contains(s, "__") {
		return nil, false
	}
	digits := make([]byte, 0, len(s))
	for _, r := range s {
		if r == '_' {
			continue
		}
		d, ok := Decimal(r)
		if !ok {
			return nil, false
		}
		digits = append(digits, byte('0'+d))
	}
	if len(digits) > IntMaxStrDigits {
		return nil, false
	}
	i, ok := new(big.Int).SetString(string(digits), 10)
	if !ok {
		return nil, false
	}
	if negative {
		i.Neg(i)
	}
	return i, true
}

// ParseFloat is float() of a str: surrounding whitespace (IsNumberSpace),
// decimal digits of any script (Decimal), single underscores between digits,
// a decimal literal with an optional exponent, or inf/infinity/nan in any
// case, each with an optional sign. Out of range is ±inf or a signed zero, as
// float() rounds it. ok is false where Python raises ValueError.
func ParseFloat(s string) (float64, bool) {
	s = strings.TrimFunc(s, IsNumberSpace)
	ascii := make([]byte, 0, len(s))
	for _, r := range s {
		if r < 0x80 {
			ascii = append(ascii, byte(r))
			continue
		}
		d, ok := Decimal(r)
		if !ok {
			return 0, false
		}
		ascii = append(ascii, byte('0'+d))
	}
	isDigit := func(i int) bool { return i >= 0 && i < len(ascii) && '0' <= ascii[i] && ascii[i] <= '9' }
	literal := make([]byte, 0, len(ascii))
	for i, c := range ascii {
		if c == '_' {
			if !isDigit(i-1) || !isDigit(i+1) {
				return 0, false
			}
			continue
		}
		literal = append(literal, c)
	}
	negative := false
	body := literal
	if len(body) > 0 && (body[0] == '+' || body[0] == '-') {
		negative, body = body[0] == '-', body[1:]
	}
	switch strings.ToLower(string(body)) {
	case "inf", "infinity":
		if negative {
			return math.Inf(-1), true
		}
		return math.Inf(1), true
	case "nan":
		return math.NaN(), true
	}
	i, digits := 0, 0
	for i < len(body) && '0' <= body[i] && body[i] <= '9' {
		i, digits = i+1, digits+1
	}
	if i < len(body) && body[i] == '.' {
		i++
		for i < len(body) && '0' <= body[i] && body[i] <= '9' {
			i, digits = i+1, digits+1
		}
	}
	if digits == 0 {
		return 0, false
	}
	if i < len(body) && (body[i] == 'e' || body[i] == 'E') {
		i++
		if i < len(body) && (body[i] == '+' || body[i] == '-') {
			i++
		}
		start := i
		for i < len(body) && '0' <= body[i] && body[i] <= '9' {
			i++
		}
		if i == start {
			return 0, false
		}
	}
	if i != len(body) {
		return 0, false
	}
	f, err := strconv.ParseFloat(string(literal), 64)
	if err != nil && !errors.Is(err, strconv.ErrRange) {
		return 0, false
	}
	return f, true
}

// Lower is str.lower(): the full lowercase mapping, where U+0130 becomes
// "i" + U+0307 (SpecialCasing's one unconditional multi-character lowercase)
// and U+03A3 is a final sigma (U+03C2) in the Final_Sigma context.
func Lower(s string) string {
	rs := []rune(s)
	var b strings.Builder
	b.Grow(len(s))
	for i, r := range rs {
		switch r {
		case '\U00000130':
			b.WriteString("i\U00000307")
		case '\U000003a3':
			if finalSigma(rs, i) {
				b.WriteRune('\U000003c2')
			} else {
				b.WriteRune('\U000003c3')
			}
		default:
			b.WriteRune(lowerRune(r))
		}
	}
	return b.String()
}

func lowerRune(r rune) rune {
	i := sort.Search(len(lowerRanges), func(i int) bool { return lowerRanges[i].hi >= r })
	if i == len(lowerRanges) {
		return r
	}
	if c := lowerRanges[i]; c.lo <= r && (r-c.lo)%c.stride == 0 {
		return r + c.delta
	}
	return r
}

// finalSigma is CPython's handle_capital_sigma: the sigma at i follows a
// cased character and is not followed by one, case-ignorable characters
// skipped on both sides.
func finalSigma(rs []rune, i int) bool {
	j := i - 1
	for j >= 0 && inRanges(caseIgnorableRanges, rs[j]) {
		j--
	}
	if j < 0 || !inRanges(casedRanges, rs[j]) {
		return false
	}
	j = i + 1
	for j < len(rs) && inRanges(caseIgnorableRanges, rs[j]) {
		j++
	}
	return j == len(rs) || !inRanges(casedRanges, rs[j])
}
