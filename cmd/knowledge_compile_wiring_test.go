package main

import (
	"go/ast"
	"go/parser"
	"go/token"
	"testing"
)

// main installs the process-wide knowledge_compile publisher exactly once, as
// a plain statement of its own body (not deferred, conditional or inside a
// closure), on dao.DB and engine.GetMessageQueueEngine(), after the database
// and the message queue are initialized and before the servers start and any
// mode runs. Every process that changes documents then publishes its lifecycle
// events on the real database (the ingestor later replaces it with its
// provisioned scheduler). main cannot run in a unit test, so this pin reads its
// body, as TestMainWiresForkModeAroundInitDB does.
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
	selector := func(expr ast.Expr) string {
		if sel, ok := expr.(*ast.SelectorExpr); ok {
			if pkg, ok := sel.X.(*ast.Ident); ok {
				return pkg.Name + "." + sel.Sel.Name
			}
		}
		return ""
	}

	// Every call anywhere in main, for the order checks.
	positions := map[string][]token.Pos{}
	ast.Inspect(mainFn.Body, func(n ast.Node) bool {
		if call, ok := n.(*ast.CallExpr); ok {
			if name := selector(call.Fun); name != "" {
				positions[name] = append(positions[name], call.Pos())
			}
		}
		return true
	})
	if n := len(positions["knowledge_compile.InitializePublisher"]); n != 1 {
		t.Fatalf("knowledge_compile.InitializePublisher appears %d times in main, want 1", n)
	}

	// The one call is a top-level statement of main with the server's handles.
	var install *ast.CallExpr
	for _, stmt := range mainFn.Body.List {
		if expr, ok := stmt.(*ast.ExprStmt); ok {
			if call, ok := expr.X.(*ast.CallExpr); ok && selector(call.Fun) == "knowledge_compile.InitializePublisher" {
				install = call
			}
		}
	}
	if install == nil {
		t.Fatal("knowledge_compile.InitializePublisher is not a plain top-level statement of main")
	}
	if len(install.Args) != 2 || selector(install.Args[0]) != "dao.DB" {
		t.Fatalf("InitializePublisher arguments: want (dao.DB, engine.GetMessageQueueEngine())")
	}
	if call, ok := install.Args[1].(*ast.CallExpr); !ok || selector(call.Fun) != "engine.GetMessageQueueEngine" || len(call.Args) != 0 {
		t.Fatalf("InitializePublisher queue argument: want engine.GetMessageQueueEngine()")
	}

	at := install.Pos()
	for _, before := range []string{"dao.InitDB", "engine.InitMessageQueue"} {
		if p := positions[before]; len(p) != 1 || p[0] > at {
			t.Fatalf("%s must run once before knowledge_compile.InitializePublisher (positions %v, install %v)", before, p, at)
		}
	}
	for _, after := range []string{"server.StartServer", "apipkg.Run", "admin.Run", "ingestorpkg.Run", "syncerpkg.Run"} {
		if p := positions[after]; len(p) != 1 || p[0] < at {
			t.Fatalf("%s must run after knowledge_compile.InitializePublisher (positions %v, install %v)", after, p, at)
		}
	}
}
