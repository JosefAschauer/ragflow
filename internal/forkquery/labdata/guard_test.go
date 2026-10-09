package labdata

import (
	"go/ast"
	"go/parser"
	"go/token"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// Realistic values for every export template: the production tenant, the
// datasets Psychology, TCM and music, their ids, and the model names the
// datasets' vision_retrieval_id use.
var (
	sampleKBs    = []string{"119fa2d4b2a511f181271de208d4ec14", "6a1e1d4cb2a511f181271de208d4ec14", "8c0b3f2ab2a511f181271de208d4ec14"}
	sampleDocs   = []string{"591a391cb32c11f181271de208d4ec14", "591a391cb32c11f181271de208d4ec15", "a0b1c2d3e4f5061728394a5b6c7d8e9f"}
	sampleFiles  = []string{"18bd999025c011f0b40b0242ac140007", "3f2e1d0cb32c11f181271de208d4ec14"}
	sampleRecent = time.Date(2026, 10, 9, 12, 0, 0, 0, time.UTC).UnixMilli()
	sampleTasks  = []string{"586a97c6879611f194af5bff0bba9abf", "fefd8e2c8d9511f1a2b67dc5da5b98f6"}
)

func selectTemplateSamples() map[*selectTemplate][]any {
	return map[*selectTemplate][]any{
		selectSessionCheck:     nil,
		selectDatasetsByName:   {fixtureTenant, []string{"Psychology", "TCM", "music"}},
		selectParsedDocuments:  {fixtureKB},
		selectDocumentStates:   {sampleDocs},
		selectDatasetStates:    {sampleKBs},
		selectActiveTasks:      {sampleDocs, sampleRecent},
		selectTaskStates:       {sampleTasks},
		selectFile2Documents:   {sampleDocs},
		selectFiles:            {sampleFiles},
		selectTenant:           {fixtureTenant},
		selectUser:             {fixtureTenant},
		selectUserTenant:       {fixtureTenant, fixtureTenant},
		selectProvider:         {fixtureTenant},
		selectInstance:         {"290df49c604311f184c8e1f56dd3f4e6"},
		selectTenantModels:     {"290fe40f604311f1a650e1f56dd3f4e6", []string{"2c388462a7a111f19b903bcfa63b3c9b"}, []string{"jinaai/jina-embeddings-v4", "vidore/colqwen2.5-v0.2"}},
		selectLexicalMigration: {fixtureTenant},
	}
}

func mustRender(t *testing.T, tmpl *selectTemplate, args ...any) string {
	t.Helper()
	stmt, err := tmpl.render(args...)
	if err != nil {
		t.Fatal(err)
	}
	return stmt
}

// Every registered template, rendered with realistic values, is admitted and
// matches exactly itself; a template without sample values fails here.
func TestSelectGuardAdmitsEveryRenderedTemplate(t *testing.T) {
	samples := selectTemplateSamples()
	for _, tmpl := range selectTemplates {
		args, ok := samples[tmpl]
		if !ok {
			t.Errorf("template %q has no sample values in selectTemplateSamples", tmpl.text)
			continue
		}
		stmt := mustRender(t, tmpl, args...)
		if err := SelectGuard(stmt); err != nil {
			t.Errorf("%q refused: %v", stmt, err)
		}
		if got, err := matchTemplate(stmt); err != nil || got != tmpl {
			t.Errorf("%q matched %v, %v", stmt, got, err)
		}
	}
	if len(samples) != len(selectTemplates) {
		t.Errorf("%d samples for %d registered templates", len(samples), len(selectTemplates))
	}
	setting := mustRender(t, selectLexicalMigration, fixtureTenant)
	if want := "'qdrant.text_lexical_migration." + textCollection(fixtureTenant) + "'"; !strings.HasSuffix(setting, want) {
		t.Errorf("%q does not name %s", setting, want)
	}
}

// The registry is every statement the package can send: each template is a
// package-level newSelectTemplate declaration (registered at init), no
// selectTemplate is built any other way, and ProdMySQL.Select takes a
// template, not text.
func TestSelectTemplatesAreTheOnlyStatements(t *testing.T) {
	fset := token.NewFileSet()
	files, err := filepath.Glob("*.go")
	if err != nil {
		t.Fatal(err)
	}
	declared := 0
	for _, name := range files {
		if strings.HasSuffix(name, "_test.go") {
			continue
		}
		file, err := parser.ParseFile(fset, name, nil, 0)
		if err != nil {
			t.Fatal(err)
		}
		topLevel := map[ast.Expr]bool{}
		for _, decl := range file.Decls {
			if gen, ok := decl.(*ast.GenDecl); ok && gen.Tok == token.VAR {
				for _, spec := range gen.Specs {
					for _, v := range spec.(*ast.ValueSpec).Values {
						topLevel[v] = true
					}
				}
			}
		}
		for _, decl := range file.Decls {
			enclosing := ""
			if fn, ok := decl.(*ast.FuncDecl); ok {
				enclosing = fn.Name.Name
			}
			ast.Inspect(decl, func(n ast.Node) bool {
				switch n := n.(type) {
				case *ast.CallExpr:
					if id, ok := n.Fun.(*ast.Ident); ok && id.Name == "newSelectTemplate" {
						declared++
						if !topLevel[n] {
							t.Errorf("%s: newSelectTemplate outside a package-level var declaration", fset.Position(n.Pos()))
						}
					}
				case *ast.CompositeLit:
					if id, ok := n.Type.(*ast.Ident); ok && id.Name == "selectTemplate" && enclosing != "newSelectTemplate" {
						t.Errorf("%s: selectTemplate built outside newSelectTemplate", fset.Position(n.Pos()))
					}
				}
				return true
			})
		}
	}
	if declared != len(selectTemplates) {
		t.Errorf("%d newSelectTemplate declarations, %d registered", declared, len(selectTemplates))
	}
	if declared == 0 {
		t.Error("no template declarations found")
	}
}

func TestSelectGuardAdmitsOnlyExportTemplates(t *testing.T) {
	tenant := mustRender(t, selectTenant, fixtureTenant)
	refused := map[string]string{
		"DELETE FROM document":                                   "not SELECT",
		"UPDATE document SET run = '0'":                          "not SELECT",
		"SELECT 1; DELETE FROM document":                         "second statement",
		"SELECT * FROM document INTO OUTFILE '/tmp/x'":           "INTO OUTFILE",
		"SELECT * FROM document INTO DUMPFILE '/tmp/x'":          "INTO DUMPFILE",
		"SELECT id INTO @v FROM document":                        "INTO variable",
		"SELECT * FROM document WHERE id = 'a' FOR UPDATE":       "locking read",
		"SELECT * FROM document LOCK IN SHARE MODE":              "locking read",
		"SELECT * FROM document -- WHERE run = '3'":              "comment",
		"SELECT /* DELETE */ * FROM document":                    "comment",
		"":                                                       "empty",
		"SELECT * FROM document\x00; DROP TABLE document":        "NUL",
		"SET SESSION TRANSACTION READ ONLY":                      "not SELECT",
		"WITH x AS (SELECT 1) SELECT * FROM x":                   "CTE prefix",
		"(SELECT 1) UNION (SELECT 2) INTO OUTFILE '/tmp/x'":      "parenthesized",
		"SELECT 'x'INTO OUTFILE'/var/lib/mysql-files/f'":         "INTO joined to quotes",
		"SELECT GET_LOCK('labdata', 10)":                         "GET_LOCK",
		"SELECT SLEEP(60)":                                       "SLEEP",
		"SELECT * FROM document":                                 "plain SELECT of no template",
		"SELECT * FROM document WHERE kb_id = 'x' AND run = '3'": "free-form value",
		// Functions that change server or session state from a plain SELECT.
		"SELECT asynchronous_connection_failover_add_source('ch','127.0.0.1',3310,'',80)":   "replication failover UDF",
		"SELECT innodb_set_open_files_limit(10000)":                                         "InnoDB UDF",
		"SELECT innodb_redo_log_archive_start('label', 'sub')":                              "redo log archive UDF",
		"SELECT WAIT_FOR_EXECUTED_GTID_SET('3E11FA47-71CA-11E1-9E33-C80AA9429562:1-5', 10)": "GTID wait",
		"SELECT SOURCE_POS_WAIT('binlog.000001', 4, 10)":                                    "source position wait",
		"SELECT @x:=1":                      "session variable assignment",
		"SELECT LAST_INSERT_ID(1)":          "LAST_INSERT_ID(expr)",
		"SELECT sys.format_bytes (1024)":    "sys stored function, space before (",
		"SELECT sys.format_bytes(1024)":     "sys stored function",
		"SELECT `sys`.`ps_thread_id`(NULL)": "quoted sys stored function",
		// A function spliced into each value class of a template.
		"SELECT * FROM tenant WHERE id = asynchronous_connection_failover_add_source('ch','127.0.0.1',3310,'',80)":                                                          "{id}",
		"SELECT * FROM knowledgebase WHERE id IN ('" + fixtureKB + "',innodb_set_open_files_limit(1))":                                                                      "{ids}",
		"SELECT * FROM knowledgebase WHERE tenant_id = '" + fixtureTenant + "' AND name IN ('TCM',SOURCE_POS_WAIT('b',4,10)) ORDER BY name":                                 "{names} call",
		"SELECT * FROM knowledgebase WHERE tenant_id = '" + fixtureTenant + "' AND name IN ('TCM') OR WAIT_FOR_EXECUTED_GTID_SET('x',1) OR name IN ('music') ORDER BY name": "{names} quote break",
		"SELECT COUNT(*) AS n FROM task WHERE doc_id IN ('" + fixtureDoc + "') AND progress >= 0 AND progress < 1 AND update_time > LAST_INSERT_ID(1)":                      "{int}",
		"SELECT * FROM system_settings WHERE name = 'qdrant.text_lexical_migration.ragflow_' OR sys.format_bytes(1) = ''":                                                   "{hex}",
		"SELECT id, progress, update_time FROM task WHERE id IN ('" + sampleTasks[0] + "') OR innodb_set_open_files_limit(1)":                                               "task {ids} trailing call",
		"SELECT id, progress, update_time FROM task WHERE id IN ('" + sampleTasks[0] + "',SLEEP(5))":                                                                        "task {ids} splice",
		// Extra text around a rendered template.
		tenant + " AND innodb_set_open_files_limit(10) = 0": "trailing clause",
		tenant + " UNION SELECT @x:=1":                      "trailing UNION",
		"SELECT @x:=1 UNION " + tenant:                      "leading text",
		tenant + " ":                                        "trailing space",
		" " + tenant:                                        "leading space",
		strings.ToLower(tenant):                             "lower case",
		strings.Replace(tenant, " WHERE", "\tWHERE", 1):     "other whitespace",
		strings.Replace(tenant, "'"+fixtureTenant, "'"+strings.ToUpper(fixtureTenant), 1): "upper-case hex",
	}
	for stmt, why := range refused {
		if err := SelectGuard(stmt); err == nil {
			t.Errorf("%q admitted (%s)", stmt, why)
		}
	}
}

// render refuses a value outside its placeholder's class before any
// statement exists.
func TestSelectTemplateRenderRefusesValuesOutsideTheirClass(t *testing.T) {
	cases := []struct {
		tmpl *selectTemplate
		args []any
		why  string
	}{
		{selectDatasetsByName, []any{fixtureTenant, []string{"Notes (2024)"}}, "parenthesis in a name"},
		{selectDatasetsByName, []any{fixtureTenant, []string{"O'Brien"}}, "quote in a name"},
		{selectDatasetsByName, []any{fixtureTenant, []string{`a\b`}}, "backslash in a name"},
		{selectDatasetsByName, []any{fixtureTenant, []string{"TCM;"}}, "semicolon in a name"},
		{selectDatasetsByName, []any{fixtureTenant, []string{"Psychologie é"}}, "non-ASCII name"},
		{selectDatasetsByName, []any{fixtureTenant, []string{""}}, "empty name"},
		{selectDatasetsByName, []any{fixtureTenant, []string{}}, "empty name list"},
		{selectDatasetsByName, []any{"tenant", []string{"TCM"}}, "non-hex tenant"},
		{selectTenant, []any{strings.ToUpper(fixtureTenant)}, "upper-case hex"},
		{selectTenant, []any{fixtureTenant + "0"}, "33 hex digits"},
		{selectTenant, []any{[]string{fixtureTenant}}, "list for {id}"},
		{selectFiles, []any{[]string{fixtureKB, "x"}}, "non-hex id in a list"},
		{selectFiles, []any{[]string(nil)}, "nil id list"},
		{selectActiveTasks, []any{sampleDocs, int64(-1)}, "negative integer"},
		{selectActiveTasks, []any{sampleDocs, 5}, "int, not int64"},
		{selectLexicalMigration, []any{"x' OR '1"}, "free text for {hex}"},
		{selectUserTenant, []any{fixtureTenant}, "too few values"},
		{selectSessionCheck, []any{fixtureTenant}, "too many values"},
	}
	for _, c := range cases {
		if stmt, err := c.tmpl.render(c.args...); err == nil {
			t.Errorf("%s: rendered %q", c.why, stmt)
		}
	}
}

func TestQdrantRouteGuard(t *testing.T) {
	admitted := [][2]string{
		{"GET", "/collections/ragflow_abc"},
		{"POST", "/collections/ragflow_abc_def_vision/points/scroll"},
		{"POST", "/collections/ragflow_doc_meta_abc/points/count"},
	}
	for _, c := range admitted {
		if err := QdrantRouteGuard(c[0], c[1]); err != nil {
			t.Errorf("%v refused: %v", c, err)
		}
	}
	refused := [][2]string{
		{"PUT", "/collections/ragflow_abc"},
		{"DELETE", "/collections/ragflow_abc"},
		{"GET", "/collections"},
		{"GET", "/"},
		{"POST", "/collections/ragflow_abc/points/search"},
		{"POST", "/collections/ragflow_abc/points"},
		{"PUT", "/collections/ragflow_abc/points?wait=true"},
		{"PUT", "/collections/ragflow_abc/index"},
		{"POST", "/collections/ragflow_abc/snapshots"},
		{"GET", "/collections/ragflow_abc/points/scroll"},
		{"POST", "/collections/ragflow_abc"},
		{"POST", "/collections/ragflow_abc/points/count?exact=true"},
		{"POST", "/collections/../points/count"},
	}
	for _, c := range refused {
		if err := QdrantRouteGuard(c[0], c[1]); err == nil {
			t.Errorf("%v admitted", c)
		}
	}
}

func TestMinioRouteGuard(t *testing.T) {
	for _, c := range [][2]string{{"GET", "/ragflow/kb1/img1"}, {"HEAD", "/ragflow/kb1/a/b c.pdf"}} {
		if err := MinioRouteGuard(c[0], c[1]); err != nil {
			t.Errorf("%v refused: %v", c, err)
		}
	}
	for _, c := range [][2]string{{"PUT", "/ragflow/kb1/img1"}, {"DELETE", "/ragflow/kb1/img1"}, {"GET", "/ragflow?location="},
		{"GET", "/ragflow/"}, {"GET", "/ragflow/?prefix=kb1"}, {"GET", "/"}, {"POST", "/ragflow/kb1/img1?uploads"}} {
		if err := MinioRouteGuard(c[0], c[1]); err == nil {
			t.Errorf("%v admitted", c)
		}
	}
}

func TestGuardedTransportLedgersAndRefuses(t *testing.T) {
	var served []string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		served = append(served, r.Method+" "+r.URL.Path)
		w.Write([]byte(`{"result":{"status":"green","points_count":1,"config":{"params":{}}},"status":"ok"}`))
	}))
	defer server.Close()
	path := filepath.Join(fastTempDir(t), "qdrant.jsonl")
	ledger, err := OpenLedger(path)
	if err != nil {
		t.Fatal(err)
	}
	q := NewProdQdrant(server.URL, ledger)
	if _, exists, err := q.CollectionInfo(t.Context(), "ragflow_abc"); err != nil || !exists {
		t.Fatalf("GET refused: %v %v", exists, err)
	}
	if err := q.CreateCollection(t.Context(), "ragflow_abc", map[string]any{}); err == nil || !strings.Contains(err.Error(), "production guard") {
		t.Fatalf("PUT was not refused: %v", err)
	}
	if err := q.CreateIndex(t.Context(), "ragflow_abc", "f", "keyword"); err == nil {
		t.Fatal("index creation was not refused")
	}
	if len(served) != 1 || served[0] != "GET /collections/ragflow_abc" {
		t.Fatalf("server saw %v", served)
	}
	ledger.Close()
	entries, err := ReadLedger(path)
	if err != nil {
		t.Fatal(err)
	}
	if len(entries) != 3 || entries[0].Refused != "" || entries[1].Refused == "" || entries[2].Refused == "" {
		t.Fatalf("ledger entries %+v", entries)
	}
	if _, err := CheckLedgerFile(path); err == nil {
		t.Fatal("a ledger holding a refused write passed the check")
	}
}

func TestGuardedTransportReadsAnObjectKeyWithAQuestionMark(t *testing.T) {
	var served []string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		served = append(served, r.Method+" "+r.URL.EscapedPath()+" "+r.URL.RawQuery)
	}))
	defer server.Close()
	path := filepath.Join(fastTempDir(t), "minio.jsonl")
	ledger, err := OpenLedger(path)
	if err != nil {
		t.Fatal(err)
	}
	client := &http.Client{Transport: &guardedTransport{inner: http.DefaultTransport, ledger: ledger, client: "minio", admit: MinioRouteGuard}}
	if _, err := client.Head(server.URL + "/ragflow/kb1/what%3F%20now%23.pdf"); err != nil {
		t.Fatalf("a key holding ? and # was refused: %v", err)
	}
	if _, err := client.Get(server.URL + "/ragflow/kb1?location="); err == nil {
		t.Fatal("a bucket location request was sent")
	}
	if _, err := client.Get(server.URL + "/ragflow/kb1/img?versionId=1"); err == nil {
		t.Fatal("an object request with a query string was sent")
	}
	ledger.Close()
	if len(served) != 1 {
		t.Fatalf("server saw %v", served)
	}
	entries, _ := ReadLedger(path)
	if len(entries) != 3 || entries[0].Target != "/ragflow/kb1/what%3F%20now%23.pdf" || entries[0].Refused != "" || entries[1].Refused == "" || entries[2].Refused == "" {
		t.Fatalf("ledger %+v", entries)
	}
}

func TestProdMySQLRefusesBeforeSending(t *testing.T) {
	path := filepath.Join(fastTempDir(t), "mysql.jsonl")
	ledger, err := OpenLedger(path)
	if err != nil {
		t.Fatal(err)
	}
	// No connection: a statement that got past the guard would panic here.
	p := &ProdMySQL{ledger: ledger}
	for _, c := range []struct {
		tmpl *selectTemplate
		args []any
	}{
		{selectTenant, []any{"x' OR SLEEP(60) OR '"}},
		{selectDatasetsByName, []any{fixtureTenant, []string{"Notes (2024)"}}},
		{selectUserTenant, []any{fixtureTenant}},
	} {
		if _, err := p.Select(t.Context(), c.tmpl, c.args...); err == nil || !strings.Contains(err.Error(), "production guard") {
			t.Fatalf("%q %v: %v", c.tmpl.text, c.args, err)
		}
	}
	ledger.Close()
	entries, _ := ReadLedger(path)
	if len(entries) != 3 || entries[0].Refused == "" || entries[1].Refused == "" || entries[2].Refused == "" {
		t.Fatalf("refusals not ledgered: %+v", entries)
	}
	if _, err := CheckLedgerFile(path); err == nil {
		t.Fatal("a ledger holding refused statements passed")
	}
}

// The driver sends no statement of its own: no DSN param (charset would send
// SET NAMES before the ledgered read-only SET), the collation travels in the
// handshake, and a set MaxAllowedPacket skips SELECT @@max_allowed_packet.
func TestProdMySQLConfigSendsNoStatement(t *testing.T) {
	cfg := prodMySQLConfig("127.0.0.1:3306", "root", "secret", "rag_flow")
	if len(cfg.Params) != 0 {
		t.Fatalf("DSN params %v make the driver send SET statements on connect", cfg.Params)
	}
	if cfg.Collation != "utf8mb4_general_ci" {
		t.Fatalf("handshake collation %q is not utf8mb4", cfg.Collation)
	}
	if cfg.MaxAllowedPacket <= 0 {
		t.Fatal("MaxAllowedPacket unset: the driver would query max_allowed_packet on connect")
	}
	if cfg.ParseTime || cfg.Net != "tcp" || cfg.Addr != "127.0.0.1:3306" || cfg.DBName != "rag_flow" {
		t.Fatalf("config parse_time %v net %q addr %q db %q", cfg.ParseTime, cfg.Net, cfg.Addr, cfg.DBName)
	}
	if err := SelectGuard(selectSessionCheck.text); err != nil {
		t.Fatalf("the session check is refused: %v", err)
	}
}

func TestCheckLedgerFileAdmitsOnlyProductionReads(t *testing.T) {
	path := filepath.Join(fastTempDir(t), "l.jsonl")
	ledger, err := OpenLedger(path)
	if err != nil {
		t.Fatal(err)
	}
	for _, e := range []Entry{
		{Client: "mysql", Op: "session", Target: readOnlySession},
		{Client: "mysql", Op: "select", Target: mustRender(t, selectTenant, fixtureTenant)},
		{Client: "mysql", Op: "select", Target: mustRender(t, selectDatasetsByName, fixtureTenant, []string{"Psychology", "TCM", "music"})},
		{Client: "qdrant", Op: "GET", Target: "/collections/ragflow_a"},
		{Client: "qdrant", Op: "POST", Target: "/collections/ragflow_a/points/scroll"},
		{Client: "minio", Op: "HEAD", Target: "/ragflow/a/b"},
		{Client: "minio", Op: "GET", Target: "/ragflow/a/b"},
	} {
		if err := ledger.Record(e); err != nil {
			t.Fatal(err)
		}
	}
	ledger.Close()
	if n, err := CheckLedgerFile(path); err != nil || n != 7 {
		t.Fatalf("clean ledger: %d %v", n, err)
	}
	for _, bad := range []Entry{
		{Client: "mysql", Op: "exec", Target: "SELECT 1"},
		{Client: "mysql", Op: "session", Target: "SET SESSION TRANSACTION READ WRITE"},
		{Client: "mysql", Op: "select", Target: "DELETE FROM tenant"},
		{Client: "mysql", Op: "select", Target: "SELECT 'x'INTO OUTFILE'/var/lib/mysql-files/f'"},
		{Client: "mysql", Op: "select", Target: "SELECT 1 INTO`x`"},
		{Client: "mysql", Op: "select", Target: "SELECT 1 INTO\vOUTFILE '/f'"},
		{Client: "mysql", Op: "select", Target: "SELECT 'x'INTO DUMPFILE'/f'"},
		{Client: "mysql", Op: "select", Target: "SELECT * FROM tenant FOR\nUPDATE"},
		{Client: "mysql", Op: "select", Target: "SELECT GET_LOCK('labdata', 10)"},
		{Client: "mysql", Op: "select", Target: "SELECT SLEEP(60)"},
		{Client: "mysql", Op: "select", Target: "SELECT * FROM tenant WHERE id = 'a'"},
		{Client: "mysql", Op: "select", Target: "SELECT asynchronous_connection_failover_add_source('ch','127.0.0.1',3310,'',80)"},
		{Client: "mysql", Op: "select", Target: "SELECT innodb_redo_log_archive_start('label', 'sub')"},
		{Client: "mysql", Op: "select", Target: "SELECT WAIT_FOR_EXECUTED_GTID_SET('x', 10)"},
		{Client: "mysql", Op: "select", Target: "SELECT @x:=1"},
		{Client: "mysql", Op: "select", Target: "SELECT sys.format_bytes(1024)"},
		{Client: "mysql", Op: "select", Target: "SELECT sys.format_bytes (1024)"},
		{Client: "mysql", Op: "select", Target: "SELECT * FROM tenant WHERE id = innodb_set_open_files_limit(1)"},
		{Client: "mysql", Op: "select", Target: mustRender(t, selectTenant, fixtureTenant) + " AND innodb_set_open_files_limit(10) = 0"},
		{Client: "qdrant", Op: "PUT", Target: "/collections/ragflow_a"},
		{Client: "minio", Op: "PUT", Target: "/ragflow/a/b"},
		{Client: "minio", Op: "GET", Target: "/ragflow?location="},
		{Client: "docker", Op: "exec", Target: "rf-mysql-1"},
	} {
		l, _ := OpenLedger(path)
		_ = l.Record(bad)
		l.Close()
		if _, err := CheckLedgerFile(path); err == nil {
			t.Errorf("%+v admitted", bad)
		}
	}
}
