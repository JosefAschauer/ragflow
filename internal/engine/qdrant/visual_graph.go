package qdrant

import (
	"context"
	"encoding/json"
	"fmt"
	"strings"
)

// Derived-row ownership in the tenant text collection
// (document_service.py detach_document_qdrant_ownership :951-1020): wiki,
// structure, navigation, GraphRAG and visual-graph rows name the documents
// they derive from in one of these fields, list or scalar.
var detachOwnerFields = []string{"source_doc_ids", "source_id", "doc_ids_kwd"}

const (
	detachPageSize      = 1000 // the fork's page_size
	visualGraphMarker   = "visual_graph_kwd"
	visualGraphMarkerV1 = "vg1"
)

// DetachDocumentOwner removes docID from every derived row of the dataset in
// the tenant text collection index: a row the document owned alone is
// deleted, a shared row keeps its remaining owners. Per owner field it reads
// every row of kb_id ∧ field ∋ docID (1,000 per page) before writing, then
// verifies that no such row is left. A missing collection detaches nothing.
//
// Unlike the fork, which rewrites and deletes by bare point id, every write
// is filtered on kb_id and the point ids, so a row deleted concurrently (a
// visual-graph build wipe) is never recreated by the rewrite.
func (e *DocEngine) DetachDocumentOwner(ctx context.Context, index, kbID, docID string) error {
	if err := chunkCollection(index); err != nil {
		return err
	}
	if strings.TrimSpace(kbID) == "" || strings.TrimSpace(docID) == "" {
		return ErrScope
	}
	if err := e.assertTextWritable(ctx, index); err != nil {
		return err
	}
	exists, err := e.client.CollectionExists(ctx, index)
	if err != nil || !exists {
		return err
	}
	scope := Scope{DatasetID: kbID}
	for _, field := range detachOwnerFields {
		owned := map[string]any{"key": field, "match": map[string]any{"any": []any{docID}}}
		rows, err := e.scrollOwnedRows(ctx, index, scope, field, owned)
		if err != nil {
			return err
		}
		var sole []any
		for _, row := range rows {
			remaining := remainingOwners(row.Payload[field], docID)
			if len(remaining) == 0 {
				sole = append(sole, row.ID)
				continue
			}
			body := map[string]any{"payload": map[string]any{field: remaining}, "filter": scopedFilter(scope, row.ID, nil)}
			if err := e.client.request(ctx, "POST", index, "/points/payload?wait=true", body, nil); err != nil {
				return fmt.Errorf("detach %s from %s on %v: %w", docID, field, row.ID, err)
			}
		}
		if err := e.deleteScopedIDs(ctx, index, scope, sole); err != nil {
			return err
		}
		left, err := e.client.ScrollPoints(ctx, index, scope, ScrollOptions{Limit: 1, PayloadFields: []string{}, AdditionalFilter: owned})
		if err != nil {
			return err
		}
		if len(left.Points) > 0 {
			return fmt.Errorf("derived Qdrant ownership cleanup left %s=%s in %s", field, docID, index)
		}
	}
	return nil
}

// WipeVisualGraph deletes every visual-graph row (visual_graph_kwd = vg1) of
// the dataset from the tenant text collection index and verifies that none is
// left (visual_graph.py :2221-2224). A missing collection wipes nothing.
func (e *DocEngine) WipeVisualGraph(ctx context.Context, index, kbID string) error {
	if err := chunkCollection(index); err != nil {
		return err
	}
	if strings.TrimSpace(kbID) == "" {
		return ErrScope
	}
	if err := e.assertTextWritable(ctx, index); err != nil {
		return err
	}
	exists, err := e.client.CollectionExists(ctx, index)
	if err != nil || !exists {
		return err
	}
	scope := Scope{DatasetID: kbID}
	marker := matchKey(visualGraphMarker, visualGraphMarkerV1)
	if _, err := e.client.DeleteMatchingPoints(ctx, index, scope, marker); err != nil {
		return err
	}
	left, err := e.client.ScrollPoints(ctx, index, scope, ScrollOptions{Limit: 1, PayloadFields: []string{}, AdditionalFilter: marker})
	if err != nil {
		return err
	}
	if len(left.Points) > 0 {
		return fmt.Errorf("visual graph wipe left %s=%s rows of dataset %s in %s", visualGraphMarker, visualGraphMarkerV1, kbID, index)
	}
	return nil
}

// scrollOwnedRows follows the scroll cursor to the end before any write, as
// the fork collects every page before detaching.
func (e *DocEngine) scrollOwnedRows(ctx context.Context, index string, scope Scope, field string, owned map[string]any) ([]PointRecord, error) {
	var offset any
	var out []PointRecord
	seen := map[string]bool{}
	for {
		page, err := e.client.ScrollPoints(ctx, index, scope, ScrollOptions{Offset: offset, Limit: detachPageSize, PayloadFields: []string{"id", field}, AdditionalFilter: owned})
		if err != nil {
			return nil, err
		}
		for _, p := range page.Points {
			key := fmt.Sprint(p.ID)
			if seen[key] {
				return nil, fmt.Errorf("duplicate scroll point %s", key)
			}
			seen[key] = true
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

// deleteScopedIDs deletes storage ids through the kb_id ∧ has_id filter in
// 256-id slices with wait=true.
func (e *DocEngine) deleteScopedIDs(ctx context.Context, index string, scope Scope, ids []any) error {
	for start := 0; start < len(ids); start += scrollBatchSize {
		end := min(start+scrollBatchSize, len(ids))
		filter := scopedFilter(scope, nil, map[string]any{"has_id": ids[start:end]})
		if err := e.client.request(ctx, "POST", index, "/points/delete?wait=true", map[string]any{"filter": filter}, nil); err != nil {
			return err
		}
	}
	return nil
}

// remainingOwners is the fork's `[o for o in owners if o and o != doc.id]`
// over a list or a scalar owner value, keeping order and other duplicates.
func remainingOwners(raw any, docID string) []any {
	owners, ok := raw.([]any)
	if !ok {
		owners = []any{raw}
	}
	remaining := []any{}
	for _, owner := range owners {
		if pythonTruthy(owner) && owner != docID {
			remaining = append(remaining, owner)
		}
	}
	return remaining
}

// pythonTruthy is Python truthiness for decoded JSON values.
func pythonTruthy(v any) bool {
	switch x := v.(type) {
	case nil:
		return false
	case bool:
		return x
	case string:
		return x != ""
	case []any:
		return len(x) > 0
	case map[string]any:
		return len(x) > 0
	case json.Number:
		f, err := x.Float64()
		return err != nil || f != 0
	case float64:
		return x != 0
	}
	return true
}
