package main

import (
	"go/ast"
	"go/parser"
	"go/token"
	"testing"
)

// main decides the fork mode before the database opens and runs the
// fork-profile startup check right after it (fork predicate design D1, D2).
// main itself cannot run in a unit test (it opens the configured database
// and services), so this pin reads its body: each call is present once, in
// that order, and checkForkMode's error stops the start.
func TestMainWiresForkModeAroundInitDB(t *testing.T) {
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
	checkHandled := false
	ast.Inspect(mainFn.Body, func(n ast.Node) bool {
		switch node := n.(type) {
		case *ast.CallExpr:
			switch fun := node.Fun.(type) {
			case *ast.Ident:
				positions[fun.Name] = append(positions[fun.Name], node.Pos())
			case *ast.SelectorExpr:
				if pkg, ok := fun.X.(*ast.Ident); ok {
					name := pkg.Name + "." + fun.Sel.Name
					positions[name] = append(positions[name], node.Pos())
				}
			}
		case *ast.IfStmt:
			// if err = checkForkMode(...); err != nil { common.Fatal(...) }
			if assign, ok := node.Init.(*ast.AssignStmt); ok && len(assign.Rhs) == 1 {
				if call, ok := assign.Rhs[0].(*ast.CallExpr); ok {
					if id, ok := call.Fun.(*ast.Ident); ok && id.Name == "checkForkMode" {
						for _, stmt := range node.Body.List {
							if expr, ok := stmt.(*ast.ExprStmt); ok {
								if fatal, ok := expr.X.(*ast.CallExpr); ok {
									if sel, ok := fatal.Fun.(*ast.SelectorExpr); ok && sel.Sel.Name == "Fatal" {
										checkHandled = true
									}
								}
							}
						}
					}
				}
			}
		}
		return true
	})
	order := []string{"initForkMode", "dao.InitDB", "checkForkMode"}
	var previous token.Pos
	for _, name := range order {
		if len(positions[name]) != 1 {
			t.Fatalf("main calls %s %d times; want once", name, len(positions[name]))
		}
		if positions[name][0] < previous {
			t.Fatalf("main calls %s out of order; want %v", name, order)
		}
		previous = positions[name][0]
	}
	if !checkHandled {
		t.Fatal("main does not stop the start (common.Fatal) when checkForkMode fails")
	}
}
