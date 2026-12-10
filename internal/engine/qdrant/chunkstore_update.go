package qdrant

import (
	"context"
	"fmt"
	"slices"
	"strings"

	"go.uber.org/zap"

	"ragflow/internal/common"
)

// DeleteChunks deletes the points matching the condition in the dataset's
// collection and returns their exact count, taken before a wait=true
// filtered delete. A missing collection deletes nothing. An empty or null id
// condition is an error (Elasticsearch's rule): it must not turn into a
// dataset-wide delete.
func (s *ChunkStore) DeleteChunks(ctx context.Context, condition map[string]interface{}, baseName string, datasetID string) (int64, error) {
	name, err := DatasetCollection(baseName, datasetID)
	if err != nil {
		return 0, err
	}
	if v, ok := condition["id"]; ok {
		items, isList := conditionList(v)
		if v == nil || v == "" || (isList && len(items) == 0) {
			return 0, fmt.Errorf("delete aborted: empty id list on %s", name)
		}
	}
	filter, err := datasetFilter(condition, datasetID)
	if err != nil {
		return 0, err
	}
	exists, err := s.client.CollectionExists(ctx, name)
	if err != nil || !exists {
		return 0, err
	}
	n, err := s.count(ctx, name, filter)
	if err != nil {
		return 0, err
	}
	if n == 0 {
		return 0, nil
	}
	if err := s.client.request(ctx, "POST", name, "/points/delete?wait=true", map[string]any{"filter": filter}, nil); err != nil {
		return 0, err
	}
	return n, nil
}

// chunkUpdate is a validated newValue, split by how it is written.
type chunkUpdate struct {
	set         map[string]any // top-level keys replaced
	removeField string         // remove: "field"
	removeItems map[string]any // remove: {field: value}, first occurrence
	addItems    map[string]any // add: {field: "value"}, appended
	denseName   string         // q_<dim>_vec in newValue
	dense       []float64
	lexical     bool // a lexical source field changes
}

func parseChunkUpdate(newValue map[string]any) (chunkUpdate, error) {
	u := chunkUpdate{set: map[string]any{}}
	for k, v := range newValue {
		switch {
		case k == "id":
			// The chunk API repeats the id in the new value; it never rewrites
			// the point id or payload.id.
		case k == "kb_id" || k == "doc_id" || k == lexTermsField || k == lexSpecField || k == lexicalVector:
			return u, fmt.Errorf("%w: %s", ErrUnsafeField, k)
		case k == "remove":
			switch r := v.(type) {
			case string:
				if r == "id" || r == "kb_id" || r == "doc_id" || r == lexTermsField || r == lexSpecField {
					return u, fmt.Errorf("%w: remove %s", ErrUnsafeField, r)
				}
				u.removeField = r
				u.lexical = u.lexical || isLexicalSource(r)
			case map[string]any:
				u.removeItems = r
				for f := range r {
					u.lexical = u.lexical || isLexicalSource(f)
				}
			default:
				return u, unsupported(fmt.Sprintf("update remove=%T", v))
			}
		case k == "add":
			a, ok := v.(map[string]any)
			if !ok {
				return u, unsupported(fmt.Sprintf("update add=%T", v))
			}
			u.addItems = map[string]any{}
			for f, item := range a {
				s, ok := item.(string)
				if !ok {
					return u, unsupported(fmt.Sprintf("update add %s=%T", f, item))
				}
				u.addItems[f] = strings.TrimSpace(s)
				u.lexical = u.lexical || isLexicalSource(f)
			}
		case denseVectorKey.MatchString(k):
			name, vec, err := denseVectorOf(map[string]any{k: v})
			if err != nil {
				return u, err
			}
			u.denseName, u.dense = name, vec
		case v == nil || k == "":
			// Skipped, as by Elasticsearch's update by query.
		default:
			u.set[k] = v
			u.lexical = u.lexical || isLexicalSource(k)
		}
	}
	if len(u.set) == 0 && u.removeField == "" && u.removeItems == nil && u.addItems == nil && u.denseName == "" {
		return u, unsupported(fmt.Sprintf("chunk update without fields %v", keysOf(newValue)))
	}
	return u, nil
}

// payloadOnly reports whether the update is written by filter alone.
func (u chunkUpdate) payloadOnly() bool {
	return !u.lexical && u.denseName == "" && u.removeItems == nil && u.addItems == nil
}

func (u chunkUpdate) merge(payload map[string]any) map[string]any {
	out := make(map[string]any, len(payload)+len(u.set))
	for k, v := range payload {
		out[k] = v
	}
	for k, v := range u.set {
		out[k] = v
	}
	if u.removeField != "" {
		delete(out, u.removeField)
	}
	for f, value := range u.removeItems {
		items, ok := conditionList(out[f])
		if !ok {
			continue
		}
		for i, item := range items {
			if fmt.Sprint(item) == fmt.Sprint(value) {
				out[f] = slices.Delete(slices.Clone(items), i, i+1)
				break
			}
		}
	}
	for f, value := range u.addItems {
		items, _ := conditionList(out[f])
		out[f] = append(slices.Clone(items), value)
	}
	return out
}

// changedKeys are the payload keys of merged this update writes: the set
// keys and the edited array fields (the removed key is deleted separately).
func (u chunkUpdate) changedKeys(merged map[string]any) map[string]any {
	out := make(map[string]any, len(u.set)+len(u.removeItems)+len(u.addItems)+2)
	for k := range u.set {
		out[k] = merged[k]
	}
	for f := range u.removeItems {
		if v, ok := merged[f]; ok {
			out[f] = v
		}
	}
	for f := range u.addItems {
		out[f] = merged[f]
	}
	return out
}

// UpdateChunks applies newValue to the points matching the condition:
//   - "remove": "field" deletes the key; "remove": {f: v} and "add": {f: v}
//     edit array fields, as the Elasticsearch scripts do; other keys replace.
//   - A payload-only update is one filtered write.
//   - When a lexical source field or q_<dim>_vec changes, the matching points
//     are read, merged, and written in two steps: the changed payload keys
//     (set_payload, plus delete_payload for a removed key; other keys are not
//     rewritten, so a concurrent write to them survives), then the vectors (lexical recomputed from the merged payload, and the dense
//     vector). The steps are not one transaction; a failure between them
//     leaves lexical behind the payload for the touched points, and the same
//     update re-run repairs it (except for "add", which appends again).
//
// A missing collection is a no-op (nothing is indexed yet), as Infinity does
// for a missing table. A condition without clauses is refused.
func (s *ChunkStore) UpdateChunks(ctx context.Context, condition map[string]interface{}, newValue map[string]interface{}, baseName string, datasetID string) error {
	name, err := DatasetCollection(baseName, datasetID)
	if err != nil {
		return err
	}
	if len(condition) == 0 {
		return unsupported("chunk update without a condition")
	}
	u, err := parseChunkUpdate(newValue)
	if err != nil {
		return err
	}
	filter, err := datasetFilter(condition, datasetID)
	if err != nil {
		return err
	}
	info, err := s.inspect(ctx, name)
	if err != nil || !info.exists {
		return err
	}
	if u.denseName != "" && u.denseName != info.denseName {
		return fmt.Errorf("%w: %s has %s, update writes %s", ErrStoreSize, name, info.denseName, u.denseName)
	}
	if u.payloadOnly() {
		if len(u.set) > 0 {
			if err := s.client.request(ctx, "POST", name, "/points/payload?wait=true", map[string]any{"payload": u.set, "filter": filter}, nil); err != nil {
				return err
			}
		}
		if u.removeField != "" {
			return s.client.request(ctx, "POST", name, "/points/payload/delete?wait=true", map[string]any{"keys": []string{u.removeField}, "filter": filter}, nil)
		}
		return nil
	}
	points, err := s.scroll(ctx, name, filter, true, nil)
	if err != nil {
		return err
	}
	for start := 0; start < len(points); start += insertBatchPoints {
		group := points[start:min(start+insertBatchPoints, len(points))]
		ops := make([]any, 0, len(group))
		vectors := make([]any, 0, len(group))
		for _, p := range group {
			merged := u.merge(p.Payload)
			changed := u.changedKeys(merged)
			vector := map[string]any{}
			if u.lexical {
				terms, sparse, err := lexicalOf(merged)
				if err != nil {
					return err
				}
				changed[lexTermsField] = terms
				changed[lexSpecField] = lexicalSpecVersion
				vector[lexicalVector] = sparse
			}
			if u.denseName != "" {
				vector[u.denseName] = denseJSON(u.dense)
			}
			// Only the keys this update changes are written: a concurrent
			// write to another key (an availability switch) between the read
			// and this write survives.
			if len(changed) > 0 {
				ops = append(ops, map[string]any{"set_payload": map[string]any{"payload": changed, "points": []any{p.ID}}})
			}
			if u.removeField != "" {
				ops = append(ops, map[string]any{"delete_payload": map[string]any{"keys": []string{u.removeField}, "points": []any{p.ID}}})
			}
			if len(vector) > 0 {
				vectors = append(vectors, map[string]any{"id": p.ID, "vector": vector})
			}
		}
		if len(ops) > 0 {
			var results []struct {
				Status string `json:"status"`
			}
			if err := s.client.request(ctx, "POST", name, "/points/batch?wait=true", map[string]any{"operations": ops}, &results); err != nil {
				return err
			}
			for _, r := range results {
				if r.Status != "completed" {
					common.Warn("qdrant payload batch not completed", zap.String("collection", name), zap.String("status", logText(r.Status)))
					return fmt.Errorf("Qdrant payload batch on %s: not completed", name)
				}
			}
		}
		if len(vectors) == 0 {
			continue
		}
		if err := s.client.request(ctx, "PUT", name, "/points/vectors?wait=true", map[string]any{"points": vectors}, nil); err != nil {
			return fmt.Errorf("payload of %d points written, lexical/dense vectors not (re-run the update): %w", len(group), err)
		}
	}
	return nil
}

// scroll reads every point matching the filter, in point-id order. payload
// is true (all), or a field list; vectors names the vectors to return.
func (s *ChunkStore) scroll(ctx context.Context, name string, filter map[string]any, payload any, vectors []string) ([]PointRecord, error) {
	return s.scrollUpTo(ctx, name, filter, payload, vectors, -1)
}

// scrollUpTo stops after max points (max < 0: no bound).
func (s *ChunkStore) scrollUpTo(ctx context.Context, name string, filter map[string]any, payload any, vectors []string, max int) ([]PointRecord, error) {
	var out []PointRecord
	var offset any
	seen := map[string]bool{}
	for max < 0 || len(out) < max {
		limit := scrollBatchSize
		if max >= 0 {
			limit = min(limit, max-len(out))
		}
		body := map[string]any{"filter": filter, "limit": limit, "with_payload": payload, "with_vector": vectorSelector(vectors)}
		if offset != nil {
			body["offset"] = offset
		}
		var page struct {
			Points     []PointRecord `json:"points"`
			NextOffset any           `json:"next_page_offset"`
		}
		if err := s.client.request(ctx, "POST", name, "/points/scroll", body, &page); err != nil {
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
			break
		}
		if len(page.Points) == 0 || fmt.Sprint(page.NextOffset) == fmt.Sprint(offset) {
			return nil, fmt.Errorf("nonadvancing Qdrant scroll cursor")
		}
		offset = page.NextOffset
	}
	return out, nil
}
