package pyvalue

import (
	"errors"
	"fmt"
	"math"
	"math/big"
	"strconv"
	"strings"
	"unicode/utf8"
)

// A JSONLoads value is nil (None), bool, string, *big.Int (int), float64
// (float, including NaN, Infinity and the infinity an out-of-range literal
// becomes), []any (list) or *Dict (dict).

// Dict is a dict json.loads builds: keys in insertion order, a duplicate key
// keeps its first position and takes the last value.
type Dict struct {
	keys []string
	vals map[string]any
}

// NewDict is an empty dict.
func NewDict() *Dict { return &Dict{vals: map[string]any{}} }

// Set is d[key] = value.
func (d *Dict) Set(key string, value any) {
	if _, ok := d.vals[key]; !ok {
		d.keys = append(d.keys, key)
	}
	d.vals[key] = value
}

// Get is d[key], ok false where the key is absent.
func (d *Dict) Get(key string) (any, bool) {
	value, ok := d.vals[key]
	return value, ok
}

// Has is key in d.
func (d *Dict) Has(key string) bool {
	_, ok := d.vals[key]
	return ok
}

// Pop is d.pop(key, None).
func (d *Dict) Pop(key string) {
	if _, ok := d.vals[key]; !ok {
		return
	}
	delete(d.vals, key)
	for i, k := range d.keys {
		if k == key {
			d.keys = append(d.keys[:i:i], d.keys[i+1:]...)
			return
		}
	}
}

// Keys is list(d), in insertion order. The caller must not modify it.
func (d *Dict) Keys() []string { return d.keys }

// Len is len(d).
func (d *Dict) Len() int { return len(d.keys) }

// Native is a JSONLoads value as Go's encoding/json decodes it, except that an
// int stays an integer: *Dict becomes map[string]any, []any is converted item
// by item, an int becomes int64 (a *big.Int past its range stays one); nil,
// bool, string and float64 are kept.
func Native(v any) any {
	switch x := v.(type) {
	case *Dict:
		out := make(map[string]any, len(x.keys))
		for _, key := range x.keys {
			out[key] = Native(x.vals[key])
		}
		return out
	case []any:
		out := make([]any, len(x))
		for i, item := range x {
			out[i] = Native(item)
		}
		return out
	case *big.Int:
		if x.IsInt64() {
			return x.Int64()
		}
		return new(big.Int).Set(x)
	}
	return v
}

// Surrogates is what JSONLoads does with a lone surrogate: a \uXXXX escape
// of one half of a surrogate pair without the other half, which json.loads
// decodes into the str as it is.
type Surrogates int

const (
	// SurrogatePass keeps a lone surrogate in its 3-byte form, the bytes
	// str.encode("utf-8", "surrogatepass") writes for it.
	SurrogatePass Surrogates = iota
	// SurrogateRefuse answers ErrLoneSurrogate for a text json.loads decodes
	// into a value holding a lone surrogate, for callers whose output is
	// UTF-8, which cannot carry one. json.loads' own errors in the rest of
	// the text take precedence: Python raises them.
	SurrogateRefuse
)

var (
	// ErrJSONSyntax is a text json.loads rejects with JSONDecodeError.
	ErrJSONSyntax = errors.New("invalid JSON")
	// ErrIntDigits is an integer literal of more than IntMaxStrDigits digits:
	// json.loads raises a plain ValueError, not a JSONDecodeError.
	ErrIntDigits = errors.New("JSON integer literal past 4300 digits")
	// ErrJSONDepth is nesting past the caller's bound. json.loads itself
	// raises RecursionError only past a depth that depends on the C stack
	// the caller has left (9998 containers in a fresh thread of production's
	// CPython 3.13.11).
	ErrJSONDepth = errors.New("JSON nesting too deep")
	// ErrLoneSurrogate is a lone surrogate under SurrogateRefuse.
	ErrLoneSurrogate = errors.New("lone surrogate in a JSON string")
)

// JSONLoads is json.loads of a str (text as decodeRune reads it; the bytes of
// unescaped string characters are kept as they are): NaN,
// Infinity and -Infinity are literals, an integer has at most
// IntMaxStrDigits digits, a float literal out of range is infinity, a
// duplicate key takes the last value. A container nested deeper than
// maxDepth (the top-level value is depth 0) is ErrJSONDepth.
func JSONLoads(text string, maxDepth int, surrogates Surrogates) (any, error) {
	p := &jsonParser{s: text, maxDepth: maxDepth}
	p.ws()
	value, err := p.value(0)
	if err != nil {
		return nil, err
	}
	p.ws()
	if p.i != len(p.s) {
		return nil, ErrJSONSyntax
	}
	if surrogates == SurrogateRefuse && holdsSurrogate(value) {
		return nil, ErrLoneSurrogate
	}
	return value, nil
}

// holdsSurrogate reports a lone surrogate in a str of v, a dict key
// included. A str a later duplicate key replaced is no longer in v.
func holdsSurrogate(v any) bool {
	switch x := v.(type) {
	case string:
		for i := 0; i < len(x); i++ {
			if x[i] == 0xed {
				if r, _ := decodeRune(x[i:]); r >= 0xd800 && r <= 0xdfff {
					return true
				}
			}
		}
	case []any:
		for _, item := range x {
			if holdsSurrogate(item) {
				return true
			}
		}
	case *Dict:
		for _, key := range x.keys {
			if holdsSurrogate(key) || holdsSurrogate(x.vals[key]) {
				return true
			}
		}
	}
	return false
}

type jsonParser struct {
	s        string
	i        int
	maxDepth int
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
	if depth > p.maxDepth {
		return nil, ErrJSONDepth
	}
	if p.i >= len(p.s) {
		return nil, ErrJSONSyntax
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
	}
	return p.number()
}

func (p *jsonParser) object(depth int) (any, error) {
	p.i++ // {
	d := NewDict()
	p.ws()
	if p.i < len(p.s) && p.s[p.i] == '}' {
		p.i++
		return d, nil
	}
	for {
		p.ws()
		if p.i >= len(p.s) || p.s[p.i] != '"' {
			return nil, ErrJSONSyntax
		}
		key, err := p.str()
		if err != nil {
			return nil, err
		}
		p.ws()
		if p.i >= len(p.s) || p.s[p.i] != ':' {
			return nil, ErrJSONSyntax
		}
		p.i++
		p.ws()
		value, err := p.value(depth + 1)
		if err != nil {
			return nil, err
		}
		d.Set(key.(string), value)
		p.ws()
		if p.i >= len(p.s) {
			return nil, ErrJSONSyntax
		}
		switch p.s[p.i] {
		case ',':
			p.i++
		case '}':
			p.i++
			return d, nil
		default:
			return nil, ErrJSONSyntax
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
			return nil, ErrJSONSyntax
		}
		switch p.s[p.i] {
		case ',':
			p.i++
		case ']':
			p.i++
			return out, nil
		default:
			return nil, ErrJSONSyntax
		}
	}
}

// number is json's NUMBER_RE (scanner.py): -?(0|[1-9]\d*)(\.\d+)?([eE][-+]?\d+)?,
// an int without fraction and exponent, a float otherwise.
func (p *jsonParser) number() (any, error) {
	start, i := p.i, p.i
	digits := func() {
		for i < len(p.s) && p.s[i] >= '0' && p.s[i] <= '9' {
			i++
		}
	}
	if i < len(p.s) && p.s[i] == '-' {
		i++
	}
	switch {
	case i < len(p.s) && p.s[i] == '0':
		i++
	case i < len(p.s) && p.s[i] >= '1' && p.s[i] <= '9':
		digits()
	default:
		return nil, ErrJSONSyntax
	}
	isFloat := false
	if i+1 < len(p.s) && p.s[i] == '.' && p.s[i+1] >= '0' && p.s[i+1] <= '9' {
		isFloat = true
		i++
		digits()
	}
	if i < len(p.s) && (p.s[i] == 'e' || p.s[i] == 'E') {
		j := i + 1
		if j < len(p.s) && (p.s[j] == '+' || p.s[j] == '-') {
			j++
		}
		if j < len(p.s) && p.s[j] >= '0' && p.s[j] <= '9' {
			isFloat = true
			i = j
			digits()
		}
	}
	text := p.s[start:i]
	p.i = i
	if !isFloat {
		if len(strings.TrimPrefix(text, "-")) > IntMaxStrDigits {
			return nil, ErrIntDigits
		}
		n, _ := new(big.Int).SetString(text, 10)
		return n, nil
	}
	f, _ := strconv.ParseFloat(text, 64) // float(): out of range is +-inf, underflow 0.0
	return f, nil
}

// hex4 reads the four hex digits of a \u escape at the start of s.
func hex4(s string) (rune, bool) {
	if len(s) < 4 {
		return 0, false
	}
	var v rune
	for i := 0; i < 4; i++ {
		switch c := s[i]; {
		case c >= '0' && c <= '9':
			v = v<<4 | rune(c-'0')
		case c >= 'a' && c <= 'f':
			v = v<<4 | rune(c-'a'+10)
		case c >= 'A' && c <= 'F':
			v = v<<4 | rune(c-'A'+10)
		default:
			return 0, false
		}
	}
	return v, true
}

// str is scanstring: characters other than '"', '\\' and controls are kept as
// they are; a high surrogate escape followed by a low one is the pair's code
// point, any other surrogate escape a lone surrogate in its 3-byte form.
func (p *jsonParser) str() (any, error) {
	p.i++ // opening quote
	var b []byte
	for {
		if p.i >= len(p.s) {
			return nil, ErrJSONSyntax
		}
		c := p.s[p.i]
		switch {
		case c == '"':
			p.i++
			return string(b), nil
		case c < 0x20:
			return nil, ErrJSONSyntax // json.loads is strict about control characters
		case c != '\\':
			b = append(b, c)
			p.i++
			continue
		}
		p.i++ // backslash
		if p.i >= len(p.s) {
			return nil, ErrJSONSyntax
		}
		esc := p.s[p.i]
		p.i++
		switch esc {
		case '"', '\\', '/':
			b = append(b, esc)
		case 'b':
			b = append(b, '\b')
		case 'f':
			b = append(b, '\f')
		case 'n':
			b = append(b, '\n')
		case 'r':
			b = append(b, '\r')
		case 't':
			b = append(b, '\t')
		case 'u':
			r, ok := hex4(p.s[p.i:])
			if !ok {
				return nil, ErrJSONSyntax
			}
			p.i += 4
			if r >= 0xd800 && r <= 0xdbff && strings.HasPrefix(p.s[p.i:], `\u`) {
				// A \u without four hex digits fails as the next escape.
				if low, ok := hex4(p.s[p.i+2:]); ok && low >= 0xdc00 && low <= 0xdfff {
					r = 0x10000 + (r-0xd800)<<10 + (low - 0xdc00)
					p.i += 6
				}
			}
			if r >= 0xd800 && r <= 0xdfff {
				b = append(b, 0xe0|byte(r>>12), 0x80|byte(r>>6)&0x3f, 0x80|byte(r)&0x3f)
				continue
			}
			b = utf8.AppendRune(b, r)
		default:
			return nil, ErrJSONSyntax
		}
	}
}

// JSONDumps is json.dumps(value, ensure_ascii=False) of a JSONLoads value with
// the default separators (", " and ": "): a dict in its key order, a float as
// repr() with NaN, Infinity and -Infinity by name.
func JSONDumps(value any) string {
	var b strings.Builder
	jsonDumpsTo(&b, value)
	return b.String()
}

func jsonDumpsTo(b *strings.Builder, value any) {
	switch x := value.(type) {
	case nil:
		b.WriteString("null")
	case bool:
		if x {
			b.WriteString("true")
		} else {
			b.WriteString("false")
		}
	case string:
		jsonString(b, x)
	case *big.Int:
		b.WriteString(x.String())
	case float64:
		switch {
		case math.IsNaN(x):
			b.WriteString("NaN")
		case math.IsInf(x, 1):
			b.WriteString("Infinity")
		case math.IsInf(x, -1):
			b.WriteString("-Infinity")
		default:
			b.WriteString(FloatRepr(x))
		}
	case []any:
		b.WriteByte('[')
		for i, item := range x {
			if i > 0 {
				b.WriteString(", ")
			}
			jsonDumpsTo(b, item)
		}
		b.WriteByte(']')
	case *Dict:
		b.WriteByte('{')
		for i, key := range x.keys {
			if i > 0 {
				b.WriteString(", ")
			}
			jsonString(b, key)
			b.WriteString(": ")
			jsonDumpsTo(b, x.vals[key])
		}
		b.WriteByte('}')
	default:
		b.WriteString(Repr(value))
	}
}

// jsonString is json.dumps of a str with ensure_ascii=False
// (encode_basestring): '"', '\\' and the characters below U+0020 escaped,
// \n, \r, \t, \b and \f by name; every other character, '<', '>', '&',
// U+007F, U+2028 and U+2029 included, as it is.
func jsonString(b *strings.Builder, s string) {
	b.WriteByte('"')
	for i := 0; i < len(s); {
		r, n := decodeRune(s[i:])
		switch r {
		case '"':
			b.WriteString(`\"`)
		case '\\':
			b.WriteString(`\\`)
		case '\n':
			b.WriteString(`\n`)
		case '\r':
			b.WriteString(`\r`)
		case '\t':
			b.WriteString(`\t`)
		case '\b':
			b.WriteString(`\b`)
		case '\f':
			b.WriteString(`\f`)
		default:
			if r < 0x20 {
				fmt.Fprintf(b, `\u%04x`, r)
			} else if r >= 0xd800 && r <= 0xdfff {
				b.WriteString(s[i : i+n]) // a lone surrogate keeps its 3-byte form
			} else {
				b.WriteRune(r)
			}
		}
		i += n
	}
	b.WriteByte('"')
}
