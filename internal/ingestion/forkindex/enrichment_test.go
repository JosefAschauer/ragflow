package forkindex

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"regexp"
	"strings"
	"sync"
	"testing"
	"time"
)

// The enrichment pins (design artifact_enrichment/design.md §4.1, slice S2):
// one test per cell of the shape table in s2_mutation_log.md. The document
// doc1 of kb1 has three text chunks (members), two vision points (regions)
// and one inventoried crop; groupA and groupB are group ids the sidecar mints.
const (
	member1         = "0123456789abcdef"
	member2         = "1111111111111111"
	member3         = "2222222222222222"
	region1         = "3333333333333333"
	region2         = "4444444444444444"
	groupA          = "aaaaaaaaaaaaaaaa"
	groupB          = "bbbbbbbbbbbbbbbb"
	foreignChunk    = "ffffffffffffffff"
	expectedVersion = "7.vlm1.abc123"
	testGeneration  = "gen1"
	decisionField   = "fedcba9876543210"
	textPointsPath  = "/qdrant/collections/" + testCollection + "/points?wait=true"
)

type memDecisions struct {
	mu   sync.Mutex
	rows map[string]Decision
	err  error // when set, every Get and Put fails with it
}

func (m *memDecisions) Get(_ context.Context, kb, doc, field string) (Decision, bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.err != nil {
		return Decision{}, false, m.err
	}
	d, ok := m.rows[kb+"/"+doc+"/"+field]
	return d, ok, nil
}

func (m *memDecisions) Put(_ context.Context, kb, doc, field string, d Decision) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.err != nil {
		return m.err
	}
	m.rows[kb+"/"+doc+"/"+field] = d
	return nil
}

var retrievePath = regexp.MustCompile(`^/collections/[^/]+/points$`)

// enrichHarness is a gateway on an Enrichment attempt. Its fake Qdrant answers
// the retrieve (POST .../points) from points, by storage id, and records every
// request as fakeQdrant does.
type enrichHarness struct {
	*harness
	mu             sync.Mutex
	points         map[string]map[string]any
	retrieveStatus int
	order          []string
	puts           []string
	putErr         error
	settErr        error
	doc            EnrichmentDocument
	docErr         error
	existsErr      error
	written        []string
	rows           int64
	leaseAlive     bool
	decisions      *memDecisions
	exists         map[string]bool
}

func enrichmentAttempt(vision bool) Attempt {
	a := Attempt{TenantID: testTenant, Collection: testCollection, KBID: "kb1", DocID: "doc1", TaskID: "enrich1", DocEnabled: true,
		ObjectKeys: [][2]string{{"kb1", "crop1"}},
		Enrichment: &EnrichmentAttempt{Generation: testGeneration, ExpectedVersion: expectedVersion,
			TextChunkIDs: []string{member1, member2, member3}, VisionPointIDs: []string{region1, region2}}}
	if vision {
		a.VisionCollection = visionTestCollection
		a.VisionSettings = map[string]string{"vision_quantization": "none", "vision_sparse_mode": "sentence_transformers",
			"vision_sparse_model_id": "naver/splade-v3-distilbert", "vision_retrieval_id": "m@i@p"}
	}
	return a
}

func newEnrichHarness(t *testing.T, attempt Attempt) *enrichHarness {
	t.Helper()
	h := &harness{qdrant: &fakeQdrant{}, state: &memState{rows: map[string]StateRow{}}, tasks: &memTasks{ids: map[string]*string{}}}
	eh := &enrichHarness{harness: h, points: map[string]map[string]any{}, leaseAlive: true, rows: 1,
		decisions: &memDecisions{rows: map[string]Decision{}}, exists: map[string]bool{},
		doc: EnrichmentDocument{Completed: true, Generation: testGeneration, Done: true}}
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		eh.mu.Lock()
		eh.order = append(eh.order, "qdrant")
		status := eh.retrieveStatus
		eh.mu.Unlock()
		if r.Method != http.MethodPost || !retrievePath.MatchString(r.URL.Path) {
			h.qdrant.ServeHTTP(w, r)
			return
		}
		body, _ := io.ReadAll(r.Body)
		h.qdrant.mu.Lock()
		h.qdrant.requests = append(h.qdrant.requests, recordedRequest{r.Method, r.URL.Path, r.URL.RawQuery, string(body)})
		h.qdrant.mu.Unlock()
		if status != 0 {
			w.WriteHeader(status)
			return
		}
		var req struct {
			IDs []any `json:"ids"`
		}
		_ = json.Unmarshal(body, &req)
		result := []map[string]any{}
		eh.mu.Lock()
		for _, id := range req.IDs {
			if payload, ok := eh.points[fmt.Sprint(id)]; ok {
				result = append(result, map[string]any{"id": id, "payload": payload})
			}
		}
		eh.mu.Unlock()
		writeJSON(w, map[string]any{"result": result, "status": "ok"})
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
	g.PutObject = func(_ context.Context, bucket, key string, _ []byte) error {
		eh.mu.Lock()
		defer eh.mu.Unlock()
		eh.puts = append(eh.puts, bucket+"/"+key)
		return eh.putErr
	}
	g.GetObject = func(_ context.Context, bucket, key string) ([]byte, error) { return []byte(bucket + "/" + key), nil }
	g.VisionSettings = func(_ context.Context, _ map[string]string) error {
		eh.mu.Lock()
		defer eh.mu.Unlock()
		eh.order = append(eh.order, "settings")
		return eh.settErr
	}
	g.Document = func(context.Context) (EnrichmentDocument, error) {
		eh.mu.Lock()
		defer eh.mu.Unlock()
		return eh.doc, eh.docErr
	}
	g.WriteVersion = func(_ context.Context, version string) (int64, error) {
		eh.mu.Lock()
		defer eh.mu.Unlock()
		eh.written = append(eh.written, version)
		return eh.rows, nil
	}
	g.LeaseAlive = func() bool {
		eh.mu.Lock()
		defer eh.mu.Unlock()
		return eh.leaseAlive
	}
	g.Decisions = eh.decisions
	g.ObjectExists = func(_ context.Context, bucket, key string) (bool, error) {
		return eh.exists[bucket+"/"+key], eh.existsErr
	}
	h.gateway = g
	h.server = httptest.NewServer(g)
	t.Cleanup(h.server.Close)
	return eh
}

// refusal is the reason of the attempt's first refusal, or "".
func (h *harness) refusal() string {
	var refusal *Refusal
	if errors.As(h.gateway.Refusal(), &refusal) {
		return refusal.Reason
	}
	return ""
}

func (h *harness) qdrantRequests() []recordedRequest {
	h.qdrant.mu.Lock()
	defer h.qdrant.mu.Unlock()
	return append([]recordedRequest(nil), h.qdrant.requests...)
}

func textVectorMap(t *testing.T) map[string]any {
	t.Helper()
	var v map[string]any
	if err := json.Unmarshal([]byte(textVectors), &v); err != nil {
		t.Fatal(err)
	}
	return v
}

func anyList(ids ...string) []any {
	out := make([]any, 0, len(ids))
	for _, id := range ids {
		out = append(out, id)
	}
	return out
}

// groupPoint is the fork's ordinary group point (build_and_index_ordinary_groups)
// with the keys the gateway checks and the extras it forwards.
func groupPoint(t *testing.T, gid string, members []string, mutate func(p map[string]any)) map[string]any {
	t.Helper()
	payload := map[string]any{"id": gid, "doc_id": "doc1", "kb_id": "kb1", "docnm_kwd": "doc.pdf",
		visionScopeField: "group", groupIDField: gid, groupKindField: "figure", groupOrdField: 0, "artifact_group_n": len(members),
		visionSourceField: anyList(members...), "available_int": 1, "img_id": "", "display_img_id": "",
		"display_members_json": "{}", "content_with_weight": "joined ocr", "text_lexical_generation_kwd": "g1"}
	point := map[string]any{"id": visionStorageID(gid), "payload": payload, "vector": textVectorMap(t)}
	if mutate != nil {
		mutate(point)
	}
	return point
}

// visionGroupPoint is the fork's vision group point (build_and_index_vision_groups).
func visionGroupPoint(t *testing.T, gid string, members, regions []string, mutate func(p map[string]any)) map[string]any {
	t.Helper()
	point := groupPoint(t, gid, members, nil)
	payloadOf(point)[groupRegionsField] = anyList(regions...)
	point["vector"] = map[string]any{"vision_dense": []any{[]any{0.1, 0.2}}, "vision_late": []any{[]any{0.1, 0.2}},
		"sparse": map[string]any{"indices": []any{1}, "values": []any{0.5}}}
	if mutate != nil {
		mutate(point)
	}
	return point
}

func (h *enrichHarness) putPanel(t *testing.T, key string) int {
	t.Helper()
	code, _ := h.request(t, http.MethodPost, "/objects/put?bucket=kb1&key="+key, jpegBytes)
	return code
}

// P13, P13a, P14, P16, P50: the W1 group upsert and its refusals.
func TestEnrichmentGroupUpsert(t *testing.T) {
	t.Run("admitted", func(t *testing.T) {
		h := newEnrichHarness(t, enrichmentAttempt(false))
		body := upsertBody(t, groupPoint(t, groupA, []string{member1, member2}, nil))
		if code, resp := h.request(t, http.MethodPut, textPointsPath, body); code != 200 {
			t.Fatalf("group upsert = %d %s", code, resp)
		}
		got := h.qdrantRequests()
		if len(got) != 1 || got[0].Body != string(body) || got[0].Path != "/collections/"+testCollection+"/points" {
			t.Fatalf("forwarded %+v", got)
		}
		if ids := h.gateway.Upserted(); len(ids) != 1 || ids[0] != pointKey(visionStorageID(groupA)) {
			t.Fatalf("journal = %v", ids)
		}
	})
	for name, c := range map[string]struct {
		mutate func(p map[string]any)
		reason string
	}{
		"members as storage ids": {func(p map[string]any) {
			payloadOf(p)[visionSourceField] = anyList(visionStorageID(member1), visionStorageID(member2))
		}, "member outside"},
		"foreign member": {func(p map[string]any) { payloadOf(p)[visionSourceField] = anyList(member1, foreignChunk) }, "member outside"},
		"members key without _kwd": {func(p map[string]any) {
			delete(payloadOf(p), visionSourceField)
			payloadOf(p)["source_chunk_ids"] = anyList(member1, member2)
		}, "source_chunk_ids_kwd missing"},
		"empty members":       {func(p map[string]any) { payloadOf(p)[visionSourceField] = []any{} }, "source_chunk_ids_kwd missing"},
		"scope missing":       {func(p map[string]any) { delete(payloadOf(p), visionScopeField) }, "vision_scope_kwd is not group"},
		"r0 scope key":        {func(p map[string]any) { delete(payloadOf(p), visionScopeField); payloadOf(p)["vision_scope"] = "group" }, "vision_scope_kwd is not group"},
		"img_id set":          {func(p map[string]any) { payloadOf(p)["img_id"] = "kb1-x" }, "img_id is not empty"},
		"img_id missing":      {func(p map[string]any) { delete(payloadOf(p), "img_id") }, "img_id missing"},
		"available string":    {func(p map[string]any) { payloadOf(p)["available_int"] = "1" }, "available_int is not the number 1"},
		"available 0":         {func(p map[string]any) { payloadOf(p)["available_int"] = 0 }, "available_int is not the number 1"},
		"raw gid as point id": {func(p map[string]any) { p["id"] = groupA }, "point id is not uuid5"},
		"group id differs":    {func(p map[string]any) { payloadOf(p)[groupIDField] = groupB }, "artifact_group_id is not the payload id"},
		"kind missing":        {func(p map[string]any) { delete(payloadOf(p), groupKindField) }, "artifact_group_kind missing"},
		"foreign document":    {func(p map[string]any) { payloadOf(p)["doc_id"] = "doc2" }, "outside this attempt"},
		"foreign dataset":     {func(p map[string]any) { payloadOf(p)["kb_id"] = "kb2" }, "outside this attempt"},
		"not a 16-hex id": {func(p map[string]any) {
			payloadOf(p)["id"] = "group-1"
			payloadOf(p)[groupIDField] = "group-1"
			p["id"] = visionStorageID("group-1")
		}, "16-hex group id"},
		"display missing": {func(p map[string]any) { delete(payloadOf(p), "display_img_id") }, "display_img_id missing"},
		"partial vectors": {func(p map[string]any) { delete(p["vector"].(map[string]any), "sparse") }, "all three or none"},
	} {
		t.Run(name, func(t *testing.T) {
			h := newEnrichHarness(t, enrichmentAttempt(false))
			body := upsertBody(t, groupPoint(t, groupA, []string{member1, member2}, c.mutate))
			if code, _ := h.request(t, http.MethodPut, textPointsPath, body); code/100 == 2 {
				t.Fatal("admitted")
			}
			if reason := h.refusal(); !strings.Contains(reason, c.reason) {
				t.Fatalf("refusal %q does not name %q", reason, c.reason)
			}
			if len(h.qdrantRequests()) != 0 || len(h.gateway.Upserted()) != 0 {
				t.Fatal("a refused upsert reached Qdrant or the journal")
			}
		})
	}
}

// P15, P26, P27: the display panel object and the group that names it.
func TestEnrichmentDisplayPanel(t *testing.T) {
	key := groupA + ".display.v3"
	t.Run("group naming an unstored panel refused", func(t *testing.T) {
		h := newEnrichHarness(t, enrichmentAttempt(false))
		body := upsertBody(t, groupPoint(t, groupA, []string{member1}, func(p map[string]any) { payloadOf(p)["display_img_id"] = "kb1-" + key }))
		if code, _ := h.request(t, http.MethodPut, textPointsPath, body); code/100 == 2 {
			t.Fatal("admitted a display image this attempt did not put")
		}
		if !strings.Contains(h.refusal(), "display panel was not put") {
			t.Fatalf("refusal %q", h.refusal())
		}
	})
	t.Run("stored panel then group admitted", func(t *testing.T) {
		h := newEnrichHarness(t, enrichmentAttempt(false))
		if code := h.putPanel(t, key); code != 200 {
			t.Fatalf("panel put = %d", code)
		}
		if len(h.puts) != 1 || h.puts[0] != "kb1/"+key {
			t.Fatalf("puts %v", h.puts)
		}
		body := upsertBody(t, groupPoint(t, groupA, []string{member1}, func(p map[string]any) { payloadOf(p)["display_img_id"] = "kb1-" + key }))
		if code, resp := h.request(t, http.MethodPut, textPointsPath, body); code != 200 {
			t.Fatalf("group with its panel = %d %s", code, resp)
		}
		// _stitch_group_display puts the panel under the group's own gid: another
		// group may not name it, even though this attempt stored it.
		other := upsertBody(t, groupPoint(t, groupB, []string{member2}, func(p map[string]any) { payloadOf(p)["display_img_id"] = "kb1-" + key }))
		if code, _ := h.request(t, http.MethodPut, textPointsPath, other); code/100 == 2 {
			t.Fatal("group naming another group's panel admitted")
		}
		if !strings.Contains(h.refusal(), "of this group") {
			t.Fatalf("refusal %q", h.refusal())
		}
		if code, _ := h.request(t, http.MethodPut, textPointsPath, upsertBody(t, groupPoint(t, groupA, []string{member1}, func(p map[string]any) { payloadOf(p)["display_img_id"] = "kb2-" + key }))); code/100 == 2 {
			t.Fatal("display image of another dataset admitted")
		}
		// A re-upsert of the same group (the fork's insert retry) still names its panel.
		if code, _ := h.request(t, http.MethodPut, textPointsPath, body); code != 200 {
			t.Fatalf("re-upsert = %d", code)
		}
	})
	t.Run("journaled before store", func(t *testing.T) {
		h := newEnrichHarness(t, enrichmentAttempt(false))
		h.putErr = errors.New("store down")
		if code := h.putPanel(t, key); code/100 == 2 {
			t.Fatal("failed put reported success")
		}
		if len(h.puts) != 1 {
			t.Fatalf("store called %d times", len(h.puts))
		}
		// The journal (the coordinator's inventory row precedes the store the same
		// way) holds the key although the store failed; it is never in putStored.
		h.gateway.mu.Lock()
		_, journaled := h.gateway.putJournal[[2]string{"kb1", key}]
		_, stored := h.gateway.putStored[[2]string{"kb1", key}]
		h.gateway.mu.Unlock()
		if !journaled || stored {
			t.Fatalf("journaled %v, stored %v", journaled, stored)
		}
		// This kind has no compensation (design §3): Compensate refuses and removes nothing.
		if err := h.gateway.Stop(context.Background()); err != nil {
			t.Fatal(err)
		}
		if err := h.gateway.Compensate(context.Background()); err == nil || len(h.removed) != 0 {
			t.Fatalf("compensation of an enrichment attempt: err %v, removed %v", err, h.removed)
		}
	})
	t.Run("foreign key", func(t *testing.T) {
		h := newEnrichHarness(t, enrichmentAttempt(false))
		for _, bad := range []string{"foo.jpg", groupA + ".display.v2", groupA, "kb1-" + key, visionUnitHash("vision::doc1::1")} {
			if code := h.putPanel(t, bad); code/100 == 2 {
				t.Fatalf("put of %q admitted", bad)
			}
		}
		if code, _ := h.request(t, http.MethodPost, "/objects/put?bucket=kb2&key="+key, jpegBytes); code/100 == 2 {
			t.Fatal("put into another bucket admitted")
		}
		if h.gateway.Refusal() == nil || len(h.puts) != 0 {
			t.Fatal("a refused put was not recorded or reached the store")
		}
	})
}

// P17: the same W1 body on an index attempt takes the existing path.
func TestEnrichmentBodyOnIndexAttemptRefused(t *testing.T) {
	h := newHarness(t, true)
	body := upsertBody(t, groupPoint(t, groupA, []string{"89ec5e71634ee480"}, nil))
	if code, _ := h.request(t, http.MethodPut, textPointsPath, body); code/100 == 2 {
		t.Fatal("group point admitted on an index attempt")
	}
	if h.refusal() != "point id outside this attempt" {
		t.Fatalf("refusal %q", h.refusal())
	}
}

// P59 (gateway half): the heading-prefix rollback re-upserts an existing chunk.
func TestEnrichmentRefusesHeadingPrefixRollbackByName(t *testing.T) {
	h := newEnrichHarness(t, enrichmentAttempt(false))
	if code, _ := h.request(t, http.MethodPut, textPointsPath, []byte(upsertFor(t, member1, "kb1", "doc1", "1"))); code/100 == 2 {
		t.Fatal("re-upsert of a document chunk admitted")
	}
	if !strings.Contains(h.refusal(), "heading-prefix rollback") {
		t.Fatalf("refusal %q", h.refusal())
	}
}

// P18, P18a, P18b, P19: the W2 vision group upsert.
func TestEnrichmentVisionGroupUpsert(t *testing.T) {
	t.Run("admitted", func(t *testing.T) {
		h := newEnrichHarness(t, enrichmentAttempt(true))
		withGlobal := visionGroupPoint(t, groupA, []string{member1, member2}, []string{region1, region2}, func(p map[string]any) {
			p["vector"].(map[string]any)["vision_global"] = []any{0.1, 0.2}
		})
		if code, resp := h.request(t, http.MethodPut, visionPoints, upsertBody(t, withGlobal)); code != 200 {
			t.Fatalf("vision group = %d %s", code, resp)
		}
		if code, resp := h.request(t, http.MethodPut, visionPoints, upsertBody(t, visionGroupPoint(t, groupB, []string{member3}, []string{region1}, nil))); code != 200 {
			t.Fatalf("vision group without vision_global = %d %s", code, resp)
		}
		if len(h.order) < 2 || h.order[0] != "settings" || h.order[1] != "qdrant" {
			t.Fatalf("order %v: the settings gate must run before the body is forwarded", h.order)
		}
		if ids := h.gateway.VisionUpserted(); len(ids) != 2 {
			t.Fatalf("vision journal %v", ids)
		}
	})
	for name, c := range map[string]struct {
		mutate func(p map[string]any)
		reason string
	}{
		"regions as storage ids": {func(p map[string]any) { payloadOf(p)[groupRegionsField] = anyList(visionStorageID(region1)) }, "region outside"},
		"foreign region":         {func(p map[string]any) { payloadOf(p)[groupRegionsField] = anyList(region1, foreignChunk) }, "region outside"},
		"regions missing":        {func(p map[string]any) { delete(payloadOf(p), groupRegionsField) }, "artifact_group_region_ids missing"},
		"no sparse":              {func(p map[string]any) { delete(p["vector"].(map[string]any), "sparse") }, "vision_dense, vision_late and sparse"},
		"extra vector":           {func(p map[string]any) { p["vector"].(map[string]any)["foo"] = []any{0.1} }, "vision_dense, vision_late and sparse"},
		"text vectors":           {func(p map[string]any) { p["vector"] = textVectorMap(t) }, "vision_dense, vision_late and sparse"},
		"member outside":         {func(p map[string]any) { payloadOf(p)[visionSourceField] = anyList(foreignChunk) }, "member outside"},
	} {
		t.Run(name, func(t *testing.T) {
			h := newEnrichHarness(t, enrichmentAttempt(true))
			body := upsertBody(t, visionGroupPoint(t, groupA, []string{member1}, []string{region1}, c.mutate))
			if code, _ := h.request(t, http.MethodPut, visionPoints, body); code/100 == 2 {
				t.Fatal("admitted")
			}
			if reason := h.refusal(); !strings.Contains(reason, c.reason) {
				t.Fatalf("refusal %q does not name %q", reason, c.reason)
			}
		})
	}
	t.Run("settings fence before body", func(t *testing.T) {
		h := newEnrichHarness(t, enrichmentAttempt(true))
		h.settErr = Verdict(errors.New("vision_quantization changed"))
		body := upsertBody(t, visionGroupPoint(t, groupA, []string{member1}, []string{region1}, nil))
		if code, _ := h.request(t, http.MethodPut, visionPoints, body); code/100 == 2 {
			t.Fatal("admitted under a refused settings snapshot")
		}
		if !strings.Contains(h.refusal(), "vision settings refused") || len(h.qdrantRequests()) != 0 || len(h.gateway.VisionUpserted()) != 0 {
			t.Fatalf("refusal %q, qdrant %v, journal %v", h.refusal(), h.qdrantRequests(), h.gateway.VisionUpserted())
		}
	})
	t.Run("vision group on the text collection refused", func(t *testing.T) {
		h := newEnrichHarness(t, enrichmentAttempt(true))
		body := upsertBody(t, visionGroupPoint(t, groupA, []string{member1}, []string{region1}, nil))
		if code, _ := h.request(t, http.MethodPut, textPointsPath, body); code/100 == 2 {
			t.Fatal("vision vectors admitted on the text collection")
		}
	})
}

// P20, P21, P22: deletes of points this attempt did not write (W3 text twin,
// W4 stale-group GC), judged by the stored payload.
func TestEnrichmentDelete(t *testing.T) {
	stale := "cccccccccccccccc"
	setup := func(t *testing.T) *enrichHarness {
		h := newEnrichHarness(t, enrichmentAttempt(true))
		h.points[visionStorageID(groupB)] = map[string]any{"kb_id": "kb1", "doc_id": "doc1", visionScopeField: "group", groupIDField: groupB}
		h.points[visionStorageID(member1)] = map[string]any{"kb_id": "kb1", "doc_id": "doc1", "content_with_weight": "tier0"}
		h.points[visionStorageID(stale)] = map[string]any{"kb_id": "kb1", "doc_id": "doc2", visionScopeField: "group", groupIDField: stale}
		h.points[visionStorageID("dddddddddddddddd")] = map[string]any{"kb_id": "kb2", "doc_id": "doc1", visionScopeField: "group"}
		return h
	}
	del := func(t *testing.T, h *enrichHarness, collection string, ids ...string) int {
		t.Helper()
		body, _ := json.Marshal(map[string]any{"points": anyList(ids...)})
		code, _ := h.request(t, http.MethodPost, "/qdrant/collections/"+collection+"/points/delete?wait=true", body)
		return code
	}
	t.Run("group of this document", func(t *testing.T) {
		h := setup(t)
		if code := del(t, h, testCollection, visionStorageID(groupB)); code != 200 {
			t.Fatalf("delete = %d (%s)", code, h.refusal())
		}
		got := h.qdrantRequests()
		if len(got) != 2 || got[0].Method != http.MethodPost || got[0].Path != "/collections/"+testCollection+"/points" ||
			!strings.Contains(got[0].Body, visionStorageID(groupB)) || got[1].Path != "/collections/"+testCollection+"/points/delete" {
			t.Fatalf("expected a retrieve then the delete, got %+v", got)
		}
		if code := del(t, h, visionTestCollection, visionStorageID(groupB)); code != 200 {
			t.Fatalf("vision delete = %d", code)
		}
	})
	t.Run("missing point", func(t *testing.T) {
		h := setup(t)
		if code := del(t, h, testCollection, visionStorageID(groupA)); code != 200 {
			t.Fatalf("delete of an absent point = %d", code)
		}
	})
	t.Run("journaled point needs no retrieve", func(t *testing.T) {
		h := setup(t)
		if code, _ := h.request(t, http.MethodPut, textPointsPath, upsertBody(t, groupPoint(t, groupA, []string{member1}, nil))); code != 200 {
			t.Fatal("upsert refused")
		}
		if code := del(t, h, testCollection, visionStorageID(groupA)); code != 200 {
			t.Fatalf("delete = %d", code)
		}
		for _, r := range h.qdrantRequests() {
			if r.Method == http.MethodPost && retrievePath.MatchString(r.Path) {
				t.Fatal("a journaled id was retrieved")
			}
		}
	})
	for name, c := range []struct {
		name, id string
	}{{"tier0 chunk", visionStorageID(member1)}, {"foreign group", visionStorageID(stale)}, {"foreign dataset group", visionStorageID("dddddddddddddddd")}} {
		t.Run(c.name, func(t *testing.T) {
			h := setup(t)
			if code := del(t, h, testCollection, c.id); code/100 == 2 {
				t.Fatalf("%d: %s admitted", name, c.name)
			}
			if !strings.Contains(h.refusal(), "not a group of this document") {
				t.Fatalf("refusal %q", h.refusal())
			}
			for _, r := range h.qdrantRequests() {
				if strings.HasSuffix(r.Path, "/points/delete") {
					t.Fatal("refused delete forwarded")
				}
			}
		})
	}
	t.Run("one foreign id refuses the batch", func(t *testing.T) {
		h := setup(t)
		if code := del(t, h, testCollection, visionStorageID(groupB), visionStorageID(member1)); code/100 == 2 {
			t.Fatal("batch with a tier0 chunk admitted")
		}
	})
	t.Run("backend failure", func(t *testing.T) {
		h := setup(t)
		h.retrieveStatus = 500
		if code := del(t, h, testCollection, visionStorageID(groupB)); code != http.StatusBadGateway {
			t.Fatalf("delete under a failing retrieve = %d", code)
		}
		if h.gateway.Refusal() != nil || h.gateway.BackendFailure() == "" {
			t.Fatalf("refusal %v, backend %q", h.gateway.Refusal(), h.gateway.BackendFailure())
		}
	})
	t.Run("index attempt still refuses unwritten ids", func(t *testing.T) {
		h := newHarness(t, true)
		if code := h.do(t, http.MethodPost, "/qdrant/collections/"+testCollection+"/points/delete", fmt.Sprintf(`{"points":[%q]}`, visionStorageID(groupB))); code/100 == 2 {
			t.Fatal("index attempt admitted a delete it did not write")
		}
		if len(h.qdrantRequests()) != 0 {
			t.Fatal("index attempt retrieved the point")
		}
	})
}

// P23, P23a, P24: the member stamp (W5).
func TestEnrichmentMemberStamp(t *testing.T) {
	stamp := func(points []any, payload map[string]any) []byte {
		b, _ := json.Marshal(map[string]any{"points": points, "payload": payload})
		return b
	}
	path := func(collection string) string {
		return "/qdrant/collections/" + collection + "/points/payload?wait=true"
	}
	withGroup := func(t *testing.T, vision bool) *enrichHarness {
		t.Helper()
		h := newEnrichHarness(t, enrichmentAttempt(true))
		var code int
		if vision {
			code, _ = h.request(t, http.MethodPut, visionPoints, upsertBody(t, visionGroupPoint(t, groupA, []string{member1, member2}, []string{region1}, nil)))
		} else {
			code, _ = h.request(t, http.MethodPut, textPointsPath, upsertBody(t, groupPoint(t, groupA, []string{member1, member2}, nil)))
		}
		if code != 200 {
			t.Fatalf("group upsert = %d", code)
		}
		return h
	}
	t.Run("admitted", func(t *testing.T) {
		h := withGroup(t, false)
		body := stamp(anyList(visionStorageID(member1)), map[string]any{groupIDField: groupA, groupOrdField: 0})
		if code, resp := h.request(t, http.MethodPost, path(testCollection), body); code != 200 {
			t.Fatalf("stamp = %d %s", code, resp)
		}
		got := h.qdrantRequests()
		if last := got[len(got)-1]; last.Path != "/collections/"+testCollection+"/points/payload" || last.Body != string(body) || last.Query != "wait=true" {
			t.Fatalf("forwarded %+v", last)
		}
		if code, _ := h.request(t, http.MethodPost, path(testCollection), stamp(anyList(visionStorageID(member2)), map[string]any{groupIDField: groupA, groupOrdField: 1})); code != 200 {
			t.Fatal("second member refused")
		}
	})
	t.Run("vision group stamps the text index", func(t *testing.T) {
		h := withGroup(t, true)
		if code, _ := h.request(t, http.MethodPost, path(testCollection), stamp(anyList(visionStorageID(member1)), map[string]any{groupIDField: groupA, groupOrdField: 0})); code != 200 {
			t.Fatal("stamp of a vision group's member refused")
		}
	})
	for name, c := range map[string]struct {
		points  []any
		payload map[string]any
		reason  string
	}{
		"external point id": {anyList(member1), map[string]any{groupIDField: groupA, groupOrdField: 0}, "outside the document's text chunks"},
		"foreign chunk":     {anyList(visionStorageID(foreignChunk)), map[string]any{groupIDField: groupA, groupOrdField: 0}, "outside the document's text chunks"},
		"group's own id":    {anyList(visionStorageID(groupA)), map[string]any{groupIDField: groupA, groupOrdField: 0}, "outside the document's text chunks"},
		"unjournaled gid":   {anyList(visionStorageID(member1)), map[string]any{groupIDField: groupB, groupOrdField: 0}, "did not write"},
		"extra key":         {anyList(visionStorageID(member1)), map[string]any{groupIDField: groupA, groupOrdField: 0, groupKindField: "figure"}, "exactly artifact_group_id and artifact_group_ord"},
		"missing ordinal":   {anyList(visionStorageID(member1)), map[string]any{groupIDField: groupA}, "exactly artifact_group_id and artifact_group_ord"},
		"negative ordinal":  {anyList(visionStorageID(member1)), map[string]any{groupIDField: groupA, groupOrdField: -1}, "non-negative integer"},
		"string ordinal":    {anyList(visionStorageID(member1)), map[string]any{groupIDField: groupA, groupOrdField: "0"}, "not a number"},
		"empty points":      {[]any{}, map[string]any{groupIDField: groupA, groupOrdField: 0}, "must list point ids"},
	} {
		t.Run(name, func(t *testing.T) {
			h := withGroup(t, false)
			if code, _ := h.request(t, http.MethodPost, path(testCollection), stamp(c.points, c.payload)); code/100 == 2 {
				t.Fatal("admitted")
			}
			if !strings.Contains(h.refusal(), c.reason) {
				t.Fatalf("refusal %q does not name %q", h.refusal(), c.reason)
			}
		})
	}
	t.Run("vision collection", func(t *testing.T) {
		h := withGroup(t, true)
		if code, _ := h.request(t, http.MethodPost, path(visionTestCollection), stamp(anyList(visionStorageID(member1)), map[string]any{groupIDField: groupA, groupOrdField: 0})); code/100 == 2 {
			t.Fatal("stamp admitted on the vision collection")
		}
	})
	t.Run("set payload with filter refused", func(t *testing.T) {
		h := withGroup(t, false)
		body := []byte(`{"filter":{"must":[]},"payload":{"artifact_group_id":"` + groupA + `","artifact_group_ord":0}}`)
		if code, _ := h.request(t, http.MethodPost, path(testCollection), body); code/100 == 2 {
			t.Fatal("filter-scoped payload write admitted")
		}
	})
}

// P25: the stamp clear (W6).
func TestEnrichmentStampClear(t *testing.T) {
	clear := func(points []any, keys ...string) []byte {
		b, _ := json.Marshal(map[string]any{"points": points, "keys": anyList(keys...)})
		return b
	}
	path := "/qdrant/collections/" + testCollection + "/points/payload/delete?wait=true"
	t.Run("admitted", func(t *testing.T) {
		h := newEnrichHarness(t, enrichmentAttempt(false))
		body := clear(anyList(visionStorageID(member1)), groupIDField, groupOrdField)
		if code, resp := h.request(t, http.MethodPost, path, body); code != 200 {
			t.Fatalf("clear = %d %s", code, resp)
		}
		if got := h.qdrantRequests(); len(got) != 1 || got[0].Body != string(body) {
			t.Fatalf("forwarded %+v", got)
		}
		if code, _ := h.request(t, http.MethodPost, path, clear(anyList(visionStorageID(member2)), groupOrdField, groupIDField)); code != 200 {
			t.Fatal("keys in the other order refused")
		}
	})
	for name, c := range map[string]struct {
		body   []byte
		reason string
	}{
		"third key":            {clear(anyList(visionStorageID(member1)), groupIDField, groupOrdField, groupKindField), "exactly"},
		"one key":              {clear(anyList(visionStorageID(member1)), groupIDField), "exactly"},
		"repeated key":         {clear(anyList(visionStorageID(member1)), groupIDField, groupIDField), "exactly"},
		"one illegal key":      {clear(anyList(visionStorageID(member1)), groupIDField, groupKindField), "exactly"},
		"two illegal keys":     {clear(anyList(visionStorageID(member1)), groupKindField, "docnm_kwd"), "exactly"},
		"other document chunk": {clear(anyList(visionStorageID(foreignChunk)), groupIDField, groupOrdField), "outside the document's text chunks"},
		"external id":          {clear(anyList(member1), groupIDField, groupOrdField), "outside the document's text chunks"},
	} {
		t.Run(name, func(t *testing.T) {
			h := newEnrichHarness(t, enrichmentAttempt(false))
			if code, _ := h.request(t, http.MethodPost, path, c.body); code/100 == 2 {
				t.Fatal("admitted")
			}
			if !strings.Contains(h.refusal(), c.reason) {
				t.Fatalf("refusal %q", h.refusal())
			}
		})
	}
	t.Run("vision collection", func(t *testing.T) {
		h := newEnrichHarness(t, enrichmentAttempt(true))
		if code, _ := h.request(t, http.MethodPost, "/qdrant/collections/"+visionTestCollection+"/points/payload/delete", clear(anyList(visionStorageID(member1)), groupIDField, groupOrdField)); code/100 == 2 {
			t.Fatal("clear admitted on the vision collection")
		}
	})
}

// P28: the retrieve is a read of an enrichment attempt on both collections.
func TestEnrichmentRetrieve(t *testing.T) {
	body := []byte(`{"ids":["` + visionStorageID(member1) + `"],"with_payload":true,"with_vectors":false}`)
	h := newEnrichHarness(t, enrichmentAttempt(true))
	for _, collection := range []string{testCollection, visionTestCollection} {
		if code, _ := h.request(t, http.MethodPost, "/qdrant/collections/"+collection+"/points", body); code != 200 {
			t.Fatalf("retrieve on %s = %d", collection, code)
		}
	}
	if got := h.qdrantRequests(); len(got) != 2 || got[0].Body != string(body) {
		t.Fatalf("forwarded %+v", got)
	}
	index := newHarness(t, true)
	if code := index.do(t, http.MethodPost, "/qdrant/collections/"+testCollection+"/points", string(body)); code/100 == 2 {
		t.Fatal("retrieve admitted on an index attempt")
	}
	if len(index.qdrantRequests()) != 0 {
		t.Fatal("refused retrieve forwarded")
	}
	dry := enrichmentAttempt(false)
	dry.Enrichment.DryRun = true
	d := newEnrichHarness(t, dry)
	if code, _ := d.request(t, http.MethodPost, "/qdrant/collections/"+testCollection+"/points", body); code != 200 {
		t.Fatalf("retrieve on a dry run = %d", code)
	}
}

// Vision-off enrichment: the GC asks whether the dataset's vision collection
// exists on every run; the read is admitted, its mutations are not.
func TestEnrichmentVisionExistsReadWithoutVisionCollection(t *testing.T) {
	h := newEnrichHarness(t, enrichmentAttempt(false))
	if code, _ := h.read(t, http.MethodGet, "/qdrant/collections/"+visionTestCollection+"/exists"); code != 200 {
		t.Fatalf("vision exists = %d", code)
	}
	if code, _ := h.request(t, http.MethodPost, "/qdrant/collections/"+visionTestCollection+"/points/scroll", []byte(`{"limit":1}`)); code != 200 {
		t.Fatalf("vision scroll = %d", code)
	}
	if code, _ := h.request(t, http.MethodPut, "/qdrant/collections/"+visionTestCollection+"/points", upsertBody(t, visionGroupPoint(t, groupA, []string{member1}, []string{region1}, nil))); code/100 == 2 {
		t.Fatal("vision write admitted without a vision collection on the attempt")
	}
	if code, _ := h.read(t, http.MethodGet, "/qdrant/collections/"+legacyVision+"/exists"); code/100 == 2 {
		t.Fatal("legacy vision collection read admitted")
	}
	if h.gateway.Refusal() == nil {
		t.Fatal("refusals not recorded")
	}
}

// P29, P57: the version stamp (W8) and the document read behind it.
func TestEnrichmentVersionStamp(t *testing.T) {
	put := func(t *testing.T, h *enrichHarness, version string) (int, string) {
		t.Helper()
		return h.request(t, http.MethodPut, "/enrichment/version", []byte(`{"version":"`+version+`"}`))
	}
	t.Run("written", func(t *testing.T) {
		h := newEnrichHarness(t, enrichmentAttempt(false))
		code, body := put(t, h, expectedVersion)
		if code != 200 || strings.TrimSpace(body) != `{"updated":1}` {
			t.Fatalf("stamp = %d %s", code, body)
		}
		if len(h.written) != 1 || h.written[0] != expectedVersion || h.gateway.Stamp() != expectedVersion {
			t.Fatalf("written %v, stamp %q", h.written, h.gateway.Stamp())
		}
	})
	t.Run("already stamped", func(t *testing.T) {
		h := newEnrichHarness(t, enrichmentAttempt(false))
		h.rows = 0
		h.doc.Version = expectedVersion
		if code, body := put(t, h, expectedVersion); code != 200 || strings.TrimSpace(body) != `{"updated":0}` {
			t.Fatalf("stamp = %d %s", code, body)
		}
		if h.gateway.Stamp() != expectedVersion {
			t.Fatal("a 0-rows stamp of the stored value is a stamp")
		}
	})
	t.Run("changed generation", func(t *testing.T) {
		h := newEnrichHarness(t, enrichmentAttempt(false))
		h.doc.Generation = "gen2"
		code, body := put(t, h, expectedVersion)
		if code != http.StatusConflict || !staleBody(body) {
			t.Fatalf("stamp under a newer parse = %d %q", code, body)
		}
		req, _ := http.NewRequest(http.MethodPut, h.server.URL+"/enrichment/version", strings.NewReader(`{"version":"`+expectedVersion+`"}`))
		resp, err := h.server.Client().Do(req)
		if err != nil {
			t.Fatal(err)
		}
		resp.Body.Close()
		if resp.StatusCode != http.StatusConflict || resp.Header.Get("Content-Type") != "application/json" {
			t.Fatalf("stale answer = %d %q", resp.StatusCode, resp.Header.Get("Content-Type"))
		}
		if len(h.written) != 0 || h.gateway.Stamp() != "" || h.gateway.Refusal() != nil {
			t.Fatalf("written %v, stamp %q, refusal %v", h.written, h.gateway.Stamp(), h.gateway.Refusal())
		}
	})
	for name, doc := range map[string]EnrichmentDocument{
		"task not completed": {Completed: false, Generation: testGeneration, Done: true},
		"document not done":  {Completed: true, Generation: testGeneration, Done: false},
	} {
		t.Run(name, func(t *testing.T) {
			h := newEnrichHarness(t, enrichmentAttempt(false))
			h.doc = doc
			if code, body := put(t, h, expectedVersion); code != http.StatusConflict || !staleBody(body) {
				t.Fatalf("stamp = %d %q", code, body)
			}
			if len(h.written) != 0 || h.gateway.Refusal() != nil {
				t.Fatalf("written %v, refusal %v", h.written, h.gateway.Refusal())
			}
		})
	}
	for name, version := range map[string]string{"other version": "7.other", "invalid text": "7.vlm1 abc!", "empty": ""} {
		t.Run(name, func(t *testing.T) {
			h := newEnrichHarness(t, enrichmentAttempt(false))
			if code, _ := put(t, h, version); code != http.StatusForbidden {
				t.Fatalf("stamp of %q = %d", version, code)
			}
			if len(h.written) != 0 || h.gateway.Refusal() == nil {
				t.Fatalf("written %v, refusal %v", h.written, h.gateway.Refusal())
			}
		})
	}
	t.Run("without a writer", func(t *testing.T) {
		h := newEnrichHarness(t, enrichmentAttempt(false))
		h.gateway.WriteVersion = nil
		if code, _ := put(t, h, expectedVersion); code != http.StatusForbidden {
			t.Fatalf("stamp = %d", code)
		}
	})
	t.Run("cancelled attempt", func(t *testing.T) {
		h := newEnrichHarness(t, enrichmentAttempt(false))
		h.canceled = true
		code, body := put(t, h, expectedVersion)
		if code != http.StatusConflict || len(h.written) != 0 || staleBody(body) {
			t.Fatalf("stamp = %d %q, written %v", code, body, h.written)
		}
	})
}

// staleBody reports whether a version 409 body is the stale signal
// {"stale":true} the sidecar maps to document_stale.
func staleBody(body string) bool {
	var v map[string]any
	return json.Unmarshal([]byte(body), &v) == nil && len(v) == 1 && v["stale"] == true
}

// P57: /enrichment/document serves the stored version and the run state.
func TestEnrichmentDocumentServesVersion(t *testing.T) {
	h := newEnrichHarness(t, enrichmentAttempt(false))
	h.doc.Version = expectedVersion
	code, body := h.read(t, http.MethodGet, "/enrichment/document")
	want := `{"artifact_enrichment_version":"` + expectedVersion + `","process_begin_at":"` + testGeneration + `","run":"3"}`
	if code != 200 || body != want {
		t.Fatalf("document = %d %s", code, body)
	}
	for name, doc := range map[string]EnrichmentDocument{
		"reparsed":      {Completed: true, Generation: "gen2", Done: true},
		"stopped":       {Completed: false, Generation: testGeneration, Done: false},
		"progress < 1":  {Completed: true, Generation: testGeneration, Done: false},
		"task not done": {Completed: false, Generation: testGeneration, Done: true},
	} {
		h.doc = doc
		code, body := h.read(t, http.MethodGet, "/enrichment/document")
		if code != 200 || !strings.Contains(body, `"run":"1"`) {
			t.Fatalf("%s: document = %d %s", name, code, body)
		}
	}
	if h.gateway.Refusal() != nil {
		t.Fatal("a stale document read was recorded as a refusal")
	}
	index := newHarness(t, true)
	if code, _ := index.read(t, http.MethodGet, "/enrichment/document"); code/100 == 2 {
		t.Fatal("enrichment document served on an index attempt")
	}
}

// The lease renew: 200 while held, 409 once lost, never a refusal.
func TestEnrichmentLease(t *testing.T) {
	h := newEnrichHarness(t, enrichmentAttempt(false))
	if code, body := h.read(t, http.MethodGet, "/enrichment/lease"); code != 200 || body != `{"held":true}` {
		t.Fatalf("lease = %d %s", code, body)
	}
	h.leaseAlive = false
	if code, body := h.read(t, http.MethodGet, "/enrichment/lease"); code != http.StatusConflict || body != `{"held":false}` {
		t.Fatalf("lost lease = %d %s", code, body)
	}
	if h.gateway.Refusal() != nil {
		t.Fatal("a lost lease was recorded as a refusal")
	}
	h.gateway.LeaseAlive = nil
	if code, _ := h.read(t, http.MethodGet, "/enrichment/lease"); code != http.StatusForbidden {
		t.Fatalf("lease without a source = %d", code)
	}
}

// P30: the decisions store (W9).
func TestEnrichmentDecisions(t *testing.T) {
	vlm := enrichmentAttempt(false)
	vlm.Enrichment.VLM = &ChatModel{Name: "vlm-model", Mode: ChatModeStub, InputLimit: testInputLimit}
	path := "/enrichment/decisions/" + decisionField
	t.Run("abstain with null ids", func(t *testing.T) {
		h := newEnrichHarness(t, vlm)
		if code, body := h.read(t, http.MethodGet, path); code != 200 || body != `{"found":false}` {
			t.Fatalf("miss = %d %s", code, body)
		}
		if h.gateway.Refusal() != nil {
			t.Fatal("a miss was recorded as a refusal")
		}
		if code, body := h.request(t, http.MethodPut, path, []byte(`{"decision":"abstain","ids":null}`)); code != 200 {
			t.Fatalf("put = %d %s", code, body)
		}
		if code, body := h.read(t, http.MethodGet, path); code != 200 || body != `{"decision":"abstain","found":true,"ids":null}` {
			t.Fatalf("get = %d %s", code, body)
		}
		if stored := h.decisions.rows["kb1/doc1/"+decisionField]; stored.Model != "vlm-model" || stored.IDs != nil {
			t.Fatalf("stored %+v", stored)
		}
	})
	t.Run("merge with ids", func(t *testing.T) {
		h := newEnrichHarness(t, vlm)
		if code, _ := h.request(t, http.MethodPut, path, []byte(`{"decision":"merge","ids":["`+member1+`","`+member2+`"]}`)); code != 200 {
			t.Fatal("put refused")
		}
		if code, body := h.read(t, http.MethodGet, path); code != 200 || body != `{"decision":"merge","found":true,"ids":["`+member1+`","`+member2+`"]}` {
			t.Fatalf("get = %d %s", code, body)
		}
	})
	t.Run("split with null ids", func(t *testing.T) {
		// The fork's third settled decision (_parse_adjudication: split stores ids None).
		h := newEnrichHarness(t, vlm)
		if code, body := h.request(t, http.MethodPut, path, []byte(`{"decision":"split","ids":null}`)); code != 200 {
			t.Fatalf("put = %d %s", code, body)
		}
		if code, body := h.read(t, http.MethodGet, path); code != 200 || body != `{"decision":"split","found":true,"ids":null}` {
			t.Fatalf("get = %d %s", code, body)
		}
	})
	t.Run("store failure is a backend failure", func(t *testing.T) {
		h := newEnrichHarness(t, vlm)
		h.decisions.err = errors.New("db down")
		if code, _ := h.read(t, http.MethodGet, path); code != http.StatusBadGateway {
			t.Fatalf("get under a failing store = %d", code)
		}
		if code, _ := h.request(t, http.MethodPut, path, []byte(`{"decision":"abstain","ids":null}`)); code != http.StatusBadGateway {
			t.Fatalf("put under a failing store = %d", code)
		}
		if h.gateway.Refusal() != nil || !strings.Contains(h.gateway.BackendFailure(), "decision read failed") {
			t.Fatalf("refusal %v, backend %q", h.gateway.Refusal(), h.gateway.BackendFailure())
		}
	})
	t.Run("without a VLM", func(t *testing.T) {
		h := newEnrichHarness(t, enrichmentAttempt(false))
		if code, _ := h.request(t, http.MethodPut, path, []byte(`{"decision":"abstain","ids":null}`)); code != http.StatusForbidden {
			t.Fatalf("put without a lane = %d", code)
		}
		if code, _ := h.read(t, http.MethodGet, path); code != http.StatusForbidden {
			t.Fatalf("get without a lane = %d", code)
		}
		if len(h.decisions.rows) != 0 {
			t.Fatal("stored")
		}
	})
	for name, c := range map[string]struct{ path, body string }{
		"15-hex field":       {"/enrichment/decisions/fedcba987654321", `{"decision":"abstain","ids":null}`},
		"uppercase field":    {"/enrichment/decisions/FEDCBA9876543210", `{"decision":"abstain","ids":null}`},
		"unknown decision":   {path, `{"decision":"maybe","ids":null}`},
		"error decision":     {path, `{"decision":"error","ids":null}`},
		"ids not strings":    {path, `{"decision":"merge","ids":[1,2]}`},
		"ids missing":        {path, `{"decision":"merge"}`},
		"extra key":          {path, `{"decision":"merge","ids":[],"model":"x"}`},
		"ids as object":      {path, `{"decision":"merge","ids":{}}`},
		"duplicate key":      {path, `{"decision":"merge","ids":[],"ids":null}`},
		"case-variant field": {path, `{"Decision":"merge","ids":[]}`},
	} {
		t.Run(name, func(t *testing.T) {
			h := newEnrichHarness(t, vlm)
			if code, _ := h.request(t, http.MethodPut, c.path, []byte(c.body)); code/100 == 2 {
				t.Fatal("admitted")
			}
			if len(h.decisions.rows) != 0 || h.gateway.Refusal() == nil {
				t.Fatalf("stored %v, refusal %v", h.decisions.rows, h.gateway.Refusal())
			}
		})
	}
	t.Run("without a store", func(t *testing.T) {
		h := newEnrichHarness(t, vlm)
		h.gateway.Decisions = nil
		if code, _ := h.read(t, http.MethodGet, path); code != http.StatusForbidden {
			t.Fatalf("get = %d", code)
		}
	})
	t.Run("cancelled attempt", func(t *testing.T) {
		h := newEnrichHarness(t, vlm)
		h.canceled = true
		if code, _ := h.request(t, http.MethodPut, path, []byte(`{"decision":"abstain","ids":null}`)); code != http.StatusConflict || len(h.decisions.rows) != 0 {
			t.Fatalf("put = %d, stored %v", code, h.decisions.rows)
		}
	})
}

// The VLM slot never opens the LLM cache route (Chat only).
func TestEnrichmentVLMDoesNotOpenTheLLMCache(t *testing.T) {
	vlm := enrichmentAttempt(false)
	vlm.Enrichment.VLM = &ChatModel{Name: "vlm-model", Mode: ChatModeStub, InputLimit: testInputLimit}
	h := newEnrichHarness(t, vlm)
	reads := 0
	h.gateway.LLMCacheGet = func(context.Context, string) (string, error) { reads++; return "", nil }
	h.gateway.LLMCacheSet = func(context.Context, string, string, time.Duration) error { return nil }
	// A well-formed read frame naming the VLM: the route must still refuse for want of a chat model.
	code, _ := h.request(t, http.MethodGet, "/llm_cache", frame("vlm-model", "system", "user", "{}"))
	if code != http.StatusForbidden || reads != 0 || h.gateway.CacheRefusals()[CacheNoRoute] != 1 {
		t.Fatalf("llm cache on an enrichment attempt = %d, reads %d, refusals %v", code, reads, h.gateway.CacheRefusals())
	}
}

// P31: the payload index check is unchanged on an enrichment attempt.
func TestEnrichmentPayloadIndexUnchanged(t *testing.T) {
	h := newEnrichHarness(t, enrichmentAttempt(false))
	path := "/qdrant/collections/" + testCollection + "/index"
	if code, _ := h.request(t, http.MethodPut, path, []byte(`{"field_name":"artifact_group_kind","field_schema":"keyword"}`)); code != 200 {
		t.Fatalf("filter index = %d", code)
	}
	if code, _ := h.request(t, http.MethodPut, path, []byte(`{"field_name":"content_with_weight","field_schema":{"type":"text","tokenizer":"multilingual","lowercase":true,"on_disk":true}}`)); code != 200 {
		t.Fatalf("text index = %d", code)
	}
	if code, _ := h.request(t, http.MethodPut, path, []byte(`{"field_name":"foo_kwd","field_schema":"keyword"}`)); code/100 == 2 {
		t.Fatal("foreign index field admitted on an enrichment attempt")
	}
}

// /objects/exists answers for the inventory only.
func TestEnrichmentObjectExists(t *testing.T) {
	h := newEnrichHarness(t, enrichmentAttempt(false))
	h.exists["kb1/crop1"] = true
	if code, body := h.read(t, http.MethodGet, "/objects/exists?bucket=kb1&key=crop1"); code != 200 || body != `{"exists":true}` {
		t.Fatalf("exists = %d %s", code, body)
	}
	h.exists["kb1/crop1"] = false
	if code, body := h.read(t, http.MethodGet, "/objects/exists?bucket=kb1&key=crop1"); code != 200 || body != `{"exists":false}` {
		t.Fatalf("exists = %d %s", code, body)
	}
	if code, _ := h.read(t, http.MethodGet, "/objects/exists?bucket=kb1&key=crop2"); code != http.StatusForbidden {
		t.Fatalf("outside the inventory = %d", code)
	}
	if code, _ := h.read(t, http.MethodGet, "/objects/exists?bucket=kb1"); code != http.StatusForbidden {
		t.Fatalf("without a key = %d", code)
	}
	if code, _ := h.read(t, http.MethodGet, "/objects/get?bucket=kb1&key=crop1"); code != 200 {
		t.Fatalf("object get of the inventory = %d", code)
	}
	index := newHarness(t, true)
	if code, _ := index.read(t, http.MethodGet, "/objects/exists?bucket=kb1&key=crop1"); code != http.StatusForbidden {
		t.Fatalf("exists on an index attempt = %d", code)
	}
}

// P63: the dry-run choke refuses every write before any check, on and off
// the Qdrant route table, and forwards the loader's reads.
func TestEnrichmentDryRunChoke(t *testing.T) {
	dry := enrichmentAttempt(true)
	dry.Enrichment.DryRun = true
	dry.Enrichment.ExpectedVersion = ""
	dry.Enrichment.VLM = &ChatModel{Name: "vlm-model", Mode: ChatModeStub, InputLimit: testInputLimit}
	h := newEnrichHarness(t, dry)
	stateBody := fmt.Sprintf(`{"value":%q,"source":%q,"data_type":%q}`, `{"collection":"`+testCollection+`","phase":"complete"}`, stateSource, stateDataType)
	stampBody, _ := json.Marshal(map[string]any{"points": anyList(visionStorageID(member1)), "payload": map[string]any{groupIDField: groupA, groupOrdField: 0}})
	writes := map[string][3]any{
		"objects put":        {http.MethodPost, "/objects/put?bucket=kb1&key=" + groupA + ".display.v3", jpegBytes},
		"state insert":       {http.MethodPost, "/state/" + h.gateway.stateName, []byte(stateBody)},
		"state update":       {http.MethodPut, "/state/" + h.gateway.stateName, []byte(stateBody)},
		"group upsert":       {http.MethodPut, textPointsPath, upsertBody(t, groupPoint(t, groupA, []string{member1}, nil))},
		"vision upsert":      {http.MethodPut, visionPoints, upsertBody(t, visionGroupPoint(t, groupA, []string{member1}, []string{region1}, nil))},
		"member stamp":       {http.MethodPost, "/qdrant/collections/" + testCollection + "/points/payload", stampBody},
		"stamp clear":        {http.MethodPost, "/qdrant/collections/" + testCollection + "/points/payload/delete", []byte(`{"points":["` + visionStorageID(member1) + `"],"keys":["artifact_group_id","artifact_group_ord"]}`)},
		"points delete":      {http.MethodPost, "/qdrant/collections/" + testCollection + "/points/delete", []byte(`{"points":["` + visionStorageID(groupA) + `"]}`)},
		"payload index":      {http.MethodPut, "/qdrant/collections/" + testCollection + "/index", []byte(`{"field_name":"artifact_group_kind","field_schema":"keyword"}`)},
		"version stamp":      {http.MethodPut, "/enrichment/version", []byte(`{"version":"7.vlm1.abc123"}`)},
		"decision put":       {http.MethodPut, "/enrichment/decisions/" + decisionField, []byte(`{"decision":"abstain","ids":null}`)},
		"decision get":       {http.MethodGet, "/enrichment/decisions/" + decisionField, nil},
		"document read":      {http.MethodGet, "/enrichment/document", nil},
		"lease renew":        {http.MethodGet, "/enrichment/lease", nil},
		"document status":    {http.MethodGet, "/document/status", nil},
		"checkpoint":         {http.MethodPut, "/task/chunk_ids", []byte(`{"task_id":"enrich1","chunk_ids":"a"}`)},
		"objects delete":     {http.MethodPost, "/objects/delete", []byte(`{"bucket":"kb1","key":"crop1"}`)},
		"collection create":  {http.MethodPut, "/qdrant/collections/" + testCollection, []byte(`{}`)},
		"collection patch":   {http.MethodPatch, "/qdrant/collections/" + testCollection, []byte(`{}`)},
		"vector create":      {http.MethodPut, "/qdrant/collections/" + testCollection + "/vectors/text_lexical", []byte(`{}`)},
		"query (not a read)": {http.MethodPost, "/qdrant/collections/" + testCollection + "/points/query", []byte(`{}`)},
	}
	for name, c := range writes {
		t.Run(name, func(t *testing.T) {
			var body []byte
			if c[2] != nil {
				body = c[2].([]byte)
			}
			code, resp := h.request(t, c[0].(string), c[1].(string), body)
			if code != http.StatusForbidden || !strings.Contains(resp, "dry run") {
				t.Fatalf("%s %s = %d %s", c[0], c[1], code, resp)
			}
		})
	}
	if !strings.Contains(h.refusal(), "dry run") {
		t.Fatalf("refusal %q", h.refusal())
	}
	if n := len(h.qdrantRequests()); n != 0 {
		t.Fatalf("%d requests reached Qdrant: %+v", n, h.qdrantRequests())
	}
	if len(h.puts) != 0 || len(h.written) != 0 || len(h.decisions.rows) != 0 || len(h.state.rows) != 0 || len(h.gateway.Upserted()) != 0 || len(h.gateway.VisionUpserted()) != 0 {
		t.Fatal("a dry run wrote, journaled or inventoried something")
	}
	if err := h.gateway.Stop(context.Background()); err != nil {
		t.Fatal(err)
	}
	if err := h.gateway.Compensate(context.Background()); err == nil || len(h.removed) != 0 {
		t.Fatalf("compensation after a dry run: err %v, removed %v", err, h.removed)
	}
	// The loader's and discovery's reads.
	reads := map[string][3]any{
		"root":            {http.MethodGet, "/qdrant/", nil},
		"collection":      {http.MethodGet, "/qdrant/collections/" + testCollection, nil},
		"exists":          {http.MethodGet, "/qdrant/collections/" + visionTestCollection + "/exists", nil},
		"count":           {http.MethodPost, "/qdrant/collections/" + testCollection + "/points/count", []byte(`{}`)},
		"scroll":          {http.MethodPost, "/qdrant/collections/" + testCollection + "/points/scroll", []byte(`{"limit":10}`)},
		"retrieve":        {http.MethodPost, "/qdrant/collections/" + testCollection + "/points", []byte(`{"ids":["` + visionStorageID(member1) + `"],"with_payload":true}`)},
		"vision retrieve": {http.MethodPost, "/qdrant/collections/" + visionTestCollection + "/points", []byte(`{"ids":["` + visionStorageID(region1) + `"],"with_payload":true}`)},
		"state read":      {http.MethodGet, "/state/" + h.gateway.stateName, nil},
		"object get":      {http.MethodGet, "/objects/get?bucket=kb1&key=crop1", nil},
		"object exists":   {http.MethodGet, "/objects/exists?bucket=kb1&key=crop1", nil},
	}
	for name, c := range reads {
		t.Run("read "+name, func(t *testing.T) {
			var body []byte
			if c[2] != nil {
				body = c[2].([]byte)
			}
			if code, resp := h.request(t, c[0].(string), c[1].(string), body); code != 200 {
				t.Fatalf("%s %s = %d %s", c[0], c[1], code, resp)
			}
		})
	}
	if n := len(h.qdrantRequests()); n != 7 {
		t.Fatalf("%d Qdrant reads forwarded, want 7", n)
	}
}

// The index path is untouched: a dry-run flag is unreachable without Enrichment,
// and an index attempt serves its writes as before.
func TestIndexAttemptHasNoDryRunChoke(t *testing.T) {
	h := newHarness(t, true)
	if code := h.do(t, http.MethodPut, textPointsPath, upsertFor(t, "89ec5e71634ee480", "kb1", "doc1", "1")); code != 200 {
		t.Fatalf("index upsert = %d", code)
	}
}

// New validates the enrichment attempt.
func TestNewValidatesTheEnrichmentAttempt(t *testing.T) {
	build := func(f func(a *Attempt)) error {
		a := enrichmentAttempt(true)
		f(&a)
		_, err := New(a, "http://127.0.0.1:1", http.DefaultClient, nil, nil, nil, nil)
		return err
	}
	if err := build(func(*Attempt) {}); err != nil {
		t.Fatalf("vision enrichment attempt without a page range refused: %v", err)
	}
	if err := build(func(a *Attempt) { a.VisionCollection, a.VisionSettings = "", nil }); err != nil {
		t.Fatalf("vision-off enrichment attempt refused: %v", err)
	}
	dry := func(a *Attempt) { a.Enrichment.DryRun, a.Enrichment.ExpectedVersion = true, "" }
	if err := build(dry); err != nil {
		t.Fatalf("dry run without an expected version refused: %v", err)
	}
	for name, f := range map[string]func(a *Attempt){
		"canonical chunks":        func(a *Attempt) { a.Chunks = []Chunk{{ID: "c1"}} },
		"rollback objects":        func(a *Attempt) { a.Objects = [][2]string{{"kb1", "x"}} },
		"chat model":              func(a *Attempt) { a.Chat = stubChat() },
		"no generation":           func(a *Attempt) { a.Enrichment.Generation = "" },
		"no expected version":     func(a *Attempt) { a.Enrichment.ExpectedVersion = "" },
		"bad expected version":    func(a *Attempt) { a.Enrichment.ExpectedVersion = "7 vlm1" },
		"VLM without a mode":      func(a *Attempt) { a.Enrichment.VLM = &ChatModel{Name: "m", Mode: "x", InputLimit: 1} },
		"VLM without a name":      func(a *Attempt) { a.Enrichment.VLM = &ChatModel{Mode: ChatModeStub, InputLimit: 1} },
		"empty text chunk id":     func(a *Attempt) { a.Enrichment.TextChunkIDs = []string{""} },
		"empty vision point id":   func(a *Attempt) { a.Enrichment.VisionPointIDs = []string{""} },
		"foreign vision name":     func(a *Attempt) { a.VisionCollection = legacyVision },
		"vision without settings": func(a *Attempt) { a.VisionSettings = nil },
	} {
		if err := build(f); err == nil {
			t.Fatalf("%s: attempt admitted", name)
		}
	}
}

// F5: a failing document or inventory read behind an enrichment route is a
// backend failure (502, BackendFailure), never a refusal and never silent.
func TestEnrichmentReadFailuresAreBackendFailures(t *testing.T) {
	t.Run("document", func(t *testing.T) {
		h := newEnrichHarness(t, enrichmentAttempt(false))
		h.docErr = errors.New("db down")
		if code, _ := h.read(t, http.MethodGet, "/enrichment/document"); code != http.StatusBadGateway {
			t.Fatalf("document = %d", code)
		}
		if code, _ := h.request(t, http.MethodPut, "/enrichment/version", []byte(`{"version":"`+expectedVersion+`"}`)); code != http.StatusBadGateway || len(h.written) != 0 {
			t.Fatalf("stamp under a failing document read = %d, written %v", code, h.written)
		}
		if h.gateway.Refusal() != nil || !strings.Contains(h.gateway.BackendFailure(), "document read failed") {
			t.Fatalf("refusal %v, backend %q", h.gateway.Refusal(), h.gateway.BackendFailure())
		}
	})
	t.Run("object exists", func(t *testing.T) {
		h := newEnrichHarness(t, enrichmentAttempt(false))
		h.existsErr = errors.New("store down")
		if code, _ := h.read(t, http.MethodGet, "/objects/exists?bucket=kb1&key=crop1"); code != http.StatusBadGateway {
			t.Fatalf("exists = %d", code)
		}
		if h.gateway.Refusal() != nil || !strings.Contains(h.gateway.BackendFailure(), "object exists read failed") {
			t.Fatalf("refusal %v, backend %q", h.gateway.Refusal(), h.gateway.BackendFailure())
		}
	})
}
