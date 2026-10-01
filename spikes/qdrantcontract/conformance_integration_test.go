//go:build integration

package qdrantcontract

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"reflect"
	"regexp"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

const conformanceEndpoint = "http://qdrant-go:6333"

var conformancePrefix = regexp.MustCompile(`^ragflow_conformance_([a-z0-9]{12,24})$`)

type createTrackingTransport struct {
	base           http.RoundTripper
	collectionPath string
	createCalls    atomic.Int32
	upsertBody     []byte
}

func (transport *createTrackingTransport) RoundTrip(request *http.Request) (*http.Response, error) {
	if request.Method == http.MethodPut && request.URL.Path == transport.collectionPath {
		transport.createCalls.Add(1)
	}
	if request.Method == http.MethodPut && request.URL.Path == transport.collectionPath+"/points" {
		const maxDiagnosticBytes = 16 << 10
		body, err := io.ReadAll(io.LimitReader(request.Body, maxDiagnosticBytes+1))
		if err != nil {
			return nil, err
		}
		if len(body) > maxDiagnosticBytes {
			return nil, errors.New("synthetic point request exceeds 16 KiB budget")
		}
		transport.upsertBody = body
		request.Body = io.NopCloser(bytes.NewReader(body))
	}
	return transport.base.RoundTrip(request)
}

// TestVisionStoreQdrant119 is deliberately one sequential, bounded trial.
// It is skipped unless the runner supplies both opt-in values.
func TestVisionStoreQdrant119(t *testing.T) {
	endpoint, prefix := os.Getenv("QDRANT_CONFORMANCE_ENDPOINT"), os.Getenv("QDRANT_CONFORMANCE_PREFIX")
	if endpoint == "" && prefix == "" {
		t.Skip("set both QDRANT_CONFORMANCE_ENDPOINT and QDRANT_CONFORMANCE_PREFIX")
	}
	match := conformancePrefix.FindStringSubmatch(prefix)
	if endpoint != conformanceEndpoint || match == nil {
		t.Fatal("conformance requires exact http://qdrant-go:6333 and a fresh ragflow_conformance_<12-24 lowercase letters/digits> prefix")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
	defer cancel()
	collection := prefix + "_vision"
	tracker := &createTrackingTransport{base: &http.Transport{Proxy: nil}, collectionPath: "/collections/" + collection}
	httpClient := &http.Client{Timeout: 15 * time.Second, Transport: tracker}
	httpClient.CheckRedirect = func(*http.Request, []*http.Request) error { return errors.New("redirect refused") }
	preflightQdrant119(t, ctx, httpClient, prefix)
	store, err := NewClient(endpoint, httpClient)
	if err != nil {
		t.Fatal(err)
	}
	var vision VisionStore = store
	tenant, dataset := "conformance", match[1]
	schema := VisionSchema{DenseSize: 8, LateSize: 8, GlobalSize: 8, Quantization: "none"}
	if err := vision.CreateVisionCollection(ctx, collection, schema); err != nil {
		t.Fatalf("create %s: %v; if the server created it despite this error, inspect it manually; this test will not delete an untracked resource", collection, err)
	}
	if tracker.createCalls.Load() != 1 {
		t.Fatalf("collection creation reused an existing collection without PUT: %s; no cleanup attempted", collection)
	}
	// Only this successfully created collection may be dropped by the test.
	t.Cleanup(func() {
		cleanupCtx, cleanupCancel := context.WithTimeout(context.Background(), 30*time.Second)
		defer cleanupCancel()
		if err := vision.DropVisionCollection(cleanupCtx, tenant, dataset); err != nil {
			t.Errorf("cleanup of test-created collection %s failed: %v", collection, err)
			return
		}
		if exists, err := vision.CollectionExists(cleanupCtx, collection); err != nil || exists {
			t.Errorf("test-created collection remains after cleanup: %s exists=%v err=%v", collection, exists, err)
		}
	})
	assertSchema := func(want VisionSchema) {
		t.Helper()
		got, exists, err := vision.InspectVisionCollection(ctx, collection)
		if err != nil || !exists || got != want {
			t.Fatalf("inspect %s: got %+v exists=%v err=%v; want %+v", collection, got, exists, err, want)
		}
	}
	assertSchema(schema)
	if err := vision.CreateVisionCollection(ctx, collection, schema); err != nil {
		t.Fatalf("reuse matching schema: %v", err)
	}
	if tracker.createCalls.Load() != 1 {
		t.Fatal("matching-schema reuse sent another collection PUT")
	}
	conflict := schema
	conflict.DenseSize = 7
	if err := vision.CreateVisionCollection(ctx, collection, conflict); !errors.Is(err, ErrUnsupported) {
		t.Fatalf("conflicting schema accepted: %v", err)
	}
	assertSchema(schema)
	for _, mode := range []string{"int8", "binary", "none"} {
		if err := vision.SetVisionQuantization(ctx, collection, mode); err != nil {
			t.Fatalf("set quantization %s: %v", mode, err)
		}
		schema.Quantization = mode
		assertSchema(schema)
	}
	probeMultivectorNumberTokens(t, ctx, httpClient, vision, collection, dataset)

	const docA, docOther = "doc-a", "doc-other"
	otherDataset := dataset + "other"
	axis := []float64{1, 0, 0, 0, 0, 0, 0, 0}
	other := []float64{0, 1, 0, 0, 0, 0, 0, 0}
	// Five points total, each vector dimension eight. The foreign scope is still
	// owned by this disposable collection, so scoped behavior can be observed.
	points := conformanceFixturePoints(dataset)
	if len(points) > 32 || schema.DenseSize > 8 || schema.LateSize > 8 || schema.GlobalSize > 8 {
		t.Fatal("conformance point or vector-dimension budget exceeded before insert")
	}
	if err := vision.UpsertPoints(ctx, collection, points); err != nil {
		t.Logf("failed synthetic upsert request (%d bytes): %s", len(tracker.upsertBody), tracker.upsertBody)
		t.Fatalf("batch insert: %v", err)
	}
	ref := ScopedID{ID: "region-a1", Scope: Scope{DatasetID: dataset, DocID: docA}}
	p, err := vision.GetPoint(ctx, collection, dataset, docA, ref.ID, []string{VisionDenseVector, VisionLateVector, VisionGlobalVector, SparseVectorName})
	if err != nil || p == nil || p.Payload["id"] != ref.ID || len(p.Vector) != 4 {
		t.Fatalf("get original ID and named vectors: point=%+v err=%v", p, err)
	}
	originalDense, originalGlobal, originalSparse := p.Vector[VisionDenseVector], p.Vector[VisionGlobalVector], p.Vector[SparseVectorName]
	if _, err := vision.GetPoint(ctx, collection, otherDataset, docA, ref.ID, nil); !errors.Is(err, ErrScope) {
		t.Fatalf("foreign owner read accepted: %v", err)
	}
	vectors, err := vision.RetrieveVisionVectors(ctx, collection, []ScopedID{ref})
	if err != nil || len(vectors["region-a1"]) != 2 {
		t.Fatalf("late vector retrieval: %v, %+v", err, vectors)
	}
	payloads, err := vision.GetPointsPayloads(ctx, []string{collection}, []ScopedID{ref})
	if err != nil || payloads["region-a1"]["img_id"] != "image-region-a1" {
		t.Fatalf("batch payload retrieval: %v, %+v", err, payloads)
	}

	ids := map[string]bool{}
	var offset any
	for pageNumber := 0; pageNumber < 4; pageNumber++ {
		page, err := vision.ScrollPoints(ctx, collection, Scope{DatasetID: dataset, DocID: docA}, ScrollOptions{Offset: offset, Limit: 2})
		if err != nil {
			t.Fatalf("scroll page %d: %v", pageNumber, err)
		}
		for _, row := range page.Points {
			id, ok := row.Payload["id"].(string)
			if !ok || ids[id] || row.Payload["kb_id"] != dataset || row.Payload["doc_id"] != docA {
				t.Fatalf("unexpected scoped scroll row: %+v", row)
			}
			ids[id] = true
		}
		if page.NextOffset == nil {
			break
		}
		offset = page.NextOffset
	}
	if len(ids) != 3 || !ids["region-a1"] || !ids["region-a2"] || !ids["region-a3"] {
		t.Fatalf("paged scroll returned %v", ids)
	}

	prior, err := vision.SetPayloadFields(ctx, collection, dataset, docA, ref.ID, map[string]any{"caption": "temporary", "marker": "updated"})
	if err != nil || prior == nil || prior.Present["marker"] != "canonical" || !reflect.DeepEqual(prior.Missing, []string{"caption"}) {
		t.Fatalf("payload rollback image: %+v err=%v", prior, err)
	}
	if err := vision.DeletePayloadFields(ctx, collection, dataset, docA, ref.ID, []string{"caption"}); err != nil {
		t.Fatalf("delete payload field: %v", err)
	}
	if _, err := vision.SetPayloadFields(ctx, collection, dataset, docA, ref.ID, map[string]any{"id": "changed"}); !errors.Is(err, ErrUnsafeField) {
		t.Fatalf("canonical identity mutation accepted: %v", err)
	}
	updated := [][]float64{other, other}
	if err := vision.UpdateNamedVectors(ctx, collection, []VectorUpdate{{Ref: ref, Vectors: map[string]any{VisionLateVector: updated}}}); err != nil {
		t.Fatalf("scoped vector update: %v", err)
	}
	p, err = vision.GetPoint(ctx, collection, dataset, docA, ref.ID, []string{VisionDenseVector, VisionLateVector, VisionGlobalVector, SparseVectorName})
	if err != nil || p.Payload["id"] != ref.ID || p.Payload["img_id"] != "image-region-a1" || p.Payload["marker"] != "updated" || p.Payload["caption"] != nil || len(p.Vector) != 4 || !reflect.DeepEqual(p.Vector[VisionDenseVector], originalDense) || !reflect.DeepEqual(p.Vector[VisionGlobalVector], originalGlobal) || !reflect.DeepEqual(p.Vector[SparseVectorName], originalSparse) {
		t.Fatalf("canonical fields or other vectors changed: %+v err=%v", p, err)
	}
	vectors, err = vision.RetrieveVisionVectors(ctx, collection, []ScopedID{ref})
	if err != nil || !reflect.DeepEqual(vectors["region-a1"], updated) {
		t.Fatalf("late vector update not visible: %v, %+v", err, vectors)
	}
	if err := vision.UpdateNamedVectors(ctx, collection, []VectorUpdate{{Ref: ScopedID{ID: ref.ID, Scope: Scope{DatasetID: otherDataset, DocID: docA}}, Vectors: map[string]any{VisionLateVector: updated}}}); !errors.Is(err, ErrScope) {
		t.Fatalf("foreign vector update accepted: %v", err)
	}

	query := Query{Using: VisionDenseVector, Multi: [][]float64{axis}, DatasetIDs: []string{dataset}, DocID: docA, Limit: 4}
	hits, err := vision.QueryPoints(ctx, collection, query)
	if err != nil || len(hits) != 3 {
		t.Fatalf("scoped dense query: %d hits, %v", len(hits), err)
	}
	query.Using, query.Multi = SparseVectorName, nil
	query.Sparse = &Sparse{Indices: []uint32{1}, Values: []float64{1}}
	hits, err = vision.QueryPoints(ctx, collection, query)
	if err != nil || len(hits) != 3 {
		t.Fatalf("scoped sparse query: %d hits, %v", len(hits), err)
	}
	query.Using, query.Multi, query.Sparse = VisionLateVector, [][]float64{axis}, nil
	query.PrefetchUsing, query.PrefetchMulti = VisionDenseVector, [][]float64{axis}
	query.GlobalVector = axis
	query.GlobalPrefetchK, query.PrefetchTopN = 4, 4
	query.SparsePrefetch = &Sparse{Indices: []uint32{1}, Values: []float64{1}}
	query.SparsePrefetchTopN = 4
	hits, err = vision.QueryVisionCascade(ctx, collection, query)
	if err != nil || len(hits) == 0 {
		t.Fatalf("scoped global/pooled/late/sparse cascade: %d hits, %v", len(hits), err)
	}
	for _, hit := range hits {
		if hit.Payload["kb_id"] != dataset || hit.Payload["doc_id"] != docA {
			t.Fatalf("cascade crossed scope: %+v", hit)
		}
	}

	count, err := vision.DeleteSparseVectorsByDataset(ctx, collection, dataset)
	if err != nil || count != 4 {
		t.Fatalf("sparse cleanup: count=%d err=%v", count, err)
	}
	p, err = vision.GetPoint(ctx, collection, dataset, docA, ref.ID, []string{SparseVectorName, VisionLateVector})
	if err != nil || p.Vector[SparseVectorName] != nil || p.Vector[VisionLateVector] == nil {
		t.Fatalf("sparse cleanup changed other vectors: %+v err=%v", p, err)
	}
	foreign, err := vision.GetPoint(ctx, collection, otherDataset, docOther, "region-foreign", []string{SparseVectorName})
	if err != nil || foreign.Vector[SparseVectorName] == nil {
		t.Fatalf("sparse cleanup crossed dataset: %+v err=%v", foreign, err)
	}
	count, err = vision.DeletePoints(ctx, collection, dataset, docA)
	if err != nil || count != 3 {
		t.Fatalf("scoped delete: count=%d err=%v", count, err)
	}
	remaining, err := vision.ScrollPoints(ctx, collection, Scope{DatasetID: dataset}, ScrollOptions{Limit: 8})
	if err != nil || len(remaining.Points) != 1 || remaining.Points[0].Payload["id"] != "region-b1" {
		t.Fatalf("remaining dataset points: %+v err=%v", remaining, err)
	}
	if _, err := vision.GetPoint(ctx, collection, otherDataset, docOther, "region-foreign", nil); err != nil {
		t.Fatalf("foreign point deleted: %v", err)
	}
}

// probeMultivectorNumberTokens isolates JSON number syntax while keeping every
// vector value and row count identical. It uses one ID in this test's collection.
func probeMultivectorNumberTokens(t *testing.T, ctx context.Context, client *http.Client, vision VisionStore, collection, dataset string) {
	t.Helper()
	axis := []float64{1, 0, 0, 0, 0, 0, 0, 0}
	const id = 9001
	makeBody := func(floatTokens bool) []byte {
		t.Helper()
		vectors := map[string]any{
			SparseVectorName:   map[string]any{"indices": []uint32{1}, "values": []float64{1}},
			VisionDenseVector:  [][]float64{axis},
			VisionLateVector:   [][]float64{axis, axis},
			VisionGlobalVector: axis,
		}
		if floatTokens {
			const row = `[1.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0]`
			vectors[VisionDenseVector] = json.RawMessage(`[` + row + `]`)
			vectors[VisionLateVector] = json.RawMessage(`[` + row + `,` + row + `]`)
			vectors[VisionGlobalVector] = json.RawMessage(row)
		}
		body, err := json.Marshal(map[string]any{"points": []any{map[string]any{
			"id":      id,
			"payload": map[string]any{"id": id, "kb_id": dataset, "doc_id": "raw-probe"},
			"vector":  vectors,
		}}})
		if err != nil || len(body) > 2<<10 {
			t.Fatalf("raw number-token probe body invalid: len=%d err=%v", len(body), err)
		}
		return body
	}
	integerBody, floatBody := makeBody(false), makeBody(true)
	var integerValues, floatValues any
	if err := json.Unmarshal(integerBody, &integerValues); err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(floatBody, &floatValues); err != nil || !reflect.DeepEqual(integerValues, floatValues) {
		t.Fatalf("number-token probe changed numeric values: %v", err)
	}
	for _, probe := range []struct {
		name string
		body []byte
		want int
	}{{"integer tokens", integerBody, http.StatusUnprocessableEntity}, {"floating tokens", floatBody, http.StatusOK}} {
		req, err := http.NewRequestWithContext(ctx, http.MethodPut, conformanceEndpoint+"/collections/"+collection+"/points?wait=true", bytes.NewReader(probe.body))
		if err != nil {
			t.Fatal(err)
		}
		req.Header.Set("Content-Type", "application/json")
		response, err := client.Do(req)
		if err != nil {
			t.Fatalf("raw %s request: %v", probe.name, err)
		}
		result, readErr := io.ReadAll(io.LimitReader(response.Body, 4<<10))
		response.Body.Close()
		if readErr != nil {
			t.Fatal(readErr)
		}
		t.Logf("raw %s HTTP %d request=%s response=%s", probe.name, response.StatusCode, probe.body, result)
		if response.StatusCode != probe.want {
			t.Fatalf("raw %s: HTTP %d, want %d", probe.name, response.StatusCode, probe.want)
		}
	}
	if count, err := vision.DeletePoints(ctx, collection, dataset, "raw-probe"); err != nil || count != 1 {
		t.Fatalf("raw probe point cleanup: count=%d err=%v", count, err)
	}
}

func preflightQdrant119(t *testing.T, ctx context.Context, client *http.Client, prefix string) {
	t.Helper()
	get := func(path string, out any) {
		t.Helper()
		req, err := http.NewRequestWithContext(ctx, http.MethodGet, conformanceEndpoint+path, nil)
		if err != nil {
			t.Fatal(err)
		}
		response, err := client.Do(req)
		if err != nil {
			t.Fatalf("preflight %s: %v", path, err)
		}
		defer response.Body.Close()
		body, err := io.ReadAll(io.LimitReader(response.Body, 1<<20))
		if err != nil || response.StatusCode != http.StatusOK {
			t.Fatalf("preflight %s: HTTP %d, read err=%v, body=%s", path, response.StatusCode, err, body)
		}
		if err := json.Unmarshal(body, out); err != nil {
			t.Fatalf("preflight %s JSON: %v", path, err)
		}
	}
	var root struct {
		Version string `json:"version"`
	}
	get("/", &root)
	if !strings.HasPrefix(root.Version, "1.19.") {
		t.Fatalf("requires pinned Qdrant 1.19, server reports %q", root.Version)
	}
	var listed struct {
		Status string `json:"status"`
		Result struct {
			Collections []struct {
				Name string `json:"name"`
			} `json:"collections"`
		} `json:"result"`
	}
	get("/collections", &listed)
	if listed.Status != "ok" || listed.Result.Collections == nil {
		t.Fatalf("invalid collection list: %+v", listed)
	}
	for _, collection := range listed.Result.Collections {
		if strings.HasPrefix(collection.Name, prefix) {
			t.Fatalf("prefix collision %q: existing collection %q; no cleanup attempted", prefix, collection.Name)
		}
	}
	t.Logf("preflight passed: Qdrant %s, prefix %s, %d existing unrelated collections untouched", root.Version, prefix, len(listed.Result.Collections))
}
