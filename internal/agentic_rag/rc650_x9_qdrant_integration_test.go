//go:build integration

package agentic_rag

import (
	"context"
	"os"
	"regexp"
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
)

// RC-650 X9 P9.3 on the lab's qdrant-go (rc650_x9_cell_table.md, X9P93c): the
// agentic compiled-knowledge probes on a fork-profile dataset must not reach
// the compile collection, because they hold the router (the production
// wiring), never the compile-store view. Compiled rows are written through the
// router before the profile row exists (the upstream surface). Endpoint and
// run id come from the runner (U7IT_QDRANT_URL, U7IT_RUN); never
// localhost:6333, which is production's Qdrant. The pin swaps process globals
// (fork mode, dao.DB, the engine): no t.Parallel.

var x9RunPattern = regexp.MustCompile(`^[a-z0-9]{8,24}$`)

// X9P93c: with a compiled row (compile_kwd) and a claim row planted in the
// fork dataset's compile collection, the router-held probes answer false;
// the same rows are found through the view (the plant is findable).
func TestRC650X9P93c_CompiledProbesDoNotReachTheForkCompileCollection(t *testing.T) {
	endpoint, run := os.Getenv("U7IT_QDRANT_URL"), os.Getenv("U7IT_RUN")
	if endpoint == "" && run == "" {
		t.Skip("U7IT_QDRANT_URL and U7IT_RUN are unset (the lab qdrant-go runner sets them)")
	}
	if !x9RunPattern.MatchString(run) {
		t.Fatalf("refusing run id %q", run)
	}
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	sqlDB.SetMaxOpenConns(1)
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	t.Cleanup(forkmode.Set(true))
	router, err := engine.NewQdrantEngineForIntegration(endpoint, func() *gorm.DB { return db })
	if err != nil {
		t.Fatal(err)
	}

	const kb = "x9p93c"
	tenant := "u7it" + run
	base := "ragflow_" + tenant
	ctx := context.Background()
	valid := string(entity.StatusValid)
	if err := db.Create(&entity.Knowledgebase{ID: kb, TenantID: tenant, Name: kb, EmbdID: "embed@x",
		Permission: string(entity.TenantPermissionMe), CreatedBy: tenant, ParserID: string(entity.ParserTypeNaive),
		ParserConfig: entity.JSONMap{}, Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
	if exists, err := router.ChunkStoreExists(ctx, base, kb); err != nil || exists {
		t.Fatalf("the compile store of %s/%s exists (%v) or the check failed (%v); nothing created", base, kb, exists, err)
	}
	if err := router.CreateChunkStore(ctx, base, kb, 2, "naive", "English"); err != nil {
		t.Fatalf("create store: %v", err)
	}
	// Cleanups run last in, first out: the profile row goes before the drop,
	// which the bounded engine would refuse for a fork dataset.
	t.Cleanup(func() {
		if err := router.DropChunkStore(context.Background(), base, kb); err != nil {
			t.Errorf("drop store %s/%s: %v", base, kb, err)
		}
	})
	rows := []map[string]interface{}{
		{"id": "x9p93c-compiled", "doc_id": kb, "compile_kwd": "wiki", "type_kwd": "wiki_page", "available_int": 0, "q_2_vec": []float64{1, 0.5}},
		{"id": "x9p93c-claim", "doc_id": "x9p93c-d1", "compile_kwd": "claim", "entity_type_kwd": navClaimRowType, "available_int": 0, "q_2_vec": []float64{1, 0.5}},
	}
	if _, err := router.InsertChunks(ctx, rows, base, kb, "English"); err != nil {
		t.Fatalf("plant compiled rows: %v", err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: kb, Profile: "fork", ParserConfig: entity.JSONMap{}}).Error; err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { db.Delete(&entity.ForkDatasetProfile{}, "kb_id = ?", kb) })

	ids := []string{kb}
	t.Cleanup(engine.InstallForIntegration(router))
	if datasetsHaveCompiledKnowledge(ctx, engine.Get(), ids) {
		t.Error("datasetsHaveCompiledKnowledge(router) = true on a fork dataset; want false")
	}
	if datasetsHaveClaims(ctx, ids) {
		t.Error("datasetsHaveClaims(router) = true on a fork dataset; want false")
	}
	// Controls: the planted rows are findable through the compile-store view.
	if !datasetsHaveCompiledKnowledge(ctx, engine.CompileStore(router), ids) {
		t.Error("datasetsHaveCompiledKnowledge(view) = false; the planted compiled row is not findable")
	}
	restore := engine.InstallForIntegration(engine.CompileStore(router))
	claims := datasetsHaveClaims(ctx, ids)
	restore()
	if !claims {
		t.Error("datasetsHaveClaims(view) = false; the planted claim row is not findable")
	}
}
