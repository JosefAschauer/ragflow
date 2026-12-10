package qdrant

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"reflect"
	"testing"
)

// quantVector is a vision multivector's config with the given own
// quantization config and on_disk (nil leaves a key out).
func quantVector(quant any, onDisk any) map[string]any {
	v := map[string]any{"size": 128, "distance": "Cosine", "multivector_config": map[string]any{"comparator": "max_sim"}}
	if quant != nil {
		v["quantization_config"] = quant
	}
	if onDisk != nil {
		v["on_disk"] = onDisk
	}
	return v
}

var (
	quantInt8   = map[string]any{"scalar": map[string]any{"type": "int8", "always_ram": true}}
	quantBinary = map[string]any{"binary": map[string]any{"always_ram": true}}
	jsonNull    = json.RawMessage("null")
)

// collectionInfo is a GET /collections/<c> result with the given vectors
// and collection-level quantization config (nil leaves it out).
func collectionInfo(vectors any, collectionQuant any) map[string]any {
	config := map[string]any{"params": map[string]any{"vectors": vectors}}
	if collectionQuant != nil {
		config["quantization_config"] = collectionQuant
	}
	return map[string]any{"config": config}
}

func both(v map[string]any) map[string]any {
	return map[string]any{VisionDenseVector: v, VisionLateVector: v, VisionGlobalVector: map[string]any{"size": 512, "distance": "Cosine"}}
}

// P-RC267 U8 a1-a11, a15: VisionQuantizationState is prod's
// vision_quantization_state on one GET: the mode both vision multivectors
// share, "mismatch" for anything this code does not write, and
// "unknown-collection-level" for a vector without its own config under a
// collection-level one (checked per vector before any mode, dense first);
// only a 404 is absent.
func TestVisionQuantizationStateReadsProdsRule(t *testing.T) {
	name, err := VisionName(countTenant, countKB, 2)
	if err != nil {
		t.Fatal(err)
	}
	none := quantVector(nil, nil)
	int8 := quantVector(quantInt8, true)
	binary := quantVector(quantBinary, true)
	for label, c := range map[string]struct {
		info   any
		want   string
		absent bool
	}{
		// a1
		"a1 none: no config, no on_disk": {info: collectionInfo(both(none), nil), want: "none"},
		"a1 int8":                        {info: collectionInfo(both(int8), nil), want: "int8"},
		"a1 binary":                      {info: collectionInfo(both(binary), nil), want: "binary"},
		// a2
		"a2 none, on_disk null":  {info: collectionInfo(both(quantVector(nil, jsonNull)), nil), want: "none"},
		"a2 none, on_disk false": {info: collectionInfo(both(quantVector(nil, false)), nil), want: "none"},
		"a2 none, config null":   {info: collectionInfo(both(quantVector(jsonNull, false)), nil), want: "none"},
		// a3
		"a3 the vectors disagree": {info: collectionInfo(map[string]any{VisionDenseVector: int8, VisionLateVector: binary}, nil), want: "mismatch"},
		// a4
		"a4 product": {info: collectionInfo(both(quantVector(map[string]any{"product": map[string]any{"compression": "x16"}}, true)), nil), want: "mismatch"},
		// The config alone decides here: not on disk would fit none.
		"a4 product, not on disk": {info: collectionInfo(both(quantVector(map[string]any{"product": map[string]any{"compression": "x16"}}, false)), nil),
			want: "mismatch"},
		"a4 a scalar that is not int8": {info: collectionInfo(both(quantVector(map[string]any{"scalar": map[string]any{"type": "uint8"}}, true)), nil),
			want: "mismatch"},
		"a4 a multi-bit binary": {info: collectionInfo(both(quantVector(map[string]any{"binary": map[string]any{"encoding": "two_bits"}}, true)), nil),
			want: "mismatch"},
		// a5
		"a5 always_ram false and a quantile": {info: collectionInfo(both(quantVector(map[string]any{"scalar": map[string]any{"type": "int8",
			"always_ram": false, "quantile": 0.99}}, true)), nil), want: "int8"},
		"a5 binary, one_bit encoding": {info: collectionInfo(both(quantVector(map[string]any{"binary": map[string]any{"encoding": "one_bit"}}, true)), nil),
			want: "binary"},
		"a5 binary, null encoding": {info: collectionInfo(both(quantVector(map[string]any{"binary": map[string]any{"encoding": jsonNull}}, true)), nil),
			want: "binary"},
		// a6
		"a6 int8 not on disk":  {info: collectionInfo(both(quantVector(quantInt8, false)), nil), want: "mismatch"},
		"a6 none on disk":      {info: collectionInfo(both(quantVector(nil, true)), nil), want: "mismatch"},
		"a6 on disk, one only": {info: collectionInfo(map[string]any{VisionDenseVector: int8, VisionLateVector: quantVector(quantInt8, false)}, nil), want: "mismatch"},
		// a7
		"a7 a missing vision vector": {info: collectionInfo(map[string]any{VisionDenseVector: int8}, nil), want: "mismatch"},
		"a7 an unnamed vector":       {info: collectionInfo(map[string]any{"size": 128, "distance": "Cosine"}, nil), want: "mismatch"},
		"a7 vectors not an object":   {info: collectionInfo([]any{1}, nil), want: "mismatch"},
		// a8
		"a8 a collection-level config only":            {info: collectionInfo(both(quantVector(nil, true)), quantInt8), want: "unknown-collection-level"},
		"a8 an own config over a collection-level one": {info: collectionInfo(both(binary), quantInt8), want: "binary"},
		"a8 dense on the collection level, late missing": {info: collectionInfo(map[string]any{VisionDenseVector: quantVector(nil, true)}, quantInt8),
			want: "unknown-collection-level"},
		// a15 (sol r1 F7): the collection-level check runs on both vectors
		// before any mode.
		"a15 dense int8 not on disk, late on the collection level": {info: collectionInfo(map[string]any{VisionDenseVector: quantVector(quantInt8, false),
			VisionLateVector: quantVector(nil, true)}, quantInt8), want: "unknown-collection-level"},
		// a9
		"a9 404 is absent": {absent: true},
	} {
		t.Run(label, func(t *testing.T) {
			var requests []string
			client := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
				requests = append(requests, r.Method+" "+r.URL.Path)
				if c.absent {
					w.WriteHeader(http.StatusNotFound)
					_, _ = w.Write([]byte(`{"status":{"error":"Not found: Collection doesn't exist!"}}`))
					return
				}
				respond(w, c.info)
			})
			state, exists, err := client.VisionQuantizationState(context.Background(), name)
			if err != nil {
				t.Fatalf("err = %v", err)
			}
			if exists == c.absent || state != c.want {
				t.Fatalf("state = %q exists = %v, want %q exists = %v", state, exists, c.want, !c.absent)
			}
			// a11: one GET of the collection, no /exists.
			if want := []string{"GET /collections/" + name}; !reflect.DeepEqual(requests, want) {
				t.Fatalf("requests = %v, want %v", requests, want)
			}
		})
	}
}

// P-RC267 U8 a10: every failure other than a 404 is an error, never absent.
func TestVisionQuantizationStateErrors(t *testing.T) {
	name, _ := VisionName(countTenant, countKB, 0)
	for label, handler := range map[string]http.HandlerFunc{
		"another status": func(w http.ResponseWriter, _ *http.Request) {
			w.WriteHeader(http.StatusInternalServerError)
			_, _ = w.Write([]byte(`{"status":{"error":"boom"}}`))
		},
		"an undecodable body": func(w http.ResponseWriter, _ *http.Request) { _, _ = w.Write([]byte(`{"status":"ok","result":`)) },
	} {
		t.Run(label, func(t *testing.T) {
			state, exists, err := fixtureClient(t, handler).VisionQuantizationState(context.Background(), name)
			if err == nil || exists || state != "" {
				t.Fatalf("state = %q exists = %v err = %v, want an error", state, exists, err)
			}
		})
	}
	t.Run("a transport error", func(t *testing.T) {
		refused := errors.New("connection refused")
		client, err := NewClient("http://qdrant.test", &http.Client{Transport: roundTripFunc(func(*http.Request) (*http.Response, error) {
			return nil, refused
		})})
		if err != nil {
			t.Fatal(err)
		}
		state, exists, err := client.VisionQuantizationState(context.Background(), name)
		var request *RequestError
		if !errors.As(err, &request) || request.Class != "transport" || !errors.Is(err, refused) || exists || state != "" {
			t.Fatalf("state = %q exists = %v err = %v, want the transport error", state, exists, err)
		}
	})
}

// P-RC267 U8 a12, a13: SetVisionQuantization is one PATCH of both
// multivectors (Disabled and on_disk false for none), with no request before
// it; a 404 comes back as the *StatusError; an invalid mode and a name
// outside the vision family send nothing (the reader refuses that name too).
func TestSetVisionQuantizationIsOnePatch(t *testing.T) {
	name, _ := VisionName(countTenant, countKB, 1)
	for mode, quant := range map[string]any{"none": "Disabled", "int8": quantInt8, "binary": quantBinary} {
		t.Run("a12 "+mode, func(t *testing.T) {
			var requests []string
			var body map[string]any
			client := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
				requests = append(requests, r.Method+" "+r.URL.Path)
				body = decode(t, r)
				respond(w, true)
			})
			if err := client.SetVisionQuantization(context.Background(), name, mode); err != nil {
				t.Fatal(err)
			}
			if want := []string{"PATCH /collections/" + name}; !reflect.DeepEqual(requests, want) {
				t.Fatalf("requests = %v, want %v", requests, want)
			}
			diff := map[string]any{"quantization_config": quant, "on_disk": mode != "none"}
			want := map[string]any{"vectors": map[string]any{VisionDenseVector: diff, VisionLateVector: diff}}
			if js, _ := json.Marshal(body); string(js) != string(mustJSON(t, want)) {
				t.Fatalf("body = %s, want %s", js, mustJSON(t, want))
			}
		})
	}
	t.Run("a13 404 is the status error", func(t *testing.T) {
		requests := 0
		client := fixtureClient(t, func(w http.ResponseWriter, _ *http.Request) {
			requests++
			w.WriteHeader(http.StatusNotFound)
			_, _ = w.Write([]byte(`{"status":{"error":"Not found"}}`))
		})
		err := client.SetVisionQuantization(context.Background(), name, "int8")
		var status *StatusError
		if !errors.As(err, &status) || status.Status != http.StatusNotFound || requests != 1 {
			t.Fatalf("err = %v requests = %d, want the 404 after one request", err, requests)
		}
	})
	for label, c := range map[string]struct{ collection, mode string }{
		"a13 an invalid mode":    {name, "fp16"},
		"a13 a non-vision name":  {"ragflow_" + countTenant, "int8"},
		"a13 a chunk collection": {"chunks_ragflow_" + countTenant + "_" + countKB, "none"},
	} {
		t.Run(label, func(t *testing.T) {
			client := fixtureClient(t, func(_ http.ResponseWriter, r *http.Request) {
				t.Fatalf("request %s %s", r.Method, r.URL)
			})
			if err := client.SetVisionQuantization(context.Background(), c.collection, c.mode); err == nil {
				t.Fatal("no error")
			}
			if c.mode != "fp16" {
				if _, _, err := client.VisionQuantizationState(context.Background(), c.collection); !errors.Is(err, ErrVisionName) {
					t.Fatalf("reader err = %v, want ErrVisionName", err)
				}
			}
		})
	}
}

func mustJSON(t *testing.T, v any) []byte {
	t.Helper()
	b, err := json.Marshal(v)
	if err != nil {
		t.Fatal(err)
	}
	return b
}
