package pyvalue

import (
	"math"
	"math/big"
)

// Equal is Python's a == b over JSONLoads values (CPython 3.13): bool, int and
// float compare as numbers, exactly (True == 1 == 1.0, 2**53 + 1 != 2.0**53,
// 0 == -0.0); a NaN is unequal to everything at the top level; str compares
// by code points, list elementwise, dict by key set and per-key value
// regardless of insertion order; values of different kinds are unequal.
//
// Inside a list or dict CPython compares items with PyObject_RichCompareBool,
// which takes identity as equality first. Every NaN json.loads returns is the
// one json.decoder.NaN object, so two NaN items compare equal there
// ([NaN] == [NaN] is True) while NaN == NaN is False.
func Equal(a, b any) bool { return equal(a, b, false) }

func equal(a, b any, item bool) bool {
	if isNumber(a) && isNumber(b) {
		if item && isNaN(a) && isNaN(b) {
			return true
		}
		return numberEqual(a, b)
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
			if !equal(x[i], y[i], true) {
				return false
			}
		}
		return true
	case *Dict:
		y, ok := b.(*Dict)
		if !ok || x.Len() != y.Len() {
			return false
		}
		for _, key := range x.keys {
			other, ok := y.vals[key]
			if !ok || !equal(x.vals[key], other, true) {
				return false
			}
		}
		return true
	}
	return false
}

func isNumber(v any) bool {
	switch v.(type) {
	case bool, *big.Int, float64:
		return true
	}
	return false
}

func isNaN(v any) bool {
	f, ok := v.(float64)
	return ok && math.IsNaN(f)
}

// numberEqual compares two numbers exactly: a float against an int as
// CPython's float_richcompare does (no rounding of the int).
func numberEqual(a, b any) bool {
	fa, aFloat := a.(float64)
	fb, bFloat := b.(float64)
	switch {
	case aFloat && bFloat:
		return fa == fb
	case aFloat:
		return floatIntEqual(fa, intOf(b))
	case bFloat:
		return floatIntEqual(fb, intOf(a))
	}
	return intOf(a).Cmp(intOf(b)) == 0
}

func intOf(v any) *big.Int {
	switch x := v.(type) {
	case bool:
		if x {
			return big.NewInt(1)
		}
		return big.NewInt(0)
	case *big.Int:
		return x
	}
	return nil
}

func floatIntEqual(f float64, n *big.Int) bool {
	if math.IsNaN(f) || math.IsInf(f, 0) || f != math.Trunc(f) {
		return false
	}
	exact, _ := new(big.Float).SetFloat64(f).Int(nil)
	return exact.Cmp(n) == 0
}
