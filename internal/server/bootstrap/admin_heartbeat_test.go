package bootstrap

import (
	"encoding/json"
	"errors"
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"slices"
	"sync"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/server"
	"ragflow/internal/server/local"
)

// heartbeatAdmin starts an admin server that counts the heartbeat reports by
// server type and points the configuration at it.
func heartbeatAdmin(t *testing.T) func(common.ServerType) int {
	t.Helper()
	var mu sync.Mutex
	reports := map[common.ServerType]int{}
	admin := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var message common.BaseMessage
		if r.URL.Path == "/api/v1/admin/reports" && json.NewDecoder(r.Body).Decode(&message) == nil {
			mu.Lock()
			reports[message.ServerType]++
			mu.Unlock()
		}
		fmt.Fprintf(w, `{"code":%d}`, common.CodeLicenseValid)
	}))
	t.Cleanup(admin.Close)
	_, port, err := net.SplitHostPort(admin.Listener.Addr().String())
	if err != nil {
		t.Fatal(err)
	}
	configPath := filepath.Join(t.TempDir(), "service_conf.yaml")
	if err := os.WriteFile(configPath, []byte("{}\n"), 0600); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(server.SaveConfig())
	t.Setenv("RAGFLOW_ADMIN_HOST", "127.0.0.1")
	t.Setenv("RAGFLOW_ADMIN_HTTP_PORT", port)
	if err := server.Init(configPath); err != nil {
		t.Fatal(err)
	}
	local.InitAdminStatus()
	return func(serverType common.ServerType) int {
		mu.Lock()
		defer mu.Unlock()
		return reports[serverType]
	}
}

// The admin heartbeat reports the API, ingestor, syncer and chat-channel
// server with its own type; a host without a local address starts no reporter
// and keeps running.
func TestStartAdminHeartbeatReportsEachServer(t *testing.T) {
	received := heartbeatAdmin(t)
	loopback := func() (string, error) { return "127.0.0.1", nil }
	for _, serverType := range []common.ServerType{
		common.ServerTypeAPI,
		common.ServerTypeIngestion,
		common.ServerTypeFileSyncer,
		common.ServerTypeChatter,
	} {
		t.Run(string(serverType), func(t *testing.T) {
			task := startAdminHeartbeat(serverType, "test-"+string(serverType), 0, 50*time.Millisecond, loopback)
			if task == nil {
				t.Fatal("no heartbeat reporter started")
			}
			defer func() {
				task.Stop()
				task.Wait()
			}()
			deadline := time.Now().Add(5 * time.Second)
			for received(serverType) == 0 && time.Now().Before(deadline) {
				time.Sleep(10 * time.Millisecond)
			}
			if received(serverType) == 0 {
				t.Fatalf("the admin server received no %s report within 5s", serverType)
			}
		})
	}
	t.Run("no local address", func(t *testing.T) {
		defer func() {
			if r := recover(); r != nil {
				t.Fatalf("a failed address lookup stopped the process: %v", r)
			}
		}()
		noAddress := func() (string, error) { return "", errors.New("no ip address") }
		// A server type no other cell reports, so the count is this cell's own.
		if task := startAdminHeartbeat(common.ServerTypeAdmin, "test-no-address", 0, 50*time.Millisecond, noAddress); task != nil {
			task.Stop()
			task.Wait()
			t.Fatal("a heartbeat reporter started without a local address")
		}
		time.Sleep(100 * time.Millisecond)
		if n := received(common.ServerTypeAdmin); n != 0 {
			t.Fatalf("%d reports after a failed address lookup; want none", n)
		}
	})
}

// isCtxDoneReceive reports whether expr is <-ctx.Done().
func isCtxDoneReceive(expr ast.Expr) bool {
	recv, ok := expr.(*ast.UnaryExpr)
	if !ok || recv.Op != token.ARROW {
		return false
	}
	call, ok := recv.X.(*ast.CallExpr)
	if !ok {
		return false
	}
	sel, ok := call.Fun.(*ast.SelectorExpr)
	if !ok || sel.Sel.Name != "Done" {
		return false
	}
	ctx, ok := sel.X.(*ast.Ident)
	return ok && ctx.Name == "ctx"
}

// waitsOnCtxDone reports whether stmt is the bare receive <-ctx.Done() or a
// select with a <-ctx.Done() case.
func waitsOnCtxDone(stmt ast.Stmt) bool {
	switch s := stmt.(type) {
	case *ast.ExprStmt:
		return isCtxDoneReceive(s.X)
	case *ast.SelectStmt:
		for _, clause := range s.Body.List {
			if comm, ok := clause.(*ast.CommClause); ok {
				if recv, ok := comm.Comm.(*ast.ExprStmt); ok && isCtxDoneReceive(recv.X) {
					return true
				}
			}
		}
	}
	return false
}

// isIdentNamed reports whether expr is the identifier name.
func isIdentNamed(expr ast.Expr, name string) bool {
	id, ok := expr.(*ast.Ident)
	return ok && id.Name == name
}

// handleMethod returns the method name of the call handle.Method(), or "".
func handleMethod(expr ast.Expr, handle string) string {
	call, ok := expr.(*ast.CallExpr)
	if !ok || len(call.Args) != 0 {
		return ""
	}
	sel, ok := call.Fun.(*ast.SelectorExpr)
	if !ok {
		return ""
	}
	if id, ok := sel.X.(*ast.Ident); ok && id.Name == handle {
		return sel.Sel.Name
	}
	return ""
}

// deferredRunOrder returns the handle's method calls that the block defers,
// in the order they run at return: defers last in, first out, a deferred
// closure's calls in its own order. A call on the handle that the block makes
// at once (not deferred) fails the test: it would stop the reporter at start.
func deferredRunOrder(t *testing.T, block *ast.BlockStmt, handle string) []string {
	t.Helper()
	var units [][]string
	for _, stmt := range block.List {
		deferred, ok := stmt.(*ast.DeferStmt)
		if !ok {
			ast.Inspect(stmt, func(n ast.Node) bool {
				if e, ok := n.(ast.Expr); ok && handleMethod(e, handle) != "" {
					t.Fatalf("the heartbeat body calls %s.%s at once, not deferred", handle, handleMethod(e, handle))
				}
				return true
			})
			continue
		}
		if name := handleMethod(deferred.Call, handle); name != "" {
			units = append(units, []string{name})
			continue
		}
		if lit, ok := deferred.Call.Fun.(*ast.FuncLit); ok {
			var unit []string
			for _, inner := range lit.Body.List {
				if expr, ok := inner.(*ast.ExprStmt); ok {
					if name := handleMethod(expr.X, handle); name != "" {
						unit = append(unit, name)
					}
				}
			}
			units = append(units, unit)
		}
	}
	var order []string
	for i := len(units) - 1; i >= 0; i-- {
		order = append(order, units[i]...)
	}
	return order
}

// The API, ingestor, syncer and chat-channel servers each report to the admin
// server: their Run calls StartAdminHeartbeat once with the server's own type,
// as the Init of a top-level if before the shutdown wait, whose body defers
// the reporter's Stop and then Wait in run order; Run no longer calls
// StartHeartbeat, which starts no reporter in this build.
func TestServerRunsStartAdminHeartbeat(t *testing.T) {
	for _, c := range []struct{ path, serverType string }{
		{"../api/server.go", "ServerTypeAPI"},
		{"../../ingestion/ingestor/server.go", "ServerTypeIngestion"},
		{"../../syncer/server.go", "ServerTypeFileSyncer"},
		{"../chatter/server.go", "ServerTypeChatter"},
	} {
		t.Run(c.path, func(t *testing.T) {
			file, err := parser.ParseFile(token.NewFileSet(), c.path, nil, 0)
			if err != nil {
				t.Fatal(err)
			}
			var run *ast.FuncDecl
			for _, decl := range file.Decls {
				if fn, ok := decl.(*ast.FuncDecl); ok && fn.Recv == nil && fn.Name.Name == "Run" {
					run = fn
				}
			}
			if run == nil {
				t.Fatalf("no func Run in %s", c.path)
			}
			calls := map[string][]*ast.CallExpr{}
			ast.Inspect(run.Body, func(n ast.Node) bool {
				if call, ok := n.(*ast.CallExpr); ok {
					if sel, ok := call.Fun.(*ast.SelectorExpr); ok {
						if pkg, ok := sel.X.(*ast.Ident); ok && pkg.Name == "bootstrap" {
							calls[sel.Sel.Name] = append(calls[sel.Sel.Name], call)
						}
					}
				}
				return true
			})
			if n := len(calls["StartHeartbeat"]); n != 0 {
				t.Fatalf("%s: Run calls bootstrap.StartHeartbeat %d times; want StartAdminHeartbeat", c.path, n)
			}
			starts := calls["StartAdminHeartbeat"]
			if len(starts) != 1 {
				t.Fatalf("%s: Run calls bootstrap.StartAdminHeartbeat %d times; want once", c.path, len(starts))
			}
			// if hb := bootstrap.StartAdminHeartbeat(...); hb != nil { ... } is a
			// statement of Run's own body, before the statement that waits on
			// <-ctx.Done() (a select case or the bare receive).
			startAt, waitAt := -1, -1
			var start *ast.IfStmt
			var handle string
			for i, stmt := range run.Body.List {
				if node, ok := stmt.(*ast.IfStmt); ok {
					if assign, ok := node.Init.(*ast.AssignStmt); ok && len(assign.Rhs) == 1 && assign.Rhs[0] == starts[0] {
						startAt, start = i, node
						if id, ok := assign.Lhs[0].(*ast.Ident); ok && len(assign.Lhs) == 1 {
							handle = id.Name
						}
					}
				}
				if waitAt < 0 && waitsOnCtxDone(stmt) {
					waitAt = i
				}
			}
			if startAt < 0 {
				t.Fatalf("%s: StartAdminHeartbeat is not the Init of a top-level if statement of Run", c.path)
			}
			// The body runs for a started reporter only: StartAdminHeartbeat
			// answers nil when none starts, and Stop on nil panics.
			if cond, ok := start.Cond.(*ast.BinaryExpr); handle == "" || !ok || cond.Op != token.NEQ ||
				!isIdentNamed(cond.X, handle) || !isIdentNamed(cond.Y, "nil") {
				t.Fatalf("%s: the heartbeat if's condition is not `%s != nil` on the handle its Init assigns", c.path, handle)
			}
			if waitAt < 0 {
				t.Fatalf("%s: Run has no top-level statement waiting on <-ctx.Done()", c.path)
			}
			if startAt > waitAt {
				t.Fatalf("%s: StartAdminHeartbeat is statement %d, after the shutdown wait (%d): no heartbeat while serving", c.path, startAt, waitAt)
			}
			// At Run's return the reporter is stopped, then joined: Wait blocks
			// until Stop closes the loop.
			if order := deferredRunOrder(t, start.Body, handle); !slices.Equal(order, []string{"Stop", "Wait"}) {
				t.Fatalf("%s: the heartbeat's deferred calls run as %v; want [Stop Wait]", c.path, order)
			}
			sel, ok := starts[0].Args[0].(*ast.SelectorExpr)
			if !ok || sel.Sel.Name != c.serverType {
				t.Fatalf("%s: StartAdminHeartbeat's server type is not common.%s", c.path, c.serverType)
			}
			if pkg, ok := sel.X.(*ast.Ident); !ok || pkg.Name != "common" {
				t.Fatalf("%s: StartAdminHeartbeat's server type is not a common.ServerType constant", c.path)
			}
		})
	}
}
