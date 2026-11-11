package pyvalue

import (
	"fmt"
	"math"
	"math/big"
	"strings"
	"unicode/utf16"
)

// JSONDumpsIndent is json.dumps(value, indent=2, ensure_ascii=ensureASCII) of
// a JSONLoads value: items separated by ",\n" plus the nesting's indent, keys
// by ": ", an empty list or dict as [] or {}, a dict in its key order, floats
// as repr() with NaN, Infinity and -Infinity by name. With ensureASCII every
// character outside U+0020..U+007E is written as \uXXXX (a non-BMP character
// as its surrogate pair, a lone surrogate as itself); without it, as
// JSONDumps writes text.
func JSONDumpsIndent(value any, ensureASCII bool) string {
	var b strings.Builder
	dumpIndent(&b, value, ensureASCII, 0)
	return b.String()
}

func dumpIndent(b *strings.Builder, value any, ascii bool, level int) {
	newline := func(level int) {
		b.WriteByte('\n')
		b.WriteString(strings.Repeat("  ", level))
	}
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
		indentString(b, x, ascii)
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
		if len(x) == 0 {
			b.WriteString("[]")
			return
		}
		b.WriteByte('[')
		for i, item := range x {
			if i > 0 {
				b.WriteByte(',')
			}
			newline(level + 1)
			dumpIndent(b, item, ascii, level+1)
		}
		newline(level)
		b.WriteByte(']')
	case *Dict:
		if len(x.keys) == 0 {
			b.WriteString("{}")
			return
		}
		b.WriteByte('{')
		for i, key := range x.keys {
			if i > 0 {
				b.WriteByte(',')
			}
			newline(level + 1)
			indentString(b, key, ascii)
			b.WriteString(": ")
			dumpIndent(b, x.vals[key], ascii, level+1)
		}
		newline(level)
		b.WriteByte('}')
	default:
		b.WriteString(Repr(value))
	}
}

func indentString(b *strings.Builder, s string, ascii bool) {
	if !ascii {
		jsonString(b, s)
		return
	}
	// py_encode_basestring_ascii: '"' and '\\' escaped, \n \r \t \b \f by
	// name, every other character outside ' '..'~' as \uXXXX.
	b.WriteByte('"')
	for i := 0; i < len(s); {
		r, n := decodeRune(s[i:])
		i += n
		switch {
		case r == '"':
			b.WriteString(`\"`)
		case r == '\\':
			b.WriteString(`\\`)
		case r == '\n':
			b.WriteString(`\n`)
		case r == '\r':
			b.WriteString(`\r`)
		case r == '\t':
			b.WriteString(`\t`)
		case r == '\b':
			b.WriteString(`\b`)
		case r == '\f':
			b.WriteString(`\f`)
		case r >= ' ' && r <= '~':
			b.WriteRune(r)
		case r > 0xffff:
			hi, lo := utf16.EncodeRune(r)
			fmt.Fprintf(b, `\u%04x\u%04x`, hi, lo)
		default:
			fmt.Fprintf(b, `\u%04x`, r)
		}
	}
	b.WriteByte('"')
}
