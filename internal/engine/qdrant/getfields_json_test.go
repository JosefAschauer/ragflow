package qdrant

import (
	"encoding/json"
	"testing"
)

// F1 (unit 7 design review r1): a map value such as tag_feas leaves GetFields
// as JSON, which the reranker's parseTagFeasRerank reads; "%v" would render
// map[topic:1] and every tag score would be 0.
func TestGetFieldsRendersObjectsAsJSON(t *testing.T) {
	chunks := []map[string]any{{"id": "c1", "tag_feas": map[string]any{"topic": 1.0, "other": 3.0}, "pagerank_fea": 2.0}}
	fields := NewDocEngine(nil, nil).GetFields(chunks, []string{"tag_feas", "pagerank_fea"})
	raw, ok := fields["c1"]["tag_feas"].(string)
	if !ok {
		t.Fatalf("tag_feas = %#v", fields["c1"]["tag_feas"])
	}
	var parsed map[string]float64
	if err := json.Unmarshal([]byte(raw), &parsed); err != nil || parsed["topic"] != 1 || parsed["other"] != 3 {
		t.Fatalf("tag_feas %q: %v %v", raw, parsed, err)
	}
	if fields["c1"]["pagerank_fea"] != "2" {
		t.Fatalf("pagerank_fea = %#v", fields["c1"]["pagerank_fea"])
	}
}
