package labdata

import (
	"fmt"
	"sort"
	"strings"

	"ragflow/internal/engine/qdrant"
)

// Dataset is one selected production dataset: its row id, name, the parsed
// document ids (run = '3') and whether its visual graph is copied (TCM).
type Dataset struct {
	ID          string   `json:"id"`
	Name        string   `json:"name"`
	DocIDs      []string `json:"doc_ids"`
	VisualGraph bool     `json:"visual_graph"`
}

// Selection is the scope of the copy: one tenant, its datasets by name.
type Selection struct {
	TenantID string    `json:"tenant_id"`
	Datasets []Dataset `json:"datasets"`
}

// Collection names the fork uses (rag/utils/qdrant_conn.py).
func textCollection(tenantID string) string { return "ragflow_" + tenantID }
func visionCollection(tenantID, kbID string, generation int64) (string, error) {
	return qdrant.VisionName(tenantID, kbID, generation)
}
func docMetaCollection(tenantID string) string { return "ragflow_doc_meta_" + tenantID }

func matchAny(key string, values []string) map[string]any {
	items := make([]any, len(values))
	for i, v := range values {
		items[i] = v
	}
	return map[string]any{"key": key, "match": map[string]any{"any": items}}
}

func matchValue(key, value string) map[string]any {
	return map[string]any{"key": key, "match": map[string]any{"value": value}}
}

// TextFilter selects a dataset's ordinary chunks: kb_id plus doc_id among
// the parsed documents (no graph row carries doc_id).
func TextFilter(kbID string, docIDs []string) map[string]any {
	return map[string]any{"must": []any{matchValue("kb_id", kbID), matchAny("doc_id", docIDs)}}
}

// VisualGraphFilter selects a dataset's visual-graph rows (entities and
// relations alike): kb_id, a non-empty visual_graph_kwd, and source_id
// (an array) intersecting the parsed documents.
func VisualGraphFilter(kbID string, docIDs []string) map[string]any {
	return map[string]any{
		"must":     []any{matchValue("kb_id", kbID), matchAny("source_id", docIDs)},
		"must_not": []any{map[string]any{"is_empty": map[string]any{"key": "visual_graph_kwd"}}},
	}
}

// VisionFilter selects a vision collection's points of the parsed documents.
func VisionFilter(docIDs []string) map[string]any {
	return map[string]any{"must": []any{matchAny("doc_id", docIDs)}}
}

// DocMetaFilter selects the doc-meta points of the parsed documents: kb_id
// plus the payload id, which is the document id.
func DocMetaFilter(kbID string, docIDs []string) map[string]any {
	return map[string]any{"must": []any{matchValue("kb_id", kbID), matchAny("id", docIDs)}}
}

// Store names one selected Qdrant store of a dataset.
type Store struct {
	Name       string         `json:"name"`
	Collection string         `json:"collection"`
	DatasetID  string         `json:"dataset_id"`
	Filter     map[string]any `json:"filter"`
	PageSize   int            `json:"page_size"`
}

// Stores lists every selected store of the selection in export order; each
// vision store names the collection of its dataset's generation (dataset id
// -> knowledgebase.vision_generation). A dataset without a generation, or
// whose vision collection has no name (an empty id), is an error.
func (s Selection) Stores(generations map[string]int64) ([]Store, error) {
	var out []Store
	for _, d := range s.Datasets {
		generation, ok := generations[d.ID]
		if !ok {
			return nil, fmt.Errorf("dataset %q: no vision generation for dataset %s", d.Name, d.ID)
		}
		vision, err := visionCollection(s.TenantID, d.ID, generation)
		if err != nil {
			return nil, fmt.Errorf("dataset %q: %w", d.Name, err)
		}
		out = append(out, Store{Name: "text", Collection: textCollection(s.TenantID), DatasetID: d.ID, Filter: TextFilter(d.ID, d.DocIDs), PageSize: 256})
		if d.VisualGraph {
			out = append(out, Store{Name: "visual_graph", Collection: textCollection(s.TenantID), DatasetID: d.ID, Filter: VisualGraphFilter(d.ID, d.DocIDs), PageSize: 256})
		}
		out = append(out, Store{Name: "vision", Collection: vision, DatasetID: d.ID, Filter: VisionFilter(d.DocIDs), PageSize: 64})
		out = append(out, Store{Name: "doc_meta", Collection: docMetaCollection(s.TenantID), DatasetID: d.ID, Filter: DocMetaFilter(d.ID, d.DocIDs), PageSize: 256})
	}
	return out, nil
}

// AllDocIDs lists every selected document id.
func (s Selection) AllDocIDs() []string {
	var ids []string
	for _, d := range s.Datasets {
		ids = append(ids, d.DocIDs...)
	}
	sort.Strings(ids)
	return ids
}

// ObjectRef is one object in the fork's logical address space: the dataset
// bucket (kb_id) and the key inside it. Image objects are owned by the point's
// document (DocID); sources and thumbnails are not inventoried (G1) and carry
// Kind source/thumbnail.
type ObjectRef struct {
	Bucket string `json:"bucket"`
	Key    string `json:"key"`
	DocID  string `json:"doc_id,omitempty"`
	Kind   string `json:"kind"`
}

// ImageRefs reads the image objects a point names: img_id and display_img_id,
// each a composite "<bucket>-<key>" whose bucket must be the point's dataset.
// Visual-graph rows name no image.
func ImageRefs(p Point, kbID string) ([]ObjectRef, error) {
	payload, err := p.payloadMap()
	if err != nil {
		return nil, err
	}
	docID, _ := payload["doc_id"].(string)
	var refs []ObjectRef
	for _, field := range []string{"img_id", "display_img_id"} {
		raw, ok := payload[field]
		if !ok || raw == nil {
			continue
		}
		composite, ok := raw.(string)
		if !ok {
			return nil, fmt.Errorf("point %s: %s is not a string", p.ID, field)
		}
		if composite == "" {
			continue
		}
		bucket, key, found := strings.Cut(composite, "-")
		if !found || key == "" {
			return nil, fmt.Errorf("point %s: %s %q is not <bucket>-<key>", p.ID, field, composite)
		}
		if bucket != kbID {
			return nil, fmt.Errorf("point %s: %s names bucket %s, dataset is %s", p.ID, field, bucket, kbID)
		}
		if docID == "" {
			return nil, fmt.Errorf("point %s: %s set on a point without doc_id", p.ID, field)
		}
		refs = append(refs, ObjectRef{Bucket: bucket, Key: key, DocID: docID, Kind: "image"})
	}
	return refs, nil
}

// SourceRef is the fork's address of a document's source for a knowledgebase
// file: (document.kb_id, document.location), asserted equal to file.location
// by the exporter.
func SourceRef(kbID, docID, location string) ObjectRef {
	return ObjectRef{Bucket: kbID, Key: location, DocID: docID, Kind: "source"}
}

// ThumbnailRef is the thumbnail object when the column names one (not inline).
func ThumbnailRef(kbID, docID, thumbnail string) (ObjectRef, bool) {
	if thumbnail == "" || strings.HasPrefix(thumbnail, "data:") {
		return ObjectRef{}, false
	}
	return ObjectRef{Bucket: kbID, Key: thumbnail, DocID: docID, Kind: "thumbnail"}, true
}
