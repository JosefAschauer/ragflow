package service

import (
	"context"
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/visioncanonical"
)

// TestForkModelsResolveTheLaneModel pins the ingestor's wiring of the
// enrichment lane's model (S5, cell W1): forkModels.Image2TextConfig is the
// shared resolver's, so a dataset's image2text tenant_model id resolves, and a
// chat-only id is refused.
func TestForkModelsResolveTheLaneModel(t *testing.T) {
	db, err := gorm.Open(sqlite.Open("file:"+t.Name()+"?mode=memory&cache=shared"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.TenantModelProvider{}, &entity.TenantModelInstance{}, &entity.TenantModel{}); err != nil {
		t.Fatal(err)
	}
	const vlm, chat = "62812a38b00c11f1b27127838a5dd4f4", "0123456789abcdef0123456789abcdef"
	rows := []any{
		&entity.TenantModelProvider{ID: "prov1", ProviderName: "OpenRouter", TenantID: "t1"},
		&entity.TenantModelInstance{ID: "inst1", InstanceName: "default", ProviderID: "prov1", Status: "active",
			Extra: `{"base_url":"https://openrouter.example/api/v1"}`},
		&entity.TenantModel{ID: vlm, ModelName: "qwen3-vl", ProviderID: "prov1", InstanceID: "inst1", ModelType: 8, Status: "active", Extra: "{}"},
		&entity.TenantModel{ID: chat, ModelName: "gpt-x", ProviderID: "prov1", InstanceID: "inst1", ModelType: 1, Status: "active", Extra: "{}"},
	}
	for _, row := range rows {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	models := forkModels{chat: forkrun.ChatModelResolver{DB: db}}
	got, err := models.Image2TextConfig(context.Background(), "t1", vlm)
	if err != nil || got.Ref != vlm || got.ModelType != visioncanonical.VLMModelType || got.LLMName != "qwen3-vl" ||
		got.LLMFactory != "OpenRouter" || got.APIBase != "https://openrouter.example/api/v1" {
		t.Fatalf("lane model = %+v, %v", got, err)
	}
	if got, err := models.Image2TextConfig(context.Background(), "t1", chat); err == nil {
		t.Fatalf("a chat-only id resolved as the lane model: %+v", got)
	}
}
