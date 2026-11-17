package dataset

import (
	"encoding/json"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/service"

	"gorm.io/gorm"
)

// The upstream create and update goldens (unit 7 G1) are the web's request
// bodies (Jest: the upstream create dialog, the settings save, the list
// rename). Here each is decoded as the route decodes it and run through the
// upstream service on a tenant whose models and pipeline exist: the service
// accepts it and stores what it names. The route's allow-list half is
// internal/handler TestUpstreamGoldensPassTheRoutes.

const (
	goldenPipelineID = "1234567890abcdef1234567890abcdef"
	goldenVersionID  = "fedcba0987654321fedcba0987654321"
)

// seedGoldenModels creates the embedding models the goldens name for
// tenant-1, and the pipeline canvas and version they bind.
func seedGoldenModels(t *testing.T, db *gorm.DB) {
	t.Helper()
	for i, m := range []struct{ provider, instance, model string }{
		{"HuggingFace", "jina-runtime", "jinaai/jina-embeddings-v4"},
		{"Provider", "instance", "embed"},
	} {
		providerID, instanceID := "golden-provider-"+m.provider, "golden-instance-"+m.provider
		rows := []any{
			&entity.TenantModelProvider{ID: providerID, UserID: "tenant-1", TenantID: "tenant-1", ProviderName: m.provider},
			&entity.TenantModelInstance{ID: instanceID, ProviderID: providerID, InstanceName: m.instance, Status: "active", Extra: "{}"},
			&entity.TenantModel{ID: "golden-model-" + string(rune('a'+i)), ProviderID: providerID, InstanceID: instanceID,
				ModelName: m.model, ModelType: int(entity.ModelTypeEmbedding), Status: "active", Extra: "{}"},
		}
		for _, row := range rows {
			if err := db.Create(row).Error; err != nil {
				t.Fatalf("seed model: %v", err)
			}
		}
	}
	seedGapCanvas(t, db, goldenPipelineID)
	seedGapVersion(t, db, goldenPipelineID, goldenVersionID, "GOLDEN", 100)
}

func goldenRequest(t *testing.T, name string, req any) {
	t.Helper()
	if err := json.Unmarshal(readForkSettingsGolden(t, name), req); err != nil {
		t.Fatalf("%s: %v", name, err)
	}
}

func TestUpstreamCreateGoldensAreAccepted(t *testing.T) {
	for name, wantPipeline := range map[string]bool{"upstream_create_builtin.json": false, "upstream_create_pipeline.json": true} {
		t.Run(name, func(t *testing.T) {
			db := setupServiceTestDB(t)
			pushServiceDB(t, db)
			insertCreateDatasetTenant(t, "tenant-1")
			seedGoldenModels(t, db)
			var req service.CreateDatasetRequest
			goldenRequest(t, name, &req)
			result, code, err := testDatasetCreateService(t).CreateDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), &req)
			if err != nil || code != common.CodeSuccess {
				t.Fatalf("CreateDataset(%s) = %d, %v", name, code, err)
			}
			kb := kbRow(t, db, result["id"].(string))
			if kb.Name != "New manuals" || kb.EmbdID == "" {
				t.Fatalf("created %+v", kb)
			}
			if wantPipeline {
				if kb.PipelineID == nil || *kb.PipelineID != goldenPipelineID || kb.PipelineVersionID == nil || *kb.PipelineVersionID != goldenVersionID {
					t.Fatalf("pipeline binding %v / %v; want the golden's", kb.PipelineID, kb.PipelineVersionID)
				}
			} else if kb.ParserID != "general" || kb.PipelineID != nil {
				t.Fatalf("parser %q pipeline %v; want general and none", kb.ParserID, kb.PipelineID)
			}
		})
	}
}

func TestUpstreamUpdateGoldensAreAccepted(t *testing.T) {
	for _, name := range []string{"upstream_update_builtin.json", "upstream_update_pipeline.json", "upstream_rename.json"} {
		t.Run(name, func(t *testing.T) {
			db := setupServiceTestDB(t)
			pushServiceDB(t, db)
			insertCreateDatasetTenant(t, "tenant-1")
			seedGoldenModels(t, db)
			insertDatasetUpdateKB(t, "kb-1", "tenant-1", "Old")
			raw := readForkSettingsGolden(t, name)
			var req service.UpdateDatasetRequest
			goldenRequest(t, name, &req)
			var top map[string]json.RawMessage
			_ = json.Unmarshal(raw, &top)
			_, req.ParserConfigProvided = top["parser_config"]
			svc := testDatasetUpdateService(t)
			svc.docEngine = fakeChatDocEngine{}
			_, code, err := svc.UpdateDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-1", req)
			if err != nil || code != common.CodeSuccess {
				t.Fatalf("UpdateDataset(%s) = %d, %v", name, code, err)
			}
			kb := kbRow(t, db, "kb-1")
			if want := *req.Name; kb.Name != want {
				t.Fatalf("name %q; want %q", kb.Name, want)
			}
		})
	}
}
