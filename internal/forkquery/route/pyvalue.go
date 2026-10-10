package route

import (
	"errors"
	"math"
	"math/big"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"unicode/utf8"

	"ragflow/internal/pyvalue"
)

// The request body as the fork's route sees it: Python's json.loads values
// (pyvalue.JSONLoads with maxJSONDepth and pyvalue.SurrogateRefuse: a lone
// surrogate is a str the route's UTF-8 output and the worker's UTF-8 frame
// cannot carry).

// maxJSONDepth bounds nesting where json.loads would raise RecursionError
// only far deeper than any request needs; the route refuses past it.
const maxJSONDepth = 256

// errColumnUTF8 is a stored text column that is not UTF-8. The fork's MySQL
// driver (PyMySQL) decodes every text column strictly as UTF-8 and raises on
// any other bytes, the 3-byte form of a surrogate included, so the fork
// never json.loads such a column; each site refuses it by its own code.
var errColumnUTF8 = errors.New("route: stored text column is not UTF-8")

// loadsColumn is json.loads of a stored text column (parser_config, a model's
// or an instance's extra): errColumnUTF8 for bytes the fork's driver cannot
// decode, else pyvalue.JSONLoads as for a request body.
func loadsColumn(text string) (any, error) {
	if !utf8.ValidString(text) {
		return nil, errColumnUTF8
	}
	return pyvalue.JSONLoads(text, maxJSONDepth, pyvalue.SurrogateRefuse)
}

// pyTypeName is type(value).__name__.
func pyTypeName(value any) string {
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

// pyIntStr is str(n): ValueError past pyvalue.IntMaxStrDigits digits.
func pyIntStr(n *big.Int) (string, error) {
	text := n.String()
	if len(strings.TrimPrefix(text, "-")) > pyvalue.IntMaxStrDigits {
		return "", newPyExc("builtins.ValueError",
			"Exceeds the limit (4300 digits) for integer string conversion; use sys.set_int_max_str_digits() to increase the limit")
	}
	return text, nil
}

// ---------------------------------------------------------------- int() and float()

// convKind is how Python's int()/float() ended.
type convKind int

const (
	convOK       convKind = iota
	convValue             // ValueError
	convType              // TypeError
	convOverflow          // OverflowError (not caught by the route's except clauses)
	convRefused           // the lab cannot reproduce Python here: a named refusal
)

type conv struct {
	kind convKind
	// msg is the OverflowError text (it surfaces through the app's error handler).
	msg string
}

var (
	floatLiteral = regexp.MustCompile(`^[+-]?(?:(?:[0-9](?:_?[0-9])*)?\.[0-9](?:_?[0-9])*|[0-9](?:_?[0-9])*\.?)(?:[eE][+-]?[0-9](?:_?[0-9])*)?$`)
	floatSpecial = regexp.MustCompile(`(?i)^[+-]?(?:infinity|inf|nan)$`)
)

// nonASCIIDigit reports a decimal digit outside ASCII (pyvalue.Decimal),
// which Python's int()/float() accept and the route refuses by name
// (RefuseDigits).
func nonASCIIDigit(s string) bool {
	for _, r := range s {
		if _, ok := pyvalue.Decimal(r); ok && r > 0x7f {
			return true
		}
	}
	return false
}

// pyInt is int(value) for a JSON value.
func pyInt(value any) (*big.Int, conv) {
	switch v := value.(type) {
	case bool:
		if v {
			return big.NewInt(1), conv{}
		}
		return big.NewInt(0), conv{}
	case *big.Int:
		return new(big.Int).Set(v), conv{}
	case float64:
		if math.IsNaN(v) {
			return nil, conv{kind: convValue}
		}
		if math.IsInf(v, 0) {
			return nil, conv{kind: convOverflow, msg: "cannot convert float infinity to integer"}
		}
		n, _ := new(big.Float).SetFloat64(math.Trunc(v)).Int(nil)
		return n, conv{}
	case string:
		if nonASCIIDigit(v) {
			return nil, conv{kind: convRefused}
		}
		n, ok := pyvalue.ParseInt(v)
		if !ok {
			return nil, conv{kind: convValue}
		}
		return n, conv{}
	}
	return nil, conv{kind: convType}
}

// pyFloat is float(value) for a JSON value.
func pyFloat(value any) (float64, conv) {
	switch v := value.(type) {
	case bool:
		if v {
			return 1, conv{}
		}
		return 0, conv{}
	case *big.Int:
		f, _ := new(big.Float).SetInt(v).Float64()
		if math.IsInf(f, 0) {
			return 0, conv{kind: convOverflow, msg: "int too large to convert to float"}
		}
		return f, conv{}
	case float64:
		return v, conv{}
	case string:
		s := strings.TrimFunc(v, pyvalue.IsNumberSpace)
		if floatSpecial.MatchString(s) {
			word := strings.ToLower(strings.TrimLeft(s, "+-"))
			switch {
			case word == "nan":
				return math.NaN(), conv{}
			case strings.HasPrefix(s, "-"):
				return math.Inf(-1), conv{}
			}
			return math.Inf(1), conv{}
		}
		if !floatLiteral.MatchString(s) {
			if nonASCIIDigit(s) {
				return 0, conv{kind: convRefused}
			}
			return 0, conv{kind: convValue}
		}
		f, err := strconv.ParseFloat(strings.ReplaceAll(s, "_", ""), 64)
		if err != nil && !errors.Is(err, strconv.ErrRange) {
			return 0, conv{kind: convValue}
		}
		return f, conv{}
	}
	return 0, conv{kind: convType}
}

// sortedKeys returns the dict's keys in Python's sort order (code points,
// which is UTF-8 byte order).
func sortedKeys(d *pyvalue.Dict) []string {
	keys := append([]string(nil), d.Keys()...)
	sort.Strings(keys)
	return keys
}
