package document

import (
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
)

// TestHasActiveIngestionTasksCountsInFlightEnrichment pins G9 P9
// (g9_design.md): has_active_tasks is true when either an ingestion task or an
// artifact-enrichment row of the dataset is in flight, false when neither is,
// and a failed count is returned as an error (the handler then keeps polling).
func TestHasActiveIngestionTasksCountsInFlightEnrichment(t *testing.T) {
	cases := []struct {
		name               string
		ingestion, enrich  bool
		dropTaskTable, err bool
		want               bool
	}{
		{name: "enrichment only", enrich: true, want: true},
		{name: "ingestion only", ingestion: true, want: true},
		{name: "neither", want: false},
		{name: "enrichment count fails", dropTaskTable: true, err: true},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			db := setupServiceTestDB(t)
			pushServiceDB(t, db)
			if err := db.Create(&entity.Document{ID: "doc-1", KbID: "kb1", ParserConfig: entity.JSONMap{}}).Error; err != nil {
				t.Fatal(err)
			}
			if tc.ingestion {
				if err := db.Create(&entity.IngestionTask{ID: "it-1", DatasetID: "kb1", DocumentID: "doc-1",
					Status: common.RUNNING}).Error; err != nil {
					t.Fatal(err)
				}
			}
			if tc.enrich {
				if err := db.Create(&entity.Task{ID: "t-1", DocID: "doc-1", TaskType: common.TaskTypeArtifactEnrichment,
					Progress: 0.01}).Error; err != nil {
					t.Fatal(err)
				}
			}
			if tc.dropTaskTable {
				if err := db.Migrator().DropTable(&entity.Task{}); err != nil {
					t.Fatal(err)
				}
			}
			// A bare service: NewDocumentService binds the package-global
			// knowledge_compile publisher to this test's database for good.
			svc := &DocumentService{ingestionTaskDAO: dao.NewIngestionTaskDAO(), taskDAO: dao.NewTaskDAO()}
			got, err := svc.HasActiveIngestionTasks(t.Context(), "kb1")
			if tc.err {
				if err == nil {
					t.Fatalf("HasActiveIngestionTasks = %v, nil; want the count's error", got)
				}
				return
			}
			if err != nil || got != tc.want {
				t.Fatalf("HasActiveIngestionTasks = %v, %v; want %v", got, err, tc.want)
			}
		})
	}
}
