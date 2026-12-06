package forkindex

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"reflect"
	"sort"
	"strings"
	"sync"
	"testing"
	"unicode/utf8"
)

const (
	visionTestCollection = "ragflow_tenant1_kb1_vision"
	legacyVision         = "ragflow_tenant1_vision"
)

var jpegBytes = []byte{0xff, 0xd8, 0xff, 0xe0, 0x00, 0x10, 'J', 'F', 'I', 'F'}

// visionHarness is a gateway for the range (0, 3] of doc1 with chunk c1 (a
// region unit with a canonical image) and chunk c2 (one structural block on
// page 2).
type visionHarness struct {
	*harness
	mu        sync.Mutex
	puts      []string
	putBodies [][]byte
	snapshots []map[string]string
	order     []string // "settings" / "qdrant" in call order
	putErr    error
	settErr   error
}

func visionAttempt(quantization string) Attempt {
	return Attempt{TenantID: testTenant, Collection: testCollection, KBID: "kb1", DocID: "doc1", TaskID: "task1", DocEnabled: true,
		Chunks: []Chunk{
			{ID: "c1", ImgID: "kb1-canon1", DisplayImgID: "kb1-disp1", RegionPage: 1},
			{ID: "c2", SourceBlocks: json.RawMessage(`[{"id":"b1","text":"t","positions":[[2,0,1,0,1],[7,0,1,0,1]]}]`)},
		},
		Objects:          [][2]string{{"kb1", "canon1"}},
		ObjectKeys:       [][2]string{{"kb1", "canon1"}},
		VisionCollection: visionTestCollection, FromPage: 0, ToPage: 3, PageUnits: true,
		VisionSettings: map[string]string{"vision_quantization": quantization, "vision_sparse_mode": "sentence_transformers",
			"vision_sparse_model_id": "naver/splade-v3-distilbert", "vision_retrieval_id": "m@i@p"}}
}

func newVisionHarness(t *testing.T, attempt Attempt) *visionHarness {
	t.Helper()
	h := &harness{qdrant: &fakeQdrant{}, state: &memState{rows: map[string]StateRow{}}, tasks: &memTasks{ids: map[string]*string{}}}
	vh := &visionHarness{harness: h}
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		vh.mu.Lock()
		vh.order = append(vh.order, "qdrant")
		vh.mu.Unlock()
		h.qdrant.ServeHTTP(w, r)
	}))
	t.Cleanup(upstream.Close)
	g, err := New(attempt, upstream.URL, upstream.Client(), h.state, h.tasks,
		func(_ context.Context, bucket, key string) error {
			h.removed = append(h.removed, bucket+"/"+key)
			return nil
		}, func() bool { return h.canceled })
	if err != nil {
		t.Fatal(err)
	}
	g.PutObject = func(_ context.Context, bucket, key string, body []byte) error {
		vh.mu.Lock()
		defer vh.mu.Unlock()
		vh.puts = append(vh.puts, bucket+"/"+key)
		vh.putBodies = append(vh.putBodies, body)
		return vh.putErr
	}
	g.GetObject = func(_ context.Context, bucket, key string) ([]byte, error) {
		return []byte("bytes:" + bucket + "/" + key), nil
	}
	g.VisionSettings = func(_ context.Context, snapshot map[string]string) error {
		vh.mu.Lock()
		defer vh.mu.Unlock()
		vh.order = append(vh.order, "settings")
		vh.snapshots = append(vh.snapshots, snapshot)
		return vh.settErr
	}
	h.gateway = g
	h.server = httptest.NewServer(g)
	t.Cleanup(h.server.Close)
	return vh
}

func (h *harness) request(t *testing.T, method, path string, body []byte) (int, string) {
	t.Helper()
	req, _ := http.NewRequest(method, h.server.URL+path, bytes.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	resp, err := h.server.Client().Do(req)
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	data, _ := io.ReadAll(resp.Body)
	return resp.StatusCode, string(data)
}

func unitHashes(doc string) (page1, page2, region1, structural2 string) {
	return visionUnitHash("vision::" + doc + "::1"), visionUnitHash("vision::" + doc + "::2"),
		visionUnitHash("vision::" + doc + "::region::c1"), visionUnitHash("vision::" + doc + "::block::c2::b1::2")
}

// structuralOutOfRange is the unit id of c2's block b1 on page 7, outside
// the attempt's (0, 3] range.
func structuralOutOfRange() string { return visionUnitHash("vision::doc1::block::c2::b1::7") }

func (h *visionHarness) putImage(t *testing.T, key string) {
	t.Helper()
	if code, body := h.request(t, http.MethodPost, "/objects/put?bucket=kb1&key="+key, jpegBytes); code != 200 {
		t.Fatalf("put %s = %d %s", key, code, body)
	}
}

// visionPoint builds a valid point for unit; mutate edits the decoded point.
func visionPoint(unit string, mutate func(p map[string]any)) map[string]any {
	page1, page2, region1, structural2 := unitHashes("doc1")
	payload := map[string]any{"id": unit, "doc_id": "doc1", "kb_id": "kb1", "available_int": 1,
		"content_with_weight": "t", "vision_context_only_b": false}
	switch unit {
	case page1, page2:
		n := 1
		if unit == page2 {
			n = 2
		}
		payload["page_num_int"] = []any{n}
		payload[visionScopeField] = "page"
		payload[visionSourceField] = []any{"c1", "c2"}
		payload["img_id"] = "kb1-" + unit
	case region1:
		payload["page_num_int"] = []any{1}
		payload[visionScopeField] = "region"
		payload[visionSourceField] = []any{"c1"}
		payload[visionRegionField] = "c1"
		payload["img_id"] = "kb1-canon1"
		payload["display_img_id"] = "kb1-disp1"
	case structural2:
		payload["page_num_int"] = []any{2}
		payload[visionScopeField] = "region"
		payload[visionSourceField] = []any{"c2"}
		payload[visionRegionField] = "c2::b1::2"
		payload["img_id"] = "kb1-" + unit
	}
	point := map[string]any{"id": visionStorageID(unit), "payload": payload, "vector": map[string]any{
		"vision_dense": []any{[]any{0.1, 0.2}}, "vision_late": []any{[]any{0.1, 0.2}}, "sparse": map[string]any{"indices": []any{1}, "values": []any{0.5}}}}
	if mutate != nil {
		mutate(point)
	}
	return point
}

func upsertBody(t *testing.T, points ...map[string]any) []byte {
	t.Helper()
	b, err := json.Marshal(map[string]any{"points": points})
	if err != nil {
		t.Fatal(err)
	}
	return b
}

func payloadOf(p map[string]any) map[string]any { return p["payload"].(map[string]any) }

const visionPoints = "/qdrant/collections/" + visionTestCollection + "/points?wait=true"

func TestVisionCreateAdmitsWhatQdrantClientSends(t *testing.T) {
	raw, err := os.ReadFile("testdata/vision_qdrant_bodies.json")
	if err != nil {
		t.Fatal(err)
	}
	var recorded struct {
		Cases map[string][]struct {
			Method, Path string
			Body         json.RawMessage
		} `json:"cases"`
	}
	if err := json.Unmarshal(raw, &recorded); err != nil {
		t.Fatal(err)
	}
	quantizations := []string{"none", "int8", "binary"}
	for _, quantization := range quantizations {
		for _, global := range []string{"g0", "g7"} {
			name := "create_" + quantization + "_" + global
			call := recorded.Cases[name]
			if len(call) != 1 || call[0].Method != http.MethodPut {
				t.Fatalf("recording %s missing", name)
			}
			t.Run(name, func(t *testing.T) {
				h := newVisionHarness(t, visionAttempt(quantization))
				if code, body := h.request(t, http.MethodPut, "/qdrant/collections/"+visionTestCollection, call[0].Body); code != 200 {
					t.Fatalf("recorded create refused: %d %s", code, body)
				}
				if !reflect.DeepEqual(h.order, []string{"settings", "qdrant"}) {
					t.Fatalf("settings must be recorded right before the forward: %v", h.order)
				}
				if got := h.snapshots[0]; len(got) != 4 || got["vision_quantization"] != quantization || got["vision_retrieval_id"] != "m@i@p" ||
					got["vision_sparse_mode"] != "sentence_transformers" || got["vision_sparse_model_id"] != "naver/splade-v3-distilbert" {
					t.Fatalf("snapshot = %v", got)
				}
				// The same body under any other quantization differs from the fork's.
				for _, other := range quantizations {
					if other == quantization {
						continue
					}
					o := newVisionHarness(t, visionAttempt(other))
					if code, _ := o.request(t, http.MethodPut, "/qdrant/collections/"+visionTestCollection, call[0].Body); code/100 == 2 {
						t.Fatalf("%s body admitted under quantization %s", name, other)
					}
					if len(o.qdrant.requests) != 0 {
						t.Fatal("refused create reached Qdrant")
					}
				}
			})
		}
	}
	patch := recorded.Cases["sparse_patch"]
	h := newVisionHarness(t, visionAttempt("none"))
	if code, body := h.request(t, http.MethodPatch, "/qdrant/collections/"+visionTestCollection, patch[0].Body); code != 200 {
		t.Fatalf("recorded sparse patch refused: %d %s", code, body)
	}
	for _, read := range recorded.Cases["reads"] {
		if code, _ := h.request(t, read.Method, "/qdrant"+strings.Replace(read.Path, "ragflow_t_k_vision", visionTestCollection, 1), nil); code != 200 {
			t.Fatalf("read %s refused", read.Path)
		}
	}
}

func TestVisionCreateRefusesDeviations(t *testing.T) {
	raw, _ := os.ReadFile("testdata/vision_qdrant_bodies.json")
	var recorded struct {
		Cases map[string][]struct{ Body map[string]any } `json:"cases"`
	}
	_ = json.Unmarshal(raw, &recorded)
	base := func(quantization string) map[string]any {
		var copied map[string]any
		b, _ := json.Marshal(recorded.Cases["create_"+quantization+"_g7"][0].Body)
		_ = json.Unmarshal(b, &copied)
		return copied
	}
	vec := func(m map[string]any, name string) map[string]any {
		return m["vectors"].(map[string]any)[name].(map[string]any)
	}
	cases := map[string]struct {
		quantization string
		mutate       func(m map[string]any)
	}{
		"distance": {"none", func(m map[string]any) { vec(m, "vision_dense")["distance"] = "Dot" }},
		"comparator": {"none", func(m map[string]any) {
			vec(m, "vision_late")["multivector_config"] = map[string]any{"comparator": "other"}
		}},
		"no multivector": {"none", func(m map[string]any) { delete(vec(m, "vision_late"), "multivector_config") }},
		"dense graph":    {"none", func(m map[string]any) { vec(m, "vision_dense")["hnsw_config"] = map[string]any{"m": 16} }},
		"global graph":   {"none", func(m map[string]any) { vec(m, "vision_global")["hnsw_config"] = map[string]any{"m": 0} }},
		"global multivec": {"none", func(m map[string]any) {
			vec(m, "vision_global")["multivector_config"] = map[string]any{"comparator": "max_sim"}
		}},
		"global quantized": {"int8", func(m map[string]any) { vec(m, "vision_global")["on_disk"] = true }},
		"size zero":        {"none", func(m map[string]any) { vec(m, "vision_dense")["size"] = 0 }},
		"size float":       {"none", func(m map[string]any) { vec(m, "vision_late")["size"] = 64.5 }},
		"global size zero": {"none", func(m map[string]any) { vec(m, "vision_global")["size"] = 0 }},
		"missing late":     {"none", func(m map[string]any) { delete(m["vectors"].(map[string]any), "vision_late") }},
		"missing dense":    {"none", func(m map[string]any) { delete(m["vectors"].(map[string]any), "vision_dense") }},
		"text vector":      {"none", func(m map[string]any) { m["vectors"].(map[string]any)["dense"] = vec(m, "vision_dense") }},
		"on_disk quant":    {"int8", func(m map[string]any) { delete(vec(m, "vision_dense"), "on_disk") }},
		"quant always_ram": {"int8", func(m map[string]any) {
			vec(m, "vision_dense")["quantization_config"].(map[string]any)["scalar"].(map[string]any)["always_ram"] = false
		}},
		"quant type": {"int8", func(m map[string]any) {
			vec(m, "vision_late")["quantization_config"].(map[string]any)["scalar"].(map[string]any)["type"] = "uint8"
		}},
		"binary quant": {"binary", func(m map[string]any) {
			vec(m, "vision_late")["quantization_config"] = map[string]any{"binary": map[string]any{"always_ram": false}}
		}},
		"payload on disk": {"none", func(m map[string]any) { m["on_disk_payload"] = false }},
		"no payload flag": {"none", func(m map[string]any) { delete(m, "on_disk_payload") }},
		"extra field":     {"none", func(m map[string]any) { m["hnsw_config"] = map[string]any{"m": 0} }},
		"sparse modifier": {"none", func(m map[string]any) {
			m["sparse_vectors"].(map[string]any)["sparse"].(map[string]any)["modifier"] = "none"
		}},
		"sparse missing": {"none", func(m map[string]any) { delete(m, "sparse_vectors") }},
		"text lexical": {"none", func(m map[string]any) {
			m["sparse_vectors"].(map[string]any)["text_lexical"] = m["sparse_vectors"].(map[string]any)["sparse"]
		}},
		"sparse other name": {"none", func(m map[string]any) {
			m["sparse_vectors"] = map[string]any{"other": m["sparse_vectors"].(map[string]any)["sparse"]}
		}},
	}
	for name, c := range cases {
		t.Run(name, func(t *testing.T) {
			h := newVisionHarness(t, visionAttempt(c.quantization))
			m := base(c.quantization)
			// The unmodified body must pass, so only the mutation can be the cause.
			good, _ := json.Marshal(base(c.quantization))
			if code, body := h.request(t, http.MethodPut, "/qdrant/collections/"+visionTestCollection, good); code != 200 {
				t.Fatalf("baseline refused: %d %s", code, body)
			}
			c.mutate(m)
			bad, _ := json.Marshal(m)
			before := len(h.qdrant.requests)
			if code, _ := h.request(t, http.MethodPut, "/qdrant/collections/"+visionTestCollection, bad); code/100 == 2 {
				t.Fatal("deviating create admitted")
			}
			if len(h.qdrant.requests) != before {
				t.Fatal("refused create reached Qdrant")
			}
		})
	}
}

func TestVisionSparsePatchOnlyTheForksSparse(t *testing.T) {
	h := newVisionHarness(t, visionAttempt("none"))
	sparse := `{"index":{"on_disk":true},"modifier":"idf"}`
	for name, body := range map[string]string{
		"text lexical":  `{"sparse_vectors":{"text_lexical":` + sparse + `}}`,
		"both":          `{"sparse_vectors":{"sparse":` + sparse + `,"text_lexical":` + sparse + `}}`,
		"modifier":      `{"sparse_vectors":{"sparse":{"index":{"on_disk":true},"modifier":"none"}}}`,
		"other keys":    `{"sparse_vectors":{"sparse":` + sparse + `},"hnsw_config":{"m":1}}`,
		"strict mode":   `{"strict_mode_config":{"enabled":true}}`,
		"empty sparse":  `{"sparse_vectors":{"sparse":{}}}`,
		"no sparse key": `{"sparse_vectors":{}}`,
	} {
		if code, _ := h.request(t, http.MethodPatch, "/qdrant/collections/"+visionTestCollection, []byte(body)); code/100 == 2 {
			t.Fatalf("%s admitted", name)
		}
	}
	if len(h.qdrant.requests) != 0 {
		t.Fatal("refused patch reached Qdrant")
	}
}

func TestVisionSettingsGateCreateAndUpsert(t *testing.T) {
	raw, _ := os.ReadFile("testdata/vision_qdrant_bodies.json")
	var recorded struct {
		Cases map[string][]struct{ Body json.RawMessage }
	}
	_ = json.Unmarshal(raw, &recorded)
	create := recorded.Cases["create_none_g0"][0].Body
	page1, _, _, _ := unitHashes("doc1")

	t.Run("absent callback refuses", func(t *testing.T) {
		h := newVisionHarness(t, visionAttempt("none"))
		h.gateway.VisionSettings = nil
		h.putImage(t, page1)
		if code, _ := h.request(t, http.MethodPut, "/qdrant/collections/"+visionTestCollection, create); code/100 == 2 {
			t.Fatal("create admitted without settings callback")
		}
		if code, _ := h.request(t, http.MethodPut, visionPoints, upsertBody(t, visionPoint(page1, nil))); code/100 == 2 {
			t.Fatal("upsert admitted without settings callback")
		}
		if len(h.qdrant.requests) != 0 || len(h.gateway.VisionUpserted()) != 0 {
			t.Fatal("refused requests reached Qdrant or the journal")
		}
	})
	t.Run("error refuses and nothing is forwarded or journalled", func(t *testing.T) {
		h := newVisionHarness(t, visionAttempt("none"))
		h.settErr = Verdict(errors.New("settings differ"))
		h.putImage(t, page1)
		if code, body := h.request(t, http.MethodPut, "/qdrant/collections/"+visionTestCollection, create); code/100 == 2 || !strings.Contains(body, "settings differ") {
			t.Fatalf("create = %d %s", code, body)
		}
		if code, _ := h.request(t, http.MethodPut, visionPoints, upsertBody(t, visionPoint(page1, nil))); code/100 == 2 {
			t.Fatal("upsert admitted despite a settings error")
		}
		if len(h.qdrant.requests) != 0 || len(h.gateway.VisionUpserted()) != 0 {
			t.Fatal("refused requests reached Qdrant or the journal")
		}
	})
	t.Run("checked before every upsert", func(t *testing.T) {
		h := newVisionHarness(t, visionAttempt("none"))
		h.putImage(t, page1)
		for i := 0; i < 2; i++ {
			if code, body := h.request(t, http.MethodPut, visionPoints, upsertBody(t, visionPoint(page1, nil))); code != 200 {
				t.Fatalf("upsert = %d %s", code, body)
			}
		}
		if !reflect.DeepEqual(h.order, []string{"settings", "qdrant", "settings", "qdrant"}) {
			t.Fatalf("order = %v", h.order)
		}
	})
	t.Run("text upserts never ask for vision settings", func(t *testing.T) {
		h := newVisionHarness(t, visionAttempt("none"))
		if code, _ := h.request(t, http.MethodPut, "/qdrant/collections/"+testCollection+"/points", []byte(upsertFor(t, "c1", "kb1", "doc1", "1"))); code != 200 {
			t.Fatalf("text upsert = %d", code)
		}
		if len(h.snapshots) != 0 {
			t.Fatal("text upsert consulted vision settings")
		}
	})
}

func TestVisionCollectionRouting(t *testing.T) {
	raw, _ := os.ReadFile("testdata/vision_qdrant_bodies.json")
	var recorded struct {
		Cases map[string][]struct{ Body json.RawMessage }
	}
	_ = json.Unmarshal(raw, &recorded)
	visionCreate := recorded.Cases["create_none_g0"][0].Body
	textCreate := `{"vectors":{"dense":{"size":2048,"distance":"Cosine"}},"sparse_vectors":{"sparse":{"index":{"on_disk":true},"modifier":"idf"},"text_lexical":{"index":{"on_disk":true},"modifier":"idf"}},"on_disk_payload":true}`
	h := newVisionHarness(t, visionAttempt("none"))
	page1, _, _, _ := unitHashes("doc1")
	h.putImage(t, page1)
	good := upsertBody(t, visionPoint(page1, nil))
	for name, c := range map[string][3]string{
		"legacy vision get":      {http.MethodGet, "/qdrant/collections/" + legacyVision, ""},
		"other kb vision get":    {http.MethodGet, "/qdrant/collections/ragflow_tenant1_kb2_vision", ""},
		"other tenant vision":    {http.MethodGet, "/qdrant/collections/ragflow_tenant2_kb1_vision/exists", ""},
		"legacy vision upsert":   {http.MethodPut, "/qdrant/collections/" + legacyVision + "/points", string(good)},
		"legacy vision create":   {http.MethodPut, "/qdrant/collections/" + legacyVision, string(visionCreate)},
		"legacy vision delete":   {http.MethodPost, "/qdrant/collections/" + legacyVision + "/points/delete", `{"points":[1]}`},
		"vision create on text":  {http.MethodPut, "/qdrant/collections/" + testCollection, string(visionCreate)},
		"text create on vision":  {http.MethodPut, "/qdrant/collections/" + visionTestCollection, textCreate},
		"vision upsert on text":  {http.MethodPut, "/qdrant/collections/" + testCollection + "/points", string(good)},
		"text index on vision":   {http.MethodPut, "/qdrant/collections/" + visionTestCollection + "/index", `{"field_name":"text_lexical_generation_kwd","field_schema":"keyword"}`},
		"text vector on vision":  {http.MethodPut, "/qdrant/collections/" + visionTestCollection + "/vectors/text_lexical", `{"sparse":{"modifier":"idf"}}`},
		"text upsert on vision":  {http.MethodPut, "/qdrant/collections/" + visionTestCollection + "/points", upsertFor(t, "c1", "kb1", "doc1", "1")},
		"vision set payload":     {http.MethodPost, "/qdrant/collections/" + visionTestCollection + "/points/payload", `{}`},
		"vision drop collection": {http.MethodDelete, "/qdrant/collections/" + visionTestCollection, ""},
	} {
		t.Run(name, func(t *testing.T) {
			if code, _ := h.request(t, c[0], c[1], []byte(c[2])); code/100 == 2 {
				t.Fatalf("admitted %s %s", c[0], c[1])
			}
		})
	}
	if len(h.qdrant.requests) != 0 {
		t.Fatalf("refused requests reached Qdrant: %+v", h.qdrant.requests)
	}
	for _, read := range []struct{ method, path string }{
		{http.MethodGet, "/collections/" + visionTestCollection + "/exists"},
		{http.MethodGet, "/collections/" + visionTestCollection},
		{http.MethodPost, "/collections/" + visionTestCollection + "/points/count"},
		{http.MethodPost, "/collections/" + visionTestCollection + "/points/scroll"},
	} {
		if code, _ := h.request(t, read.method, "/qdrant"+read.path, []byte(`{}`)); code != 200 {
			t.Fatalf("read %s refused: %d", read.path, code)
		}
	}
	// Without a vision collection the attempt admits no vision collection at all.
	plain := newHarness(t, true)
	if code := plain.do(t, http.MethodGet, "/qdrant/collections/"+visionTestCollection, ""); code/100 == 2 {
		t.Fatal("vision collection admitted by a text-only attempt")
	}
}

func TestVisionUpsertChecks(t *testing.T) {
	page1, page2, region1, structural2 := unitHashes("doc1")
	foreignPage := visionUnitHash("vision::other::1")
	h := newVisionHarness(t, visionAttempt("none"))
	h.putImage(t, page1)
	h.putImage(t, page2)
	h.putImage(t, structural2)
	// An image put for a different key does not stand in for the unit's.
	type mod = func(p map[string]any)
	bad := map[string]struct {
		unit   string
		mutate mod
	}{
		"unit outside the range":                   {foreignPage, func(p map[string]any) { payloadOf(p)["id"] = foreignPage; p["id"] = visionStorageID(foreignPage) }},
		"storage id of another unit":               {page1, func(p map[string]any) { p["id"] = visionStorageID(page2) }},
		"payload id of another unit":               {page1, func(p map[string]any) { payloadOf(p)["id"] = page2 }},
		"payload id missing":                       {page1, func(p map[string]any) { delete(payloadOf(p), "id") }},
		"payload id empty":                         {page1, func(p map[string]any) { payloadOf(p)["id"] = "" }},
		"chunk id as point":                        {page1, func(p map[string]any) { p["id"] = visionStorageID("c1"); payloadOf(p)["id"] = "c1" }},
		"foreign dataset":                          {page1, func(p map[string]any) { payloadOf(p)["kb_id"] = "kb2" }},
		"foreign document":                         {page1, func(p map[string]any) { payloadOf(p)["doc_id"] = "doc2" }},
		"available 0":                              {page1, func(p map[string]any) { payloadOf(p)["available_int"] = 0 }},
		"available missing":                        {page1, func(p map[string]any) { delete(payloadOf(p), "available_int") }},
		"page below range":                         {page1, func(p map[string]any) { payloadOf(p)["page_num_int"] = []any{0} }},
		"page above range":                         {page1, func(p map[string]any) { payloadOf(p)["page_num_int"] = []any{4} }},
		"page of another unit":                     {page1, func(p map[string]any) { payloadOf(p)["page_num_int"] = []any{2} }},
		"two pages":                                {page1, func(p map[string]any) { payloadOf(p)["page_num_int"] = []any{1, 2} }},
		"page not a list":                          {page1, func(p map[string]any) { payloadOf(p)["page_num_int"] = 1 }},
		"page is a string":                         {page1, func(p map[string]any) { payloadOf(p)["page_num_int"] = []any{"1"} }},
		"region page above range":                  {region1, func(p map[string]any) { payloadOf(p)["page_num_int"] = []any{9} }},
		"region page zero":                         {region1, func(p map[string]any) { payloadOf(p)["page_num_int"] = []any{0} }},
		"region page past the range":               {region1, func(p map[string]any) { payloadOf(p)["page_num_int"] = []any{4} }},
		"structural page past range":               {structural2, func(p map[string]any) { payloadOf(p)["page_num_int"] = []any{4} }},
		"source chunk foreign":                     {page1, func(p map[string]any) { payloadOf(p)[visionSourceField] = []any{"c1", "zz"} }},
		"source chunks not a list":                 {page1, func(p map[string]any) { payloadOf(p)[visionSourceField] = "c1" }},
		"source chunk number":                      {page1, func(p map[string]any) { payloadOf(p)[visionSourceField] = []any{1} }},
		"page scope region":                        {page1, func(p map[string]any) { payloadOf(p)[visionScopeField] = "region" }},
		"structural scope page":                    {structural2, func(p map[string]any) { payloadOf(p)[visionScopeField] = "page" }},
		"region scope page":                        {region1, func(p map[string]any) { payloadOf(p)[visionScopeField] = "page" }},
		"scope missing":                            {page1, func(p map[string]any) { delete(payloadOf(p), visionScopeField) }},
		"foreign vector name":                      {page1, func(p map[string]any) { p["vector"].(map[string]any)["dense"] = []any{0.1} }},
		"text lexical vector":                      {page1, func(p map[string]any) { p["vector"].(map[string]any)["text_lexical"] = map[string]any{} }},
		"missing late vector":                      {page1, func(p map[string]any) { delete(p["vector"].(map[string]any), "vision_late") }},
		"missing dense vector":                     {page1, func(p map[string]any) { delete(p["vector"].(map[string]any), "vision_dense") }},
		"vector not an object":                     {page1, func(p map[string]any) { p["vector"] = []any{0.1} }},
		"page image of another unit":               {page1, func(p map[string]any) { payloadOf(p)["img_id"] = "kb1-" + page2 }},
		"page image of another kb":                 {page1, func(p map[string]any) { payloadOf(p)["img_id"] = "kb2-" + page1 }},
		"page image arbitrary":                     {page1, func(p map[string]any) { payloadOf(p)["img_id"] = "kb1-canon1" }},
		"page display image":                       {page1, func(p map[string]any) { payloadOf(p)["display_img_id"] = "kb1-canon1" }},
		"structural image arbitrary":               {structural2, func(p map[string]any) { payloadOf(p)["img_id"] = "kb1-canon1" }},
		"structural without image":                 {structural2, func(p map[string]any) { delete(payloadOf(p), "img_id") }},
		"structural display image":                 {structural2, func(p map[string]any) { payloadOf(p)["display_img_id"] = "kb1-disp1" }},
		"region image of the chunk's neighbour":    {region1, func(p map[string]any) { payloadOf(p)["img_id"] = "kb1-" + region1 }},
		"region image empty":                       {region1, func(p map[string]any) { payloadOf(p)["img_id"] = "" }},
		"region image missing":                     {region1, func(p map[string]any) { delete(payloadOf(p), "img_id") }},
		"region display image":                     {region1, func(p map[string]any) { payloadOf(p)["display_img_id"] = "kb1-other" }},
		"region source other chunk":                {region1, func(p map[string]any) { payloadOf(p)[visionSourceField] = []any{"c2"} }},
		"region two sources":                       {region1, func(p map[string]any) { payloadOf(p)[visionSourceField] = []any{"c1", "c2"} }},
		"region chunk id field":                    {region1, func(p map[string]any) { payloadOf(p)[visionRegionField] = "c2" }},
		"structural page forged":                   {structural2, func(p map[string]any) { payloadOf(p)["page_num_int"] = []any{1} }},
		"structural page in range but not its own": {structural2, func(p map[string]any) { payloadOf(p)["page_num_int"] = []any{3} }},
		"structural foreign chunk":                 {structural2, func(p map[string]any) { payloadOf(p)[visionSourceField] = []any{"c1"} }},
		"structural two chunks":                    {structural2, func(p map[string]any) { payloadOf(p)[visionSourceField] = []any{"c2", "c1"} }},
		"structural no chunk":                      {structural2, func(p map[string]any) { delete(payloadOf(p), visionSourceField) }},
		"structural region chunk id other block":   {structural2, func(p map[string]any) { payloadOf(p)[visionRegionField] = "c2::b2::2" }},
		"structural region chunk id other page":    {structural2, func(p map[string]any) { payloadOf(p)[visionRegionField] = "c2::b1::1" }},
		"structural region chunk id bare chunk":    {structural2, func(p map[string]any) { payloadOf(p)[visionRegionField] = "c2" }},
		"structural region chunk id missing":       {structural2, func(p map[string]any) { delete(payloadOf(p), visionRegionField) }},
		"structural out of range page": {structuralOutOfRange(), func(p map[string]any) {
			payloadOf(p)["page_num_int"] = []any{7}
			payloadOf(p)[visionRegionField] = "c2::b1::7"
		}},
		"structural out of range forged in range": {structuralOutOfRange(), func(p map[string]any) {
			payloadOf(p)["page_num_int"] = []any{1}
			payloadOf(p)[visionSourceField] = []any{"c1"}
			payloadOf(p)[visionRegionField] = "c2::b1::7"
		}},
		"region page of another chunk's page": {region1, func(p map[string]any) { payloadOf(p)["page_num_int"] = []any{2} }},
		"point extra key":                     {page1, func(p map[string]any) { p["shard_key"] = "x" }},
		"point without payload":               {page1, func(p map[string]any) { delete(p, "payload") }},
	}
	for name, c := range bad {
		t.Run("refuses "+name, func(t *testing.T) {
			before := len(h.qdrant.requests)
			if code, body := h.request(t, http.MethodPut, visionPoints, upsertBody(t, visionPoint(c.unit, c.mutate))); code/100 == 2 {
				t.Fatalf("admitted: %s", body)
			}
			if len(h.qdrant.requests) != before {
				t.Fatal("refused upsert reached Qdrant")
			}
		})
	}
	for _, unit := range []string{page1, page2, region1, structural2} {
		t.Run("admits "+unit, func(t *testing.T) {
			if code, body := h.request(t, http.MethodPut, visionPoints, upsertBody(t, visionPoint(unit, nil))); code != 200 {
				t.Fatalf("valid unit refused: %d %s", code, body)
			}
		})
	}
	// Fork invariant 208 (task_executor.py _attach_page_frame, _load_structural_region_vision_units): a page
	// point records its vision_frame, a structural crop its vision_crop_v marker.
	inv208 := map[string]struct {
		unit   string
		mutate mod
	}{
		"page point with its vision_frame": {page1, func(p map[string]any) {
			payloadOf(p)["vision_frame"] = map[string]any{"v": 1, "image_id": "kb1-" + page1, "scale": 2.0,
				"render": []any{1224, 1584}, "rotate": 0, "crop": []any{10, 12, 1214, 1570}, "pad": []any{0, 0}}
		}},
		"structural point with vision_crop_v": {structural2, func(p map[string]any) { payloadOf(p)["vision_crop_v"] = 1 }},
	}
	for name, c := range inv208 {
		t.Run("admits "+name, func(t *testing.T) {
			if code, body := h.request(t, http.MethodPut, visionPoints, upsertBody(t, visionPoint(c.unit, c.mutate))); code != 200 {
				t.Fatalf("inv-208 point refused: %d %s", code, body)
			}
		})
	}
	t.Run("region unit of a chunk without a canonical image", func(t *testing.T) {
		regionC2 := visionUnitHash("vision::doc1::region::c2")
		p := visionPoint(region1, func(p map[string]any) {
			p["id"] = visionStorageID(regionC2)
			payloadOf(p)["id"] = regionC2
			payloadOf(p)[visionSourceField] = []any{"c2"}
			payloadOf(p)[visionRegionField] = "c2"
			payloadOf(p)["img_id"] = ""
			delete(payloadOf(p), "display_img_id")
		})
		if code, _ := h.request(t, http.MethodPut, visionPoints, upsertBody(t, p)); code/100 == 2 {
			t.Fatal("region unit without a canonical image admitted")
		}
	})
	t.Run("region unit on the last page of the range but not its chunk's page", func(t *testing.T) {
		last := visionPoint(region1, func(p map[string]any) { payloadOf(p)["page_num_int"] = []any{3} })
		if code, _ := h.request(t, http.MethodPut, visionPoints, upsertBody(t, last)); code/100 == 2 {
			t.Fatal("region unit on a page other than its chunk's admitted")
		}
	})
	t.Run("admits an optional global vector and a page without a rendered image", func(t *testing.T) {
		withGlobal := visionPoint(page1, func(p map[string]any) { p["vector"].(map[string]any)["vision_global"] = []any{0.1, 0.2} })
		if code, body := h.request(t, http.MethodPut, visionPoints, upsertBody(t, withGlobal)); code != 200 {
			t.Fatalf("global vector refused: %d %s", code, body)
		}
		noImage := visionPoint(page2, func(p map[string]any) { delete(payloadOf(p), "img_id") })
		if code, body := h.request(t, http.MethodPut, visionPoints, upsertBody(t, noImage)); code != 200 {
			t.Fatalf("page without image refused: %d %s", code, body)
		}
	})
	t.Run("four points per request", func(t *testing.T) {
		four := upsertBody(t, visionPoint(page1, nil), visionPoint(page2, nil), visionPoint(region1, nil), visionPoint(structural2, nil))
		if code, body := h.request(t, http.MethodPut, visionPoints, four); code != 200 {
			t.Fatalf("four points refused: %d %s", code, body)
		}
		five := upsertBody(t, visionPoint(page1, nil), visionPoint(page2, nil), visionPoint(region1, nil), visionPoint(structural2, nil), visionPoint(page1, nil))
		before := len(h.qdrant.requests)
		if code, _ := h.request(t, http.MethodPut, visionPoints, five); code/100 == 2 || len(h.qdrant.requests) != before {
			t.Fatal("five points admitted")
		}
		if code, _ := h.request(t, http.MethodPut, visionPoints, upsertBody(t, visionPoint(page1, nil), visionPoint(page2, func(p map[string]any) { payloadOf(p)["kb_id"] = "kb2" }))); code/100 == 2 {
			t.Fatal("one bad point must refuse the whole request")
		}
	})
	t.Run("page and structural images need a put of this attempt", func(t *testing.T) {
		fresh := newVisionHarness(t, visionAttempt("none"))
		for _, unit := range []string{page1, structural2} {
			if code, _ := fresh.request(t, http.MethodPut, visionPoints, upsertBody(t, visionPoint(unit, nil))); code/100 == 2 {
				t.Fatalf("unit %s admitted before its image was put", unit)
			}
		}
		fresh.putErr = errors.New("store down")
		if code, _ := fresh.request(t, http.MethodPost, "/objects/put?bucket=kb1&key="+page1, jpegBytes); code/100 == 2 {
			t.Fatal("failed put reported success")
		}
		if code, _ := fresh.request(t, http.MethodPut, visionPoints, upsertBody(t, visionPoint(page1, nil))); code/100 == 2 {
			t.Fatal("unit admitted after a failed put")
		}
		// Region units never need a put.
		fresh.putErr = nil
		if code, body := fresh.request(t, http.MethodPut, visionPoints, upsertBody(t, visionPoint(region1, nil))); code != 200 {
			t.Fatalf("region unit refused without a put: %d %s", code, body)
		}
	})
}

// TestVisionUpsertCarriesDisabledDocumentAvailability pins F-V-1
// (task_executor.py run_vision_sidecar): a document disabled when its vision
// points are written has them stored with available_int 0, an enabled one
// with 1; the other value is refused before Qdrant.
func TestVisionUpsertCarriesDisabledDocumentAvailability(t *testing.T) {
	page1, _, _, _ := unitHashes("doc1")
	for _, enabled := range []bool{false, true} {
		attempt := visionAttempt("none")
		attempt.DocEnabled = enabled
		admitted, refused := 0, 1
		if enabled {
			admitted, refused = 1, 0
		}
		h := newVisionHarness(t, attempt)
		h.putImage(t, page1)
		wrong := visionPoint(page1, func(p map[string]any) { payloadOf(p)["available_int"] = refused })
		if code, _ := h.request(t, http.MethodPut, visionPoints, upsertBody(t, wrong)); code/100 == 2 {
			t.Fatalf("enabled %v: available_int %d admitted", enabled, refused)
		}
		if len(h.qdrant.requests) != 0 {
			t.Fatalf("enabled %v: the refused upsert reached Qdrant", enabled)
		}
		right := visionPoint(page1, func(p map[string]any) { payloadOf(p)["available_int"] = admitted })
		if code, body := h.request(t, http.MethodPut, visionPoints, upsertBody(t, right)); code != 200 {
			t.Fatalf("enabled %v: available_int %d refused: %d %s", enabled, admitted, code, body)
		}
	}
}

// TestVisionFilterIndexes pins inv-200 on the vision collection
// (qdrant_conn.py VISION_FILTER_INDEX_FIELDS, ensure_filter_indexes): each
// filter index with its schema is admitted; another schema, a text-only
// field and the text marker are refused before Qdrant.
func TestVisionFilterIndexes(t *testing.T) {
	index := "/qdrant/collections/" + visionTestCollection + "/index?wait=true"
	h := newVisionHarness(t, visionAttempt("none"))
	for field, schema := range visionFilterIndexes {
		if code, body := h.request(t, http.MethodPut, index, []byte(fmt.Sprintf(`{"field_name":%q,"field_schema":%q}`, field, schema))); code != 200 {
			t.Errorf("%s %s refused: %d %s", field, schema, code, body)
		}
	}
	if len(h.qdrant.requests) != len(visionFilterIndexes) {
		t.Fatalf("forwarded %d of %d", len(h.qdrant.requests), len(visionFilterIndexes))
	}
	if len(visionFilterIndexes) != 6 {
		t.Fatalf("vision filter indexes = %v; the fork has 6", visionFilterIndexes)
	}
	for name, body := range map[string]string{
		"kb_id as integer":                 `{"field_name":"kb_id","field_schema":"integer"}`,
		"available_int as keyword":         `{"field_name":"available_int","field_schema":"keyword"}`,
		"vision_context_only_b as keyword": `{"field_name":"vision_context_only_b","field_schema":"keyword"}`,
		"a text-only field":                `{"field_name":"compile_kwd","field_schema":"keyword"}`,
		"an unknown field":                 `{"field_name":"tenant_id","field_schema":"keyword"}`,
		"an extra key":                     `{"field_name":"kb_id","field_schema":"keyword","x":1}`,
	} {
		if code, _ := h.request(t, http.MethodPut, index, []byte(body)); code/100 == 2 {
			t.Errorf("%s admitted", name)
		}
	}
	if len(h.qdrant.requests) != len(visionFilterIndexes) {
		t.Fatalf("a refused index reached Qdrant")
	}
}

func TestVisionDeleteOnlyJournalled(t *testing.T) {
	page1, page2, _, _ := unitHashes("doc1")
	h := newVisionHarness(t, visionAttempt("none"))
	h.putImage(t, page1)
	if code, _ := h.request(t, http.MethodPut, visionPoints, upsertBody(t, visionPoint(page1, nil))); code != 200 {
		t.Fatal("upsert refused")
	}
	if code, _ := h.request(t, http.MethodPut, "/qdrant/collections/"+testCollection+"/points", []byte(upsertFor(t, "c1", "kb1", "doc1", "1"))); code != 200 {
		t.Fatal("text upsert refused")
	}
	del := func(collection, id string) int {
		code, _ := h.request(t, http.MethodPost, "/qdrant/collections/"+collection+"/points/delete?wait=true", []byte(fmt.Sprintf(`{"points":[%q]}`, id)))
		return code
	}
	if code := del(visionTestCollection, visionStorageID(page1)); code != 200 {
		t.Fatalf("journalled vision delete = %d", code)
	}
	if code := del(visionTestCollection, visionStorageID(page2)); code/100 == 2 {
		t.Fatal("delete of an unjournalled unit admitted")
	}
	if code := del(visionTestCollection, storage(t, "c1")); code/100 == 2 {
		t.Fatal("delete of a text id in the vision collection admitted")
	}
	if code := del(testCollection, visionStorageID(page1)); code/100 == 2 {
		t.Fatal("delete of a vision id in the text collection admitted")
	}
	if code := del(testCollection, storage(t, "c1")); code != 200 {
		t.Fatalf("journalled text delete = %d", code)
	}
}

func TestVisionObjectPut(t *testing.T) {
	page1, _, region1, structural2 := unitHashes("doc1")
	h := newVisionHarness(t, visionAttempt("none"))
	put := func(query string, body []byte) int {
		code, _ := h.request(t, http.MethodPost, "/objects/put?"+query, body)
		return code
	}
	var journalledBeforePut bool
	h.gateway.PutObject = func(_ context.Context, bucket, key string, body []byte) error {
		h.gateway.mu.Lock()
		_, journalledBeforePut = h.gateway.putJournal[[2]string{bucket, key}]
		h.gateway.mu.Unlock()
		h.puts = append(h.puts, bucket+"/"+key)
		return nil
	}
	code, body := h.request(t, http.MethodPost, "/objects/put?bucket=kb1&key="+page1, jpegBytes)
	if code != 200 || !journalledBeforePut {
		t.Fatalf("put = %d %s journalledBeforePut=%v", code, body, journalledBeforePut)
	}
	var reply map[string]string
	if err := json.Unmarshal([]byte(body), &reply); err != nil || reply["bucket"] != "kb1" || reply["key"] != page1 || len(reply) != 2 {
		t.Fatalf("reply = %s", body)
	}
	if put("bucket=kb1&key="+structuralOutOfRange(), jpegBytes) == 200 {
		t.Fatal("structural unit of a page outside the range put")
	}
	if put("bucket=kb1&key="+structural2, jpegBytes) != 200 {
		t.Fatal("structural unit put refused")
	}
	if put("bucket=kb1&key="+page1, jpegBytes) != 200 {
		t.Fatal("a repeated put of the same key must be admitted")
	}
	before := len(h.puts)
	for name, c := range map[string]struct {
		query string
		body  []byte
	}{
		"other bucket":       {"bucket=kb2&key=" + page1, jpegBytes},
		"region unit":        {"bucket=kb1&key=" + region1, jpegBytes},
		"chunk id key":       {"bucket=kb1&key=c1", jpegBytes},
		"canonical object":   {"bucket=kb1&key=canon1", jpegBytes},
		"foreign unit":       {"bucket=kb1&key=" + visionUnitHash("vision::other::1"), jpegBytes},
		"png":                {"bucket=kb1&key=" + page1, []byte("\x89PNG\r\n\x1a\n")},
		"empty":              {"bucket=kb1&key=" + page1, nil},
		"two bytes":          {"bucket=kb1&key=" + page1, []byte{0xff, 0xd8}},
		"jpeg magic shifted": {"bucket=kb1&key=" + page1, append([]byte{0}, jpegBytes...)},
		"no key":             {"bucket=kb1", jpegBytes},
		"no bucket":          {"key=" + page1, jpegBytes},
		"empty key":          {"bucket=kb1&key=", jpegBytes},
		"extra parameter":    {"bucket=kb1&key=" + page1 + "&x=1", jpegBytes},
		"duplicate key":      {"bucket=kb1&key=" + page1 + "&key=" + structural2, jpegBytes},
		"duplicate bucket":   {"bucket=kb1&bucket=kb2&key=" + page1, jpegBytes},
	} {
		if put(c.query, c.body) == 200 {
			t.Fatalf("%s admitted", name)
		}
	}
	if len(h.puts) != before {
		t.Fatalf("refused puts reached the store: %v", h.puts)
	}
	if code, _ := h.request(t, http.MethodGet, "/objects/put?bucket=kb1&key="+page1, jpegBytes); code == 200 {
		t.Fatal("GET on /objects/put admitted")
	}
	// The cap: exactly the cap passes, one byte more is refused before the store.
	big := make([]byte, MaxObjectBytes)
	copy(big, jpegBytes)
	if code := put("bucket=kb1&key="+page1, big); code != 200 {
		t.Fatalf("object at the cap = %d", code)
	}
	before = len(h.puts)
	if code := put("bucket=kb1&key="+page1, append(big, 0)); code != http.StatusRequestEntityTooLarge || len(h.puts) != before {
		t.Fatalf("object over the cap = %d", code)
	}
}

func TestVisionObjectPutNeedsCoordinatorAndLiveAttempt(t *testing.T) {
	page1, _, _, _ := unitHashes("doc1")
	h := newVisionHarness(t, visionAttempt("none"))
	h.gateway.PutObject = nil
	if code, _ := h.request(t, http.MethodPost, "/objects/put?bucket=kb1&key="+page1, jpegBytes); code/100 == 2 {
		t.Fatal("put admitted without a PutObject callback")
	}
	h = newVisionHarness(t, visionAttempt("none"))
	h.canceled = true
	if code, _ := h.request(t, http.MethodPost, "/objects/put?bucket=kb1&key="+page1, jpegBytes); code != http.StatusConflict || len(h.puts) != 0 {
		t.Fatalf("put on a cancelled attempt = %d", code)
	}
	h = newVisionHarness(t, visionAttempt("none"))
	if err := h.gateway.Stop(context.Background()); err != nil {
		t.Fatal(err)
	}
	if code, _ := h.request(t, http.MethodPost, "/objects/put?bucket=kb1&key="+page1, jpegBytes); code != http.StatusConflict || len(h.puts) != 0 {
		t.Fatalf("put after Stop = %d", code)
	}
	// A text-only attempt has no image units.
	plain := newHarness(t, true)
	plain.gateway.PutObject = func(context.Context, string, string, []byte) error { t.Fatal("store reached"); return nil }
	if code, _ := plain.request(t, http.MethodPost, "/objects/put?bucket=kb1&key="+page1, jpegBytes); code/100 == 2 {
		t.Fatal("put admitted by a text-only attempt")
	}
}

func TestVisionObjectPutIsJournalledEvenWhenTheStoreFails(t *testing.T) {
	page1, _, _, _ := unitHashes("doc1")
	h := newVisionHarness(t, visionAttempt("none"))
	h.putErr = errors.New("store down")
	if code, _ := h.request(t, http.MethodPost, "/objects/put?bucket=kb1&key="+page1, jpegBytes); code/100 == 2 {
		t.Fatal("failed put reported success")
	}
	if err := h.gateway.Stop(context.Background()); err != nil {
		t.Fatal(err)
	}
	if err := h.gateway.Compensate(context.Background()); err != nil {
		t.Fatal(err)
	}
	if !contains(h.removed, "kb1/"+page1) {
		t.Fatalf("a put that may have stored the object was not compensated: %v", h.removed)
	}
}

func contains(list []string, s string) bool {
	for _, item := range list {
		if item == s {
			return true
		}
	}
	return false
}

func TestVisionObjectGet(t *testing.T) {
	h := newVisionHarness(t, visionAttempt("none"))
	code, body := h.request(t, http.MethodGet, "/objects/get?bucket=kb1&key=canon1", nil)
	if code != 200 || body != "bytes:kb1/canon1" {
		t.Fatalf("get = %d %q", code, body)
	}
	h.canceled = true
	if code, _ := h.request(t, http.MethodGet, "/objects/get?bucket=kb1&key=canon1", nil); code != 200 {
		t.Fatal("reads must stay open after cancellation")
	}
	h.canceled = false
	page1, _, _, _ := unitHashes("doc1")
	for name, query := range map[string]string{
		"object outside the set": "bucket=kb1&key=other",
		"other bucket":           "bucket=kb2&key=canon1",
		"unit key":               "bucket=kb1&key=" + page1,
		"no key":                 "bucket=kb1",
		"extra":                  "bucket=kb1&key=canon1&x=1",
		"duplicate key":          "bucket=kb1&key=canon1&key=other",
	} {
		if code, _ := h.request(t, http.MethodGet, "/objects/get?"+query, nil); code == 200 {
			t.Fatalf("%s admitted", name)
		}
	}
	if code, _ := h.request(t, http.MethodPost, "/objects/get?bucket=kb1&key=canon1", nil); code == 200 {
		t.Fatal("POST on /objects/get admitted")
	}
	// The delete-on-rollback set is not the read set.
	only := visionAttempt("none")
	only.ObjectKeys = nil
	o := newVisionHarness(t, only)
	if code, _ := o.request(t, http.MethodGet, "/objects/get?bucket=kb1&key=canon1", nil); code == 200 {
		t.Fatal("Objects must not be readable")
	}
	h.gateway.GetObject = nil
	if code, _ := h.request(t, http.MethodGet, "/objects/get?bucket=kb1&key=canon1", nil); code == 200 {
		t.Fatal("get admitted without a GetObject callback")
	}
	h = newVisionHarness(t, visionAttempt("none"))
	h.gateway.GetObject = func(context.Context, string, string) ([]byte, error) { return nil, errors.New("gone") }
	if code, _ := h.request(t, http.MethodGet, "/objects/get?bucket=kb1&key=canon1", nil); code/100 == 2 {
		t.Fatal("a failed read reported success")
	}
	h.gateway.GetObject = func(context.Context, string, string) ([]byte, error) { return make([]byte, MaxObjectBytes+1), nil }
	if code, _ := h.request(t, http.MethodGet, "/objects/get?bucket=kb1&key=canon1", nil); code/100 == 2 {
		t.Fatal("an object over the cap was served")
	}
}

func TestVisionCompensateSpansBothCollectionsAndObjects(t *testing.T) {
	page1, _, region1, structural2 := unitHashes("doc1")
	h := newVisionHarness(t, visionAttempt("none"))
	h.putImage(t, page1)
	h.putImage(t, structural2)
	if code, _ := h.request(t, http.MethodPut, visionPoints, upsertBody(t, visionPoint(page1, nil), visionPoint(region1, nil))); code != 200 {
		t.Fatal("vision upsert refused")
	}
	if code, _ := h.request(t, http.MethodPut, "/qdrant/collections/"+testCollection+"/points", []byte(upsertFor(t, "c1", "kb1", "doc1", "1"))); code != 200 {
		t.Fatal("text upsert refused")
	}
	if err := h.gateway.Stop(context.Background()); err != nil {
		t.Fatal(err)
	}
	h.qdrant.requests = nil
	if err := h.gateway.Compensate(context.Background()); err != nil {
		t.Fatal(err)
	}
	deletes := map[string]string{}
	for _, r := range h.qdrant.requests {
		deletes[r.Path] = r.Body
	}
	text, vision := deletes["/collections/"+testCollection+"/points/delete"], deletes["/collections/"+visionTestCollection+"/points/delete"]
	if len(deletes) != 2 || !strings.Contains(text, storage(t, "c1")) || strings.Contains(text, visionStorageID(page1)) {
		t.Fatalf("text compensation = %v", deletes)
	}
	var body struct{ Points []string }
	_ = json.Unmarshal([]byte(vision), &body)
	sort.Strings(body.Points)
	want := []string{visionStorageID(page1), visionStorageID(region1)}
	sort.Strings(want)
	if !reflect.DeepEqual(body.Points, want) {
		t.Fatalf("vision compensation = %v, want %v", body.Points, want)
	}
	sort.Strings(h.removed)
	// Only objects put through /objects/put; the canonical rollback object
	// (kb1/canon1) stays, because a retried attempt reads it again.
	wantObjects := []string{"kb1/" + page1, "kb1/" + structural2}
	sort.Strings(wantObjects)
	if !reflect.DeepEqual(h.removed, wantObjects) {
		t.Fatalf("removed objects = %v, want %v", h.removed, wantObjects)
	}
	// A second compensation repeats the same removals (the journal only grows).
	if err := h.gateway.Compensate(context.Background()); err != nil {
		t.Fatal(err)
	}
}

func TestVisionCompensateReportsFailures(t *testing.T) {
	page1, _, _, _ := unitHashes("doc1")
	h := newVisionHarness(t, visionAttempt("none"))
	h.putImage(t, page1)
	if code, _ := h.request(t, http.MethodPut, visionPoints, upsertBody(t, visionPoint(page1, nil))); code != 200 {
		t.Fatal("upsert refused")
	}
	failing := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { http.Error(w, "no", 500) }))
	t.Cleanup(failing.Close)
	h.gateway.qdrantURL, _ = h.gateway.qdrantURL.Parse(failing.URL)
	if err := h.gateway.Compensate(context.Background()); err == nil {
		t.Fatal("a failed vision delete was not reported")
	}
	h.gateway.remove = func(context.Context, string, string) error { return errors.New("store down") }
	h.gateway.qdrantURL, _ = h.gateway.qdrantURL.Parse(failing.URL)
	if err := h.gateway.Compensate(context.Background()); err == nil || !strings.Contains(err.Error(), "object delete") {
		t.Fatalf("a failed object delete was not reported: %v", err)
	}
}

func TestVisionUnitsAreWhatGoComputed(t *testing.T) {
	h := newVisionHarness(t, visionAttempt("none"))
	chunks := []visionChunk{{ID: "c1"}, {ID: "c2", SourceBlocks: []byte(`[{"id":"b1","text":"t","positions":[[2,0,1,0,1],[7,0,1,0,1]]}]`)}}
	want := expectedVisionUnits("doc1", 0, 3, true, chunks)
	got := h.gateway.VisionUnits()
	if len(got) != 6 {
		t.Fatalf("units = %d, want 3 pages + 2 regions + 1 structural", len(got))
	}
	for _, id := range got {
		if _, ok := want[id]; !ok {
			t.Fatalf("unit %s is not in expectedVisionUnits", id)
		}
	}
	// The union of the classified kinds is exactly expectedVisionUnits.
	set := classifyVisionUnits("doc1", 0, 3, true, chunks)
	if len(set.pages)+len(set.regions)+len(set.structural) != len(want) {
		t.Fatal("classified kinds overlap or miss units")
	}
}

func TestNewValidatesTheVisionAttempt(t *testing.T) {
	mutate := func(f func(a *Attempt)) Attempt {
		a := visionAttempt("none")
		f(&a)
		return a
	}
	for name, a := range map[string]Attempt{
		"other kb":          mutate(func(a *Attempt) { a.VisionCollection = "ragflow_tenant1_kb2_vision" }),
		"legacy collection": mutate(func(a *Attempt) { a.VisionCollection = legacyVision }),
		"other tenant":      mutate(func(a *Attempt) { a.VisionCollection = "ragflow_tenant2_kb1_vision" }),
		"not a vision name": mutate(func(a *Attempt) { a.VisionCollection = testCollection }),
		"empty range":       mutate(func(a *Attempt) { a.ToPage = a.FromPage }),
		"inverted range":    mutate(func(a *Attempt) { a.FromPage, a.ToPage = 5, 2 }),
		"negative from":     mutate(func(a *Attempt) { a.FromPage = -1 }),
		"unclamped to page": mutate(func(a *Attempt) { a.ToPage = 100000000 }),
		"no settings":       mutate(func(a *Attempt) { a.VisionSettings = nil }),
		"missing setting":   mutate(func(a *Attempt) { delete(a.VisionSettings, "vision_retrieval_id") }),
		"extra setting":     mutate(func(a *Attempt) { a.VisionSettings["vision_token_pool"] = "auto" }),
		"swapped setting key": mutate(func(a *Attempt) {
			delete(a.VisionSettings, "vision_sparse_mode")
			a.VisionSettings["vision_global"] = "x"
		}),
		"unknown quantization": mutate(func(a *Attempt) { a.VisionSettings["vision_quantization"] = "int4" }),
	} {
		if _, err := New(a, "http://127.0.0.1:1", http.DefaultClient, nil, nil, nil, nil); err == nil {
			t.Fatalf("%s: attempt admitted", name)
		}
	}
	// A text-only attempt carries none of it.
	if _, err := New(Attempt{TenantID: testTenant, Collection: testCollection, KBID: "kb1", DocID: "doc1", TaskID: "t"}, "http://127.0.0.1:1", http.DefaultClient, nil, nil, nil, nil); err != nil {
		t.Fatal(err)
	}
	// G5: an attempt without page units is not bounded by the page span, but its range must still be a range.
	noPages := func(f func(a *Attempt)) Attempt {
		return mutate(func(a *Attempt) {
			a.PageUnits, a.FromPage, a.ToPage = false, 0, 100000000
			f(a)
		})
	}
	if _, err := New(noPages(func(*Attempt) {}), "http://127.0.0.1:1", http.DefaultClient, nil, nil, nil, nil); err != nil {
		t.Fatalf("sentinel range without page units refused: %v", err)
	}
	for name, a := range map[string]Attempt{
		"empty range":    noPages(func(a *Attempt) { a.ToPage = a.FromPage }),
		"inverted range": noPages(func(a *Attempt) { a.FromPage, a.ToPage = 5, 2 }),
		"negative from":  noPages(func(a *Attempt) { a.FromPage = -1 }),
	} {
		if _, err := New(a, "http://127.0.0.1:1", http.DefaultClient, nil, nil, nil, nil); err == nil {
			t.Fatalf("without page units, %s: attempt admitted", name)
		}
	}
}

// TestVisionWithoutPageUnitsAdmitsRegionsOnTheSentinel pins the gateway side of
// a non-PDF vision range (G2, G3): the fork's sentinel range (0, 100000000],
// no page-unit ids, region units on their chunk's pseudo-page (index + 1),
// and a page-kind point refused because no such unit exists.
func TestVisionWithoutPageUnitsAdmitsRegionsOnTheSentinel(t *testing.T) {
	page1, _, region1, _ := unitHashes("doc1")
	small := visionAttempt("none")
	small.PageUnits = false
	if units := newVisionHarness(t, small).gateway.units; len(units.pages) != 0 || len(units.regions) != 2 {
		t.Fatalf("without page units on (0, 3]: %d page and %d region units; want 0 and 2", len(units.pages), len(units.regions))
	}
	a := visionAttempt("none")
	a.PageUnits, a.FromPage, a.ToPage = false, 0, 100000000
	a.Chunks = append(a.Chunks, Chunk{ID: "c9", ImgID: "kb1-canon9", RegionPage: 9000})
	a.Objects = append(a.Objects, [2]string{"kb1", "canon9"})
	a.ObjectKeys = a.Objects
	h := newVisionHarness(t, a)
	units := h.gateway.VisionUnits()
	region9 := visionUnitHash("vision::doc1::region::c9")
	if len(h.gateway.units.pages) != 0 || !contains(units, region1) || !contains(units, region9) {
		t.Fatalf("units = %v (pages %d); want region units and no page units", units, len(h.gateway.units.pages))
	}
	at9000 := visionPoint(region1, func(p map[string]any) {
		p["id"] = visionStorageID(region9)
		payloadOf(p)["id"] = region9
		payloadOf(p)["page_num_int"] = []any{9000}
		payloadOf(p)[visionSourceField] = []any{"c9"}
		payloadOf(p)[visionRegionField] = "c9"
		payloadOf(p)["img_id"] = "kb1-canon9"
		delete(payloadOf(p), "display_img_id")
	})
	for name, point := range map[string]map[string]any{"region on page 1": visionPoint(region1, nil), "region on page 9000": at9000} {
		if code, body := h.request(t, http.MethodPut, visionPoints, upsertBody(t, point)); code != 200 {
			t.Fatalf("%s refused: %d %s", name, code, body)
		}
	}
	for name, point := range map[string]map[string]any{
		"region on another page":  visionPoint(region1, func(p map[string]any) { payloadOf(p)["page_num_int"] = []any{2} }),
		"region past the range":   visionPoint(region1, func(p map[string]any) { payloadOf(p)["page_num_int"] = []any{100000001} }),
		"page-kind point":         visionPoint(page1, nil),
		"page-kind point, page 9": visionPoint(page1, func(p map[string]any) { payloadOf(p)["page_num_int"] = []any{9} }),
	} {
		before := len(h.qdrant.requests)
		if code, _ := h.request(t, http.MethodPut, visionPoints, upsertBody(t, point)); code/100 == 2 || len(h.qdrant.requests) != before {
			t.Fatalf("%s admitted", name)
		}
	}
	// No page unit, so no page image may be put either.
	if code, _ := h.request(t, http.MethodPost, "/objects/put?bucket=kb1&key="+page1, jpegBytes); code/100 == 2 {
		t.Fatal("a page image was put on an attempt without page units")
	}
}

// classifyVisionUnits allocates page ids only with page units; region and
// structural ids do not depend on it.
func TestClassifyVisionUnitsWithoutPageUnits(t *testing.T) {
	chunks := []visionChunk{{ID: "c1"}, {ID: "c2", SourceBlocks: []byte(`[{"id":"b1","text":"t","positions":[[2,0,1,0,1]]}]`)}}
	with := classifyVisionUnits("doc1", 0, 10, true, chunks)
	without := classifyVisionUnits("doc1", 0, 10, false, chunks)
	if len(with.pages) != 10 || len(without.pages) != 0 {
		t.Fatalf("pages with = %d, without = %d; want 10 and 0", len(with.pages), len(without.pages))
	}
	if !reflect.DeepEqual(with.regions, without.regions) || !reflect.DeepEqual(with.structural, without.structural) || len(without.structural) != 1 {
		t.Fatalf("regions/structural differ: %v %v / %v %v", with.regions, without.regions, with.structural, without.structural)
	}
	if got := expectedVisionUnits("doc1", 0, 10, false, chunks); len(got) != 3 {
		t.Fatalf("expected units without pages = %d, want 2 regions + 1 structural", len(got))
	}
}

func TestChunkFromRow(t *testing.T) {
	row := json.RawMessage(`{"id":"c1","available_int":0,"compile_kwd":"x","source_blocks_json":"[{\"id\":1}]","img_id":"kb-a","display_img_id":"kb-b","other":1}`)
	got, err := ChunkFromRow(row)
	if err != nil {
		t.Fatal(err)
	}
	want := Chunk{ID: "c1", AvailableInt: "0", Compiled: true, SourceBlocks: json.RawMessage(`"[{\"id\":1}]"`), ImgID: "kb-a", DisplayImgID: "kb-b"}
	for raw, page := range map[string]int{
		`{"id":"c","page_num_int":[4,5]}`:                                4,
		`{"id":"c","page_num_int":4}`:                                    4,
		`{"id":"c","page_num_int":["6"]}`:                                6,
		`{"id":"c","page_num_int":[null,3]}`:                             3,
		`{"id":"c","page_num_int":null,"position_int":[[8,0,1,0,1]]}`:    8,
		`{"id":"c","position_int":[[9],[2,0,1,0,1]]}`:                    9,
		`{"id":"c","page_num_int":[],"position_int":[[3],[2,0,1,0,1]]}`:  2,
		`{"id":"c","page_num_int":[],"position_int":[[3,0,1]]}`:          0,
		`{"id":"c","page_num_int":["x"],"position_int":[[3,0,1,0,1]]}`:   0,
		`{"id":"c","page_num_int":{"a":1},"position_int":[[3,0,1,0,1]]}`: 3,
		`{"id":"c"}`: 0,
	} {
		chunk, err := ChunkFromRow(json.RawMessage(raw))
		if err != nil || chunk.RegionPage != page {
			t.Fatalf("%s: region page %d (%v), want %d", raw, chunk.RegionPage, err, page)
		}
	}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("chunk = %+v", got)
	}
	bare, err := ChunkFromRow(json.RawMessage(`{"id":"c2"}`))
	if err != nil || bare.Compiled || bare.AvailableInt != "" || bare.SourceBlocks != nil || bare.ImgID != "" {
		t.Fatalf("bare = %+v %v", bare, err)
	}
	for _, bad := range []string{`{}`, `{"id":""}`, `{"id":1}`, `[]`, `nope`} {
		if _, err := ChunkFromRow(json.RawMessage(bad)); err == nil {
			t.Fatalf("%s admitted", bad)
		}
	}
}

// TestGatewayKeepsItsFirstRefusal pins D-1: the first admission refusal is
// kept as a typed error that names the check and wraps the callback's error;
// later refusals do not replace it, and a cancelled attempt is not a refusal.
func TestGatewayKeepsItsFirstRefusal(t *testing.T) {
	raw, _ := os.ReadFile("testdata/vision_qdrant_bodies.json")
	var recorded struct {
		Cases map[string][]struct{ Body json.RawMessage }
	}
	_ = json.Unmarshal(raw, &recorded)
	create := recorded.Cases["create_none_g0"][0].Body
	page1, _, _, _ := unitHashes("doc1")
	sentinel := errors.New("settings differ")

	h := newVisionHarness(t, visionAttempt("none"))
	if h.gateway.Refusal() != nil {
		t.Fatal("a fresh gateway reports a refusal")
	}
	h.settErr = Verdict(sentinel)
	h.putImage(t, page1)
	h.request(t, http.MethodPut, "/qdrant/collections/"+visionTestCollection, create)
	var refusal *Refusal
	err := h.gateway.Refusal()
	if !errors.As(err, &refusal) || !errors.Is(err, sentinel) || !strings.Contains(err.Error(), "vision settings refused: settings differ") {
		t.Fatalf("Refusal() = %v; want a typed refusal wrapping the settings error", err)
	}
	// A later, different refusal does not replace the first.
	h.request(t, http.MethodPut, "/qdrant/collections/ragflow_other/points", []byte(`{"points":[]}`))
	if again := h.gateway.Refusal(); again != err {
		t.Fatalf("Refusal() changed to %v", again)
	}

	// A point stored under another unit's id names that trusted unit, never
	// the payload's own (sidecar-supplied) id.
	_, page2, _, _ := unitHashes("doc1")
	u := newVisionHarness(t, visionAttempt("none"))
	u.putImage(t, page1)
	u.request(t, http.MethodPut, visionPoints, upsertBody(t, visionPoint(page1, func(p map[string]any) { p["id"] = visionStorageID(page2) })))
	if err := u.gateway.Refusal(); err == nil || !strings.Contains(err.Error(), page2) || strings.Contains(err.Error(), page1) {
		t.Fatalf("Refusal() = %v; want it to name the mapped unit %s and not the payload's %s", err, page2, page1)
	}

	// An unknown point id gets a fixed reason: nothing the sidecar supplied
	// is echoed.
	f := newVisionHarness(t, visionAttempt("none"))
	f.putImage(t, page1)
	hostile := "payload-" + strings.Repeat("x", 5000)
	f.request(t, http.MethodPut, visionPoints, upsertBody(t, visionPoint(page1, func(p map[string]any) {
		p["id"] = visionStorageID("someotherunit")
		p["payload"].(map[string]any)["id"] = hostile
	})))
	if err := f.gateway.Refusal(); err == nil || strings.Contains(err.Error(), "payload-") || strings.Contains(err.Error(), "someotherunit") {
		t.Fatalf("Refusal() = %v; want a fixed reason that echoes no sidecar-supplied id", err)
	}

	// A cancelled attempt is not a refusal of the request.
	c := newVisionHarness(t, visionAttempt("none"))
	c.canceled = true
	c.request(t, http.MethodPut, visionPoints, upsertBody(t, visionPoint(page1, nil)))
	if err := c.gateway.Refusal(); err != nil {
		t.Fatalf("a cancelled attempt recorded %v", err)
	}
}

// TestGatewayServesSettingsBackendFailuresAsFailures pins D-1 review 1 and 2: a
// backend failure inside the settings callback (a cancelled or timed out
// request context, a database or Qdrant error) is not a refusal of the request.
// It is served as 502, never recorded, and no context error chain leaves the
// gateway.
func TestGatewayServesSettingsBackendFailuresAsFailures(t *testing.T) {
	raw, _ := os.ReadFile("testdata/vision_qdrant_bodies.json")
	var recorded struct {
		Cases map[string][]struct{ Body json.RawMessage }
	}
	_ = json.Unmarshal(raw, &recorded)
	create := recorded.Cases["create_none_g0"][0].Body
	page1, _, _, _ := unitHashes("doc1")
	for name, failure := range map[string]error{
		"canceled":          context.Canceled,
		"deadline exceeded": fmt.Errorf("vision collection check: %w", context.DeadlineExceeded),
		"plain":             errors.New("db down"),
	} {
		t.Run(name, func(t *testing.T) {
			h := newVisionHarness(t, visionAttempt("none"))
			h.settErr = failure
			h.putImage(t, page1)
			if code, _ := h.request(t, http.MethodPut, "/qdrant/collections/"+visionTestCollection, create); code != http.StatusBadGateway {
				t.Fatalf("create = %d; want 502", code)
			}
			if code, _ := h.request(t, http.MethodPut, visionPoints, upsertBody(t, visionPoint(page1, nil))); code != http.StatusBadGateway {
				t.Fatalf("upsert = %d; want 502", code)
			}
			if err := h.gateway.Refusal(); err != nil {
				t.Fatalf("a backend failure was recorded as a refusal: %v", err)
			}
			if got := h.gateway.BackendFailure(); !strings.Contains(got, failure.Error()) {
				t.Fatalf("backend failure text = %q; want it kept (%q)", got, failure.Error())
			}
			if len(h.qdrant.requests) != 0 || len(h.gateway.VisionUpserted()) != 0 {
				t.Fatal("a failed settings check reached Qdrant or the journal")
			}
			// A later admission refusal is still the first refusal.
			h.request(t, http.MethodPut, "/qdrant/collections/ragflow_other/points", []byte(`{"points":[]}`))
			if err := h.gateway.Refusal(); err == nil || errors.Is(err, failure) {
				t.Fatalf("Refusal() = %v; want the later admission refusal without the backend chain", err)
			}
		})
	}
}

// TestRefusalsKeepOnlyVerdictChains pins that only a Verdict keeps its error
// chain in a Refusal, and that a long reason is capped on a rune boundary.
func TestRefusalsKeepOnlyVerdictChains(t *testing.T) {
	h := newVisionHarness(t, visionAttempt("none"))
	plain := fmt.Errorf("check: %w", context.Canceled)
	h.gateway.refuseErr(httptest.NewRecorder(), http.StatusForbidden, plain)
	if err := h.gateway.Refusal(); err == nil || errors.Is(err, context.Canceled) {
		t.Fatalf("Refusal() = %v; want the text without the chain", err)
	}

	g := newVisionHarness(t, visionAttempt("none"))
	g.gateway.refuse(httptest.NewRecorder(), http.StatusForbidden, strings.Repeat("\u20ac", 300))
	var refusal *Refusal
	if !errors.As(g.gateway.Refusal(), &refusal) || len(refusal.Reason) > maxRefusalReason || !utf8.ValidString(refusal.Reason) || refusal.Reason == "" {
		t.Fatalf("Reason = %q (%d bytes); want a valid prefix of at most %d bytes", refusal.Reason, len(refusal.Reason), maxRefusalReason)
	}
}
