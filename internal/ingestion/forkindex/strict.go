package forkindex

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"strings"
)

// strictJSON parses one JSON value with exact, case-sensitive object keys and
// numbers kept as json.Number, rejecting duplicate keys and trailing data.
// Qdrant reads keys case-sensitively, while encoding/json folds case and keeps
// the last duplicate; validating a strict parse of the exact bytes that are
// forwarded closes that gap. Case variants are refused where it matters: every
// admitted envelope is checked by object(), whose exact key allowlist rejects
// them, while open payload dictionaries keep their keys unchanged.
func strictJSON(body []byte) (any, error) {
	d := json.NewDecoder(bytes.NewReader(body))
	d.UseNumber()
	value, err := strictValue(d)
	if err != nil {
		return nil, err
	}
	if _, err := d.Token(); err != io.EOF {
		return nil, errors.New("trailing data after JSON value")
	}
	return value, nil
}

func strictValue(d *json.Decoder) (any, error) {
	token, err := d.Token()
	if err != nil {
		return nil, err
	}
	switch t := token.(type) {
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
				if _, seen := object[key]; seen {
					return nil, errors.New("duplicate object key")
				}
				if object[key], err = strictValue(d); err != nil {
					return nil, err
				}
			}
			_, err := d.Token()
			return object, err
		case '[':
			list := []any{}
			for d.More() {
				item, err := strictValue(d)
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

// object returns a strict object with exactly a subset of the allowed keys.
func object(value any, allowed ...string) (map[string]any, error) {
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
