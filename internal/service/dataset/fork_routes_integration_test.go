//go:build integration

package dataset

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/forksettings"
	"ragflow/internal/forksettings/validate"

	"gorm.io/gorm"
)

// useRealValidator installs the real validator pool of the lab runtime (as
// internal/forksettings/validate's integration test runs it): environment
// FORK_VALIDATE_PYTHON and FORK_VALIDATE_SIDECAR, in a container with the
// ingestor's read-only mounts.
func useRealValidator(t *testing.T) {
	t.Helper()
	python, sidecar := os.Getenv("FORK_VALIDATE_PYTHON"), os.Getenv("FORK_VALIDATE_SIDECAR")
	if python == "" || sidecar == "" {
		t.Skip("FORK_VALIDATE_PYTHON and FORK_VALIDATE_SIDECAR name the lab runtime")
	}
	pool, err := validate.NewPool(worker.Config{Executable: python, Args: []string{"-B", filepath.Join(sidecar, "canonical_validate.py")},
		Env: []string{"PATH=/usr/bin:/bin"}, Dir: sidecar, Workers: 1, StartupBudget: 120 * time.Second,
		MaxRSSBytes: 1 << 30, RSSInterval: 100 * time.Millisecond, StopGrace: 5 * time.Second,
		RestartBackoff: time.Second, MaxRestartBackoff: 10 * time.Second})
	if err != nil {
		t.Fatal(err)
	}
	pool.Start()
	t.Cleanup(pool.Stop)
	useForkValidator(t, validate.Bounded{Client: validate.New(pool), Timeout: 150 * time.Second})
}

// TestIntegrationForkDatasetRoutesWithTheRealValidator runs the create and
// update routes on the fork's own dumps: the full ParserConfig dump (nested
// model defaults) through the create block and create_with_name, top-level
// ext, parser_config.ext flattened on update, the strict-type message (101)
// and the echoed fork id of the stored Go id as no change.
func TestIntegrationForkDatasetRoutesWithTheRealValidator(t *testing.T) {
	useRealValidator(t)
	svc, db := forkCreateService(t)
	contentType := "application/json"

	_, err := svc.CreateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "tenant-1", &contentType, []byte(`{"name":"x","parser_config":{"chunk_token_num":512.0}}`))
	if r := routeError(t, err); r.Code != 101 || r.Message !=
		"Field: <parser_config.chunk_token_num> - Message: <Input should be a valid integer> - Value: <512.0>" {
		t.Fatalf("strict float = %+v", r)
	}
	if countRows(t, db, &entity.Knowledgebase{}) != 0 {
		t.Fatal("a refused create wrote")
	}

	result, err := svc.CreateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "tenant-1", &contentType, []byte(
		`{"name":"int-ds","chunk_method":"naive","parser_config":{"chunk_token_num":512,"raptor":{"use_raptor":true},"ext":{"toc_extraction":true}},"ext":{"description":"from ext"}}`))
	if err != nil {
		t.Fatalf("create = %v", err)
	}
	kbID := result["id"].(string)
	stored, _ := forksettings.DecodeConfig([]byte(forkProfileText(t, kbID)))
	raptor, _ := stored["raptor"].(map[string]any)
	if stored["chunk_token_num"].(interface{ String() string }).String() != "512" || raptor["use_raptor"] != true ||
		stored["toc_extraction"] != true || stored["ext"] != nil || stored["llm_id"] != "llm-default" || stored["layout_recognize"] == nil {
		t.Fatalf("profile config = %v", stored)
	}
	if kb := kbRow(t, db, kbID); kb.ParserID != "general" || kb.Description == nil || *kb.Description != "from ext" {
		t.Fatalf("knowledgebase = %+v", kb)
	}

	if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), kbID, "tenant-1", &contentType, []byte(
		`{"chunk_method":"naive","parser_config":{"chunk_token_num":256,"ext":{"image_context_size":3}}}`)); err != nil {
		t.Fatalf("update = %v", err)
	}
	// parser_config.ext is flattened into the top level (raptor keeps the
	// model's own raptor.ext, as the fork stores it).
	text := forkProfileText(t, kbID)
	updated, _ := forksettings.DecodeConfig([]byte(text))
	if !strings.Contains(text, `"chunk_token_num":256`) || !strings.Contains(text, `"image_context_size":3`) || updated["ext"] != nil ||
		!strings.Contains(text, `"toc_extraction":true`) {
		t.Fatalf("updated config = %s", text)
	}
	if kb := kbRow(t, db, kbID); kb.ParserID != "general" {
		t.Fatalf("the echoed naive changed the parser to %q", kb.ParserID)
	}
}

// forkSettingsFixtureConfig is the stored fork config of a web fixture
// dataset (the detail the Jest goldens are rendered from).
func forkSettingsFixtureConfig(t *testing.T, name string) string {
	t.Helper()
	text, err := os.ReadFile(filepath.Join("..", "..", "..", "web", "src", "pages", "dataset", "setting", "fork-profile", "__tests__",
		"fixtures", name))
	if err != nil {
		t.Fatal(err)
	}
	var detail struct {
		ForkParserConfig json.RawMessage `json:"fork_parser_config"`
	}
	if err := json.Unmarshal(text, &detail); err != nil {
		t.Fatal(err)
	}
	return string(detail.ForkParserConfig)
}

// forkSettingsGoldenWorld gives tenant-1 the lab's jina-v4 tenant model
// (HuggingFace, instance jina-runtime, embedding + vision_retrieval) and the
// fork's model resolution over it.
func forkSettingsGoldenWorld(t *testing.T, db *gorm.DB, svc *DatasetService) {
	t.Helper()
	if err := db.AutoMigrate(&entity.TenantLLM{}); err != nil {
		t.Fatal(err)
	}
	for _, row := range []any{
		&entity.TenantModelProvider{ID: "prov-hf", TenantID: "tenant-1", UserID: "tenant-1", ProviderName: "HuggingFace"},
		&entity.TenantModelInstance{ID: "inst-rt", ProviderID: "prov-hf", InstanceName: "jina-runtime", Status: "active",
			Extra: `{"base_url": "http://model-egress:18080"}`},
		&entity.TenantModel{ID: "tm-jina", ProviderID: "prov-hf", InstanceID: "inst-rt", ModelName: "jinaai/jina-embeddings-v4",
			ModelType: int(entity.ModelTypeEmbedding | entity.ModelTypeVisionRetrieval), Status: "active"},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	svc.SetForkModels(route.DBStore{DB: db}, factories{"HuggingFace": true})
}

// TestIntegrationForkSettingsGoldensWithTheRealValidator runs the web's
// request bodies (D24 slice A goldens) through the fork's request models: the
// unchanged vision save and the vision-off save that switches to book are
// admitted onto their fixture datasets (which, as 26 of the 27 lab datasets,
// store no vision_adaptive_scope), the create golden creates a book dataset;
// parser_config.ext is flattened into the stored config.
func TestIntegrationForkSettingsGoldensWithTheRealValidator(t *testing.T) {
	useRealValidator(t)
	previous := forkVisionModelID
	t.Cleanup(func() { forkVisionModelID = previous })
	forkVisionModelID = func(_ context.Context, _, _ string) (string, error) { return "tm-jina", nil }
	contentType := "application/json"
	const embedding = "jinaai/jina-embeddings-v4@jina-runtime@HuggingFace"

	for _, c := range []struct {
		golden, fixture, parserID string
		check                     func(stored map[string]any) bool
	}{
		{"fork_settings_update_vision.json", "detail-vision.json", "general", func(stored map[string]any) bool {
			return stored["enable_vision_rag"] == true && stored["vision_quantization"] == "int8" &&
				stored["vision_retrieval_id"] == "jinaai/jina-embeddings-v4@jina-runtime@HuggingFace"
		}},
		{"fork_settings_update_book.json", "detail-book.json", "book", func(stored map[string]any) bool {
			return stored["enable_vision_rag"] == false && stored["vision_retrieval_id"] == nil
		}},
	} {
		t.Run(c.golden, func(t *testing.T) {
			const id = "5f0c3a2e9b1d4c7a8e6f1a2b3c4d5e6f"
			db := setupDatasetUpdateTestDB(t)
			pushServiceDB(t, db)
			insertDatasetUpdateKB(t, id, "tenant-1", "Fork")
			if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", id).Updates(map[string]any{
				"parser_id": "general", "embd_id": embedding, "tenant_embd_id": "tm-jina"}).Error; err != nil {
				t.Fatal(err)
			}
			if err := db.Create(&entity.ForkDatasetProfile{KbID: id, Profile: entity.ForkProfileV1}).Error; err != nil {
				t.Fatal(err)
			}
			if err := db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?",
				forkSettingsFixtureConfig(t, c.fixture), id).Error; err != nil {
				t.Fatal(err)
			}
			svc := testDatasetUpdateService(t)
			svc.docEngine = qdrantTypedDocEngine{}
			forkmodetest.On(t)
			forkSettingsGoldenWorld(t, db, svc)
			installVisionFakes(t)
			if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), id, "tenant-1", &contentType, readForkSettingsGolden(t, c.golden)); err != nil {
				t.Fatalf("update = %v", err)
			}
			text := forkProfileText(t, id)
			stored, _ := forksettings.DecodeConfig([]byte(text))
			if stored["ext"] != nil || stored["vision_adaptive_scope"] != false || !c.check(stored) {
				t.Fatalf("stored config = %s", text)
			}
			if kb := kbRow(t, db, id); kb.ParserID != c.parserID {
				t.Fatalf("parser_id = %q, want %q", kb.ParserID, c.parserID)
			}
			t.Logf("stored config: %s", text)
		})
	}

	t.Run("fork_settings_create.json", func(t *testing.T) {
		svc, db := forkCreateService(t)
		forkSettingsGoldenWorld(t, db, svc)
		result, err := svc.CreateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "tenant-1", &contentType, readForkSettingsGolden(t, "fork_settings_create.json"))
		if err != nil {
			t.Fatalf("create = %v", err)
		}
		if kb := kbRow(t, db, result["id"].(string)); kb.ParserID != "book" || kb.Name != "New manuals" || kb.EmbdID != embedding {
			t.Fatalf("knowledgebase = %+v", kb)
		}
		forkProfileText(t, result["id"].(string))
	})
}
