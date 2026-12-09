package qdrant

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"regexp"
	"strconv"
	"strings"

	"ragflow/internal/common"
)

// ChunkStore is the chunk half of engine.DocEngine for datasets whose chunks
// the Go stack writes (upstream datasets), on a layout of one collection per
// dataset, named chunks_<baseName>_<datasetID>:
//   - one named dense vector q_<dim>_vec (cosine), the name the chunk maps use;
//   - the sparse vector "lexical" (modifier idf) and the payload keyword array
//     lex_terms (chunkstore_lexical.go);
//   - payload = the chunk map without its vector, kb_id stamped, available_int
//     defaulted to 1; point id = StorageID(chunk id), the chunk id in payload.id;
//   - payload indexes doc_id and lex_terms (keyword), available_int (integer).
//
// Fork datasets live in ragflow_<tenant> and are never reached from here: the
// chunks_ prefix keeps these collections out of every ragflow_ predicate.
type ChunkStore struct {
	client *Client
	// AdmitCreate, when set, runs before any request that creates a
	// collection (CreateChunkStore, an InsertChunks into a missing collection,
	// a recreate at another size). An error refuses the call. The router sets
	// it to require the dataset's knowledgebase row.
	AdmitCreate func(ctx context.Context, baseName, datasetID string) error
}

func NewChunkStore(client *Client) *ChunkStore { return &ChunkStore{client: client} }

const (
	datasetCollectionPrefix = "chunks_"
	insertBatchPoints       = 256
	insertBatchBytes        = 8 << 20
)

var (
	// ErrStoreMissing refuses a vectorless first write: the dense size of the
	// collection is unknown, and a collection without the dense vector would
	// need a named vector added later.
	ErrStoreMissing = errors.New("the dataset's store does not exist yet; create it with the embedding size first")
	// ErrStoreSize refuses a write at another dense size into a collection
	// that holds points.
	ErrStoreSize   = errors.New("dataset collection holds vectors of another size")
	denseVectorKey = regexp.MustCompile(`^q_([0-9]+)_vec$`)
)

// DatasetCollection names the collection of one dataset. baseName must be the
// tenant's ragflow_<tenant> name: memory, skill, metadata and vision names and
// an empty dataset id are refused by name.
func DatasetCollection(baseName, datasetID string) (string, error) {
	if !TextCollection(baseName) || !collectionName.MatchString(baseName) {
		return "", unsupported("dataset chunk store for index " + baseName)
	}
	if strings.TrimSpace(datasetID) == "" || !collectionName.MatchString(datasetID) {
		return "", fmt.Errorf("%w: dataset id %q", ErrScope, datasetID)
	}
	return datasetCollectionPrefix + baseName + "_" + datasetID, nil
}

// storeInfo is the existing collection's dense vector, if any.
type storeInfo struct {
	exists    bool
	denseName string
	denseSize int
	indexed   map[string]string // payload_schema: field -> data type
}

func (s *ChunkStore) inspect(ctx context.Context, name string) (storeInfo, error) {
	var result struct {
		PayloadSchema map[string]struct {
			DataType string `json:"data_type"`
		} `json:"payload_schema"`
		Config struct {
			Params struct {
				Vectors map[string]struct {
					Size int `json:"size"`
				} `json:"vectors"`
			} `json:"params"`
		} `json:"config"`
	}
	if err := s.client.request(ctx, "GET", name, "", nil, &result); err != nil {
		var status *StatusError
		if errors.As(err, &status) && status.Status == http.StatusNotFound {
			return storeInfo{}, nil
		}
		return storeInfo{}, err
	}
	info := storeInfo{exists: true, indexed: map[string]string{}}
	for field, schema := range result.PayloadSchema {
		info.indexed[field] = schema.DataType
	}
	for vname, v := range result.Config.Params.Vectors {
		if denseVectorKey.MatchString(vname) {
			if info.denseName != "" {
				return info, unsupported("dataset collection " + name + " with several dense vectors")
			}
			info.denseName, info.denseSize = vname, v.Size
		}
	}
	if info.denseName == "" {
		return info, unsupported("dataset collection " + name + " without a dense vector")
	}
	return info, nil
}

func (s *ChunkStore) count(ctx context.Context, name string, filter map[string]any) (int64, error) {
	var result struct {
		Count int64 `json:"count"`
	}
	body := map[string]any{"exact": true}
	if filter != nil {
		body["filter"] = filter
	}
	if err := s.client.request(ctx, "POST", name, "/points/count", body, &result); err != nil {
		return 0, err
	}
	return result.Count, nil
}

// ensureStore makes the collection exist at size: created when missing,
// recreated when empty at another size, refused when it holds points at
// another size. A missing payload index is created on every path, so a
// failure after the create is repaired by the next call.
func (s *ChunkStore) ensureStore(ctx context.Context, baseName, datasetID, name string, size int) error {
	info, err := s.inspect(ctx, name)
	if err != nil {
		return err
	}
	if info.exists && info.denseSize != size {
		n, err := s.count(ctx, name, nil)
		if err != nil {
			return err
		}
		if n > 0 {
			return fmt.Errorf("%w: %s has %s, requested q_%d_vec", ErrStoreSize, name, info.denseName, size)
		}
		if err := s.admit(ctx, baseName, datasetID); err != nil {
			return err
		}
		if err := s.client.request(ctx, "DELETE", name, "", nil, nil); err != nil {
			return err
		}
		info = storeInfo{}
	}
	if !info.exists {
		if err := s.admit(ctx, baseName, datasetID); err != nil {
			return err
		}
		body := map[string]any{
			"vectors":         map[string]any{common.VectorColumnName(size): map[string]any{"size": size, "distance": "Cosine"}},
			"sparse_vectors":  map[string]any{lexicalVector: map[string]any{"modifier": "idf"}},
			"on_disk_payload": true,
		}
		if err := s.client.request(ctx, "PUT", name, "", body, nil); err != nil {
			var status *StatusError
			if !errors.As(err, &status) || status.Status != http.StatusConflict {
				return err
			}
			// A concurrent create won: accept it only at the same size.
			again, ierr := s.inspect(ctx, name)
			if ierr != nil {
				return ierr
			}
			if !again.exists || again.denseSize != size {
				return fmt.Errorf("%w: %s has %s, requested q_%d_vec", ErrStoreSize, name, again.denseName, size)
			}
		}
	}
	for _, index := range []struct{ field, schema string }{{"doc_id", "keyword"}, {lexTermsField, "keyword"}, {"available_int", "integer"}} {
		if info.indexed[index.field] == index.schema {
			continue
		}
		if err := s.client.request(ctx, "PUT", name, "/index?wait=true", map[string]any{"field_name": index.field, "field_schema": index.schema}, nil); err != nil {
			return err
		}
	}
	return nil
}

func (s *ChunkStore) admit(ctx context.Context, baseName, datasetID string) error {
	if s.AdmitCreate == nil {
		return nil
	}
	return s.AdmitCreate(ctx, baseName, datasetID)
}

// CreateChunkStore creates the dataset's collection with the vector size;
// idempotent at the same size. parserID and language are not needed: no
// analyzer runs in the engine.
func (s *ChunkStore) CreateChunkStore(ctx context.Context, baseName, datasetID string, vectorSize int, _, _ string) error {
	name, err := DatasetCollection(baseName, datasetID)
	if err != nil {
		return err
	}
	if vectorSize <= 0 {
		return fmt.Errorf("%w: vector size %d", ErrUnsupported, vectorSize)
	}
	return s.ensureStore(ctx, baseName, datasetID, name, vectorSize)
}

func (s *ChunkStore) ChunkStoreExists(ctx context.Context, baseName, datasetID string) (bool, error) {
	name, err := DatasetCollection(baseName, datasetID)
	if err != nil {
		return false, err
	}
	return s.client.CollectionExists(ctx, name)
}

// DropChunkStore drops the dataset's collection; a missing one is success.
func (s *ChunkStore) DropChunkStore(ctx context.Context, baseName, datasetID string) error {
	name, err := DatasetCollection(baseName, datasetID)
	if err != nil {
		return err
	}
	exists, err := s.client.CollectionExists(ctx, name)
	if err != nil || !exists {
		return err
	}
	if err := s.client.request(ctx, "DELETE", name, "", nil, nil); err != nil {
		var status *StatusError
		if errors.As(err, &status) && status.Status == http.StatusNotFound {
			return nil
		}
		return err
	}
	return nil
}

// denseVectorOf reads one chunk's dense vector key, if any: (name, values).
func denseVectorOf(chunk map[string]any) (string, []float64, error) {
	var name string
	var vec []float64
	for key, value := range chunk {
		m := denseVectorKey.FindStringSubmatch(key)
		if m == nil {
			continue
		}
		if name != "" {
			return "", nil, unsupported("chunk with several dense vectors")
		}
		dim, _ := strconv.Atoi(m[1])
		values, err := floatList(value)
		if err != nil {
			return "", nil, fmt.Errorf("%w: %s: %v", ErrUnsupported, key, err)
		}
		if len(values) != dim || dim == 0 {
			return "", nil, fmt.Errorf("%w: %s holds %d values", ErrUnsupported, key, len(values))
		}
		name, vec = key, values
	}
	return name, vec, nil
}

func floatList(value any) ([]float64, error) {
	switch v := value.(type) {
	case []float64:
		return append([]float64(nil), v...), nil
	case []float32:
		out := make([]float64, len(v))
		for i, f := range v {
			out[i] = float64(f)
		}
		return out, nil
	case []any:
		out := make([]float64, len(v))
		for i, item := range v {
			switch f := item.(type) {
			case float64:
				out[i] = f
			case float32:
				out[i] = float64(f)
			case int:
				out[i] = float64(f)
			case json.Number:
				x, err := f.Float64()
				if err != nil {
					return nil, err
				}
				out[i] = x
			default:
				return nil, fmt.Errorf("element %T", item)
			}
		}
		return out, nil
	}
	return nil, fmt.Errorf("value %T", value)
}

// datasetPoint builds the stored point of one chunk: payload without the
// vector, kb_id stamped, available_int defaulted, lexical recomputed.
func datasetPoint(chunk map[string]any, datasetID, chunkID string) (map[string]any, string, []float64, error) {
	vname, vec, err := denseVectorOf(chunk)
	if err != nil {
		return nil, "", nil, err
	}
	payload := make(map[string]any, len(chunk)+3)
	for k, v := range chunk {
		if k != vname {
			payload[k] = v
		}
	}
	payload["kb_id"] = datasetID
	if payload["available_int"] == nil {
		payload["available_int"] = 1
	}
	terms, sparse, err := lexicalOf(payload)
	if err != nil {
		return nil, "", nil, err
	}
	payload[lexTermsField] = terms
	payload[lexSpecField] = lexicalSpecVersion
	id, err := StorageID(chunkID)
	if err != nil {
		return nil, "", nil, err
	}
	vectors := map[string]any{lexicalVector: sparse}
	if vname != "" {
		vectors[vname] = denseJSON(vec)
	}
	return map[string]any{"id": id, "vector": vectors, "payload": payload}, vname, vec, nil
}

// InsertChunks upserts chunks (wait=true) and returns an empty id list.
// Chunks without id or doc_id are skipped with a warning, as in
// Elasticsearch. The whole batch is validated before the first request. The
// collection is created on the first write that carries a vector, at that
// vector's size; a batch without any vector into a missing collection is
// refused (ErrStoreMissing). A chunk without a vector is stored without one.
func (s *ChunkStore) InsertChunks(ctx context.Context, chunks []map[string]interface{}, baseName string, datasetID string, _ string) ([]string, error) {
	name, err := DatasetCollection(baseName, datasetID)
	if err != nil {
		return nil, err
	}
	if len(chunks) == 0 {
		return []string{}, nil
	}
	var points []map[string]any
	position := map[string]int{} // a repeated chunk id keeps its last value, as a bulk index does
	size := 0
	for _, chunk := range chunks {
		docID, _ := chunk["doc_id"].(string)
		chunkID, _ := chunk["id"].(string)
		if docID == "" || chunkID == "" {
			common.Warn("qdrant chunk store: skipping chunk without doc_id or id in " + name)
			continue
		}
		point, vname, vec, err := datasetPoint(chunk, datasetID, chunkID)
		if err != nil {
			return nil, err
		}
		if vname != "" {
			if size != 0 && size != len(vec) {
				return nil, fmt.Errorf("%w: batch mixes q_%d_vec and %s", ErrUnsupported, size, vname)
			}
			size = len(vec)
		}
		if i, ok := position[chunkID]; ok {
			points[i] = point
			continue
		}
		position[chunkID] = len(points)
		points = append(points, point)
	}
	if len(points) == 0 {
		return []string{}, nil
	}
	if size == 0 {
		info, err := s.inspect(ctx, name)
		if err != nil {
			return nil, err
		}
		if !info.exists {
			return nil, fmt.Errorf("%w (%s)", ErrStoreMissing, name)
		}
	} else if err := s.ensureStore(ctx, baseName, datasetID, name, size); err != nil {
		return nil, err
	}
	var batch []any
	bytes := 0
	flush := func() error {
		if len(batch) == 0 {
			return nil
		}
		err := s.client.request(ctx, "PUT", name, "/points?wait=true", map[string]any{"points": batch}, nil)
		batch, bytes = nil, 0
		return err
	}
	for _, p := range points {
		encoded, err := json.Marshal(p)
		if err != nil {
			return nil, fmt.Errorf("encode chunk %v: %w", p["payload"].(map[string]any)["id"], err)
		}
		if len(batch) > 0 && (len(batch) >= insertBatchPoints || bytes+len(encoded) > insertBatchBytes) {
			if err := flush(); err != nil {
				return nil, err
			}
		}
		batch = append(batch, json.RawMessage(encoded))
		bytes += len(encoded)
	}
	if err := flush(); err != nil {
		return nil, err
	}
	return []string{}, nil
}

// chunkRow is a stored payload as a chunk map: numbers as float64 (exact
// int64 beyond 2^53), the spec's internal keys removed.
func chunkRow(payload map[string]any) map[string]any {
	row := normalizeNumbers(payload).(map[string]any)
	delete(row, lexTermsField)
	delete(row, lexSpecField)
	return row
}

// GetChunk reads the chunk from the collections of the given datasets, in
// order. A dataset without a collection, or a point of another chunk id,
// reads as absent; another dataset's chunk is never looked up.
func (s *ChunkStore) GetChunk(ctx context.Context, baseName, chunkID string, datasetIDs []string) (interface{}, error) {
	if strings.TrimSpace(chunkID) == "" || !validDatasetIDs(datasetIDs) {
		return nil, ErrScope
	}
	id, err := StorageID(chunkID)
	if err != nil {
		return nil, err
	}
	for _, datasetID := range datasetIDs {
		name, err := DatasetCollection(baseName, datasetID)
		if err != nil {
			return nil, err
		}
		var records []PointRecord
		if err := s.client.request(ctx, "POST", name, "/points", map[string]any{"ids": []any{id}, "with_payload": true, "with_vector": true}, &records); err != nil {
			var status *StatusError
			if errors.As(err, &status) && status.Status == http.StatusNotFound {
				continue
			}
			return nil, err
		}
		if len(records) == 0 {
			continue
		}
		p := records[0]
		if len(records) != 1 || !sameStorageID(p.ID, id) || p.Payload["id"] != chunkID || p.Payload["kb_id"] != datasetID {
			return nil, ErrScope
		}
		chunk := chunkRow(p.Payload)
		for vname, value := range p.Vector {
			if denseVectorKey.MatchString(vname) {
				chunk[vname] = normalizeNumbers(value)
			}
		}
		chunk["id"] = chunkID
		return chunk, nil
	}
	return nil, nil
}
