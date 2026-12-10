package handler

import (
	"go/ast"
	"go/parser"
	"go/token"
	"testing"
)

// TestChatCompletionsWithholdsTheForkBodyOnAChannelTurn pins PLAN G1-c at the
// completion handler: a body with channel_context is not the served route's
// request, so neither ChatCompletions call hands it to the service as the
// fork branch's body (the service then refuses a fork-profile dialog by name
// and leaves a plain dialog unchanged). The service is a concrete
// *service.ChatSessionService with no fake seam, so the pin reads the source.
func TestChatCompletionsWithholdsTheForkBodyOnAChannelTurn(t *testing.T) {
	fset := token.NewFileSet()
	parsed, err := parser.ParseFile(fset, "chat_session.go", nil, 0)
	if err != nil {
		t.Fatalf("parse chat_session.go: %v", err)
	}
	var fn *ast.FuncDecl
	for _, decl := range parsed.Decls {
		d, ok := decl.(*ast.FuncDecl)
		if !ok || d.Name.Name != "ChatCompletions" || d.Recv == nil || len(d.Recv.List) != 1 {
			continue
		}
		if star, ok := d.Recv.List[0].Type.(*ast.StarExpr); ok && isShapeIdent(star.X, "ChatSessionHandler") {
			fn = d
		}
	}
	if fn == nil {
		t.Fatal("(*ChatSessionHandler).ChatCompletions not found in chat_session.go")
	}

	withheld := 0
	calls := map[string][]*ast.CallExpr{}
	ast.Inspect(fn.Body, func(n ast.Node) bool {
		switch node := n.(type) {
		case *ast.IfStmt:
			if isChannelContextGuard(node.Cond) && assignsNilForkBody(node.Body) {
				withheld++
			}
		case *ast.CallExpr:
			sel, ok := node.Fun.(*ast.SelectorExpr)
			if !ok || sel.Sel.Name != "ChatCompletions" {
				return true
			}
			if recv, ok := sel.X.(*ast.SelectorExpr); !ok || recv.Sel.Name != "chatSessionService" {
				return true
			}
			// The service's last three arguments are stream, streamChan and
			// forkBody.
			if len(node.Args) >= 3 {
				if id, ok := node.Args[len(node.Args)-3].(*ast.Ident); ok {
					calls[id.Name] = append(calls[id.Name], node)
				}
			}
		}
		return true
	})

	t.Run("a channel turn sets the fork body to nil", func(t *testing.T) {
		if withheld != 1 {
			t.Fatalf("`if req.ChannelContext != nil { forkBody = nil }` found %d times; want once", withheld)
		}
	})
	for _, mode := range []struct{ name, stream string }{{"stream", "true"}, {"non-stream", "false"}} {
		t.Run("the "+mode.name+" call passes the fork body", func(t *testing.T) {
			found := calls[mode.stream]
			if len(found) != 1 {
				t.Fatalf("%s ChatCompletions calls: %d; want one", mode.name, len(found))
			}
			if last := found[0].Args[len(found[0].Args)-1]; !isShapeIdent(last, "forkBody") {
				t.Fatalf("the %s ChatCompletions call passes %T as the fork body; want forkBody, which a channel turn sets to nil",
					mode.name, last)
			}
		})
	}
}

// isChannelContextGuard matches `req.ChannelContext != nil`.
func isChannelContextGuard(cond ast.Expr) bool {
	bin, ok := cond.(*ast.BinaryExpr)
	if !ok || bin.Op != token.NEQ || !isShapeIdent(bin.Y, "nil") {
		return false
	}
	sel, ok := bin.X.(*ast.SelectorExpr)
	return ok && sel.Sel.Name == "ChannelContext" && isShapeIdent(sel.X, "req")
}

// assignsNilForkBody matches a block holding `forkBody = nil`.
func assignsNilForkBody(block *ast.BlockStmt) bool {
	for _, stmt := range block.List {
		assign, ok := stmt.(*ast.AssignStmt)
		if ok && assign.Tok == token.ASSIGN && len(assign.Lhs) == 1 && len(assign.Rhs) == 1 &&
			isShapeIdent(assign.Lhs[0], "forkBody") && isShapeIdent(assign.Rhs[0], "nil") {
			return true
		}
	}
	return false
}

func isShapeIdent(expr ast.Expr, name string) bool {
	id, ok := expr.(*ast.Ident)
	return ok && id.Name == name
}
