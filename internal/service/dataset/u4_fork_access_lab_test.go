package dataset

import (
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/forksettings/validate"

	"gorm.io/gorm"
)

// WP17 U4 C5 pins: the fork embedding check's dataset access is the route's
// dataset check on the tag's checker (route.DBStore.Accessible →
// forkquery.DatasetReadable), for the requester's user id.

// C5: a user who is no member of the dataset's tenant is refused another
// user's private dataset through the check route.
func TestU4ForkCheckRefusesANonMember(t *testing.T) {
	svc, _, w, _ := checkWorld(t, 5)
	ensureDatasetTestMembership(t, "outsider-1", "outsider-1", "owner")
	assertAnswer(t, "non-member", check(svc, "outsider-1", checkRef, ""), common.CodeDataError, "no authorization")
	if len(w.frames) != 0 {
		t.Fatalf("%d checks for a refused requester", len(w.frames))
	}
}

// u4TeamMember makes kb-f a team dataset and member-1 a normal member of its
// tenant, with the candidate model in member-1's own tenant (the check
// resolves it for the requester first).
func u4TeamMember(t *testing.T, db *gorm.DB) {
	t.Helper()
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-f").
		Update("permission", string(entity.TenantPermissionTeam)).Error; err != nil {
		t.Fatal(err)
	}
	ensureDatasetTestMembership(t, "member-1", "tenant-1", "normal")
	ensureDatasetTestMembership(t, "member-1", "member-1", "owner")
	for _, row := range []any{
		&entity.TenantModelProvider{ID: "prov-hf-m", TenantID: "member-1", UserID: "member-1", ProviderName: "HuggingFace"},
		&entity.TenantModelInstance{ID: "inst-rt-m", ProviderID: "prov-hf-m", InstanceName: "jina-runtime", Status: "active",
			Extra: `{"base_url": "http://model-egress:18080"}`},
		&entity.TenantModel{ID: "tm-m", ProviderID: "prov-hf-m", InstanceID: "inst-rt-m", ModelName: "jina-embeddings-v4",
			ModelType: 2, Status: "active"},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
}

// C5: a team member of the dataset's tenant is admitted by the check route.
func TestU4ForkCheckAdmitsATeamMember(t *testing.T) {
	svc, db, w, _ := checkWorld(t, 5)
	u4TeamMember(t, db)
	got := check(svc, "member-1", checkRef, "")
	if got.Code != common.CodeSuccess || len(w.frames) != 1 {
		t.Fatalf("member: answer %d %q, %d checks; want the worker's passing verdict", got.Code, got.Message, len(w.frames))
	}
}

// C5: a team member's fork update with a model change passes the guard's
// check and is written.
func TestU4ForkUpdateAdmitsATeamMember(t *testing.T) {
	svc, db, w, _ := checkWorld(t, 5)
	u4TeamMember(t, db)
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"embd_id":"`+checkRef+`"}`, `{}`)}})
	if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "member-1", "tenant-1"), "kb-f", "member-1", nil,
		[]byte(`{}`)); err != nil {
		t.Fatalf("member update: %v", err)
	}
	if kb := kbRow(t, db, "kb-f"); kb.EmbdID != checkRef || len(w.frames) != 1 {
		t.Fatalf("embd_id %q after %d checks; want %q after one", kb.EmbdID, len(w.frames), checkRef)
	}
}
