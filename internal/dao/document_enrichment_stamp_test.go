package dao

import (
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
)

// TestListByKBIDWithOptionsScansTheEnrichmentStamp pins G9 P6
// (g9_design.md): the list query's document.* scans
// artifact_enrichment_version into the row as stored (NULL as nil, "" and a
// version verbatim).
func TestListByKBIDWithOptionsScansTheEnrichmentStamp(t *testing.T) {
	db := setupDocumentTestDB(t)
	if err := db.AutoMigrate(&entity.File{}, &entity.File2Document{}, &entity.IngestionTask{},
		&entity.UserCanvas{}, &entity.User{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("ALTER TABLE document ADD COLUMN run TEXT").Error; err != nil {
		t.Fatal(err)
	}
	str := func(s string) *string { return &s }
	stamps := map[string]*string{"doc-null": nil, "doc-empty": str(""), "doc-done": str("v1")}
	for id, stamp := range stamps {
		name := id + ".pdf"
		if err := db.Create(&entity.Document{ID: id, KbID: "kb1", Name: &name, ParserConfig: entity.JSONMap{},
			ArtifactEnrichmentVersion: stamp}).Error; err != nil {
			t.Fatal(err)
		}
		fileID := "file-" + id
		if err := db.Create(&entity.File{ID: fileID, Name: name}).Error; err != nil {
			t.Fatal(err)
		}
		docID := id
		if err := db.Create(&entity.File2Document{ID: "f2d-" + id, FileID: &fileID, DocumentID: &docID}).Error; err != nil {
			t.Fatal(err)
		}
	}

	docs, total, err := NewDocumentDAO().ListByKBIDWithOptions(t.Context(), db, DocumentListOptions{KbID: "kb1", Limit: 10})
	if err != nil || total != int64(len(stamps)) || len(docs) != len(stamps) {
		t.Fatalf("list = %v, %d, %v; want %d rows", docs, total, err, len(stamps))
	}
	for _, doc := range docs {
		want := stamps[doc.ID]
		got := doc.ArtifactEnrichmentVersion
		if (got == nil) != (want == nil) || (got != nil && *got != *want) {
			t.Errorf("%s: ArtifactEnrichmentVersion = %v, want %v", doc.ID, derefLog(got), derefLog(want))
		}
	}
}

// TestCountActiveEnrichmentByDatasetID pins G9 P7 and P8: only the dataset's
// artifact-enrichment rows in the in-flight band (progress 0, published or
// not, and the claimed 0.01) count; done (1), waiting or failed (-1), other
// task types and other datasets' rows do not.
func TestCountActiveEnrichmentByDatasetID(t *testing.T) {
	db := setupDocumentTestDB(t)
	if err := db.AutoMigrate(&entity.Task{}); err != nil {
		t.Fatal(err)
	}
	for _, doc := range []entity.Document{{ID: "doc-a", KbID: "kb1"}, {ID: "doc-b", KbID: "kb1"}, {ID: "doc-x", KbID: "kb2"}} {
		doc.ParserConfig = entity.JSONMap{}
		if err := db.Create(&doc).Error; err != nil {
			t.Fatal(err)
		}
	}
	verdict := func(s string) *string { return &s }
	enrich := common.TaskTypeArtifactEnrichment
	rows := []entity.Task{
		// In flight (P7).
		{ID: "t-queued-pub", DocID: "doc-a", TaskType: enrich, Progress: 0, ChunkIDs: verdict(`{"published":true}`)},
		{ID: "t-queued-unpub", DocID: "doc-b", TaskType: enrich, Progress: 0, ChunkIDs: verdict(`{"published":false}`)},
		{ID: "t-claimed", DocID: "doc-a", TaskType: enrich, Progress: 0.01},
		{ID: "t-late", DocID: "doc-b", TaskType: enrich, Progress: 0.99},
		// Not in flight (P8).
		{ID: "t-done", DocID: "doc-a", TaskType: enrich, Progress: 1},
		{ID: "t-waiting", DocID: "doc-a", TaskType: enrich, Progress: -1, ChunkIDs: verdict(`{"cause":"waiting"}`)},
		{ID: "t-failed", DocID: "doc-b", TaskType: enrich, Progress: -1, ChunkIDs: verdict(`{"cause":"failed"}`)},
		{ID: "t-parse", DocID: "doc-a", TaskType: "", Progress: 0},
		{ID: "t-other-kb", DocID: "doc-x", TaskType: enrich, Progress: 0},
	}
	for _, row := range rows {
		if err := db.Create(&row).Error; err != nil {
			t.Fatal(err)
		}
	}
	count, err := NewTaskDAO().CountActiveEnrichmentByDatasetID(t.Context(), db, "kb1")
	if err != nil || count != 4 {
		t.Fatalf("count = %d, %v; want 4", count, err)
	}
	if count, err := NewTaskDAO().CountActiveEnrichmentByDatasetID(t.Context(), db, "kb-empty"); err != nil || count != 0 {
		t.Fatalf("empty dataset count = %d, %v; want 0", count, err)
	}
}
