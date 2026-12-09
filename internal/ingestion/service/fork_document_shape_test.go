package service

import (
	"go/ast"
	"go/parser"
	"go/token"
	"testing"
)

// TestForkRunReturnsTheDocumentStateError pins PLAN C17: runForkDocument
// returns docStateUpdater.apply's error, as upstream's defaultRunDocumentTask
// does, before it stages the vision stamp. apply fails only through the parse
// version record, whose community bodies return nothing, so no behaviour of
// this build can observe it; the pin reads the source.
func TestForkRunReturnsTheDocumentStateError(t *testing.T) {
	fset := token.NewFileSet()
	parsed, err := parser.ParseFile(fset, "fork_document.go", nil, 0)
	if err != nil {
		t.Fatalf("parse fork_document.go: %v", err)
	}
	var fn *ast.FuncDecl
	for _, decl := range parsed.Decls {
		if d, ok := decl.(*ast.FuncDecl); ok && d.Name.Name == "runForkDocument" {
			fn = d
		}
	}
	if fn == nil {
		t.Fatal("runForkDocument not found in fork_document.go")
	}
	var applies, stamps []token.Pos
	var checked *ast.IfStmt
	ast.Inspect(fn.Body, func(n ast.Node) bool {
		switch node := n.(type) {
		case *ast.CallExpr:
			if sel, ok := node.Fun.(*ast.SelectorExpr); ok {
				switch sel.Sel.Name {
				case "apply":
					applies = append(applies, node.Pos())
				case "setPendingVisionStamp":
					stamps = append(stamps, node.Pos())
				}
			}
		case *ast.IfStmt:
			if returnsTheApplyError(node) {
				checked = node
			}
		}
		return true
	})
	if len(applies) != 1 || len(stamps) != 1 {
		t.Fatalf("apply calls %d, setPendingVisionStamp calls %d; want one of each", len(applies), len(stamps))
	}
	if checked == nil || checked.Init == nil || checked.Init.Pos() > applies[0] || applies[0] > checked.Init.End() {
		t.Fatal("runForkDocument discards apply's error; want `if err := e.docState.apply(...); err != nil { return err }`")
	}
	if checked.End() > stamps[0] {
		t.Fatal("the vision stamp is staged before apply's error is checked")
	}
}

// returnsTheApplyError matches `if err := <x>.apply(...); err != nil { return err }`.
func returnsTheApplyError(stmt *ast.IfStmt) bool {
	init, ok := stmt.Init.(*ast.AssignStmt)
	if !ok || len(init.Lhs) != 1 || len(init.Rhs) != 1 || !isIdent(init.Lhs[0], "err") {
		return false
	}
	call, ok := init.Rhs[0].(*ast.CallExpr)
	if !ok {
		return false
	}
	if sel, ok := call.Fun.(*ast.SelectorExpr); !ok || sel.Sel.Name != "apply" {
		return false
	}
	cond, ok := stmt.Cond.(*ast.BinaryExpr)
	if !ok || cond.Op != token.NEQ || !isIdent(cond.X, "err") || !isIdent(cond.Y, "nil") {
		return false
	}
	if len(stmt.Body.List) != 1 {
		return false
	}
	ret, ok := stmt.Body.List[0].(*ast.ReturnStmt)
	return ok && len(ret.Results) == 1 && isIdent(ret.Results[0], "err")
}

func isIdent(expr ast.Expr, name string) bool {
	id, ok := expr.(*ast.Ident)
	return ok && id.Name == name
}
