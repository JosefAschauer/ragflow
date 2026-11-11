package abstain

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/visioncanonical"
)

func sqlReadsFixture(t *testing.T) *gorm.DB {
	t.Helper()
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.Document{}, &entity.Knowledgebase{}, &entity.User{}, &entity.UserCanvas{}, &entity.File{},
		&entity.File2Document{}, &entity.IngestionTask{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("ALTER TABLE document ADD COLUMN run TEXT").Error; err != nil {
		t.Fatal(err)
	}
	return db
}

// AX-7, K12: the DONE list is the document list's COMPLETED documents (the
// task's status, the run column only without a task; a document without a
// file link is not listed) newest first; the dataset is read without a status
// filter; absent rows are nil.
func TestSQLReads(t *testing.T) {
	db := sqlReadsFixture(t)
	invalid := "0"
	if err := db.Create(&entity.Knowledgebase{ID: "kb1", TenantID: "t1", Status: &invalid}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.File{ID: "f1", ParentID: "p", TenantID: "t1", CreatedBy: "u", Name: "x.pdf", Type: "pdf"}).Error; err != nil {
		t.Fatal(err)
	}
	logID := "log-1"
	for i, d := range []struct {
		id, run, task string
		linked        bool
	}{
		{id: "doc-task-done", task: common.COMPLETED, linked: true},
		{id: "doc-task-running", task: common.RUNNING, linked: true},
		{id: "doc-run-done", run: "3", linked: true},
		{id: "doc-run-running", run: "1", linked: true},
		{id: "doc-unlinked", task: common.COMPLETED},
	} {
		created := int64(1000 - i)
		row := &entity.Document{ID: d.id, KbID: "kb1", ParserConfig: entity.JSONMap{}}
		row.CreateTime = &created
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
		if d.run != "" {
			if err := db.Table("document").Where("id = ?", d.id).UpdateColumn("run", d.run).Error; err != nil {
				t.Fatal(err)
			}
		}
		if d.linked {
			file, docID := "f1", d.id
			if err := db.Create(&entity.File2Document{ID: "l-" + d.id, FileID: &file, DocumentID: &docID}).Error; err != nil {
				t.Fatal(err)
			}
		}
		if d.task != "" {
			if err := db.Create(&entity.IngestionTask{ID: "t-" + d.id, DocumentID: d.id, Status: d.task, PipelineLogID: &logID}).Error; err != nil {
				t.Fatal(err)
			}
		}
	}
	r := SQLReads{DB: db}
	ctx := context.Background()
	done, err := r.DoneDocuments(ctx, "kb1")
	if err != nil || fmt.Sprint(done) != "[doc-task-done doc-run-done]" {
		t.Fatalf("done %v, %v", done, err)
	}
	if kb, err := r.KB(ctx, "kb1"); err != nil || kb == nil || kb.TenantID != "t1" {
		t.Fatalf("kb %+v, %v", kb, err)
	}
	if kb, err := r.KB(ctx, "kb-absent"); err != nil || kb != nil {
		t.Fatalf("absent kb %+v, %v", kb, err)
	}
	if d, err := r.Document(ctx, "doc-absent"); err != nil || d != nil {
		t.Fatalf("absent doc %+v, %v", d, err)
	}
	// --doc-id re-check: the row decides existence, as the fork's get_by_id.
	if status, log, err := r.IngestionStatus(ctx, "doc-unlinked"); err != nil || status != common.COMPLETED || log == nil || *log != "log-1" {
		t.Fatalf("unlinked status %q %v %v", status, log, err)
	}
}

// The DONE scan is one list read, as the fork's single page of 1,000,000:
// 1001 linked COMPLETED documents sharing one create_time come back once
// each, from exactly one list statement.
func TestSQLReadsDoneDocumentsOneRead(t *testing.T) {
	db := sqlReadsFixture(t)
	if err := db.Create(&entity.File{ID: "f1", ParentID: "p", TenantID: "t1", CreatedBy: "u", Name: "x.pdf", Type: "pdf"}).Error; err != nil {
		t.Fatal(err)
	}
	const n = 1001
	created := int64(1000)
	file, logID := "f1", "log-1"
	docs := make([]*entity.Document, n)
	links := make([]*entity.File2Document, n)
	tasks := make([]*entity.IngestionTask, n)
	for i := range docs {
		id := fmt.Sprintf("doc-%04d", i)
		docs[i] = &entity.Document{ID: id, KbID: "kb1", ParserConfig: entity.JSONMap{}}
		docs[i].CreateTime = &created
		docID := id
		links[i] = &entity.File2Document{ID: "l-" + id, FileID: &file, DocumentID: &docID}
		tasks[i] = &entity.IngestionTask{ID: "t-" + id, DocumentID: id, Status: common.COMPLETED, PipelineLogID: &logID}
	}
	for _, rows := range []any{docs, links, tasks} {
		if err := db.CreateInBatches(rows, 200).Error; err != nil {
			t.Fatal(err)
		}
	}
	// The list's Scan runs the Row callbacks, the count the Query callbacks.
	lists := 0
	countList := func(tx *gorm.DB) {
		if strings.Contains(tx.Statement.SQL.String(), "LIMIT") {
			lists++
		}
	}
	if err := db.Callback().Row().After("gorm:row").Register("count_list_rows", countList); err != nil {
		t.Fatal(err)
	}
	if err := db.Callback().Query().After("gorm:query").Register("count_list_queries", countList); err != nil {
		t.Fatal(err)
	}
	done, err := SQLReads{DB: db}.DoneDocuments(context.Background(), "kb1")
	if err != nil {
		t.Fatal(err)
	}
	seen := map[string]bool{}
	for _, id := range done {
		seen[id] = true
	}
	if len(done) != n || len(seen) != n || lists != 1 {
		t.Fatalf("%d ids, %d distinct, %d list reads", len(done), len(seen), lists)
	}
}

const commandHelperEnv = "FORKEVAL_ABSTAIN_HELPER"

// TestAbstainCommandHelperProcess is the fake abstain-mode sidecar of the
// AX-23 and AB-16 runs: "export_write" asks the dry-run gateway for a write
// (a checkpoint) and still reports a valid result; "ab_outside" asks for a crop
// outside the admitted set and still reports.
func TestAbstainCommandHelperProcess(t *testing.T) {
	mode := os.Getenv(commandHelperEnv)
	if mode == "" {
		return
	}
	var request map[string]any
	if err := json.NewDecoder(os.Stdin).Decode(&request); err != nil {
		os.Exit(3)
	}
	base := request["gateway_url"].(string)
	do := func(method, path, body string) int {
		req, _ := http.NewRequest(method, base+path, strings.NewReader(body))
		resp, err := http.DefaultClient.Do(req)
		if err != nil {
			os.Exit(4)
		}
		_, _ = io.ReadAll(resp.Body)
		resp.Body.Close()
		return resp.StatusCode
	}
	result := map[string]any{"schema": request["schema"], "request_id": request["request_id"], "op": request["op"],
		"scope": request["scope"]}
	switch mode {
	case "export_write":
		if do(http.MethodPut, "/task/chunk_ids", `{"task_id":"x","chunk_ids":"[]"}`) != http.StatusForbidden {
			os.Exit(5)
		}
		result["records"] = []any{}
	case "ab_outside":
		if do(http.MethodGet, "/objects/get?bucket=kb1&key=crop-9", "") != http.StatusForbidden {
			os.Exit(5)
		}
		result["decisions"] = map[string]any{"k1": "no_crop"}
		result["ab_result"] = map[string]any{"deltas": map[string]any{}}
		result["all_lane_off"] = false
	default:
		os.Exit(9)
	}
	_ = json.NewEncoder(os.Stdout).Encode(result)
	os.Exit(0)
}

type noState struct{}

func (noState) Get(context.Context, string) ([]forkindex.StateRow, error) { return nil, nil }
func (noState) Insert(context.Context, forkindex.StateRow) error          { return nil }
func (noState) Update(context.Context, forkindex.StateRow) error          { return nil }
func (noState) Delete(context.Context, string) error                      { return nil }

// processSidecar is the real ProcessSidecar over the helper process.
func processSidecar(t *testing.T, mode string) *forkrun.ProcessSidecar {
	t.Helper()
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	upstream := httptest.NewServer(http.NotFoundHandler())
	t.Cleanup(upstream.Close)
	return &forkrun.ProcessSidecar{Command: visioncanonical.Command{Executable: executable,
		Args: []string{"-test.run=^TestAbstainCommandHelperProcess$"}, Env: []string{commandHelperEnv + "=" + mode}},
		Limits: forkrun.Limits{Abstain: forkrun.SidecarLimits(time.Minute)}, QdrantURL: upstream.URL, HTTPClient: upstream.Client(),
		State: noState{}, RemoveObj: func(context.Context, string, string) error {
			t.Error("an abstain call removed an object")
			return nil
		}, StopTimeout: 5 * time.Second}
}

// AX-23: an export whose sidecar asks the dry-run gateway for a write is
// refused (403) and the command fails with no write, the lock released.
func TestExportFailsOnAGatewayRefusal(t *testing.T) {
	h := newHarness(t)
	g := loadCommandGoldens(t)
	h.writeS4(t, g.Prior)
	h.c.Sidecar = processSidecar(t, "export_write")
	if code := h.c.Export(context.Background(), "kb1", nil); code != 1 ||
		!strings.HasPrefix(h.stderr.String(), "fork-abstain: gateway_refused: doc1: ") {
		t.Fatalf("exit %d %q", code, h.stderr.String())
	}
	if h.s4(t) != g.Prior || !h.unlocked(t) {
		t.Fatal("written or lock kept")
	}
}

// AB-16: an A/B whose sidecar asks for a crop outside the admitted set is
// refused (403) and the command fails: S5 still absent, the lock released.
func TestABFailsOnAGatewayRefusal(t *testing.T) {
	h := newHarness(t)
	h.writeS4(t, labelledS4(labelled(`"k1"`, `"merge"`)))
	h.c.Sidecar = processSidecar(t, "ab_outside")
	h.c.GetObject = func(context.Context, string, string) ([]byte, error) { return []byte("png"), nil }
	h.c.ObjectExists = func(context.Context, string, string) (bool, error) { return true, nil }
	if code := h.c.AB(context.Background(), "kb1", "", "English"); code != 1 ||
		!strings.HasPrefix(h.stderr.String(), "fork-abstain: gateway_refused: kb1: ") {
		t.Fatalf("exit %d %q", code, h.stderr.String())
	}
	if _, err := os.Stat(filepath.Join(h.dir, "kb1.abtest.json")); !os.IsNotExist(err) || !h.unlocked(t) {
		t.Fatal("S5 written or lock kept")
	}
}
