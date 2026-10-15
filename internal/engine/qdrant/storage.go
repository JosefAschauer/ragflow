package qdrant

import (
	"context"
	"encoding/json"
	"fmt"
	"math"
	"sort"
	"strings"
)

// Scope is supplied only after the caller authorizes a dataset and document.
// DocID may be empty for dataset-wide reads and sparse-vector cleanup.
type Scope struct{ DatasetID, DocID string }
type ScopedID struct {
	ID    any
	Scope Scope
}
type ScrollOptions struct {
	Offset           any
	Limit            int
	PayloadFields    []string
	Vectors          []string
	AdditionalFilter map[string]any
}
type ScrollPage struct {
	Points     []PointRecord
	NextOffset any
}
type VectorUpdate struct {
	Ref     ScopedID
	Vectors map[string]any
}

func (s Scope) validate(requireDoc bool) error {
	if s.DatasetID == "" || (requireDoc && s.DocID == "") {
		return ErrScope
	}
	return nil
}

func sameStorageID(got, want any) bool {
	if s, ok := got.(string); ok {
		w, ok := want.(string)
		if !ok {
			return false
		}
		if pythonUUID(s) && pythonUUID(w) {
			return uuidHex(s) == uuidHex(w)
		}
		return s == w
	}
	if n, ok := got.(json.Number); ok {
		return n.String() == fmt.Sprint(want)
	}
	return false
}
func uuidHex(s string) string {
	s = strings.ReplaceAll(s, "urn:", "")
	s = strings.ReplaceAll(s, "uuid:", "")
	s = strings.Trim(s, "{}")
	return strings.ToLower(strings.ReplaceAll(s, "-", ""))
}

func scopedFilter(scope Scope, id any, extra map[string]any) map[string]any {
	must := []any{map[string]any{"key": "kb_id", "match": map[string]any{"value": scope.DatasetID}}}
	if scope.DocID != "" {
		must = append(must, map[string]any{"key": "doc_id", "match": map[string]any{"value": scope.DocID}})
	}
	if id != nil {
		must = append(must, map[string]any{"has_id": []any{id}})
	}
	if extra != nil {
		must = append(must, extra)
	}
	return map[string]any{"must": must}
}

func (c *Client) ScrollPoints(ctx context.Context, collection string, scope Scope, opts ScrollOptions) (ScrollPage, error) {
	if err := scope.validate(false); err != nil {
		return ScrollPage{}, err
	}
	if opts.Limit <= 0 {
		return ScrollPage{}, fmt.Errorf("scroll limit must be positive")
	}
	if opts.AdditionalFilter != nil && len(opts.AdditionalFilter) == 0 {
		return ScrollPage{}, fmt.Errorf("empty additional filter")
	}
	if opts.Offset != nil {
		switch opts.Offset.(type) {
		case string, json.Number, int, int64, uint64:
		default:
			return ScrollPage{}, fmt.Errorf("invalid scroll offset type %T", opts.Offset)
		}
	}
	fields := any(true)
	if opts.PayloadFields != nil {
		projection := []string{"id", "kb_id", "doc_id"}
		for _, field := range opts.PayloadFields {
			if field == "" {
				return ScrollPage{}, fmt.Errorf("empty payload field")
			}
			if !containsString(projection, field) {
				projection = append(projection, field)
			}
		}
		fields = projection
	}
	body := map[string]any{"filter": scopedFilter(scope, nil, opts.AdditionalFilter), "limit": opts.Limit, "with_payload": fields, "with_vector": vectorSelector(opts.Vectors)}
	if opts.Offset != nil {
		body["offset"] = opts.Offset
	}
	var result struct {
		Points     []PointRecord `json:"points"`
		NextOffset any           `json:"next_page_offset"`
	}
	if err := c.request(ctx, "POST", collection, "/points/scroll", body, &result); err != nil {
		return ScrollPage{}, err
	}
	for i := range result.Points {
		p := &result.Points[i]
		if p.Payload["kb_id"] != scope.DatasetID || (scope.DocID != "" && p.Payload["doc_id"] != scope.DocID) {
			return ScrollPage{}, ErrScope
		}
		if opts.PayloadFields != nil {
			for key := range p.Payload {
				if !containsString(opts.PayloadFields, key) {
					delete(p.Payload, key)
				}
			}
		}
	}
	return ScrollPage{Points: result.Points, NextOffset: result.NextOffset}, nil
}
func containsString(xs []string, s string) bool {
	for _, v := range xs {
		if v == s {
			return true
		}
	}
	return false
}

func validateRefs(refs []ScopedID) (map[string]ScopedID, []any, error) {
	if len(refs) == 0 {
		return nil, nil, fmt.Errorf("empty point refs")
	}
	byStorage := make(map[string]ScopedID, len(refs))
	ids := make([]any, 0, len(refs))
	for _, ref := range refs {
		if err := ref.Scope.validate(true); err != nil {
			return nil, nil, err
		}
		id, err := StorageID(ref.ID)
		if err != nil {
			return nil, nil, err
		}
		key := fmt.Sprint(id)
		if _, ok := byStorage[key]; ok {
			return nil, nil, fmt.Errorf("duplicate point ID %s", key)
		}
		byStorage[key] = ref
		ids = append(ids, id)
	}
	return byStorage, ids, nil
}

func (c *Client) retrieveScoped(ctx context.Context, collection string, refs []ScopedID, vectors []string) ([]PointRecord, error) {
	_, ids, err := validateRefs(refs)
	if err != nil {
		return nil, err
	}
	out := make([]PointRecord, 0, len(refs))
	for start := 0; start < len(ids); start += 64 {
		end := start + 64
		if end > len(ids) {
			end = len(ids)
		}
		var records []PointRecord
		if err := c.request(ctx, "POST", collection, "/points", map[string]any{"ids": ids[start:end], "with_payload": true, "with_vector": vectorSelector(vectors)}, &records); err != nil {
			return nil, err
		}
		for _, p := range records {
			found := false
			for i := start; i < end; i++ {
				if !sameStorageID(p.ID, ids[i]) {
					continue
				}
				ref := refs[i]
				if p.Payload["kb_id"] != ref.Scope.DatasetID || p.Payload["doc_id"] != ref.Scope.DocID || !sameExternalID(p.Payload["id"], ref.ID) {
					return nil, ErrScope
				}
				found = true
				break
			}
			if !found {
				return nil, ErrScope
			}
			out = append(out, p)
		}
	}
	return out, nil
}

func (c *Client) RetrieveVisionVectors(ctx context.Context, collection string, refs []ScopedID) (map[string][][]float64, error) {
	if !strings.HasSuffix(collection, "_vision") {
		return nil, unsupported("vision vector retrieval from nonvision collection")
	}
	records, err := c.retrieveScoped(ctx, collection, refs, []string{VisionLateVector})
	if err != nil {
		return nil, err
	}
	out := make(map[string][][]float64, len(records))
	for _, p := range records {
		raw, ok := p.Vector[VisionLateVector]
		if !ok {
			continue
		}
		rows, ok := raw.([]any)
		if !ok {
			return nil, fmt.Errorf("invalid late vector response")
		}
		matrix := make([][]float64, 0, len(rows))
		for _, row := range rows {
			values, ok := row.([]any)
			if !ok {
				return nil, fmt.Errorf("invalid late vector row")
			}
			v := make([]float64, 0, len(values))
			for _, value := range values {
				n, ok := value.(json.Number)
				if !ok {
					return nil, fmt.Errorf("invalid late vector value")
				}
				f, err := n.Float64()
				if err != nil {
					return nil, err
				}
				v = append(v, f)
			}
			matrix = append(matrix, v)
		}
		out[fmt.Sprint(p.Payload["id"])] = matrix
	}
	return out, nil
}

func (c *Client) GetPointsPayloads(ctx context.Context, collections []string, refs []ScopedID) (map[string]map[string]any, error) {
	if len(collections) == 0 {
		return nil, fmt.Errorf("empty collections")
	}
	if _, _, err := validateRefs(refs); err != nil {
		return nil, err
	}
	remaining := append([]ScopedID(nil), refs...)
	out := make(map[string]map[string]any, len(refs))
	for _, collection := range collections {
		if !collectionName.MatchString(collection) {
			return nil, fmt.Errorf("invalid collection %q", collection)
		}
		if len(remaining) == 0 {
			break
		}
		exists, err := c.CollectionExists(ctx, collection)
		if err != nil {
			return nil, err
		}
		if !exists {
			continue
		}
		records, err := c.retrieveScoped(ctx, collection, remaining, nil)
		if err != nil {
			return nil, err
		}
		for _, p := range records {
			out[fmt.Sprint(p.Payload["id"])] = p.Payload
		}
		kept := remaining[:0]
		for _, ref := range remaining {
			if _, ok := out[fmt.Sprint(ref.ID)]; !ok {
				kept = append(kept, ref)
			}
		}
		remaining = kept
	}
	return out, nil
}

func (c *Client) snapshotStorageIDs(ctx context.Context, collection string, scope Scope) ([]any, error) {
	return c.snapshotStorageIDsFiltered(ctx, collection, scope, nil)
}

func (c *Client) snapshotStorageIDsFiltered(ctx context.Context, collection string, scope Scope, additional map[string]any) ([]any, error) {
	var offset any
	seen := map[string]bool{}
	ids := []any{}
	for {
		page, err := c.ScrollPoints(ctx, collection, scope, ScrollOptions{Offset: offset, Limit: 256, AdditionalFilter: additional})
		if err != nil {
			return nil, err
		}
		for _, p := range page.Points {
			key := fmt.Sprint(p.ID)
			if seen[key] {
				return nil, fmt.Errorf("duplicate scroll point %s", key)
			}
			seen[key] = true
			ids = append(ids, p.ID)
		}
		if page.NextOffset == nil {
			return ids, nil
		}
		if len(page.Points) == 0 || fmt.Sprint(page.NextOffset) == fmt.Sprint(offset) {
			return nil, fmt.Errorf("nonadvancing Qdrant scroll cursor")
		}
		offset = page.NextOffset
	}
}

func (c *Client) DeletePoints(ctx context.Context, collection, datasetID, docID string) (int, error) {
	scope := Scope{DatasetID: datasetID, DocID: docID}
	if err := scope.validate(true); err != nil {
		return 0, err
	}
	return c.DeleteMatchingPoints(ctx, collection, scope, nil)
}

// DeleteMatchingPoints keeps the mandatory scope outside the additional
// condition. Dataset-wide deletes require an explicit additional condition.
func (c *Client) DeleteMatchingPoints(ctx context.Context, collection string, scope Scope, additional map[string]any) (int, error) {
	if err := scope.validate(false); err != nil {
		return 0, err
	}
	if scope.DocID == "" && len(additional) == 0 {
		return 0, ErrScope
	}
	ids, err := c.snapshotStorageIDsFiltered(ctx, collection, scope, additional)
	if err != nil {
		return 0, err
	}
	for start := 0; start < len(ids); start += 256 {
		end := start + 256
		if end > len(ids) {
			end = len(ids)
		}
		selector := map[string]any{"has_id": ids[start:end]}
		if additional != nil {
			selector = map[string]any{"must": []any{selector, additional}}
		}
		filter := scopedFilter(scope, nil, selector)
		if err := c.request(ctx, "POST", collection, "/points/delete?wait=true", map[string]any{"filter": filter}, nil); err != nil {
			return start, err
		}
	}
	return len(ids), nil
}

func (c *Client) CleanupDocument(ctx context.Context, collections []string, scope Scope) (int, error) {
	if err := scope.validate(true); err != nil {
		return 0, err
	}
	if len(collections) == 0 {
		return 0, fmt.Errorf("empty cleanup collections")
	}
	seen := map[string]bool{}
	for _, collection := range collections {
		if !collectionName.MatchString(collection) || seen[collection] {
			return 0, fmt.Errorf("invalid or duplicate cleanup collection %q", collection)
		}
		seen[collection] = true
	}
	total := 0
	for _, collection := range collections {
		exists, err := c.CollectionExists(ctx, collection)
		if err != nil {
			return total, err
		}
		if !exists {
			continue
		}
		n, err := c.DeletePoints(ctx, collection, scope.DatasetID, scope.DocID)
		total += n
		if err != nil {
			return total, err
		}
	}
	return total, nil
}

func (c *Client) DeleteSparseVectorsByDataset(ctx context.Context, collection, datasetID string) (int, error) {
	if !strings.HasSuffix(collection, "_vision") || datasetID == "" {
		return 0, ErrScope
	}
	scope := Scope{DatasetID: datasetID}
	ids, err := c.snapshotStorageIDs(ctx, collection, scope)
	if err != nil {
		return 0, err
	}
	for start := 0; start < len(ids); start += 256 {
		end := start + 256
		if end > len(ids) {
			end = len(ids)
		}
		filter := scopedFilter(scope, nil, map[string]any{"has_id": ids[start:end]})
		if err := c.request(ctx, "POST", collection, "/points/vectors/delete?wait=true", map[string]any{"filter": filter, "vectors": []string{SparseVectorName}}, nil); err != nil {
			return start, err
		}
	}
	return len(ids), nil
}

// textSimilarityVectors are the text collection's similarity vectors, which a
// chunk row without evidence text does not carry (PB-3 remedy B).
var textSimilarityVectors = []string{DenseVector, SparseVectorName, TextLexicalVector}

// DeleteTextSimilarityVectors deletes dense, sparse and text_lexical from the
// referenced points of an ordinary text collection and keeps their payloads
// (remedy B migration, fq21_remedy_b_plan.md Q6). Vision and metadata
// collections are refused, and every ref must name its dataset and document.
// Each request names at most 256 ids of one (kb_id, doc_id) scope inside that
// scope's filter, so an id whose point lies outside its scope is not touched.
// Deleting a vector a point does not carry is a no-op on Qdrant 1.19. It
// returns how many refs the completed requests covered.
func (c *Client) DeleteTextSimilarityVectors(ctx context.Context, collection string, refs []ScopedID) (int, error) {
	if err := chunkCollection(collection); err != nil {
		return 0, err
	}
	if _, _, err := validateRefs(refs); err != nil {
		return 0, err
	}
	groups := map[Scope][]any{}
	scopes := []Scope{}
	for _, ref := range refs {
		id, _ := StorageID(ref.ID)
		if _, ok := groups[ref.Scope]; !ok {
			scopes = append(scopes, ref.Scope)
		}
		groups[ref.Scope] = append(groups[ref.Scope], id)
	}
	sort.Slice(scopes, func(i, j int) bool {
		if scopes[i].DatasetID != scopes[j].DatasetID {
			return scopes[i].DatasetID < scopes[j].DatasetID
		}
		return scopes[i].DocID < scopes[j].DocID
	})
	sent := 0
	for _, scope := range scopes {
		ids := groups[scope]
		for start := 0; start < len(ids); start += 256 {
			end := min(start+256, len(ids))
			body := map[string]any{"filter": scopedFilter(scope, nil, map[string]any{"has_id": ids[start:end]}), "vector": textSimilarityVectors}
			if err := c.request(ctx, "POST", collection, "/points/vectors/delete?wait=true", body, nil); err != nil {
				return sent, err
			}
			sent += end - start
		}
	}
	return sent, nil
}

// UpdateNamedVectors updates only supplied names; all other vectors and the
// canonical payload remain intact. A scoped update_filter guards ownership at
// mutation time as well as at the preceding read.
func (c *Client) UpdateNamedVectors(ctx context.Context, collection string, updates []VectorUpdate) error {
	if len(updates) == 0 {
		return fmt.Errorf("empty vector updates")
	}
	refs := make([]ScopedID, 0, len(updates))
	for _, update := range updates {
		if len(update.Vectors) == 0 {
			return fmt.Errorf("empty vector patch")
		}
		for name, value := range update.Vectors {
			if err := validateNamedVectorPatch(collection, name, value); err != nil {
				return err
			}
		}
		refs = append(refs, update.Ref)
	}
	if _, _, err := validateRefs(refs); err != nil {
		return err
	}
	bodies := make([]json.RawMessage, len(updates))
	for i, update := range updates {
		id, _ := StorageID(update.Ref.ID)
		body := map[string]any{"points": []any{map[string]any{"id": id, "vector": wireVectors(update.Vectors)}}, "update_filter": scopedFilter(update.Ref.Scope, id, nil)}
		encoded, err := json.Marshal(body)
		if err != nil {
			return fmt.Errorf("invalid vector update %d: %w", i, err)
		}
		bodies[i] = encoded
	}
	// A foreign or missing point aborts the entire batch before the first write.
	records, err := c.retrieveScoped(ctx, collection, refs, nil)
	if err != nil {
		return err
	}
	if len(records) != len(refs) {
		return ErrScope
	}
	for _, body := range bodies {
		if err := c.request(ctx, "PUT", collection, "/points/vectors?wait=true", body, nil); err != nil {
			return err
		}
	}
	return nil
}

func validateNamedVectorPatch(collection, name string, value any) error {
	vision := strings.HasSuffix(collection, "_vision")
	switch name {
	case DenseVector, VisionGlobalVector:
		if (name == DenseVector && vision) || (name == VisionGlobalVector && !vision) {
			return unsupported("unexpected named vector " + name)
		}
		v, ok := value.([]float64)
		if !ok || !finiteVector(v) {
			return unsupported("dense vector patch shape " + name)
		}
	case VisionDenseVector, VisionLateVector:
		if !vision {
			return unsupported("unexpected named vector " + name)
		}
		v, ok := value.([][]float64)
		if !ok || len(v) == 0 {
			return unsupported("multivector patch shape " + name)
		}
		width := len(v[0])
		for _, row := range v {
			if len(row) != width || !finiteVector(row) {
				return unsupported("multivector patch shape " + name)
			}
		}
	case SparseVectorName, TextLexicalVector:
		if name == TextLexicalVector && vision {
			return unsupported("unexpected named vector " + name)
		}
		s, ok := value.(Sparse)
		if !ok || len(s.Indices) != len(s.Values) || !finiteValues(s.Values) {
			return unsupported("sparse vector patch shape " + name)
		}
	default:
		return unsupported("unknown vector " + name)
	}
	return nil
}

func finiteVector(v []float64) bool {
	return len(v) > 0 && finiteValues(v)
}

func finiteValues(v []float64) bool {
	for _, value := range v {
		if math.IsNaN(value) || math.IsInf(value, 0) {
			return false
		}
	}
	return true
}

func (c *Client) EnrichPoint(ctx context.Context, collection, datasetID, docID string, id any, fields map[string]any) (*PriorPayload, error) {
	return c.SetPayloadFields(ctx, collection, datasetID, docID, id, fields)
}
