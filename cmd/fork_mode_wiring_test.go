package main

import (
	"go/ast"
	"go/parser"
	"go/token"
	"slices"
	"testing"
)

// parseRunServer returns the body of runServer in ragflow_server.go. runServer
// cannot run in a unit test (it opens the configured database and services),
// so the wiring pins read its body.
func parseRunServer(t *testing.T) *ast.FuncDecl {
	t.Helper()
	file, err := parser.ParseFile(token.NewFileSet(), "ragflow_server.go", nil, 0)
	if err != nil {
		t.Fatal(err)
	}
	for _, decl := range file.Decls {
		if fn, ok := decl.(*ast.FuncDecl); ok && fn.Recv == nil && fn.Name.Name == "runServer" {
			return fn
		}
	}
	t.Fatal("no func runServer in ragflow_server.go")
	return nil
}

// callName names a call's function: "name" for a plain identifier,
// "pkg.Name" for a package selector, "" otherwise.
func callName(call *ast.CallExpr) string {
	switch fun := call.Fun.(type) {
	case *ast.Ident:
		return fun.Name
	case *ast.SelectorExpr:
		if pkg, ok := fun.X.(*ast.Ident); ok {
			return pkg.Name + "." + fun.Sel.Name
		}
	}
	return ""
}

// callPositions records every named call in the body, closures included.
func callPositions(body *ast.BlockStmt) map[string][]token.Pos {
	positions := map[string][]token.Pos{}
	ast.Inspect(body, func(n ast.Node) bool {
		if call, ok := n.(*ast.CallExpr); ok {
			if name := callName(call); name != "" {
				positions[name] = append(positions[name], call.Pos())
			}
		}
		return true
	})
	return positions
}

// mentionsIdent reports whether the expression refers to the identifier.
func mentionsIdent(expr ast.Expr, name string) bool {
	found := false
	ast.Inspect(expr, func(n ast.Node) bool {
		if id, ok := n.(*ast.Ident); ok && id.Name == name {
			found = true
		}
		return !found
	})
	return found
}

// topLevelCalls records the named calls of the body's own statements: an
// expression statement, an assignment, or the Init and Cond of an if. Calls in
// a nested block, a defer, a go statement or a closure are not recorded.
func topLevelCalls(body *ast.BlockStmt) map[string][]token.Pos {
	positions := map[string][]token.Pos{}
	record := func(node ast.Node) {
		if node == nil {
			return
		}
		ast.Inspect(node, func(n ast.Node) bool {
			switch n := n.(type) {
			case *ast.FuncLit:
				return false
			case *ast.CallExpr:
				if name := callName(n); name != "" {
					positions[name] = append(positions[name], n.Pos())
				}
			}
			return true
		})
	}
	for _, stmt := range body.List {
		switch s := stmt.(type) {
		case *ast.ExprStmt, *ast.AssignStmt:
			record(s)
		case *ast.IfStmt:
			record(s.Init)
			record(s.Cond)
		}
	}
	return positions
}

// stmtCall returns the call a statement makes on its own: an expression
// statement's call or a single-value assignment's right side; nil otherwise.
func stmtCall(stmt ast.Stmt) *ast.CallExpr {
	var call *ast.CallExpr
	switch s := stmt.(type) {
	case *ast.AssignStmt:
		if len(s.Rhs) == 1 {
			call, _ = s.Rhs[0].(*ast.CallExpr)
		}
	case *ast.ExprStmt:
		call, _ = s.X.(*ast.CallExpr)
	}
	return call
}

// migrateGuard returns the index in runServer's body of the top-level if
// whose own statements call migration.Migrate, or -1.
func migrateGuard(fn *ast.FuncDecl) int {
	for i, stmt := range fn.Body.List {
		node, ok := stmt.(*ast.IfStmt)
		if !ok {
			continue
		}
		for _, inner := range node.Body.List {
			if call := stmtCall(inner); call != nil && callName(call) == "migration.Migrate" {
				return i
			}
		}
	}
	return -1
}

// returnsNewError reports whether stmt is a return whose last result is a
// call building a new error (errors.New or fmt.Errorf): a bare identifier
// such as err may hold nil there.
func returnsNewError(stmt ast.Stmt) bool {
	ret, ok := stmt.(*ast.ReturnStmt)
	if !ok || len(ret.Results) == 0 {
		return false
	}
	call, ok := ret.Results[len(ret.Results)-1].(*ast.CallExpr)
	return ok && (callName(call) == "errors.New" || callName(call) == "fmt.Errorf")
}

// orOperands flattens an || chain (parentheses included) into its operands.
func orOperands(expr ast.Expr) []ast.Expr {
	if paren, ok := expr.(*ast.ParenExpr); ok {
		return orOperands(paren.X)
	}
	if bin, ok := expr.(*ast.BinaryExpr); ok && bin.Op == token.LOR {
		return append(orOperands(bin.X), orOperands(bin.Y)...)
	}
	return []ast.Expr{expr}
}

// isServerTypeMigrate reports whether expr is
// serverType == common.ServerTypeMigrate (either side).
func isServerTypeMigrate(expr ast.Expr) bool {
	eq, ok := expr.(*ast.BinaryExpr)
	if !ok || eq.Op != token.EQL {
		return false
	}
	match := func(left, right ast.Expr) bool {
		id, ok := left.(*ast.Ident)
		if !ok || id.Name != "serverType" {
			return false
		}
		sel, ok := right.(*ast.SelectorExpr)
		if !ok {
			return false
		}
		pkg, ok := sel.X.(*ast.Ident)
		return ok && pkg.Name == "common" && sel.Sel.Name == "ServerTypeMigrate"
	}
	return match(eq.X, eq.Y) || match(eq.Y, eq.X)
}

// isIdent reports whether expr is the identifier name.
func isIdent(expr ast.Expr, name string) bool {
	id, ok := expr.(*ast.Ident)
	return ok && id.Name == name
}

// runServer decides the fork mode before the database opens, reads whether
// the database needs migration, migrates, and runs the fork-profile startup
// check after it (fork predicate design D1, D2): each call once, in that order,
// each on runServer's own path (Migrate in the body of its top-level guard),
// and checkForkMode's error is returned, so the start stops.
func TestRunServerWiresForkModeAroundInitDB(t *testing.T) {
	fn := parseRunServer(t)
	positions := callPositions(fn.Body)
	topLevel := topLevelCalls(fn.Body)
	order := []string{"initForkMode", "dao.InitDB", "migration.NeedsMigration", "migration.Migrate", "checkForkMode"}
	var previous token.Pos
	for _, name := range order {
		if len(positions[name]) != 1 {
			t.Fatalf("runServer calls %s %d times; want once", name, len(positions[name]))
		}
		if name == "migration.Migrate" {
			if migrateGuard(fn) < 0 {
				t.Fatal("runServer calls migration.Migrate outside the body of a top-level if")
			}
		} else if len(topLevel[name]) != 1 {
			t.Fatalf("runServer calls %s outside its top-level statements", name)
		}
		if positions[name][0] < previous {
			t.Fatalf("runServer calls %s out of order; want %v", name, order)
		}
		previous = positions[name][0]
	}
	// if err = checkForkMode(...); err != nil { return ...err... }, top level.
	for _, stmt := range fn.Body.List {
		node, ok := stmt.(*ast.IfStmt)
		if !ok {
			continue
		}
		assign, ok := node.Init.(*ast.AssignStmt)
		if !ok || len(assign.Rhs) != 1 {
			continue
		}
		if call, ok := assign.Rhs[0].(*ast.CallExpr); !ok || callName(call) != "checkForkMode" {
			continue
		}
		cond, ok := node.Cond.(*ast.BinaryExpr)
		if len(assign.Lhs) != 1 || !isIdent(assign.Lhs[0], "err") || !ok || cond.Op != token.NEQ ||
			!isIdent(cond.X, "err") || !isIdent(cond.Y, "nil") {
			t.Fatal("the checkForkMode statement is not `if err = checkForkMode(...); err != nil`")
		}
		if len(node.Body.List) > 0 {
			if ret, ok := node.Body.List[0].(*ast.ReturnStmt); ok {
				for _, result := range ret.Results {
					if mentionsIdent(result, "err") {
						return
					}
				}
			}
		}
		t.Fatal("runServer does not return checkForkMode's error")
	}
	t.Fatal("no top-level `if err = checkForkMode(...); err != nil` statement in runServer")
}

// --migrate runs migration.Migrate on every call, not only when
// NeedsMigration answers "needed": the top-level if that guards the Migrate
// call has serverType == common.ServerTypeMigrate as an || operand, no
// earlier top-level statement returns for --migrate, and requireMigration,
// the refusal inside the guard, holds for --migrate. Inside the guard the
// first statement is `if !requireMigration { return <error> }` and the second
// is the Migrate call, so no statement between them can skip Migrate. The
// behaviour half is TestSecondMigrateAppliesAPendingLabStep
// (internal/migration).
func TestRunServerMigratesOnEveryMigrateRun(t *testing.T) {
	fn := parseRunServer(t)
	at := migrateGuard(fn)
	if at < 0 {
		t.Fatal("no top-level if statement in runServer guards migration.Migrate")
	}
	guard := fn.Body.List[at].(*ast.IfStmt)
	if !slices.ContainsFunc(orOperands(guard.Cond), isServerTypeMigrate) {
		t.Fatal("the if that guards migration.Migrate has no `serverType == common.ServerTypeMigrate` operand: --migrate would skip Migrate when NeedsMigration says no")
	}
	if len(guard.Body.List) < 2 {
		t.Fatal("the guard of migration.Migrate has fewer than two statements; want the requireMigration refusal, then Migrate")
	}
	refusal, ok := guard.Body.List[0].(*ast.IfStmt)
	notRequired := false
	if ok {
		not, isUnary := refusal.Cond.(*ast.UnaryExpr)
		notRequired = isUnary && not.Op == token.NOT && isIdent(not.X, "requireMigration")
	}
	if !ok || refusal.Init != nil || refusal.Else != nil || !notRequired || len(refusal.Body.List) == 0 || !returnsNewError(refusal.Body.List[0]) {
		t.Fatal("the guard's first statement is not `if !requireMigration { return <error> }`")
	}
	if call := stmtCall(guard.Body.List[1]); call == nil || callName(call) != "migration.Migrate" {
		t.Fatal("the guard's second statement is not the migration.Migrate call: a statement before it can skip Migrate for --migrate")
	}
	requireMigration := false
	for _, stmt := range fn.Body.List[:at] {
		switch s := stmt.(type) {
		case *ast.IfStmt:
			if isServerTypeMigrate(s.Cond) && len(s.Body.List) > 0 {
				if _, ok := s.Body.List[0].(*ast.ReturnStmt); ok {
					t.Fatal("runServer returns for --migrate before the guard of migration.Migrate")
				}
			}
		case *ast.AssignStmt:
			if len(s.Lhs) == 1 && isIdent(s.Lhs[0], "requireMigration") && len(s.Rhs) == 1 {
				requireMigration = slices.ContainsFunc(orOperands(s.Rhs[0]), isServerTypeMigrate)
			}
		}
	}
	if !requireMigration {
		t.Fatal("requireMigration has no `serverType == common.ServerTypeMigrate` operand: --migrate would be refused before Migrate")
	}
}

// Under fork mode the processes run as separate modes (G1-c): runServer
// refuses the standalone process right after it decides the fork mode and
// before the database opens, so a standalone start never auto-migrates a fork
// database. The refusal is a top-level
// `if serverType == common.ServerTypeStandalone && forkmode.Enabled() { return <error> }`
// between initForkMode() and dao.InitDB.
func TestRunServerRefusesStandaloneUnderForkMode(t *testing.T) {
	fn := parseRunServer(t)
	isStandalone := func(expr ast.Expr) bool {
		eq, ok := expr.(*ast.BinaryExpr)
		if !ok || eq.Op != token.EQL || !isIdent(eq.X, "serverType") {
			return false
		}
		sel, ok := eq.Y.(*ast.SelectorExpr)
		return ok && isIdent(sel.X, "common") && sel.Sel.Name == "ServerTypeStandalone"
	}
	isForkModeEnabled := func(expr ast.Expr) bool {
		call, ok := expr.(*ast.CallExpr)
		return ok && len(call.Args) == 0 && callName(call) == "forkmode.Enabled"
	}
	initAt, refuseAt, initDBAt := -1, -1, -1
	for i, stmt := range fn.Body.List {
		single := &ast.BlockStmt{List: []ast.Stmt{stmt}}
		calls := topLevelCalls(single)
		if _, ok := stmt.(*ast.ExprStmt); ok && len(calls["initForkMode"]) == 1 {
			initAt = i
		}
		node, ok := stmt.(*ast.IfStmt)
		if !ok {
			continue
		}
		if len(calls["dao.InitDB"]) == 1 {
			initDBAt = i
		}
		cond, ok := node.Cond.(*ast.BinaryExpr)
		if !ok || cond.Op != token.LAND ||
			!(isStandalone(cond.X) && isForkModeEnabled(cond.Y) || isForkModeEnabled(cond.X) && isStandalone(cond.Y)) {
			continue
		}
		if len(node.Body.List) == 0 {
			t.Fatal("the standalone refusal under fork mode has an empty body")
		}
		if !returnsNewError(node.Body.List[0]) {
			t.Fatal("the standalone refusal under fork mode does not return a new error (errors.New or fmt.Errorf) first")
		}
		refuseAt = i
	}
	if refuseAt < 0 {
		t.Fatal("no top-level `if serverType == common.ServerTypeStandalone && forkmode.Enabled()` refusal in runServer: standalone would auto-migrate a fork database")
	}
	if initAt < 0 || initDBAt < 0 || !(initAt < refuseAt && refuseAt < initDBAt) {
		t.Fatalf("the standalone refusal is statement %d; want it after initForkMode() (%d) and before dao.InitDB (%d)", refuseAt, initAt, initDBAt)
	}
}
