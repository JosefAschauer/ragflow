package labdata

import (
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"testing"
)

func TestSelectGuardAdmitsOnlyPlainSelects(t *testing.T) {
	admitted := []string{
		"SELECT * FROM document WHERE kb_id = 'x' AND run = '3'",
		"  select id, name from knowledgebase where tenant_id = 'a' order by name",
		"SELECT COUNT(*) AS n FROM task t JOIN document d ON d.id = t.doc_id WHERE t.progress >= 0 AND t.progress < 1",
	}
	for _, stmt := range admitted {
		if err := SelectGuard(stmt); err != nil {
			t.Errorf("%q refused: %v", stmt, err)
		}
	}
	refused := map[string]string{
		"DELETE FROM document":                                     "not SELECT",
		"UPDATE document SET run = '0'":                            "not SELECT",
		"SELECT 1; DELETE FROM document":                           "second statement",
		"SELECT * FROM document INTO OUTFILE '/tmp/x'":             "INTO OUTFILE",
		"SELECT * FROM document INTO DUMPFILE '/tmp/x'":            "INTO DUMPFILE",
		"SELECT id INTO @v FROM document":                          "INTO variable",
		"SELECT * FROM document WHERE id = 'a' FOR UPDATE":         "locking read",
		"SELECT * FROM document LOCK IN SHARE MODE":                "locking read",
		"SELECT * FROM document FOR SHARE":                         "locking read",
		"SELECT * FROM document -- WHERE run = '3'":                "comment",
		"SELECT /* DELETE */ * FROM document":                      "comment",
		"SELECT * FROM document # x":                               "comment",
		"":                                                         "empty",
		"SELECTX FROM document":                                    "not a SELECT keyword",
		"SELECT * FROM document\x00; DROP TABLE document":          "NUL",
		"SET SESSION TRANSACTION READ ONLY":                        "not SELECT",
		"SELECT * FROM document WHERE name = 'a'; SELECT 1":        "second statement",
		"WITH x AS (SELECT 1) SELECT * FROM x":                     "CTE prefix",
		"(SELECT 1) UNION (SELECT 2) INTO OUTFILE '/tmp/x'":        "parenthesized",
		"SELECT * FROM document WHERE id IN (SELECT 1 FOR UPDATE)": "nested lock",
		// MySQL splits a keyword joined to a literal or identifier.
		"SELECT 'x'INTO OUTFILE'/var/lib/mysql-files/f'": "INTO joined to quotes",
		"SELECT 1 INTO`x`":               "INTO joined to a backtick",
		"SELECT 1 INTO\vOUTFILE '/f'":    "INTO before a vertical tab",
		"SELECT 1 INTO\fDUMPFILE '/f'":   "DUMPFILE after a form feed",
		"SELECT 'x'into\toutfile'/f'":    "lower-case INTO joined to a quote",
		"SELECT\n1\nINTO\nOUTFILE\n'/f'": "INTO on its own line",
		// Locking reads in any spacing.
		"SELECT * FROM document FOR\nUPDATE":            "FOR newline UPDATE",
		"SELECT * FROM document FOR  SHARE":             "FOR two spaces SHARE",
		"SELECT * FROM document for\tupdate":            "lower-case FOR tab UPDATE",
		"SELECT * FROM document LOCK\nIN  SHARE\tMODE":  "LOCK IN SHARE MODE spread out",
		"SELECT * FROM document FOR\r\n\vUPDATE NOWAIT": "FOR CRLF VT UPDATE",
		// Lock, sleep and file functions.
		"SELECT GET_LOCK('labdata', 10)":           "GET_LOCK",
		"SELECT RELEASE_LOCK('labdata')":           "RELEASE_LOCK",
		"SELECT RELEASE_ALL_LOCKS()":               "RELEASE_ALL_LOCKS",
		"SELECT IS_FREE_LOCK('labdata')":           "IS_FREE_LOCK",
		"SELECT IS_USED_LOCK('labdata')":           "IS_USED_LOCK",
		"SELECT SLEEP(60)":                         "SLEEP",
		"SELECT `sleep`(60)":                       "quoted SLEEP",
		"SELECT BENCHMARK(1000000000, MD5('x'))":   "BENCHMARK",
		"SELECT load_file('/etc/passwd')":          "LOAD_FILE",
		"SELECT * FROM document WHERE 1=SLEEP(60)": "SLEEP in a condition",
	}
	for stmt, why := range refused {
		if err := SelectGuard(stmt); err == nil {
			t.Errorf("%q admitted (%s)", stmt, why)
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
	path := filepath.Join(t.TempDir(), "qdrant.jsonl")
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
	for _, stmt := range []string{"DELETE FROM document", "SELECT 1; DROP TABLE document", "SELECT * FROM document INTO OUTFILE '/tmp/x'"} {
		if _, err := p.Select(t.Context(), stmt); err == nil || !strings.Contains(err.Error(), "production guard") {
			t.Fatalf("%q: %v", stmt, err)
		}
	}
	ledger.Close()
	entries, _ := ReadLedger(path)
	if len(entries) != 3 || entries[0].Refused == "" {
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
	if err := SelectGuard(sessionCheck); err != nil {
		t.Fatalf("the session check is refused: %v", err)
	}
}

func TestCheckLedgerFileAdmitsOnlyProductionReads(t *testing.T) {
	path := filepath.Join(t.TempDir(), "l.jsonl")
	ledger, err := OpenLedger(path)
	if err != nil {
		t.Fatal(err)
	}
	for _, e := range []Entry{
		{Client: "mysql", Op: "session", Target: readOnlySession},
		{Client: "mysql", Op: "select", Target: "SELECT * FROM tenant WHERE id = 'a'"},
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
	if n, err := CheckLedgerFile(path); err != nil || n != 6 {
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
