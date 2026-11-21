package main

import (
	"go/ast"
	"go/parser"
	"go/token"
	"testing"
)

// main installs the process-wide knowledge_compile publisher exactly once,
// after the database and the message queue are initialized and before any
// server mode runs, so every process that changes documents publishes its
// lifecycle events on the real database (the ingestor later replaces it with
// its provisioned scheduler). main cannot run in a unit test, so this pin reads
// its body, as TestMainWiresForkModeAroundInitDB does.
func TestMainInstallsKnowledgeCompilePublisherAfterQueue(t *testing.T) {
	fset := token.NewFileSet()
	file, err := parser.ParseFile(fset, "ragflow_server.go", nil, 0)
	if err != nil {
		t.Fatal(err)
	}
	var mainFn *ast.FuncDecl
	for _, decl := range file.Decls {
		if fn, ok := decl.(*ast.FuncDecl); ok && fn.Recv == nil && fn.Name.Name == "main" {
			mainFn = fn
		}
	}
	if mainFn == nil {
		t.Fatal("no func main in ragflow_server.go")
	}
	positions := map[string][]token.Pos{}
	ast.Inspect(mainFn.Body, func(n ast.Node) bool {
		if call, ok := n.(*ast.CallExpr); ok {
			if sel, ok := call.Fun.(*ast.SelectorExpr); ok {
				if pkg, ok := sel.X.(*ast.Ident); ok {
					name := pkg.Name + "." + sel.Sel.Name
					positions[name] = append(positions[name], call.Pos())
				}
			}
		}
		return true
	})
	install := positions["knowledge_compile.InitializePublisher"]
	if len(install) != 1 {
		t.Fatalf("knowledge_compile.InitializePublisher called %d times in main, want 1", len(install))
	}
	for _, before := range []string{"dao.InitDB", "engine.InitMessageQueue"} {
		if p := positions[before]; len(p) != 1 || p[0] > install[0] {
			t.Fatalf("%s must run once before knowledge_compile.InitializePublisher (positions %v, install %v)", before, p, install)
		}
	}
	for _, after := range []string{"apipkg.Run", "admin.Run", "ingestorpkg.Run", "syncerpkg.Run"} {
		if p := positions[after]; len(p) != 1 || p[0] < install[0] {
			t.Fatalf("%s must run after knowledge_compile.InitializePublisher (positions %v, install %v)", after, p, install)
		}
	}
}
