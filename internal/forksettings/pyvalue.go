package forksettings

import (
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"math/big"
	"strconv"
	"strings"
	"unicode"

	"ragflow/internal/entity"
)

// The fork's code tests and compares decoded JSON with Python's semantics.
// These helpers are that semantics for the value types the ports carry.

// pyNumber returns a number's exact value: bool is 0/1, an integer token is
// exact, a float token is the double Python's json module reads.
func pyNumber(v any) (*big.Rat, bool) {
	switch n := v.(type) {
	case bool:
		if n {
			return big.NewRat(1, 1), true
		}
		return new(big.Rat), true
	case json.Number:
		s := string(n)
		if strings.ContainsAny(s, ".eE") {
			f, err := strconv.ParseFloat(s, 64)
			if err != nil || math.IsInf(f, 0) || math.IsNaN(f) {
				return nil, false
			}
			return new(big.Rat).SetFloat64(f), true
		}
		i, ok := new(big.Int).SetString(s, 10)
		if !ok {
			return nil, false
		}
		return new(big.Rat).SetInt(i), true
	case float64:
		if math.IsInf(n, 0) || math.IsNaN(n) {
			return nil, false
		}
		return new(big.Rat).SetFloat64(n), true
	case int:
		return new(big.Rat).SetInt64(int64(n)), true
	case int64:
		return new(big.Rat).SetInt64(n), true
	}
	return nil, false
}

// pyFloat is Python's float() of a number (and bool).
func pyFloat(v any) (float64, bool) {
	switch n := v.(type) {
	case json.Number:
		f, err := strconv.ParseFloat(string(n), 64)
		return f, err == nil
	case float64:
		return n, true
	}
	r, ok := pyNumber(v)
	if !ok {
		return 0, false
	}
	f, _ := r.Float64()
	return f, true
}

// truthy is Python's bool() of a value.
func truthy(v any) bool {
	switch x := v.(type) {
	case nil:
		return false
	case bool:
		return x
	case string:
		return x != ""
	case []any:
		return len(x) > 0
	case map[string]any:
		return len(x) > 0
	}
	if r, ok := pyNumber(v); ok {
		return r.Sign() != 0
	}
	return true
}

// pyEqual is Python's == on decoded JSON.
func pyEqual(a, b any) bool {
	if ra, ok := pyNumber(a); ok {
		rb, ok := pyNumber(b)
		return ok && ra.Cmp(rb) == 0
	}
	switch x := a.(type) {
	case nil:
		return b == nil
	case string:
		y, ok := b.(string)
		return ok && x == y
	case []any:
		y, ok := b.([]any)
		if !ok || len(x) != len(y) {
			return false
		}
		for i := range x {
			if !pyEqual(x[i], y[i]) {
				return false
			}
		}
		return true
	case map[string]any:
		y, ok := b.(map[string]any)
		if !ok || len(x) != len(y) {
			return false
		}
		for k, xv := range x {
			yv, ok := y[k]
			if !ok || !pyEqual(xv, yv) {
				return false
			}
		}
		return true
	}
	return false
}

// deepCopy copies maps and lists; scalars are immutable.
func deepCopy(v any) any {
	switch x := v.(type) {
	case map[string]any:
		return copyObject(x)
	case []any:
		out := make([]any, len(x))
		for i, e := range x {
			out[i] = deepCopy(e)
		}
		return out
	}
	return v
}

func copyObject(m map[string]any) map[string]any {
	if m == nil {
		return nil
	}
	out := make(map[string]any, len(m))
	for k, v := range m {
		out[k] = deepCopy(v)
	}
	return out
}

// object is `value or {}` for a value the fork then reads with .get: a falsy
// value is an empty object, a truthy non-object is ErrNotObject.
func object(v any) (map[string]any, error) {
	if !truthy(v) {
		return map[string]any{}, nil
	}
	m, ok := v.(map[string]any)
	if !ok {
		return nil, ErrNotObject
	}
	return m, nil
}

// get is dict.get(key, default).
func get(m map[string]any, key string, def any) any {
	if v, ok := m[key]; ok {
		return v
	}
	return def
}

// pyStr is Python's str() of a scalar; ok is false for a container and for a
// float64 (a value decoded without UseNumber: its Python repr is unknown).
func pyStr(v any) (string, bool) {
	switch x := v.(type) {
	case nil:
		return "None", true
	case bool:
		if x {
			return "True", true
		}
		return "False", true
	case string:
		return x, true
	case entity.TaskStatus:
		// A Go row's `run` (DocumentRow.Run); the fork's is a str.
		return string(x), true
	case json.Number:
		// Tokens come from Python's json module, which writes repr(): an
		// integer's digits, a float's shortest repr.
		return string(x), true
	case int:
		return strconv.Itoa(x), true
	case int64:
		return strconv.FormatInt(x, 10), true
	}
	return "", false
}

// pyIsSpace is str.isspace() for one character: Unicode White_Space plus the
// four ASCII separators U+001C..U+001F.
func pyIsSpace(r rune) bool {
	return unicode.IsSpace(r) || (r >= 0x1c && r <= 0x1f)
}

// pyStrip is str.strip() without arguments.
func pyStrip(s string) string {
	return strings.TrimFunc(s, pyIsSpace)
}

// errPyValue is int()'s TypeError or ValueError, which the fork's callers
// catch.
var errPyValue = errors.New("forksettings: int() refuses the value")

// pyInt is Python's int() of a value, unbounded like Python's int: bool and
// integers exactly, floats truncated toward zero, strings parsed as base-10
// literals (pyIntLiteral). The error is errPyValue where Python raises
// TypeError or ValueError, ErrOverflow where it raises OverflowError (an
// infinite float: a float token beyond the double range, which Python's json
// module reads as inf).
func pyInt(v any) (*big.Int, error) {
	switch x := v.(type) {
	case bool:
		if x {
			return big.NewInt(1), nil
		}
		return new(big.Int), nil
	case string:
		if i, ok := pyIntLiteral(x); ok {
			return i, nil
		}
		return nil, errPyValue
	case json.Number:
		s := string(x)
		if !strings.ContainsAny(s, ".eE") {
			if i, ok := new(big.Int).SetString(s, 10); ok {
				return i, nil
			}
			return nil, errPyValue
		}
		// Out of range is what Python's json reads too: an infinity, or 0.0
		// for an underflow.
		f, err := strconv.ParseFloat(s, 64)
		if err != nil && !errors.Is(err, strconv.ErrRange) {
			return nil, errPyValue
		}
		return truncFloat(f)
	case float64:
		return truncFloat(x)
	case int:
		return big.NewInt(int64(x)), nil
	case int64:
		return big.NewInt(x), nil
	}
	return nil, errPyValue
}

func truncFloat(f float64) (*big.Int, error) {
	switch {
	case math.IsNaN(f):
		return nil, errPyValue
	case math.IsInf(f, 0):
		return nil, fmt.Errorf("%w: int() of an infinite float", ErrOverflow)
	}
	i, _ := new(big.Float).SetFloat64(f).Int(nil)
	return i, nil
}

// pyIntMaxStrDigits is sys.get_int_max_str_digits() (CPython's default): a
// literal with more digits is a ValueError. Signs, whitespace and underscores
// do not count; leading zeros do.
const pyIntMaxStrDigits = 4300

// intLiteralSpace is the whitespace int() skips around a literal: ASCII
// " \t\n\v\f\r" (not U+001C..U+001F, unlike str.strip) and non-ASCII Unicode
// spaces.
func intLiteralSpace(r rune) bool {
	if r < 0x80 {
		return strings.ContainsRune(" \t\n\v\f\r", r)
	}
	return unicode.IsSpace(r)
}

// pyDecimal is a character's decimal digit value as int() reads it: ASCII
// 0-9 and every other Unicode decimal digit (general category Nd), whose
// code points come in runs of ten from zero to nine.
func pyDecimal(r rune) (int, bool) {
	if r < 0x80 {
		if r >= '0' && r <= '9' {
			return int(r - '0'), true
		}
		return 0, false
	}
	for _, rg := range unicode.Nd.R16 {
		if lo, hi := rune(rg.Lo), rune(rg.Hi); r >= lo && r <= hi {
			return int(r-lo) % 10, true
		}
	}
	for _, rg := range unicode.Nd.R32 {
		if lo, hi := rune(rg.Lo), rune(rg.Hi); r >= lo && r <= hi {
			return int(r-lo) % 10, true
		}
	}
	return 0, false
}

// pyIntLiteral is int() of a string: surrounding whitespace, a sign, decimal
// digits of any script (pyDecimal), single underscores between digits, at
// most pyIntMaxStrDigits digits. ok is false where Python raises ValueError.
func pyIntLiteral(s string) (*big.Int, bool) {
	s = strings.TrimFunc(s, intLiteralSpace)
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
		d, ok := pyDecimal(r)
		if !ok {
			return nil, false
		}
		digits = append(digits, byte('0'+d))
	}
	if len(digits) > pyIntMaxStrDigits {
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

// pyLower is str.lower(): the full lowercase mapping. It differs from
// strings.ToLower in U+0130 (to "i" + U+0307, SpecialCasing's one
// unconditional lowercase entry) and in U+03A3, which is a final sigma
// (U+03C2) in the Final_Sigma context.
func pyLower(s string) string {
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
			b.WriteRune(unicode.ToLower(r))
		}
	}
	return b.String()
}

// finalSigma is CPython's handle_capital_sigma: the sigma at i follows a
// cased character and is not followed by one, case-ignorable characters
// skipped on both sides.
func finalSigma(rs []rune, i int) bool {
	j := i - 1
	for j >= 0 && caseIgnorable(rs[j]) {
		j--
	}
	if j < 0 || !cased(rs[j]) {
		return false
	}
	j = i + 1
	for j < len(rs) && caseIgnorable(rs[j]) {
		j++
	}
	return j == len(rs) || !cased(rs[j])
}

// cased is the Unicode Cased property: Lowercase, Uppercase or Lt.
func cased(r rune) bool {
	return unicode.In(r, unicode.Ll, unicode.Lu, unicode.Lt, unicode.Other_Lowercase, unicode.Other_Uppercase)
}

// caseIgnorable is the Unicode Case_Ignorable property: Mn, Me, Cf, Lm, Sk
// and the Word_Break values MidLetter, MidNumLet and Single_Quote.
func caseIgnorable(r rune) bool {
	switch r {
	case '\'', '.', ':', '\U000000b7', '\U00000387', '\U0000055f', '\U000005f4', '\U00002018', '\U00002019',
		'\U00002024', '\U00002027', '\U0000fe13', '\U0000fe52', '\U0000fe55', '\U0000ff07', '\U0000ff0e', '\U0000ff1a':
		return true
	}
	return unicode.In(r, unicode.Mn, unicode.Me, unicode.Cf, unicode.Lm, unicode.Sk)
}
