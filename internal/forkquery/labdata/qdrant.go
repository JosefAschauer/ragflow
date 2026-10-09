package labdata

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"
)

// Qdrant is a minimal REST client. The production client is built with a
// guardedTransport (reads only, ledgered); the lab client with a peer-checked
// dialer. Every JSON body is decoded with UseNumber so numbers keep their
// original text.
type Qdrant struct {
	base string
	http *http.Client
}

// NewProdQdrant builds the read-only production client on url with the ledger.
func NewProdQdrant(url string, ledger *Ledger) *Qdrant {
	transport := &guardedTransport{inner: http.DefaultTransport, ledger: ledger, client: "qdrant", admit: QdrantRouteGuard}
	return &Qdrant{base: strings.TrimRight(url, "/"), http: &http.Client{Transport: transport, Timeout: 10 * time.Minute}}
}

// NewQdrant builds a client on url with the given transport (the lab).
func NewQdrant(url string, transport http.RoundTripper) *Qdrant {
	return &Qdrant{base: strings.TrimRight(url, "/"), http: &http.Client{Transport: transport, Timeout: 10 * time.Minute}}
}

type qdrantResponse struct {
	Status int
	Body   []byte
	Result any
}

func (q *Qdrant) do(ctx context.Context, method, path string, body any) (*qdrantResponse, error) {
	var reader io.Reader
	if body != nil {
		data, err := json.Marshal(body)
		if err != nil {
			return nil, err
		}
		reader = bytes.NewReader(data)
	}
	req, err := http.NewRequestWithContext(ctx, method, q.base+path, reader)
	if err != nil {
		return nil, err
	}
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	resp, err := q.http.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	data, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, err
	}
	out := &qdrantResponse{Status: resp.StatusCode, Body: data}
	if len(data) > 0 {
		var envelope struct {
			Result json.RawMessage `json:"result"`
		}
		if err := json.Unmarshal(data, &envelope); err == nil && len(envelope.Result) > 0 {
			out.Result, err = decodeNumbers(envelope.Result)
			if err != nil {
				return nil, err
			}
		}
	}
	return out, nil
}

func (q *Qdrant) check(resp *qdrantResponse, method, path string) error {
	if resp.Status/100 != 2 {
		return fmt.Errorf("qdrant %s %s: status %d: %.300s", method, path, resp.Status, resp.Body)
	}
	return nil
}

// CollectionInfo answers GET /collections/<c>: the decoded result and whether
// the collection exists (404 answers absent).
func (q *Qdrant) CollectionInfo(ctx context.Context, collection string) (map[string]any, bool, error) {
	path := "/collections/" + collection
	resp, err := q.do(ctx, http.MethodGet, path, nil)
	if err != nil {
		return nil, false, err
	}
	if resp.Status == http.StatusNotFound {
		return nil, false, nil
	}
	if err := q.check(resp, http.MethodGet, path); err != nil {
		return nil, false, err
	}
	info, ok := resp.Result.(map[string]any)
	if !ok {
		return nil, false, fmt.Errorf("qdrant %s: result is not an object", path)
	}
	return info, true, nil
}

// Count answers an exact count under filter (nil for the whole collection).
func (q *Qdrant) Count(ctx context.Context, collection string, filter map[string]any) (int64, error) {
	path := "/collections/" + collection + "/points/count"
	body := map[string]any{"exact": true}
	if filter != nil {
		body["filter"] = filter
	}
	resp, err := q.do(ctx, http.MethodPost, path, body)
	if err != nil {
		return 0, err
	}
	if err := q.check(resp, http.MethodPost, path); err != nil {
		return 0, err
	}
	result, _ := resp.Result.(map[string]any)
	count, ok := result["count"].(json.Number)
	if !ok {
		return 0, fmt.Errorf("qdrant %s: no count in result", path)
	}
	return count.Int64()
}

// ScrollPage is one page of points and the offset of the next page (nil at
// the end).
type ScrollPage struct {
	Points []Point
	Next   any
}

// Scroll reads one page: limit points after offset, with payload and, when
// withVector, every named vector.
func (q *Qdrant) Scroll(ctx context.Context, collection string, filter map[string]any, limit int, offset any, withVector bool) (*ScrollPage, error) {
	return q.scroll(ctx, collection, filter, limit, offset, true, withVector)
}

// ScrollFields reads one page with only the named payload fields and no
// vectors.
func (q *Qdrant) ScrollFields(ctx context.Context, collection string, filter map[string]any, limit int, offset any, fields []string) (*ScrollPage, error) {
	return q.scroll(ctx, collection, filter, limit, offset, map[string]any{"include": fields}, false)
}

func (q *Qdrant) scroll(ctx context.Context, collection string, filter map[string]any, limit int, offset any, withPayload any, withVector bool) (*ScrollPage, error) {
	path := "/collections/" + collection + "/points/scroll"
	body := map[string]any{"limit": limit, "with_payload": withPayload, "with_vector": withVector}
	if filter != nil {
		body["filter"] = filter
	}
	if offset != nil {
		body["offset"] = offset
	}
	resp, err := q.do(ctx, http.MethodPost, path, body)
	if err != nil {
		return nil, err
	}
	if err := q.check(resp, http.MethodPost, path); err != nil {
		return nil, err
	}
	result, _ := resp.Result.(map[string]any)
	rawPoints, _ := result["points"].([]any)
	page := &ScrollPage{Next: result["next_page_offset"]}
	for _, raw := range rawPoints {
		point, err := parsePoint(raw)
		if err != nil {
			return nil, fmt.Errorf("qdrant %s: %w", path, err)
		}
		page.Points = append(page.Points, point)
	}
	return page, nil
}

// CreateCollection sends PUT /collections/<c> with body (the lab).
func (q *Qdrant) CreateCollection(ctx context.Context, collection string, body map[string]any) error {
	path := "/collections/" + collection
	resp, err := q.do(ctx, http.MethodPut, path, body)
	if err != nil {
		return err
	}
	return q.check(resp, http.MethodPut, path)
}

// DeleteCollection sends DELETE /collections/<c> (the lab, rollback only).
func (q *Qdrant) DeleteCollection(ctx context.Context, collection string) error {
	path := "/collections/" + collection
	resp, err := q.do(ctx, http.MethodDelete, path, nil)
	if err != nil {
		return err
	}
	if resp.Status == http.StatusNotFound {
		return nil
	}
	return q.check(resp, http.MethodDelete, path)
}

// CreateIndex sends PUT /collections/<c>/index?wait=true (the lab).
func (q *Qdrant) CreateIndex(ctx context.Context, collection, field string, schema any) error {
	path := "/collections/" + collection + "/index?wait=true"
	resp, err := q.do(ctx, http.MethodPut, path, map[string]any{"field_name": field, "field_schema": schema})
	if err != nil {
		return err
	}
	return q.check(resp, http.MethodPut, path)
}

// Upsert sends PUT /collections/<c>/points?wait=true with the points (the lab).
func (q *Qdrant) Upsert(ctx context.Context, collection string, points []Point) error {
	path := "/collections/" + collection + "/points?wait=true"
	body := make([]json.RawMessage, len(points))
	for i := range points {
		body[i] = points[i].upsertJSON()
	}
	resp, err := q.do(ctx, http.MethodPut, path, map[string]any{"points": body})
	if err != nil {
		return err
	}
	return q.check(resp, http.MethodPut, path)
}

// decodeNumbers decodes JSON keeping numbers as json.Number.
func decodeNumbers(data []byte) (any, error) {
	d := json.NewDecoder(bytes.NewReader(data))
	d.UseNumber()
	var value any
	if err := d.Decode(&value); err != nil {
		return nil, err
	}
	if _, err := d.Token(); err != io.EOF {
		return nil, fmt.Errorf("trailing data after JSON value")
	}
	return value, nil
}

// collectionCreateBody is production's collection config as the lab's PUT
// body: vector and sparse configs, payload placement, hnsw, optimizer and WAL
// settings; a null quantization_config is omitted.
func collectionCreateBody(info map[string]any) (map[string]any, error) {
	config, _ := info["config"].(map[string]any)
	params, _ := config["params"].(map[string]any)
	if params == nil || params["vectors"] == nil {
		return nil, fmt.Errorf("collection info has no config.params.vectors")
	}
	body := map[string]any{"vectors": params["vectors"]}
	for _, key := range []string{"sparse_vectors", "on_disk_payload", "shard_number", "replication_factor", "write_consistency_factor"} {
		if value, ok := params[key]; ok && value != nil {
			body[key] = value
		}
	}
	for key, target := range map[string]string{"hnsw_config": "hnsw_config", "optimizer_config": "optimizers_config", "wal_config": "wal_config", "quantization_config": "quantization_config"} {
		if value, ok := config[key]; ok && value != nil {
			body[target] = withoutNulls(value)
		}
	}
	return body, nil
}

// withoutNulls drops null members of a config object: in a create request a
// null and an absent key both mean the server default, and an absent key is
// the form every Qdrant version accepts.
func withoutNulls(value any) any {
	m, ok := value.(map[string]any)
	if !ok {
		return value
	}
	out := make(map[string]any, len(m))
	for k, v := range m {
		if v != nil {
			out[k] = withoutNulls(v)
		}
	}
	return out
}

// payloadIndexes lists production's payload indexes as (field, schema) in
// field order, the form PUT /collections/<c>/index takes: a text index keeps
// its params, any other data type is created by name.
func payloadIndexes(info map[string]any) [][2]any {
	schema, _ := info["payload_schema"].(map[string]any)
	fields := sortedKeys(schema)
	var out [][2]any
	for _, field := range fields {
		entry, _ := schema[field].(map[string]any)
		dataType, _ := entry["data_type"].(string)
		if params, ok := entry["params"].(map[string]any); ok && params != nil {
			out = append(out, [2]any{field, params})
			continue
		}
		out = append(out, [2]any{field, dataType})
	}
	return out
}

// payloadSchemaShape strips the live points counters from a payload schema so
// production's and the lab's can be compared.
func payloadSchemaShape(info map[string]any) map[string]any {
	schema, _ := info["payload_schema"].(map[string]any)
	out := map[string]any{}
	for field, raw := range schema {
		entry, _ := raw.(map[string]any)
		shape := map[string]any{}
		for k, v := range entry {
			if k != "points" {
				shape[k] = v
			}
		}
		out[field] = shape
	}
	return out
}

// collectionParams is config.params of a collection info.
func collectionParams(info map[string]any) map[string]any {
	config, _ := info["config"].(map[string]any)
	params, _ := config["params"].(map[string]any)
	return params
}
