package qdrant

import (
	"cmp"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"net/http"
	"regexp"
	"slices"
	"strings"
	"unicode"
	"unicode/utf8"

	"ragflow/internal/common"
	"ragflow/internal/engine/types"

	"gorm.io/gorm"
)

// The Python oracle is vision_sidecar/vendor/rag/utils/qdrant_conn.py
// (qdrant_conn.py below) and the fork's DocMetadataService
// (doc_metadata_service.py).
const (
	metadataCollectionPrefix = "ragflow_doc_meta_" // DocMetadataService._get_doc_meta_index_name
	metadataVectorSize       = 1                   // METADATA_VECTOR_SIZE
	pagerankField            = "pagerank_fea"      // common/constants.py PAGERANK_FLD
	scrollBatchSize          = 256                 // DEFAULT_SCROLL_BATCH_SIZE
)

// DocEngine serves the bounded lifecycle surface of fork-profile datasets.
// Text collections are created and written by the fork's create_idx/insert
// through the sidecar and gateway; this engine reads, toggles, ranks and
// deletes them, and owns the per-tenant metadata collection. Every condition
// or request shape outside that surface returns ErrUnsupported.
type DocEngine struct {
	client *Client
	fence  TextWriteFence
}

// TextWriteFence reports whether an ordinary text collection may be written:
// nil means writable; otherwise the fenced error or the error reading the
// migration state. It is _assert_text_lexical_writable (qdrant_conn.py:114-127)
// with the durable state read injected by the caller.
type TextWriteFence func(ctx context.Context, collection string) error

// ErrTextWriteFenced is returned when no fence is configured: text writes
// fail closed rather than skip the migration check.
var ErrTextWriteFenced = errors.New("qdrant text lexical write fence unavailable")

func NewDocEngine(client *Client, fence TextWriteFence) *DocEngine {
	return &DocEngine{client: client, fence: fence}
}

// assertTextWritable runs before any request of a text-collection write.
// Vision and metadata collections never reach it, as in the fork.
func (e *DocEngine) assertTextWritable(ctx context.Context, collection string) error {
	if e.fence == nil {
		return fmt.Errorf("%w: %s", ErrTextWriteFenced, collection)
	}
	return e.fence(ctx, collection)
}

// Ping mirrors QdrantConnection.health, which lists collections.
func (e *DocEngine) Ping(ctx context.Context) error {
	var result struct {
		Collections []any `json:"collections"`
	}
	return e.client.send(ctx, "GET", "/collections", nil, &result)
}

func (e *DocEngine) Close() error           { return nil }
func (e *DocEngine) GetType() string        { return "qdrant" }
func (e *DocEngine) SupportsPageRank() bool { return true }

// FilterDocIdsByMetaPushdown is not pushed down: nil makes the caller filter
// in memory, while an empty slice would claim that no document matched.
func (e *DocEngine) FilterDocIdsByMetaPushdown(context.Context, *gorm.DB, []string, []map[string]interface{}, string) []string {
	return nil
}

func (e *DocEngine) CreateChunkStore(context.Context, string, string, int, string, string) error {
	return unsupported("CreateChunkStore: text collections are created by the fork's create_idx")
}
func (e *DocEngine) InsertChunks(context.Context, []map[string]interface{}, string, string, string) ([]string, error) {
	return nil, unsupported("InsertChunks")
}
func (e *DocEngine) IndexDocument(context.Context, string, string, interface{}) error {
	return unsupported("IndexDocument")
}
func (e *DocEngine) DeleteDocument(context.Context, string, string) error {
	return unsupported("DeleteDocument")
}
func (e *DocEngine) BulkIndex(context.Context, string, []interface{}) (interface{}, error) {
	return nil, unsupported("BulkIndex")
}
func (e *DocEngine) RunSQL(context.Context, string, string) ([]map[string]interface{}, error) {
	return nil, unsupported("RunSQL")
}
func (e *DocEngine) KNNScores(context.Context, []map[string]interface{}, []float64, int) (map[string]interface{}, error) {
	return nil, unsupported("KNNScores")
}

// TextCollection reports whether name is an ordinary tenant text collection
// ("ragflow_<tenant>"), not a vision or metadata collection.
func TextCollection(name string) bool {
	return strings.HasPrefix(name, "ragflow_") && !strings.HasPrefix(name, metadataCollectionPrefix) && !IsVisionCollection(name)
}

// chunkCollection admits only the tenant text collection ("ragflow_<tenant>").
// Vision collections belong to the sidecar and metadata has its own methods.
func chunkCollection(baseName string) error {
	if !TextCollection(baseName) {
		return unsupported("chunk collection " + baseName)
	}
	if !collectionName.MatchString(baseName) {
		return fmt.Errorf("invalid collection name %q", baseName)
	}
	return nil
}

// ChunkStoreExists returns transport errors. qdrant_conn.py index_exist logs
// them and answers false, which would let a caller skip cleanup on an outage.
func (e *DocEngine) ChunkStoreExists(ctx context.Context, baseName, _ string) (bool, error) {
	if err := chunkCollection(baseName); err != nil {
		return false, err
	}
	return e.client.CollectionExists(ctx, baseName)
}

// DocumentChunksIndexed reports whether the tenant text collection holds a
// point of the document. The fork's rename (update_document_name_only,
// document_api_service.py:54-70) updates the points only when the collection
// exists (index_exist) and the {doc_id, kb_id} scroll matches; a rename
// that matches nothing is SQL only. The probe reads one point; a missing
// collection is false, transport errors are returned (index_exist answers
// false on them).
func (e *DocEngine) DocumentChunksIndexed(ctx context.Context, baseName, datasetID, docID string) (bool, error) {
	if err := chunkCollection(baseName); err != nil {
		return false, err
	}
	if strings.TrimSpace(datasetID) == "" || strings.TrimSpace(docID) == "" {
		return false, ErrScope
	}
	exists, err := e.client.CollectionExists(ctx, baseName)
	if err != nil || !exists {
		return false, err
	}
	page, err := e.client.ScrollPoints(ctx, baseName, Scope{DatasetID: datasetID, DocID: docID}, ScrollOptions{Limit: 1, PayloadFields: []string{"id"}})
	if err != nil {
		return false, err
	}
	return len(page.Points) > 0, nil
}

// chunkSelection is a supported chunk condition split into the mandatory
// dataset (and optional document) scope and the remaining payload filter.
type chunkSelection struct {
	scope      Scope
	additional map[string]any
	docIDs     []string // nonempty when doc_id was a list
	none       bool     // an empty id/doc_id list matches no point
}

type chunkShape int

const (
	shapeDelete       chunkShape = iota // doc_id, doc_id list, id list or the bare dataset
	shapeAvailability                   // id list, one id string, a single doc_id, or an id match inside one document
	shapeSearch                         // doc_id or doc_id list (Search has already dropped a scope kb_id)
)

// parseChunkCondition translates the conditions Go callers send, following
// _build_filter (qdrant_conn.py:529-578): lists become MatchAny, strings
// MatchValue, available_int=0 a range below 1 and any other value its negation.
// A kb_id key is accepted only when it repeats the dataset scope.
func parseChunkCondition(condition map[string]any, datasetID string, shape chunkShape) (chunkSelection, error) {
	sel := chunkSelection{scope: Scope{DatasetID: datasetID}}
	if strings.TrimSpace(datasetID) == "" {
		return sel, ErrScope
	}
	var must []any
	selectors := 0
	for key, value := range condition {
		switch key {
		case "kb_id":
			if s, ok := value.(string); !ok || s != datasetID || shape == shapeSearch {
				return sel, unsupported(fmt.Sprintf("chunk condition kb_id=%v", value))
			}
		case "doc_id":
			selectors++
			if s, ok := value.(string); ok && strings.TrimSpace(s) != "" {
				sel.scope.DocID = s
				continue
			}
			ids, ok := stringList(value)
			if !ok || shape == shapeAvailability {
				return sel, unsupported(fmt.Sprintf("chunk condition doc_id=%T", value))
			}
			if len(ids) == 0 {
				sel.none = true
				continue
			}
			sel.docIDs = ids
			must = append(must, map[string]any{"key": "doc_id", "match": map[string]any{"any": ids}})
		case "id":
			selectors++
			ids, ok := stringList(value)
			if scalar, isScalar := value.(string); isScalar && shape == shapeAvailability {
				// The chunk switch names one chunk by its id string.
				ids, ok = []string{scalar}, strings.TrimSpace(scalar) != ""
			}
			if !ok || shape == shapeSearch {
				return sel, unsupported(fmt.Sprintf("chunk condition id=%T", value))
			}
			if len(ids) == 0 {
				sel.none = true
				continue
			}
			must = append(must, map[string]any{"key": "id", "match": map[string]any{"any": ids}})
		case "available_int":
			n, ok := integerValue(value)
			if !ok || shape != shapeDelete {
				return sel, unsupported(fmt.Sprintf("chunk condition available_int=%v", value))
			}
			below := map[string]any{"key": "available_int", "range": map[string]any{"lt": 1}}
			if n == 0 {
				must = append(must, below)
			} else {
				must = append(must, map[string]any{"must_not": []any{below}})
			}
		default:
			return sel, unsupported("chunk condition key " + key)
		}
	}
	_, hasAvailability := condition["available_int"]
	if _, hasDoc := condition["doc_id"]; hasAvailability && !hasDoc {
		return sel, unsupported("available_int without doc_id")
	}
	// The chunk API deletes selected ids of one document ({id: [...], doc_id}),
	// which the fork's delete accepts: the document becomes part of the scope.
	// The chunk switch does the same for one availability write: the document
	// stays in the scope next to the id match.
	if selectors > 1 && (shape == shapeSearch || sel.scope.DocID == "") {
		return sel, unsupported("chunk condition with both id and doc_id")
	}
	if selectors == 0 {
		if _, ok := condition["kb_id"]; !ok || shape != shapeDelete || len(condition) != 1 {
			return sel, unsupported("chunk condition without id or doc_id")
		}
		// Dataset-wide delete: the explicit kb_id condition is what
		// DeleteMatchingPoints requires before it removes a whole dataset.
		must = append(must, map[string]any{"key": "kb_id", "match": map[string]any{"value": datasetID}})
	}
	switch len(must) {
	case 0:
	case 1:
		sel.additional = must[0].(map[string]any)
	default:
		sel.additional = map[string]any{"must": must}
	}
	return sel, nil
}

func stringList(value any) ([]string, bool) {
	var out []string
	switch v := value.(type) {
	case []string:
		out = append([]string{}, v...)
	case []any:
		out = make([]string, 0, len(v))
		for _, item := range v {
			s, ok := item.(string)
			if !ok {
				return nil, false
			}
			out = append(out, s)
		}
	default:
		return nil, false
	}
	for _, s := range out {
		if strings.TrimSpace(s) == "" {
			return nil, false
		}
	}
	return out, true
}

func integerValue(value any) (int64, bool) {
	switch v := value.(type) {
	case int:
		return int64(v), true
	case int32:
		return int64(v), true
	case int64:
		return v, true
	case float64:
		if v == math.Trunc(v) && !math.IsInf(v, 0) {
			return int64(v), true
		}
	}
	return 0, false
}

func finiteNumber(value any) (any, bool) {
	switch v := value.(type) {
	case int, int32, int64:
		return v, true
	case float64:
		return v, !math.IsNaN(v) && !math.IsInf(v, 0)
	}
	return nil, false
}

// DeleteChunks follows qdrant_conn.py delete (:1706-1744): it scopes to the
// dataset, deletes a scrolled snapshot synchronously and verifies that no
// matching point remains. A missing collection deletes nothing.
func (e *DocEngine) DeleteChunks(ctx context.Context, condition map[string]interface{}, baseName string, datasetID string) (int64, error) {
	if err := chunkCollection(baseName); err != nil {
		return 0, err
	}
	sel, err := parseChunkCondition(condition, datasetID, shapeDelete)
	if err != nil || sel.none {
		return 0, err
	}
	if err := e.assertTextWritable(ctx, baseName); err != nil {
		return 0, err
	}
	exists, err := e.client.CollectionExists(ctx, baseName)
	if err != nil || !exists {
		return 0, err
	}
	n, err := e.client.DeleteMatchingPoints(ctx, baseName, sel.scope, sel.additional)
	if err != nil {
		return int64(n), err
	}
	remaining, err := e.client.ScrollPoints(ctx, baseName, sel.scope, ScrollOptions{Limit: 1, PayloadFields: []string{}, AdditionalFilter: sel.additional})
	if err != nil {
		return int64(n), err
	}
	if len(remaining.Points) > 0 {
		return int64(n), fmt.Errorf("Qdrant delete verification failed for collection %s", baseName)
	}
	return int64(n), nil
}

// forkRetrievalRoute names, in every Search refusal, the route that retrieves
// the fork's datasets (Gate Q1): the backstop behind the entries' own guards.
const forkRetrievalRoute = " (fork datasets are retrieved through POST /api/v1/retrieval)"

// searchFilter returns the doc_id condition a lifecycle read may carry: doc_id
// alone, or doc_id with a kb_id that repeats the request's one dataset (a
// string or a one-element list), which qdrant_conn.py search merges into every
// condition (:1760, :1777) and engine.VisitChunkGroups adds. That kb_id is
// dropped: the scope already filters on the dataset.
func searchFilter(filter map[string]any, datasetID string) (map[string]any, bool) {
	docID, ok := filter["doc_id"]
	if !ok {
		return nil, false
	}
	switch len(filter) {
	case 1:
		return filter, true
	case 2:
		kbID, ok := filter["kb_id"]
		if !ok {
			return nil, false
		}
		if s, isString := kbID.(string); isString {
			if s != datasetID || strings.TrimSpace(s) == "" {
				return nil, false
			}
		} else if ids, isList := stringList(kbID); !isList || len(ids) != 1 || ids[0] != datasetID {
			return nil, false
		}
		return map[string]any{"doc_id": docID}, true
	default:
		return nil, false
	}
}

// Search serves only the filter-only lifecycle reads: one text collection,
// one dataset, a doc_id condition (with an optional kb_id that repeats the
// dataset, see searchFilter) and a payload projection. It mirrors the
// scroll branch of qdrant_conn.py search (:1487-1504): no default availability
// filter (so IncludeUnavailable changes nothing), an exact total and an
// offset/limit window over the scroll order.
func (e *DocEngine) Search(ctx context.Context, req *types.SearchRequest) (*types.SearchResult, error) {
	if req == nil {
		return nil, fmt.Errorf("nil search request")
	}
	if len(req.MatchExprs) > 0 || len(req.RankFeature) > 0 || (req.OrderBy != nil && len(req.OrderBy.Fields) > 0) {
		return nil, unsupported("retrieval search" + forkRetrievalRoute)
	}
	if len(req.IndexNames) != 1 || len(req.KbIDs) != 1 {
		return nil, unsupported("search across several collections or datasets" + forkRetrievalRoute)
	}
	collection := req.IndexNames[0]
	if err := chunkCollection(collection); err != nil {
		return nil, err
	}
	filter, ok := searchFilter(req.Filter, req.KbIDs[0])
	if !ok {
		return nil, unsupported(fmt.Sprintf("search filter %v", req.Filter) + forkRetrievalRoute)
	}
	sel, err := parseChunkCondition(filter, req.KbIDs[0], shapeSearch)
	if err != nil {
		return nil, err
	}
	if req.Offset < 0 || req.Limit <= 0 {
		return nil, fmt.Errorf("search window offset=%d limit=%d", req.Offset, req.Limit)
	}
	var fields []string
	if len(req.SelectFields) > 0 {
		fields = []string{"id", "doc_id"}
		for _, field := range req.SelectFields {
			if field == "*" || strings.HasSuffix(field, "_vec") {
				return nil, unsupported("search projection " + field)
			}
			if !containsString(fields, field) {
				fields = append(fields, field)
			}
		}
	}
	empty := &types.SearchResult{Chunks: []map[string]interface{}{}}
	if sel.none {
		return empty, nil
	}
	exists, err := e.client.CollectionExists(ctx, collection)
	if err != nil || !exists {
		return empty, err
	}
	points, err := e.scrollChunks(ctx, collection, sel, fields)
	if err != nil {
		return nil, err
	}
	result := &types.SearchResult{Chunks: []map[string]interface{}{}, Total: int64(len(points))}
	end := min(req.Offset+req.Limit, len(points))
	for i := req.Offset; i < end; i++ {
		p := points[i]
		row := normalizeNumbers(p.Payload).(map[string]any)
		if fields != nil {
			for key := range row {
				if !containsString(req.SelectFields, key) {
					delete(row, key)
				}
			}
		}
		id := externalPointID(p)
		row["id"] = id
		row["_id"] = id
		result.Chunks = append(result.Chunks, row)
	}
	return result, nil
}

// scrollChunks follows the scroll cursor to the end, as _iter_scroll_points
// does, and rechecks a doc_id list against every returned payload.
func (e *DocEngine) scrollChunks(ctx context.Context, collection string, sel chunkSelection, fields []string) ([]PointRecord, error) {
	var offset any
	var out []PointRecord
	seen := map[string]bool{}
	for {
		page, err := e.client.ScrollPoints(ctx, collection, sel.scope, ScrollOptions{Offset: offset, Limit: scrollBatchSize, PayloadFields: fields, AdditionalFilter: sel.additional})
		if err != nil {
			return nil, err
		}
		for _, p := range page.Points {
			key := fmt.Sprint(p.ID)
			if seen[key] {
				return nil, fmt.Errorf("duplicate scroll point %s", key)
			}
			seen[key] = true
			if sel.docIDs != nil && !contains(sel.docIDs, p.Payload["doc_id"]) {
				return nil, ErrScope
			}
			out = append(out, p)
		}
		if page.NextOffset == nil {
			return out, nil
		}
		if len(page.Points) == 0 || fmt.Sprint(page.NextOffset) == fmt.Sprint(offset) {
			return nil, fmt.Errorf("nonadvancing Qdrant scroll cursor")
		}
		offset = page.NextOffset
	}
}

// availableFilter is the fork's `available_int: 1` condition (qdrant_conn.py
// :611-615): a point without the flag counts as available.
var availableFilter = map[string]any{"must_not": []any{map[string]any{"key": "available_int", "range": map[string]any{"lt": 1}}}}

// ScrollAvailableIDs is the embedding check's sampler read (F-SET-4 v2 §1):
// the fork's filter-only search on {kb_id, available_int: 1} scrolls the
// dataset's available points once, in scroll order (qdrant_conn.py
// :1636-1666); get_doc_ids answers each point's _id, the payload id, else the
// storage id (externalPointID). A missing collection answers nil, the
// sampler's not_found branch. Search keeps refusing this filter (Gate Q1).
func (e *DocEngine) ScrollAvailableIDs(ctx context.Context, collection, kbID string) ([]any, error) {
	if err := chunkCollection(collection); err != nil {
		return nil, err
	}
	if strings.TrimSpace(kbID) == "" {
		return nil, ErrScope
	}
	exists, err := e.client.CollectionExists(ctx, collection)
	if err != nil || !exists {
		return nil, err
	}
	points, err := e.scrollChunks(ctx, collection, chunkSelection{scope: Scope{DatasetID: kbID}, additional: availableFilter},
		[]string{"id", "doc_id"})
	if err != nil {
		return nil, err
	}
	ids := make([]any, 0, len(points))
	for _, p := range points {
		ids = append(ids, externalPointID(p))
	}
	return ids, nil
}

// externalPointID mirrors _extract_point_id: the payload id, else the storage id.
func externalPointID(p PointRecord) any {
	if id, ok := p.Payload["id"]; ok && id != nil {
		return normalizeNumbers(id)
	}
	return normalizeNumbers(p.ID)
}

// normalizeNumbers turns json.Number into float64 so callers see the same
// value types as from the Elasticsearch engine's decoder.
func normalizeNumbers(value any) any {
	switch v := value.(type) {
	case json.Number:
		// Numbers read as float64, as the elasticsearch engine returns them.
		// An integer that float64 cannot hold exactly stays an exact int64, as
		// Python's json keeps it, so a read-modify-write never rounds it.
		if i, err := v.Int64(); err == nil && (i > 1<<53 || i < -(1<<53)) {
			return i
		}
		if f, err := v.Float64(); err == nil {
			return f
		}
		return v.String()
	case map[string]any:
		out := make(map[string]any, len(v))
		for key, item := range v {
			out[key] = normalizeNumbers(item)
		}
		return out
	case []any:
		out := make([]any, len(v))
		for i, item := range v {
			out[i] = normalizeNumbers(item)
		}
		return out
	default:
		return value
	}
}

// GetChunk retrieves the point by its storage id and returns the payload,
// the dense vector under its q_<size>_vec alias (qdrant_conn.py get) and "id".
// A point owned by another dataset reads as absent, and so does a missing
// collection: Qdrant answers the by-id read with 404 (invariant 204).
func (e *DocEngine) GetChunk(ctx context.Context, baseName, chunkID string, datasetIDs []string) (interface{}, error) {
	if err := chunkCollection(baseName); err != nil {
		return nil, err
	}
	if !validDatasetIDs(datasetIDs) || strings.TrimSpace(chunkID) == "" {
		return nil, ErrScope
	}
	id, err := StorageID(chunkID)
	if err != nil {
		return nil, err
	}
	var records []PointRecord
	if err := e.client.request(ctx, "POST", baseName, "/points", map[string]any{"ids": []any{id}, "with_payload": true, "with_vector": []string{DenseVector}}, &records); err != nil {
		var status *StatusError
		if errors.As(err, &status) && status.Status == http.StatusNotFound {
			return nil, nil
		}
		return nil, err
	}
	if len(records) == 0 {
		return nil, nil
	}
	p := records[0]
	if len(records) != 1 || !sameStorageID(p.ID, id) || !sameExternalID(p.Payload["id"], chunkID) {
		return nil, ErrScope
	}
	if !contains(datasetIDs, p.Payload["kb_id"]) {
		return nil, nil
	}
	chunk := normalizeNumbers(p.Payload).(map[string]any)
	if dense, ok := normalizeNumbers(p.Vector[DenseVector]).([]any); ok && len(dense) > 0 {
		chunk[common.VectorColumnName(len(dense))] = dense
	}
	chunk["id"] = chunkID
	return chunk, nil
}

// UpdateChunks applies only payload-only patches, which qdrant_conn.py update
// (:1586-1704) writes without touching vectors because neither available_int
// nor pagerank_fea is a text-lexical source field. Supported:
//   - {id: [..]}, {id: s}, {doc_id: s} or {id: [..] or s, doc_id: s} with
//     exactly {available_int: n}; the chunk switch also repeats the id in the
//     value ({id: s, doc_id: d} with {id: s, available_int: n}), and that id is
//     never written;
//   - {kb_id} with exactly {pagerank_fea: number};
//   - {exists: pagerank_fea} with exactly {remove: pagerank_fea}.
func (e *DocEngine) UpdateChunks(ctx context.Context, condition map[string]interface{}, newValue map[string]interface{}, baseName string, datasetID string) error {
	if err := chunkCollection(baseName); err != nil {
		return err
	}
	if strings.TrimSpace(datasetID) == "" {
		return ErrScope
	}
	scope := Scope{DatasetID: datasetID}
	var suffix string
	var body map[string]any
	switch {
	case newValue["available_int"] != nil && availabilityValue(condition, newValue):
		n, ok := integerValue(newValue["available_int"])
		if !ok {
			return unsupported(fmt.Sprintf("available_int=%v", newValue["available_int"]))
		}
		sel, err := parseChunkCondition(condition, datasetID, shapeAvailability)
		if err != nil || sel.none {
			return err
		}
		suffix, body = "/points/payload?wait=true", map[string]any{"payload": map[string]any{"available_int": n}, "filter": scopedFilter(sel.scope, nil, sel.additional)}
	case len(newValue) == 1 && newValue[pagerankField] != nil:
		value, ok := finiteNumber(newValue[pagerankField])
		if !ok || len(condition) != 1 || condition["kb_id"] != datasetID {
			return unsupported(fmt.Sprintf("pagerank update %v on %v", newValue, condition))
		}
		suffix, body = "/points/payload?wait=true", map[string]any{"payload": map[string]any{pagerankField: value}, "filter": scopedFilter(scope, nil, nil)}
	case len(newValue) == 1 && newValue["remove"] == pagerankField:
		if len(condition) != 1 || condition["exists"] != pagerankField {
			return unsupported(fmt.Sprintf("pagerank removal on %v", condition))
		}
		// "exists" is must_not IsEmpty (_build_filter :539-541).
		present := map[string]any{"must_not": []any{map[string]any{"is_empty": map[string]any{"key": pagerankField}}}}
		suffix, body = "/points/payload/delete?wait=true", map[string]any{"keys": []string{pagerankField}, "filter": scopedFilter(scope, nil, present)}
	default:
		return unsupported(fmt.Sprintf("chunk update %v", keysOf(newValue)))
	}
	if err := e.assertTextWritable(ctx, baseName); err != nil {
		return err
	}
	exists, err := e.client.CollectionExists(ctx, baseName)
	if err != nil {
		return err
	}
	if !exists {
		return fmt.Errorf("%w: %s", types.ErrIndexNotFound, baseName)
	}
	return e.client.request(ctx, "POST", baseName, suffix, body, nil)
}

// availabilityValue reports whether newValue is {available_int} or, for a
// condition naming one chunk by id string, {available_int, id} with that same id.
func availabilityValue(condition, newValue map[string]any) bool {
	if len(newValue) == 1 {
		return true
	}
	id, ok := newValue["id"].(string)
	conditionID, scalar := condition["id"].(string)
	return len(newValue) == 2 && ok && scalar && id == conditionID
}

func keysOf(m map[string]any) []string {
	keys := make([]string, 0, len(m))
	for key := range m {
		keys = append(keys, key)
	}
	slices.Sort(keys)
	return keys
}

// DropChunkStore removes every point of one dataset from the tenant text
// collection. qdrant_conn.py delete_idx (:1137-1157) returns without action for
// a dataset; dropping the whole tenant collection needs the fork's
// TextLexicalMigrator state transitions and is refused here.
func (e *DocEngine) DropChunkStore(ctx context.Context, baseName, datasetID string) error {
	if strings.TrimSpace(datasetID) == "" {
		return unsupported("DropChunkStore of a whole text collection")
	}
	_, err := e.DeleteChunks(ctx, map[string]any{"kb_id": datasetID}, baseName, datasetID)
	return err
}

func metadataCollection(tenantID string) (string, error) {
	name := metadataCollectionPrefix + tenantID
	if strings.TrimSpace(tenantID) == "" || !collectionName.MatchString(name) {
		return "", fmt.Errorf("invalid metadata tenant %q", tenantID)
	}
	return name, nil
}

// CreateMetadataStore matches create_doc_meta_idx (qdrant_conn.py:1022-1030):
// one named dense vector of size METADATA_VECTOR_SIZE, payload on disk.
func (e *DocEngine) CreateMetadataStore(ctx context.Context, tenantID string) error {
	name, err := metadataCollection(tenantID)
	if err != nil {
		return err
	}
	exists, err := e.client.CollectionExists(ctx, name)
	if err != nil || exists {
		return err
	}
	return e.client.request(ctx, "PUT", name, "", map[string]any{
		"vectors":         map[string]any{DenseVector: map[string]any{"size": metadataVectorSize, "distance": "Cosine"}},
		"on_disk_payload": true,
	}, nil)
}

// MetadataStoreExists returns transport errors instead of index_exist's false.
func (e *DocEngine) MetadataStoreExists(ctx context.Context, tenantID string) (bool, error) {
	name, err := metadataCollection(tenantID)
	if err != nil {
		return false, err
	}
	return e.client.CollectionExists(ctx, name)
}

func (e *DocEngine) DropMetadataStore(ctx context.Context, tenantID string) error {
	name, err := metadataCollection(tenantID)
	if err != nil {
		return err
	}
	exists, err := e.client.CollectionExists(ctx, name)
	if err != nil || !exists {
		return err
	}
	return e.client.request(ctx, "DELETE", name, "", nil, nil)
}

// InsertMetadata builds _make_point's metadata point (qdrant_conn.py:858-907):
// the row as payload, no available_int, and the [0.0] placeholder vector.
func (e *DocEngine) InsertMetadata(ctx context.Context, metadata []map[string]interface{}, tenantID string) ([]string, error) {
	name, err := metadataCollection(tenantID)
	if err != nil {
		return nil, err
	}
	if len(metadata) == 0 {
		return []string{}, nil
	}
	points := make([]any, 0, len(metadata))
	seen := make(map[string]bool, len(metadata))
	for _, row := range metadata {
		docID, idOK := row["id"].(string)
		kbID, kbOK := row["kb_id"].(string)
		if !idOK || !kbOK || strings.TrimSpace(docID) == "" || strings.TrimSpace(kbID) == "" {
			return nil, ErrScope
		}
		if seen[docID] {
			return nil, fmt.Errorf("duplicate metadata id %s", docID)
		}
		seen[docID] = true
		payload := make(map[string]any, len(row))
		for key, value := range row {
			if key != "id" && key != "kb_id" {
				if err := checkPayloadKeys([]string{key}); err != nil {
					return nil, err
				}
			}
			payload[key] = value
		}
		id, err := StorageID(docID)
		if err != nil {
			return nil, err
		}
		points = append(points, map[string]any{"id": id, "vector": map[string]any{DenseVector: denseJSON(make([]float64, metadataVectorSize))}, "payload": payload})
	}
	if err := e.client.request(ctx, "PUT", name, "/points?wait=true", map[string]any{"points": points}, nil); err != nil {
		return nil, err
	}
	return []string{}, nil
}

// UpdateMetadata follows update_document_metadata for a backend without
// replace_meta_fields (doc_metadata_service.py:602-640): an existing record is
// deleted by {"id": doc} and the complete record inserted again; an absent
// collection is created first. The new record is encoded before anything is
// deleted, so a value encoding/json refuses (a non-finite float) fails the
// call with the stored record intact.
func (e *DocEngine) UpdateMetadata(ctx context.Context, docID string, datasetID string, metaFields map[string]interface{}, tenantID string) error {
	name, err := metadataCollection(tenantID)
	if err != nil {
		return err
	}
	if strings.TrimSpace(docID) == "" || strings.TrimSpace(datasetID) == "" {
		return ErrScope
	}
	if metaFields == nil {
		metaFields = map[string]any{}
	}
	if _, err := json.Marshal(metaFields); err != nil {
		return fmt.Errorf("metadata of %s: %w", docID, err)
	}
	exists, err := e.client.CollectionExists(ctx, name)
	if err != nil {
		return err
	}
	if !exists {
		if err := e.CreateMetadataStore(ctx, tenantID); err != nil {
			return err
		}
	} else {
		current, err := e.getMetadata(ctx, name, docID)
		if err != nil {
			return err
		}
		if current != nil {
			if _, err := e.deleteMetadata(ctx, name, metadataMatch{ids: []string{docID}}); err != nil {
				return err
			}
		}
	}
	_, err = e.InsertMetadata(ctx, []map[string]any{{"id": docID, "kb_id": datasetID, "meta_fields": metaFields}}, tenantID)
	return err
}

// metadataMatch is a supported metadata condition: payload id and kb_id
// memberships, nil meaning unconstrained.
type metadataMatch struct {
	ids, kbIDs []string
}

func (m metadataMatch) filter() map[string]any {
	must := []any{}
	for _, cond := range []struct {
		key    string
		values []string
	}{{"id", m.ids}, {"kb_id", m.kbIDs}} {
		switch {
		case cond.values == nil:
		case len(cond.values) == 1:
			must = append(must, map[string]any{"key": cond.key, "match": map[string]any{"value": cond.values[0]}})
		default:
			must = append(must, map[string]any{"key": cond.key, "match": map[string]any{"any": cond.values}})
		}
	}
	return map[string]any{"must": must}
}

func (m metadataMatch) matches(payload map[string]any) bool {
	return (m.ids == nil || contains(m.ids, payload["id"])) && (m.kbIDs == nil || contains(m.kbIDs, payload["kb_id"]))
}

func (m metadataMatch) empty() bool {
	return (m.ids != nil && len(m.ids) == 0) || (m.kbIDs != nil && len(m.kbIDs) == 0)
}

// parseMetadataCondition accepts id and kb_id as a string or a string list.
// A metadata row's id is its document id.
func parseMetadataCondition(condition map[string]any, requireKB bool) (metadataMatch, error) {
	var m metadataMatch
	for key, value := range condition {
		values, ok := stringList(value)
		if s, isString := value.(string); isString && strings.TrimSpace(s) != "" {
			values, ok = []string{s}, true
		}
		if !ok {
			return m, unsupported(fmt.Sprintf("metadata condition %s=%T", key, value))
		}
		switch key {
		case "id":
			m.ids = values
		case "kb_id":
			m.kbIDs = values
		default:
			return m, unsupported("metadata condition key " + key)
		}
	}
	if (m.ids == nil && !requireKB) || (requireKB && m.kbIDs == nil) {
		return m, unsupported(fmt.Sprintf("metadata condition %v", keysOf(condition)))
	}
	return m, nil
}

// scrollMetadata reads every matching metadata point and rechecks each payload.
func (e *DocEngine) scrollMetadata(ctx context.Context, name string, m metadataMatch, fields []string, limit int) ([]PointRecord, error) {
	withPayload := any(true)
	if fields != nil {
		withPayload = fields
	}
	var offset any
	var out []PointRecord
	seen := map[string]bool{}
	for {
		body := map[string]any{"filter": m.filter(), "limit": limit, "with_payload": withPayload, "with_vector": false}
		if offset != nil {
			body["offset"] = offset
		}
		var page struct {
			Points     []PointRecord `json:"points"`
			NextOffset any           `json:"next_page_offset"`
		}
		if err := e.client.request(ctx, "POST", name, "/points/scroll", body, &page); err != nil {
			return nil, err
		}
		for _, p := range page.Points {
			key := fmt.Sprint(p.ID)
			if seen[key] || !m.matches(p.Payload) {
				return nil, ErrScope
			}
			seen[key] = true
			out = append(out, p)
		}
		if page.NextOffset == nil || limit == 1 {
			return out, nil
		}
		if len(page.Points) == 0 || fmt.Sprint(page.NextOffset) == fmt.Sprint(offset) {
			return nil, fmt.Errorf("nonadvancing Qdrant scroll cursor")
		}
		offset = page.NextOffset
	}
}

// deleteMetadata mirrors delete on a metadata collection: no kb_id is added
// beyond the condition, the snapshot is deleted synchronously and verified.
func (e *DocEngine) deleteMetadata(ctx context.Context, name string, m metadataMatch) (int64, error) {
	points, err := e.scrollMetadata(ctx, name, m, []string{"id", "kb_id"}, scrollBatchSize)
	if err != nil {
		return 0, err
	}
	for start := 0; start < len(points); start += scrollBatchSize {
		end := min(start+scrollBatchSize, len(points))
		ids := make([]any, 0, end-start)
		for _, p := range points[start:end] {
			ids = append(ids, p.ID)
		}
		filter := m.filter()
		filter["must"] = append([]any{map[string]any{"has_id": ids}}, filter["must"].([]any)...)
		if err := e.client.request(ctx, "POST", name, "/points/delete?wait=true", map[string]any{"filter": filter}, nil); err != nil {
			return int64(start), err
		}
	}
	remaining, err := e.scrollMetadata(ctx, name, m, []string{"id", "kb_id"}, 1)
	if err != nil {
		return int64(len(points)), err
	}
	if len(remaining) > 0 {
		return int64(len(points)), fmt.Errorf("Qdrant delete verification failed for collection %s", name)
	}
	return int64(len(points)), nil
}

// getMetadata retrieves one record by the storage id of its document id.
func (e *DocEngine) getMetadata(ctx context.Context, name, docID string) (*PointRecord, error) {
	id, err := StorageID(docID)
	if err != nil {
		return nil, err
	}
	var records []PointRecord
	if err := e.client.request(ctx, "POST", name, "/points", map[string]any{"ids": []any{id}, "with_payload": true, "with_vector": false}, &records); err != nil {
		return nil, err
	}
	if len(records) == 0 {
		return nil, nil
	}
	if len(records) != 1 || !sameStorageID(records[0].ID, id) || records[0].Payload["id"] != docID {
		return nil, ErrScope
	}
	return &records[0], nil
}

// DeleteMetadata supports {id}, {id, kb_id}, {id: [..]} and {doc_id: [..]}.
// A missing collection deletes nothing.
func (e *DocEngine) DeleteMetadata(ctx context.Context, condition map[string]interface{}, tenantID string) (int64, error) {
	name, err := metadataCollection(tenantID)
	if err != nil {
		return 0, err
	}
	m, err := parseMetadataCondition(condition, false)
	if err != nil || m.empty() {
		return 0, err
	}
	exists, err := e.client.CollectionExists(ctx, name)
	if err != nil || !exists {
		return 0, err
	}
	return e.deleteMetadata(ctx, name, m)
}

// DeleteMetadataKeys follows the fork's batch metadata path: a record left
// empty is deleted, otherwise the remainder replaces it via UpdateMetadata.
func (e *DocEngine) DeleteMetadataKeys(ctx context.Context, docID string, datasetID string, keys []string, tenantID string) error {
	name, err := metadataCollection(tenantID)
	if err != nil {
		return err
	}
	exists, err := e.client.CollectionExists(ctx, name)
	if err != nil {
		return err
	}
	if !exists {
		return fmt.Errorf("%w: '%s'", types.ErrIndexNotFound, name)
	}
	record, err := e.getMetadata(ctx, name, docID)
	if err != nil {
		return err
	}
	if record == nil || record.Payload["kb_id"] != datasetID {
		return fmt.Errorf("document not found: %s", docID)
	}
	var current map[string]any
	switch v := record.Payload["meta_fields"].(type) {
	case map[string]any:
		current = v
	case string:
		decoder := json.NewDecoder(strings.NewReader(v))
		decoder.UseNumber()
		if err := decoder.Decode(&current); err != nil {
			return fmt.Errorf("invalid meta_fields for %s: %w", docID, err)
		}
	}
	remaining := make(map[string]any, len(current))
	for key, value := range current {
		if !slices.Contains(keys, key) {
			remaining[key] = value
		}
	}
	if len(remaining) == len(current) {
		return nil
	}
	if len(remaining) == 0 {
		_, err := e.deleteMetadata(ctx, name, metadataMatch{ids: []string{docID}, kbIDs: []string{datasetID}})
		return err
	}
	return e.UpdateMetadata(ctx, docID, datasetID, remaining, tenantID)
}

// SearchMetadata serves the dataset-scoped reads of internal/service/metadata.go:
// {id: [..], kb_id} document lookup and {kb_id: [..]} enumeration. Like the
// Elasticsearch engine, a missing collection reads as empty.
func (e *DocEngine) SearchMetadata(ctx context.Context, req *types.SearchMetadataRequest) (*types.SearchMetadataResult, error) {
	if req == nil {
		return nil, fmt.Errorf("nil metadata search request")
	}
	name, err := metadataCollection(req.TenantID)
	if err != nil {
		return nil, err
	}
	if req.OrderBy != nil && len(req.OrderBy.Fields) > 0 {
		return nil, unsupported("ordered metadata search")
	}
	m, err := parseMetadataCondition(req.Filter, true)
	if err != nil {
		return nil, err
	}
	offset := max(req.Offset, 0)
	limit := req.Limit
	if limit <= 0 {
		limit = 30
	}
	var fields []string
	if len(req.SelectFields) > 0 {
		fields = []string{"id", "kb_id"}
		for _, field := range req.SelectFields {
			if field == "*" {
				return nil, unsupported("metadata projection *")
			}
			if !containsString(fields, field) {
				fields = append(fields, field)
			}
		}
	}
	empty := &types.SearchMetadataResult{MetadataRecords: []map[string]interface{}{}}
	if m.empty() {
		return empty, nil
	}
	exists, err := e.client.CollectionExists(ctx, name)
	if err != nil || !exists {
		return empty, err
	}
	points, err := e.scrollMetadata(ctx, name, m, fields, scrollBatchSize)
	if err != nil {
		return nil, err
	}
	result := &types.SearchMetadataResult{MetadataRecords: []map[string]interface{}{}, Total: int64(len(points))}
	for i := offset; i < min(offset+limit, len(points)); i++ {
		row := normalizeNumbers(points[i].Payload).(map[string]any)
		if fields != nil {
			for key := range row {
				if !containsString(req.SelectFields, key) {
					delete(row, key)
				}
			}
		}
		id := externalPointID(points[i])
		row["id"] = id
		row["_id"] = id
		result.MetadataRecords = append(result.MetadataRecords, row)
	}
	return result, nil
}

// The helpers below operate on plain chunk maps exactly as the Elasticsearch
// engine's do; they perform no I/O.

func chunkID(chunk map[string]interface{}) (string, bool) {
	if id, ok := chunk["id"].(string); ok && id != "" {
		return id, true
	}
	if id, ok := chunk["_id"].(string); ok && id != "" {
		return id, true
	}
	return "", false
}

func (e *DocEngine) GetChunkIDs(chunks []map[string]interface{}) []string {
	ids := make([]string, 0, len(chunks))
	for _, chunk := range chunks {
		if id, ok := chunkID(chunk); ok {
			ids = append(ids, id)
		}
	}
	return ids
}

func (e *DocEngine) GetFields(chunks []map[string]interface{}, fields []string) map[string]map[string]interface{} {
	result := make(map[string]map[string]interface{})
	if len(fields) == 0 || len(chunks) == 0 {
		return result
	}
	for _, chunk := range chunks {
		id, ok := chunkID(chunk)
		if !ok {
			continue
		}
		if s, ok := chunk["id"].(string); !ok || s == "" {
			chunk["id"] = id
		}
		m := make(map[string]interface{})
		for _, field := range fields {
			val := chunk[field]
			if val == nil {
				continue
			}
			// A nested object (tag_feas) is rendered as JSON, the string form
			// the reranker parses; "%v" would give map[k:v] and score 0.
			if object, ok := val.(map[string]interface{}); ok {
				if raw, err := json.Marshal(object); err == nil {
					m[field] = string(raw)
					continue
				}
			}
			if list, ok := val.([]interface{}); ok && len(list) == 1 {
				if _, nested := list[0].([]interface{}); !nested {
					val = list[0]
				}
			}
			if _, ok := val.([]interface{}); ok {
				m[field] = val
				continue
			}
			if field == "available_int" {
				switch val.(type) {
				case int, float64:
					m[field] = val
					continue
				}
			}
			if _, ok := val.(string); !ok {
				val = fmt.Sprintf("%v", val)
			}
			m[field] = val
		}
		if len(m) > 0 {
			result[id] = m
		}
	}
	return result
}

func (e *DocEngine) GetAggregation(chunks []map[string]interface{}, fieldName string) []map[string]interface{} {
	if len(chunks) == 0 || fieldName == "" {
		return []map[string]interface{}{}
	}
	counts := make(map[string]int)
	count := func(tag string) {
		if tag = strings.TrimSpace(tag); tag != "" {
			counts[tag]++
		}
	}
	for _, chunk := range chunks {
		switch value := chunk[fieldName].(type) {
		case string:
			separator := ","
			if fieldName == "tag_kwd" && strings.Contains(value, "###") {
				separator = "###"
			}
			for tag := range strings.SplitSeq(value, separator) {
				count(tag)
			}
		case []interface{}:
			for _, item := range value {
				if s, ok := item.(string); ok {
					count(s)
				}
			}
		}
	}
	tags := make([]string, 0, len(counts))
	for tag := range counts {
		tags = append(tags, tag)
	}
	slices.SortFunc(tags, func(a, b string) int {
		if byCount := cmp.Compare(counts[b], counts[a]); byCount != 0 {
			return byCount
		}
		return cmp.Compare(a, b)
	})
	result := make([]map[string]interface{}, len(tags))
	for i, tag := range tags {
		result[i] = map[string]interface{}{"key": tag, "count": counts[tag]}
	}
	return result
}

func (e *DocEngine) GetHighlight(chunks []map[string]interface{}, keywords []string, fieldName string) map[string]string {
	result := make(map[string]string)
	pattern := highlightPattern(keywords)
	for _, chunk := range chunks {
		id, ok := chunkID(chunk)
		if !ok {
			continue
		}
		txt, ok := chunk[fieldName].(string)
		if !ok {
			continue
		}
		if pattern != nil {
			txt = pattern.ReplaceAllStringFunc(txt, func(match string) string { return "<em>" + match + "</em>" })
		}
		result[id] = txt
	}
	return result
}

func highlightPattern(keywords []string) *regexp.Regexp {
	nonEmpty := make([]string, 0, len(keywords))
	for _, keyword := range keywords {
		if keyword != "" {
			nonEmpty = append(nonEmpty, keyword)
		}
	}
	if len(nonEmpty) == 0 {
		return nil
	}
	slices.SortStableFunc(nonEmpty, func(a, b string) int {
		return cmp.Compare(utf8.RuneCountInString(b), utf8.RuneCountInString(a))
	})
	parts := make([]string, len(nonEmpty))
	for i, keyword := range nonEmpty {
		parts[i] = regexp.QuoteMeta(keyword)
		latin := true
		for _, r := range keyword {
			latin = latin && unicode.In(r, unicode.Latin)
		}
		if latin {
			parts[i] += `\p{Latin}*`
		}
	}
	return regexp.MustCompile("(?i)" + strings.Join(parts, "|"))
}

// GetScores reads the hits.hits[]._id/_score shape KNNScores results use.
func (e *DocEngine) GetScores(result map[string]interface{}) map[string]float64 {
	scores := make(map[string]float64)
	hits, ok := result["hits"].(map[string]interface{})
	if !ok {
		return scores
	}
	add := func(hit map[string]interface{}) {
		id, ok := hit["_id"].(string)
		score, isFloat := hit["_score"].(float64)
		if ok && id != "" && isFloat {
			scores[id] = score
		}
	}
	switch list := hits["hits"].(type) {
	case []interface{}:
		for _, item := range list {
			if hit, ok := item.(map[string]interface{}); ok {
				add(hit)
			}
		}
	case []map[string]interface{}:
		for _, hit := range list {
			add(hit)
		}
	}
	return scores
}

// VisionStore is the Qdrant client the vision lifecycle (purge, dataset
// delete, status toggle) uses; ordinary chunk operations never reach it.
func (e *DocEngine) VisionStore() *Client { return e.client }
