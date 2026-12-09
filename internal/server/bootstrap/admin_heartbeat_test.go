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

// The API, ingestor, syncer and chat-channel servers each report to the admin
// server: their Run calls StartAdminHeartbeat once with the server's own type
// and no longer calls StartHeartbeat, which starts no reporter in this build.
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
			// statement of Run's own body.
			topLevel := false
			for _, stmt := range run.Body.List {
				if node, ok := stmt.(*ast.IfStmt); ok {
					if assign, ok := node.Init.(*ast.AssignStmt); ok && len(assign.Rhs) == 1 && assign.Rhs[0] == starts[0] {
						topLevel = true
					}
				}
			}
			if !topLevel {
				t.Fatalf("%s: StartAdminHeartbeat is not the Init of a top-level if statement of Run", c.path)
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
