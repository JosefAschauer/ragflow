package dataset

import (
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/forksettings/validate"

	"gorm.io/gorm"
)

type factories map[string]bool

func (f factories) MaxTokens(string, string) int { return 8192 }
func (f factories) HasFactory(name string) bool  { return f[name] }

// forkModelWorld gives tenant-1 one HuggingFace provider whose only instance is
// jina-runtime (no "default"), with jina-embeddings-v4 as tenant model tm-1, as
// the lab's tenant b6d5 (review_fset4a_design_r1 F1), and no legacy rows.
func forkModelWorld(t *testing.T, db *gorm.DB, svc *DatasetService) {
	t.Helper()
	if err := db.AutoMigrate(&entity.TenantLLM{}); err != nil {
		t.Fatal(err)
	}
	for _, row := range []any{
		&entity.TenantModelProvider{ID: "prov-hf", TenantID: "tenant-1", UserID: "tenant-1", ProviderName: "HuggingFace"},
		&entity.TenantModelInstance{ID: "inst-rt", ProviderID: "prov-hf", InstanceName: "jina-runtime", Status: "active",
			Extra: `{"base_url": "http://model-egress:18080"}`},
		&entity.TenantModel{ID: "tm-1", ProviderID: "prov-hf", InstanceID: "inst-rt", ModelName: "jina-embeddings-v4",
			ModelType: 2, Status: "active"},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	svc.SetForkModels(route.DBStore{DB: db}, factories{"HuggingFace": true})
}

const builtinRefusal = "Tenant Model with name bge-m3@Builtin and type embedding not found"

// F-SET-4a B1: an update of a dataset with chunks to a Builtin ref is the
// fork's availability refusal; the row keeps its model.
func TestUpdateForkDatasetRefusesABuiltinEmbedding(t *testing.T) {
	svc, db := forkUpdateFixture(t, `{}`, 5)
	forkModelWorld(t, db, svc)
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-f").Updates(map[string]any{
		"embd_id": "jina-embeddings-v4@jina-runtime@HuggingFace", "tenant_embd_id": "tm-1"}).Error; err != nil {
		t.Fatal(err)
	}
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"embd_id":"bge-m3@Builtin"}`, `{}`)}})
	_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{"embedding_model":"bge-m3@Builtin"}`))
	if r := routeError(t, err); r.Code != common.CodeDataError || r.Message != builtinRefusal {
		t.Fatalf("answer %d %q, want 102 %q", r.Code, r.Message, builtinRefusal)
	}
	if kb := kbRow(t, db, "kb-f"); kb.EmbdID != "jina-embeddings-v4@jina-runtime@HuggingFace" || kb.TenantEmbdID == nil || *kb.TenantEmbdID != "tm-1" {
		t.Fatalf("knowledgebase model = %q %v; want it unchanged", kb.EmbdID, kb.TenantEmbdID)
	}
}

// F-SET-4a B7: the ref without an instance falls back to the provider's only
// active instance, as the fork; update stores the same tenant model id (the
// model change on a dataset with chunks passes the faked check, F-SET-4 v2).
func TestUpdateForkDatasetResolvesTheInstanceFallback(t *testing.T) {
	svc, db, _, _ := checkWorld(t, 5)
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"embd_id":"jina-embeddings-v4@HuggingFace"}`, `{}`)}})
	if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{"embedding_model":"jina-embeddings-v4@HuggingFace"}`)); err != nil {
		t.Fatalf("UpdateForkDataset = %v", err)
	}
	if kb := kbRow(t, db, "kb-f"); kb.EmbdID != "jina-embeddings-v4@HuggingFace" || kb.TenantEmbdID == nil || *kb.TenantEmbdID != "tm-1" {
		t.Fatalf("knowledgebase model = %q %v; want the ref and tm-1", kb.EmbdID, kb.TenantEmbdID)
	}
}

// F-SET-4a B2/B7 on create: a Builtin ref is refused before any row; the
// fallback ref stores the resolved tenant model id (r2 amendment 1, option b).
func TestCreateForkDatasetEmbeddingRefs(t *testing.T) {
	svc, db := forkCreateService(t)
	forkModelWorld(t, db, svc)
	before := countRows(t, db, &entity.Knowledgebase{})
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{createAnswer(t, `{"name":"ds-b","embd_id":"bge-m3@Builtin"}`, `{}`)}})
	contentType := "application/json"
	_, err := svc.CreateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "tenant-1", &contentType, []byte(`{"name":"ds-b","embedding_model":"bge-m3@Builtin"}`))
	if r := routeError(t, err); r.Code != common.CodeDataError || r.Message != builtinRefusal {
		t.Fatalf("answer %d %q, want 102 %q", r.Code, r.Message, builtinRefusal)
	}
	if countRows(t, db, &entity.Knowledgebase{}) != before {
		t.Fatal("a refused create wrote a dataset")
	}
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{createAnswer(t, `{"name":"ds-f","embd_id":"jina-embeddings-v4@HuggingFace"}`, `{}`)}})
	result, err := svc.CreateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "tenant-1", &contentType, []byte(`{"name":"ds-f","embedding_model":"jina-embeddings-v4@HuggingFace"}`))
	if err != nil {
		t.Fatalf("CreateForkDataset = %v", err)
	}
	if kb := kbRow(t, db, result["id"].(string)); kb.TenantEmbdID == nil || *kb.TenantEmbdID != "tm-1" {
		t.Fatalf("tenant_embd_id = %v, want tm-1", kb.TenantEmbdID)
	}
}

// Without the sidecar's catalog the fork routes refuse an embedding change by name.
func TestUpdateForkDatasetEmbeddingWithoutForkModels(t *testing.T) {
	svc, _ := forkUpdateFixture(t, `{}`, 5)
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"embd_id":"bge-m3@Builtin"}`, `{}`)}})
	_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{"embedding_model":"bge-m3@Builtin"}`))
	if r := routeError(t, err); r.Code != common.CodeDataError || r.Message != refusalForkModels {
		t.Fatalf("answer %d %q", r.Code, r.Message)
	}
}
