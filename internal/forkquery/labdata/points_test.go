package labdata

import (
	"bytes"
	"encoding/json"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

const scrollPointJSON = `{"id":"0f442c7e-27e2-5f6c-b123-b6821a20b887","payload":{"kb_id":"kb","doc_id":"d","sparse_space_int":4294967296,"create_timestamp_flt":1789723180.341015,"img_id":"","available_int":1,"content_with_weight":"\"Dies führt\\nzur\"","position_int":[[24,23,23,23,23]],"sparse_recreated_bool":true,"nothing":null},"vector":{"dense":[0.1,-0.25,1e-7],"sparse":{"indices":[7,3,900000000],"values":[0.5,1.5,0.125]},"vision_late":[[0.5,0.25],[0.125,0.0625]]}}`

func scrollPoint(t *testing.T, text string) Point {
	t.Helper()
	raw, err := decodeNumbers([]byte(text))
	if err != nil {
		t.Fatal(err)
	}
	p, err := parsePoint(raw)
	if err != nil {
		t.Fatal(err)
	}
	return p
}

func TestParsePointKeepsNumbersAndVectors(t *testing.T) {
	p := scrollPoint(t, scrollPointJSON)
	want := `{"available_int":1,"content_with_weight":"\"Dies führt\\nzur\"","create_timestamp_flt":1789723180.341015,"doc_id":"d","img_id":"","kb_id":"kb","nothing":null,"position_int":[[24,23,23,23,23]],"sparse_recreated_bool":true,"sparse_space_int":4294967296}`
	if string(p.Payload) != want {
		t.Fatalf("payload\n got %s\nwant %s", p.Payload, want)
	}
	if p.Vectors["dense"].Kind != DenseVector || p.Vectors["dense"].Dense[1] != -0.25 {
		t.Fatalf("dense %+v", p.Vectors["dense"])
	}
	sparse := p.Vectors["sparse"]
	if sparse.Kind != SparseVector || !reflect.DeepEqual(sparse.Indices, []uint32{7, 3, 900000000}) || sparse.Values[2] != 0.125 {
		t.Fatalf("sparse %+v", sparse)
	}
	if late := p.Vectors["vision_late"]; late.Kind != MultiVector || len(late.Multi) != 2 || late.Multi[1][1] != 0.0625 {
		t.Fatalf("multivector %+v", late)
	}
	// The upsert body re-parses to the same point.
	var upsert any
	d := json.NewDecoder(bytes.NewReader(p.upsertJSON()))
	d.UseNumber()
	if err := d.Decode(&upsert); err != nil {
		t.Fatal(err)
	}
	again, err := parsePoint(upsert)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(again, p) {
		t.Fatalf("upsert round trip differs:\n%+v\n%+v", again, p)
	}
	if p.vectorKinds() != "dense:dense[3] sparse:sparse[3] vision_late:multi[2x2]" {
		t.Fatalf("kinds %q", p.vectorKinds())
	}
}

func TestUpsertKeepsAnIntegerIDANumber(t *testing.T) {
	p := scrollPoint(t, `{"id":42,"payload":{},"vector":{}}`)
	if p.ID != "42" || !strings.HasPrefix(string(p.upsertJSON()), `{"id":42,`) {
		t.Fatalf("integer id: %s", p.upsertJSON())
	}
	u := scrollPoint(t, scrollPointJSON)
	if !strings.HasPrefix(string(u.upsertJSON()), `{"id":"0f442c7e-`) {
		t.Fatalf("uuid id: %s", u.upsertJSON())
	}
}

func TestParsePointRefusesShapes(t *testing.T) {
	for name, text := range map[string]string{
		"no payload":    `{"id":"a","vector":{}}`,
		"ragged multi":  `{"id":"a","payload":{},"vector":{"m":[[1,2],[3]]}}`,
		"sparse length": `{"id":"a","payload":{},"vector":{"s":{"indices":[1],"values":[1,2]}}}`,
		"unnamed":       `{"id":"a","payload":{},"vector":[1,2]}`,
		"string value":  `{"id":"a","payload":{},"vector":{"d":["x"]}}`,
	} {
		raw, _ := decodeNumbers([]byte(text))
		if _, err := parsePoint(raw); err == nil {
			t.Errorf("%s accepted", name)
		}
	}
}

func TestDigestCoversEveryByte(t *testing.T) {
	base := scrollPoint(t, scrollPointJSON)
	sum := func(points ...Point) string {
		d := NewDigester()
		for _, p := range points {
			if err := d.Add(p); err != nil {
				t.Fatal(err)
			}
		}
		return d.Sum()
	}
	other := scrollPoint(t, `{"id":"zz","payload":{"a":1},"vector":{}}`)
	if sum(base, other) != sum(other, base) {
		t.Fatal("digest depends on insertion order")
	}
	mutations := map[string]func(p *Point){
		"payload":     func(p *Point) { p.Payload = []byte(`{"available_int":1}`) },
		"id":          func(p *Point) { p.ID = "other" },
		"dense value": func(p *Point) { v := p.Vectors["dense"]; v.Dense = []float32{0.1, -0.25, 2e-7}; p.Vectors["dense"] = v },
		"sparse index": func(p *Point) {
			v := p.Vectors["sparse"]
			v.Indices = []uint32{3, 7, 900000000}
			p.Vectors["sparse"] = v
		},
		"sparse value": func(p *Point) {
			v := p.Vectors["sparse"]
			v.Values = []float32{0.5, 1.5, 0.25}
			p.Vectors["sparse"] = v
		},
		"sparse dropped": func(p *Point) {
			v := p.Vectors["sparse"]
			v.Indices, v.Values = v.Indices[:2], v.Values[:2]
			p.Vectors["sparse"] = v
		},
		"multi rows": func(p *Point) {
			v := p.Vectors["vision_late"]
			v.Multi = [][]float32{{0.5, 0.25, 0.125, 0.0625}}
			p.Vectors["vision_late"] = v
		},
		"multi order": func(p *Point) {
			v := p.Vectors["vision_late"]
			v.Multi = [][]float32{{0.125, 0.0625}, {0.5, 0.25}}
			p.Vectors["vision_late"] = v
		},
		"vector missing": func(p *Point) { delete(p.Vectors, "sparse") },
		"vector renamed": func(p *Point) { p.Vectors["text_lexical"] = p.Vectors["sparse"]; delete(p.Vectors, "sparse") },
	}
	reference := sum(base)
	for name, mutate := range mutations {
		p := scrollPoint(t, scrollPointJSON)
		mutate(&p)
		if sum(p) == reference {
			t.Errorf("%s: digest unchanged", name)
		}
	}
	d := NewDigester()
	_ = d.Add(base)
	if err := d.Add(base); err == nil {
		t.Fatal("a repeated id was digested twice")
	}
}

func TestBatchFileRoundTrip(t *testing.T) {
	points := []Point{scrollPoint(t, scrollPointJSON), scrollPoint(t, `{"id":"zz","payload":{"a":[1,"x",null]},"vector":{"e":[]}}`)}
	path := filepath.Join(t.TempDir(), "batch-00001.bin")
	if err := WriteBatch(path, points); err != nil {
		t.Fatal(err)
	}
	read, err := ReadBatch(path)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(read, points) {
		t.Fatalf("round trip differs:\n%+v\n%+v", read, points)
	}
	data, _ := readFile(path)
	if _, err := ReadBatch(writeTemp(t, data[:len(data)-3])); err == nil {
		t.Fatal("a truncated batch was read")
	}
	if _, err := ReadBatch(writeTemp(t, append(data, 0))); err == nil {
		t.Fatal("trailing bytes were accepted")
	}
}

func TestCanonicalJSON(t *testing.T) {
	value, _ := decodeNumbers([]byte(`{"b":1.50,"a":{"z":[true,false,null,"é"],"y":-0.0}}`))
	if got := string(canonicalJSON(value)); got != `{"a":{"y":-0.0,"z":[true,false,null,"é"]},"b":1.50}` {
		t.Fatalf("canonical %s", got)
	}
}

func TestCollectionCreateBodyAndIndexes(t *testing.T) {
	var info map[string]any
	if err := readJSON("../testdata/text_collection_info.json", &info); err != nil {
		t.Fatal(err)
	}
	body, err := collectionCreateBody(info)
	if err != nil {
		t.Fatal(err)
	}
	for _, key := range []string{"vectors", "sparse_vectors", "on_disk_payload", "hnsw_config", "optimizers_config", "wal_config"} {
		if body[key] == nil {
			t.Errorf("create body lacks %s", key)
		}
	}
	if _, has := body["quantization_config"]; has {
		t.Error("null quantization_config was sent")
	}
	if _, has := body["optimizers_config"].(map[string]any)["max_segment_size"]; has {
		t.Error("a null optimizer setting was sent")
	}
	if body["optimizers_config"].(map[string]any)["indexing_threshold"] == nil {
		t.Error("an optimizer setting was dropped")
	}
	indexes := payloadIndexes(info)
	if len(indexes) != 2 || indexes[0][0] != "content_with_weight" || indexes[1][1] != "keyword" {
		t.Fatalf("indexes %v", indexes)
	}
	params, _ := indexes[0][1].(map[string]any)
	if params["tokenizer"] != "multilingual" || params["lowercase"] != true || params["on_disk"] != true || params["type"] != "text" {
		t.Fatalf("text index params %v", params)
	}
	shape := payloadSchemaShape(info)
	if _, has := shape["content_with_weight"].(map[string]any)["points"]; has {
		t.Fatal("payload schema shape keeps the points counter")
	}
	var vision map[string]any
	if err := readJSON("../testdata/vision_collection_info.json", &vision); err != nil {
		t.Fatal(err)
	}
	if len(payloadIndexes(vision)) != 0 {
		t.Fatal("vision collection has payload indexes")
	}
}
