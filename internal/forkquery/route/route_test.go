package route

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"math/big"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/forkquery"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/pyvalue"
)

// t1 is the golden world and request of "T1 text, one dataset" with a worker
// that answers through answer.
type t1 struct {
	g      *goldenFileT
	c      *goldenCase
	shell  *Shell
	worker *fakeWorker
	deleg  *spyDelegations
}

// spyDelegations wraps the registry: refusals and recheck errors can be forced,
// registrations observed.
type spyDelegations struct {
	*forkquery.Registry
	refusals   []string
	recheckErr error
	released   int
	register   func(forkquery.Delegation)
}

func (s *spyDelegations) Register(d forkquery.Delegation) (string, error) {
	if s.register != nil {
		s.register(d)
	}
	return s.Registry.Register(d)
}

func (s *spyDelegations) Refused(token string) []string {
	if s.refusals != nil {
		return s.refusals
	}
	return s.Registry.Refused(token)
}

func (s *spyDelegations) Recheck(ctx context.Context, token string) error {
	if s.recheckErr != nil {
		return s.recheckErr
	}
	return s.Registry.Recheck(ctx, token)
}

func (s *spyDelegations) Release(token string) {
	s.released++
	s.Registry.Release(token)
}

func newT1(t *testing.T, caseName string) *t1 {
	t.Helper()
	g := loadGoldens(t)
	var c *goldenCase
	for i := range g.Cases {
		if g.Cases[i].Name == caseName {
			c = &g.Cases[i]
		}
	}
	if c == nil {
		t.Fatalf("no golden %q", caseName)
	}
	db := seed(t, g, c)
	worker := &fakeWorker{answer: goldenAnswer(t, g, c)}
	shell, _ := newShell(t, g, c, db, worker)
	spy := &spyDelegations{Registry: shell.Delegations.(*forkquery.Registry)}
	shell.Delegations = spy
	return &t1{g: g, c: c, shell: shell, worker: worker, deleg: spy}
}

func (v *t1) serve(t *testing.T) Response {
	t.Helper()
	return v.shell.Serve(context.Background(), request(t, v.g, v.c))
}

func (v *t1) answerWith(f func(frame *RetrieveFrame, golden *WorkerResult) (*WorkerResult, error)) {
	golden := v.worker.answer
	v.worker.answer = func(frame *RetrieveFrame) (*WorkerResult, error) {
		res, _ := golden(frame)
		return f(frame, res)
	}
}

func bodyOf(t *testing.T, resp Response) map[string]any {
	t.Helper()
	return decodeNumbers(t, string(resp.Body)).(map[string]any)
}

func wantAnswer(t *testing.T, resp Response, status int, code, message string) {
	t.Helper()
	body := bodyOf(t, resp)
	if resp.Status != status || fmt.Sprint(body["code"]) != code || body["message"] != message {
		t.Errorf("answer %d %s, want %d code %s %q", resp.Status, resp.Body, status, code, message)
	}
}

// The route's in-try mapping applied to the worker's error frame, in the fork's
// order: not_found in str first (102), then code == 401 (typed only, inv-177:
// HTTP 401), index_not_found_exception, else repr.
func TestWorkerErrorFrameMapping(t *testing.T) {
	cases := []struct {
		name, repr, str, code string
		status                int
		wantCode, wantMsg     string
	}{
		{"not_found in str", "RuntimeError('x not_found')", "x not_found", "null", 200, "102", "No chunk found! Check the chunk status please!"},
		{"not_found beats 401", "RuntimeError('401 not_found')", "401 not_found", "401", 200, "102", "No chunk found! Check the chunk status please!"},
		{"index_not_found_exception in str is not_found", "E('index_not_found_exception')", "index_not_found_exception", "null", 200, "102", "No chunk found! Check the chunk status please!"},
		{"index_not_found_exception only in repr", "E('index_not_found_exception')", "other", "null", 200, "100", "No chunk found, please upload file and parse it."},
		{"code 401 int", "E('x')", "x", "401", 401, "401", "Unauthorized"},
		{"code 401.0 float", "E('x')", "x", "401.0", 401, "401", "Unauthorized"},
		{"code \"401\" string is not 401", "E('x')", "x", `"401"`, 200, "100", "E('x')"},
		{"code true is not 401", "E('x')", "x", "true", 200, "100", "E('x')"},
		{"401 in repr is not 401", "E('HTTP 401')", "HTTP 401", "null", 200, "100", "E('HTTP 401')"},
		{"unauthorized in repr is not 401", "E('UnAuthorized')", "UnAuthorized", "null", 200, "100", "E('UnAuthorized')"},
		{"dotted capital I is not i", "E('UNAUTHORİZED')", "x", "null", 200, "100", "E('UNAUTHORİZED')"},
		{"generic", "TypeError('boom')", "boom", "null", 200, "100", "TypeError('boom')"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			v := newT1(t, "T1 text, one dataset")
			v.answerWith(func(frame *RetrieveFrame, _ *WorkerResult) (*WorkerResult, error) {
				return &WorkerResult{Type: "result", RequestID: frame.RequestID,
					Error: &ErrorFrame{Type: "x.E", Repr: tc.repr, Str: tc.str, Code: json.RawMessage(tc.code)}}, nil
			})
			wantAnswer(t, v.serve(t), tc.status, tc.wantCode, tc.wantMsg)
		})
	}
}

// Every refusal and failure text is free of the substrings the error mapping
// reacts to, so no lab answer can be taken for a fork answer.
func TestLabTextsNeverMatchTheMapping(t *testing.T) {
	var texts []string
	for code := range refusalReasons {
		texts = append(texts, refused(code).message())
	}
	for code := range failureReasons {
		texts = append(texts, failed(code).message())
	}
	for _, text := range texts {
		lower := pyvalue.Lower(text)
		for _, bad := range []string{"not_found", "401", "unauthorized"} {
			if strings.Contains(lower, bad) {
				t.Errorf("%q contains %q", text, bad)
			}
		}
	}
	// Every refusal code used by the shell has a reason.
	for _, code := range []string{RefuseSearchID, RefuseDatasetIDType, RefuseProfile, RefuseMetaFilterManual,
		RefuseMetaFilterAuto, RefuseMetaFilterMethod, RefuseMetadataCondition, RefuseLegacyModel, RefuseModelRef,
		RefuseModelConfig, RefuseCrossLanguages, RefuseKeyword, RefuseTagKBs, RefuseQuestionType, RefuseNonFinite,
		RefuseDigits, RefuseTocEnhance, RefuseUseKG, RefuseMetadataEnrich, RefuseVisionModel, RefuseBody,
		RefuseModelExtra, RefuseDatasetIDSpelling, RefuseParserConfig, RefuseModelEndpoint} {
		if refusalReasons[code] == "" {
			t.Errorf("refusal %s has no reason", code)
		}
	}
}

func labMessage(e *labError) string { return e.message() }

// A gateway refusal takes precedence over every worker answer: a code-0 answer
// with a ledger entry, an exception frame, refused:true, even a transport error.
func TestGatewayRefusalPrecedence(t *testing.T) {
	for _, tc := range []struct {
		name   string
		ledger []string
		answer func(frame *RetrieveFrame, golden *WorkerResult) (*WorkerResult, error)
	}{
		{"ok answer with a ledger entry", []string{forkquery.RefusalKBScope}, func(_ *RetrieveFrame, golden *WorkerResult) (*WorkerResult, error) {
			return golden, nil
		}},
		{"401 exception with a ledger entry", []string{forkquery.RefusalFilter}, func(frame *RetrieveFrame, _ *WorkerResult) (*WorkerResult, error) {
			return &WorkerResult{Type: "result", RequestID: frame.RequestID,
				Error: &ErrorFrame{Repr: "E('401')", Str: "401", Code: json.RawMessage("401")}}, nil
		}},
		{"refused true, empty ledger", nil, func(frame *RetrieveFrame, _ *WorkerResult) (*WorkerResult, error) {
			return &WorkerResult{Type: "result", RequestID: frame.RequestID, Refused: true}, nil
		}},
		{"transport error with a ledger entry", []string{forkquery.RefusalRoute}, func(*RetrieveFrame, *WorkerResult) (*WorkerResult, error) {
			return nil, errors.New("worker died")
		}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			v := newT1(t, "T1 text, one dataset")
			v.deleg.refusals = tc.ledger
			v.answerWith(tc.answer)
			wantAnswer(t, v.serve(t), 200, "100", labMessage(failed(FailGateway)))
			if v.deleg.released != 1 {
				t.Errorf("delegation released %d times", v.deleg.released)
			}
		})
	}
}

func TestWorkerFailuresAreNamed(t *testing.T) {
	for _, tc := range []struct {
		name   string
		want   string
		answer func(frame *RetrieveFrame, golden *WorkerResult) (*WorkerResult, error)
	}{
		{"transport", FailWorker, func(*RetrieveFrame, *WorkerResult) (*WorkerResult, error) { return nil, context.DeadlineExceeded }},
		{"boundary", FailBoundary, func(frame *RetrieveFrame, _ *WorkerResult) (*WorkerResult, error) {
			return &WorkerResult{Type: "result", RequestID: frame.RequestID, Boundary: "kb_scope"}, nil
		}},
		{"request id mismatch", FailResult, func(_ *RetrieveFrame, golden *WorkerResult) (*WorkerResult, error) {
			golden.RequestID = "other"
			return golden, nil
		}},
		{"chunks not a list", FailResult, func(frame *RetrieveFrame, _ *WorkerResult) (*WorkerResult, error) {
			return &WorkerResult{Type: "result", RequestID: frame.RequestID, OK: true, Ranks: json.RawMessage(`{"chunks":{}}`)}, nil
		}},
		{"not ok without error", FailResult, func(frame *RetrieveFrame, _ *WorkerResult) (*WorkerResult, error) {
			return &WorkerResult{Type: "result", RequestID: frame.RequestID}, nil
		}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			v := newT1(t, "T1 text, one dataset")
			v.answerWith(tc.answer)
			wantAnswer(t, v.serve(t), 200, "100", labMessage(failed(tc.want)))
		})
	}
}

// The release recheck: a revocation or a vanished document is a recheck
// failure; the wrapped database error is a failed read, never a revocation.
func TestReleaseRecheckClasses(t *testing.T) {
	for _, tc := range []struct {
		err  error
		want string
	}{
		{forkquery.ErrAccessRevoked, FailRecheck},
		{forkquery.ErrDocumentGone, FailRecheck},
		{forkquery.ErrDelegationExpired, FailRecheck},
		{fmt.Errorf("forkquery: access recheck: %w", errors.New("db down")), FailStore},
	} {
		v := newT1(t, "T1 text, one dataset")
		v.deleg.recheckErr = tc.err
		wantAnswer(t, v.serve(t), 200, "100", labMessage(failed(tc.want)))
	}
	// A real revocation between the worker call and the release.
	v := newT1(t, "T1 text, one dataset")
	v.answerWith(func(_ *RetrieveFrame, golden *WorkerResult) (*WorkerResult, error) {
		db := v.shell.Store.(*injectingStore).Store.(DBStore).DB
		if err := db.Exec("UPDATE knowledgebase SET status = '0' WHERE id = ?", v.g.IDMap["KB1"]).Error; err != nil {
			t.Fatal(err)
		}
		return golden, nil
	})
	wantAnswer(t, v.serve(t), 200, "100", labMessage(failed(FailRecheck)))
}

// The response scope check: a chunk of a foreign dataset or a doc_aggs document
// outside the delegated datasets fails the release.
func TestResponseScope(t *testing.T) {
	for _, tc := range []struct{ name, from, to string }{
		{"foreign dataset", `"kb_id":"c0ffee01c0ffee01c0ffee01c0ffee01"`, `"kb_id":"c0ffee02c0ffee02c0ffee02c0ffee02"`},
		{"document without a row", `"doc_id":"d0c00002d0c00002d0c00002d0c00002","doc_name"`, `"doc_id":"d0c000ffd0c000ffd0c000ffd0c000ff","doc_name"`},
	} {
		t.Run(tc.name, func(t *testing.T) {
			v := newT1(t, "T1 text, one dataset")
			v.answerWith(func(_ *RetrieveFrame, golden *WorkerResult) (*WorkerResult, error) {
				text := string(golden.Ranks)
				if !strings.Contains(text, tc.from) {
					t.Fatalf("ranks lack %s: %s", tc.from, text)
				}
				golden.Ranks = json.RawMessage(strings.Replace(text, tc.from, tc.to, 1))
				return golden, nil
			})
			wantAnswer(t, v.serve(t), 200, "100", labMessage(failed(FailScope)))
		})
	}
	// With document_ids the scope is the listed documents.
	v := newT1(t, "T3 document_ids")
	v.answerWith(func(_ *RetrieveFrame, golden *WorkerResult) (*WorkerResult, error) {
		golden.Ranks = json.RawMessage(strings.Replace(string(golden.Ranks), "d0c00001d0c00001d0c00001d0c00001",
			"d0c00002d0c00002d0c00002d0c00002", 1))
		return golden, nil
	})
	wantAnswer(t, v.serve(t), 200, "100", labMessage(failed(FailScope)))
}

// The key mapping renames in the worker's key order with the later key winning
// (a dict comprehension), and vector is popped.
func TestKeyMappingAndVector(t *testing.T) {
	v := newT1(t, "T1 text, one dataset")
	kb, doc := v.g.IDMap["KB1"], v.g.IDMap["D1"]
	v.answerWith(func(frame *RetrieveFrame, _ *WorkerResult) (*WorkerResult, error) {
		ranks := fmt.Sprintf(`{"total":1,"chunks":[{"id":"first","chunk_id":"second","content":"x","content_with_weight":"y",`+
			`"kb_id":%q,"doc_id":%q,"important_kwd":[],"question_kwd":[],"docnm_kwd":"n","vector":[1.5],"keep":1e-07}],`+
			`"doc_aggs":[{"doc_id":%q,"doc_name":"n","count":1}]}`, kb, doc, doc)
		return &WorkerResult{Type: "result", RequestID: frame.RequestID, OK: true, Ranks: json.RawMessage(ranks)}, nil
	})
	resp := v.serve(t)
	want := fmt.Sprintf(`{"code":0,"data":{"chunks":[{"content":"y","dataset_id":%q,"document_id":%q,"document_keyword":"n",`+
		`"id":"second","important_keywords":[],"keep":1e-07,"questions":[]}],"doc_aggs":[{"count":1,"doc_id":%q,"doc_name":"n"}],"total":1}}`+"\n",
		kb, doc, doc)
	if string(resp.Body) != want {
		t.Errorf("body\n got %s\nwant %s", resp.Body, want)
	}
	// Reversed key order: the earlier key loses.
	v = newT1(t, "T1 text, one dataset")
	v.answerWith(func(frame *RetrieveFrame, _ *WorkerResult) (*WorkerResult, error) {
		ranks := fmt.Sprintf(`{"chunks":[{"chunk_id":"second","id":"first","kb_id":%q,"doc_id":%q}],"doc_aggs":[]}`, kb, doc)
		return &WorkerResult{Type: "result", RequestID: frame.RequestID, OK: true, Ranks: json.RawMessage(ranks)}, nil
	})
	if body := string(v.serve(t).Body); !strings.Contains(body, `"id":"first"`) {
		t.Errorf("later key must win: %s", body)
	}
}

// Request decoding variants the goldens do not record.
func TestDecodingEdges(t *testing.T) {
	for _, tc := range []struct {
		name, ct, body string
		code, msg      string
	}{
		{"NaN literal is JSON for Python, and truthy", "application/json", `{"dataset_ids": NaN}`, "102", "`dataset_ids` should be a list"},
		{"duplicate key: last value wins", "application/json", `{"dataset_ids": ["x"], "dataset_ids": []}`, "102", "`dataset_ids` is required."},
		{"leading zero is invalid", "application/json", `{"a": 01}`, "100", "<BadRequest '400: Bad Request'>"},
		{"BOM is invalid", "application/json", "\ufeff{}", "100", "<BadRequest '400: Bad Request'>"},
		{"trailing data is invalid", "application/json", `{} {}`, "100", "<BadRequest '400: Bad Request'>"},
		{"control character in a string is invalid", "application/json", "{\"a\": \"\x01\"}", "100", "<BadRequest '400: Bad Request'>"},
		{"application/jsonx is not JSON", "application/jsonx", `{}`, "100", "TypeError('JSON payload must be an object.')"},
		{"application/json...+json is JSON", "application/json-patch+json", `{"dataset_ids": "a"}`, "102", "`dataset_ids` should be a list"},
		{"application/vnd.x+json is a form body", "application/vnd.x+json", `{"dataset_ids": "a"}`, "100", "TypeError('Request body is not a valid form payload.')"},
		{"invalid UTF-8 in JSON is refused", "application/json", "{\"a\": \"\xff\"}", "102", labMessage(refused(RefuseBody))},
		{"lone surrogate is refused", "application/json", `{"a": "\ud800"}`, "102", labMessage(refused(RefuseBody))},
		// Only a surrogate json.loads' dict keeps counts.
		{"lone surrogate a later duplicate key replaces", "application/json", `{"question":"\` + `ud800","question":"x"}`, "102", "`dataset_ids` is required."},
		{"lone surrogate replacing an earlier duplicate key", "application/json", `{"question":"x","question":"\` + `ud800"}`, "102", labMessage(refused(RefuseBody))},
		// json.loads raises for the rest of the body, so Quart answers BadRequest.
		{"lone surrogate before invalid JSON is invalid", "application/json", `{"a": "\` + `ud800", x}`, "100", "<BadRequest '400: Bad Request'>"},
		{"lone surrogate before a short escape is invalid", "application/json", `{"a": "\` + `ud800\` + `u12"}`, "100", "<BadRequest '400: Bad Request'>"},
		{"urlencoded percent name", "application/x-www-form-urlencoded", "dataset%5Fids=x", "102", "`dataset_ids` should be a list"},
		{"urlencoded empty value is falsy", "application/x-www-form-urlencoded", "dataset_ids=", "102", "`dataset_ids` is required."},
		{"urlencoded only separators is no form", "application/x-www-form-urlencoded", "&&", "100", "TypeError('Request body is not a valid form payload.')"},
		{"urlencoded invalid UTF-8", "application/x-www-form-urlencoded", "a=\xff", "100", "<RequestEntityTooLarge '413: Request Entity Too Large'>"},
		{"urlencoded field limit", "application/x-www-form-urlencoded", strings.Repeat("a=1&", 1000), "100", "<RequestEntityTooLarge '413: Request Entity Too Large'>"},
		{"multipart field", "multipart/form-data; boundary=XX", "--XX\r\nContent-Disposition: form-data; name=\"dataset_ids\"\r\n\r\nx\r\n--XX--\r\n", "102", "`dataset_ids` should be a list"},
		{"multipart without boundary", "multipart/form-data", "--XX--", "100", "TypeError('Request body is not a valid form payload.')"},
		{"non-string dataset id is refused", "application/json", `{"dataset_ids": [5]}`, "102", labMessage(refused(RefuseDatasetIDType))},
		{"page Infinity overflows before the try", "application/json",
			`{"dataset_ids": ["c0ffee01c0ffee01c0ffee01c0ffee01"], "question": "q", "page": 1e999}`, "100",
			"OverflowError('cannot convert float infinity to integer')"},
		{"knn_top_k -Infinity overflows", "application/json",
			`{"dataset_ids": ["c0ffee01c0ffee01c0ffee01c0ffee01"], "question": "q", "knn_top_k": -Infinity}`, "100",
			"OverflowError('cannot convert float infinity to integer')"},
		{"huge int threshold overflows", "application/json",
			`{"dataset_ids": ["c0ffee01c0ffee01c0ffee01c0ffee01"], "question": "q", "similarity_threshold": 1` + strings.Repeat("0", 400) + `}`,
			"100", "OverflowError('int too large to convert to float')"},
		{"page_size with underscores and spaces", "application/json",
			`{"dataset_ids": ["c0ffee01c0ffee01c0ffee01c0ffee01"], "question": "q", "page_size": " 1_01 "}`, "100",
			"ValueError('page_size must be less than or equal to 100')"},
		{"non-ASCII digits are refused", "application/json",
			`{"dataset_ids": ["c0ffee01c0ffee01c0ffee01c0ffee01"], "question": "q", "page_size": "٥"}`, "102", labMessage(refused(RefuseDigits))},
		{"meta_data_filter a number", "application/json",
			`{"dataset_ids": ["c0ffee01c0ffee01c0ffee01c0ffee01"], "question": "q", "meta_data_filter": 3}`, "100",
			`AttributeError("'int' object has no attribute 'get'")`},
		{"document id of another type is quoted as Python prints it", "application/json",
			`{"dataset_ids": ["c0ffee01c0ffee01c0ffee01c0ffee01"], "question": "q", "document_ids": [{"a": [1.0, true, null, "it's"]}]}`,
			"102", `The datasets don't own the document {'a': [1.0, True, None, "it's"]}`},
		{"question a list is refused", "application/json",
			`{"dataset_ids": ["c0ffee01c0ffee01c0ffee01c0ffee01"], "question": ["q"]}`, "102", labMessage(refused(RefuseQuestionType))},
		{"question a float", "application/json",
			`{"dataset_ids": ["c0ffee01c0ffee01c0ffee01c0ffee01"], "question": 1.5}`, "100",
			`TypeError("expected string or bytes-like object, got 'float'")`},
		{"question whitespace by Python's isspace", "application/json",
			`{"dataset_ids": ["c0ffee01c0ffee01c0ffee01c0ffee01"], "question": "\u001f\u3000 "}`, "0", ""},
		{"rerank_id not a string is refused", "application/json",
			`{"dataset_ids": ["c0ffee01c0ffee01c0ffee01c0ffee01"], "question": "q", "rerank_id": 5}`, "102", labMessage(refused(RefuseModelRef))},
		{"rerank_id with 401 answers the lookup error as the fork (inv-177)", "application/json",
			`{"dataset_ids": ["c0ffee01c0ffee01c0ffee01c0ffee01"], "question": "q", "rerank_id": "r401"}`, "100",
			"LookupError('Tenant Model with name r401 and type rerank not found')"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			v := newT1(t, "T1 text, one dataset")
			v.worker.answer = nil
			resp := v.shell.Serve(context.Background(), Request{Method: "POST", ContentType: tc.ct, Body: []byte(tc.body),
				UserID: v.g.IDMap["TA"]})
			body := bodyOf(t, resp)
			msg, _ := body["message"].(string)
			if fmt.Sprint(body["code"]) != tc.code || msg != tc.msg {
				t.Errorf("answer %s, want code %s %q", resp.Body, tc.code, tc.msg)
			}
			if len(v.worker.frames) != 0 {
				t.Errorf("worker called")
			}
		})
	}
}

// reversingStore answers get_by_ids in reverse key order: the shell must not
// depend on the store for the fork's primary-key row order.
type reversingStore struct{ Store }

func (s reversingStore) KnowledgebasesByIDs(ctx context.Context, ids []string) ([]Knowledgebase, error) {
	rows, err := s.Store.KnowledgebasesByIDs(ctx, ids)
	for i, j := 0, len(rows)-1; i < j; i, j = i+1, j-1 {
		rows[i], rows[j] = rows[j], rows[i]
	}
	return rows, err
}

// The rows' primary-key order decides the embedding message and the vision
// settings (plan v2.2), whatever order the store answers in.
func TestRowOrderIsPrimaryKey(t *testing.T) {
	for _, name := range []string{"mixed embedding models, request order reversed",
		"two vision datasets, one vision model, other per-dataset settings, request order reversed"} {
		t.Run(name, func(t *testing.T) {
			v := newT1(t, name)
			v.shell.Store = reversingStore{v.shell.Store}
			resp := v.serve(t)
			assertGolden(t, v.g, v.c, resp)
			if len(v.worker.frames) == 1 {
				assertFrame(t, v.g, v.c, v.worker.frames[0])
			}
		})
	}
}

// The tenants are the fork's dict.fromkeys over get_by_ids' rows: first
// appearance over the datasets in id order, neither the request order nor the
// tenant sort (F-Q-10). The real registry takes the same order the frame carries.
func TestTenantOrderIsTheForks(t *testing.T) {
	for _, tc := range []struct {
		name     string
		datasets []string
		tenants  []string
	}{
		{"tenant B's dataset id first", []string{"KBA2", "KB2"}, []string{"TB", "TA"}},
		{"request order reversed", []string{"KB2", "KBA2"}, []string{"TB", "TA"}},
		{"one tenant", []string{"KBA2", "KB1"}, []string{"TA"}},
		{"id order equals the sort", []string{"KB2", "KB1"}, []string{"TA", "TB"}},
		{"interleaved tenants", []string{"KBA2", "KB2", "KB1"}, []string{"TA", "TB"}},
		{"duplicated dataset id", []string{"KB2", "KBA2", "KB2"}, []string{"TB", "TA"}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			v := newT1(t, "T1 text, one dataset")
			v.worker.answer = nil
			var registered []forkquery.Delegation
			v.deleg.register = func(d forkquery.Delegation) { registered = append(registered, d) }
			ids := make([]string, len(tc.datasets))
			for i, name := range tc.datasets {
				ids[i] = `"` + v.g.IDMap[name] + `"`
			}
			want := make([]string, len(tc.tenants))
			for i, name := range tc.tenants {
				want[i] = v.g.IDMap[name]
			}
			v.shell.Serve(context.Background(), Request{Method: "POST", ContentType: "application/json",
				Body: []byte(`{"question": "q", "dataset_ids": [` + strings.Join(ids, ", ") + `]}`), UserID: v.g.IDMap["TA"]})
			if len(registered) != 1 || len(v.worker.frames) != 1 {
				t.Fatalf("registered %d, frames %d", len(registered), len(v.worker.frames))
			}
			if !reflect.DeepEqual(registered[0].TenantIDs, want) || !reflect.DeepEqual(v.worker.frames[0].TenantIDs, want) {
				t.Errorf("registered %v, frame %v, want %v", registered[0].TenantIDs, v.worker.frames[0].TenantIDs, want)
			}
		})
	}
}

// Fork order the goldens leave open: the embedding agreement precedes the
// question check (chunk_api.py:420-424), and cross_languages and keyword are
// refused before label_question's tag datasets (chunk_api.py:543-571).
func TestUnpinnedOrder(t *testing.T) {
	kb1, kbe := "c0ffee01c0ffee01c0ffee01c0ffee01", "c0ffee08c0ffee08c0ffee08c0ffee08"
	for _, tc := range []struct{ name, golden, body, code, msg string }{
		{"embedding agreement before question", "T1 text, one dataset", `{"dataset_ids": ["` + kb1 + `", "` + kbe + `"]}`, "102",
			"Datasets use different embedding models: ['jina-embeddings-v4@default@HuggingFace', 'bge-m3@default@BAAI']"},
		{"cross_languages before tag datasets", "dataset with tag_kb_ids", `{"dataset_ids": ["` + kb1 + `"], "question": "q", "cross_languages": ["German"]}`,
			"102", labMessage(refused(RefuseCrossLanguages))},
		{"keyword before tag datasets", "dataset with tag_kb_ids", `{"dataset_ids": ["` + kb1 + `"], "question": "q", "keyword": true}`,
			"102", labMessage(refused(RefuseKeyword))},
	} {
		t.Run(tc.name, func(t *testing.T) {
			v := newT1(t, tc.golden)
			v.worker.answer = nil
			resp := v.shell.Serve(context.Background(), Request{Method: "POST", ContentType: "application/json",
				Body: []byte(tc.body), UserID: v.g.IDMap["TA"]})
			wantAnswer(t, resp, 200, tc.code, tc.msg)
		})
	}
}

// Python's jsonify byte forms, int() and float() (repr: pyvalue).
func TestPythonForms(t *testing.T) {
	obj := pyvalue.NewDict()
	obj.Set("b", []any{"\u00e9\u2028\U0001F600", big.NewInt(5), 0.5, nil, true})
	obj.Set("a<", "\b\f\x01\"\\/")
	if got := string(jsonify(obj)); got != `{"a<":"\b\f\u0001\"\\/","b":["\u00e9\u2028\ud83d\ude00",5,0.5,null,true]}`+"\n" {
		t.Errorf("jsonify = %s", got)
	}
	for in, want := range map[string]string{"5": "5", " 5 ": "5", "+5": "5", "-0": "0", "1_000": "1000", "true": "1"} {
		var value any = in
		if in == "true" {
			value = true
		}
		n, c := pyInt(value)
		if c.kind != convOK || n.String() != want {
			t.Errorf("int(%q) = %v %v", in, n, c)
		}
	}
	for _, in := range []any{"2.9", "", "1__0", "_1", "0x10", "1e3"} {
		if _, c := pyInt(in); c.kind != convValue {
			t.Errorf("int(%v) kind %v, want ValueError", in, c.kind)
		}
	}
	if _, c := pyInt(math.NaN()); c.kind != convValue {
		t.Errorf("int(nan) must be ValueError")
	}
	// A non-ASCII digit of production's Unicode 15.1 is a named refusal; a
	// digit added later (U+11BF1, Unicode 16.0) is int()'s ValueError there.
	for in, want := range map[string]convKind{" \U00000665 ": convRefused, "\U0000ff11": convRefused, "\U00011bf1": convValue} {
		if _, c := pyInt(in); c.kind != want {
			t.Errorf("int(%+q) kind %v, want %v", in, c.kind, want)
		}
		if _, c := pyFloat(in); c.kind != want {
			t.Errorf("float(%+q) kind %v, want %v", in, c.kind, want)
		}
	}
	for in, want := range map[string]float64{"1e-1": 0.1, ".5": 0.5, "5.": 5, " +1_0.5 ": 10.5, "INFINITY": math.Inf(1), "-inf": math.Inf(-1)} {
		if f, c := pyFloat(in); c.kind != convOK || f != want {
			t.Errorf("float(%q) = %v %v", in, f, c)
		}
	}
	if f, c := pyFloat("-NaN"); c.kind != convOK || !math.IsNaN(f) {
		t.Errorf("float(-NaN) must be nan")
	}
	for _, in := range []string{"0x1p-2", "1e", "e1", ".", "1._5", "nanx"} {
		if _, c := pyFloat(in); c.kind != convValue {
			t.Errorf("float(%q) kind %v, want ValueError", in, c.kind)
		}
	}
}

// patchStore alters single reads of the seeded store.
type patchStore struct {
	Store
	instanceByName func(*entity.TenantModelInstance) *entity.TenantModelInstance
	instanceByID   func(*entity.TenantModelInstance) *entity.TenantModelInstance
	modelByName    func(*entity.TenantModel) *entity.TenantModel
	legacy         func(*entity.TenantLLM) *entity.TenantLLM
	kbs            func([]Knowledgebase) []Knowledgebase
	fold           bool // compare dataset ids as utf8mb4_unicode_ci does
}

func (s patchStore) InstanceByProviderAndName(ctx context.Context, providerID, name string) (*entity.TenantModelInstance, error) {
	row, err := s.Store.InstanceByProviderAndName(ctx, providerID, name)
	if s.instanceByName != nil && row != nil {
		row = s.instanceByName(row)
	}
	return row, err
}

func (s patchStore) Instance(ctx context.Context, id string) (*entity.TenantModelInstance, error) {
	row, err := s.Store.Instance(ctx, id)
	if s.instanceByID != nil && row != nil {
		row = s.instanceByID(row)
	}
	return row, err
}

func (s patchStore) ModelByProviderInstanceTypeName(ctx context.Context, providerID, instanceID string, typeBit int, name string) (*entity.TenantModel, error) {
	row, err := s.Store.ModelByProviderInstanceTypeName(ctx, providerID, instanceID, typeBit, name)
	if s.modelByName != nil && row != nil {
		row = s.modelByName(row)
	}
	return row, err
}

func (s patchStore) LegacyModel(ctx context.Context, id string) (*entity.TenantLLM, error) {
	row, err := s.Store.LegacyModel(ctx, id)
	if s.legacy != nil && row != nil {
		row = s.legacy(row)
	}
	return row, err
}

func (s patchStore) folded(ids []string) []string {
	out := make([]string, len(ids))
	for i, id := range ids {
		out[i] = id
		if s.fold {
			out[i] = strings.ToLower(strings.TrimRight(id, " "))
		}
	}
	return out
}

func (s patchStore) Accessible(ctx context.Context, kbID, userID string) (bool, error) {
	return s.Store.Accessible(ctx, s.folded([]string{kbID})[0], userID)
}

func (s patchStore) KnowledgebasesByIDs(ctx context.Context, ids []string) ([]Knowledgebase, error) {
	rows, err := s.Store.KnowledgebasesByIDs(ctx, s.folded(ids))
	if s.kbs != nil {
		rows = s.kbs(rows)
	}
	return rows, err
}

func (s patchStore) KnowledgebaseByID(ctx context.Context, id string) (*Knowledgebase, error) {
	return s.Store.KnowledgebaseByID(ctx, s.folded([]string{id})[0])
}

func (s patchStore) DocumentIDsOfDatasets(ctx context.Context, kbIDs []string) ([]string, error) {
	return s.Store.DocumentIDsOfDatasets(ctx, s.folded(kbIDs))
}

// Review q1d1 #1, #9: the vision model's stored extra that the fork fails to
// read is swallowed into a text-only answer; a config the lab cannot serve is
// refused by name, never swallowed.
func TestVisionModelConfig(t *testing.T) {
	const vision = "jinaai/jina-embeddings-v4"
	const undecodable = "the vision model's stored configuration is not decodable"
	notFound := "Model " + tcmVisionRef + " not found for model vision_retrieval"
	apiKey := func(text string) func(*entity.TenantModelInstance) *entity.TenantModelInstance {
		return func(row *entity.TenantModelInstance) *entity.TenantModelInstance {
			row.APIKey = text
			return row
		}
	}
	extra := func(text string) func(*entity.TenantModelInstance) *entity.TenantModelInstance {
		return func(row *entity.TenantModelInstance) *entity.TenantModelInstance {
			row.Extra = text
			return row
		}
	}
	modelExtra := func(text string) func(*entity.TenantModel) *entity.TenantModel {
		return func(row *entity.TenantModel) *entity.TenantModel {
			if row.ModelName == vision {
				row.Extra = text
			}
			return row
		}
	}
	noModel := func(row *entity.TenantModel) *entity.TenantModel {
		if row.ModelName == vision {
			return nil
		}
		return row
	}
	for _, tc := range []struct {
		name    string
		patch   patchStore
		refusal string // or the frame's vision lookup error
		lookup  string
	}{
		{"https endpoint", patchStore{instanceByName: extra(`{"base_url": "https://model-stub.invalid"}`)}, RefuseVisionModel, ""},
		{"max_tokens a string", patchStore{modelByName: modelExtra(`{"max_tokens": "8192"}`)}, RefuseVisionModel, ""},
		{"runtime_model_name a number", patchStore{modelByName: modelExtra(`{"runtime_model_name": 5}`)}, RefuseVisionModel, ""},
		{"instance extra not JSON", patchStore{instanceByName: extra(`{`)}, "", undecodable},
		{"instance extra a list", patchStore{instanceByName: extra(`[1]`)}, "", undecodable},
		{"model extra a list", patchStore{modelByName: modelExtra(`[1]`)}, "", undecodable},
		{"instance extra a list, model missing", patchStore{instanceByName: extra(`[1]`), modelByName: noModel}, "", notFound},
		{"instance extra not JSON, model missing", patchStore{instanceByName: extra(`{`), modelByName: noModel}, "", undecodable},
		// CPython decodes these; the lab cannot represent them (review q1d1_fix finding 1).
		{"instance extra with a lone surrogate", patchStore{instanceByName: extra(`{"base_url": "http://model-stub.invalid", "x": "\ud800"}`)}, RefuseVisionModel, ""},
		{"instance extra nested past 256", patchStore{instanceByName: extra(`{"base_url": "http://model-stub.invalid", "x": ` + strings.Repeat("[", 300) + strings.Repeat("]", 300) + `}`)}, RefuseVisionModel, ""},
		{"model extra with a lone surrogate", patchStore{modelByName: modelExtra(`{"x": "\udc00"}`)}, RefuseVisionModel, ""},
		// The digit limit is a plain ValueError: not caught as JSONDecodeError (finding 2).
		{"model extra with a 4301-digit integer", patchStore{modelByName: modelExtra(`{"x": ` + strings.Repeat("1", 4301) + `}`)}, "", undecodable},
		{"model extra not JSON is {}", patchStore{modelByName: modelExtra(`{`)}, "", ""},
		// _decode_api_key_config reads only key names and api_key's truthiness:
		// a lone surrogate elsewhere is no stored key (review_round6 A6).
		{"instance api_key with a lone surrogate in is_tools", patchStore{instanceByName: apiKey("{\"api_key\": \"\", \"is_tools\": \"\x5cud800\"}")}, "", ""},
		{"instance api_key with a lone surrogate key", patchStore{instanceByName: apiKey("{\"api_key\": \"\x5cud800\"}")}, RefuseVisionModel, ""},
		{"instance api_key a payload", patchStore{instanceByName: apiKey(`{"api_key": "", "region": "x"}`)}, RefuseVisionModel, ""},
	} {
		t.Run(tc.name, func(t *testing.T) {
			v := newT1(t, "V1 vision")
			tc.patch.Store = v.shell.Store
			v.shell.Store = tc.patch
			resp := v.serve(t)
			if tc.refusal != "" {
				wantAnswer(t, resp, 200, "102", labMessage(refused(tc.refusal)))
				if len(v.worker.frames) != 0 {
					t.Errorf("worker called")
				}
				return
			}
			if len(v.worker.frames) != 1 {
				t.Fatalf("answer %s without a worker call", resp.Body)
			}
			if tc.lookup == "" {
				if _, ok := v.worker.frames[0].Models.Vision.(*VisionConfig); !ok {
					t.Errorf("vision %#v, want the model", v.worker.frames[0].Models.Vision)
				}
				return
			}
			if got, ok := v.worker.frames[0].Models.Vision.(VisionLookupError); !ok || got.LookupError != tc.lookup {
				t.Errorf("vision %#v, want lookup %q", v.worker.frames[0].Models.Vision, tc.lookup)
			}
		})
	}
}

// TestVisionIDSetIsTheForks pins decideVision's id set (search.py:472-485):
// one member per vision-enabled row, str(vision_retrieval_id or
// tenant_vision_retrieval_id or ""). A "" member or two ids is the fork's
// VisionSettingsConflict: no vision model in the frame (the worker's run
// raises it). One id: the first row's model; a list or numeric id fails its
// lookup (text-only); an id only from tenant_vision_retrieval_id is refused
// by name before the worker. Each shape's worker check is
// test_canonical_query.py test_vision_models_must_match_the_forks_decision.
func TestVisionIDSetIsTheForks(t *testing.T) {
	const caseName = "two vision datasets, one vision model, other per-dataset settings"
	rsplit := func(kind string) string { return "'" + kind + "' object has no attribute 'rsplit'" }
	for _, tc := range []struct {
		name string
		// ids are each row's (vision_retrieval_id, tenant_vision_retrieval_id) in
		// primary-key order; "-" removes the key, "ref" is the golden's model ref.
		ids     [2][2]any
		refusal string
		model   bool   // the first row's model in the frame
		lookup  string // or the frame's lookup failure
	}{
		{name: "legacy-only", ids: [2][2]any{{"-", "7"}, {"-", "7"}}, refusal: RefuseVisionModel},
		{name: "modern + legacy-different", ids: [2][2]any{{"ref", "-"}, {"-", "7"}}},
		{name: "modern + missing id", ids: [2][2]any{{"ref", "-"}, {"-", "-"}}},
		{name: "modern + legacy-equal", ids: [2][2]any{{"ref", "-"}, {"-", "ref"}}, model: true},
		{name: "a numeric id", ids: [2][2]any{{json.Number("5"), "-"}, {json.Number("5"), "-"}}, lookup: "vision_retrieval_id 5 is not a model name"},
		{name: "a list id", ids: [2][2]any{{[]any{"ref"}, "-"}, {[]any{"ref"}, "-"}}, lookup: rsplit("list")},
		{name: "an empty list id", ids: [2][2]any{{[]any{}, "-"}, {[]any{}, "-"}}},
		{name: "a zero id", ids: [2][2]any{{json.Number("0"), "-"}, {json.Number("0"), "-"}}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			v := newT1(t, caseName)
			v.shell.Store = patchStore{Store: v.shell.Store, kbs: func(rows []Knowledgebase) []Knowledgebase {
				for i := range rows {
					var pc map[string]any
					dec := json.NewDecoder(strings.NewReader(rows[i].ParserConfig))
					dec.UseNumber()
					if err := dec.Decode(&pc); err != nil {
						t.Fatal(err)
					}
					for k, key := range []string{"vision_retrieval_id", "tenant_vision_retrieval_id"} {
						switch id := tc.ids[i][k]; {
						case id == "-":
							delete(pc, key)
						case id == "ref":
							pc[key] = tcmVisionRef
						default:
							if list, ok := id.([]any); ok && len(list) == 1 {
								id = []any{tcmVisionRef}
							}
							pc[key] = id
						}
					}
					text, _ := json.Marshal(pc)
					rows[i].ParserConfig = string(text)
				}
				return rows
			}}
			resp := v.serve(t)
			if tc.refusal != "" {
				wantAnswer(t, resp, 200, "102", labMessage(refused(tc.refusal)))
				if len(v.worker.frames) != 0 {
					t.Errorf("worker called")
				}
				return
			}
			if len(v.worker.frames) != 1 {
				t.Fatalf("answer %s without a worker call", resp.Body)
			}
			models := v.worker.frames[0].Models
			switch vision := models.Vision.(type) {
			case *VisionConfig:
				if !tc.model || vision.Ref != tcmVisionRef || models.Sparse == nil {
					t.Errorf("vision %+v sparse %+v", vision, models.Sparse)
				}
			case VisionLookupError:
				if tc.lookup == "" || vision.LookupError != tc.lookup || models.Sparse == nil {
					t.Errorf("vision lookup %+v sparse %+v, want %q", vision, models.Sparse, tc.lookup)
				}
			case nil:
				if tc.model || tc.lookup != "" || models.Sparse != nil {
					t.Errorf("no vision model; sparse %+v", models.Sparse)
				}
			default:
				t.Errorf("vision %T", vision)
			}
		})
	}
}

// Review q1d1 #8: llm_type is `None or model_type`, so an empty column prints empty.
func TestLegacyTypeText(t *testing.T) {
	for _, tc := range []struct {
		name string
		typ  *string
		want string
	}{
		{"empty", strp(""), "LookupError('Legacy TenantLLM id=8 has type , expected embedding.')"},
		{"NULL", nil, "LookupError('Legacy TenantLLM id=8 has type None, expected embedding.')"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			v := newT1(t, "embedding legacy tenant_llm id of type chat")
			v.shell.Store = patchStore{Store: v.shell.Store, legacy: func(row *entity.TenantLLM) *entity.TenantLLM {
				row.ModelType = tc.typ
				return row
			}}
			wantAnswer(t, v.serve(t), 200, "100", tc.want)
		})
	}
}

// requestWith is the golden case's JSON request with fields set.
func requestWith(t *testing.T, v *t1, fields map[string]any) Request {
	t.Helper()
	req := request(t, v.g, v.c)
	var body map[string]any
	if err := json.Unmarshal(req.Body, &body); err != nil {
		t.Fatal(err)
	}
	for k, value := range fields {
		body[k] = value
	}
	req.Body, _ = json.Marshal(body)
	return req
}

// Review q1d1 #2: under the database's collation a differently spelled id
// passes the access check and the row read; the lab refuses it by name.
func TestDatasetIDSpelling(t *testing.T) {
	for _, spelling := range []func(string) []string{
		func(id string) []string { return []string{strings.ToUpper(id)} },
		func(id string) []string { return []string{id + "  "} },
		// The exact spelling too: its row does not stand in for the other (review q1d1_fix finding 3).
		func(id string) []string { return []string{id, strings.ToUpper(id)} },
	} {
		v := newT1(t, "T1 text, one dataset")
		v.shell.Store = patchStore{Store: v.shell.Store, fold: true}
		req := requestWith(t, v, map[string]any{"dataset_ids": spelling(v.g.IDMap["KB1"])})
		wantAnswer(t, v.shell.Serve(context.Background(), req), 200, "102", labMessage(refused(RefuseDatasetIDSpelling)))
		if len(v.worker.frames) != 0 {
			t.Errorf("worker called")
		}
	}
}

// Review q1d1 #10: enrichment reads the metadata store only with a non-empty
// field set and a chunk that names a dataset and a document.
func TestMetadataEnrichmentReads(t *testing.T) {
	for _, tc := range []struct {
		name    string
		fields  map[string]any
		noChunk bool
		refused bool
	}{
		{"include, all fields", map[string]any{"include_metadata": true}, false, true},
		{"include, named fields", map[string]any{"reference_metadata": map[string]any{"include": true, "fields": []any{"a"}}}, false, true},
		{"include, empty fields", map[string]any{"reference_metadata": map[string]any{"include": true, "fields": []any{}}}, false, false},
		{"include, fields without a string", map[string]any{"include_metadata": true, "metadata_fields": []any{1, nil}}, false, false},
		{"include, fields not a list", map[string]any{"include_metadata": true, "metadata_fields": "a"}, false, false},
		{"include_metadata false overrides", map[string]any{"reference_metadata": map[string]any{"include": true}, "include_metadata": false}, false, false},
		{"include, no chunks", map[string]any{"include_metadata": true}, true, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			v := newT1(t, "T1 text, one dataset")
			if tc.noChunk {
				v.answerWith(func(frame *RetrieveFrame, _ *WorkerResult) (*WorkerResult, error) {
					return &WorkerResult{Type: "result", RequestID: frame.RequestID, OK: true,
						Ranks: json.RawMessage(`{"total":0,"chunks":[],"doc_aggs":[]}`)}, nil
				})
			}
			resp := v.shell.Serve(context.Background(), requestWith(t, v, tc.fields))
			switch {
			case tc.refused:
				wantAnswer(t, resp, 200, "102", labMessage(refused(RefuseMetadataEnrich)))
			case tc.noChunk:
				if string(resp.Body) != `{"code":0,"data":{"chunks":[],"doc_aggs":[],"total":0}}`+"\n" {
					t.Errorf("answer %s", resp.Body)
				}
			default:
				assertGolden(t, v.g, v.c, resp)
			}
		})
	}
}

// Review q1d1 #11: a stored parser_config the worker's frame check rejects is
// refused by name before the delegation.
func TestParserConfigFrameCheck(t *testing.T) {
	nested := func(n int) string { return strings.Repeat("[", n) + "1" + strings.Repeat("]", n) }
	for _, tc := range []struct {
		name, add string
		refused   bool
	}{
		{"NaN", `"x": NaN`, true},
		{"-Infinity", `"x": -Infinity`, true},
		{"overflowing literal", `"x": 1e400`, true},
		{"depth 64", `"x": ` + nested(60), false},
		{"depth 65", `"x": ` + nested(61), true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			v := newT1(t, "T1 text, one dataset")
			v.shell.Store = patchStore{Store: v.shell.Store, kbs: func(rows []Knowledgebase) []Knowledgebase {
				for i := range rows {
					rows[i].ParserConfig = "{" + tc.add + ", " + strings.TrimPrefix(rows[i].ParserConfig, "{")
				}
				return rows
			}}
			resp := v.serve(t)
			if !tc.refused {
				if len(v.worker.frames) != 1 {
					t.Fatalf("answer %s without a worker call", resp.Body)
				}
				return
			}
			wantAnswer(t, resp, 200, "102", labMessage(refused(RefuseParserConfig)))
			if len(v.worker.frames) != 0 {
				t.Errorf("worker called")
			}
		})
	}
}

// Review pyjson #2: a stored column that is not UTF-8 (raw surrogate bytes
// included) is refused by its site's code; the fork's driver cannot read it.
func TestStoredColumnNotUTF8(t *testing.T) {
	// with is the JSON object text with the member added first.
	with := func(object, member string) string {
		rest := strings.TrimSpace(strings.TrimPrefix(strings.TrimSpace(object), "{"))
		if rest == "" || rest == "}" {
			return "{" + member + "}"
		}
		return "{" + member + ", " + rest
	}
	for _, bad := range []string{"\xff", "\xed\xa0\x80"} {
		member := `"x": "` + bad + `"`
		instance := func(row *entity.TenantModelInstance) *entity.TenantModelInstance {
			row.Extra = with(row.Extra, member)
			return row
		}
		apiKey := func(row *entity.TenantModelInstance) *entity.TenantModelInstance {
			row.APIKey = `{"api_key": "", "is_tools": "` + bad + `"}`
			return row
		}
		for _, tc := range []struct {
			name, golden string
			patch        patchStore
			refusal      string
		}{
			{"parser_config", "T1 text, one dataset", patchStore{kbs: func(rows []Knowledgebase) []Knowledgebase {
				for i := range rows {
					rows[i].ParserConfig = with(rows[i].ParserConfig, member)
				}
				return rows
			}}, RefuseProfile},
			{"parser_config keys", "T1 text, one dataset", patchStore{kbs: func(rows []Knowledgebase) []Knowledgebase {
				for i := range rows {
					rows[i].ParserConfig = with(rows[i].ParserConfig, `"`+bad+`": 1, "`+bad+bad+`": 2`)
				}
				return rows
			}}, RefuseProfile},
			{"embedding instance extra", "T1 text, one dataset", patchStore{instanceByID: instance, instanceByName: instance}, RefuseModelConfig},
			{"vision instance extra", "V1 vision", patchStore{instanceByName: instance}, RefuseVisionModel},
			{"embedding instance api_key", "T1 text, one dataset", patchStore{instanceByID: apiKey, instanceByName: apiKey}, RefuseModelConfig},
			{"vision instance api_key", "V1 vision", patchStore{instanceByName: apiKey}, RefuseVisionModel},
			{"vision model extra", "V1 vision", patchStore{modelByName: func(row *entity.TenantModel) *entity.TenantModel {
				if row.ModelName == "jinaai/jina-embeddings-v4" {
					row.Extra = with(row.Extra, member)
				}
				return row
			}}, RefuseVisionModel},
		} {
			t.Run(fmt.Sprintf("%s %+q", tc.name, bad), func(t *testing.T) {
				v := newT1(t, tc.golden)
				tc.patch.Store = v.shell.Store
				v.shell.Store = tc.patch
				wantAnswer(t, v.serve(t), 200, "102", labMessage(refused(tc.refusal)))
				if len(v.worker.frames) != 0 {
					t.Errorf("worker called")
				}
			})
		}
	}
}

// Review q1d1 #5, #6 and the multipart decoder: werkzeug's part and field-size
// limits, a filename parameter of any value makes a file, part bodies stay raw.
func TestMultipartForms(t *testing.T) {
	part := func(header, body string) string {
		return "--XX\r\n" + header + "\r\n\r\n" + body + "\r\n"
	}
	field := func(name, body string) string {
		return part(`Content-Disposition: form-data; name="`+name+`"`, body)
	}
	const end = "--XX--\r\n"
	tooLargeMsg := "<RequestEntityTooLarge '413: Request Entity Too Large'>"
	noForm := "TypeError('Request body is not a valid form payload.')"
	for _, tc := range []struct{ name, body, code, msg string }{
		{"1000 parts", field("dataset_ids", "x") + strings.Repeat(field("a", "1"), 999) + end, "102", "`dataset_ids` should be a list"},
		{"1001 parts", field("dataset_ids", "x") + strings.Repeat(field("a", "1"), 1000) + end, "100", tooLargeMsg},
		{"field of 500000 bytes", field("dataset_ids", strings.Repeat("x", 500_000)) + end, "102", "`dataset_ids` should be a list"},
		{"field of 500001 bytes", field("dataset_ids", strings.Repeat("x", 500_001)) + end, "100", tooLargeMsg},
		{"file of 500001 bytes", part(`Content-Disposition: form-data; name="f"; filename="a"`, strings.Repeat("x", 500_001)) +
			field("dataset_ids", "x") + end, "102", "`dataset_ids` should be a list"},
		// A truncated field's bytes count too (werkzeug emits them before the body ends).
		{"truncated field of 600001 bytes", "--XX\r\nContent-Disposition: form-data; name=\"dataset_ids\"\r\n\r\n\n" + strings.Repeat("x", 600_000),
			"100", tooLargeMsg},
		{"truncated field of 400001 bytes", "--XX\r\nContent-Disposition: form-data; name=\"dataset_ids\"\r\n\r\n\n" + strings.Repeat("x", 400_000),
			"100", noForm},
		{"empty filename is a file", part(`Content-Disposition: form-data; name="dataset_ids"; filename=""`, "x") + end, "100", noForm},
		{"quoted-printable stays raw", part("Content-Disposition: form-data; name=\"dataset_ids\"\r\nContent-Transfer-Encoding: quoted-printable", "=\r\n") + end,
			"102", "`dataset_ids` should be a list"},
		{"missing Content-Disposition", field("dataset_ids", "x") + part("Content-Type: text/plain", "x") + end, "100", noForm},
	} {
		t.Run(tc.name, func(t *testing.T) {
			v := newT1(t, "T1 text, one dataset")
			v.worker.answer = nil
			resp := v.shell.Serve(context.Background(), Request{Method: "POST", ContentType: "multipart/form-data; boundary=XX",
				Body: []byte(tc.body), UserID: v.g.IDMap["TA"]})
			wantAnswer(t, resp, 200, tc.code, tc.msg)
		})
	}
}

// Review q1d1 #3, #4: int()/float() strip str.isspace() but U+001C..U+001F,
// and CPython's 4300-digit limit on integer string conversion.
func TestNumberConversionEdges(t *testing.T) {
	kb := `"dataset_ids": ["c0ffee01c0ffee01c0ffee01c0ffee01"], "question": "q", `
	ones := func(n int) string { return strings.Repeat("1", n) }
	for _, tc := range []struct{ name, body, code, msg string }{
		{"threshold with U+001C", `{` + kb + `"similarity_threshold": "\u001c0.5"}`, "102", "`similarity_threshold` should be a number"},
		{"top_k with U+001F", `{` + kb + `"top_k": "5\u001f"}`, "102", "`top_k` should be an integer"},
		{"top_k with U+0085 is stripped", `{` + kb + `"top_k": "\u0085-5"}`, "102", "`top_k` must be greater than 0"},
		{"JSON literal of 4301 digits", `{"a": ` + ones(4301) + `}`, "100", "<BadRequest '400: Bad Request'>"},
		{"JSON literal of 4300 digits", `{` + kb + `"top_k": -` + ones(4300) + `}`, "102", "`top_k` must be greater than 0"},
		{"int() of 4301 digits", `{` + kb + `"top_k": "` + ones(4301) + `"}`, "102", "`top_k` should be an integer"},
		{"int() of 4300 digits with underscores", `{` + kb + `"top_k": "-1_` + ones(4299) + `"}`, "102", "`top_k` must be greater than 0"},
		{"str() of a 4302-digit window", `{` + kb + `"page": "` + ones(4300) + `", "page_size": 100, "rerank_candidates_count": 1}`, "100",
			"ValueError('Exceeds the limit (4300 digits) for integer string conversion; use sys.set_int_max_str_digits() to increase the limit')"},
		{"str() of a 4300-digit window", `{` + kb + `"page": "1` + strings.Repeat("0", 4298) + `", "page_size": 10, "rerank_candidates_count": 1}`, "102",
			"`rerank_candidates_count` must be at least `page` multiplied by `page_size` (1" + strings.Repeat("0", 4299) + ")"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			v := newT1(t, "T1 text, one dataset")
			v.worker.answer = nil
			resp := v.shell.Serve(context.Background(), Request{Method: "POST", ContentType: "application/json",
				Body: []byte(tc.body), UserID: v.g.IDMap["TA"]})
			wantAnswer(t, resp, 200, tc.code, tc.msg)
		})
	}
}

// bytes.decode(..., "replace") and urllib's unquote, as CPython 3.13 answers.
func TestPythonDecodeReplace(t *testing.T) {
	for in, want := range map[string]string{"\xff\xfe": "��", "\xe2\x82A": "�A", "\xe2\x82": "�",
		"\xf0\x9f\x98": "�", "\xed\xa0\x80": "���", "\xc0\xaf": "��",
		"\xf4\x90\x80\x80": "����", "a\x80\x80b": "a��b", "\xef\xbf\xbd": "�", "é😀": "é😀"} {
		if got := pyDecode([]byte(in), "utf-8"); got != want {
			t.Errorf("decode(%q) = %q, want %q", in, got, want)
		}
	}
	if got := pyDecode([]byte("a\xe9\xff"), "iso-8859-1"); got != "aéÿ" {
		t.Errorf("latin-1 %q", got)
	}
	if got := pyDecode([]byte("a\xe9"), "ascii"); got != "a�" {
		t.Errorf("ascii %q", got)
	}
	if got := unquote("%FF%FE%e2%82A"); got != "���A" {
		t.Errorf("unquote %q", got)
	}
}

// werkzeug decodes each field by its part charset (ascii, us-ascii, utf-8 or
// iso-8859-1; anything else is utf-8) with errors="replace", and keeps the raw
// body whatever the transfer encoding.
func TestMultipartCharset(t *testing.T) {
	part := func(ct, body string) string {
		return "--XX\r\nContent-Disposition: form-data; name=\"f\"\r\nContent-Type: " + ct + "\r\n\r\n" + body + "\r\n--XX--\r\n"
	}
	for _, tc := range []struct{ ct, body, want string }{
		{"text/plain; charset=ISO-8859-1", "\xe9", "é"},
		{"text/plain; charset=us-ascii", "\xe9", "�"},
		{"text/plain; charset=koi8-r", "\xe9", "�"},
		{"text/plain", "\xff\xfe", "��"},
		{"text/plain\r\nContent-Transfer-Encoding: quoted-printable", "=41", "=41"},
	} {
		form, err := parseMultipart("multipart/form-data; boundary=XX", []byte(part(tc.ct, tc.body)))
		if err != nil {
			t.Fatal(err)
		}
		if got, _ := form.Get("f"); got != tc.want {
			t.Errorf("%s: %q, want %q", tc.ct, got, tc.want)
		}
	}
}

// Every model endpoint must be one the worker may reach (its start frame's
// allow list) as the worker parses an api_base; the allow list compared as given.
func TestModelEndpointAllowList(t *testing.T) {
	visionHost := func(row *entity.TenantModelInstance) *entity.TenantModelInstance {
		row.Extra = `{"base_url": "http://Vision-Host:9000"}`
		return row
	}
	visionHostSpaced := func(row *entity.TenantModelInstance) *entity.TenantModelInstance {
		row.Extra = `{"base_url": " http://vision-host\t:9000"}`
		return row
	}

	stub := worker.Endpoint{Host: "model-stub.invalid", Port: 80}
	for _, tc := range []struct {
		name      string
		golden    string
		endpoints []worker.Endpoint
		vision    bool
		refused   bool
	}{
		{"no endpoint allowed", "T1 text, one dataset", nil, false, true},
		// The worker compares its allow list as given with the lowercased hostname.
		{"allow list host not lowercase", "T1 text, one dataset", []worker.Endpoint{{Host: "MODEL-STUB.invalid", Port: 80}}, false, true},
		{"other port", "T1 text, one dataset", []worker.Endpoint{{Host: "model-stub.invalid", Port: 8080}}, false, true},
		{"rerank endpoint", "V2 vision + rerank", []worker.Endpoint{stub}, false, false},
		{"vision endpoint not allowed", "V1 vision", []worker.Endpoint{stub}, true, true},
		{"vision endpoint allowed", "V1 vision", []worker.Endpoint{stub, {Host: "vision-host", Port: 9000}}, true, false},
		// The stored base_url is parsed as the worker parses it (review_q1d2_fix finding 2).
		{"vision endpoint with a leading space and a tab", "V1 vision", []worker.Endpoint{stub, {Host: "vision-host", Port: 9000}}, true, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			v := newT1(t, tc.golden)
			v.shell.Endpoints = tc.endpoints
			if tc.vision {
				patch := visionHost
				if strings.Contains(tc.name, "leading space") {
					patch = visionHostSpaced
				}
				v.shell.Store = patchStore{Store: v.shell.Store, instanceByName: patch}
			}
			resp := v.serve(t)
			if tc.refused {
				wantAnswer(t, resp, 200, "102", labMessage(refused(RefuseModelEndpoint)))
				if len(v.worker.frames) != 0 {
					t.Errorf("worker called")
				}
				return
			}
			if len(v.worker.frames) != 1 {
				t.Errorf("answer %s without a worker call", resp.Body)
			}
		})
	}
}

// callerFunc is a Caller.
type callerFunc func(ctx context.Context, request []byte) ([]byte, error)

func (f callerFunc) Call(ctx context.Context, request []byte) ([]byte, error) { return f(ctx, request) }

// PoolWorker sends the frame as JSON and reads the answer strictly; the pool's
// errors keep their names.
func TestPoolWorker(t *testing.T) {
	for _, tc := range []struct {
		name   string
		answer func(golden []byte) ([]byte, error)
		code   string
		msg    string
	}{
		{"result", func(golden []byte) ([]byte, error) { return golden, nil }, "0", ""},
		{"busy", func([]byte) ([]byte, error) { return nil, worker.ErrBusy }, "100", labMessage(failed(FailBusy))},
		{"deadline", func([]byte) ([]byte, error) { return nil, worker.ErrDeadline }, "100", labMessage(failed(FailDeadline))},
		{"not started", func([]byte) ([]byte, error) { return nil, worker.ErrNotStarted }, "100", labMessage(failed(FailStart))},
		{"memory", func([]byte) ([]byte, error) { return nil, worker.ErrMemory }, "100", labMessage(failed(FailMemory))},
		{"crash", func([]byte) ([]byte, error) { return nil, worker.ErrCrashed }, "100", labMessage(failed(FailWorker))},
		{"trailing brace", func(golden []byte) ([]byte, error) { return append(golden, '}'), nil }, "100", labMessage(failed(FailResult))},
		{"trailing bracket", func(golden []byte) ([]byte, error) { return append(golden, ']'), nil }, "100", labMessage(failed(FailResult))},
		{"fatal frame", func([]byte) ([]byte, error) { return []byte(`{"type":"fatal","code":"x"}`), nil }, "100", labMessage(failed(FailResult))},
		{"trailing data", func(golden []byte) ([]byte, error) { return append(golden, []byte(" {}")...), nil }, "100", labMessage(failed(FailResult))},
		{"not JSON", func([]byte) ([]byte, error) { return []byte("x"), nil }, "100", labMessage(failed(FailResult))},
	} {
		t.Run(tc.name, func(t *testing.T) {
			v := newT1(t, "T1 text, one dataset")
			fake := v.worker
			v.shell.Worker = PoolWorker{Pool: callerFunc(func(ctx context.Context, request []byte) ([]byte, error) {
				var frame RetrieveFrame
				decoder := json.NewDecoder(strings.NewReader(string(request)))
				decoder.UseNumber()
				if err := decoder.Decode(&frame); err != nil {
					t.Fatalf("frame is not JSON: %v", err)
				}
				result, err := fake.Retrieve(ctx, &frame)
				if err != nil {
					t.Fatal(err)
				}
				golden, _ := json.Marshal(result)
				return tc.answer(golden)
			})}
			resp := v.serve(t)
			if tc.code == "0" {
				assertGolden(t, v.g, v.c, resp)
				if len(fake.frames) == 1 {
					assertFrame(t, v.g, v.c, fake.frames[0])
				}
				return
			}
			wantAnswer(t, resp, 200, tc.code, tc.msg)
		})
	}
}

// modelEndpoint answers as canonical_index._model_endpoint over CPython
// 3.13.11's urlsplit (probed in the lab runtime).
func TestModelEndpoint(t *testing.T) {
	for base, want := range map[string]string{
		" http://h":          "h:80",
		"http://h\t":         "h:80",
		"http://H\nost:9000": "host:9000",
		"http://h:0":         "h:80",
		"HTTP://h":           "h:80",
		"http://u@h:81/x":    "h:81",
		"http://h:":          "h:80",
		"\x00http://h":       "h:80",
		"http://h:65535?q#f": "h:65535",
		"http://h:000080":    "h:80",
		"http://h:0000000":   "h:80",
		"http://h:0065536":   "",
		"http://h:+80":       "",
		"http://h: 80":       "",
		"http://[::1]:5":     "",
		"http://h:99999":     "",
		"http://h:８0":        "",
		"http://h:80\x00":    "",
		"https://h":          "",
		"http:h":             "",
		"http://h_1":         "",
		"http://":            "",
	} {
		host, port, ok := modelEndpoint(base)
		got := ""
		if ok {
			got = fmt.Sprintf("%s:%d", host, port)
		}
		if got != want {
			t.Errorf("modelEndpoint(%q) = %q, want %q", base, got, want)
		}
	}
}
