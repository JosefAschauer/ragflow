// Package py is the Python 3.13 semantics the fork's evaluation code relies on,
// over pyvalue.JSONLoads values (nil, bool, string, *big.Int, float64, []any,
// *pyvalue.Dict): iteration, attribute .get, int(), membership, slicing by
// code point, and the exceptions they raise. Each answer is pinned against
// CPython (testdata/cpython_py.jsonl).
package py

import (
	"math"
	"math/big"
	"unicode"
	"unicode/utf8"

	"ragflow/internal/pyvalue"
)

// Exc is a Python exception the fork would raise: its class name and str().
type Exc struct {
	Type string
	Msg  string
}

func (e *Exc) Error() string { return e.Msg }

// Repr is repr(e) for a one-argument exception: Type('msg').
func (e *Exc) Repr() string { return e.Type + "(" + pyvalue.StrRepr(e.Msg) + ")" }

// TypeName is type(value).__name__.
func TypeName(value any) string {
	switch value.(type) {
	case nil:
		return "NoneType"
	case bool:
		return "bool"
	case string:
		return "str"
	case *big.Int:
		return "int"
	case float64:
		return "float"
	case []any:
		return "list"
	case *pyvalue.Dict:
		return "dict"
	}
	return "object"
}

// Iter is iter(value) as a for loop or list() reads it: a list's items, a
// str's characters, a dict's keys; anything else raises TypeError.
func Iter(value any) ([]any, error) {
	switch x := value.(type) {
	case []any:
		return x, nil
	case string:
		var out []any
		for i := 0; i < len(x); {
			n := runeLen(x[i:])
			out = append(out, x[i:i+n])
			i += n
		}
		return out, nil
	case *pyvalue.Dict:
		keys := x.Keys()
		out := make([]any, len(keys))
		for i, k := range keys {
			out[i] = k
		}
		return out, nil
	}
	return nil, &Exc{Type: "TypeError", Msg: "'" + TypeName(value) + "' object is not iterable"}
}

// IterOr is iter(value or []): a falsy value iterates nothing.
func IterOr(value any) ([]any, error) {
	if !pyvalue.Truthy(value) {
		return nil, nil
	}
	return Iter(value)
}

// Get is value.get(key) (None when absent); a value that is not a dict raises
// AttributeError.
func Get(value any, key string) (any, error) {
	d, ok := value.(*pyvalue.Dict)
	if !ok {
		return nil, &Exc{Type: "AttributeError", Msg: "'" + TypeName(value) + "' object has no attribute 'get'"}
	}
	v, _ := d.Get(key)
	return v, nil
}

// GetOrEmpty is (value.get(key) or {}): the dict to read next.
func GetOrEmpty(value any, key string) (any, error) {
	v, err := Get(value, key)
	if err != nil {
		return nil, err
	}
	if !pyvalue.Truthy(v) {
		return pyvalue.NewDict(), nil
	}
	return v, nil
}

// Or is (a or b).
func Or(a, b any) any {
	if pyvalue.Truthy(a) {
		return a
	}
	return b
}

// StrOr is str(value or ""): str() of a truthy value, else "".
func StrOr(value any) string {
	if !pyvalue.Truthy(value) {
		return ""
	}
	return pyvalue.Str(value)
}

// Int is int(value): bool and int as numbers, a float truncated (OverflowError
// for ±inf, ValueError for NaN), a str by pyvalue.ParseInt (ValueError with the
// literal's repr); anything else raises TypeError.
func Int(value any) (*big.Int, error) {
	switch x := value.(type) {
	case bool:
		if x {
			return big.NewInt(1), nil
		}
		return big.NewInt(0), nil
	case *big.Int:
		return x, nil
	case float64:
		switch {
		case math.IsInf(x, 0):
			return nil, &Exc{Type: "OverflowError", Msg: "cannot convert float infinity to integer"}
		case math.IsNaN(x):
			return nil, &Exc{Type: "ValueError", Msg: "cannot convert float NaN to integer"}
		}
		n, _ := new(big.Float).SetFloat64(math.Trunc(x)).Int(nil)
		return n, nil
	case string:
		n, ok := pyvalue.ParseInt(x)
		if !ok {
			return nil, &Exc{Type: "ValueError", Msg: "invalid literal for int() with base 10: " + pyvalue.StrRepr(x)}
		}
		return n, nil
	}
	return nil, &Exc{Type: "TypeError",
		Msg: "int() argument must be a string, a bytes-like object or a real number, not '" + TypeName(value) + "'"}
}

// identical is CPython's identity for two JSONLoads values that compare
// unequal: every NaN json.loads returns is the one json.decoder.NaN object.
func identical(a, b any) bool {
	fa, aFloat := a.(float64)
	fb, bFloat := b.(float64)
	return aFloat && bFloat && math.IsNaN(fa) && math.IsNaN(fb)
}

// Contains is (x in list): identity first, then ==.
func Contains(list []any, x any) bool {
	for _, item := range list {
		if identical(item, x) || pyvalue.Equal(item, x) {
			return true
		}
	}
	return false
}

// Slice is s[:n] by code point (a lone surrogate counts as one).
func Slice(s string, n int) string {
	i := 0
	for count := 0; i < len(s) && count < n; count++ {
		i += runeLen(s[i:])
	}
	return s[:i]
}

// runeLen is the byte length of the first code point of s in pyvalue's str
// representation (UTF-8, a lone surrogate in its 3-byte form).
func runeLen(s string) int {
	if len(s) >= 3 && s[0] == 0xed && s[1] >= 0xa0 && s[1] <= 0xbf && s[2]&0xc0 == 0x80 {
		return 3
	}
	_, n := utf8.DecodeRuneInString(s)
	return n
}

// IsAlnum approximates str.isalnum() of one character with Go's Unicode
// tables (letters and numbers). Exact for ASCII; a non-ASCII character whose
// category Go and CPython 3.13 (Unicode 15.1) classify differently is the
// recorded residual (dataset ids are 32-hex in the lab).
func IsAlnum(r rune) bool { return unicode.IsLetter(r) || unicode.IsNumber(r) }
