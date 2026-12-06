package forkindex

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"reflect"
	"sort"
	"strconv"
	"strings"

	"ragflow/internal/engine/qdrant"
)

// MaxObjectBytes is the per-object cap of the canonical objects (forkrun's
// Limits.MaxObjectBytes); /objects/put and /objects/get hold to it.
const MaxObjectBytes = 32 << 20

// maxVisionRangePages bounds the page-unit set built at New. A range is a
// handful of pages; the bound only keeps a wrong (unclamped) ToPage from
// allocating millions of ids. An attempt without page units allocates none
// and is not bounded by it.
const maxVisionRangePages = 1 << 16

// MaxVisionRangePages is that bound for coordinators, which refuse a longer
// range before any work starts.
const MaxVisionRangePages = maxVisionRangePages

// maxVisionUpsertPoints is the fork's _iter_vision_insert_batches max_points.
const maxVisionUpsertPoints = 4

// visionSettingKeys are exactly the settings that change the collection
// schema or the stored vectors (plan v3.1 R3-4).
var visionSettingKeys = []string{"vision_quantization", "vision_sparse_mode", "vision_sparse_model_id", "vision_retrieval_id"}

// Vector and payload names of the fork's vision points (vision_rag.py).
const (
	visionDenseVector  = "vision_dense"
	visionLateVector   = "vision_late"
	visionGlobalVector = "vision_global"
	visionScopeField   = "vision_scope_kwd"
	visionScopePage    = "page"
	visionScopeRegion  = "region"
	visionRegionField  = "vision_region_chunk_id_kwd"
	visionSourceField  = "source_chunk_ids_kwd"
)

var jpegMagic = []byte{0xff, 0xd8, 0xff}

// initVision validates the vision part of the attempt and derives the unit
// ids Go admits for the range.
func (g *Gateway) initVision() error {
	a := g.attempt
	expected, err := qdrant.VisionName(a.TenantID, a.KBID, int64(a.VisionGeneration))
	if err != nil {
		return fmt.Errorf("forkindex: vision collection of this attempt: %w", err)
	}
	if a.VisionCollection != expected || strings.Contains(a.VisionCollection, "/") {
		return errors.New("forkindex: vision collection is not the dataset's vision collection of this attempt")
	}
	// An enrichment attempt has no range: it writes group points, never units.
	if a.Enrichment == nil && (a.FromPage < 0 || a.ToPage <= a.FromPage || (a.PageUnits && a.ToPage-a.FromPage > maxVisionRangePages)) {
		return errors.New("forkindex: invalid vision page range")
	}
	if len(a.VisionSettings) != len(visionSettingKeys) {
		return errors.New("forkindex: vision settings must carry exactly " + strings.Join(visionSettingKeys, ", "))
	}
	for _, key := range visionSettingKeys {
		if _, ok := a.VisionSettings[key]; !ok {
			return errors.New("forkindex: vision settings lack " + key)
		}
	}
	switch a.VisionSettings["vision_quantization"] {
	case "", "none", "int8", "binary":
	default:
		return errors.New("forkindex: unknown vision_quantization")
	}
	chunks := make([]visionChunk, 0, len(a.Chunks))
	for _, chunk := range a.Chunks {
		chunks = append(chunks, visionChunk{ID: chunk.ID, SourceBlocks: chunk.SourceBlocks})
	}
	g.unitByStorage = map[string]string{}
	if a.Enrichment != nil {
		g.units = visionUnitSet{pages: map[string]int{}, regions: map[string]string{}, structural: map[string]structuralUnit{}}
		return nil
	}
	g.units = classifyVisionUnits(a.DocID, a.FromPage, a.ToPage, a.PageUnits, chunks)
	for _, kind := range []func(func(string)){
		func(f func(string)) {
			for id := range g.units.pages {
				f(id)
			}
		},
		func(f func(string)) {
			for id := range g.units.regions {
				f(id)
			}
		},
		func(f func(string)) {
			for id := range g.units.structural {
				f(id)
			}
		},
	} {
		kind(func(id string) { g.unitByStorage[pointKey(visionStorageID(id))] = id })
	}
	return nil
}

// VisionUnits lists the unit ids Go admits for the range, sorted.
func (g *Gateway) VisionUnits() []string {
	ids := make([]string, 0, len(g.unitByStorage))
	for _, id := range g.unitByStorage {
		ids = append(ids, id)
	}
	sort.Strings(ids)
	return ids
}

// imageUnit reports whether key is a page or structural unit id, the kinds
// whose image the sidecar renders and Go stores (region units reuse the
// canonical chunk image).
func (g *Gateway) imageUnit(key string) bool {
	if _, ok := g.units.pages[key]; ok {
		return true
	}
	_, ok := g.units.structural[key]
	return ok
}

// visionQuantizationBody is the quantization part the fork's
// _vision_quantization_config adds to the two multivectors, or nil.
func visionQuantizationBody(mode string) map[string]any {
	switch mode {
	case "int8":
		return map[string]any{"scalar": map[string]any{"type": "int8", "always_ram": true}}
	case "binary":
		return map[string]any{"binary": map[string]any{"always_ram": true}}
	}
	return nil
}

// expectedMultivector is _vision_vectors_config's vision_dense/vision_late
// entry for a size.
func expectedMultivector(size json.Number, quantization map[string]any) map[string]any {
	vector := map[string]any{
		"size":               size,
		"distance":           "Cosine",
		"multivector_config": map[string]any{"comparator": "max_sim"},
		"hnsw_config":        map[string]any{"m": json.Number("0")},
	}
	if quantization != nil {
		vector["quantization_config"] = quantization
		vector["on_disk"] = true
	}
	return vector
}

// checkVisionCreate admits exactly what qdrant_client 1.18 sends for the
// fork's create_vision_idx under the attempt's quantization: the two
// MaxSim multivectors (and vision_global when it has a size), the idf
// sparse vector and on-disk payload; null fields are omitted.
func (g *Gateway) checkVisionCreate(_ context.Context, body any, _ []string) error {
	create, err := StrictObject(body, "vectors", "sparse_vectors", "on_disk_payload")
	if err != nil || create["on_disk_payload"] != true {
		return errors.New("vision collection create differs from the fork's")
	}
	vectors, err := StrictObject(create["vectors"], visionDenseVector, visionLateVector, visionGlobalVector)
	if err != nil {
		return errors.New("vision collection vectors must be the fork's")
	}
	quantization := visionQuantizationBody(g.attempt.VisionSettings["vision_quantization"])
	for _, name := range []string{visionDenseVector, visionLateVector} { // both are required: a missing one has no size
		size, err := vectorSize(vectors[name])
		if err != nil {
			return fmt.Errorf("%s: %w", name, err)
		}
		if !reflect.DeepEqual(vectors[name], expectedMultivector(size, quantization)) {
			return errors.New(name + " differs from the fork's multivector")
		}
	}
	if raw, ok := vectors[visionGlobalVector]; ok {
		size, err := vectorSize(raw)
		if err != nil {
			return fmt.Errorf("%s: %w", visionGlobalVector, err)
		}
		expected := map[string]any{"size": size, "distance": "Cosine", "hnsw_config": map[string]any{"m": json.Number("16")}}
		if !reflect.DeepEqual(raw, expected) {
			return errors.New("vision_global differs from the fork's vector")
		}
	}
	sparse, err := StrictObject(create["sparse_vectors"], sparseVector)
	if err != nil || !reflect.DeepEqual(sparse[sparseVector], forkSparseParams) {
		return errors.New("vision sparse vector differs from the fork's")
	}
	return nil
}

// vectorSize reads the positive integer size of one vector config.
func vectorSize(value any) (json.Number, error) {
	config, ok := value.(map[string]any)
	if !ok {
		return "", errors.New("vector config must be an object")
	}
	size, ok := config["size"].(json.Number)
	if !ok || !positiveInteger(size) {
		return "", errors.New("vector size must be a positive integer")
	}
	return size, nil
}

// checkVisionSparsePatch admits the fork's _ensure_sparse_schema update of a
// vision collection: only the sparse vector's params.
func checkVisionSparsePatch(_ *Gateway, _ context.Context, body any, _ []string) error {
	patch, err := StrictObject(body, "sparse_vectors")
	if err != nil {
		return errors.New("vision collection update differs from the fork's")
	}
	sparse, err := StrictObject(patch["sparse_vectors"], sparseVector)
	if err != nil || !reflect.DeepEqual(sparse[sparseVector], forkSparseParams) {
		return errors.New("vision sparse update differs from the fork's")
	}
	return nil
}

// checkVisionSettings records or checks the create-time snapshot through the
// coordinator; without one the route refuses.
func (g *Gateway) checkVisionSettings(ctx context.Context) error {
	if g.VisionSettings == nil {
		return errors.New("vision settings are not available")
	}
	snapshot := make(map[string]string, len(visionSettingKeys))
	for _, key := range visionSettingKeys {
		snapshot[key] = g.attempt.VisionSettings[key]
	}
	err := g.VisionSettings(ctx, snapshot)
	if err == nil {
		return nil
	}
	var verdict *verdictError
	if !errors.As(err, &verdict) {
		return &backendError{"vision settings check failed: " + err.Error()}
	}
	return fmt.Errorf("vision settings refused: %w", err)
}

// checkVisionUpsert admits at most the fork's four points per request, each
// one a unit Go computed for this range, scoped to this document and dataset
// and to the range's pages and chunks, carrying only the fork's vectors and
// images this attempt stored (or the canonical chunk's own). On an enrichment
// attempt each point is a vision group instead (checkGroupPoint).
func (g *Gateway) checkVisionUpsert(_ context.Context, body any, _ []string) error {
	points, err := upsertPoints(body)
	if err != nil {
		return err
	}
	if len(points) > maxVisionUpsertPoints {
		return errors.New("vision upsert carries more points than the fork's batch")
	}
	for _, point := range points {
		var err error
		if g.attempt.Enrichment != nil {
			err = g.checkGroupPoint(point, true)
		} else {
			err = g.checkVisionPoint(point)
		}
		if err != nil {
			return err
		}
	}
	return nil
}

func (g *Gateway) checkVisionPoint(point map[string]any) error {
	if point["id"] == nil || point["vector"] == nil || point["payload"] == nil {
		return errors.New("vision point must carry id, vector and payload")
	}
	payload, _ := point["payload"].(map[string]any)
	unit, ok := payload["id"].(string) // a missing payload has no unit id
	if !ok {
		return errors.New("vision point payload has no unit id")
	}
	// The payload's unit id and the point id come from the sidecar; only the
	// mapped unit (computed by Go) is named in a refusal.
	mapped, known := g.unitByStorage[pointKey(point["id"])]
	if !known {
		return errors.New("vision point id is not a unit of this range")
	}
	if mapped != unit {
		return fmt.Errorf("vision point id belongs to unit %q, which its payload does not name", mapped)
	}
	if payload["kb_id"] != g.attempt.KBID || payload["doc_id"] != g.attempt.DocID {
		return fmt.Errorf("vision unit %q is outside this attempt's dataset or document", unit)
	}
	// F-V-1 (task_executor.py run_vision_sidecar): a document disabled when the
	// vision points are written gets them unavailable, as its text rows
	// (expectedAvailability, without the compiled-row branch: no vision point is
	// compiled).
	want := "1"
	if !g.docEnabled.Load() {
		want = "0"
	}
	if available, ok := payload["available_int"].(json.Number); !ok || available.String() != want {
		return errors.New("vision point availability differs from the fork's")
	}
	page, err := g.visionPage(payload)
	if err != nil {
		return err
	}
	vector, err := StrictObject(point["vector"], visionDenseVector, visionLateVector, visionGlobalVector, sparseVector)
	if err != nil || vector[visionDenseVector] == nil || vector[visionLateVector] == nil {
		return errors.New("vision point vectors must be the fork's named vectors")
	}
	sources, err := stringList(payload[visionSourceField])
	if err != nil {
		return errors.New("vision point source chunk ids must be a string list")
	}
	for _, source := range sources {
		if _, ok := g.chunks[source]; !ok {
			return errors.New("vision point source chunk outside this attempt")
		}
	}
	if chunkID, region := g.units.regions[unit]; region {
		return g.checkRegionUnit(payload, page, chunkID, sources)
	}
	if payload[visionScopeField] != g.scopeOf(unit) {
		return errors.New("vision point scope differs from its unit kind")
	}
	if structural, ok := g.units.structural[unit]; ok {
		if err := checkStructuralUnit(payload, page, structural, sources); err != nil {
			return err
		}
	}
	if g.units.pages[unit] != 0 && g.units.pages[unit] != page {
		return errors.New("vision page unit id does not match its page")
	}
	return g.checkStoredImage(payload, unit)
}

func (g *Gateway) scopeOf(unit string) string {
	if _, ok := g.units.pages[unit]; ok {
		return visionScopePage
	}
	return visionScopeRegion
}

// visionPage reads page_num_int, a single integer inside (FromPage, ToPage].
func (g *Gateway) visionPage(payload map[string]any) (int, error) {
	list, ok := payload["page_num_int"].([]any)
	if !ok || len(list) != 1 {
		return 0, errors.New("vision point page_num_int must hold one page")
	}
	n, _ := list[0].(json.Number) // a non-number is "" and fails Int64
	page64, err := n.Int64()
	if err != nil || page64 <= int64(g.attempt.FromPage) || page64 > int64(g.attempt.ToPage) {
		return 0, errors.New("vision point page outside this range")
	}
	return int(page64), nil
}

// checkStructuralUnit binds a structural unit to the chunk, block and page its
// id was derived from, as the fork writes them (task_executor.py: page_num_int
// [page_num], source chunk ids [chunk_id], region chunk id
// chunk_id::block_id::page_num).
func checkStructuralUnit(payload map[string]any, page int, unit structuralUnit, sources []string) error {
	if page != unit.page {
		return errors.New("vision structural unit page does not match its id")
	}
	if len(sources) != 1 || sources[0] != unit.chunkID {
		return errors.New("vision structural unit must name its own chunk")
	}
	if payload[visionRegionField] != unit.chunkID+"::"+unit.blockID+"::"+strconv.Itoa(unit.page) {
		return errors.New("vision structural unit region chunk id differs from its id")
	}
	return nil
}

// checkRegionUnit judges a region unit: it reuses the canonical chunk's image,
// so img_id and display_img_id must be the chunk's own and no object is put,
// and its page is the chunk's own first page.
func (g *Gateway) checkRegionUnit(payload map[string]any, page int, chunkID string, sources []string) error {
	if payload[visionScopeField] != visionScopeRegion {
		return errors.New("vision region unit scope must be region")
	}
	if len(sources) != 1 || sources[0] != chunkID || payload[visionRegionField] != chunkID {
		return errors.New("vision region unit must name its own chunk")
	}
	chunk := g.chunks[chunkID]
	if chunk.RegionPage == 0 || page != chunk.RegionPage {
		return errors.New("vision region unit page is not the chunk's own")
	}
	if chunk.ImgID == "" || payload["img_id"] != chunk.ImgID {
		return errors.New("vision region unit image is not the chunk's own")
	}
	if display, present := payload["display_img_id"]; present && display != chunk.DisplayImgID {
		return errors.New("vision region unit display image is not the chunk's own")
	}
	return nil
}

// checkStoredImage requires a page or structural unit's img_id to be
// <kb_id>-<unit id> of an object this attempt stored. A page unit whose page
// failed to render has no img_id (the fork leaves it unset); a structural
// unit always has one.
func (g *Gateway) checkStoredImage(payload map[string]any, unit string) error {
	if display, present := payload["display_img_id"]; present && display != "" {
		return errors.New("vision unit must not carry a display image")
	}
	imgID, present := payload["img_id"]
	if !present {
		if _, page := g.units.pages[unit]; page {
			return nil
		}
		return errors.New("vision structural unit has no image")
	}
	if imgID != g.attempt.KBID+"-"+unit {
		return errors.New("vision unit image is not <kb_id>-<unit id>")
	}
	g.mu.Lock()
	_, stored := g.putStored[[2]string{g.attempt.KBID, unit}]
	g.mu.Unlock()
	if !stored {
		return errors.New("vision unit image was not put by this attempt")
	}
	return nil
}

func stringList(value any) ([]string, error) {
	list, ok := value.([]any)
	if !ok {
		return nil, errors.New("not a list")
	}
	out := make([]string, 0, len(list))
	for _, item := range list {
		s, ok := item.(string)
		if !ok {
			return nil, errors.New("not a string")
		}
		out = append(out, s)
	}
	return out, nil
}

// objectQuery reads exactly bucket and key from the query string.
func objectQuery(r *http.Request) (bucket, key string, err error) {
	values, err := url.ParseQuery(r.URL.RawQuery)
	if err != nil || len(values) != 2 || len(values["bucket"]) != 1 || len(values["key"]) != 1 {
		return "", "", errors.New("object route takes exactly bucket and key")
	}
	bucket, key = values["bucket"][0], values["key"][0]
	return bucket, key, nil
}

// serveObjectGet serves the bytes of one canonical object the attempt named in
// ObjectKeys; reads stay open after cancellation, like the Qdrant reads.
func (g *Gateway) serveObjectGet(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		g.refuse(w, http.StatusMethodNotAllowed, "object get method not admitted")
		return
	}
	bucket, key, err := objectQuery(r)
	if err != nil {
		g.refuseErr(w, http.StatusForbidden, err)
		return
	}
	if _, ok := g.objectKeys[[2]string{bucket, key}]; !ok {
		g.refuse(w, http.StatusForbidden, "object outside this attempt's readable set")
		return
	}
	if g.GetObject == nil {
		g.refuse(w, http.StatusForbidden, "object reads are not available")
		return
	}
	data, err := g.GetObject(r.Context(), bucket, key)
	if err != nil || len(data) > MaxObjectBytes {
		if err != nil && g.attempt.Enrichment != nil {
			// The fork turns an unreadable crop into a lane error before any
			// wrapper of the child sees it (unit 4 design F5b): Go records it.
			g.recordBackend(ResourceObjects, "object read failed: "+err.Error())
		}
		g.refuse(w, http.StatusInternalServerError, "object read failed")
		return
	}
	if g.attempt.Enrichment != nil {
		g.noteResourceOK(ResourceObjects)
	}
	w.Header().Set("Content-Type", "application/octet-stream")
	_, _ = w.Write(data)
}

// serveObjectPut stores the JPEG of one page or structural unit of the range
// (or, on an enrichment attempt, of one group display panel) in the dataset
// bucket. The object is journalled for compensation before the coordinator is
// asked to store it.
func (g *Gateway) serveObjectPut(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		g.refuse(w, http.StatusMethodNotAllowed, "object put method not admitted")
		return
	}
	bucket, key, err := objectQuery(r)
	if err != nil {
		g.refuseErr(w, http.StatusForbidden, err)
		return
	}
	if bucket != g.attempt.KBID || !g.putKey(key) {
		g.refuse(w, http.StatusForbidden, "object is not an image unit or display panel of this attempt")
		return
	}
	if g.PutObject == nil {
		g.refuse(w, http.StatusForbidden, "object writes are not available")
		return
	}
	body, err := io.ReadAll(io.LimitReader(r.Body, MaxObjectBytes+1))
	if err != nil || len(body) > MaxObjectBytes {
		g.refuse(w, http.StatusRequestEntityTooLarge, "object too large")
		return
	}
	if !bytes.HasPrefix(body, jpegMagic) {
		g.refuse(w, http.StatusForbidden, "object is not a JPEG")
		return
	}
	if !g.beginMutation() {
		g.refuse(w, http.StatusConflict, "attempt cancelled or stopping")
		return
	}
	defer g.endMutation()
	object := [2]string{bucket, key}
	g.mu.Lock()
	g.putJournal[object] = struct{}{}
	g.mu.Unlock()
	if err := g.PutObject(r.Context(), bucket, key, body); err != nil {
		g.refuse(w, http.StatusInternalServerError, "object put failed")
		return
	}
	g.mu.Lock()
	g.putStored[object] = struct{}{}
	g.mu.Unlock()
	writeJSON(w, map[string]any{"bucket": bucket, "key": key})
}
