package dataset

import (
	"context"
	"encoding/json"
	"fmt"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/forksettings/validate"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/storage"
	"ragflow/internal/visioncanonical"

	"gorm.io/gorm"
)

// Pins of the dataset-level enrichment-due marker (design S6 §2 W-b, §5 M4,
// M5, M20c, M24).

// markerDocs adds the documents to kb-f (no fork row) and one to another
// dataset.
func markerDocs(t *testing.T, db *gorm.DB, ids ...string) {
	t.Helper()
	if err := db.AutoMigrate(&entity.Task{}); err != nil {
		t.Fatal(err)
	}
	for _, id := range append(ids, "d-elsewhere") {
		kb := "kb-f"
		if id == "d-elsewhere" {
			kb = "kb-other"
		}
		name := id + ".pdf"
		if err := db.Create(&entity.Document{ID: id, KbID: kb, ParserID: "general", Name: &name, Location: &name, Type: "pdf", Suffix: "pdf",
			CreatedBy: "tenant-1", Size: int64(len("%PDF-" + id)), Progress: 1, ParserConfig: entity.JSONMap{}}).Error; err != nil {
			t.Fatal(err)
		}
	}
}

func datasetMarkers(t *testing.T, db *gorm.DB) map[string]entity.Task {
	t.Helper()
	var rows []entity.Task
	if err := db.Where("task_type = ?", forkrun.EnrichmentBackfillTaskType).Find(&rows).Error; err != nil {
		t.Fatal(err)
	}
	out := map[string]entity.Task{}
	for _, row := range rows {
		out[row.DocID] = row
	}
	return out
}

func updateDataset(t *testing.T, svc *DatasetService, parserConfig string) {
	t.Helper()
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":`+parserConfig+`}`, `{}`)}})
	if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`)); err != nil {
		t.Fatal(err)
	}
}

// TestUpdateForkDatasetMarksEveryDocumentsEnrichmentDue pins M4: an update that
// changes an enrichment key writes a marker for every document of the dataset
// (parsed or not, with or without a fork row) and none for another dataset's.
func TestUpdateForkDatasetMarksEveryDocumentsEnrichmentDue(t *testing.T) {
	for _, key := range []string{"artifact_enrichment_enabled", "artifact_enrichment_vlm_model", "artifact_heading_prefix_enabled"} {
		t.Run(key, func(t *testing.T) {
			svc, db, _ := visionFixture(t, visionStored(t, nil), 0, nil)
			markerDocs(t, db, "d-1", "d-2", "d-3")
			if err := db.Exec("INSERT INTO fork_document_config (doc_id, kb_id, parser_config) VALUES (?, ?, ?)", "d-2", "kb-f", `{}`).Error; err != nil {
				t.Fatal(err)
			}
			value := `true`
			if key == "artifact_enrichment_vlm_model" {
				value = `"tm-vlm"`
			}
			updateDataset(t, svc, `{"`+key+`":`+value+`}`)
			markers := datasetMarkers(t, db)
			if len(markers) != 3 || markers["d-1"].ID == "" || markers["d-2"].ID == "" || markers["d-3"].ID == "" {
				t.Fatalf("markers %v; want d-1, d-2, d-3 and not d-elsewhere", markers)
			}
		})
	}
}

// TestUpdateForkDatasetWithoutAnEnrichmentChangeMarksNothing pins M5: a
// vision change without an enrichment key, and an update resending the stored
// enrichment value, write no marker.
func TestUpdateForkDatasetWithoutAnEnrichmentChangeMarksNothing(t *testing.T) {
	svc, db, _ := visionFixture(t, visionStored(t, map[string]any{"vision_page_dpi": json.Number("150"), "artifact_enrichment_enabled": true}), 0, nil)
	markerDocs(t, db, "d-1")
	updateDataset(t, svc, `{"vision_page_dpi":200}`)
	updateDataset(t, svc, `{"artifact_enrichment_enabled":true}`)
	if markers := datasetMarkers(t, db); len(markers) != 0 {
		t.Fatalf("markers %v; want none", markers)
	}
}

// markerPlanner answers each document's plan with its verdict and records
// the dataset config each plan carried.
type markerPlanner struct {
	verdicts map[string]visioncanonical.PlanEnrichment
	planned  []string
	configs  []string
}

func (p *markerPlanner) Plan(_ context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
	p.planned = append(p.planned, request.Scope.DocID)
	p.configs = append(p.configs, string(request.KBParserConfig))
	return &visioncanonical.PlanResult{Refused: []string{}, Enrichment: p.verdicts[request.Scope.DocID]}, nil
}

type markerPublisher struct{ messages []common.TaskMessage }

func (p *markerPublisher) PublishTaskMessage(_ string, msg common.TaskMessage) error {
	p.messages = append(p.messages, msg)
	return nil
}

// markerPass makes the documents parsed (a COMPLETED ingestion task on gen-1,
// their source stored) and returns a backfill over them.
func markerPass(t *testing.T, db *gorm.DB, planner *markerPlanner, ids ...string) (*forkrun.EnrichmentBackfill, *markerPublisher) {
	t.Helper()
	if err := db.FirstOrCreate(&entity.Tenant{ID: "tenant-1"}).Error; err != nil {
		t.Fatal(err)
	}
	objects := storage.NewMemoryStorage()
	generation := "gen-1"
	for _, id := range ids {
		if err := db.Create(&entity.IngestionTask{ID: "it-" + id, DocumentID: id, DatasetID: "kb-f", UserID: "tenant-1", Status: common.COMPLETED,
			PipelineLogID: &generation}).Error; err != nil {
			t.Fatal(err)
		}
		if err := objects.Put(t.Context(), "kb-f", id+".pdf", []byte("%PDF-"+id)); err != nil {
			t.Fatal(err)
		}
	}
	previous := forkrun.RunLocks
	t.Cleanup(func() { forkrun.RunLocks = previous })
	forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return freeRunLock{}, nil }
	publisher := &markerPublisher{}
	return &forkrun.EnrichmentBackfill{Planner: planner, Rows: forkrun.EnrichmentRows{DB: db}, Publisher: publisher, Owner: "test",
		Store: forkrun.SQLStore{DB: db, Objects: objects, SourceAddress: func(_ context.Context, doc *entity.Document) (string, string, error) {
			return doc.KbID, *doc.Location, nil
		}}}, publisher
}

// runMarkerPass resolves every due marker once and returns the outcomes by
// document.
func runMarkerPass(t *testing.T, db *gorm.DB, backfill *forkrun.EnrichmentBackfill) map[string]string {
	t.Helper()
	markers, _, err := backfill.Rows.DueMarkers(t.Context(), "")
	if err != nil {
		t.Fatal(err)
	}
	out := map[string]string{}
	for _, m := range markers {
		outcome, err := backfill.ResolveMarker(t.Context(), m)
		if err != nil {
			t.Fatalf("%s: %q, %v", m.DocID, outcome, err)
		}
		out[m.DocID] = outcome
	}
	return out
}

func enrichmentRowsOfDataset(t *testing.T, db *gorm.DB) []entity.Task {
	t.Helper()
	var rows []entity.Task
	if err := db.Where("task_type = ?", forkrun.EnrichmentTaskType).Find(&rows).Error; err != nil {
		t.Fatal(err)
	}
	return rows
}

// TestUpdateForkDatasetTwiceBeforeThePassPlansOnce pins M20c: two updates that
// change a key and change it back before the pass leave one marker per
// document; the pass plans each once, finds the stored version current,
// changes no row and deletes the marker.
func TestUpdateForkDatasetTwiceBeforeThePassPlansOnce(t *testing.T) {
	svc, db, _ := visionFixture(t, visionStored(t, map[string]any{"artifact_heading_prefix_enabled": true}), 0, nil)
	markerDocs(t, db, "d-1")
	if err := db.Model(&entity.Document{}).Where("id = ?", "d-1").Update("artifact_enrichment_version", "7").Error; err != nil {
		t.Fatal(err)
	}
	updateDataset(t, svc, `{"artifact_heading_prefix_enabled":false}`)
	first := datasetMarkers(t, db)["d-1"]
	updateDataset(t, svc, `{"artifact_heading_prefix_enabled":true}`)
	markers := datasetMarkers(t, db)
	if len(markers) != 1 || markers["d-1"].ID != first.ID || *markers["d-1"].ChunkIDs == *first.ChunkIDs {
		t.Fatalf("markers %v; want d-1's one marker, refreshed", markers)
	}
	planner := &markerPlanner{verdicts: map[string]visioncanonical.PlanEnrichment{"d-1": {Enabled: true, ExpectedVersion: "7"}}}
	backfill, publisher := markerPass(t, db, planner, "d-1")
	if got := runMarkerPass(t, db, backfill); fmt.Sprint(got) != "map[d-1:cleared]" || len(planner.planned) != 1 {
		t.Fatalf("pass %v, plans %v; want one plan, cleared", got, planner.planned)
	}
	if rows := enrichmentRowsOfDataset(t, db); len(rows) != 0 || len(publisher.messages) != 0 || len(datasetMarkers(t, db)) != 0 {
		t.Fatalf("rows %d, messages %d; want nothing queued and the marker gone", len(rows), len(publisher.messages))
	}
}

// TestUpdateForkDatasetMarkerPassClearsTheUnreachedDocuments pins M24: a
// dataset VLM model pick marks every document; the pass plans each with the
// dataset's new config and queues the document that inherits it, clears the
// document whose own override keeps enrichment off and the one whose stored
// version is already the expected one.
func TestUpdateForkDatasetMarkerPassClearsTheUnreachedDocuments(t *testing.T) {
	svc, db, _ := visionFixture(t, visionStored(t, map[string]any{"artifact_enrichment_enabled": true}), 0, nil)
	markerDocs(t, db, "d-inherits", "d-optout", "d-current")
	if err := db.Exec("INSERT INTO fork_document_config (doc_id, kb_id, parser_config) VALUES (?, ?, ?)", "d-optout", "kb-f",
		`{"artifact_enrichment_enabled":false}`).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Model(&entity.Document{}).Where("id = ?", "d-current").Update("artifact_enrichment_version", "7.vlm1.tm-vlm").Error; err != nil {
		t.Fatal(err)
	}
	updateDataset(t, svc, `{"artifact_enrichment_enabled":true,"artifact_enrichment_vlm_model":"tm-vlm"}`)
	if markers := datasetMarkers(t, db); len(markers) != 3 {
		t.Fatalf("markers %v; want the three documents of kb-f", markers)
	}
	planner := &markerPlanner{verdicts: map[string]visioncanonical.PlanEnrichment{
		"d-inherits": {Enabled: true, ExpectedVersion: "7.vlm1.tm-vlm", VLMModel: "tm-vlm"},
		"d-optout":   {Enabled: false, ExpectedVersion: "7"},
		"d-current":  {Enabled: true, ExpectedVersion: "7.vlm1.tm-vlm", VLMModel: "tm-vlm"},
	}}
	backfill, publisher := markerPass(t, db, planner, "d-inherits", "d-optout", "d-current")
	got := runMarkerPass(t, db, backfill)
	if fmt.Sprint(got) != "map[d-current:cleared d-inherits:queued d-optout:cleared]" {
		t.Fatalf("pass %v", got)
	}
	for _, config := range planner.configs {
		var kb map[string]any
		if err := json.Unmarshal([]byte(config), &kb); err != nil || kb["artifact_enrichment_vlm_model"] != "tm-vlm" {
			t.Fatalf("plan kb_parser_config %s; want the dataset's new model", config)
		}
	}
	rows := enrichmentRowsOfDataset(t, db)
	if len(rows) != 1 || rows[0].DocID != "d-inherits" || len(publisher.messages) != 1 || len(datasetMarkers(t, db)) != 0 {
		t.Fatalf("rows %+v, messages %d; want d-inherits queued and every marker gone", rows, len(publisher.messages))
	}
}

// TestUpdateForkDatasetMarksTheEnrichmentDueOnEveryDatasetShape pins M4's reach
// beyond the vision-on empty dataset: a vision-off dataset (the A1 shape) and a
// vision-on dataset with chunks and a recorded collection (the TCM shape) both
// mark every document when an enrichment key changes.
func TestUpdateForkDatasetMarksTheEnrichmentDueOnEveryDatasetShape(t *testing.T) {
	cases := map[string]func(t *testing.T) (*DatasetService, *gorm.DB){
		"vision off, chunks": func(t *testing.T) (*DatasetService, *gorm.DB) {
			svc, db, _ := visionFixture(t, visionStored(t, map[string]any{"enable_vision_rag": false}), 5, map[string]string{}, perDatasetVision)
			return svc, db
		},
		"vision off, never vision": func(t *testing.T) (*DatasetService, *gorm.DB) {
			svc, db, _ := visionFixture(t, visionStored(t, map[string]any{"enable_vision_rag": false, "vision_retrieval_id": absentKey,
				"tenant_vision_retrieval_id": absentKey}), 0, nil)
			return svc, db
		},
		"vision on, chunks, recorded collection": func(t *testing.T) (*DatasetService, *gorm.DB) {
			svc, db, _ := visionFixture(t, visionStored(t, nil), 5, visionRecord(nil), perDatasetVision)
			return svc, db
		},
	}
	for name, setup := range cases {
		t.Run(name, func(t *testing.T) {
			svc, db := setup(t)
			markerDocs(t, db, "d-1", "d-2")
			updateDataset(t, svc, `{"artifact_enrichment_enabled":true,"artifact_enrichment_vlm_model":"tm-vlm"}`)
			if markers := datasetMarkers(t, db); len(markers) != 2 || markers["d-1"].ID == "" || markers["d-2"].ID == "" {
				t.Fatalf("markers %v; want d-1 and d-2", markers)
			}
		})
	}
}
