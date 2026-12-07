package dataset

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/forksettings"
	"ragflow/internal/forksettings/validate"
	"ragflow/internal/service"

	"gorm.io/gorm"
)

// fakeValidator answers the queued answers (or errors) in order and records
// every request.
type fakeValidator struct {
	answers []*validate.Answer
	errs    []error
	calls   []validate.Request
}

func (f *fakeValidator) Validate(_ context.Context, req validate.Request) (*validate.Answer, error) {
	f.calls = append(f.calls, validate.Request{Kind: req.Kind, ContentType: req.ContentType,
		Body: append([]byte(nil), req.Body...), DatasetID: req.DatasetID})
	i := len(f.calls) - 1
	if i < len(f.errs) && f.errs[i] != nil {
		return nil, f.errs[i]
	}
	if i >= len(f.answers) {
		return nil, errors.New("fake validator: no answer queued")
	}
	return f.answers[i], nil
}

func useForkValidator(t *testing.T, v validate.Validator) {
	t.Helper()
	previous := validate.Validators
	validate.Validators = func() (validate.Validator, error) { return v, nil }
	t.Cleanup(func() { validate.Validators = previous })
}

// createAnswer is a create dump as CreateDatasetReq answers it: every default
// filled (by alias), with fields over it.
func createAnswer(t *testing.T, fields, ext string) *validate.Answer {
	t.Helper()
	dump := map[string]json.RawMessage{"name": json.RawMessage(`"ds"`), "avatar": json.RawMessage(`null`),
		"description": json.RawMessage(`null`), "embd_id": json.RawMessage(`null`), "permission": json.RawMessage(`"me"`),
		"parse_type": json.RawMessage(`null`), "pipeline_id": json.RawMessage(`null`), "parser_id": json.RawMessage(`null`),
		"parser_config": json.RawMessage(`null`), "auto_metadata_config": json.RawMessage(`null`)}
	var over map[string]json.RawMessage
	if err := json.Unmarshal([]byte(fields), &over); err != nil {
		t.Fatal(err)
	}
	for k, v := range over {
		dump[k] = v
	}
	raw, _ := json.Marshal(dump)
	return &validate.Answer{Kind: validate.DatasetCreate, OK: true, Dump: raw, Ext: json.RawMessage(ext)}
}

func updateAnswer(dump, ext string) *validate.Answer {
	return &validate.Answer{Kind: validate.DatasetUpdate, OK: true, Dump: json.RawMessage(dump), Ext: json.RawMessage(ext)}
}

func routeError(t *testing.T, err error) *validate.RouteError {
	t.Helper()
	var r *validate.RouteError
	if !errors.As(err, &r) {
		t.Fatalf("error %v is not a route answer", err)
	}
	return r
}

func countRows(t *testing.T, db *gorm.DB, model any) int64 {
	t.Helper()
	var n int64
	if err := db.Model(model).Count(&n).Error; err != nil {
		t.Fatal(err)
	}
	return n
}

func forkCreateService(t *testing.T) (*DatasetService, *gorm.DB) {
	t.Helper()
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertCreateDatasetTenant(t, "tenant-1")
	svc := testDatasetCreateService(t)
	svc.docEngine = qdrantTypedDocEngine{}
	forkmodetest.On(t)
	return svc, db
}

// TestCreateForkDatasetStoresTheValidatedDump pins the fork create route
// (Gate F F-e): the raw body and content type go to the validator untouched,
// the profile stores create_with_name's config built from the validator's
// dump (number tokens kept: a 2.0 stays 2.0, F-d deviation 2 closed), the
// owner tenant's llm_id, the fork id translated for storage (naive is stored
// as Go's general), and the answer carries the fork keys.
func TestCreateForkDatasetStoresTheValidatedDump(t *testing.T) {
	svc, db := forkCreateService(t)
	seedCreateDatasetDefaultChatModel(t, db, "tenant-1")
	v := &fakeValidator{answers: []*validate.Answer{createAnswer(t,
		`{"name":"ds-fork","parser_id":"naive","description":"d","parser_config":{"chunk_token_num":512,"delimiter":"\n","overlapped_percent":2.0}}`, `{}`)}}
	useForkValidator(t, v)
	contentType := "application/json"
	body := []byte(`{"name": "ds-fork", "chunk_method": "naive"}`)

	result, err := svc.CreateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "tenant-1", &contentType, body)
	if err != nil {
		t.Fatalf("CreateForkDataset = %v", err)
	}
	if len(v.calls) != 1 || v.calls[0].Kind != validate.DatasetCreate || string(v.calls[0].Body) != string(body) ||
		v.calls[0].ContentType == nil || *v.calls[0].ContentType != contentType || v.calls[0].DatasetID != "" {
		t.Fatalf("validator calls = %+v", v.calls)
	}
	kbID := result["id"].(string)
	var kb entity.Knowledgebase
	if err := db.Where("id = ?", kbID).First(&kb).Error; err != nil || kb.ParserID != "general" || kb.Description == nil || *kb.Description != "d" {
		t.Fatalf("knowledgebase = %+v, %v; want Go's general and the description", kb, err)
	}
	requested, _ := forksettings.DecodeConfig([]byte(`{"chunk_token_num":512,"delimiter":"\n","overlapped_percent":2.0}`))
	want, err := forksettings.DatasetParserConfig("naive", requested, "llm-default", forksettings.ProductionEnv())
	if err != nil {
		t.Fatal(err)
	}
	wantText, _ := json.Marshal(want)
	got := forkProfileText(t, kbID)
	if got != string(wantText) || !strings.Contains(got, `"overlapped_percent":2.0`) {
		t.Fatalf("profile config =\n%s\nwant\n%s", got, wantText)
	}
	if result["chunk_method"] != "naive" || result["fork_profile"] != entity.ForkProfileV1 || result["fork_parser_config"] == nil {
		t.Fatalf("answer = %v; want the fork keys", result)
	}
}

// TestCreateForkDatasetRefusesBeforeWriting pins the create route's answers
// that write nothing: the fork's message with code 101, the fork's ext
// envelope refusal with 102 (inv-176), an exception through
// server_error_response, the validator down by name (F24), the pipeline
// (F20) and a vision reference the lab cannot run (F13).
func TestCreateForkDatasetRefusesBeforeWriting(t *testing.T) {
	for name, c := range map[string]struct {
		answer  *validate.Answer
		err     error
		status  int
		code    common.ErrorCode
		message string
	}{
		"fork message": {answer: &validate.Answer{Kind: validate.DatasetCreate, Stage: validate.StageRequest,
			Message: "Field: <name> - Message: <Field required> - Value: <{}>"},
			status: http.StatusOK, code: common.CodeArgumentError, message: "Field: <name> - Message: <Field required> - Value: <{}>"},
		"ext envelope refusal": {answer: createAnswer(t, `{"name":"x"}`, `{"tenant_id":"t"}`), status: http.StatusOK,
			code: common.CodeDataError, message: "'ext' may only set similarity_threshold, vector_similarity_weight; refused: tenant_id"},
		"ext value out of range": {answer: createAnswer(t, `{"name":"x"}`, `{"vector_similarity_weight":1.5}`), status: http.StatusOK,
			code: common.CodeDataError, message: "'ext.vector_similarity_weight' must be a number between 0 and 1"},
		"exception": {answer: &validate.Answer{Kind: validate.DatasetCreate, Error: &validate.ForkError{Type: "builtins.UnicodeDecodeError",
			Repr: "UnicodeDecodeError('utf-8')", Str: "x", Code: json.RawMessage(`null`)}},
			status: http.StatusOK, code: common.CodeExceptionError, message: "UnicodeDecodeError('utf-8')"},
		"exception 401": {answer: &validate.Answer{Kind: validate.DatasetCreate, Error: &validate.ForkError{Type: "werkzeug.exceptions.Unauthorized",
			Repr: "<Unauthorized>", Str: "x", Code: json.RawMessage(`401`)}},
			status: http.StatusUnauthorized, code: common.CodeUnauthorized, message: "Unauthorized"},
		"validator down": {err: validate.ErrNotConfigured, status: http.StatusOK, code: common.CodeServerError,
			message: "fork settings validator: fork validator: fork_sidecar.validate is not configured"},
		"pipeline": {answer: createAnswer(t, `{"name":"x","pipeline_id":"0123456789abcdef0123456789abcdef"}`, `{}`),
			status: http.StatusOK, code: common.CodeDataError, message: "custom pipelines are refused in fork-profile datasets"},
		"pipeline in ext": {answer: createAnswer(t, `{"name":"x"}`, `{"pipeline_id":"0123456789abcdef0123456789abcdef"}`),
			status: http.StatusOK, code: common.CodeDataError, message: "'ext' may only set similarity_threshold, vector_similarity_weight; refused: pipeline_id"},
		"vision legacy ref": {answer: createAnswer(t, `{"name":"x","parser_config":{"enable_vision_rag":true,"vision_retrieval_id":"colqwen@Builtin"}}`, `{}`),
			status: http.StatusOK, code: common.CodeDataError, message: "Vision retrieval model 'colqwen@Builtin' is not available: the lab runs only model@instance@provider references"},
		"name over the byte limit": {answer: createAnswer(t, `{"name":"`+strings.Repeat("中", 50)+`"}`, `{}`),
			status: http.StatusOK, code: common.CodeDataError, message: "Dataset name length is 50 which is large than 128"},
		"vision without model": {answer: createAnswer(t, `{"name":"x","parser_config":{"enable_vision_rag":true}}`, `{}`),
			status: http.StatusOK, code: common.CodeDataError, message: "Vision RAG requires a vision model."},
	} {
		t.Run(name, func(t *testing.T) {
			svc, db := forkCreateService(t)
			v := &fakeValidator{answers: []*validate.Answer{c.answer}, errs: []error{c.err}}
			useForkValidator(t, v)
			_, err := svc.CreateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "tenant-1", nil, []byte(`{}`))
			r := routeError(t, err)
			if r.Status != c.status || r.Code != c.code || !strings.Contains(r.Message, c.message) {
				t.Fatalf("answer = %+v; want %d/%d containing %q", r, c.status, c.code, c.message)
			}
			if n := countRows(t, db, &entity.Knowledgebase{}) + countRows(t, db, &entity.ForkDatasetProfile{}); n != 0 {
				t.Fatalf("%d rows written; want none", n)
			}
		})
	}
}

// TestCreateForkDatasetResolvesTheVisionReference pins F13's admitted branch:
// a model@instance@provider reference the lab resolves is stored with its
// tenant_model id (the fork's rewrite); a resolver failure names it.
func TestCreateForkDatasetResolvesTheVisionReference(t *testing.T) {
	svc, db := forkCreateService(t)
	previous := forkVisionModelID
	t.Cleanup(func() { forkVisionModelID = previous })
	var asked []string
	forkVisionModelID = func(_ context.Context, tenantID, ref string) (string, error) {
		asked = append(asked, tenantID+" "+ref)
		if ref == "bad@inst@Prov" {
			return "", errors.New("no such instance")
		}
		return "tm-1", nil
	}
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{
		createAnswer(t, `{"name":"v","parser_config":{"enable_vision_rag":true,"vision_retrieval_id":" colqwen@inst@Prov "}}`, `{}`),
		createAnswer(t, `{"name":"w","parser_config":{"enable_vision_rag":true,"vision_retrieval_id":"bad@inst@Prov"}}`, `{}`),
	}})
	result, err := svc.CreateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "tenant-1", nil, []byte(`{}`))
	if err != nil {
		t.Fatal(err)
	}
	stored, _ := forksettings.DecodeConfig([]byte(forkProfileText(t, result["id"].(string))))
	if stored["vision_retrieval_id"] != "colqwen@inst@Prov" || stored["tenant_vision_retrieval_id"] != "tm-1" {
		t.Fatalf("vision ref stored = %v / %v", stored["vision_retrieval_id"], stored["tenant_vision_retrieval_id"])
	}
	_, err = svc.CreateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "tenant-1", nil, []byte(`{}`))
	if r := routeError(t, err); r.Message != "Vision retrieval model 'bad@inst@Prov' is not available: no such instance" {
		t.Fatalf("answer = %+v", r)
	}
	if !reflect.DeepEqual(asked, []string{"tenant-1 colqwen@inst@Prov", "tenant-1 bad@inst@Prov"}) || countRows(t, db, &entity.Knowledgebase{}) != 1 {
		t.Fatalf("resolver asked %v", asked)
	}
}

// forkUpdateFixture is a fork-profile dataset kb-f (owner tenant-1, Go's
// general, a stored fork config) on the qdrant engine.
func forkUpdateFixture(t *testing.T, storedConfig string, chunkNum int64) (*DatasetService, *gorm.DB) {
	t.Helper()
	db := setupDatasetUpdateTestDB(t)
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, "kb-f", "tenant-1", "Fork")
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-f").Updates(map[string]any{
		"parser_id": "general", "chunk_num": chunkNum}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-f", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", storedConfig, "kb-f").Error; err != nil {
		t.Fatal(err)
	}
	svc := testDatasetUpdateService(t)
	svc.docEngine = qdrantTypedDocEngine{}
	forkmodetest.On(t)
	return svc, db
}

func kbRow(t *testing.T, db *gorm.DB, id string) entity.Knowledgebase {
	t.Helper()
	var kb entity.Knowledgebase
	if err := db.Where("id = ?", id).First(&kb).Error; err != nil {
		t.Fatal(err)
	}
	return kb
}

// TestUpdateForkDatasetMergesUnderTheDatasetLock pins the update route: the
// path id and raw body reach the validator; the fork's merge
// (_merge_parser_config: stored keys kept, number tokens kept) is stored in
// the profile; the knowledgebase row is locked before the profile row (L18
// lock order); a chunk_method echo of the stored Go id in the fork's
// vocabulary (naive for general) is no change (G-N2).
func TestUpdateForkDatasetMergesUnderTheDatasetLock(t *testing.T) {
	svc, db := forkUpdateFixture(t, `{"chunk_token_num":128,"keep":{"x":1.0},"layout_recognize":"DeepDOC"}`, 0)
	v := &fakeValidator{answers: []*validate.Answer{updateAnswer(
		`{"parser_id":"naive","description":"new","parser_config":{"chunk_token_num":256,"keep":{"y":2.0}}}`, `{}`)}}
	useForkValidator(t, v)
	var locked []string
	if err := db.Callback().Query().Before("gorm:query").Register("test:fork-update-locks", func(tx *gorm.DB) {
		if _, ok := tx.Statement.Clauses["FOR"]; ok {
			locked = append(locked, tx.Statement.Table)
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Query().Remove("test:fork-update-locks") })

	body := []byte(`{"chunk_method":"naive","description":"new","parser_config":{"chunk_token_num":256,"keep":{"y":2.0}}}`)
	result, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, body)
	if err != nil {
		t.Fatalf("UpdateForkDataset = %v", err)
	}
	if len(v.calls) != 1 || v.calls[0].Kind != validate.DatasetUpdate || v.calls[0].DatasetID != "kb-f" || string(v.calls[0].Body) != string(body) {
		t.Fatalf("validator calls = %+v", v.calls)
	}
	// Upstream's locking permission checker re-reads the dataset row and locks
	// its tenant's owner row (internal/permission, knowledgebase before
	// user_tenant) between the two.
	if !reflect.DeepEqual(locked, []string{"knowledgebase", "knowledgebase", "user_tenant", "fork_dataset_profile"}) {
		t.Fatalf("locked tables in order = %v; want the knowledgebase row first, the profile row last", locked)
	}
	got := forkProfileText(t, "kb-f")
	for _, want := range []string{`"chunk_token_num":256`, `"keep":{"x":1.0,"y":2.0}`, `"layout_recognize":"DeepDOC"`} {
		if !strings.Contains(got, want) {
			t.Fatalf("profile config %s lacks %s", got, want)
		}
	}
	// F-SET-5: a request not about child chunking leaves the parent-child keys alone.
	if strings.Contains(got, "children_delimiter") || strings.Contains(got, "enable_children") {
		t.Fatalf("profile config %s gained parent-child keys", got)
	}
	kb := kbRow(t, db, "kb-f")
	if kb.ParserID != "general" || kb.Description == nil || *kb.Description != "new" {
		t.Fatalf("knowledgebase = parser %q description %v; want general kept, description new", kb.ParserID, kb.Description)
	}
	if result["chunk_method"] != "naive" || result["description"] != "new" {
		t.Fatalf("answer = %v", result)
	}
}

// TestUpdateForkDatasetEchoKeepsTCMOff pins RC-119 on the update route: a
// TCM-shaped profile (parent_child on, children_delimiter "", child chunking
// off at runtime) sent back as read with one unrelated key changed keeps its
// three chunking keys; before the echo guard the round trip switched child
// chunking on.
func TestUpdateForkDatasetEchoKeepsTCMOff(t *testing.T) {
	stored := `{"chunk_token_num":512,"parent_child":{"use_parent_child":true,"children_delimiter":"\n"},"enable_children":false,"children_delimiter":""}`
	svc, _ := forkUpdateFixture(t, stored, 0)
	echo := `{"parser_config":{"chunk_token_num":256,"parent_child":{"use_parent_child":true,"children_delimiter":"\n"},"enable_children":false,"children_delimiter":""}}`
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(echo, `{}`)}})
	if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(echo)); err != nil {
		t.Fatalf("UpdateForkDataset = %v", err)
	}
	var got map[string]any
	if err := json.Unmarshal([]byte(forkProfileText(t, "kb-f")), &got); err != nil {
		t.Fatal(err)
	}
	want := map[string]any{"parent_child": map[string]any{"use_parent_child": true, "children_delimiter": "\n"},
		"enable_children": false, "children_delimiter": ""}
	for k, v := range want {
		if !reflect.DeepEqual(got[k], v) {
			t.Fatalf("profile %s = %#v; want the stored %#v (config %v)", k, got[k], v, got)
		}
	}
	if got["chunk_token_num"] != float64(256) {
		t.Fatalf("profile chunk_token_num = %v; want 256", got["chunk_token_num"])
	}
}

// TestUpdateForkDatasetChunkMethodSwitch pins update_dataset's chunk-method
// block on the profile: a switch without parser_config stores the new
// method's defaults with the stored vision keys and method-independent fork
// keys carried over (the fork's rule, RC-239; F-SET-1 is the document path's)
// and Go's id for the method; audio gets the base defaults (F-SET-11). The
// carried visual_graph_* keys do not change, so a switch alone marks no
// visual graph due.
func TestUpdateForkDatasetChunkMethodSwitch(t *testing.T) {
	// A full stored config (every profile is full after the F-d backfill).
	full, err := forksettings.DatasetParserConfig("naive", map[string]any{"chunk_token_num": json.Number("999"),
		"vision_page_dpi": json.Number("150"), "layout_recognize": "Docling", "symbol_domain": "tcm",
		"visual_graph_enabled": false, "visual_graph_align_k": json.Number("8")}, "llm-default", forksettings.ProductionEnv())
	if err != nil {
		t.Fatal(err)
	}
	fullText, _ := json.Marshal(full)
	svc, db := forkUpdateFixture(t, string(fullText), 0)
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{
		updateAnswer(`{"parser_id":"book"}`, `{}`),
		updateAnswer(`{"parser_id":"audio"}`, `{}`),
	}})
	if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`)); err != nil {
		t.Fatalf("book switch = %v", err)
	}
	stored, _ := forksettings.DecodeConfig([]byte(forkProfileText(t, "kb-f")))
	defaults, _ := forksettings.GetParserConfig("book", nil, forksettings.ProductionEnv())
	if stored["vision_page_dpi"] != json.Number("150") || stored["chunk_token_num"] != defaults["chunk_token_num"] ||
		stored["layout_recognize"] != defaults["layout_recognize"] {
		t.Fatalf("switched config = %v; want book's defaults with the vision key carried", stored)
	}
	if stored["symbol_domain"] != "tcm" || stored["visual_graph_enabled"] != false ||
		stored["visual_graph_align_k"] != json.Number("8") {
		t.Fatalf("switched config = %v; want the method-independent fork keys carried (RC-239)", stored)
	}
	if n := vgMarkers(t, db, "kb-f"); n != 0 {
		t.Fatalf("visual graph due markers after a switch = %d, want 0", n)
	}
	if kb := kbRow(t, db, "kb-f"); kb.ParserID != "book" {
		t.Fatalf("parser_id = %q, want book", kb.ParserID)
	}
	if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`)); err != nil {
		t.Fatalf("audio switch = %v", err)
	}
	stored, _ = forksettings.DecodeConfig([]byte(forkProfileText(t, "kb-f")))
	if _, ok := stored["chunk_token_num"]; ok || stored["vision_page_dpi"] != json.Number("150") {
		t.Fatalf("audio config = %v; want the base defaults with the vision key carried", stored)
	}
	if stored["symbol_domain"] != "tcm" || stored["visual_graph_enabled"] != false {
		t.Fatalf("audio config = %v; want the method-independent fork keys carried (RC-239)", stored)
	}
}

// TestUpdateForkDatasetRefusesBeforeWriting pins the update route's refusals
// that write nothing: the settings page's component-scoped keys before the
// validator; the fork's message (101); the empty request; the fork's
// permission message; the pipeline (F20); the fork's vision guard with
// chunks; and a name taken. The vision write-time rules' refusals are
// TestUpdateForkDatasetVisionRefusesBeforeAnySideEffect's.
func TestUpdateForkDatasetRefusesBeforeWriting(t *testing.T) {
	for name, c := range map[string]struct {
		stored, body string
		chunks       int64
		answer       *validate.Answer
		tenant       string
		code         common.ErrorCode
		message      string
		noValidator  bool
	}{
		"settings page keys": {body: `{"parser_config":{"Parser:Abc":{"x":1}}}`, code: common.CodeDataError,
			message: "fork dataset settings use the fork's parser_config", noValidator: true},
		"fork message": {answer: &validate.Answer{Kind: validate.DatasetUpdate, Stage: validate.StageRequest, Message: "Invalid UUID format"},
			code: common.CodeArgumentError, message: "Invalid UUID format"},
		"nothing to modify": {answer: updateAnswer(`{}`, `{}`), code: common.CodeDataError, message: "no properties were modified"},
		"lacks permission":  {answer: updateAnswer(`{"description":"x"}`, `{}`), tenant: "tenant-2", code: common.CodeDataError, message: "User 'tenant-2' lacks permission for dataset 'kb-f'"},
		"pipeline":          {answer: updateAnswer(`{"pipeline_id":"0123456789abcdef0123456789abcdef"}`, `{}`), code: common.CodeDataError, message: "custom pipelines are refused"},
		"vision flip with chunks": {stored: `{"enable_vision_rag":false}`, chunks: 3, answer: updateAnswer(`{"parser_config":{"enable_vision_rag":true}}`, `{}`),
			code: common.CodeDataError, message: "Cannot enable vision RAG when the dataset already contains 3 chunk(s)."},
		"name taken": {answer: updateAnswer(`{"name":"other"}`, `{}`), code: common.CodeDataError, message: "Dataset name 'other' already exists"},
		// The profile write inside UpdateConfig succeeds first; the later
		// name refusal must roll it back (one transaction).
		"profile change then name taken": {answer: updateAnswer(`{"name":"other","parser_config":{"chunk_token_num":256}}`, `{}`),
			code: common.CodeDataError, message: "Dataset name 'other' already exists"},
	} {
		t.Run(name, func(t *testing.T) {
			stored := c.stored
			if stored == "" {
				stored = `{"chunk_token_num":128}`
			}
			svc, db := forkUpdateFixture(t, stored, c.chunks)
			insertDatasetUpdateKB(t, "kb-o", "tenant-1", "Other")
			if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-o").Update("name", "other").Error; err != nil {
				t.Fatal(err)
			}
			v := &fakeValidator{answers: []*validate.Answer{c.answer}}
			useForkValidator(t, v)
			body := c.body
			if body == "" {
				body = `{}`
			}
			tenant := c.tenant
			if tenant == "" {
				tenant = "tenant-1"
			}
			beforeKB, _ := json.Marshal(kbRow(t, db, "kb-f"))
			beforeProfile := forkProfileText(t, "kb-f")
			_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), tenant, tenant), "kb-f", tenant, nil, []byte(body))
			r := routeError(t, err)
			if r.Code != c.code || !strings.Contains(r.Message, c.message) {
				t.Fatalf("answer = %+v; want %d containing %q", r, c.code, c.message)
			}
			if c.noValidator != (len(v.calls) == 0) {
				t.Fatalf("validator calls = %d", len(v.calls))
			}
			afterKB, _ := json.Marshal(kbRow(t, db, "kb-f"))
			if string(afterKB) != string(beforeKB) || forkProfileText(t, "kb-f") != beforeProfile {
				t.Fatalf("the refusal wrote:\n%s\n%s", beforeKB, afterKB)
			}
		})
	}
}

// TestUpdateForkDatasetTopLevelExt pins the fork's ext envelope on update
// (inv-176, _dataset_ext_fields): a body whose only change is in ext
// proceeds and writes the two columns as floats (0 included), and any other
// key is refused with code 102 before any write.
func TestUpdateForkDatasetTopLevelExt(t *testing.T) {
	svc, db := forkUpdateFixture(t, `{"chunk_token_num":128}`, 0)
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{
		updateAnswer(`{}`, `{"similarity_threshold":0.5,"vector_similarity_weight":0}`),
		updateAnswer(`{"language":"English"}`, `{"language":"German"}`),
	}})
	if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`)); err != nil {
		t.Fatal(err)
	}
	if kb := kbRow(t, db, "kb-f"); kb.SimilarityThreshold != 0.5 || kb.VectorSimilarityWeight != 0 {
		t.Fatalf("knowledgebase = %+v; want the ext columns", kb)
	}
	before, _ := json.Marshal(kbRow(t, db, "kb-f"))
	_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`))
	if r := routeError(t, err); r.Code != common.CodeDataError ||
		r.Message != "'ext' may only set similarity_threshold, vector_similarity_weight; refused: language" {
		t.Fatalf("answer = %+v", r)
	}
	if after, _ := json.Marshal(kbRow(t, db, "kb-f")); string(after) != string(before) {
		t.Fatalf("the refusal wrote:\n%s\n%s", before, after)
	}
}

// TestCreateForkDatasetStoresTheExtColumns pins create_dataset's ext envelope
// (inv-176): the accepted values are stored, a zero too (GORM leaves a zero
// value of a defaulted column out of the INSERT).
func TestCreateForkDatasetStoresTheExtColumns(t *testing.T) {
	svc, db := forkCreateService(t)
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{
		createAnswer(t, `{"name":"x"}`, `{"similarity_threshold":0,"vector_similarity_weight":0.7}`)}})
	result, err := svc.CreateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "tenant-1", nil, []byte(`{}`))
	if err != nil {
		t.Fatal(err)
	}
	var kb entity.Knowledgebase
	if err := db.Where("id = ?", result["id"]).First(&kb).Error; err != nil || kb.SimilarityThreshold != 0 || kb.VectorSimilarityWeight != 0.7 {
		t.Fatalf("knowledgebase = %+v, %v; want the ext columns", kb, err)
	}
}

// TestUpdateForkDatasetNullClearsTheColumn pins UpdateDatasetReq's
// `str | None` columns under exclude_unset: an explicit null in the body
// writes NULL, an absent key leaves the column.
func TestUpdateForkDatasetNullClearsTheColumn(t *testing.T) {
	svc, db := forkUpdateFixture(t, `{"chunk_token_num":128}`, 0)
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-f").Updates(map[string]any{
		"avatar": "img", "description": "old", "language": "German"}).Error; err != nil {
		t.Fatal(err)
	}
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{
		updateAnswer(`{"description":null}`, `{}`),
		updateAnswer(`{"avatar":null}`, `{}`),
		updateAnswer(`{"language":null}`, `{}`),
	}})
	for i, want := range []func(entity.Knowledgebase) bool{
		func(kb entity.Knowledgebase) bool {
			return kb.Description == nil && kb.Avatar != nil && *kb.Avatar == "img" && kb.Language != nil && *kb.Language == "German"
		},
		func(kb entity.Knowledgebase) bool {
			return kb.Description == nil && kb.Avatar == nil && kb.Language != nil && *kb.Language == "German"
		},
		func(kb entity.Knowledgebase) bool {
			return kb.Description == nil && kb.Avatar == nil && kb.Language == nil
		},
	} {
		if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`)); err != nil {
			t.Fatalf("update %d = %v", i, err)
		}
		if kb := kbRow(t, db, "kb-f"); !want(kb) {
			t.Fatalf("update %d: avatar %v description %v language %v", i, kb.Avatar, kb.Description, kb.Language)
		}
	}
}

// TestForkMetadataConfigRoutesAreRefused pins plan v2.2/v2.3 V22-2: the
// dataset- and document-level metadata config PUTs refuse fork-profile
// datasets by name and write nothing; other datasets are unaffected.
func TestForkMetadataConfigRoutesAreRefused(t *testing.T) {
	svc, db := forkUpdateFixture(t, `{"chunk_token_num":128}`, 0)
	svc.tenantDAO = dao.NewTenantDAO()
	// rc3 reads the dataset's tenant before the refusal (upstream checks first).
	if err := db.AutoMigrate(&entity.Tenant{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Where("id = ?", "tenant-1").FirstOrCreate(&entity.Tenant{ID: "tenant-1"}).Error; err != nil {
		t.Fatal(err)
	}
	name := "d.pdf"
	if err := db.Create(&entity.Document{ID: "doc-f", KbID: "kb-f", ParserID: "general", Name: &name, Type: "pdf",
		Suffix: "pdf", CreatedBy: "tenant-1", ParserConfig: entity.JSONMap{"a": 1}}).Error; err != nil {
		t.Fatal(err)
	}
	beforeKB, _ := json.Marshal(kbRow(t, db, "kb-f"))
	_, code, err := svc.UpdateMetadataConfig(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", &service.MetadataConfigRequest{})
	if code != common.CodeDataError || !errors.Is(err, errForkMetadataConfig) {
		t.Fatalf("dataset metadata config = %d, %v", code, err)
	}
	_, code, err = svc.UpdateDocumentMetadataConfig(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "doc-f", map[string]any{"metadata": map[string]any{}})
	if code != common.CodeDataError || !errors.Is(err, errForkMetadataConfig) {
		t.Fatalf("document metadata config = %d, %v", code, err)
	}
	afterKB, _ := json.Marshal(kbRow(t, db, "kb-f"))
	var doc entity.Document
	if err := db.Where("id = ?", "doc-f").First(&doc).Error; err != nil || string(afterKB) != string(beforeKB) ||
		!reflect.DeepEqual(doc.ParserConfig, entity.JSONMap{"a": float64(1)}) {
		t.Fatalf("a refused metadata config wrote: %v %v", doc.ParserConfig, err)
	}

	insertDatasetUpdateKB(t, "kb-p", "tenant-1", "Plain")
	if _, _, err := svc.UpdateMetadataConfig(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-p", &service.MetadataConfigRequest{}); errors.Is(err, errForkMetadataConfig) {
		t.Fatalf("a plain dataset was refused: %v", err)
	}
}

// fullForkConfig is create_with_name's full naive config with keys over it
// (every profile is full after the F-d backfill).
func fullForkConfig(t *testing.T, over map[string]any) string {
	t.Helper()
	full, err := forksettings.DatasetParserConfig("naive", over, "llm-default", forksettings.ProductionEnv())
	if err != nil {
		t.Fatal(err)
	}
	text, _ := json.Marshal(full)
	return string(text)
}

// TestUpdateForkDatasetEchoedForkIDIsNoChange pins plan v2.1 G-N2 on the
// dataset path: the fork UI's chunk_method naive without parser_config,
// against Go's stored general, is no method change, so the stored config is
// not replaced by the method's defaults.
func TestUpdateForkDatasetEchoedForkIDIsNoChange(t *testing.T) {
	stored := fullForkConfig(t, map[string]any{"chunk_token_num": json.Number("999"), "layout_recognize": "Docling"})
	svc, db := forkUpdateFixture(t, stored, 0)
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_id":"naive"}`, `{}`)}})
	if _, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{"chunk_method":"naive"}`)); err != nil {
		t.Fatalf("PUT = %v", err)
	}
	if got := forkProfileText(t, "kb-f"); got != stored {
		t.Fatalf("the echoed id replaced the config:\n%s\nwant\n%s", got, stored)
	}
	if kb := kbRow(t, db, "kb-f"); kb.ParserID != "general" {
		t.Fatalf("parser_id = %q", kb.ParserID)
	}
}

// TestUpdateForkDatasetReverifiesTheVisionReference pins F13 on the update
// path: a parser_config change of a vision dataset re-verifies the stored
// reference with the owner tenant's models, the fork's rewrite stores its
// tenant_model id (a change of tenant_vision_retrieval_id, so it takes the
// vision write-time rules, F-f), a reference that no longer resolves is
// refused by name, and a legacy reference is refused (nothing written).
func TestUpdateForkDatasetReverifiesTheVisionReference(t *testing.T) {
	previous := forkVisionModelID
	t.Cleanup(func() { forkVisionModelID = previous })
	var asked []string
	forkVisionModelID = func(_ context.Context, tenantID, ref string) (string, error) {
		asked = append(asked, tenantID+" "+ref)
		if strings.HasPrefix(ref, "gone") {
			return "", errors.New("no such model")
		}
		return "tm-1", nil
	}
	for name, c := range map[string]struct {
		ref, message string
	}{
		"resolves":    {ref: "jina@runtime@HuggingFace"},
		"unresolved":  {ref: "gone@runtime@HuggingFace", message: "Vision retrieval model 'gone@runtime@HuggingFace' is not available: no such model"},
		"legacy name": {ref: "jina@HuggingFace", message: "Vision retrieval model 'jina@HuggingFace' is not available: the lab runs only model@instance@provider references"},
	} {
		t.Run(name, func(t *testing.T) {
			asked = nil
			stored := fullForkConfig(t, map[string]any{"enable_vision_rag": true, "vision_retrieval_id": c.ref})
			svc, _ := forkUpdateFixture(t, stored, 4)
			// The rewrite changes tenant_vision_retrieval_id, a vision key: the
			// change takes the vision write-time rules (no V7 input changes: nothing is counted).
			fakes := installVisionFakes(t)
			useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(`{"parser_config":{"chunk_token_num":256}}`, `{}`)}})
			_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`))
			after, _ := forksettings.DecodeConfig([]byte(forkProfileText(t, "kb-f")))
			if c.message == "" {
				// Every pass verifies the reference: the first one and its re-run
				// under the lock roll back, the third commits.
				if err != nil || after["tenant_vision_retrieval_id"] != "tm-1" || after["chunk_token_num"] != json.Number("256") ||
					len(asked) != 3 || asked[0] != "tenant-1 "+c.ref || asked[1] != asked[0] || asked[2] != asked[0] || len(fakes.tenants) != 1 {
					t.Fatalf("PUT = %v; config %v; asked %v; locks %v", err, after, asked, fakes.tenants)
				}
				return
			}
			if r := routeError(t, err); r.Code != common.CodeDataError || !strings.Contains(r.Message, c.message) {
				t.Fatalf("answer = %+v", r)
			}
			if forkProfileText(t, "kb-f") != stored {
				t.Fatal("a refused re-verification wrote")
			}
		})
	}
}
