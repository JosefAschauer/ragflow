package visioncanonical

import (
	"bytes"
	"encoding/json"
	"io"
	"math/big"
	"strconv"
	"strings"
	"unicode/utf8"
)

// inspectJSON catches duplicate keys before any map or struct decoder can erase
// them. UseNumber and RawMessage retain integers and original chunk bytes.
func inspectJSON(data []byte, l Limits) error {
	if !utf8.Valid(data) || !json.Valid(data) || !validUnicodeEscapes(data) {
		return ErrResult
	}
	d := json.NewDecoder(bytes.NewReader(data))
	d.UseNumber()
	if err := inspectValue(d, l, 0); err != nil {
		return err
	}
	if _, err := d.Token(); err != io.EOF {
		return ErrResult
	}
	return nil
}

// encoding/json replaces lone UTF-16 surrogates. Reject them rather than let
// malformed identifiers change meaning during ownership validation. JSON grammar
// is checked first, so every escape below has its complete syntactic form.
func validUnicodeEscapes(data []byte) bool {
	inString := false
	for i := 0; i < len(data); i++ {
		if data[i] == '"' {
			inString = !inString
			continue
		}
		if !inString || data[i] != '\\' {
			continue
		}
		i++
		if data[i] != 'u' {
			continue
		}
		n, _ := strconv.ParseUint(string(data[i+1:i+5]), 16, 16)
		i += 4
		if n >= 0xdc00 && n <= 0xdfff {
			return false
		}
		if n < 0xd800 || n > 0xdbff {
			continue
		}
		if i+6 >= len(data) || data[i+1] != '\\' || data[i+2] != 'u' {
			return false
		}
		low, err := strconv.ParseUint(string(data[i+3:i+7]), 16, 16)
		if err != nil || low < 0xdc00 || low > 0xdfff {
			return false
		}
		i += 6
	}
	return true
}

func inspectValue(d *json.Decoder, l Limits, depth int) error {
	if depth > l.MaxJSONDepth {
		return ErrLimit
	}
	t, err := d.Token()
	if err != nil {
		return ErrResult
	}
	switch v := t.(type) {
	case json.Delim:
		switch v {
		case '{':
			seen := make(map[string]bool)
			for d.More() {
				key, err := d.Token()
				if err != nil {
					return ErrResult
				}
				k, ok := key.(string)
				if !ok || seen[k] {
					return ErrResult
				}
				seen[k] = true
				if err := inspectValue(d, l, depth+1); err != nil {
					return err
				}
			}
			end, err := d.Token()
			if err != nil || end != json.Delim('}') {
				return ErrResult
			}
		case '[':
			for d.More() {
				if err := inspectValue(d, l, depth+1); err != nil {
					return err
				}
			}
			end, err := d.Token()
			if err != nil || end != json.Delim(']') {
				return ErrResult
			}
		default:
			return ErrResult
		}
	case json.Number:
		if len(v) > l.MaxNumberBytes {
			return ErrLimit
		}
		// Integers remain arbitrary precision. Floating notation must be finite
		// for fork floating fields, checked without converting through float64.
		if strings.ContainsAny(string(v), ".eE") {
			n, _, err := big.ParseFloat(string(v), 10, 64, big.ToNearestEven)
			if err != nil || n.IsInf() {
				return ErrResult
			}
			max, _, _ := big.ParseFloat("1.7976931348623157e308", 10, 64, big.ToNearestEven)
			if n.Abs(n).Cmp(max) > 0 {
				return ErrResult
			}
		}
	}
	return nil
}

// exactObject enforces required fields and case-sensitive envelope spelling.
// encoding/json's case-insensitive struct matching alone is insufficient.
func exactObject(data []byte, fields ...string) bool {
	var m map[string]json.RawMessage
	if json.Unmarshal(data, &m) != nil || m == nil || len(m) != len(fields) {
		return false
	}
	for _, field := range fields {
		v, ok := m[field]
		if !ok || bytes.Equal(bytes.TrimSpace(v), []byte("null")) {
			return false
		}
	}
	return true
}

func rawField(data []byte, name string) json.RawMessage {
	var m map[string]json.RawMessage
	_ = json.Unmarshal(data, &m)
	return m[name]
}

func decodeOpen(data []byte) (map[string]any, bool) {
	d := json.NewDecoder(bytes.NewReader(data))
	d.UseNumber()
	var m map[string]any
	if d.Decode(&m) != nil || m == nil {
		return nil, false
	}
	return m, true
}
