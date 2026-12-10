package tool

import (
	"context"
	"errors"
	"strings"
	"testing"

	"ragflow/internal/agent/runtime"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	modelModule "ragflow/internal/entity/models"
	"ragflow/internal/service/nav"
	"ragflow/internal/service/nlp"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// datasetDB installs an in-memory process-wide database with the dataset and
// fork-profile tables (no rows) for the test's duration.
func datasetDB(t *testing.T) *gorm.DB {
	t.Helper()
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.ForkDatasetProfile{}, &entity.UserTenant{}); err != nil {
		t.Fatal(err)
	}
	// The fork convention: tenant-1's owner is the user tenant-1.
	valid := string(entity.StatusValid)
	if err := db.Create(&entity.UserTenant{ID: "tenant-1-owner", UserID: "tenant-1", TenantID: "tenant-1", Role: "owner",
		InvitedBy: "tenant-1", Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	return db
}

// forkWorld is a database holding one fork-profile dataset of tenant-1 and an
// adapter over it whose model resolver fails the test when reached.
func forkWorld(t *testing.T) (*gorm.DB, *NLPRetrievalAdapter) {
	t.Helper()
	db := datasetDB(t)
	valid := string(entity.StatusValid)
	if err := db.Create(&entity.Knowledgebase{ID: "kb-fork", TenantID: "tenant-1", Name: "fork", EmbdID: "embed@x",
		Permission: string(entity.TenantPermissionMe), CreatedBy: "tenant-1", ParserID: string(entity.ParserTypeNaive),
		ParserConfig: entity.JSONMap{}, Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-fork", Profile: "fork", ParserConfig: entity.JSONMap{}}).Error; err != nil {
		t.Fatal(err)
	}
	refused := func() { t.Fatal("a refused retrieval resolved a model") }
	adapter := NewNLPRetrievalAdapterFromDeps(nil, nil, RetrievalModelConstructors{
		Embedding: func(context.Context, *entity.Knowledgebase) (*modelModule.EmbeddingModel, error) {
			refused()
			return nil, nil
		},
		Chat:   func(context.Context, string, string) (*modelModule.ChatModel, error) { refused(); return nil, nil },
		Rerank: func(context.Context, string, string) (*modelModule.RerankModel, error) { refused(); return nil, nil },
	}, nil)
	return db, adapter
}

// Without the query workers (no fork retrieval installed) the adapter
// refuses a fork-profile dataset by name after the datasets are resolved and
// before any model is resolved (plan q1d3 v4 C1; WP3 P3a).
func TestNLPRetrievalAdapterRefusesForkProfileDatasets(t *testing.T) {
	db, adapter := forkWorld(t)
	ctx := forkCanvasContext(t)
	_, err := adapter.Search(ctx, db, RetrievalRequest{Query: "q", DatasetIDs: []string{"kb-fork"}, TenantID: "tenant-1"})
	if !errors.Is(err, dao.ErrForkRetrieval) {
		t.Fatalf("error %v, want ErrForkRetrieval", err)
	}
	// A nil database (the agentic tools pass none) means the process-wide one.
	if _, err := adapter.Search(ctx, nil, RetrievalRequest{Query: "q", DatasetIDs: []string{"kb-fork"}, TenantID: "tenant-1"}); !errors.Is(err, dao.ErrForkRetrieval) {
		t.Fatalf("nil db: error %v, want ErrForkRetrieval", err)
	}
}

func forkCanvasContext(t *testing.T) context.Context {
	t.Helper()
	state := runtime.NewCanvasState("run-fork", "session-fork")
	state.Sys["tenant_id"] = "tenant-1"
	state.Sys["user_id"] = "tenant-1"
	return runtime.WithState(t.Context(), state)
}

// Every agent tool that retrieves does so through the adapter: without the
// query workers the three agentic search tools and the canvas Retrieval tool
// carry the named refusal, no model is reached.
func TestAgentToolsCarryTheForkRefusal(t *testing.T) {
	_, adapter := forkWorld(t)
	previous := GetRetrievalService()
	SetRetrievalService(adapter)
	t.Cleanup(func() { SetRetrievalService(previous) })
	ctx := forkCanvasContext(t)
	for _, mode := range []string{toolHybridSearch, toolVectorSearch, toolBM25Search} {
		_, err := NewAgenticSearchTool(mode).InvokableRun(ctx, `{"query":"hello","kb_ids":["kb-fork"]}`)
		if err == nil || !strings.Contains(err.Error(), dao.ErrForkRetrieval.Error()) {
			t.Errorf("%s: error %v, want the named refusal", mode, err)
		}
	}
	out, err := NewRetrievalTool().InvokableRun(ctx, `{"query":"hello","kb_ids":["kb-fork"]}`)
	if err == nil || !strings.Contains(err.Error(), dao.ErrForkRetrieval.Error()) || !strings.Contains(out, dao.ErrForkRetrieval.Error()) {
		t.Errorf("Retrieval tool: error %v, output %s; want the named refusal in both", err, out)
	}
}

// unreachableNavService fails the test when any nav read is made: a refused
// navigation must not route (NavService.Search embeds the topic with the
// tenant's model) nor walk clusters.
type unreachableNavService struct{ t *testing.T }

func (unreachableNavService) UpsertDoc(context.Context, nav.UpsertDocInput) error { return nil }
func (unreachableNavService) RemoveDoc(context.Context, string, string, string) error {
	return nil
}
func (u unreachableNavService) Search(context.Context, string, string, string, []float32, []string, int) ([]nav.NavHit, error) {
	u.t.Fatal("a refused navigation searched the nav tree (the search embeds the topic)")
	return nil, nil
}
func (u unreachableNavService) EncodeQueryVector(context.Context, string, string) []float64 {
	u.t.Fatal("a refused navigation embedded the topic")
	return nil
}
func (u unreachableNavService) ListClusters(context.Context, string, string, string, int, int) ([]nav.NavNode, int64, error) {
	u.t.Fatal("a refused navigation walked the clusters")
	return nil, 0, nil
}
func (u unreachableNavService) ListChildren(context.Context, string, string, string, string, int, int) ([]nav.NavNode, int64, error) {
	u.t.Fatal("a refused navigation walked the clusters")
	return nil, 0, nil
}
func (unreachableNavService) SummariesByDocIDs(context.Context, string, string, []string) map[string]string {
	return nil
}

// dataset_navigation_by_tree refuses a fork-profile dataset, by id or by name,
// padded or not (the content recall trims its entries), and a set mixing it
// with a plain dataset, before its nav search (which embeds the topic) and
// before the content recall: no nav read, no model resolution, and the named
// refusal ErrForkNavigation is the tool's error, never upstream's "not found"
// or the cluster walk; a served fork retrieval changes nothing (WP3 P4n).
func TestDatasetNavigationIsRefusedBeforeTheNavSearch(t *testing.T) {
	db, adapter := forkWorld(t)
	addPlainDataset(t, db, "kb-plain")
	adapter.SetForkRetrieval(&recordingForkRetrieval{err: errors.New("the content recall reached the fork retrieval")})
	previous := GetRetrievalService()
	SetRetrievalService(adapter)
	t.Cleanup(func() { SetRetrievalService(previous) })
	previousNav := nav.GetNavService()
	t.Cleanup(func() { nav.SetNavService(previousNav) })
	// The fake fails on any nav read; the service the API wires embeds the
	// topic inside Search, here through an embedder that fails when called.
	for _, ns := range []nav.NavService{unreachableNavService{t: t}, nlp.NewNavService(unreachableEmbedder{t: t})} {
		nav.SetNavService(ns)
		for _, args := range []string{
			`{"topic":"hello","dataset_ids":["kb-fork"]}`,
			`{"topic":"hello","dataset_ids":["FORK"]}`,
			`{"topic":"hello","dataset_ids":[" kb-fork"]}`,
			`{"topic":"hello","dataset_ids":["kb-fork "]}`,
			`{"topic":"hello","dataset_ids":[" FORK"]}`,
			`{"topic":"hello","dataset_ids":["kb-plain","kb-fork"]}`,
			`{"topic":"hello","dataset_ids":["kb-plain","FORK"]}`,
		} {
			out, err := NewDatasetNavigationByTree().InvokableRun(forkCanvasContext(t), args)
			if !errors.Is(err, dao.ErrForkNavigation) || out != "" {
				t.Errorf("%T %s: navigation answered %q, %v; want the named refusal", ns, args, out, err)
			}
		}
	}
}

// An entry resolves by name only when no valid dataset has it as its id, as
// the content recall's retrieval resolves it: navigating a plain dataset whose
// id is a fork dataset's name is not refused.
func TestDatasetNavigationResolvesIDsBeforeNames(t *testing.T) {
	db, _ := forkWorld(t)
	valid := string(entity.StatusValid)
	if err := db.Create(&entity.Knowledgebase{ID: "fork", TenantID: "tenant-1", Name: "plain", EmbdID: "embed@x",
		Permission: string(entity.TenantPermissionMe), CreatedBy: "tenant-1", ParserID: string(entity.ParserTypeNaive),
		ParserConfig: entity.JSONMap{}, Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
	previousNav := nav.GetNavService()
	t.Cleanup(func() { nav.SetNavService(previousNav) })
	nav.SetNavService(&navRoutingFake{hits: []nav.NavHit{{Type: "nav_doc", DocID: "d1"}}})
	out, err := NewDatasetNavigationByTree().InvokableRun(forkCanvasContext(t), `{"topic":"hello","dataset_ids":["fork"]}`)
	if err != nil || !strings.Contains(out, `"d1"`) {
		t.Fatalf("navigation answered %q, %v; want the plain dataset's routed doc", out, err)
	}
}

// unreachableEmbedder fails the test when the topic is embedded.
type unreachableEmbedder struct{ t *testing.T }

func (u unreachableEmbedder) Encode(context.Context, string, []string) ([][]float32, error) {
	u.t.Fatal("a refused navigation embedded the topic")
	return nil, nil
}
