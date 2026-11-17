package document

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"reflect"
	"strings"
	"sync"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/forksettings"
	"ragflow/internal/forksettings/validate"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/service"

	"gorm.io/gorm"
)

type fakeForkValidator struct {
	answer *validate.Answer
	calls  []validate.Request
}

func (f *fakeForkValidator) Validate(_ context.Context, req validate.Request) (*validate.Answer, error) {
	f.calls = append(f.calls, req)
	if f.answer == nil {
		return nil, errors.New("fake validator: no answer")
	}
	return f.answer, nil
}

func useDocumentValidator(t *testing.T, v validate.Validator) {
	t.Helper()
	previous := validate.Validators
	validate.Validators = func() (validate.Validator, error) { return v, nil }
	t.Cleanup(func() { validate.Validators = previous })
}

// patchAnswer is UpdateDocumentReq's success for body: the body itself and
// the model attributes the route reads.
func patchAnswer(t *testing.T, body string) *validate.Answer {
	t.Helper()
	var raw map[string]json.RawMessage
	if err := json.Unmarshal([]byte(body), &raw); err != nil {
		t.Fatal(err)
	}
	model := &validate.DocumentModel{}
	if v, ok := raw["name"]; ok {
		var s string
		_ = json.Unmarshal(v, &s)
		model.Name = &s
	}
	if v, ok := raw["chunk_method"]; ok {
		var s string
		_ = json.Unmarshal(v, &s)
		model.ChunkMethod = &s
	}
	if v, ok := raw["enabled"]; ok {
		n := json.Number(v)
		model.Enabled = &n
	}
	if v, ok := raw["meta_fields"]; ok {
		model.MetaFields = v
	}
	return &validate.Answer{Kind: validate.DocumentUpdate, OK: true, DocumentBody: json.RawMessage(body), Model: model}
}

// forkPatchFixture is the reparse fixture with kb-1 a fork-profile dataset
// and doc-1 a parsed document stored with Go's general and its fork row.
func forkPatchFixture(t *testing.T, row string) *reparseFixture {
	t.Helper()
	f := newReparseFixture(t)
	f.forkDataset("kb-1")
	f.document("doc-1", "kb-1")
	if err := f.db.Model(&entity.Document{}).Where("id = ?", "doc-1").Update("parser_id", "general").Error; err != nil {
		t.Fatal(err)
	}
	if row != "" {
		if err := f.db.Create(&entity.ForkDocumentConfig{DocID: "doc-1", KbID: "kb-1"}).Error; err != nil {
			t.Fatal(err)
		}
		if err := f.db.Exec("UPDATE fork_document_config SET parser_config = ? WHERE doc_id = ?", row, "doc-1").Error; err != nil {
			t.Fatal(err)
		}
	}
	return f
}

func (f *reparseFixture) forkRow() string {
	f.t.Helper()
	var texts []string
	if err := f.db.Table("fork_document_config").Where("doc_id = ?", "doc-1").Pluck("parser_config", &texts).Error; err != nil {
		f.t.Fatal(err)
	}
	return strings.Join(texts, "|")
}

func (f *reparseFixture) forkPatch(body string) (*UpdateDatasetDocumentResponse, error) {
	f.t.Helper()
	v := &fakeForkValidator{answer: patchAnswer(f.t, body)}
	useDocumentValidator(f.t, v)
	resp, err := f.svc.UpdateForkDocument(f.t.Context(), "tenant-1", "kb-1", "doc-1", nil, []byte(body))
	if len(v.calls) != 1 || v.calls[0].Kind != validate.DocumentUpdate || string(v.calls[0].Body) != body || v.calls[0].DatasetID != "" {
		f.t.Fatalf("validator calls = %+v", v.calls)
	}
	return resp, err
}

func forkRouteError(t *testing.T, err error) *validate.RouteError {
	t.Helper()
	var r *validate.RouteError
	if !errors.As(err, &r) {
		t.Fatalf("error %v is not a route answer", err)
	}
	return r
}

// TestForkPatchMergesIntoTheDocumentRow pins the PATCH's config write: the
// fork's merge into the existing fork row (number tokens kept, stored keys
// kept), without a reset or an admission.
func TestForkPatchMergesIntoTheDocumentRow(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":128,"keep":{"x":1.0},"layout_recognize":"DeepDOC"}`)
	if _, err := f.forkPatch(`{"parser_config":{"chunk_token_num":256,"keep":{"y":2.0}}}`); err != nil {
		t.Fatalf("PATCH = %v", err)
	}
	if got := f.forkRow(); got != `{"chunk_token_num":256,"keep":{"x":1.0,"y":2.0},"layout_recognize":"DeepDOC"}` {
		t.Fatalf("fork row = %s", got)
	}
	if got := f.log.String(); got != "" {
		t.Fatalf("a config-only PATCH reset: %s", got)
	}
}

// TestForkPatchEchoedForkIDIsNoChange pins plan v2.1 G-N2 on the PATCH: the
// fork UI's chunk_method naive against Go's stored general is the same method
// (no lease, admission, purge or reset; the row's parser stays general), and
// the method's defaults are only added under the stored keys (F-SET-1).
func TestForkPatchEchoedForkIDIsNoChange(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7,"layout_recognize":"Docling"}`)
	if _, err := f.forkPatch(`{"chunk_method":"naive"}`); err != nil {
		t.Fatalf("PATCH = %v", err)
	}
	if got := f.log.String(); got != "" {
		t.Fatalf("the echoed id reset the document: %s", got)
	}
	doc, err := f.svc.documentDAO.GetByID(t.Context(), f.db, "doc-1")
	if err != nil || doc.ParserID != "general" || doc.ChunkNum != 10 {
		t.Fatalf("document = %+v, %v; want it untouched", doc, err)
	}
	row, _ := forksettings.DecodeConfig([]byte(f.forkRow()))
	if row["chunk_token_num"] != json.Number("7") || row["layout_recognize"] != "Docling" || row["delimiter"] == nil {
		t.Fatalf("row = %v; want the stored keys with the defaults added", row)
	}
}

// TestForkPatchChunkMethodSwitch pins a method switch: the reset path (lease,
// admission of the would-be document, purge, reset to Go's id for the
// method), and the row keeps its stored keys with only missing defaults
// added (F-SET-1, lab fix).
func TestForkPatchChunkMethodSwitch(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7,"layout_recognize":"Docling"}`)
	if _, err := f.forkPatch(`{"chunk_method":"book"}`); err != nil {
		t.Fatalf("PATCH = %v", err)
	}
	if got := f.log.String(); got != "lease doc-1, admit doc-1, purge doc-1, release doc-1" {
		t.Fatalf("order = %s", got)
	}
	if rec := f.admitter.calls[0].records[0]; rec["parser_id"] != "book" {
		t.Fatalf("admitted record parser = %v; want book", rec["parser_id"])
	}
	doc, err := f.svc.documentDAO.GetByID(t.Context(), f.db, "doc-1")
	if err != nil || doc.ParserID != "book" || doc.ChunkNum != 0 || doc.Progress != 0 {
		t.Fatalf("document after the reset = %+v, %v", doc, err)
	}
	row, _ := forksettings.DecodeConfig([]byte(f.forkRow()))
	defaults, _ := forksettings.GetParserConfig("book", nil, forksettings.ProductionEnv())
	if row["chunk_token_num"] != json.Number("7") || row["layout_recognize"] != "Docling" {
		t.Fatalf("row = %v; want the stored keys kept", row)
	}
	for k := range defaults {
		if _, ok := row[k]; !ok {
			t.Fatalf("row = %v lacks book's default %s", row, k)
		}
	}
	if _, ok := defaults["layout_recognize"]; ok || len(row) != len(defaults)+2 {
		t.Fatalf("row has %d keys; want book's %d defaults plus the two stored keys book has no default for", len(row), len(defaults))
	}
}

// TestForkPatchConfigTriggeredReset pins a reset the config triggers (an
// ocr_override change): the write, then the reset under the lease, the
// document keeping its parser.
func TestForkPatchConfigTriggeredReset(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	if _, err := f.forkPatch(`{"parser_config":{"ocr_override":{"scan_policy":"force"}}}`); err != nil {
		t.Fatalf("PATCH = %v", err)
	}
	if got := f.log.String(); got != "lease doc-1, admit doc-1, purge doc-1, release doc-1" {
		t.Fatalf("order = %s", got)
	}
	doc, err := f.svc.documentDAO.GetByID(t.Context(), f.db, "doc-1")
	if err != nil || doc.ParserID != "general" || doc.ChunkNum != 0 {
		t.Fatalf("document = %+v, %v", doc, err)
	}
	if !strings.Contains(f.forkRow(), `"scan_policy":"force"`) {
		t.Fatalf("row = %s", f.forkRow())
	}
}

// TestForkPatchRefusesBeforeWriting pins the answers that write nothing:
// the active prior parse refused before the config write (F-SET-10, the
// fork's message), a refused admission, a pipeline (F20), and a document
// without its fork row (no partial row is ever created).
func TestForkPatchRefusesBeforeWriting(t *testing.T) {
	for name, c := range map[string]struct {
		body    string
		prepare func(f *reparseFixture)
		message string
		row     string
		// noLease: refused before the lease and the admission (F20 at write time).
		noLease bool
	}{
		"prior parse active": {body: `{"name":"renamed.pdf","chunk_method":"book","parser_config":{"chunk_token_num":9}}`,
			prepare: func(f *reparseFixture) {
				if err := f.db.Model(&entity.IngestionTask{}).Where("document_id = ?", "doc-1").Update("status", common.RUNNING).Error; err != nil {
					f.t.Fatal(err)
				}
			}, message: errForkPriorParse},
		"admission refused": {body: `{"name":"renamed.pdf","chunk_method":"book"}`,
			prepare: func(f *reparseFixture) { f.admitter.refuse["doc-1"] = []string{"parser:book/DeepDOC"} },
			message: "stage not admitted: parser:book/DeepDOC"},
		"pipeline": {body: `{"pipeline_id":"0123456789abcdef0123456789abcdef","name":"renamed.pdf"}`,
			message: "custom pipelines are refused in fork-profile datasets", noLease: true},
		"no fork row": {body: `{"parser_config":{"chunk_token_num":9},"name":"renamed.pdf"}`, row: "-",
			message: "document has no fork configuration row"},
	} {
		t.Run(name, func(t *testing.T) {
			row := `{"chunk_token_num":7}`
			if c.row == "-" {
				row = ""
			}
			f := forkPatchFixture(t, row)
			if c.prepare != nil {
				c.prepare(f)
			}
			before, beforeRow := f.snapshot(), f.forkRow()
			_, err := f.forkPatch(c.body)
			r := forkRouteError(t, err)
			if r.Code != common.CodeDataError || !strings.Contains(r.Message, c.message) {
				t.Fatalf("answer = %+v; want 102 containing %q", r, c.message)
			}
			if f.snapshot() != before || f.forkRow() != beforeRow || len(f.purger.docs) != 0 || f.locks.heldCount() != 0 {
				t.Fatalf("the refusal wrote, purged or kept a lease (purges %v)", f.purger.docs)
			}
			if c.noLease && f.log.String() != "" {
				t.Fatalf("refused after %s; want before any lease", f.log.String())
			}
		})
	}
}

// TestForkPatchAnswersInTheForksOrder pins update_document's order: the
// null-name refusal and an uncaught exception before the ownership checks,
// the ownership messages, then UpdateDocumentReq's message.
func TestForkPatchAnswersInTheForksOrder(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	nameRefusal := &validate.Answer{Kind: validate.DocumentUpdate, Stage: validate.StageName,
		Message: "Field: <name> - Message: <Input should be a valid string> - Value: <None>"}
	modelRefusal := &validate.Answer{Kind: validate.DocumentUpdate, Stage: validate.StageModel, Message: "Field: <enabled> - Message: <x>"}
	exception := &validate.Answer{Kind: validate.DocumentUpdate, Error: &validate.ForkError{Repr: "BadRequest()", Str: "", Code: json.RawMessage(`400`)}}
	for _, c := range []struct {
		answer          *validate.Answer
		tenant, kb, doc string
		code            common.ErrorCode
		message         string
	}{
		{nameRefusal, "tenant-2", "kb-1", "doc-1", common.CodeDataError, nameRefusal.Message},
		{exception, "tenant-2", "kb-1", "doc-1", common.CodeExceptionError, "BadRequest()"},
		{modelRefusal, "tenant-2", "kb-1", "doc-1", common.CodeDataError, "you don't own the dataset"},
		{modelRefusal, "tenant-1", "kb-1", "doc-x", common.CodeDataError, "the dataset doesn't own the document"},
		{modelRefusal, "tenant-1", "kb-1", "doc-1", common.CodeDataError, modelRefusal.Message},
	} {
		useDocumentValidator(t, &fakeForkValidator{answer: c.answer})
		_, err := f.svc.UpdateForkDocument(t.Context(), c.tenant, c.kb, c.doc, nil, []byte(`{}`))
		if r := forkRouteError(t, err); r.Code != c.code || r.Message != c.message {
			t.Errorf("%s/%s/%s: answer = %+v; want %d %q", c.tenant, c.kb, c.doc, r, c.code, c.message)
		}
	}
}

// TestApplyKBCopiesTheDatasetKeys pins apply_kb (Gate F F18): the dataset
// config's llm_id, enable_metadata and metadata are merged into the fork row
// (other keys kept); a document without its row is refused; a dataset
// without a fork profile is left alone.
func TestApplyKBCopiesTheDatasetKeys(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7,"llm_id":"old","metadata":{"a":1}}`)
	if err := f.db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?",
		`{"llm_id":"kb-chat","enable_metadata":true,"metadata":{"b":2},"chunk_token_num":512}`, "kb-1").Error; err != nil {
		t.Fatal(err)
	}
	doc, err := f.svc.documentDAO.GetByID(t.Context(), f.db, "doc-1")
	if err != nil {
		t.Fatal(err)
	}
	if err := applyForkKB(t.Context(), doc); err != nil {
		t.Fatalf("applyForkKB = %v", err)
	}
	row, _ := forksettings.DecodeConfig([]byte(f.forkRow()))
	if row["llm_id"] != "kb-chat" || row["enable_metadata"] != true || row["chunk_token_num"] != json.Number("7") {
		t.Fatalf("row = %v", row)
	}
	// The fork's update_parser_config merges a dict into the row's dict.
	if meta, _ := json.Marshal(row["metadata"]); string(meta) != `{"a":1,"b":2}` {
		t.Fatalf("metadata = %s", meta)
	}

	if err := f.db.Where("doc_id = ?", "doc-1").Delete(&entity.ForkDocumentConfig{}).Error; err != nil {
		t.Fatal(err)
	}
	if err := applyForkKB(t.Context(), doc); !errors.Is(err, dao.ErrNoDocumentConfig) {
		t.Fatalf("applyForkKB without a row = %v", err)
	}
	if f.forkRow() != "" {
		t.Fatal("apply_kb created a row")
	}

	ensureTestTenantOwner(t, "tenant-1", "tenant-1")
	insertTestKB(t, "kb-plain", "tenant-1", 0, 0, 0)
	if err := applyForkKB(t.Context(), &entity.Document{ID: "doc-p", KbID: "kb-plain"}); err != nil {
		t.Fatalf("applyForkKB on a plain dataset = %v", err)
	}
}

// TestIngestWithApplyKBWritesTheForkRow pins apply_kb's place in the ingest
// request: a re-parse with apply_kb copies the dataset keys into the fork row
// before the enqueue; without apply_kb the row is left as it is.
func TestIngestWithApplyKBWritesTheForkRow(t *testing.T) {
	for _, applyKB := range []bool{false, true} {
		f := forkPatchFixture(t, `{"chunk_token_num":7,"llm_id":"old"}`)
		if err := f.db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?",
			`{"llm_id":"kb-chat","enable_metadata":true,"metadata":{"b":2}}`, "kb-1").Error; err != nil {
			t.Fatal(err)
		}
		// The upstream columns rc3's apply_kb would merge (an Extractor node
		// without llm_id, the dataset's llm_id): a fork document's stay as
		// they are, its config is the fork row only (D15 §4, L18/L31).
		upstream := `{"Extractor:Keys":{"llm_id":""}}`
		if err := f.db.Exec("UPDATE knowledgebase SET parser_config = ? WHERE id = ?", `{"llm_id":"kb-upstream"}`, "kb-1").Error; err != nil {
			t.Fatal(err)
		}
		if err := f.db.Exec("UPDATE document SET parser_config = ? WHERE id = ?", upstream, "doc-1").Error; err != nil {
			t.Fatal(err)
		}
		code, err := f.svc.Ingest(documentTestContextFor(t.Context(), "tenant-1"), &IngestDocumentRequest{DocIDs: []string{"doc-1"}, Run: "1", Delete: true, ApplyKB: applyKB})
		if code != common.CodeSuccess || err != nil {
			t.Fatalf("apply_kb=%v: Ingest = %v, %v", applyKB, code, err)
		}
		want := `{"chunk_token_num":7,"llm_id":"old"}`
		if applyKB {
			want = `{"chunk_token_num":7,"enable_metadata":true,"llm_id":"kb-chat","metadata":{"b":2}}`
		}
		if got := f.forkRow(); got != want {
			t.Fatalf("apply_kb=%v: row = %s, want %s", applyKB, got, want)
		}
		if len(f.publisher.messages) != 1 {
			t.Fatalf("apply_kb=%v: enqueued %d", applyKB, len(f.publisher.messages))
		}
		var column []string
		if err := f.db.Table("document").Where("id = ?", "doc-1").Pluck("parser_config", &column).Error; err != nil || len(column) != 1 || column[0] != upstream {
			t.Fatalf("apply_kb=%v: document.parser_config = %v, %v; want it untouched", applyKB, column, err)
		}
	}
}

// TestIngestWithApplyKBRefusesBeforeTheClear pins apply_kb's lab refusal (a
// fork document without its fork row) before RerunWithDelete's clear: the
// prior output, counters and task stay, nothing is enqueued.
func TestIngestWithApplyKBRefusesBeforeTheClear(t *testing.T) {
	f := forkPatchFixture(t, "")
	code, err := f.svc.Ingest(documentTestContextFor(t.Context(), "tenant-1"), &IngestDocumentRequest{DocIDs: []string{"doc-1"}, Run: "1", Delete: true, ApplyKB: true})
	if code == common.CodeSuccess || err == nil || !strings.Contains(err.Error(), dao.ErrNoDocumentConfig.Error()) {
		t.Fatalf("Ingest = %v, %v; want the missing-row refusal", code, err)
	}
	if got := f.log.String(); strings.Contains(got, "purge") || strings.Contains(got, "enqueue") {
		t.Fatalf("the refused apply_kb cleared the prior output: %s", got)
	}
	doc, err := f.svc.documentDAO.GetByID(t.Context(), f.db, "doc-1")
	if err != nil || doc.ChunkNum != 10 || doc.TokenNum != 30 {
		t.Fatalf("document = %+v, %v; want its counters kept", doc, err)
	}
	if len(f.publisher.messages) != 0 {
		t.Fatalf("enqueued %d", len(f.publisher.messages))
	}
}

// TestForkPatchRenamesAndToggles pins the PATCH's rename and enabled writes on
// the fork path: the row is renamed and its status set, with no reset.
func TestForkPatchRenamesAndToggles(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	if _, err := f.forkPatch(`{"name":"renamed.pdf"}`); err != nil {
		t.Fatalf("rename = %v", err)
	}
	if _, err := f.forkPatch(`{"enabled":0}`); err != nil {
		t.Fatalf("disable = %v", err)
	}
	doc, err := f.svc.documentDAO.GetByID(t.Context(), f.db, "doc-1")
	if err != nil || doc.Name == nil || *doc.Name != "renamed.pdf" || doc.Status == nil || *doc.Status != "0" {
		t.Fatalf("document = %+v, %v", doc, err)
	}
	if got := f.log.String(); got != "" || f.forkRow() != `{"chunk_token_num":7}` {
		t.Fatalf("rename/toggle reset (%s) or wrote the config (%s)", got, f.forkRow())
	}
}

// renameQdrant is a stub Qdrant behind the real adapter: the collection's
// existence, the rename probe's scroll points, or a failing server. Points
// in later, when set, answer every scroll after the first (a run indexing
// the document between two probes). The tenant's metadata collection is
// absent and accepts its creation and point writes. Every request is
// recorded, so a payload write would show.
type renameQdrant struct {
	mu     sync.Mutex
	exists bool
	points []any
	later  []any
	down   bool
	calls  []string
	scroll int
}

func (q *renameQdrant) engine(t *testing.T) *qdrant.DocEngine {
	t.Helper()
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		q.mu.Lock()
		defer q.mu.Unlock()
		q.calls = append(q.calls, r.Method+" "+r.URL.Path)
		var result any
		switch {
		case q.down:
			http.Error(w, "down", http.StatusInternalServerError)
			return
		case r.Method == http.MethodGet && r.URL.Path == "/collections/ragflow_tenant-1/exists":
			result = map[string]any{"exists": q.exists}
		case r.Method == http.MethodPost && r.URL.Path == "/collections/ragflow_tenant-1/points/scroll":
			q.scroll++
			points := q.points
			if q.later != nil && q.scroll > 1 {
				points = q.later
			}
			result = map[string]any{"points": points, "next_page_offset": nil}
		case r.Method == http.MethodGet && r.URL.Path == "/collections/ragflow_doc_meta_tenant-1/exists":
			result = map[string]any{"exists": false}
		case r.Method == http.MethodPut && strings.HasPrefix(r.URL.Path, "/collections/ragflow_doc_meta_tenant-1"):
			result = true
		default:
			http.Error(w, "unexpected", http.StatusInternalServerError)
			return
		}
		_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": result})
	}))
	t.Cleanup(server.Close)
	client, err := qdrant.NewClient(server.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	return qdrant.NewDocEngine(client, func(context.Context, string) error { return nil })
}

// TestForkPatchRenameOnQdrant pins the fork PATCH's rename with the real
// qdrant adapter: the fork renames SQL only when the tenant text collection
// is missing or holds no point of the document (document_api_service.py:54-70),
// which the lab serves; a document with indexed chunks (the fork rewrites
// their title tokens and text-lexical vectors) and a failed probe are
// refused before any write: the document and file names stay, nothing else
// of the PATCH runs, and no payload reaches Qdrant. The PATCH probes once,
// before meta_fields, and the rename applies that answer: when a second
// probe would find points (a run indexing between them), the metadata write
// is not followed by a refusal (review_f_e_fix finding 1).
func TestForkPatchRenameOnQdrant(t *testing.T) {
	indexed := []any{map[string]any{"id": 1, "payload": map[string]any{"id": "c1", "kb_id": "kb-1", "doc_id": "doc-1"}}}
	probe := []string{"GET /collections/ragflow_tenant-1/exists", "POST /collections/ragflow_tenant-1/points/scroll"}
	metaExists := "GET /collections/ragflow_doc_meta_tenant-1/exists"
	for name, c := range map[string]struct {
		q       *renameQdrant
		refusal string
		meta    bool
		calls   []string
	}{
		"no collection":   {q: &renameQdrant{}, calls: probe[:1]},
		"no points":       {q: &renameQdrant{exists: true}, calls: probe},
		"indexed chunks":  {q: &renameQdrant{exists: true, points: indexed}, refusal: "fork_rename_indexed", calls: probe},
		"engine refusing": {q: &renameQdrant{down: true}, refusal: "check the document's indexed chunks", calls: probe[:1]},
		"indexed after the probe": {q: &renameQdrant{exists: true, later: indexed}, meta: true, calls: append(append([]string{}, probe...),
			metaExists, metaExists, metaExists, metaExists, "PUT /collections/ragflow_doc_meta_tenant-1",
			metaExists, metaExists, metaExists, "PUT /collections/ragflow_doc_meta_tenant-1",
			"PUT /collections/ragflow_doc_meta_tenant-1/points", metaExists)},
	} {
		t.Run(name, func(t *testing.T) {
			f := forkPatchFixture(t, `{"chunk_token_num":7}`)
			f.svc.docEngine = c.q.engine(t)
			fileID, docID := "file-1", "doc-1"
			for _, row := range []any{
				&entity.File{ID: fileID, ParentID: "root", TenantID: "tenant-1", CreatedBy: "tenant-1", Name: "doc-1.pdf", Type: "pdf"},
				&entity.File2Document{ID: "f2d-1", FileID: &fileID, DocumentID: &docID},
			} {
				if err := f.db.Create(row).Error; err != nil {
					t.Fatal(err)
				}
			}
			body := `{"name":"renamed.pdf","parser_config":{"chunk_token_num":9}}`
			if c.refusal != "" || c.meta {
				// meta_fields runs before the rename on the fork's path: with a
				// metadata service on the same Qdrant its write shows as a
				// request, so a refusal must come before it.
				f.svc.metadataSvc = service.NewMetadataServiceForTest(dao.NewKnowledgebaseDAO(), f.svc.docEngine)
				body = `{"name":"renamed.pdf","meta_fields":{"author":"x"},"parser_config":{"chunk_token_num":9}}`
			}
			_, err := f.forkPatch(body)
			doc, derr := f.svc.documentDAO.GetByID(t.Context(), f.db, "doc-1")
			var file entity.File
			if ferr := f.db.First(&file, "id = ?", fileID).Error; derr != nil || ferr != nil {
				t.Fatal(derr, ferr)
			}
			if c.refusal == "" {
				if err != nil {
					t.Fatalf("rename = %v", err)
				}
				if *doc.Name != "renamed.pdf" || file.Name != "renamed.pdf" || f.forkRow() != `{"chunk_token_num":9}` {
					t.Fatalf("document %q file %q row %s", *doc.Name, file.Name, f.forkRow())
				}
			} else {
				if r := forkRouteError(t, err); r.Code != common.CodeDataError || !strings.Contains(r.Message, c.refusal) {
					t.Fatalf("answer = %+v; want 102 containing %q", r, c.refusal)
				}
				if *doc.Name != "doc-1.pdf" || file.Name != "doc-1.pdf" || f.forkRow() != `{"chunk_token_num":7}` {
					t.Fatalf("the refusal wrote: document %q file %q row %s", *doc.Name, file.Name, f.forkRow())
				}
			}
			if !reflect.DeepEqual(c.q.calls, c.calls) {
				t.Fatalf("qdrant requests = %v; want %v (no payload write)", c.q.calls, c.calls)
			}
		})
	}
}

// probelessQdrant reports the qdrant type without DocumentChunksIndexed (a
// wrapper, say); its UpdateChunks records the rename it would receive.
type probelessQdrant struct{ sourceAvailabilityDocEngine }

func (*probelessQdrant) GetType() string { return "qdrant" }

// TestRenameFailsClosedWithoutTheProbe pins checkRename's fail-closed rule:
// a qdrant engine that cannot report indexed chunks refuses the rename
// before the SQL write instead of reaching the engine's refusal after it.
func TestRenameFailsClosedWithoutTheProbe(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	engine := &probelessQdrant{}
	f.svc.docEngine = engine
	doc, err := f.svc.documentDAO.GetByID(t.Context(), f.db, "doc-1")
	if err != nil {
		t.Fatal(err)
	}
	if err := f.svc.updateDocumentNameOnly(t.Context(), doc, &entity.Knowledgebase{ID: doc.KbID, TenantID: "tenant-1"}, "renamed.pdf"); err == nil || !strings.Contains(err.Error(), "cannot report indexed chunks") {
		t.Fatalf("rename = %v; want the fail-closed refusal", err)
	}
	after, err := f.svc.documentDAO.GetByID(t.Context(), f.db, "doc-1")
	if err != nil || *after.Name != "doc-1.pdf" || len(engine.updateValues) != 0 {
		t.Fatalf("document %q, engine updates %v, %v", *after.Name, engine.updateValues, err)
	}
}

// TestRenameOfAnUpstreamDatasetOnQdrantRewritesTitles pins site 8 (D1k): a
// dataset without a fork profile on qdrant has its own store, so the rename
// asks no fork probe and takes upstream's path, which rewrites the chunks'
// title fields.
func TestRenameOfAnUpstreamDatasetOnQdrantRewritesTitles(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	if err := f.db.Where("kb_id = ?", "kb-1").Delete(&entity.ForkDatasetProfile{}).Error; err != nil {
		t.Fatal(err)
	}
	engine := &probelessQdrant{}
	f.svc.docEngine = engine
	doc, err := f.svc.documentDAO.GetByID(t.Context(), f.db, "doc-1")
	if err != nil {
		t.Fatal(err)
	}
	if err := f.svc.updateDocumentNameOnly(t.Context(), doc, &entity.Knowledgebase{ID: doc.KbID, TenantID: "tenant-1"}, "renamed.pdf"); err != nil {
		t.Fatalf("rename = %v", err)
	}
	after, err := f.svc.documentDAO.GetByID(t.Context(), f.db, "doc-1")
	if err != nil || *after.Name != "renamed.pdf" {
		t.Fatalf("document %v, %v", after, err)
	}
	if len(engine.updateValues) != 1 || engine.updateValues[0]["docnm_kwd"] != "renamed.pdf" {
		t.Fatalf("engine updates %v; want the title rewrite", engine.updateValues)
	}
}

// TestForkPatchSwitchToNaiveStoresGeneral pins the reset's parser id: the
// fork's naive is stored as Go's general (BuiltinParserAliases).
func TestForkPatchSwitchToNaiveStoresGeneral(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	if err := f.db.Model(&entity.Document{}).Where("id = ?", "doc-1").Update("parser_id", "book").Error; err != nil {
		t.Fatal(err)
	}
	if _, err := f.forkPatch(`{"chunk_method":"naive","parser_config":{"chunk_token_num":9}}`); err != nil {
		t.Fatalf("PATCH = %v", err)
	}
	doc, err := f.svc.documentDAO.GetByID(t.Context(), f.db, "doc-1")
	if err != nil || doc.ParserID != "general" {
		t.Fatalf("document parser = %q, %v; want general", doc.ParserID, err)
	}
	// The admission worker sees the fork's vocabulary (forkrun translates at
	// that boundary), whichever id the would-be document carries.
	if rec := f.admitter.calls[0].records[0]; rec["parser_id"] != "naive" {
		t.Fatalf("admitted parser = %v; want the fork's naive", rec["parser_id"])
	}
}

// enrichmentMarkers returns doc-1's enrichment-due markers.
func (f *reparseFixture) enrichmentMarkers() []entity.Task {
	f.t.Helper()
	var rows []entity.Task
	if err := f.db.Where("doc_id = ? AND task_type = ?", "doc-1", forkrun.EnrichmentBackfillTaskType).Find(&rows).Error; err != nil {
		f.t.Fatal(err)
	}
	return rows
}

// TestForkPatchMarksTheEnrichmentDue pins M1 (design S6 §5): a PATCH that
// changes an enrichment key writes the document's marker in the config's
// transaction, whatever the run state (no DONE gate); a config write that
// fails takes the marker with it.
func TestForkPatchMarksTheEnrichmentDue(t *testing.T) {
	for _, status := range []string{common.COMPLETED, common.RUNNING} {
		t.Run(status, func(t *testing.T) {
			f := forkPatchFixture(t, `{"chunk_token_num":7}`)
			if err := f.db.Model(&entity.IngestionTask{}).Where("document_id = ?", "doc-1").Update("status", status).Error; err != nil {
				t.Fatal(err)
			}
			if _, err := f.forkPatch(`{"parser_config":{"artifact_enrichment_enabled":true}}`); err != nil {
				t.Fatalf("PATCH = %v", err)
			}
			if markers := f.enrichmentMarkers(); len(markers) != 1 || markers[0].Progress != 0 || markers[0].RetryCount != 0 {
				t.Fatalf("markers = %+v; want one due marker", markers)
			}
			if !strings.Contains(f.forkRow(), `"artifact_enrichment_enabled":true`) {
				t.Fatalf("config %s; want the key stored", f.forkRow())
			}
		})
	}
	t.Run("config write fails", func(t *testing.T) {
		f := forkPatchFixture(t, `{"chunk_token_num":7}`)
		f.hook("update", func(tx *gorm.DB) {
			if tx.Statement.Table == "fork_document_config" {
				_ = tx.AddError(errors.New("injected config write failure"))
			}
		})
		before := f.forkRow()
		if _, err := f.forkPatch(`{"parser_config":{"artifact_enrichment_enabled":true}}`); err == nil {
			t.Fatal("PATCH succeeded; want the injected failure")
		}
		if markers := f.enrichmentMarkers(); len(markers) != 0 || f.forkRow() != before {
			t.Fatalf("markers %d, config %s; want neither written", len(markers), f.forkRow())
		}
	})
}

// TestForkPatchWithoutAnEnrichmentChangeMarksNothing pins M2: a PATCH of
// another key, or one that resends an enrichment key's stored value, writes no
// marker.
func TestForkPatchWithoutAnEnrichmentChangeMarksNothing(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7,"artifact_heading_prefix_enabled":true}`)
	if _, err := f.forkPatch(`{"parser_config":{"chunk_token_num":9}}`); err != nil {
		t.Fatalf("PATCH = %v", err)
	}
	if _, err := f.forkPatch(`{"parser_config":{"artifact_heading_prefix_enabled":true}}`); err != nil {
		t.Fatalf("PATCH = %v", err)
	}
	if markers := f.enrichmentMarkers(); len(markers) != 0 {
		t.Fatalf("markers = %+v; want none", markers)
	}
}

// TestForkPatchTwiceKeepsOneMarker pins M3: a second enrichment change before
// the pass ran refreshes the one marker (new revision, its attempts' cost
// reset: unit 4 pin 42).
func TestForkPatchTwiceKeepsOneMarker(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	if _, err := f.forkPatch(`{"parser_config":{"artifact_enrichment_enabled":true}}`); err != nil {
		t.Fatalf("PATCH = %v", err)
	}
	first := f.enrichmentMarkers()
	if len(first) != 1 {
		t.Fatalf("markers = %d", len(first))
	}
	if err := f.db.Model(&entity.Task{}).Where("id = ?", first[0].ID).UpdateColumn("process_duration", 90).Error; err != nil {
		t.Fatal(err)
	}
	if _, err := f.forkPatch(`{"parser_config":{"artifact_heading_prefix_enabled":true}}`); err != nil {
		t.Fatalf("PATCH = %v", err)
	}
	second := f.enrichmentMarkers()
	if len(second) != 1 || second[0].ID != first[0].ID || second[0].ProcessDuration != 0 || *second[0].ChunkIDs == *first[0].ChunkIDs {
		t.Fatalf("markers %+v after %+v; want one refreshed marker", second, first)
	}
}
