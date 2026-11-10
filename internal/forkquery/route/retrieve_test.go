package route

import (
	"context"
	"encoding/base64"
	"errors"
	"math/big"
	"net/http"
	"reflect"
	"strings"
	"testing"
	"time"

	"ragflow/internal/forkquery"
	"ragflow/internal/pyvalue"
)

// goldenRetrieve runs one golden case through Serve and through Retrieve on
// the same shell: Retrieve takes the body Serve decodes.
func goldenRetrieve(t *testing.T, g *goldenFileT, c *goldenCase) (Response, Answer, error, bool) {
	t.Helper()
	db := seed(t, g, c)
	worker := &fakeWorker{answer: goldenAnswer(t, g, c)}
	shell, _ := newShell(t, g, c, db, worker)
	req := request(t, g, c)
	served := shell.Serve(context.Background(), req)
	payload, err := decodeBody(req.ContentType, req.Body)
	if req.Method != http.MethodPost || req.UserID == "" || err != nil {
		// Transport, method and authentication answers stay Serve's (P5).
		return served, Answer{}, nil, false
	}
	answer, retrieveErr := shell.Retrieve(context.Background(), req.UserID, time.Time{}, payload)
	return served, answer, retrieveErr, true
}

// apiNamed is a Retrieve chunk renamed as the route renders it.
func apiNamed(chunk map[string]any) map[string]any {
	out := map[string]any{}
	for key, value := range chunk {
		if renamed, ok := APIKeys[key]; ok {
			key = renamed
		}
		out[key] = value
	}
	return out
}

// nativeOf decodes a JSON text as the route's values, then pyvalue.Native.
func nativeOf(t *testing.T, text string) any {
	t.Helper()
	parsed, err := pyvalue.JSONLoads(text, maxJSONDepth, pyvalue.SurrogateRefuse)
	if err != nil {
		t.Fatalf("decode %s: %v", text, err)
	}
	return pyvalue.Native(parsed)
}

// P6: on every success golden, Retrieve's chunks renamed by APIKeys equal
// Serve's chunks value for value (an int stays an int, a float a float), and
// its doc_aggs and total equal Serve's.
func TestRetrieveEqualsServe(t *testing.T) {
	g := loadGoldens(t)
	deviations := loadDeviations(t)
	served := 0
	for _, name := range throughWorker {
		var c *goldenCase
		for i := range g.Cases {
			if g.Cases[i].Name == name {
				c = &g.Cases[i]
			}
		}
		if _, deviates := deviations[name]; deviates || c == nil {
			continue
		}
		t.Run(name, func(t *testing.T) {
			resp, answer, err, reachable := goldenRetrieve(t, g, c)
			if !reachable || resp.Code != codeSuccess {
				return
			}
			served++
			if err != nil {
				t.Fatalf("Retrieve: %v; Serve answered %s", err, resp.Body)
			}
			body := nativeOf(t, string(resp.Body)).(map[string]any)
			data := body["data"].(map[string]any)
			var got []any
			for _, chunk := range answer.Chunks {
				got = append(got, apiNamed(chunk))
			}
			want, _ := data["chunks"].([]any)
			if len(got) != len(want) || (len(got) > 0 && !reflect.DeepEqual(got, want)) {
				t.Errorf("chunks\n got %#v\nwant %#v", got, want)
			}
			var aggs []any
			for _, agg := range answer.DocAggs {
				aggs = append(aggs, agg)
			}
			wantAggs, _ := data["doc_aggs"].([]any)
			if len(aggs) != len(wantAggs) || (len(aggs) > 0 && !reflect.DeepEqual(aggs, wantAggs)) {
				t.Errorf("doc_aggs %#v, want %#v", aggs, wantAggs)
			}
			if total, _ := data["total"].(int64); answer.Total != total {
				t.Errorf("total %d, want %v", answer.Total, data["total"])
			}
			if answer.RerankFallback != (body["rerank_fallback"] == true) {
				t.Errorf("rerank_fallback %v, body %s", answer.RerankFallback, resp.Body)
			}
			for _, chunk := range answer.Chunks {
				for key, value := range chunk {
					if _, isBig := value.(*big.Int); isBig {
						t.Errorf("chunk key %s keeps a *big.Int", key)
					}
				}
			}
		})
	}
	if served == 0 {
		t.Fatal("no success golden was compared")
	}
}

// P6: the chunks keep the engine's key names, an int stays int64 and a float
// float64.
func TestRetrieveKeepsEngineNamesAndNumberKinds(t *testing.T) {
	v := newT1(t, "T1 text, one dataset")
	kb, doc := v.g.IDMap["KB1"], v.g.IDMap["D1"]
	v.answerWith(func(frame *RetrieveFrame, _ *WorkerResult) (*WorkerResult, error) {
		ranks := `{"total":1,"chunks":[{"chunk_id":"c1","content_with_weight":"y","kb_id":"` + kb + `","doc_id":"` + doc +
			`","docnm_kwd":"n","page_num_int":[3],"similarity":1.0,"vector":[1.5]}],` +
			`"doc_aggs":[{"doc_id":"` + doc + `","doc_name":"n","count":1}]}`
		return &WorkerResult{Type: "result", RequestID: frame.RequestID, OK: true, Ranks: []byte(ranks)}, nil
	})
	payload, err := decodeBody("application/json", v.c.requestBody(t))
	if err != nil {
		t.Fatal(err)
	}
	answer, err := v.shell.Retrieve(context.Background(), v.g.IDMap["TA"], time.Time{}, payload)
	if err != nil {
		t.Fatal(err)
	}
	want := map[string]any{"chunk_id": "c1", "content_with_weight": "y", "kb_id": kb, "doc_id": doc, "docnm_kwd": "n",
		"page_num_int": []any{int64(3)}, "similarity": 1.0}
	if len(answer.Chunks) != 1 || !reflect.DeepEqual(answer.Chunks[0], want) {
		t.Errorf("chunks %#v, want %#v", answer.Chunks, want)
	}
	wantAggs := []map[string]any{{"doc_id": doc, "doc_name": "n", "count": int64(1)}}
	if !reflect.DeepEqual(answer.DocAggs, wantAggs) || answer.Total != 1 {
		t.Errorf("doc_aggs %#v total %d", answer.DocAggs, answer.Total)
	}
}

func (c *goldenCase) requestBody(t *testing.T) []byte {
	t.Helper()
	body, err := base64.StdEncoding.DecodeString(c.Request.Body.B64)
	if err != nil {
		t.Fatal(err)
	}
	return body
}

// P6: a question that strips to nothing is an empty success with empty lists
// (Serve answers doc_aggs as an empty dict).
func TestRetrieveWhitespaceQuestion(t *testing.T) {
	g := loadGoldens(t)
	for i := range g.Cases {
		c := &g.Cases[i]
		if c.Name != "question whitespace" {
			continue
		}
		resp, answer, err, reachable := goldenRetrieve(t, g, c)
		if !reachable || resp.Code != codeSuccess || !strings.Contains(string(resp.Body), `"doc_aggs":{}`) {
			t.Fatalf("Serve answered %s", resp.Body)
		}
		if err != nil || answer.Chunks == nil || answer.DocAggs == nil || len(answer.Chunks) != 0 || len(answer.DocAggs) != 0 ||
			answer.Total != 0 {
			t.Errorf("Retrieve %#v, %v; want empty lists", answer, err)
		}
		return
	}
	t.Fatal("no golden \"question whitespace\"")
}

// P7: every error golden reachable after decoding answers Retrieve an *Error
// with the envelope's code and message, a lab refusal marked as one.
func TestRetrieveErrorsEqualTheEnvelope(t *testing.T) {
	g := loadGoldens(t)
	deviations := loadDeviations(t)
	compared := 0
	for i := range g.Cases {
		c := &g.Cases[i]
		if row, deviates := deviations[c.Name]; deviates && row.Lab == "router" {
			continue
		}
		t.Run(c.Name, func(t *testing.T) {
			resp, _, err, reachable := goldenRetrieve(t, g, c)
			if !reachable || resp.Code == codeSuccess {
				return
			}
			compared++
			var routeErr *Error
			if !errors.As(err, &routeErr) {
				t.Fatalf("Retrieve error %v; Serve answered %s", err, resp.Body)
			}
			refusal := resp.Code == codeDataError && strings.HasPrefix(resp.Message, "lab refused ")
			if routeErr.Code != resp.Code || routeErr.Message != resp.Message || routeErr.Refusal != refusal {
				t.Errorf("Retrieve %+v; Serve code %d message %q", routeErr, resp.Code, resp.Message)
			}
		})
	}
	if compared == 0 {
		t.Fatal("no error golden was compared")
	}
}

// accessSpy counts the access checks.
type accessSpy struct {
	Store
	calls int
}

func (s *accessSpy) Accessible(ctx context.Context, kbID, userID string) (bool, error) {
	s.calls++
	return s.Store.Accessible(ctx, kbID, userID)
}

// P12 (R-7): Retrieve without a user is a lab failure; no access check runs
// on an empty user.
func TestRetrieveWithoutUser(t *testing.T) {
	v := newT1(t, "T1 text, one dataset")
	spy := &accessSpy{Store: v.shell.Store}
	v.shell.Store = spy
	payload, err := decodeBody("application/json", v.c.requestBody(t))
	if err != nil {
		t.Fatal(err)
	}
	_, err = v.shell.Retrieve(context.Background(), "", time.Time{}, payload)
	var routeErr *Error
	if !errors.As(err, &routeErr) || routeErr.Refusal || routeErr.Code != codeException ||
		routeErr.Message != failed(FailIdentity).message() {
		t.Fatalf("error %v, want the identity failure", err)
	}
	if spy.calls != 0 || len(v.worker.frames) != 0 {
		t.Errorf("access checks %d, worker calls %d", spy.calls, len(v.worker.frames))
	}
}

// Retrieve gives a zero deadline now + Timeout, and keeps a given one.
func TestRetrieveDeadline(t *testing.T) {
	v := newT1(t, "T1 text, one dataset")
	now := time.Now()
	v.shell.Now = func() time.Time { return now }
	v.shell.Timeout = 10 * time.Minute
	var got []time.Time
	v.deleg.register = func(d forkquery.Delegation) { got = append(got, d.Deadline) }
	given := time.Now().Add(time.Hour)
	for _, deadline := range []time.Time{{}, given} {
		payload, _ := decodeBody("application/json", v.c.requestBody(t))
		if _, err := v.shell.Retrieve(context.Background(), v.g.IDMap["TA"], deadline, payload); err != nil {
			t.Fatal(err)
		}
	}
	if len(got) != 2 || !got[0].Equal(now.Add(10*time.Minute)) || !got[1].Equal(given) {
		t.Errorf("delegation deadlines %v", got)
	}
}
