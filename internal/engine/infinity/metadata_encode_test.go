package infinity

import (
	"context"
	"encoding/json"
	"errors"
	"math"
	"testing"
)

// A meta_fields map encoding/json refuses is an error before any row is
// touched (review_round7 N1: utility.ConvertMapToJSONString answered "" and
// InsertMetadata deleted the stored row, UpdateMetadata overwrote it). The
// engine has no client here, so reaching the database would panic; both
// writers are exercised.
func TestMetadataWritersRefuseAnUnencodableRecord(t *testing.T) {
	for _, value := range []float64{math.Inf(1), math.Inf(-1), math.NaN()} {
		if _, err := metaFieldsJSON(map[string]interface{}{"n": value}); !errors.As(err, new(*json.UnsupportedValueError)) {
			t.Fatalf("metaFieldsJSON(%v) = %v, want the encoding error", value, err)
		}
		_, err := (&Engine{}).InsertMetadata(context.Background(), []map[string]interface{}{
			{"id": "docA", "kb_id": "kb1", "meta_fields": map[string]interface{}{"n": value}},
		}, "t1")
		if !errors.As(err, new(*json.UnsupportedValueError)) {
			t.Fatalf("InsertMetadata(%v) = %v, want the encoding error", value, err)
		}
		// UpdateMetadata refuses before it checks out the database (review_round8
		// R8-3): the merged record it writes holds every incoming value.
		err = (&Engine{}).UpdateMetadata(context.Background(), "docA", "kb1", map[string]interface{}{"ok": "x", "n": value}, "t1")
		if !errors.As(err, new(*json.UnsupportedValueError)) {
			t.Fatalf("UpdateMetadata(%v) = %v, want the encoding error", value, err)
		}
	}
	for v, want := range map[string]interface{}{"nil": "{}", "map": `{"a":1}`, "text": "{}"} {
		in := map[string]interface{}{"nil": nil, "map": map[string]interface{}{"a": 1}, "text": "{}"}[v]
		if got, err := metaFieldsJSON(in); err != nil || got != want {
			t.Fatalf("metaFieldsJSON(%s) = %v, %v; want %v", v, got, err, want)
		}
	}
}
