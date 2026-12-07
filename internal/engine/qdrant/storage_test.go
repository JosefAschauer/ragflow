package qdrant

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net/http"
	"reflect"
	"strings"
	"testing"
)

func visionInfo(mode string) map[string]any {
	vector := func(size, m int, multi bool) map[string]any {
		v := map[string]any{"size": size, "distance": "Cosine", "hnsw_config": map[string]any{"m": m}, "on_disk": mode != "none"}
		if multi {
			v["multivector_config"] = map[string]any{"comparator": "max_sim"}
			if mode == "int8" {
				v["quantization_config"] = map[string]any{"scalar": map[string]any{"type": "int8", "always_ram": true}}
			}
			if mode == "binary" {
				v["quantization_config"] = map[string]any{"binary": map[string]any{"always_ram": true}}
			}
		}
		return v
	}
	return map[string]any{"config": map[string]any{"params": map[string]any{
		"vectors":         map[string]any{VisionDenseVector: vector(256, 0, true), VisionLateVector: vector(128, 0, true), VisionGlobalVector: vector(512, 16, false)},
		"sparse_vectors":  map[string]any{SparseVectorName: map[string]any{"index": map[string]any{"on_disk": true}, "modifier": "idf"}},
		"on_disk_payload": true,
	}}}
}

func TestExistingVisionSchemaAndQuantization(t *testing.T) {
	mode := "none"
	reads, writes := 0, 0
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		switch r.Method + " " + r.URL.Path {
		case "GET /collections/ragflow_t_kb_vision/exists":
			reads++
			respond(w, map[string]any{"exists": true})
		case "GET /collections/ragflow_t_kb_vision":
			reads++
			respond(w, visionInfo(mode))
		case "PATCH /collections/ragflow_t_kb_vision":
			writes++
			body := decode(t, r)
			v := body["vectors"].(map[string]any)
			dense := v[VisionDenseVector].(map[string]any)
			late := v[VisionLateVector].(map[string]any)
			if !reflect.DeepEqual(dense, late) {
				t.Fatalf("quantization mismatch: %#v", body)
			}
			if mode == "none" {
				if dense["quantization_config"].(map[string]any)["binary"] == nil || dense["on_disk"] != true {
					t.Fatalf("binary diff: %#v", dense)
				}
				mode = "binary"
			} else {
				if dense["quantization_config"] != "Disabled" || dense["on_disk"] != false {
					t.Fatalf("disable diff: %#v", dense)
				}
				mode = "none"
			}
			respond(w, true)
		default:
			writes++
			t.Fatalf("unexpected request %s %s", r.Method, r.URL)
		}
	})
	ctx := context.Background()
	name := "ragflow_t_kb_vision"
	want := VisionSchema{DenseSize: 256, LateSize: 128, GlobalSize: 512, Quantization: "none"}
	if err := c.CreateVisionCollection(ctx, name, want); err != nil {
		t.Fatal(err)
	}
	if writes != 0 {
		t.Fatal("idempotent create wrote collection")
	}
	if err := c.CreateVisionCollection(ctx, name, VisionSchema{DenseSize: 257, LateSize: 128, GlobalSize: 512, Quantization: "none"}); !errors.Is(err, ErrUnsupported) || writes != 0 {
		t.Fatalf("incompatible create: %v writes=%d", err, writes)
	}
	if err := c.SetVisionQuantization(ctx, name, "binary"); err != nil {
		t.Fatal(err)
	}
	if err := c.SetVisionQuantization(ctx, name, "binary"); err != nil {
		t.Fatal(err)
	}
	if err := c.SetVisionQuantization(ctx, name, "none"); err != nil {
		t.Fatal(err)
	}
	if reads < 4 || writes != 2 {
		t.Fatalf("reads=%d writes=%d", reads, writes)
	}
}

func TestBatchUpsertAllOrNothingValidation(t *testing.T) {
	writes := 0
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		writes++
		if r.Method != "PUT" || r.URL.Query().Get("wait") != "true" {
			t.Fatalf("write path %s %s", r.Method, r.URL)
		}
		points := decode(t, r)["points"].([]any)
		if len(points) != 2 {
			t.Fatalf("batch size %d", len(points))
		}
		for _, raw := range points {
			p := raw.(map[string]any)
			vectors := p["vector"].(map[string]any)
			if vectors[VisionDenseVector] == nil || vectors[VisionLateVector] == nil || vectors[SparseVectorName] == nil {
				t.Fatalf("vectors %#v", vectors)
			}
		}
		respond(w, map[string]any{"status": "completed"})
	})
	makePoint := func(id string) Point {
		return Point{ID: id, DatasetID: "kb-a", DocID: "doc-a", Vectors: map[string]any{VisionDenseVector: [][]float64{{1}}, VisionLateVector: [][]float64{{2}}, SparseVectorName: Sparse{}}}
	}
	bad := makePoint("r2")
	bad.Payload = map[string]any{"kb_id": []string{"kb-b"}}
	if err := c.UpsertPoints(context.Background(), "ragflow_t_vision", []Point{makePoint("r1"), bad}); !errors.Is(err, ErrScope) || writes != 0 {
		t.Fatalf("bad batch %v writes=%d", err, writes)
	}
	bad = makePoint("r2")
	bad.ID = map[string]any{"bad": true}
	if err := c.UpsertPoints(context.Background(), "ragflow_t_vision", []Point{makePoint("r1"), bad}); err == nil || writes != 0 {
		t.Fatalf("malformed ID %v writes=%d", err, writes)
	}
	bad = makePoint("r2")
	bad.Payload = map[string]any{"id": []string{"r2"}}
	if err := c.UpsertPoints(context.Background(), "ragflow_t_vision", []Point{makePoint("r1"), bad}); !errors.Is(err, ErrScope) || writes != 0 {
		t.Fatalf("malformed payload ID %v writes=%d", err, writes)
	}
	if err := c.UpsertPoints(context.Background(), "ragflow_t_vision", []Point{makePoint("r1"), makePoint("r2")}); err != nil || writes != 1 {
		t.Fatalf("valid batch %v writes=%d", err, writes)
	}
}

func TestLargeIntegerPointAndScopedBatchReads(t *testing.T) {
	const large uint64 = 9007199254740993
	collection := "ragflow_t_vision"
	calls := 0
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		calls++
		if r.URL.Path == "/collections/"+collection+"/exists" {
			respond(w, map[string]any{"exists": true})
			return
		}
		if r.URL.Path != "/collections/"+collection+"/points" {
			t.Fatalf("read path: %s", r.URL)
		}
		raw, err := io.ReadAll(r.Body)
		if err != nil {
			t.Fatal(err)
		}
		if !strings.Contains(string(raw), "9007199254740993") {
			t.Fatalf("large ID rounded on wire: %s", raw)
		}
		withVector := strings.Contains(string(raw), "vision_late")
		if !withVector {
			respond(w, []any{map[string]any{"id": large, "payload": map[string]any{"id": large, "kb_id": "kb-a", "doc_id": "doc-a", "img_id": "img-a"}}})
		} else {
			respond(w, []any{map[string]any{"id": large, "payload": map[string]any{"id": large, "kb_id": "kb-a", "doc_id": "doc-a"}, "vector": map[string]any{VisionLateVector: [][]float64{{0.2, 0.8}}}}})
		}
	})
	ref := ScopedID{ID: large, Scope: Scope{DatasetID: "kb-a", DocID: "doc-a"}}
	p, err := c.GetPoint(context.Background(), collection, "kb-a", "doc-a", large, nil)
	if err != nil || p == nil {
		t.Fatalf("integer point %v %#v", err, p)
	}
	payloads, err := c.GetPointsPayloads(context.Background(), []string{collection}, []ScopedID{ref})
	if err != nil || payloads["9007199254740993"]["img_id"] != "img-a" {
		t.Fatalf("payloads %v %#v", err, payloads)
	}
	vectors, err := c.RetrieveVisionVectors(context.Background(), collection, []ScopedID{ref})
	if err != nil || !reflect.DeepEqual(vectors["9007199254740993"], [][]float64{{0.2, 0.8}}) {
		t.Fatalf("vectors %v %#v", err, vectors)
	}
	if calls != 4 {
		t.Fatalf("calls=%d", calls)
	}
}

func TestClientRedirectAndOversizeResponse(t *testing.T) {
	redirects := 0
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		redirects++
		http.Redirect(w, r, "http://production.invalid/collections/x", http.StatusFound)
	})
	if c.http.Timeout == 0 {
		t.Fatal("no default timeout")
	}
	if _, err := c.CollectionExists(context.Background(), "x"); err == nil || redirects != 1 {
		t.Fatalf("redirect %v calls=%d", err, redirects)
	}
	c = fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		respond(w, map[string]any{"padding": strings.Repeat("x", 256)})
	})
	c.MaxResponseBytes = 64
	if _, err := c.CollectionExists(context.Background(), "x"); err == nil || !strings.Contains(err.Error(), "exceeds") {
		t.Fatalf("oversize response %v", err)
	}
}

func TestScrollProjectionAndMandatoryScope(t *testing.T) {
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/collections/ragflow_t_vision/points/scroll" {
			t.Fatalf("scroll path: %s", r.URL)
		}
		body := decode(t, r)
		projection := body["with_payload"].([]any)
		for _, field := range []any{"id", "kb_id", "doc_id", "img_id"} {
			if !containsAny(projection, field) {
				t.Fatalf("missing projection %v: %#v", field, projection)
			}
		}
		must := body["filter"].(map[string]any)["must"].([]any)
		if len(must) != 3 || must[0].(map[string]any)["key"] != "kb_id" || must[1].(map[string]any)["key"] != "doc_id" || must[2].(map[string]any)["key"] != "vision_scope_kwd" {
			t.Fatalf("scope/filter: %#v", must)
		}
		respond(w, map[string]any{"points": []any{map[string]any{"id": 1, "payload": map[string]any{"id": "r1", "kb_id": "kb-a", "doc_id": "doc-a", "img_id": "img-a"}}}, "next_page_offset": 2})
	})
	page, err := c.ScrollPoints(context.Background(), "ragflow_t_vision", Scope{DatasetID: "kb-a", DocID: "doc-a"}, ScrollOptions{Limit: 1, PayloadFields: []string{"img_id"}, AdditionalFilter: map[string]any{"key": "vision_scope_kwd", "match": map[string]any{"value": "region"}}})
	if err != nil || len(page.Points) != 1 || !reflect.DeepEqual(page.Points[0].Payload, map[string]any{"img_id": "img-a"}) || page.NextOffset == nil {
		t.Fatalf("page: %#v %v", page, err)
	}
}
func containsAny(xs []any, value any) bool {
	for _, x := range xs {
		if x == value {
			return true
		}
	}
	return false
}

func TestDeletePointsPaginatesAndScopesWrite(t *testing.T) {
	reads, writes := 0, 0
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/collections/ragflow_t_vision/points/scroll":
			reads++
			body := decode(t, r)
			if body["offset"] == nil {
				respond(w, map[string]any{"points": []any{map[string]any{"id": 1, "payload": map[string]any{"kb_id": "kb-a", "doc_id": "doc-a"}}}, "next_page_offset": 2})
			} else {
				respond(w, map[string]any{"points": []any{map[string]any{"id": 2, "payload": map[string]any{"kb_id": "kb-a", "doc_id": "doc-a"}}}, "next_page_offset": nil})
			}
		case "/collections/ragflow_t_vision/points/delete":
			writes++
			if r.URL.Query().Get("wait") != "true" {
				t.Fatal("async delete")
			}
			filter := decode(t, r)["filter"].(map[string]any)
			must := filter["must"].([]any)
			if len(must) != 3 || must[0].(map[string]any)["match"].(map[string]any)["value"] != "kb-a" || must[1].(map[string]any)["match"].(map[string]any)["value"] != "doc-a" || !reflect.DeepEqual(must[2].(map[string]any)["has_id"], []any{float64(1), float64(2)}) {
				t.Fatalf("delete filter: %#v", filter)
			}
			respond(w, map[string]any{"status": "completed"})
		default:
			t.Fatalf("unexpected request: %s", r.URL)
		}
	})
	n, err := c.DeletePoints(context.Background(), "ragflow_t_vision", "kb-a", "doc-a")
	if err != nil || n != 2 || reads != 2 || writes != 1 {
		t.Fatalf("delete n=%d err=%v reads=%d writes=%d", n, err, reads, writes)
	}
}

func TestSparseCleanupAndForeignScrollRefusal(t *testing.T) {
	foreign := true
	writes := 0
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/collections/ragflow_t_vision/points/scroll":
			body := decode(t, r)
			must := body["filter"].(map[string]any)["must"].([]any)
			if len(must) != 1 || must[0].(map[string]any)["key"] != "kb_id" {
				t.Fatalf("cleanup scope: %#v", must)
			}
			kb := "kb-a"
			if foreign {
				kb = "kb-b"
			}
			respond(w, map[string]any{"points": []any{map[string]any{"id": 1, "payload": map[string]any{"kb_id": kb, "doc_id": "doc-a"}}}, "next_page_offset": nil})
		case "/collections/ragflow_t_vision/points/vectors/delete":
			writes++
			body := decode(t, r)
			if !reflect.DeepEqual(body["vectors"], []any{SparseVectorName}) {
				t.Fatalf("vector delete: %#v", body)
			}
			must := body["filter"].(map[string]any)["must"].([]any)
			if len(must) != 2 || must[0].(map[string]any)["key"] != "kb_id" || must[1].(map[string]any)["has_id"] == nil {
				t.Fatalf("vector delete scope: %#v", must)
			}
			respond(w, map[string]any{"status": "completed"})
		default:
			t.Fatalf("unexpected request: %s", r.URL)
		}
	})
	if _, err := c.DeleteSparseVectorsByDataset(context.Background(), "ragflow_t_vision", "kb-a"); !errors.Is(err, ErrScope) || writes != 0 {
		t.Fatalf("foreign point mutated: %v writes=%d", err, writes)
	}
	foreign = false
	n, err := c.DeleteSparseVectorsByDataset(context.Background(), "ragflow_t_vision", "kb-a")
	if err != nil || n != 1 || writes != 1 {
		t.Fatalf("sparse cleanup n=%d err=%v writes=%d", n, err, writes)
	}
}

func TestVectorOnlyUpdateRetainsPayloadAndOtherVectors(t *testing.T) {
	writes := 0
	storageID, _ := StorageID("region-1")
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/collections/ragflow_t_vision/points":
			respond(w, []any{map[string]any{
				"id":      storageID,
				"payload": map[string]any{"id": "region-1", "kb_id": "kb-a", "doc_id": "doc-a", "img_id": "img-a"},
				"vector":  map[string]any{VisionLateVector: [][]float64{{1, 0}}},
			}})
		case "/collections/ragflow_t_vision/points/vectors":
			writes++
			if r.Method != "PUT" || r.URL.Query().Get("wait") != "true" {
				t.Fatalf("update path: %s %s", r.Method, r.URL)
			}
			body := decode(t, r)
			point := body["points"].([]any)[0].(map[string]any)
			if point["vector"].(map[string]any)[SparseVectorName] == nil || point["vector"].(map[string]any)[VisionLateVector] != nil || body["payload"] != nil {
				t.Fatalf("vector-only update: %#v", body)
			}
			if body["update_filter"].(map[string]any)["must"].([]any)[2].(map[string]any)["has_id"] == nil {
				t.Fatalf("missing ID filter: %#v", body)
			}
			respond(w, map[string]any{"status": "completed"})
		default:
			t.Fatalf("unexpected path %s", r.URL)
		}
	})
	ref := ScopedID{ID: "region-1", Scope: Scope{DatasetID: "kb-a", DocID: "doc-a"}}
	bad := VectorUpdate{Ref: ref, Vectors: map[string]any{"unknown": []float64{1}}}
	if err := c.UpdateNamedVectors(context.Background(), "ragflow_t_vision", []VectorUpdate{{Ref: ref, Vectors: map[string]any{SparseVectorName: Sparse{Indices: []uint32{1}, Values: []float64{0.5}}}}, bad}); !errors.Is(err, ErrUnsupported) || writes != 0 {
		t.Fatalf("invalid batch: %v writes=%d", err, writes)
	}
	good := VectorUpdate{Ref: ref, Vectors: map[string]any{SparseVectorName: Sparse{Indices: []uint32{1}, Values: []float64{0.5}}}}
	if err := c.UpdateNamedVectors(context.Background(), "ragflow_t_vision", []VectorUpdate{good}); err != nil || writes != 1 {
		t.Fatalf("vector update: %v writes=%d", err, writes)
	}
}

func TestDatasetCollectionDropAndDocumentCleanup(t *testing.T) {
	writes := 0
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		switch r.Method + " " + r.URL.Path {
		case "GET /collections/ragflow_t_kb-a_vision/exists":
			respond(w, map[string]any{"exists": true})
		case "GET /collections/ragflow_t_vision/exists":
			respond(w, map[string]any{"exists": false})
		case "POST /collections/ragflow_t_kb-a_vision/points/scroll":
			respond(w, map[string]any{"points": []any{map[string]any{"id": 1, "payload": map[string]any{"kb_id": "kb-a", "doc_id": "doc-a"}}}, "next_page_offset": nil})
		case "POST /collections/ragflow_t_kb-a_vision/points/delete":
			writes++
			respond(w, map[string]any{"status": "completed"})
		case "DELETE /collections/ragflow_t_kb-a_vision":
			writes++
			respond(w, true)
		default:
			t.Fatalf("unexpected operation %s %s", r.Method, r.URL)
		}
	})
	if err := c.DropVisionCollection(context.Background(), "../t", "kb-a", 0); !errors.Is(err, ErrScope) || writes != 0 {
		t.Fatalf("invalid drop: %v writes=%d", err, writes)
	}
	n, err := c.CleanupDocument(context.Background(), []string{"ragflow_t_kb-a_vision", "ragflow_t_vision"}, Scope{DatasetID: "kb-a", DocID: "doc-a"})
	if err != nil || n != 1 || writes != 1 {
		t.Fatalf("cleanup n=%d err=%v writes=%d", n, err, writes)
	}
	if err := c.DropVisionCollection(context.Background(), "t", "kb-a", 0); err != nil || writes != 2 {
		t.Fatalf("drop %v writes=%d", err, writes)
	}
}

func TestDeleteMatchingPointsNeedsScopeAndKeepsAdditionalFilter(t *testing.T) {
	requests := 0
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		requests++
		body := decode(t, r)
		must := body["filter"].(map[string]any)["must"].([]any)
		if must[0].(map[string]any)["key"] != "kb_id" || len(must) != 2 {
			t.Fatalf("mandatory scope: %#v", must)
		}
		if r.URL.Path == "/collections/ragflow_t_vision/points/scroll" {
			if must[1].(map[string]any)["key"] != "artifact_group_kind" {
				t.Fatalf("scroll extra: %#v", must)
			}
			respond(w, map[string]any{"points": []any{map[string]any{"id": 1, "payload": map[string]any{"kb_id": "kb-a"}}}, "next_page_offset": nil})
			return
		}
		if r.URL.Path != "/collections/ragflow_t_vision/points/delete" {
			t.Fatalf("path %s", r.URL)
		}
		inner := must[1].(map[string]any)["must"].([]any)
		if inner[0].(map[string]any)["has_id"] == nil || inner[1].(map[string]any)["key"] != "artifact_group_kind" {
			t.Fatalf("delete extra: %#v", must)
		}
		respond(w, map[string]any{"status": "completed"})
	})
	if _, err := c.DeleteMatchingPoints(context.Background(), "ragflow_t_vision", Scope{DatasetID: "kb-a"}, nil); !errors.Is(err, ErrScope) || requests != 0 {
		t.Fatalf("unbounded delete %v requests=%d", err, requests)
	}
	n, err := c.DeleteMatchingPoints(context.Background(), "ragflow_t_vision", Scope{DatasetID: "kb-a"}, map[string]any{"key": "artifact_group_kind", "match": map[string]any{"value": "group"}})
	if err != nil || n != 1 || requests != 2 {
		t.Fatalf("bounded delete n=%d err=%v requests=%d", n, err, requests)
	}
}

// G5: the remedy-B text vector delete reaches only ordinary text collections,
// needs dataset- and document-scoped refs, and sends per (kb_id, doc_id) scope
// batches of at most 256 storage ids inside that scope's filter, under the
// body key "vector" with the three text similarity vector names.
func TestDeleteTextSimilarityVectorsScopeAndBody(t *testing.T) {
	type sent struct {
		kb, doc string
		ids     []any
	}
	var writes []sent
	fail := false
	c := fixtureClient(t, func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost || r.URL.Path != "/collections/ragflow_t/points/vectors/delete" || r.URL.RawQuery != "wait=true" {
			t.Fatalf("unexpected request: %s %s", r.Method, r.URL)
		}
		body := decode(t, r)
		if len(body) != 2 || !reflect.DeepEqual(body["vector"], []any{"dense", "sparse", "text_lexical"}) {
			t.Fatalf("delete body: %#v", body)
		}
		filter := body["filter"].(map[string]any)
		must := filter["must"].([]any)
		if len(filter) != 1 || len(must) != 3 {
			t.Fatalf("delete filter: %#v", filter)
		}
		kb := must[0].(map[string]any)
		doc := must[1].(map[string]any)
		if kb["key"] != "kb_id" || doc["key"] != "doc_id" {
			t.Fatalf("delete scope: %#v", must)
		}
		ids := must[2].(map[string]any)["has_id"].([]any)
		writes = append(writes, sent{kb["match"].(map[string]any)["value"].(string), doc["match"].(map[string]any)["value"].(string), ids})
		if fail {
			w.WriteHeader(http.StatusInternalServerError)
			_, _ = w.Write([]byte(`{"status":{"error":"x"}}`))
			return
		}
		respond(w, map[string]any{"status": "completed"})
	})
	ctx := context.Background()
	ref := func(kb, doc string, i int) ScopedID {
		return ScopedID{ID: fmt.Sprintf("chunk-%s-%d", doc, i), Scope: Scope{DatasetID: kb, DocID: doc}}
	}
	for _, collection := range []string{"ragflow_t_vision", "ragflow_doc_meta_t", "other_t", "ragflow_t/x", ""} {
		if _, err := c.DeleteTextSimilarityVectors(ctx, collection, []ScopedID{ref("kb-a", "doc-a", 0)}); err == nil {
			t.Fatalf("collection %q admitted", collection)
		}
	}
	for name, refs := range map[string][]ScopedID{
		"no refs":       nil,
		"no document":   {{ID: "c", Scope: Scope{DatasetID: "kb-a"}}},
		"no dataset":    {{ID: "c", Scope: Scope{DocID: "doc-a"}}},
		"duplicate ids": {ref("kb-a", "doc-a", 1), ref("kb-a", "doc-a", 1)},
	} {
		if _, err := c.DeleteTextSimilarityVectors(ctx, "ragflow_t", refs); err == nil {
			t.Fatalf("%s admitted", name)
		}
	}
	if len(writes) != 0 {
		t.Fatalf("refused calls wrote: %v", writes)
	}
	var refs []ScopedID
	for i := 0; i < 300; i++ {
		refs = append(refs, ref("kb-b", "doc-a", i))
		if i < 2 {
			refs = append(refs, ref("kb-a", "doc-b", i))
		}
	}
	n, err := c.DeleteTextSimilarityVectors(ctx, "ragflow_t", refs)
	if err != nil || n != 302 {
		t.Fatalf("n=%d err=%v", n, err)
	}
	wantIDs := func(doc string, from, to int) []any {
		var ids []any
		for i := from; i < to; i++ {
			id, _ := StorageID(fmt.Sprintf("chunk-%s-%d", doc, i))
			ids = append(ids, id)
		}
		return ids
	}
	want := []sent{{"kb-a", "doc-b", wantIDs("doc-b", 0, 2)}, {"kb-b", "doc-a", wantIDs("doc-a", 0, 256)}, {"kb-b", "doc-a", wantIDs("doc-a", 256, 300)}}
	if !reflect.DeepEqual(writes, want) {
		t.Fatalf("batches %v, want %v", writes, want)
	}
	writes, fail = nil, true
	if n, err := c.DeleteTextSimilarityVectors(ctx, "ragflow_t", refs); err == nil || n != 0 || len(writes) != 1 {
		t.Fatalf("a failed batch: n=%d err=%v writes=%d", n, err, len(writes))
	}
}
