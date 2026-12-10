// Package qdrant is the lab Qdrant connector: scoped storage primitives for the
// vision sidecar and a bounded engine.DocEngine for fork-profile datasets.
package qdrant

import (
	"bytes"
	"context"
	"crypto/sha1"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"reflect"
	"regexp"
	"strings"
	"syscall"
	"time"

	"go.uber.org/zap"

	"ragflow/internal/common"
)

var (
	ErrUnsupported = errors.New("qdrant contract operation unsupported")
	ErrScope       = errors.New("point is missing or outside dataset/document scope")
	ErrUnsafeField = errors.New("identity or vector field cannot be mutated as payload")
	collectionName = regexp.MustCompile(`^[A-Za-z0-9_-]+$`)
	vectorField    = regexp.MustCompile(`^q_[0-9]+_vec$`)
)

const (
	DenseVector        = "dense"
	SparseVectorName   = "sparse"
	TextLexicalVector  = "text_lexical"
	VisionDenseVector  = "vision_dense"
	VisionLateVector   = "vision_late"
	VisionGlobalVector = "vision_global"
)

// StatusError is a non-2xx Qdrant answer. Path is the operation path, without
// the endpoint's base path. The client logs the reply body; the error does not
// carry it.
type StatusError struct {
	Method string
	Path   string
	Status int
}

// Error appends the standard status text of the code (not the reply's) when
// the code has one.
func (e *StatusError) Error() string {
	if text := http.StatusText(e.Status); text != "" {
		return fmt.Sprintf("qdrant %s %s: HTTP %d %s", e.Method, e.Path, e.Status, text)
	}
	return fmt.Sprintf("qdrant %s %s: HTTP %d", e.Method, e.Path, e.Status)
}

// connectionClass appends a fixed token to a transport or read class when
// the cause is a refused or reset connection, decided by errno, never by the
// cause's text.
func connectionClass(class string, cause error) string {
	switch {
	case errors.Is(cause, syscall.ECONNREFUSED):
		return class + ": connection refused"
	case errors.Is(cause, syscall.ECONNRESET):
		return class + ": connection reset"
	}
	return class
}

// RequestError is any other failure of a sent Qdrant request. Its text holds
// the fixed Class only; Err is the cause for errors.Is and errors.As, and the
// client logs its text.
type RequestError struct {
	Method string
	Path   string
	Class  string
	Err    error
}

func (e *RequestError) Error() string {
	return fmt.Sprintf("qdrant %s %s: %s", e.Method, e.Path, e.Class)
}

func (e *RequestError) Unwrap() error { return e.Err }

// logBodyBytes bounds the reply body and the cause text in one client log line.
const logBodyBytes = 4096

func logText(s string) string {
	if len(s) > logBodyBytes {
		return s[:logBodyBytes]
	}
	return s
}

// logFailure logs one failed request: Debug for a 404 or 409 answer, which
// callers handle as outcomes, Warn for every other failure.
func logFailure(method, path string, status int, class string, cause error, body []byte) {
	fields := []zap.Field{zap.String("method", method), zap.String("path", path)}
	if status != 0 {
		fields = append(fields, zap.Int("status", status))
	}
	if class != "" {
		fields = append(fields, zap.String("class", class))
	}
	if cause != nil {
		fields = append(fields, zap.String("cause", logText(cause.Error())))
	}
	if body != nil {
		fields = append(fields, zap.String("body", logText(string(body))))
	}
	if status == http.StatusNotFound || status == http.StatusConflict {
		common.Debug("qdrant request failed", fields...)
		return
	}
	common.Warn("qdrant request failed", fields...)
}

// Client only sends Qdrant HTTP requests to the caller-supplied endpoint.
type Client struct {
	base             *url.URL
	http             *http.Client
	MaxResponseBytes int64
}

const DefaultMaxResponseBytes int64 = 64 << 20

func NewClient(endpoint string, httpClient *http.Client) (*Client, error) {
	u, err := url.Parse(endpoint)
	if err != nil || (u.Scheme != "http" && u.Scheme != "https") || u.Host == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" {
		return nil, fmt.Errorf("invalid Qdrant endpoint")
	}
	if httpClient == nil {
		httpClient = http.DefaultClient
	}
	copyClient := *httpClient
	if copyClient.Timeout == 0 {
		copyClient.Timeout = 15 * time.Second
	}
	copyClient.CheckRedirect = func(_ *http.Request, _ []*http.Request) error { return errors.New("Qdrant redirect refused") }
	return &Client{base: u, http: &copyClient, MaxResponseBytes: DefaultMaxResponseBytes}, nil
}

func (c *Client) request(ctx context.Context, method, collection, suffix string, body any, out any) error {
	if !collectionName.MatchString(collection) {
		return fmt.Errorf("invalid collection name %q", collection)
	}
	return c.send(ctx, method, "/collections/"+collection+suffix, body, out)
}

// send issues one request below the endpoint and decodes Qdrant's envelope.
func (c *Client) send(ctx context.Context, method, target string, body any, out any) error {
	u := *c.base
	path, query, _ := strings.Cut(target, "?")
	u.Path = strings.TrimRight(u.Path, "/") + path
	u.RawQuery = query
	var reader io.Reader
	if body != nil {
		b, err := json.Marshal(body)
		if err != nil {
			return err
		}
		reader = bytes.NewReader(b)
	}
	req, err := http.NewRequestWithContext(ctx, method, u.String(), reader)
	if err != nil {
		return err
	}
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	// fail returns a RequestError and logs the cause and, once read, the body.
	fail := func(class string, cause error, data []byte) error {
		logFailure(method, path, 0, class, cause, data)
		return &RequestError{Method: method, Path: path, Class: class, Err: cause}
	}
	resp, err := c.http.Do(req)
	if err != nil {
		var urlErr *url.Error
		if errors.As(err, &urlErr) && urlErr.Timeout() {
			return fail("timeout", err, nil)
		}
		return fail(connectionClass("transport", err), err, nil)
	}
	defer resp.Body.Close()
	maxBytes := c.MaxResponseBytes
	if maxBytes <= 0 {
		return fmt.Errorf("invalid response byte limit")
	}
	data, err := io.ReadAll(io.LimitReader(resp.Body, maxBytes+1))
	if err != nil {
		return fail(connectionClass("response read", err), err, nil)
	}
	if int64(len(data)) > maxBytes {
		return fmt.Errorf("Qdrant response exceeds %d bytes", maxBytes)
	}
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		logFailure(method, path, resp.StatusCode, "", nil, data)
		return &StatusError{Method: method, Path: path, Status: resp.StatusCode}
	}
	var envelope struct {
		Status string          `json:"status"`
		Result json.RawMessage `json:"result"`
	}
	if err := json.Unmarshal(data, &envelope); err != nil {
		return fail("invalid response", err, data)
	}
	if envelope.Status != "ok" {
		return fail("status not ok", nil, data)
	}
	if out != nil {
		decoder := json.NewDecoder(bytes.NewReader(envelope.Result))
		decoder.UseNumber()
		if err := decoder.Decode(out); err != nil {
			return fail("invalid response", err, data)
		}
		return nil
	}
	var ok bool
	if json.Unmarshal(envelope.Result, &ok) == nil {
		if ok {
			return nil
		}
		return fail("operation not completed", nil, data)
	}
	var operation struct {
		Status string `json:"status"`
	}
	if json.Unmarshal(envelope.Result, &operation) == nil && operation.Status == "completed" {
		return nil
	}
	return fail("operation not completed", nil, data)
}

// StorageID matches QdrantConnection._to_qdrant_point_id for strings and
// nonnegative integers. Python UUID() accepts 32-hex, braces and URN forms,
// preserving their original stripped spelling rather than canonicalizing it.
func StorageID(external any) (any, error) {
	switch id := external.(type) {
	case int8:
		return StorageID(int64(id))
	case int16:
		return StorageID(int64(id))
	case int32:
		return StorageID(int64(id))
	case int:
		if id < 0 {
			return nil, fmt.Errorf("negative point ID")
		}
		return id, nil
	case int64:
		if id < 0 {
			return nil, fmt.Errorf("negative point ID")
		}
		return id, nil
	case uint8:
		return uint64(id), nil
	case uint16:
		return uint64(id), nil
	case uint32:
		return uint64(id), nil
	case uint:
		return uint64(id), nil
	case uint64:
		return id, nil
	case string:
		id = strings.TrimSpace(id)
		if pythonUUID(id) {
			return id, nil
		}
		// UUIDv5(NAMESPACE_URL, "ragflow:"+id), per Python source.
		namespace, _ := hex.DecodeString("6ba7b8119dad11d180b400c04fd430c8")
		h := sha1.New()
		h.Write(namespace)
		h.Write([]byte("ragflow:" + id))
		b := h.Sum(nil)[:16]
		b[6] = (b[6] & 0x0f) | 0x50
		b[8] = (b[8] & 0x3f) | 0x80
		x := hex.EncodeToString(b)
		return x[:8] + "-" + x[8:12] + "-" + x[12:16] + "-" + x[16:20] + "-" + x[20:], nil
	default:
		return nil, fmt.Errorf("unsupported point ID type %T", external)
	}
}

func pythonUUID(s string) bool {
	s = strings.ReplaceAll(s, "urn:", "")
	s = strings.ReplaceAll(s, "uuid:", "")
	s = strings.Trim(s, "{}")
	s = strings.ReplaceAll(s, "-", "")
	if len(s) != 32 {
		return false
	}
	_, err := hex.DecodeString(s)
	return err == nil
}

type Sparse struct {
	Indices []uint32  `json:"indices"`
	Values  []float64 `json:"values"`
}

// denseJSON keeps integral float values as JSON floating-point tokens. Qdrant
// tries a sparse variant before a multivector for two-row vector arrays.
type denseJSON []float64

func (v denseJSON) MarshalJSON() ([]byte, error) {
	result := []byte{'['}
	for i, value := range v {
		if i > 0 {
			result = append(result, ',')
		}
		number, err := json.Marshal(value)
		if err != nil {
			return nil, err
		}
		result = append(result, number...)
		if bytes.IndexAny(number, ".eE") < 0 {
			result = append(result, '.', '0')
		}
	}
	return append(result, ']'), nil
}

type multiDenseJSON [][]float64

func (v multiDenseJSON) MarshalJSON() ([]byte, error) {
	result := []byte{'['}
	for i, row := range v {
		if i > 0 {
			result = append(result, ',')
		}
		encoded, err := denseJSON(row).MarshalJSON()
		if err != nil {
			return nil, err
		}
		result = append(result, encoded...)
	}
	return append(result, ']'), nil
}

func wireVector(value any) any {
	switch v := value.(type) {
	case []float64:
		return denseJSON(v)
	case [][]float64:
		return multiDenseJSON(v)
	default:
		return value
	}
}

func wireVectors(vectors map[string]any) map[string]any {
	wire := make(map[string]any, len(vectors))
	for name, value := range vectors {
		wire[name] = wireVector(value)
	}
	return wire
}

// MarshalJSON matches Python's SparseVector serialization: empty vectors use
// empty arrays, never null, and mismatched pairs never reach an HTTP write.
func (s Sparse) MarshalJSON() ([]byte, error) {
	if len(s.Indices) != len(s.Values) {
		return nil, fmt.Errorf("sparse indices/values length mismatch")
	}
	indices := s.Indices
	values := s.Values
	if indices == nil {
		indices = []uint32{}
	}
	if values == nil {
		values = []float64{}
	}
	type wireSparse struct {
		Indices []uint32  `json:"indices"`
		Values  []float64 `json:"values"`
	}
	return json.Marshal(wireSparse{Indices: indices, Values: values})
}

// VisionSchema is the Python sidecar's named vector layout.
type VisionSchema struct {
	DenseSize, LateSize, GlobalSize int
	Quantization                    string
}

func (c *Client) CreateVisionCollection(ctx context.Context, collection string, schema VisionSchema) error {
	if !IsVisionCollection(collection) || schema.DenseSize <= 0 || schema.LateSize <= 0 || schema.GlobalSize < 0 {
		return fmt.Errorf("invalid vision schema")
	}
	if schema.Quantization != "none" && schema.Quantization != "int8" && schema.Quantization != "binary" {
		return fmt.Errorf("invalid quantization %q", schema.Quantization)
	}
	actual, exists, err := c.InspectVisionCollection(ctx, collection)
	if err != nil {
		return err
	}
	if exists {
		if actual != schema {
			return fmt.Errorf("%w: existing vision schema differs: got %+v, requested %+v", ErrUnsupported, actual, schema)
		}
		return nil
	}
	vector := func(size int, m int, multi bool) map[string]any {
		v := map[string]any{"size": size, "distance": "Cosine", "hnsw_config": map[string]any{"m": m}}
		if multi {
			v["multivector_config"] = map[string]any{"comparator": "max_sim"}
		}
		if multi && schema.Quantization != "none" {
			v["on_disk"] = true
			if schema.Quantization == "int8" {
				v["quantization_config"] = map[string]any{"scalar": map[string]any{"type": "int8", "always_ram": true}}
			} else {
				v["quantization_config"] = map[string]any{"binary": map[string]any{"always_ram": true}}
			}
		}
		return v
	}
	vectors := map[string]any{VisionDenseVector: vector(schema.DenseSize, 0, true), VisionLateVector: vector(schema.LateSize, 0, true)}
	if schema.GlobalSize > 0 {
		vectors[VisionGlobalVector] = vector(schema.GlobalSize, 16, false)
	}
	return c.request(ctx, "PUT", collection, "", map[string]any{"vectors": vectors, "sparse_vectors": map[string]any{SparseVectorName: map[string]any{"index": map[string]any{"on_disk": true}, "modifier": "idf"}}, "on_disk_payload": true}, nil)
}

type Point struct {
	ID        any
	DatasetID string
	DocID     string
	Payload   map[string]any
	Vectors   map[string]any
}

func validatePoint(collection string, p Point) error {
	if p.DatasetID == "" || p.DocID == "" {
		return ErrScope
	}
	if _, err := StorageID(p.ID); err != nil {
		return err
	}
	if value, ok := p.Payload["kb_id"]; ok {
		s, valid := value.(string)
		if !valid || s != p.DatasetID {
			return ErrScope
		}
	}
	if value, ok := p.Payload["doc_id"]; ok {
		s, valid := value.(string)
		if !valid || s != p.DocID {
			return ErrScope
		}
	}
	if value, ok := p.Payload["id"]; ok && !sameExternalIDForInput(value, p.ID) {
		return ErrScope
	}
	for key := range p.Payload {
		if key == "id" || key == "kb_id" || key == "doc_id" {
			continue
		}
		if err := checkPayloadKeys([]string{key}); err != nil {
			return err
		}
	}
	if IsVisionCollection(collection) {
		if p.Vectors[VisionDenseVector] == nil || p.Vectors[VisionLateVector] == nil || p.Vectors[SparseVectorName] == nil {
			return fmt.Errorf("%w: missing vision named vector", ErrUnsupported)
		}
		if _, ok := p.Vectors[VisionDenseVector].([][]float64); !ok {
			return unsupported("vision dense vector shape")
		}
		if _, ok := p.Vectors[VisionLateVector].([][]float64); !ok {
			return unsupported("vision late vector shape")
		}
		if v, ok := p.Vectors[VisionGlobalVector]; ok {
			if _, ok := v.([]float64); !ok {
				return unsupported("vision global vector shape")
			}
		}
	} else if p.Vectors[DenseVector] == nil || p.Vectors[SparseVectorName] == nil || p.Vectors[TextLexicalVector] == nil {
		return fmt.Errorf("%w: text lexical vector required; no automatic tokenizer", ErrUnsupported)
	} else if _, ok := p.Vectors[DenseVector].([]float64); !ok {
		return unsupported("text dense vector shape")
	}
	for name, value := range p.Vectors {
		allowed := name == DenseVector || name == SparseVectorName || name == TextLexicalVector
		if IsVisionCollection(collection) {
			allowed = name == VisionDenseVector || name == VisionLateVector || name == VisionGlobalVector || name == SparseVectorName
		}
		if !allowed {
			return unsupported("unexpected named vector " + name)
		}
		if name == SparseVectorName || name == TextLexicalVector {
			s, ok := value.(Sparse)
			if !ok || len(s.Indices) != len(s.Values) {
				return unsupported("sparse vector shape")
			}
		}
	}
	return nil
}

// UpsertPoint requires all named vectors, including the caller-built text lexical
// vector. This prevents a successful write that silently omits the migration gate.
func (c *Client) UpsertPoint(ctx context.Context, collection string, p Point) error {
	return c.UpsertPoints(ctx, collection, []Point{p})
}

// UpsertPoints validates the complete batch before sending any point.
func (c *Client) UpsertPoints(ctx context.Context, collection string, points []Point) error {
	if len(points) == 0 {
		return fmt.Errorf("empty upsert batch")
	}
	built := make([]any, 0, len(points))
	seen := make(map[string]bool, len(points))
	for _, p := range points {
		if err := validatePoint(collection, p); err != nil {
			return err
		}
		id, _ := StorageID(p.ID)
		key := fmt.Sprint(id)
		if seen[key] {
			return fmt.Errorf("duplicate storage point ID %s", key)
		}
		seen[key] = true
		built = append(built, buildPoint(collection, p, id))
	}
	return c.request(ctx, "PUT", collection, "/points?wait=true", map[string]any{"points": built}, nil)
}

func buildPoint(collection string, p Point, id any) map[string]any {
	payload := make(map[string]any, len(p.Payload)+4)
	for k, v := range p.Payload {
		payload[k] = v
	}
	vectors := make(map[string]any, len(p.Vectors))
	for name, value := range p.Vectors {
		if sparse, ok := value.(Sparse); ok {
			if sparse.Indices == nil {
				sparse.Indices = []uint32{}
			}
			if sparse.Values == nil {
				sparse.Values = []float64{}
			}
			value = sparse
		}
		vectors[name] = wireVector(value)
	}
	payload["id"] = p.ID
	payload["kb_id"] = p.DatasetID
	payload["doc_id"] = p.DocID
	if !IsVisionCollection(collection) {
		if payload["available_int"] == nil {
			payload["available_int"] = 1
		}
	}
	return map[string]any{"id": id, "vector": vectors, "payload": payload}
}

type PointRecord struct {
	ID      any            `json:"id"`
	Payload map[string]any `json:"payload"`
	Vector  map[string]any `json:"vector"`
}

// GetPoint requires the payload to prove both the dataset and document owner.
func (c *Client) GetPoint(ctx context.Context, collection, datasetID, docID string, externalID any, vectors []string) (*PointRecord, error) {
	if datasetID == "" || docID == "" {
		return nil, ErrScope
	}
	id, err := StorageID(externalID)
	if err != nil {
		return nil, err
	}
	var records []PointRecord
	if err := c.request(ctx, "POST", collection, "/points", map[string]any{"ids": []any{id}, "with_payload": true, "with_vector": vectorSelector(vectors)}, &records); err != nil {
		return nil, err
	}
	if len(records) != 1 || !sameStorageID(records[0].ID, id) || records[0].Payload["kb_id"] != datasetID || records[0].Payload["doc_id"] != docID || !sameExternalID(records[0].Payload["id"], externalID) {
		return nil, ErrScope
	}
	return &records[0], nil
}

func sameExternalID(payloadID, externalID any) bool {
	switch id := externalID.(type) {
	case string:
		value, ok := payloadID.(string)
		return ok && value == id
	case int, int8, int16, int32, int64, uint, uint8, uint16, uint32, uint64:
		value, ok := payloadID.(json.Number)
		return ok && value.String() == fmt.Sprint(id)
	default:
		return false
	}
}

func sameExternalIDForInput(payloadID, externalID any) bool {
	return reflect.DeepEqual(payloadID, externalID)
}

func vectorSelector(names []string) any {
	if len(names) == 0 {
		return false
	}
	return names
}

type PriorPayload struct {
	Present map[string]any
	Missing []string
}

func checkPayloadKeys(keys []string) error {
	unsafe := map[string]bool{"id": true, "kb_id": true, "doc_id": true, "dense": true, "sparse": true, "text_lexical": true, "vision_dense": true, "vision_late": true, "vision_global": true, "q_sparse_vec": true, "vision_dense_vec": true, "vision_late_vec": true, "vision_global_vec": true}
	for _, key := range keys {
		if key == "" || unsafe[key] || vectorField.MatchString(key) || strings.HasSuffix(key, "_vec") {
			return fmt.Errorf("%w: %s", ErrUnsafeField, key)
		}
	}
	return nil
}

func scopedPointFilter(id any, datasetID, docID string) map[string]any {
	return map[string]any{"must": []any{
		map[string]any{"has_id": []any{id}},
		map[string]any{"key": "kb_id", "match": map[string]any{"value": datasetID}},
		map[string]any{"key": "doc_id", "match": map[string]any{"value": docID}},
	}}
}

// SetPayloadFields merges only selected keys and returns an exact rollback image.
func (c *Client) SetPayloadFields(ctx context.Context, collection, datasetID, docID string, externalID any, fields map[string]any) (*PriorPayload, error) {
	if len(fields) == 0 {
		return nil, fmt.Errorf("empty payload patch")
	}
	keys := make([]string, 0, len(fields))
	for k := range fields {
		keys = append(keys, k)
	}
	if err := checkPayloadKeys(keys); err != nil {
		return nil, err
	}
	p, err := c.GetPoint(ctx, collection, datasetID, docID, externalID, nil)
	if err != nil {
		return nil, err
	}
	prior := &PriorPayload{Present: map[string]any{}}
	for _, k := range keys {
		if v, ok := p.Payload[k]; ok {
			prior.Present[k] = v
		} else {
			prior.Missing = append(prior.Missing, k)
		}
	}
	id, _ := StorageID(externalID)
	if err := c.request(ctx, "POST", collection, "/points/payload?wait=true", map[string]any{"filter": scopedPointFilter(id, datasetID, docID), "payload": fields}, nil); err != nil {
		return nil, err
	}
	return prior, nil
}

func (c *Client) DeletePayloadFields(ctx context.Context, collection, datasetID, docID string, externalID any, keys []string) error {
	if len(keys) == 0 {
		return fmt.Errorf("empty payload keys")
	}
	if err := checkPayloadKeys(keys); err != nil {
		return err
	}
	if _, err := c.GetPoint(ctx, collection, datasetID, docID, externalID, nil); err != nil {
		return err
	}
	id, _ := StorageID(externalID)
	return c.request(ctx, "POST", collection, "/points/payload/delete?wait=true", map[string]any{"filter": scopedPointFilter(id, datasetID, docID), "keys": keys}, nil)
}

// QueryPoints supports one named vector at a time. Hybrid fusion and vision's
// multistage candidate cascade have separate fail-closed entry points below.
type Query struct {
	Using                  string
	Dense                  []float64
	Sparse                 *Sparse
	Multi                  [][]float64
	DatasetIDs             []string
	DocID                  string
	Limit                  int
	TopN                   int
	Offset                 int
	ScoreThreshold         *float64
	WithVectors            bool
	AdditionalFilter       map[string]any
	Rescore                bool
	Oversampling           float64
	PrefetchUsing          string
	PrefetchMulti          [][]float64
	PrefetchDense          []float64
	PrefetchTopN           int
	PrefetchScoreThreshold *float64
	GlobalVector           []float64
	GlobalPrefetchK        int
	SparsePrefetch         *Sparse
	SparsePrefetchTopN     int
	SparseUsing            string
}
type Hit struct {
	ID      any            `json:"id"`
	Score   float64        `json:"score"`
	Payload map[string]any `json:"payload"`
	Vector  map[string]any `json:"vector"`
}

func (c *Client) QueryPoints(ctx context.Context, collection string, q Query) ([]Hit, error) {
	if !validDatasetIDs(q.DatasetIDs) || q.Limit <= 0 {
		return nil, ErrScope
	}
	vision := IsVisionCollection(collection)
	if (vision && (q.Using == DenseVector || q.Using == TextLexicalVector)) || (!vision && (q.Using == VisionDenseVector || q.Using == VisionLateVector || q.Using == VisionGlobalVector)) {
		return nil, ErrUnsupported
	}
	var vector any
	switch q.Using {
	case DenseVector, VisionGlobalVector:
		if len(q.Dense) == 0 || q.Sparse != nil || len(q.Multi) > 0 {
			return nil, ErrUnsupported
		}
		vector = wireVector(q.Dense)
	case SparseVectorName, TextLexicalVector:
		if q.Sparse == nil || len(q.Dense) > 0 || len(q.Multi) > 0 || len(q.Sparse.Indices) != len(q.Sparse.Values) {
			return nil, ErrUnsupported
		}
		vector = q.Sparse
	case VisionDenseVector, VisionLateVector:
		if len(q.Multi) == 0 || len(q.Dense) > 0 || q.Sparse != nil {
			return nil, ErrUnsupported
		}
		vector = wireVector(q.Multi)
	default:
		return nil, ErrUnsupported
	}
	filter := queryFilter(collection, q)
	body := map[string]any{"query": vector, "using": q.Using, "filter": filter, "limit": q.Limit, "with_payload": true, "with_vector": vectorSelectorIf(q.WithVectors, q.Using)}
	if q.Offset > 0 {
		body["offset"] = q.Offset
	}
	if q.ScoreThreshold != nil {
		body["score_threshold"] = *q.ScoreThreshold
	}
	if q.Rescore {
		oversampling := q.Oversampling
		if oversampling <= 0 {
			oversampling = 2
		}
		body["params"] = map[string]any{"quantization": map[string]any{"rescore": true, "oversampling": oversampling}}
	}
	return c.runQuery(ctx, collection, q, body)
}

func queryFilter(collection string, q Query) map[string]any {
	must := []any{map[string]any{"key": "kb_id", "match": map[string]any{"any": q.DatasetIDs}}}
	if q.DocID != "" {
		must = append(must, map[string]any{"key": "doc_id", "match": map[string]any{"value": q.DocID}})
	}
	if q.AdditionalFilter != nil {
		must = append(must, q.AdditionalFilter)
	}
	filter := map[string]any{"must": must}
	if IsVisionCollection(collection) {
		filter["must_not"] = []any{map[string]any{"key": "vision_context_only_b", "match": map[string]any{"value": true}}}
	}
	return filter
}

func (c *Client) runQuery(ctx context.Context, collection string, q Query, body map[string]any) ([]Hit, error) {
	if !validDatasetIDs(q.DatasetIDs) || q.Limit <= 0 || q.Offset < 0 {
		return nil, ErrScope
	}
	var result struct {
		Points []Hit `json:"points"`
	}
	if err := c.request(ctx, "POST", collection, "/points/query", body, &result); err != nil {
		return nil, err
	}
	for i := range result.Points {
		if !contains(q.DatasetIDs, result.Points[i].Payload["kb_id"]) || (q.DocID != "" && result.Points[i].Payload["doc_id"] != q.DocID) {
			return nil, ErrScope
		}
		if id, ok := result.Points[i].Payload["id"]; ok {
			result.Points[i].ID = id
		}
	}
	return result.Points, nil
}
func validDatasetIDs(ids []string) bool {
	if len(ids) == 0 {
		return false
	}
	for _, id := range ids {
		if strings.TrimSpace(id) == "" {
			return false
		}
	}
	return true
}
func vectorSelectorIf(with bool, name string) any {
	if with {
		return []string{name}
	}
	return false
}
func contains(xs []string, x any) bool {
	s, ok := x.(string)
	if !ok {
		return false
	}
	for _, v := range xs {
		if v == s {
			return true
		}
	}
	return false
}

// Required but not yet implemented: the error is part of the contract.
func (c *Client) CreateTextCollection(context.Context, string, string, int) error {
	return unsupported("CreateTextCollection")
}
func unsupported(name string) error { return fmt.Errorf("%w: %s", ErrUnsupported, name) }
