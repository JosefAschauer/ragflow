// Package retrievaltest builds a fork route shell over a test database for
// the pins of the fork-retrieval entries: fork datasets whose embedding model
// resolves to an endpoint the shell may reach, and a worker that answers
// fixed ranks and records its frames.
package retrievaltest

import (
	"context"
	"encoding/json"
	"sync"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/forkquery"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/forkquery/worker"

	"gorm.io/gorm"
)

// Tenant owns every seeded dataset and model; its owner user is Tenant too
// (the fork convention), so Tenant is the user that can access them.
const (
	Tenant    = "tenant-1"
	Embedding = "tm-embed"
	Rerank    = "tm-rerank"
	endpoint  = "model-stub.invalid"
)

// Dataset is a seeded dataset: fork-profile unless Plain, with its documents.
type Dataset struct {
	ID    string
	Docs  []string
	Plain bool
}

// Worker answers every frame with Ranks (the fork's engine-named ranks
// object) and records the frames.
type Worker struct {
	mu     sync.Mutex
	Ranks  string
	Frames []*route.RetrieveFrame
}

func (w *Worker) Retrieve(_ context.Context, frame *route.RetrieveFrame) (*route.WorkerResult, error) {
	w.mu.Lock()
	defer w.mu.Unlock()
	w.Frames = append(w.Frames, frame)
	return &route.WorkerResult{Type: "result", RequestID: frame.RequestID, OK: true, Ranks: json.RawMessage(w.Ranks)}, nil
}

// Calls is the number of frames the worker answered.
func (w *Worker) Calls() int {
	w.mu.Lock()
	defer w.mu.Unlock()
	return len(w.Frames)
}

type catalog struct{}

func (catalog) MaxTokens(string, string) int { return 8192 }
func (catalog) HasFactory(string) bool       { return false }

// Seed migrates the tables the shell reads into db, seeds the datasets of
// Tenant with their documents and the two models, and answers a shell over db
// whose worker answers ranks.
func Seed(t testing.TB, db *gorm.DB, ranks string, datasets ...Dataset) (*route.Shell, *Worker) {
	t.Helper()
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.ForkDatasetProfile{}, &entity.UserTenant{}, &entity.Tenant{},
		&entity.Document{}, &entity.TenantModel{}, &entity.TenantModelProvider{}, &entity.TenantModelInstance{},
		&entity.TenantLLM{}); err != nil {
		t.Fatal(err)
	}
	create := func(row any) {
		t.Helper()
		if err := db.Create(row).Error; err != nil {
			t.Fatalf("seed %T: %v", row, err)
		}
	}
	valid := string(entity.StatusValid)
	var owners int64
	db.Model(&entity.UserTenant{}).Where("user_id = ? AND tenant_id = ?", Tenant, Tenant).Count(&owners)
	if owners == 0 {
		create(&entity.UserTenant{ID: "retrievaltest-owner", UserID: Tenant, TenantID: Tenant, Role: "owner",
			InvitedBy: Tenant, Status: &valid})
	}
	var tenants int64
	db.Model(&entity.Tenant{}).Where("id = ?", Tenant).Count(&tenants)
	if tenants == 0 {
		create(&entity.Tenant{ID: Tenant, ParserIDs: "naive:General", Status: &valid})
	}
	create(&entity.TenantModelProvider{ID: "prov-1", ProviderName: "Stub", TenantID: Tenant, UserID: Tenant})
	create(&entity.TenantModelInstance{ID: "inst-1", InstanceName: "default", ProviderID: "prov-1", Status: "active",
		Extra: `{"base_url":"http://` + endpoint + `"}`})
	create(&entity.TenantModel{ID: Embedding, ModelName: "embed-model", ProviderID: "prov-1", InstanceID: "inst-1",
		ModelType: int(entity.ModelTypeEmbedding), Status: "active", Extra: "{}"})
	create(&entity.TenantModel{ID: Rerank, ModelName: "rerank-model", ProviderID: "prov-1", InstanceID: "inst-1",
		ModelType: int(entity.ModelTypeRerank), Status: "active", Extra: "{}"})
	embedding := Embedding
	for _, ds := range datasets {
		create(&entity.Knowledgebase{ID: ds.ID, TenantID: Tenant, Name: "kb-" + ds.ID, EmbdID: "embed-model@default@Stub",
			TenantEmbdID: &embedding, Permission: string(entity.TenantPermissionMe), CreatedBy: Tenant,
			ParserID: string(entity.ParserTypeNaive), ParserConfig: entity.JSONMap{}, Status: &valid})
		if !ds.Plain {
			create(&entity.ForkDatasetProfile{KbID: ds.ID, Profile: entity.ForkProfileV1, ParserConfig: entity.JSONMap{}})
		}
		for _, doc := range ds.Docs {
			name := "doc-" + doc
			create(&entity.Document{ID: doc, KbID: ds.ID, ParserID: "naive", ParserConfig: entity.JSONMap{}, Type: "pdf",
				CreatedBy: Tenant, Name: &name})
		}
	}
	w := &Worker{Ranks: ranks}
	return &route.Shell{Store: route.DBStore{DB: db}, Worker: w, Delegations: forkquery.NewRegistry(db), Catalog: catalog{},
		Endpoints: []worker.Endpoint{{Host: endpoint, Port: 80}}}, w
}
