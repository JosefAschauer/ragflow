package route

import (
	"errors"
	"fmt"
	"math"
	"math/big"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"unicode"
	"unicode/utf16"
	"unicode/utf8"
)

// The request body as the fork's route sees it: Python's json.loads values.
// A JSON value is nil (None), bool, string, *big.Int (int), float64 (float,
// including the NaN/Infinity literals Python accepts and the infinity an
// out-of-range literal parses to), []any (list) or *object (dict).

// object is a Python dict: insertion order, a duplicate key keeps its first
// position and takes the last value (json.loads builds a dict).
type object struct {
	keys []string
	vals map[string]any
}

func newObject() *object { return &object{vals: map[string]any{}} }

func (o *object) set(key string, value any) {
	if _, ok := o.vals[key]; !ok {
		o.keys = append(o.keys, key)
	}
	o.vals[key] = value
}

func (o *object) get(key string) (any, bool) {
	value, ok := o.vals[key]
	return value, ok
}

func (o *object) has(key string) bool {
	_, ok := o.vals[key]
	return ok
}

// pop is dict.pop(key, None).
func (o *object) pop(key string) {
	if _, ok := o.vals[key]; !ok {
		return
	}
	delete(o.vals, key)
	for i, k := range o.keys {
		if k == key {
			o.keys = append(o.keys[:i:i], o.keys[i+1:]...)
			return
		}
	}
}

// errBadJSON is a body json.loads rejects (Quart answers BadRequest).
var errBadJSON = errors.New("invalid JSON")

// errLoneSurrogate is a string escape json.loads accepts but a Go string
// (and the worker's UTF-8 frame) cannot carry.
var errLoneSurrogate = errors.New("lone surrogate in a JSON string")

// errJSONDepth bounds nesting; json.loads would raise RecursionError
// (not a ValueError) far deeper than any request needs.
var errJSONDepth = errors.New("JSON nesting too deep")

// errIntDigits is an integer literal past CPython's 4300-digit limit:
// json.loads raises a plain ValueError (not JSONDecodeError).
var errIntDigits = errors.New("integer literal past 4300 digits")

const maxJSONDepth = 256

// parsePyJSON is Python's json.loads on an already decoded text: NaN,
// Infinity and -Infinity are literals, integers up to 4300 digits
// (errIntDigits past them), a float literal out of range is infinity, a
// duplicate key takes the last value.
func parsePyJSON(text string) (any, error) {
	p := &jsonParser{s: text}
	p.ws()
	value, err := p.value(0)
	if err != nil {
		return nil, err
	}
	p.ws()
	if p.i != len(p.s) {
		return nil, errBadJSON
	}
	return value, nil
}

type jsonParser struct {
	s string
	i int
}

func (p *jsonParser) ws() {
	for p.i < len(p.s) {
		switch p.s[p.i] {
		case ' ', '\t', '\n', '\r':
			p.i++
		default:
			return
		}
	}
}

func (p *jsonParser) literal(word string) bool {
	if strings.HasPrefix(p.s[p.i:], word) {
		p.i += len(word)
		return true
	}
	return false
}

func (p *jsonParser) value(depth int) (any, error) {
	if depth > maxJSONDepth {
		return nil, errJSONDepth
	}
	if p.i >= len(p.s) {
		return nil, errBadJSON
	}
	switch c := p.s[p.i]; {
	case c == '{':
		return p.object(depth)
	case c == '[':
		return p.list(depth)
	case c == '"':
		return p.str()
	case p.literal("null"):
		return nil, nil
	case p.literal("true"):
		return true, nil
	case p.literal("false"):
		return false, nil
	case p.literal("NaN"):
		return math.NaN(), nil
	case p.literal("Infinity"):
		return math.Inf(1), nil
	case p.literal("-Infinity"):
		return math.Inf(-1), nil
	case c == '-' || (c >= '0' && c <= '9'):
		return p.number()
	}
	return nil, errBadJSON
}

func (p *jsonParser) object(depth int) (any, error) {
	p.i++ // {
	obj := newObject()
	p.ws()
	if p.i < len(p.s) && p.s[p.i] == '}' {
		p.i++
		return obj, nil
	}
	for {
		p.ws()
		if p.i >= len(p.s) || p.s[p.i] != '"' {
			return nil, errBadJSON
		}
		key, err := p.str()
		if err != nil {
			return nil, err
		}
		p.ws()
		if p.i >= len(p.s) || p.s[p.i] != ':' {
			return nil, errBadJSON
		}
		p.i++
		p.ws()
		value, err := p.value(depth + 1)
		if err != nil {
			return nil, err
		}
		obj.set(key.(string), value)
		p.ws()
		if p.i >= len(p.s) {
			return nil, errBadJSON
		}
		switch p.s[p.i] {
		case ',':
			p.i++
		case '}':
			p.i++
			return obj, nil
		default:
			return nil, errBadJSON
		}
	}
}

func (p *jsonParser) list(depth int) (any, error) {
	p.i++ // [
	out := []any{}
	p.ws()
	if p.i < len(p.s) && p.s[p.i] == ']' {
		p.i++
		return out, nil
	}
	for {
		p.ws()
		value, err := p.value(depth + 1)
		if err != nil {
			return nil, err
		}
		out = append(out, value)
		p.ws()
		if p.i >= len(p.s) {
			return nil, errBadJSON
		}
		switch p.s[p.i] {
		case ',':
			p.i++
		case ']':
			p.i++
			return out, nil
		default:
			return nil, errBadJSON
		}
	}
}

func hexValue(s string) (rune, bool) {
	if len(s) != 4 {
		return 0, false
	}
	v, err := strconv.ParseUint(s, 16, 32)
	if err != nil {
		return 0, false
	}
	return rune(v), true
}

func (p *jsonParser) str() (any, error) {
	p.i++ // opening quote
	var b strings.Builder
	for {
		if p.i >= len(p.s) {
			return nil, errBadJSON
		}
		c := p.s[p.i]
		switch {
		case c == '"':
			p.i++
			return b.String(), nil
		case c < 0x20:
			return nil, errBadJSON // json.loads is strict about control characters
		case c != '\\':
			r, size := utf8.DecodeRuneInString(p.s[p.i:])
			b.WriteRune(r)
			p.i += size
			continue
		}
		p.i++ // backslash
		if p.i >= len(p.s) {
			return nil, errBadJSON
		}
		esc := p.s[p.i]
		p.i++
		switch esc {
		case '"', '\\', '/':
			b.WriteByte(esc)
		case 'b':
			b.WriteByte('\b')
		case 'f':
			b.WriteByte('\f')
		case 'n':
			b.WriteByte('\n')
		case 'r':
			b.WriteByte('\r')
		case 't':
			b.WriteByte('\t')
		case 'u':
			if p.i+4 > len(p.s) {
				return nil, errBadJSON
			}
			r, ok := hexValue(p.s[p.i : p.i+4])
			if !ok {
				return nil, errBadJSON
			}
			p.i += 4
			if utf16.IsSurrogate(r) {
				if r >= 0xdc00 || !strings.HasPrefix(p.s[p.i:], `\u`) || p.i+6 > len(p.s) {
					return nil, errLoneSurrogate
				}
				low, ok := hexValue(p.s[p.i+2 : p.i+6])
				if !ok {
					return nil, errBadJSON
				}
				if low < 0xdc00 || low > 0xdfff {
					return nil, errLoneSurrogate
				}
				p.i += 6
				r = utf16.DecodeRune(r, low)
			}
			b.WriteRune(r)
		default:
			return nil, errBadJSON
		}
	}
}

// numberLiteral is json's NUMBER_RE (scanner.py): -?(0|[1-9]\d*)(\.\d+)?([eE][-+]?\d+)?
var numberLiteral = regexp.MustCompile(`^-?(?:0|[1-9][0-9]*)(\.[0-9]+)?([eE][-+]?[0-9]+)?`)

func (p *jsonParser) number() (any, error) {
	m := numberLiteral.FindStringSubmatchIndex(p.s[p.i:])
	if m == nil {
		return nil, errBadJSON
	}
	text := p.s[p.i : p.i+m[1]]
	p.i += m[1]
	if m[2] < 0 && m[4] < 0 {
		if len(strings.TrimPrefix(text, "-")) > maxStrDigits {
			return nil, errIntDigits
		}
		n, ok := new(big.Int).SetString(text, 10)
		if !ok {
			return nil, errBadJSON
		}
		return n, nil
	}
	f, err := strconv.ParseFloat(text, 64)
	if err != nil && !errors.Is(err, strconv.ErrRange) {
		return nil, errBadJSON
	}
	return f, nil // Python's float(): out of range is +-inf, underflow is 0.0
}

// ---------------------------------------------------------------- truthiness, str(), repr()

// truthy is Python's bool(value).
func truthy(value any) bool {
	switch v := value.(type) {
	case nil:
		return false
	case bool:
		return v
	case string:
		return v != ""
	case *big.Int:
		return v.Sign() != 0
	case float64:
		return v != 0 // NaN is truthy
	case []any:
		return len(v) > 0
	case *object:
		return len(v.keys) > 0
	}
	return true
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
	case *object:
		return "dict"
	}
	return "object"
}

// pyStr is str(value).
func pyStr(value any) string {
	if s, ok := value.(string); ok {
		return s
	}
	return pyRepr(value)
}

// pyRepr is repr(value).
func pyRepr(value any) string {
	switch v := value.(type) {
	case nil:
		return "None"
	case bool:
		if v {
			return "True"
		}
		return "False"
	case string:
		return pyStringRepr(v)
	case *big.Int:
		return v.String()
	case float64:
		return pyFloatRepr(v)
	case []any:
		parts := make([]string, len(v))
		for i, item := range v {
			parts[i] = pyRepr(item)
		}
		return "[" + strings.Join(parts, ", ") + "]"
	case *object:
		parts := make([]string, len(v.keys))
		for i, key := range v.keys {
			parts[i] = pyStringRepr(key) + ": " + pyRepr(v.vals[key])
		}
		return "{" + strings.Join(parts, ", ") + "}"
	}
	return fmt.Sprint(value)
}

// pyStringRepr is str.__repr__ (unicode_repr): single quotes unless the text
// holds a single quote and no double quote; printable characters as they are.
func pyStringRepr(s string) string {
	quote := '\''
	if strings.ContainsRune(s, '\'') && !strings.ContainsRune(s, '"') {
		quote = '"'
	}
	var b strings.Builder
	b.WriteRune(quote)
	for _, r := range s {
		switch {
		case r == quote || r == '\\':
			b.WriteByte('\\')
			b.WriteRune(r)
		case r == '\t':
			b.WriteString(`\t`)
		case r == '\n':
			b.WriteString(`\n`)
		case r == '\r':
			b.WriteString(`\r`)
		case r < ' ' || r == 0x7f:
			fmt.Fprintf(&b, `\x%02x`, r)
		case r < 0x7f:
			b.WriteRune(r)
		case unicode.IsPrint(r):
			b.WriteRune(r)
		case r <= 0xff:
			fmt.Fprintf(&b, `\x%02x`, r)
		case r <= 0xffff:
			fmt.Fprintf(&b, `\u%04x`, r)
		default:
			fmt.Fprintf(&b, `\U%08x`, r)
		}
	}
	b.WriteRune(quote)
	return b.String()
}

// pyFloatRepr is float.__repr__: the shortest round-trip digits, positional
// for decimal exponents -4..15, else d.ddde+XX.
func pyFloatRepr(f float64) string {
	switch {
	case math.IsNaN(f):
		return "nan"
	case math.IsInf(f, 1):
		return "inf"
	case math.IsInf(f, -1):
		return "-inf"
	}
	sign := ""
	if math.Signbit(f) {
		sign = "-"
		f = -f
	}
	e := strconv.FormatFloat(f, 'e', -1, 64) // d.ddde±XX
	mant, expText, _ := strings.Cut(e, "e")
	exp, _ := strconv.Atoi(expText)
	digits := strings.Replace(mant, ".", "", 1)
	if exp < -4 || exp >= 16 {
		out := digits[:1]
		if len(digits) > 1 {
			out += "." + digits[1:]
		}
		expSign := "+"
		if exp < 0 {
			expSign = "-"
			exp = -exp
		}
		return fmt.Sprintf("%s%se%s%02d", sign, out, expSign, exp)
	}
	point := exp + 1 // digits before the decimal point
	switch {
	case point <= 0:
		return sign + "0." + strings.Repeat("0", -point) + digits
	case point >= len(digits):
		return sign + digits + strings.Repeat("0", point-len(digits)) + ".0"
	}
	return sign + digits[:point] + "." + digits[point:]
}

// pySpace is str.isspace() for one character.
func pySpace(r rune) bool {
	switch {
	case r >= '\t' && r <= '\r', r >= 0x1c && r <= 0x20, r == 0x85, r == 0xa0, r == 0x1680,
		r >= 0x2000 && r <= 0x200a, r == 0x2028, r == 0x2029, r == 0x202f, r == 0x205f, r == 0x3000:
		return true
	}
	return false
}

// pyStrip is str.strip() without arguments.
func pyStrip(s string) string { return strings.TrimFunc(s, pySpace) }

// numberSpace is the whitespace int() and float() strip from a string:
// str.isspace() except U+001C..U+001F, which their parsers do not skip.
func numberSpace(r rune) bool { return pySpace(r) && (r < 0x1c || r > 0x1f) }

// maxStrDigits is CPython's default sys.get_int_max_str_digits().
const maxStrDigits = 4300

// pyIntStr is str(n): ValueError past maxStrDigits digits.
func pyIntStr(n *big.Int) (string, error) {
	text := n.String()
	if len(strings.TrimPrefix(text, "-")) > maxStrDigits {
		return "", newPyExc("builtins.ValueError",
			"Exceeds the limit (4300 digits) for integer string conversion; use sys.set_int_max_str_digits() to increase the limit")
	}
	return text, nil
}

// pyLower is str.lower(): full case mapping; U+0130 is the one character
// whose unconditional lowercase is two characters.
func pyLower(s string) string {
	var b strings.Builder
	for _, r := range s {
		if r == 0x130 {
			b.WriteString("i\u0307")
			continue
		}
		b.WriteRune(unicode.ToLower(r))
	}
	return b.String()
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
	intLiteral   = regexp.MustCompile(`^[+-]?[0-9](?:_?[0-9])*$`)
	floatLiteral = regexp.MustCompile(`^[+-]?(?:(?:[0-9](?:_?[0-9])*)?\.[0-9](?:_?[0-9])*|[0-9](?:_?[0-9])*\.?)(?:[eE][+-]?[0-9](?:_?[0-9])*)?$`)
	floatSpecial = regexp.MustCompile(`(?i)^[+-]?(?:infinity|inf|nan)$`)
)

// nonASCIIDigit reports a Unicode decimal digit outside ASCII, which
// Python's int()/float() accept and the lab does not reproduce.
func nonASCIIDigit(s string) bool {
	for _, r := range s {
		if r > 0x7f && unicode.IsDigit(r) {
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
		s := strings.TrimFunc(v, numberSpace)
		if !intLiteral.MatchString(s) {
			if nonASCIIDigit(s) {
				return nil, conv{kind: convRefused}
			}
			return nil, conv{kind: convValue}
		}
		digits := strings.ReplaceAll(strings.TrimLeft(s, "+-"), "_", "")
		if len(digits) > maxStrDigits {
			return nil, conv{kind: convValue}
		}
		n, ok := new(big.Int).SetString(strings.ReplaceAll(strings.TrimPrefix(s, "+"), "_", ""), 10)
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
		s := strings.TrimFunc(v, numberSpace)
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

// sortedKeys returns the object's keys in Python's sort order (code points,
// which is UTF-8 byte order).
func sortedKeys(o *object) []string {
	keys := append([]string(nil), o.keys...)
	sort.Strings(keys)
	return keys
}
