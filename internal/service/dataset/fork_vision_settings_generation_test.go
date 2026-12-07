package dataset

import (
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/forksettings/validate"
)

// B21 (P-RC267 U7, replaces U6's E18): the plan counts the collection of the
// row's vision generation. At 17 it counts the g17 collection; points in the
// g0 and g3 collections (older generations, unread) do not refuse the model
// change, which bumps to 18.
func TestUpdateForkDatasetVisionCountsTheRowsGeneration(t *testing.T) {
	const g17 = "ragflow_tenant-1_kb-f_g17_vision"
	svc, db, fakes := visionFixture(t, visionStored(t, nil), 0, visionRecord(nil))
	fakes.points[perDatasetVision] = 5
	fakes.points["ragflow_tenant-1_kb-f_g3_vision"] = 2
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-f").Update("vision_generation", 17).Error; err != nil {
		t.Fatal(err)
	}
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":{"vision_retrieval_id":"other@runtime@HuggingFace"}}`, `{}`)}})
	if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`)); err != nil {
		t.Fatalf("PUT = %v", err)
	}
	if want := countJournal(g17, "1"); !reflect.DeepEqual(fakes.journal, want) {
		t.Fatalf("journal =\n%s\nwant\n%s", strings.Join(fakes.journal, "\n"), strings.Join(want, "\n"))
	}
	if got := kbRow(t, db, "kb-f").VisionGeneration; got != 18 {
		t.Fatalf("vision generation = %d, want 18", got)
	}
}
