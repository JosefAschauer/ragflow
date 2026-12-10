package document

import (
	"go/ast"
	"go/parser"
	"go/token"
	"testing"
)

// The two pins below guard calls into edition seams whose community bodies
// are no-ops (stub.go and datasetversion's stub.go, both upstream's), so no
// behaviour of this build can observe them. They read the source, as
// TestIngestUsesDocumentWriteSeam does.

// funcDecl parses file and returns the body of the function or method name.
func funcDecl(t *testing.T, file, name string) *ast.FuncDecl {
	t.Helper()
	parsed, err := parser.ParseFile(token.NewFileSet(), file, nil, 0)
	if err != nil {
		t.Fatalf("parse %s: %v", file, err)
	}
	for _, decl := range parsed.Decls {
		if fn, ok := decl.(*ast.FuncDecl); ok && fn.Name.Name == name {
			return fn
		}
	}
	t.Fatalf("%s not found in %s", name, file)
	return nil
}

// calleeName is the called function's name: f for f(...), Sel for x.Sel(...).
func calleeName(call *ast.CallExpr) string {
	switch fun := call.Fun.(type) {
	case *ast.Ident:
		return fun.Name
	case *ast.SelectorExpr:
		return fun.Sel.Name
	}
	return ""
}

// callPositions lists the positions of the calls to name inside node.
func callPositions(node ast.Node, name string) []token.Pos {
	var out []token.Pos
	ast.Inspect(node, func(n ast.Node) bool {
		if call, ok := n.(*ast.CallExpr); ok && calleeName(call) == name {
			out = append(out, call.Pos())
		}
		return true
	})
	return out
}

// TestClearParseResultsCleansThePreviewOnceAfterTheCounters pins PLAN C21 (Q6):
// the clear path calls cleanupPreviewArtifacts exactly once, after
// clearDocumentAndKBCountersForRerun released the counters.
func TestClearParseResultsCleansThePreviewOnceAfterTheCounters(t *testing.T) {
	fn := funcDecl(t, "document_parse.go", "clearParseResults")
	cleanups := callPositions(fn.Body, "cleanupPreviewArtifacts")
	counters := callPositions(fn.Body, "clearDocumentAndKBCountersForRerun")
	if len(cleanups) != 1 || len(counters) != 1 {
		t.Fatalf("cleanupPreviewArtifacts calls %d, counter releases %d; want one of each", len(cleanups), len(counters))
	}
	if cleanups[0] < counters[0] {
		t.Fatal("cleanupPreviewArtifacts runs before the counters are released")
	}
}

// TestSyncInsertRecordsAnUploadVersionOnAdded pins the sync insert's version
// record (res_G2b.md sync_document.go hunk 3, item E): insertSyncDocument
// records an upload version and flushes its states inside
// `if result.Action == service.DocumentActionAdded`, so an attempt whose
// commit was skipped records nothing.
func TestSyncInsertRecordsAnUploadVersionOnAdded(t *testing.T) {
	fn := funcDecl(t, "sync_document.go", "insertSyncDocument")
	var guarded []*ast.IfStmt
	ast.Inspect(fn.Body, func(n ast.Node) bool {
		stmt, ok := n.(*ast.IfStmt)
		if !ok {
			return true
		}
		cond, ok := stmt.Cond.(*ast.BinaryExpr)
		if !ok || cond.Op != token.EQL {
			return true
		}
		x, xok := cond.X.(*ast.SelectorExpr)
		y, yok := cond.Y.(*ast.SelectorExpr)
		if xok && yok && x.Sel.Name == "Action" && y.Sel.Name == "DocumentActionAdded" {
			guarded = append(guarded, stmt)
		}
		return true
	})
	if len(guarded) != 1 {
		t.Fatalf("`if result.Action == service.DocumentActionAdded` blocks %d, want one", len(guarded))
	}
	body := guarded[0].Body
	if len(callPositions(body, "RecordContentVersionChangesOwnTx")) != 1 || len(callPositions(body, "FlushStates")) != 1 {
		t.Fatal("the Added branch must record the upload version and flush its states once")
	}
	if all := callPositions(fn.Body, "RecordContentVersionChangesOwnTx"); len(all) != 1 {
		t.Fatalf("insertSyncDocument records %d versions, want only the Added one", len(all))
	}
	kind := false
	ast.Inspect(body, func(n ast.Node) bool {
		if sel, ok := n.(*ast.SelectorExpr); ok && sel.Sel.Name == "DatasetVersionKindUpload" {
			kind = true
		}
		return true
	})
	if !kind {
		t.Fatal("the Added branch must record an upload version")
	}
}
