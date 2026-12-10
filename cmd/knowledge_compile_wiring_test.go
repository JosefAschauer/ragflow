package main

import (
	"go/ast"
	"testing"
)

// runServer installs the process-wide knowledge_compile publisher exactly
// once, as a plain statement of its own body (not deferred, conditional or
// inside a closure), on dao.DB and engine.GetMessageQueueEngine(), after the
// top-level dao.InitDB and engine.InitMessageQueue calls and before
// server.StartServer and the serving-mode runners (standaloneRun, admin.Run,
// apipkg.Run, ingestor.Run, syncer.Run, chatterpkg.Run). Every process that changes documents then publishes its
// lifecycle events on the real database (the ingestor later replaces it with
// its provisioned scheduler). runServer cannot run in a unit test, so this pin
// reads its body, as TestRunServerWiresForkModeAroundInitDB does.
func TestRunServerInstallsKnowledgeCompilePublisherAfterQueue(t *testing.T) {
	fn := parseRunServer(t)
	positions := callPositions(fn.Body)
	if n := len(positions["knowledge_compile.InitializePublisher"]); n != 1 {
		t.Fatalf("knowledge_compile.InitializePublisher appears %d times in runServer, want 1", n)
	}
	selector := func(expr ast.Expr) string {
		if sel, ok := expr.(*ast.SelectorExpr); ok {
			if pkg, ok := sel.X.(*ast.Ident); ok {
				return pkg.Name + "." + sel.Sel.Name
			}
		}
		return ""
	}

	// The one call is a top-level statement of runServer with the server's handles.
	var install *ast.CallExpr
	for _, stmt := range fn.Body.List {
		if expr, ok := stmt.(*ast.ExprStmt); ok {
			if call, ok := expr.X.(*ast.CallExpr); ok && callName(call) == "knowledge_compile.InitializePublisher" {
				install = call
			}
		}
	}
	if install == nil {
		t.Fatal("knowledge_compile.InitializePublisher is not a plain top-level statement of runServer")
	}
	if len(install.Args) != 2 || selector(install.Args[0]) != "dao.DB" {
		t.Fatalf("InitializePublisher arguments: want (dao.DB, engine.GetMessageQueueEngine())")
	}
	if call, ok := install.Args[1].(*ast.CallExpr); !ok || callName(call) != "engine.GetMessageQueueEngine" || len(call.Args) != 0 {
		t.Fatalf("InitializePublisher queue argument: want engine.GetMessageQueueEngine()")
	}

	at := install.Pos()
	topLevel := topLevelCalls(fn.Body)
	for _, before := range []string{"dao.InitDB", "engine.InitMessageQueue"} {
		if p := positions[before]; len(p) != 1 || p[0] > at {
			t.Fatalf("%s must run once before knowledge_compile.InitializePublisher (positions %v, install %v)", before, p, at)
		}
		if len(topLevel[before]) != 1 {
			t.Fatalf("%s must run in a top-level statement of runServer, unconditionally before the publisher", before)
		}
	}
	for _, after := range []string{"server.StartServer", "standaloneRun", "admin.Run", "apipkg.Run", "ingestor.Run", "syncer.Run", "chatterpkg.Run"} {
		if p := positions[after]; len(p) != 1 || p[0] < at {
			t.Fatalf("%s must run once after knowledge_compile.InitializePublisher (positions %v, install %v)", after, p, at)
		}
	}
}
