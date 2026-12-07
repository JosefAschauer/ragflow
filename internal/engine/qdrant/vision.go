package qdrant

import (
	"context"
	"errors"
	"fmt"
	"net/http"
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
	VisionQuantizationState(context.Context, string) (string, bool, error)
	UpsertPoints(context.Context, string, []Point) error
	UpsertPoint(context.Context, string, Point) error
	GetPoint(context.Context, string, string, string, any, []string) (*PointRecord, error)
	RetrieveVisionVectors(context.Context, string, []ScopedID) (map[string][][]float64, error)
	GetPointsPayloads(context.Context, []string, []ScopedID) (map[string]map[string]any, error)
	ScrollPoints(context.Context, string, Scope, ScrollOptions) (ScrollPage, error)
	DeletePoints(context.Context, string, string, string) (int, error)
	DeleteMatchingPoints(context.Context, string, Scope, map[string]any) (int, error)
	CleanupDocument(context.Context, []string, Scope) (int, error)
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

// SetVisionQuantization is the fork's set_vision_quantization (qdrant_conn.py,
// RC-357 S2): ONE PATCH of both multivectors, Disabled for none and on_disk
// exactly when the mode is not none. No pre-check and no retry: every error,
// a 404 included, is returned. Its caller, the settings route's converge,
// reads the collection again after every write. An invalid mode and a name
// outside the vision family are refused before any request.
func (c *Client) SetVisionQuantization(ctx context.Context, collection, mode string) error {
	quant, err := quantizationConfig(mode)
	if err != nil {
		return err
	}
	if !IsVisionCollection(collection) {
		return fmt.Errorf("%w: %s is not a vision collection", ErrVisionName, collection)
	}
	diff := map[string]any{"quantization_config": quant, "on_disk": mode != "none"}
	return c.request(ctx, "PATCH", collection, "", map[string]any{"vectors": map[string]any{VisionDenseVector: diff, VisionLateVector: diff}}, nil)
}

// The strict reader's two answers besides a mode. internal/forksettings
// exports the same literals (VisionStateMismatch,
// VisionStateUnknownCollectionLevel); an external test pins the equality.
const (
	visionStateMismatch        = "mismatch"
	visionStateCollectionLevel = "unknown-collection-level"
)

// VisionQuantizationState is the fork's vision_quantization_state
// (qdrant_conn.py, RC-357 S3): one GET of the collection; only a 404 is
// absent (exists false), every other error is returned. Per vector
// (vision_dense, then vision_late): a missing vector is "mismatch"; no own
// quantization config under a non-null collection-level one is
// "unknown-collection-level" (a per-vector write cannot change it). Then
// each vector's mode (none for no config; int8 for a scalar int8; binary for
// a binary with a null, absent or one_bit encoding; else "mismatch") must
// come with on_disk (null and absent read false) equal to mode != none, and
// both vectors must agree; anything else is "mismatch", which equals no
// dataset mode, so the converge writes. Fields this code does not set
// (always_ram, quantile) are not compared. A name outside the vision family
// is refused before any request; the id shape is not checked, as prod sends
// the GET for any name.
func (c *Client) VisionQuantizationState(ctx context.Context, collection string) (string, bool, error) {
	if !IsVisionCollection(collection) {
		return "", false, fmt.Errorf("%w: %s is not a vision collection", ErrVisionName, collection)
	}
	var info struct {
		Config struct {
			Params struct {
				Vectors any `json:"vectors"`
			} `json:"params"`
			QuantizationConfig any `json:"quantization_config"`
		} `json:"config"`
	}
	if err := c.request(ctx, "GET", collection, "", nil, &info); err != nil {
		var status *StatusError
		if errors.As(err, &status) && status.Status == http.StatusNotFound {
			return "", false, nil
		}
		return "", false, err
	}
	vectors, ok := info.Config.Params.Vectors.(map[string]any)
	if !ok {
		return visionStateMismatch, true, nil
	}
	names := []string{VisionDenseVector, VisionLateVector}
	own := map[string]map[string]any{}
	for _, name := range names {
		raw, ok := vectors[name]
		if !ok {
			return visionStateMismatch, true, nil
		}
		vector, ok := raw.(map[string]any)
		if !ok {
			return visionStateMismatch, true, nil
		}
		own[name] = vector
		if vector["quantization_config"] == nil && info.Config.QuantizationConfig != nil {
			return visionStateCollectionLevel, true, nil
		}
	}
	mode := ""
	for _, name := range names {
		m := vectorQuantizationMode(own[name]["quantization_config"])
		onDisk, _ := own[name]["on_disk"].(bool)
		if m == "" || onDisk != (m != "none") || (mode != "" && m != mode) {
			return visionStateMismatch, true, nil
		}
		mode = m
	}
	return mode, true, nil
}

// vectorQuantizationMode is the fork's _vision_quantization_mode: the mode a
// vector's own quantization config names, "" for one this code does not
// write (product, a scalar that is not int8, a multi-bit binary).
func vectorQuantizationMode(quant any) string {
	if quant == nil {
		return "none"
	}
	q, ok := quant.(map[string]any)
	if !ok {
		return ""
	}
	if scalar := q["scalar"]; scalar != nil {
		if s, ok := scalar.(map[string]any); ok && s["type"] == "int8" {
			return "int8"
		}
		return ""
	}
	if binary := q["binary"]; binary != nil {
		b, ok := binary.(map[string]any)
		if !ok {
			return ""
		}
		if encoding := b["encoding"]; encoding == nil || encoding == "one_bit" {
			return "binary"
		}
		return ""
	}
	return ""
}

// CountVisionPoints is the fork's count_points_exact (qdrant_conn.py,
// RC-267 V5/N-E): one exact count, no existence probe and no retry. A
// per-dataset collection is counted whole (datasetID ""); the legacy
// tenant-wide collection only by its kb_id payload field (datasetID set), so
// legacy points without kb_id are not counted. Only a 404 is "absent" (0);
// every other error, and an answer without a count, is returned. A name the
// codec does not parse, or a datasetID that does not fit the name's kind, is
// refused before any request.
func (c *Client) CountVisionPoints(ctx context.Context, collection, datasetID string) (int, error) {
	parts, err := ParseVisionName(collection)
	if err != nil {
		return 0, err
	}
	switch {
	case parts.Kind == VisionNameLegacy && datasetID == "":
		return 0, fmt.Errorf("%w: the legacy vision collection %s is counted by dataset", ErrScope, collection)
	case parts.Kind == VisionNamePerKB && datasetID != "":
		return 0, fmt.Errorf("%w: the per-dataset vision collection %s is counted whole", ErrScope, collection)
	}
	body := map[string]any{"exact": true}
	if datasetID != "" {
		body["filter"] = map[string]any{"must": []any{matchKey("kb_id", datasetID)}}
	}
	var result struct {
		Count *int `json:"count"`
	}
	if err := c.request(ctx, "POST", collection, "/points/count", body, &result); err != nil {
		var status *StatusError
		if errors.As(err, &status) && status.Status == http.StatusNotFound {
			return 0, nil
		}
		return 0, err
	}
	if result.Count == nil {
		return 0, fmt.Errorf("Qdrant count of %s has no count", collection)
	}
	return *result.Count, nil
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
