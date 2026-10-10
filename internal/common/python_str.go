package common

import (
	"encoding/json"
	"fmt"
	"math"
	"sort"
	"strconv"
	"strings"

	"ragflow/internal/pyvalue"
)

// PythonStr renders a JSON-decoded value the way Python's str() renders the
// same value, for identity keys that must match the fork (dedupe_list).
// Known limits, inherent to Go's JSON decoding (rebase invariant L7):
//   - a float64 cannot tell JSON 1 from 1.0, so integral floats render as
//     Python ints (the JSON-integer case); 1.0 and "1" then collapse where the
//     fork keeps both;
//   - Go maps carry no key order, so dict keys render sorted; Python keeps
//     source order, which matters only for dicts differing solely in key order.
func PythonStr(v any) string {
	if s, ok := v.(string); ok {
		return s
	}
	return pythonRepr(v)
}

func pythonRepr(v any) string {
	switch val := v.(type) {
	case nil:
		return "None"
	case string:
		return pyvalue.StrRepr(val)
	case bool:
		if val {
			return "True"
		}
		return "False"
	case json.Number:
		if i, err := strconv.ParseInt(string(val), 10, 64); err == nil {
			return strconv.FormatInt(i, 10)
		}
		if f, err := strconv.ParseFloat(string(val), 64); err == nil {
			return pyvalue.FloatRepr(f)
		}
		return string(val)
	case int:
		return strconv.Itoa(val)
	case int64:
		return strconv.FormatInt(val, 10)
	case int32, int16, int8, uint, uint8, uint16, uint32, uint64:
		return fmt.Sprintf("%d", val)
	case float32:
		return pythonNumber(float64(val))
	case float64:
		return pythonNumber(val)
	case []string:
		parts := make([]string, len(val))
		for i, s := range val {
			parts[i] = pyvalue.StrRepr(s)
		}
		return "[" + strings.Join(parts, ", ") + "]"
	case []any:
		parts := make([]string, len(val))
		for i, item := range val {
			parts[i] = pythonRepr(item)
		}
		return "[" + strings.Join(parts, ", ") + "]"
	case map[string]any:
		keys := make([]string, 0, len(val))
		for k := range val {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		parts := make([]string, len(keys))
		for i, k := range keys {
			parts[i] = pyvalue.StrRepr(k) + ": " + pythonRepr(val[k])
		}
		return "{" + strings.Join(parts, ", ") + "}"
	default:
		return fmt.Sprintf("%v", val)
	}
}

// pythonNumber renders an integral float as a Python int (JSON integer) and
// any other value with Python's float repr.
func pythonNumber(f float64) string {
	if f == math.Trunc(f) && math.Abs(f) < 1e16 {
		return strconv.FormatInt(int64(f), 10)
	}
	return pyvalue.FloatRepr(f)
}
