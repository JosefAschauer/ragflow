package forkindex

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"reflect"
	"strings"

	"ragflow/internal/engine/qdrant"
)

// The fork's dataset visual-graph build (task_handler._run_visual_graph ->
// rag/visual_graph.run_visual_graph_for_kb) runs unmodified in the sidecar's
// fork-vg.v1 mode against this gateway. A VisualGraph attempt admits the reads
// of that build on the tenant text collection and on the dataset's vision
// collections, the checked schema routes of index mode, the delete of the
// dataset's vg1 rows by id and the upsert of rows of the golden families
// (testdata/vg_point_fields.json). It refuses every vision-collection write.
// Every Qdrant mutation it admits is forwarded only inside the attempt's Fence
// hook; the build lease is answered by the vg-lease hooks.

// VisualGraphMarker is the fork's ownership marker value (VISUAL_GRAPH_MARKER).
const VisualGraphMarker = "vg1"

// visualGraphMarkerField is VISUAL_GRAPH_MARKER_FIELD.
const visualGraphMarkerField = "visual_graph_kwd"

// ErrVisualGraphSuperseded is what the Fence hook returns when the dataset's
// purge token is no longer the one the build armed on (or the dataset row is
// gone): the mutation is refused and the attempt is superseded.
var ErrVisualGraphSuperseded = errors.New("visual graph build superseded")

// VisualGraphLeaseRefusal is the 409 reason of vg-lease/acquire.
type VisualGraphLeaseRefusal string

// The acquire refusals the fork-vg.v1 stand-in accepts (canonical_vg.ACQUIRE_REFUSALS).
const (
	VisualGraphLeaseContended VisualGraphLeaseRefusal = "contended"
	VisualGraphLeaseSettings  VisualGraphLeaseRefusal = "settings"
)

// VisualGraphAttempt is the scope of one dataset visual-graph build, computed
// by Go when the build is armed. The hooks are supplied by the coordinator.
type VisualGraphAttempt struct {
	// KB is the dataset; it equals Attempt.KBID.
	KB string `json:"kb"`
	// Token is the purge token the build armed on; "" when the dataset's
	// marker carries none (never purged, or recreated after a published
	// build). The fence compares it by equality, so a later purge's token
	// still supersedes the build.
	Token string `json:"token"`
	// Documents are the dataset's document ids at the build snapshot: the only
	// values a row's source_id may hold.
	Documents []string `json:"documents"`

	// Fence runs one build mutation: it calls forward at most once, synchronously,
	// with the context the forward must use, and only when the mutation may land
	// (no purge pending, token unchanged, dataset row present). It returns
	// forward's error when it called forward. A refusal returns
	// ErrVisualGraphSuperseded (token moved or dataset gone) or another
	// Verdict-wrapped error (for example a pending purge); any other error is a
	// backend failure (502). Required.
	Fence func(ctx context.Context, forward func(context.Context) error) error `json:"-"`
	// The build-lease routes (unit plan D-e); a nil hook refuses its route.
	// Acquire waits for the collection lock within ctx, then checks the settings
	// fence; it returns "" when the lease is held, else the 409 reason. Extend
	// reports whether the dataset lease and the collection-lock hold are alive;
	// Owned whether the lease is held; Release releases the hold (idempotent).
	Acquire func(ctx context.Context) (VisualGraphLeaseRefusal, error) `json:"-"`
	Extend  func(ctx context.Context) bool                             `json:"-"`
	Owned   func(ctx context.Context) bool                             `json:"-"`
	Release func(ctx context.Context) error                            `json:"-"`
}

// The per-family payload field sets and vector names of the fork's visual-graph
// rows (testdata/vg_point_fields.json, captured from _build_rows ->
// _make_point by vision_sidecar/test_canonical_vg.py; TestVisualGraphGolden
// compares this table with that file). Every entity family has one field set
// and every relation family another; families differ by their discriminators.
var (
	vgEntityFields = []string{"available_int", "content_ltks", "content_sm_ltks", "content_with_weight", "entity_kwd",
		"entity_type_kwd", "id", "important_kwd", "kb_id", "knowledge_graph_kwd", "n_hop_with_weight", "rank_flt",
		"source_id", "text_lexical_generation_kwd", "title_tks", "visual_graph_kwd"}
	vgRelationFields = []string{"available_int", "content_ltks", "content_sm_ltks", "content_with_weight",
		"from_entity_kwd", "id", "important_kwd", "kb_id", "knowledge_graph_kwd", "source_id",
		"text_lexical_generation_kwd", "to_entity_kwd", "visual_graph_kwd", "weight_int"}
	vgEntityTypes   = []string{"figure", "figure_cluster", "text_chunk"}
	vgRelationTypes = []string{"adjacent", "cross_modal_similar", "depicted_in", "in_visual_cluster",
		"textually_similar", "visually_similar"}
	vgVectorNames = []string{denseVector, sparseVector, textLexicalVector}
)

// visualGraphFamily is one golden family: its discriminators and field set.
type visualGraphFamily struct {
	name           string
	discriminators map[string]any
	fields         map[string]struct{}
}

// visualGraphFamilies is the golden table by family name.
var visualGraphFamilies = func() map[string]visualGraphFamily {
	set := func(names []string) map[string]struct{} {
		out := make(map[string]struct{}, len(names))
		for _, name := range names {
			out[name] = struct{}{}
		}
		return out
	}
	families := map[string]visualGraphFamily{}
	for _, t := range vgEntityTypes {
		families["entity:"+t] = visualGraphFamily{name: "entity:" + t, fields: set(vgEntityFields),
			discriminators: map[string]any{"available_int": json.Number("0"), "entity_type_kwd": t,
				"knowledge_graph_kwd": "entity", visualGraphMarkerField: VisualGraphMarker}}
	}
	for _, t := range vgRelationTypes {
		families["relation:"+t] = visualGraphFamily{name: "relation:" + t, fields: set(vgRelationFields),
			discriminators: map[string]any{"available_int": json.Number("0"), "important_kwd": []any{t},
				"knowledge_graph_kwd": "relation", visualGraphMarkerField: VisualGraphMarker}}
	}
	return families
}()

// visualGraphFamilyOf returns the golden family a payload's discriminators
// name (the fork's point_family), or false when it names none or a
// discriminator is missing or differs.
func visualGraphFamilyOf(payload map[string]any) (visualGraphFamily, bool) {
	var name string
	switch payload["knowledge_graph_kwd"] {
	case "entity":
		t, ok := payload["entity_type_kwd"].(string)
		if !ok {
			return visualGraphFamily{}, false
		}
		name = "entity:" + t
	case "relation":
		keywords, ok := payload["important_kwd"].([]any)
		if !ok || len(keywords) == 0 {
			return visualGraphFamily{}, false
		}
		t, ok := keywords[0].(string)
		if !ok {
			return visualGraphFamily{}, false
		}
		name = "relation:" + t
	default:
		return visualGraphFamily{}, false
	}
	family, ok := visualGraphFamilies[name]
	if !ok {
		return visualGraphFamily{}, false
	}
	for key, want := range family.discriminators {
		got, present := payload[key]
		if !present || !reflect.DeepEqual(got, want) {
			return visualGraphFamily{}, false
		}
	}
	return family, true
}

// initVisualGraph validates a VisualGraph attempt and derives its sets.
func (g *Gateway) initVisualGraph() error {
	a, v := g.attempt, g.attempt.VisualGraph
	if len(a.Chunks) != 0 || len(a.Objects) != 0 || len(a.ObjectKeys) != 0 || a.Chat != nil || a.Enrichment != nil ||
		a.VisionCollection != "" || len(a.VisionSettings) != 0 {
		return errors.New("forkindex: a visual-graph attempt carries no document scope, objects, chat model, enrichment or vision writes")
	}
	if v.KB == "" || v.KB != a.KBID {
		return errors.New("forkindex: visual-graph attempt dataset differs from the attempt's")
	}
	if v.Fence == nil {
		return errors.New("forkindex: visual-graph attempt without a fence")
	}
	g.vgDocuments = make(map[string]struct{}, len(v.Documents))
	for _, doc := range v.Documents {
		if doc == "" {
			return errors.New("forkindex: empty visual-graph document id")
		}
		g.vgDocuments[doc] = struct{}{}
	}
	// The per-KB and the legacy tenant-wide vision collection (vision_index_name
	// with and without the dataset): read-only for the build.
	perDataset, err := qdrant.VisionName(a.TenantID, a.KBID, int64(a.VisionGeneration))
	if err != nil {
		return fmt.Errorf("forkindex: vision collection of this attempt: %w", err)
	}
	g.vgVisionReads = map[string]struct{}{perDataset: {}, qdrant.LegacyVisionName(a.TenantID): {}}
	return nil
}

// isVisualGraphVision reports whether name is one of the dataset's vision
// collections a VisualGraph attempt reads.
func (g *Gateway) isVisualGraphVision(name string) bool {
	_, ok := g.vgVisionReads[name]
	return ok
}

// visualGraphPath is the surface of a VisualGraph attempt outside Qdrant: the
// text-lexical migration state the fork's insert and delete check, and the
// build lease.
func visualGraphPath(path string) bool {
	return strings.HasPrefix(path, "/qdrant/") || path == "/qdrant" || strings.HasPrefix(path, "/state/") ||
		strings.HasPrefix(path, "/vg-lease/")
}

// Mutated reports whether a visual-graph point upsert or delete was handed to
// Qdrant (whatever its outcome, including a forward that failed or timed out).
func (g *Gateway) Mutated() bool { return g.vgMutated.Load() }

// Superseded reports whether the Fence refused a mutation with
// ErrVisualGraphSuperseded. It stays set.
func (g *Gateway) Superseded() bool { return g.vgSuperseded.Load() }

// checkVisualGraphUpsert admits only rows of one golden family, in this
// dataset, owned by the marker, with no doc_id, whose source_id lists only
// documents of the dataset, and whose point id is the storage id of its
// payload id.
func (g *Gateway) checkVisualGraphUpsert(_ context.Context, body any, _ []string) error {
	points, err := upsertPoints(body)
	if err != nil {
		return err
	}
	for _, point := range points {
		payload, ok := point["payload"].(map[string]any)
		if !ok {
			return errors.New("visual-graph point without a payload")
		}
		if payload["kb_id"] != g.attempt.KBID {
			return errors.New("visual-graph point outside this dataset")
		}
		if payload[visualGraphMarkerField] != VisualGraphMarker {
			return errors.New("visual-graph point without the vg1 marker")
		}
		if _, has := payload["doc_id"]; has {
			return errors.New("visual-graph point carries a doc_id")
		}
		id, ok := payload["id"].(string)
		if !ok || id == "" {
			return errors.New("visual-graph point without a payload id")
		}
		storage, err := qdrant.StorageID(id)
		if err != nil || pointKey(storage) != pointKey(point["id"]) {
			return errors.New("visual-graph point id is not the storage id of its payload id")
		}
		family, ok := visualGraphFamilyOf(payload)
		if !ok {
			return errors.New("visual-graph point matches no golden family")
		}
		if len(payload) != len(family.fields) {
			return fmt.Errorf("visual-graph point fields differ from the %s family", family.name)
		}
		for key := range payload {
			if _, ok := family.fields[key]; !ok {
				return fmt.Errorf("visual-graph point fields differ from the %s family", family.name)
			}
		}
		sources, err := stringList(payload["source_id"])
		if err != nil {
			return errors.New("visual-graph point source_id is not a list of document ids")
		}
		for _, doc := range sources {
			if _, ok := g.vgDocuments[doc]; !ok {
				return errors.New("visual-graph point source_id names a document outside this dataset")
			}
		}
		named, err := StrictObject(point["vector"], vgVectorNames...)
		if err != nil || len(named) != len(vgVectorNames) || !denseShape(named[denseVector]) ||
			!sparseShape(named[sparseVector]) || !sparseShape(named[textLexicalVector]) {
			return errors.New("visual-graph point vectors must be the fork's dense, sparse and text_lexical")
		}
	}
	return nil
}

// checkVisualGraphDelete admits the fork's delete by ids only when every id is
// a stored row of this dataset carrying the vg1 marker, read back from Qdrant
// first (an absent id is refused).
func (g *Gateway) checkVisualGraphDelete(ctx context.Context, body any, m []string) error {
	ids, err := deleteIDs(body)
	if err != nil {
		return err
	}
	want := make(map[string]struct{}, len(ids))
	for _, id := range ids {
		want[pointKey(id)] = struct{}{}
	}
	records, err := g.retrieveRecords(ctx, m[1], ids)
	if err != nil {
		return &backendError{"delete check could not read the points: " + err.Error()}
	}
	seen := make(map[string]struct{}, len(records))
	for _, record := range records {
		key := pointKey(record.id)
		if _, ok := want[key]; !ok {
			return errors.New("delete check read a point it did not ask for")
		}
		if record.payload["kb_id"] != g.attempt.KBID || record.payload[visualGraphMarkerField] != VisualGraphMarker {
			return errors.New("delete of a point that is not a visual-graph row of this dataset")
		}
		seen[key] = struct{}{}
	}
	if len(seen) != len(want) {
		return errors.New("delete of a point that is not a stored visual-graph row of this dataset")
	}
	return nil
}

type pointRecord struct {
	id      any
	payload map[string]any
}

// retrieveRecords reads the ids and payloads of the named points; absent
// points are not returned.
func (g *Gateway) retrieveRecords(ctx context.Context, collection string, ids []any) ([]pointRecord, error) {
	body, err := json.Marshal(map[string]any{"ids": ids, "with_payload": true, "with_vectors": false})
	if err != nil {
		return nil, err
	}
	status, _, response, err := g.forward(ctx, http.MethodPost, "/collections/"+collection+"/points", "", "application/json", body)
	if err != nil {
		return nil, err
	}
	if status/100 != 2 {
		return nil, fmt.Errorf("qdrant answered %d", status)
	}
	var parsed struct {
		Result []struct {
			ID      any            `json:"id"`
			Payload map[string]any `json:"payload"`
		} `json:"result"`
	}
	decoder := json.NewDecoder(bytes.NewReader(response))
	decoder.UseNumber()
	if err := decoder.Decode(&parsed); err != nil {
		return nil, err
	}
	records := make([]pointRecord, 0, len(parsed.Result))
	for _, r := range parsed.Result {
		if r.Payload == nil {
			r.Payload = map[string]any{}
		}
		records = append(records, pointRecord{id: r.ID, payload: r.Payload})
	}
	return records, nil
}

// fencedResult is one forward made inside the Fence hook.
type fencedResult struct {
	called   bool
	status   int
	header   http.Header
	response []byte
	err      error
}

// forwardFenced forwards one admitted mutation of a VisualGraph attempt inside
// the Fence hook. pointWrite marks an upsert or delete of graph rows, which
// sets Mutated as soon as the forward starts.
func (g *Gateway) forwardFenced(ctx context.Context, method, path, query, contentType string, body []byte,
	pointWrite bool) (*fencedResult, error) {
	res := &fencedResult{}
	err := g.attempt.VisualGraph.Fence(ctx, func(fctx context.Context) error {
		if res.called {
			return errors.New("forkindex: fence forwarded twice")
		}
		res.called = true
		if pointWrite {
			g.vgMutated.Store(true)
		}
		res.status, res.header, res.response, res.err = g.forward(fctx, method, path, query, contentType, body)
		return res.err
	})
	return res, err
}

// fenceRefused answers a mutation the Fence did not forward: a supersession or
// another verdict is a refusal (403, recorded with its chain), anything else a
// backend failure (502).
func (g *Gateway) fenceRefused(w http.ResponseWriter, err error) {
	if errors.Is(err, ErrVisualGraphSuperseded) {
		g.vgSuperseded.Store(true)
		g.record(http.StatusForbidden, "fence: "+err.Error(), err)
		http.Error(w, "forkindex: fence: "+err.Error(), http.StatusForbidden)
		return
	}
	var verdict *verdictError
	if errors.As(err, &verdict) {
		g.refuseErr(w, http.StatusForbidden, err)
		return
	}
	g.recordBackend(ResourceStore, "fence failed: "+err.Error())
	g.refuse(w, http.StatusBadGateway, "fence failed")
}

// serveVisualGraphLease answers the fork's build lease (unit plan D-e) from the
// attempt's hooks. Every answer is a JSON object, 409 included: the stand-in
// treats a 409 as the fork's own lease signal.
func (g *Gateway) serveVisualGraphLease(w http.ResponseWriter, r *http.Request) {
	v := g.attempt.VisualGraph
	if v == nil {
		g.refuse(w, http.StatusForbidden, "visual-graph lease route on another attempt")
		return
	}
	route := strings.TrimPrefix(r.URL.Path, "/vg-lease/")
	want := map[string]string{"acquire": http.MethodPost, "extend": http.MethodPost, "owned": http.MethodGet,
		"release": http.MethodPost}
	method, known := want[route]
	if !known {
		g.refuse(w, http.StatusNotFound, "unknown endpoint")
		return
	}
	if r.Method != method {
		g.refuse(w, http.StatusMethodNotAllowed, "visual-graph lease method not admitted")
		return
	}
	ctx := r.Context()
	switch route {
	case "acquire":
		if v.Acquire == nil {
			g.refuse(w, http.StatusForbidden, "lease acquire is not available")
			return
		}
		reason, err := v.Acquire(ctx)
		if err != nil {
			g.recordBackend(ResourceStore, "lease acquire failed: "+err.Error())
			g.refuse(w, http.StatusBadGateway, "lease acquire failed")
			return
		}
		switch reason {
		case "":
			writeJSON(w, map[string]any{"acquired": true})
		case VisualGraphLeaseContended, VisualGraphLeaseSettings:
			writeJSONStatus(w, http.StatusConflict, map[string]any{"reason": string(reason)})
		default:
			g.recordBackend(ResourceStore, "lease acquire returned an unknown reason")
			g.refuse(w, http.StatusBadGateway, "lease acquire returned an unknown reason")
		}
	case "extend":
		if v.Extend == nil {
			g.refuse(w, http.StatusForbidden, "lease extend is not available")
			return
		}
		if v.Extend(ctx) {
			writeJSON(w, map[string]any{"extended": true})
		} else {
			writeJSONStatus(w, http.StatusConflict, map[string]any{"extended": false})
		}
	case "owned":
		if v.Owned == nil {
			g.refuse(w, http.StatusForbidden, "lease state is not available")
			return
		}
		writeJSON(w, map[string]any{"owned": v.Owned(ctx)})
	case "release":
		if v.Release == nil {
			g.refuse(w, http.StatusForbidden, "lease release is not available")
			return
		}
		if err := v.Release(ctx); err != nil {
			g.recordBackend(ResourceStore, "lease release failed: "+err.Error())
			g.refuse(w, http.StatusBadGateway, "lease release failed")
			return
		}
		writeJSON(w, map[string]any{"released": true})
	}
}

func writeJSONStatus(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}
