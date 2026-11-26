package forkrun

import (
	"context"
	"encoding/json"
	"strings"
	"testing"

	"ragflow/internal/entity"
)

// TestPlanCarriesTheDatasetsVisionIngestKeys pins P-K3 (RC-247, plan U-K):
// the plan request and every range task carry the profile's six vision
// ingestion keys as kb_parser_config, whatever the document's own snapshot
// holds (the sidecar's overlay then makes the dataset win), and an autocrop
// threshold of 0 read from the stored row stays the JSON number 0.
func TestPlanCarriesTheDatasetsVisionIngestKeys(t *testing.T) {
	var profileConfig, docConfig entity.JSONMap
	if err := profileConfig.Scan(`{"enable_vision_rag":true,"vision_use_toolkit":false,"vision_pool_strategy":"gaussian",` +
		`"vision_pool_max_rows":16,"vision_autocrop":false,"vision_autocrop_threshold":0,"vision_search_stages":3}`); err != nil {
		t.Fatal(err)
	}
	if err := docConfig.Scan(`{"vision_use_toolkit":true,"vision_pool_strategy":"auto","vision_pool_max_rows":32,` +
		`"vision_autocrop":true,"vision_autocrop_threshold":0.95,"vision_search_stages":2}`); err != nil {
		t.Fatal(err)
	}
	sidecar := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
	store := &fakeStore{
		profile:   &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1, ParserConfig: profileConfig},
		docConfig: &entity.ForkDocumentConfig{DocID: "docling_outline", KbID: "trial-kb", ParserConfig: docConfig},
	}
	if _, err := testRunner(sidecar, store, &fakePurger{}).Run(context.Background(), testInput(), nil); err != nil {
		t.Fatal(err)
	}
	if len(sidecar.planCalls) != 1 || len(sidecar.canonCall) == 0 || len(sidecar.requests) == 0 {
		t.Fatalf("plan calls %d, canonical calls %d, index calls %d", len(sidecar.planCalls), len(sidecar.canonCall), len(sidecar.requests))
	}
	const want = `"vision_autocrop":false,"vision_autocrop_threshold":0,"vision_pool_max_rows":16,"vision_pool_strategy":"gaussian",` +
		`"vision_search_stages":3,"vision_use_toolkit":false`
	if kb := string(sidecar.planCalls[0].KBParserConfig); !strings.Contains(kb, want) {
		t.Fatalf("plan kb_parser_config = %s; want the dataset's six keys %s", kb, want)
	}
	tasks := append([]map[string]any{}, sidecar.canonCall...)
	for _, request := range sidecar.requests {
		var task map[string]any
		if err := json.Unmarshal(request.Task, &task); err != nil {
			t.Fatal(err)
		}
		tasks = append(tasks, task)
	}
	for i, task := range tasks {
		kb, err := json.Marshal(task["kb_parser_config"])
		if err != nil {
			t.Fatal(err)
		}
		if !strings.Contains(string(kb), want) {
			t.Fatalf("task %d kb_parser_config = %s; want the dataset's six keys %s", i, kb, want)
		}
	}
}
