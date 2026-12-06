package qdrant

import (
	"context"
	"fmt"
)

// VisionCollectionNames returns the per-dataset vision collection and the
// legacy tenant-wide one (vision_rag.vision_index_name).
func VisionCollectionNames(tenantID, datasetID string) (perDataset, legacy string, err error) {
	if !collectionName.MatchString(tenantID) || !collectionName.MatchString(datasetID) {
		return "", "", ErrScope
	}
	if perDataset, err = VisionName(tenantID, datasetID, 0); err != nil {
		return "", "", err
	}
	return perDataset, LegacyVisionName(tenantID), nil
}

func legacyCollectionName(tenantID string) (string, error) {
	if !collectionName.MatchString(tenantID) {
		return "", ErrScope
	}
	return LegacyVisionName(tenantID), nil
}

func matchKey(key, value string) map[string]any {
	return map[string]any{"key": key, "match": map[string]any{"value": value}}
}

// scrollMatching reads every point of the collection that matches all of
// must. It exists for the legacy tenant-wide vision collection, whose points
// may lack kb_id and so cannot satisfy Scope.
func (c *Client) scrollMatching(ctx context.Context, collection string, must []any, fields []string) ([]PointRecord, error) {
	var out []PointRecord
	var offset any
	for {
		payload := any(false)
		if fields != nil {
			payload = fields
		}
		body := map[string]any{"filter": map[string]any{"must": must}, "limit": 256, "with_payload": payload, "with_vector": false}
		if offset != nil {
			body["offset"] = offset
		}
		var page struct {
			Points     []PointRecord `json:"points"`
			NextOffset any           `json:"next_page_offset"`
		}
		if err := c.request(ctx, "POST", collection, "/points/scroll", body, &page); err != nil {
			return nil, err
		}
		out = append(out, page.Points...)
		if page.NextOffset == nil {
			return out, nil
		}
		if len(page.Points) == 0 || fmt.Sprint(page.NextOffset) == fmt.Sprint(offset) {
			return nil, fmt.Errorf("nonadvancing Qdrant scroll cursor")
		}
		offset = page.NextOffset
	}
}

// deleteMatching deletes what scrollMatching finds in 256-id slices with
// wait=true, then reads back: any survivor is an error (the fork's verified
// delete, qdrant_conn.py delete, inv #90).
func (c *Client) deleteMatching(ctx context.Context, collection string, must []any) (int, error) {
	points, err := c.scrollMatching(ctx, collection, must, nil)
	if err != nil {
		return 0, err
	}
	ids := make([]any, len(points))
	for i, p := range points {
		ids[i] = p.ID
	}
	for start := 0; start < len(ids); start += 256 {
		end := min(start+256, len(ids))
		filter := map[string]any{"must": append(append([]any{}, must...), map[string]any{"has_id": ids[start:end]})}
		if err := c.request(ctx, "POST", collection, "/points/delete?wait=true", map[string]any{"filter": filter}, nil); err != nil {
			return start, err
		}
	}
	left, err := c.scrollMatching(ctx, collection, must, nil)
	if err != nil {
		return len(ids), err
	}
	if len(left) > 0 {
		return len(ids), fmt.Errorf("%d points remain in %s after delete", len(left), collection)
	}
	return len(ids), nil
}

// DeleteLegacyDocumentPoints deletes a document's points from the legacy
// tenant-wide vision collection by doc_id alone: points written before kb_id
// was stored cannot match a dataset-scoped delete (the fork's kb-less retry,
// document_service.py:107-109). A missing collection deletes nothing.
func (c *Client) DeleteLegacyDocumentPoints(ctx context.Context, tenantID, docID string) (int, error) {
	collection, err := legacyCollectionName(tenantID)
	if err != nil || docID == "" {
		return 0, ErrScope
	}
	exists, err := c.CollectionExists(ctx, collection)
	if err != nil || !exists {
		return 0, err
	}
	return c.deleteMatching(ctx, collection, []any{matchKey("doc_id", docID)})
}

// DeleteLegacyDatasetPoints deletes a dataset's points from the legacy
// tenant-wide vision collection (dataset_api_service.py:459-466); the
// collection itself is shared and is never dropped.
func (c *Client) DeleteLegacyDatasetPoints(ctx context.Context, tenantID, datasetID string) (int, error) {
	collection, err := legacyCollectionName(tenantID)
	if err != nil || datasetID == "" {
		return 0, ErrScope
	}
	exists, err := c.CollectionExists(ctx, collection)
	if err != nil || !exists {
		return 0, err
	}
	return c.deleteMatching(ctx, collection, []any{matchKey("kb_id", datasetID)})
}

// DeleteVisionDocumentPoints removes a document's points from the per-dataset
// vision collection (verified) and from the legacy one. Absent collections
// are skipped.
func (c *Client) DeleteVisionDocumentPoints(ctx context.Context, tenantID, datasetID, docID string) (int, error) {
	perDataset, _, err := VisionCollectionNames(tenantID, datasetID)
	if err != nil || docID == "" {
		return 0, ErrScope
	}
	total := 0
	exists, err := c.CollectionExists(ctx, perDataset)
	if err != nil {
		return 0, err
	}
	if exists {
		n, err := c.CleanupDocument(ctx, []string{perDataset}, Scope{DatasetID: datasetID, DocID: docID})
		total += n
		if err != nil {
			return total, err
		}
		left, err := c.scrollMatching(ctx, perDataset, []any{matchKey("kb_id", datasetID), matchKey("doc_id", docID)}, nil)
		if err != nil {
			return total, err
		}
		if len(left) > 0 {
			return total, fmt.Errorf("%d points remain in %s after delete", len(left), perDataset)
		}
	}
	n, err := c.DeleteLegacyDocumentPoints(ctx, tenantID, docID)
	return total + n, err
}

// VisionDocumentImageIDs returns the img_id and display_img_id values of the
// document's points in both vision collections (delete_chunk_images,
// document_service.py:792-811). Call it before the points are deleted.
func (c *Client) VisionDocumentImageIDs(ctx context.Context, tenantID, datasetID, docID string) ([]string, error) {
	perDataset, legacy, err := VisionCollectionNames(tenantID, datasetID)
	if err != nil || docID == "" {
		return nil, ErrScope
	}
	var ids []string
	seen := map[string]bool{}
	for _, target := range []struct {
		collection string
		must       []any
	}{
		{perDataset, []any{matchKey("kb_id", datasetID), matchKey("doc_id", docID)}},
		{legacy, []any{matchKey("doc_id", docID)}},
	} {
		exists, err := c.CollectionExists(ctx, target.collection)
		if err != nil {
			return nil, err
		}
		if !exists {
			continue
		}
		points, err := c.scrollMatching(ctx, target.collection, target.must, []string{"img_id", "display_img_id"})
		if err != nil {
			return nil, err
		}
		for _, p := range points {
			for _, field := range []string{"img_id", "display_img_id"} {
				if id, _ := p.Payload[field].(string); id != "" && !seen[id] {
					seen[id] = true
					ids = append(ids, id)
				}
			}
		}
	}
	return ids, nil
}

// DropDatasetVision retires a dataset's vision data: the per-dataset
// collection (dedicated to it) is dropped and its points leave the legacy
// tenant-wide collection.
func (c *Client) DropDatasetVision(ctx context.Context, tenantID, datasetID string) error {
	if err := c.DropVisionCollection(ctx, tenantID, datasetID); err != nil {
		return err
	}
	_, err := c.DeleteLegacyDatasetPoints(ctx, tenantID, datasetID)
	return err
}

// SetVisionDocAvailability sets available_int on a document's points in the
// per-dataset vision collection and, when it exists, the legacy one. It is a
// filtered payload write: vectors are untouched (the fork's update re-reads
// and rewrites the whole point, qdrant_conn.py:1586-1705, with the same
// result). The legacy filter is doc_id alone, which covers the fork's kb-less
// retry for points without kb_id.
func (c *Client) SetVisionDocAvailability(ctx context.Context, tenantID, datasetID, docID string, available int) error {
	perDataset, legacy, err := VisionCollectionNames(tenantID, datasetID)
	if err != nil || docID == "" {
		return ErrScope
	}
	if available != 0 && available != 1 {
		return fmt.Errorf("invalid availability %d", available)
	}
	for _, target := range []struct {
		collection string
		must       []any
	}{
		{perDataset, []any{matchKey("kb_id", datasetID), matchKey("doc_id", docID)}},
		{legacy, []any{matchKey("doc_id", docID)}},
	} {
		exists, err := c.CollectionExists(ctx, target.collection)
		if err != nil {
			return err
		}
		if !exists {
			continue
		}
		body := map[string]any{"payload": map[string]any{"available_int": available}, "filter": map[string]any{"must": target.must}}
		if err := c.request(ctx, "POST", target.collection, "/points/payload?wait=true", body, nil); err != nil {
			return fmt.Errorf("%s: %w", target.collection, err)
		}
	}
	return nil
}
