package forkindex

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"strings"
	"unicode/utf8"
)

// StrictJSON parses one JSON value with exact, case-sensitive object keys and
// numbers kept as json.Number, rejecting duplicate keys and trailing data.
// Qdrant reads keys case-sensitively, while encoding/json folds case and keeps
// the last duplicate; validating a strict parse of the exact bytes that are
// forwarded closes that gap. Case variants are refused where it matters: every
// admitted envelope is checked by StrictObject, whose exact key allowlist rejects
// them, while open payload dictionaries keep their keys unchanged.
func StrictJSON(body []byte) (any, error) {
	d := json.NewDecoder(bytes.NewReader(body))
	d.UseNumber()
	value, err := strictValue(d, body)
	if err != nil {
		return nil, err
	}
	if _, err := d.Token(); err != io.EOF {
		return nil, errors.New("trailing data after JSON value")
	}
	return value, nil
}

func strictValue(d *json.Decoder, body []byte) (any, error) {
	token, err := d.Token()
	if err != nil {
		return nil, err
	}
	switch t := token.(type) {
	case string:
		return surrogateString(t, body, int(d.InputOffset())), nil
	case json.Delim:
		switch t {
		case '{':
			object := map[string]any{}
			for d.More() {
				keyToken, err := d.Token()
				if err != nil {
					return nil, err
				}
				key, _ := keyToken.(string)
				key = surrogateString(key, body, int(d.InputOffset()))
				if _, seen := object[key]; seen {
					return nil, errors.New("duplicate object key")
				}
				if object[key], err = strictValue(d, body); err != nil {
					return nil, err
				}
			}
			_, err := d.Token()
			return object, err
		case '[':
			list := []any{}
			for d.More() {
				item, err := strictValue(d, body)
				if err != nil {
					return nil, err
				}
				list = append(list, item)
			}
			_, err := d.Token()
			return list, err
		}
		return nil, errors.New("unexpected delimiter")
	default:
		return t, nil
	}
}

// surrogateString returns the string token that ends at body[end-1] (its closing
// quote). encoding/json maps a lone UTF-16 surrogate escape to U+FFFD; Python's
// json keeps it as the lone code point, and the fork's TOC chunk id hashes it
// (surrogatepass). A token with such an escape is decoded again from its raw
// bytes into WTF-8, so what Go compares and hashes is what the fork's string
// held; every other token is returned as decoded.
func surrogateString(decoded string, body []byte, end int) string {
	if !strings.ContainsRune(decoded, utf8.RuneError) || end < 2 || end > len(body) || body[end-1] != '"' {
		return decoded
	}
	start := end - 1
	for start > 0 {
		start--
		if body[start] != '"' {
			continue
		}
		backslashes := 0
		for i := start - 1; i >= 0 && body[i] == '\\'; i-- {
			backslashes++
		}
		if backslashes%2 == 0 {
			break
		}
	}
	if raw, ok := decodeWTF8String(body[start:end]); ok {
		return raw
	}
	return decoded
}

// decodeWTF8String decodes one JSON string literal (with its quotes) like
// Python's json.loads, keeping lone surrogates as their 3-byte WTF-8 form. It
// returns false for anything that is not a well-formed literal.
func decodeWTF8String(raw []byte) (string, bool) {
	if len(raw) < 2 || raw[0] != '"' || raw[len(raw)-1] != '"' {
		return "", false
	}
	raw = raw[1 : len(raw)-1]
	out := make([]byte, 0, len(raw))
	hex4 := func(b []byte) (rune, bool) {
		if len(b) < 4 {
			return 0, false
		}
		var v rune
		for _, c := range b[:4] {
			switch {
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
	for i := 0; i < len(raw); i++ {
		c := raw[i]
		if c != '\\' {
			out = append(out, c)
			continue
		}
		i++
		if i >= len(raw) {
			return "", false
		}
		switch raw[i] {
		case '"', '\\', '/':
			out = append(out, raw[i])
		case 'b':
			out = append(out, '\b')
		case 'f':
			out = append(out, '\f')
		case 'n':
			out = append(out, '\n')
		case 'r':
			out = append(out, '\r')
		case 't':
			out = append(out, '\t')
		case 'u':
			r, ok := hex4(raw[i+1:])
			if !ok {
				return "", false
			}
			i += 4
			if r >= 0xD800 && r < 0xDC00 && i+6 < len(raw) && raw[i+1] == '\\' && raw[i+2] == 'u' {
				if low, ok := hex4(raw[i+3:]); ok && low >= 0xDC00 && low < 0xE000 {
					r = 0x10000 + (r-0xD800)<<10 + (low - 0xDC00)
					i += 6
				}
			}
			out = appendWTF8(out, r)
		default:
			return "", false
		}
	}
	return string(out), true
}

// appendWTF8 appends r as UTF-8, or as the 3-byte form of a surrogate code point
// (what Python's "surrogatepass" produces).
func appendWTF8(out []byte, r rune) []byte {
	if r >= 0xD800 && r < 0xE000 {
		return append(out, 0xE0|byte(r>>12), 0x80|byte(r>>6)&0x3F, 0x80|byte(r)&0x3F)
	}
	return utf8.AppendRune(out, r)
}

// StrictObject returns a strict object with exactly a subset of the allowed keys.
func StrictObject(value any, allowed ...string) (map[string]any, error) {
	m, ok := value.(map[string]any)
	if !ok {
		return nil, errors.New("expected a JSON object")
	}
	permitted := make(map[string]struct{}, len(allowed))
	for _, key := range allowed {
		permitted[key] = struct{}{}
	}
	folded := make(map[string]struct{}, len(m))
	for key := range m {
		if _, ok := permitted[key]; !ok {
			return nil, errors.New("unexpected key " + key)
		}
		fold := strings.ToLower(key)
		if _, seen := folded[fold]; seen {
			return nil, errors.New("case-variant key " + key)
		}
		folded[fold] = struct{}{}
	}
	return m, nil
}
