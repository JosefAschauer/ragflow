package dataset

import (
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forksettings/validate"

	"gorm.io/gorm"
)

func vgMarkers(t *testing.T, db *gorm.DB, kbID string) int64 {
	t.Helper()
	var n int64
	if err := db.Model(&entity.Task{}).Where("doc_id = ? AND task_type = ?", kbID, dao.VisualGraphDueTaskType).Count(&n).Error; err != nil {
		t.Fatal(err)
	}
	return n
}

// TestUpdateForkDatasetMarksTheVisualGraphDue pins VG design §1 marker
// writer (c): a fork dataset update that changes a visual_graph_* key, or
// turns the visual graph on, writes the dataset's due marker in the update's
// transaction; an unrelated key writes none; a failed marker write fails the
// update and leaves the stored config as it was.
func TestUpdateForkDatasetMarksTheVisualGraphDue(t *testing.T) {
	const stored = `{"chunk_token_num":128,"visual_graph_enabled":true,"visual_graph_align_k":8}`
	for _, c := range []struct {
		name, stored, parserConfig string
		want                       int64
	}{
		{"a visual_graph_* change", stored, `{"visual_graph_align_k":4}`, 1},
		{"turning the visual graph on", `{"chunk_token_num":128}`, `{"visual_graph_enabled":true}`, 1},
		{"an unrelated key", stored, `{"chunk_token_num":256}`, 0},
		{"an equal visual_graph_* value", stored, `{"visual_graph_align_k":8.0}`, 0},
	} {
		t.Run(c.name, func(t *testing.T) {
			svc, db := forkUpdateFixture(t, c.stored, 0)
			useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":`+c.parserConfig+`}`, `{}`)}})
			if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{"parser_config":`+c.parserConfig+`}`)); err != nil {
				t.Fatalf("UpdateForkDataset = %v", err)
			}
			if got := vgMarkers(t, db, "kb-f"); got != c.want {
				t.Fatalf("markers = %d, want %d", got, c.want)
			}
		})
	}
	t.Run("a failed marker write rolls the update back", func(t *testing.T) {
		svc, db := forkUpdateFixture(t, stored, 0)
		useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":{"visual_graph_align_k":4}}`, `{}`)}})
		before := forkProfileText(t, "kb-f")
		if err := db.Migrator().DropTable(&entity.Task{}); err != nil {
			t.Fatal(err)
		}
		if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{"parser_config":{"visual_graph_align_k":4}}`)); err == nil {
			t.Fatal("the update succeeded although its marker write failed")
		}
		if after := forkProfileText(t, "kb-f"); after != before {
			t.Fatalf("profile config %s, want %s kept", after, before)
		}
	})
}
