package qdrant

import (
	"context"
	"encoding/json"
	"fmt"
	"strings"
)

// VisionStore is the storage-facing part of the Python vision sidecar. The
// application coordinator supplies authorized scopes and generation fences.
type VisionStore interface {
	CollectionExists(context.Context, string) (bool, error)
	InspectVisionCollection(context.Context, string) (VisionSchema, bool, error)
	CreateVisionCollection(context.Context, string, VisionSchema) error
	DropVisionCollection(context.Context, string, string, int64) error
	SetVisionQuantization(context.Context, string, string) error
	UpsertPoints(context.Context, string, []Point) error
	UpsertPoint(context.Context, string, Point) error
	GetPoint(context.Context, string, string, string, any, []string) (*PointRecord, error)
	RetrieveVisionVectors(context.Context, string, []ScopedID) (map[string][][]float64, error)
	GetPointsPayloads(context.Context, []string, []ScopedID) (map[string]map[string]any, error)
	ScrollPoints(context.Context, string, Scope, ScrollOptions) (ScrollPage, error)
	DeletePoints(context.Context, string, string, string) (int, error)
	DeleteMatchingPoints(context.Context, string, Scope, map[string]any) (int, error)
	CleanupDocument(context.Context, []string, Scope) (int, error)
	DeleteSparseVectorsByDataset(context.Context, string, string) (int, error)
	UpdateNamedVectors(context.Context, string, []VectorUpdate) error
	SetPayloadFields(context.Context, string, string, string, any, map[string]any) (*PriorPayload, error)
	DeletePayloadFields(context.Context, string, string, string, any, []string) error
	EnrichPoint(context.Context, string, string, string, any, map[string]any) (*PriorPayload, error)
	QueryPoints(context.Context, string, Query) ([]Hit, error)
	QueryHybrid(context.Context, string, Query, Query) ([]Hit, error)
	QueryVisionCascade(context.Context, string, Query) ([]Hit, error)
}

var _ VisionStore = (*Client)(nil)

// ListCollections returns the name of every collection (GET /collections).
// A transport error, a non-2xx answer or an answer without the collections
// array is an error, never an empty list.
func (c *Client) ListCollections(ctx context.Context) ([]string, error) {
	var result struct {
		Collections []struct {
			Name string `json:"name"`
		} `json:"collections"`
	}
	if err := c.send(ctx, "GET", "/collections", nil, &result); err != nil {
		return nil, err
	}
	if result.Collections == nil {
		return nil, fmt.Errorf("Qdrant collection list has no collections array")
	}
	names := make([]string, len(result.Collections))
	for i, collection := range result.Collections {
		names[i] = collection.Name
	}
	return names, nil
}

func (c *Client) CollectionExists(ctx context.Context, collection string) (bool, error) {
	var result struct {
		Exists *bool `json:"exists"`
	}
	if err := c.request(ctx, "GET", collection, "/exists", nil, &result); err != nil {
		return false, err
	}
	// An answer without the flag is an error, never "absent".
	if result.Exists == nil {
		return false, fmt.Errorf("Qdrant exists answer for %s has no exists flag", collection)
	}
	return *result.Exists, nil
}

type vectorConfig struct {
	Size        int    `json:"size"`
	Distance    string `json:"distance"`
	Multivector *struct {
		Comparator string `json:"comparator"`
	} `json:"multivector_config"`
	HNSW *struct {
		M int `json:"m"`
	} `json:"hnsw_config"`
	Quantization map[string]any `json:"quantization_config"`
	OnDisk       bool           `json:"on_disk"`
}

// InspectVisionCollection validates every vector used by the Python schema.
// It refuses an ambiguous existing collection instead of claiming compatibility.
func (c *Client) InspectVisionCollection(ctx context.Context, collection string) (VisionSchema, bool, error) {
	if !IsVisionCollection(collection) {
		return VisionSchema{}, false, fmt.Errorf("not a vision collection")
	}
	exists, err := c.CollectionExists(ctx, collection)
	if err != nil || !exists {
		return VisionSchema{}, exists, err
	}
	var info struct {
		Config struct {
			Params struct {
				Vectors       map[string]vectorConfig `json:"vectors"`
				SparseVectors map[string]struct {
					Index struct {
						OnDisk bool `json:"on_disk"`
					} `json:"index"`
					Modifier string `json:"modifier"`
				} `json:"sparse_vectors"`
				OnDiskPayload bool `json:"on_disk_payload"`
			} `json:"params"`
		} `json:"config"`
	}
	if err := c.request(ctx, "GET", collection, "", nil, &info); err != nil {
		return VisionSchema{}, true, err
	}
	p := info.Config.Params
	if len(p.Vectors) < 2 || len(p.Vectors) > 3 || !p.OnDiskPayload {
		return VisionSchema{}, true, unsupported("vision collection vector/payload layout")
	}
	sparse, ok := p.SparseVectors[SparseVectorName]
	if !ok || !sparse.Index.OnDisk || !strings.EqualFold(sparse.Modifier, "idf") || len(p.SparseVectors) != 1 {
		return VisionSchema{}, true, unsupported("vision sparse schema")
	}
	var result VisionSchema
	for _, name := range []string{VisionDenseVector, VisionLateVector} {
		v, ok := p.Vectors[name]
		if !ok || v.Size <= 0 || !strings.EqualFold(v.Distance, "cosine") || v.Multivector == nil || v.Multivector.Comparator != "max_sim" || v.HNSW == nil || v.HNSW.M != 0 {
			return VisionSchema{}, true, unsupported("vision multivector schema " + name)
		}
		mode, err := quantMode(v.Quantization, v.OnDisk)
		if err != nil {
			return VisionSchema{}, true, err
		}
		if result.Quantization != "" && result.Quantization != mode {
			return VisionSchema{}, true, unsupported("mixed vision quantization")
		}
		result.Quantization = mode
		if name == VisionDenseVector {
			result.DenseSize = v.Size
		} else {
			result.LateSize = v.Size
		}
	}
	if v, ok := p.Vectors[VisionGlobalVector]; ok {
		if v.Size <= 0 || !strings.EqualFold(v.Distance, "cosine") || v.Multivector != nil || v.HNSW == nil || v.HNSW.M != 16 || len(v.Quantization) != 0 {
			return VisionSchema{}, true, unsupported("vision global vector schema")
		}
		result.GlobalSize = v.Size
	}
	return result, true, nil
}

func quantMode(q map[string]any, onDisk bool) (string, error) {
	if len(q) == 0 {
		if onDisk {
			return "", unsupported("unquantized vision vector on disk")
		}
		return "none", nil
	}
	if len(q) != 1 || !onDisk {
		return "", unsupported("vision quantization layout")
	}
	if raw, ok := q["scalar"]; ok {
		v, ok := raw.(map[string]any)
		if ok && len(v) == 2 && v["type"] == "int8" && v["always_ram"] == true {
			return "int8", nil
		}
	}
	if raw, ok := q["binary"]; ok {
		v, ok := raw.(map[string]any)
		if ok && len(v) == 1 && v["always_ram"] == true {
			return "binary", nil
		}
	}
	return "", unsupported("unknown vision quantization")
}

func quantizationConfig(mode string) (any, error) {
	switch mode {
	case "none":
		return "Disabled", nil
	case "int8":
		return map[string]any{"scalar": map[string]any{"type": "int8", "always_ram": true}}, nil
	case "binary":
		return map[string]any{"binary": map[string]any{"always_ram": true}}, nil
	default:
		return nil, fmt.Errorf("invalid quantization %q", mode)
	}
}

func (c *Client) SetVisionQuantization(ctx context.Context, collection, mode string) error {
	quant, err := quantizationConfig(mode)
	if err != nil {
		return err
	}
	schema, exists, err := c.InspectVisionCollection(ctx, collection)
	if err != nil {
		return err
	}
	if !exists {
		return ErrScope
	}
	if schema.Quantization == mode {
		return nil
	}
	diff := map[string]any{"quantization_config": quant, "on_disk": mode != "none"}
	return c.request(ctx, "PATCH", collection, "", map[string]any{"vectors": map[string]any{VisionDenseVector: diff, VisionLateVector: diff}}, nil)
}

// VisionCollectionState is the fork's strict vision_collection_state
// (qdrant_conn.py, RC-247 invariant 262): whether the vision collection
// exists, whether its schema holds the global vector, and the exact point
// count of the whole collection (every dataset's points). Every read error
// is returned, never read as absent.
func (c *Client) VisionCollectionState(ctx context.Context, collection string) (exists, hasGlobal bool, points int, err error) {
	if !IsVisionCollection(collection) {
		return false, false, 0, fmt.Errorf("%s is not a vision collection", collection)
	}
	if exists, err = c.CollectionExists(ctx, collection); err != nil || !exists {
		return false, false, 0, err
	}
	var info struct {
		Config struct {
			Params struct {
				Vectors map[string]json.RawMessage `json:"vectors"`
			} `json:"params"`
		} `json:"config"`
	}
	if err := c.request(ctx, "GET", collection, "", nil, &info); err != nil {
		return false, false, 0, err
	}
	// A schema without named vectors is an error, never "no global vector".
	if info.Config.Params.Vectors == nil {
		return false, false, 0, fmt.Errorf("Qdrant info of %s has no named vectors", collection)
	}
	_, hasGlobal = info.Config.Params.Vectors[VisionGlobalVector]
	var count struct {
		Count *int `json:"count"`
	}
	if err := c.request(ctx, "POST", collection, "/points/count", map[string]any{"exact": true}, &count); err != nil {
		return false, false, 0, err
	}
	if count.Count == nil {
		return false, false, 0, fmt.Errorf("Qdrant count of %s has no count", collection)
	}
	return true, hasGlobal, *count.Count, nil
}

// DropVisionCollection drops the dataset's vision collection at the
// generation. It can only target a per-dataset collection: it refuses the
// legacy tenant-wide name, which may hold points from multiple datasets.
func (c *Client) DropVisionCollection(ctx context.Context, tenantID, datasetID string, generation int64) error {
	if !collectionName.MatchString(tenantID) || !collectionName.MatchString(datasetID) {
		return ErrScope
	}
	collection, err := VisionName(tenantID, datasetID, generation)
	if err != nil {
		return err
	}
	exists, err := c.CollectionExists(ctx, collection)
	if err != nil {
		return err
	}
	if !exists {
		return nil
	}
	return c.request(ctx, "DELETE", collection, "", nil, nil)
}
