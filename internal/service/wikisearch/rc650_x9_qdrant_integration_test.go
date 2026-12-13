//go:build integration

package wikisearch

import (
	"context"
	"os"
	"regexp"
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
)

// RC-650 X9 P9.3 on the lab's qdrant-go (rc650_x9_cell_table.md, X9P93w): wiki
// search of a fork-profile dataset must not reach the compile collection,
// because the production wiring builds the service on the router
// (engine.Get()), never on the compile-store view. The page row is written
// through the router before the profile row exists (the upstream surface).
// Endpoint and run id come from the runner (U7IT_QDRANT_URL, U7IT_RUN); never
// localhost:6333, which is production's Qdrant. The pin swaps process globals
// (fork mode, the engine): no t.Parallel.

var x9RunPattern = regexp.MustCompile(`^[a-z0-9]{8,24}$`)

// X9P93w: the router-built service answers an empty result with a nil error,
// and a filter-only search finds the planted page through the view and
// nothing through the router.
func TestRC650X9P93w_WikiSearchDoesNotReachTheForkCompileCollection(t *testing.T) {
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
	t.Cleanup(forkmode.Set(true))
	router, err := engine.NewQdrantEngineForIntegration(endpoint, func() *gorm.DB { return db })
	if err != nil {
		t.Fatal(err)
	}

	const kb = "x9p93w"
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
	page := map[string]interface{}{
		"id": "x9p93w-page", "doc_id": kb, "type_kwd": "wiki_page", "compile_kwd": "wiki", "available_int": 1,
		"slug_kwd": "entity/zebra", "content_with_weight": "zebra crossing page body", "content_ltks": "zebra crossing page body",
		"title_tks": "zebra", "docnm_kwd": "zebra", "q_2_vec": []float64{1, 0.5},
	}
	if _, err := router.InsertChunks(ctx, []map[string]interface{}{page}, base, kb, "English"); err != nil {
		t.Fatalf("plant page: %v", err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: kb, Profile: "fork", ParserConfig: entity.JSONMap{}}).Error; err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { db.Delete(&entity.ForkDatasetProfile{}, "kb_id = ?", kb) })
	t.Cleanup(engine.InstallForIntegration(router))

	got, err := NewEngineService(engine.Get()).QueryPages(ctx, tenant, []string{kb}, "zebra", "", 5)
	if err != nil || len(got.Chunks) != 0 {
		t.Errorf("QueryPages(router) = %d chunks, %v; want an empty result and a nil error", len(got.Chunks), err)
	}
	// QueryPages sends a text match over fields the qdrant stores do not serve,
	// so its empty answer alone cannot tell the router from the view: the same
	// filter without the text match is asked of the router (nothing) and of the
	// view (the planted page, the control that proves the plant is findable).
	probe := func(de engine.DocEngine) (int, error) {
		res, err := de.Search(ctx, &types.SearchRequest{
			IndexNames: []string{tenantIndexName(tenant)}, KbIDs: []string{kb}, Limit: 5,
			SelectFields: []string{"id", "kb_id"},
			Filter:       map[string]interface{}{"type_kwd": compileKWDWikiPage, "available_int": 1},
		})
		if err != nil || res == nil {
			return 0, err
		}
		return len(res.Chunks), nil
	}
	if n, err := probe(engine.Get()); n != 0 {
		t.Errorf("router search found %d wiki rows (%v) on a fork dataset; want none", n, err)
	}
	if n, err := probe(engine.CompileStore(router)); err != nil || n != 1 {
		t.Errorf("view search found %d wiki rows (%v); want the planted page (the plant is findable)", n, err)
	}
}
