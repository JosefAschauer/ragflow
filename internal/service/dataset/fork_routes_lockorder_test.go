package dataset

import (
	"encoding/json"
	"testing"

	"ragflow/internal/dao/locktest"
	"ragflow/internal/entity"
	"ragflow/internal/forksettings/validate"
)

// TestForkDatasetUpdateMarksTheVisualGraphAfterTheConfigRows pins P8 of the
// lock-order design (B.2 item 5, rank conformance): one update changing a
// visual_graph_* key and a vision key on a dataset with an unparsed document
// first locks the knowledgebase row, the profile row, the document's fork
// config, then the visual-graph marker (task rows rank last). The two passes
// before the vision store steps roll back without touching a document config;
// the profile row written back at the end of each pass is a re-touch of a
// held row.
func TestForkDatasetUpdateMarksTheVisualGraphAfterTheConfigRows(t *testing.T) {
	svc, db, _ := visionFixture(t, visionStored(t, map[string]any{
		"vision_page_dpi": json.Number("150"), "visual_graph_enabled": true, "visual_graph_align_k": json.Number("8"),
	}), 0, nil)
	name := "d-new.pdf"
	if err := db.Create(&entity.Document{ID: "d-new", KbID: "kb-f", ParserID: "general", Name: &name, Type: "pdf", Suffix: "pdf",
		CreatedBy: "tenant-1", ParserConfig: entity.JSONMap{}}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("INSERT INTO fork_document_config (doc_id, kb_id, parser_config) VALUES (?, ?, ?)", "d-new", "kb-f", `{"vision_page_dpi":150}`).Error; err != nil {
		t.Fatal(err)
	}
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{
		updateAnswer(`{"parser_config":{"vision_page_dpi":200,"visual_graph_align_k":4}}`, `{}`)}})
	locks := locktest.Record(t, db)
	if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`)); err != nil {
		t.Fatal(err)
	}
	pending := []string{"knowledgebase", "fork_dataset_profile", "task"}
	locks.AssertFirstTouches(t, pending, pending, []string{"knowledgebase", "fork_dataset_profile", "fork_document_config", "task"})
	if got := vgMarkers(t, db, "kb-f"); got != 1 {
		t.Fatalf("markers = %d, want 1", got)
	}
	var row string
	if err := db.Table("fork_document_config").Where("doc_id = ?", "d-new").Pluck("parser_config", &row).Error; err != nil || row != `{"vision_page_dpi":200}` {
		t.Fatalf("d-new row %q, %v; want the vision change propagated", row, err)
	}
}
