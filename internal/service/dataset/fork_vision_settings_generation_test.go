package dataset

import (
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/forksettings/validate"
)

// E18 (P-RC267 U6, design L5): until U7 deletes the settings route's drop,
// the route plans and drops the dataset's collection at the row's vision
// generation: at 17 every planned name and the drop are the g17 collection,
// and the g0 name is never reached.
func TestUpdateForkDatasetVisionStepsAtTheRowsGeneration(t *testing.T) {
	const g17 = "ragflow_tenant-1_kb-f_g17_vision"
	svc, db, fakes := visionFixture(t, visionStored(t, nil), 0, visionRecord(nil), g17, perDatasetVision)
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-f").Update("vision_generation", 17).Error; err != nil {
		t.Fatal(err)
	}
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":{"enable_vision_rag":false}}`, `{}`)}})
	if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`)); err != nil {
		t.Fatalf("PUT = %v", err)
	}
	want := []string{"lock gen=0", "exists " + g17 + " gen=0", "state " + g17 + " gen=0", "drop " + g17 + " gen=0", "unlock gen=1"}
	if !reflect.DeepEqual(fakes.journal, want) {
		t.Fatalf("journal =\n%s\nwant\n%s", strings.Join(fakes.journal, "\n"), strings.Join(want, "\n"))
	}
	if !fakes.existing[perDatasetVision] {
		t.Fatal("the g0 collection was dropped")
	}
}
