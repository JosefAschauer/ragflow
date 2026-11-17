package main

import (
	"errors"
	"go/ast"
	"go/parser"
	"go/token"
	"net/url"
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
)

// TestEnrichmentVerdictStepsAreWired pins unit 4's --migrate step and start
// check (design §7.4, F15): main calls the migration in the migrate branch and
// the check after the fork-mode check; the check refuses only an ingestor
// while a legacy verdict remains, and the migration clears it.
func TestEnrichmentVerdictStepsAreWired(t *testing.T) {
	file, err := parser.ParseFile(token.NewFileSet(), "ragflow_server.go", nil, 0)
	if err != nil {
		t.Fatal(err)
	}
	called := map[string]bool{}
	for _, decl := range file.Decls {
		if fn, ok := decl.(*ast.FuncDecl); ok && fn.Recv == nil && fn.Name.Name == "main" {
			ast.Inspect(fn.Body, func(n ast.Node) bool {
				if call, ok := n.(*ast.CallExpr); ok {
					if id, ok := call.Fun.(*ast.Ident); ok {
						called[id.Name] = true
					}
				}
				return true
			})
		}
	}
	if !called["migrateEnrichmentVerdicts"] || !called["checkEnrichmentVerdicts"] {
		t.Fatalf("main calls %v; want migrateEnrichmentVerdicts and checkEnrichmentVerdicts", called)
	}

	db, err := gorm.Open(sqlite.Open("file:"+url.QueryEscape(t.Name())+"?mode=memory&cache=shared"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.Task{}); err != nil {
		t.Fatal(err)
	}
	legacy := `{"generation":"g","settings_generation":0,"expected_version":"7","vlm_model":"","vision_for_doc":false,"published":true,"cause":"exhausted"}`
	if err := db.Create(&entity.Task{ID: "row", DocID: "doc", TaskType: forkrun.EnrichmentTaskType, Progress: -1, ChunkIDs: &legacy}).Error; err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	if err := checkEnrichmentVerdicts(t.Context(), common.ServerTypeIngestion); !errors.Is(err, forkrun.ErrLegacyEnrichmentVerdicts) {
		t.Fatalf("ingestor start: %v; want refused", err)
	}
	if err := checkEnrichmentVerdicts(t.Context(), common.ServerTypeAPI); err != nil {
		t.Fatalf("api start: %v; want no check", err)
	}
	if err := migrateEnrichmentVerdicts(t.Context()); err != nil {
		t.Fatal(err)
	}
	if err := checkEnrichmentVerdicts(t.Context(), common.ServerTypeIngestion); err != nil {
		t.Fatalf("after the migration: %v", err)
	}
}
