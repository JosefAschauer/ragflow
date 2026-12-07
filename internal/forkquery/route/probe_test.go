package route

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"math/big"
	"os"
	"reflect"
	"strings"
	"testing"
	"time"

	"ragflow/internal/forkquery/worker"
	"ragflow/internal/pyvalue"
)

// probeFramesFile is the shared probe frame contract (wp9_design.md §3.2 (b)):
// Go's RetrieveLegs frames for the jobs' payload; the Python reader
// (canonical_probe.read_probe_request) admits the same file.
const probeFramesFile = sidecarDir + "/testdata/probe_frames.json"

// probeComputeFile is the U3 golden of the pure frames (the vendored functions).
const probeComputeFile = sidecarDir + "/testdata/probe_compute_goldens.json"

// jobPayload is the coverage and evaluation jobs' request body in decodeBody's
// value domain (wp9_design.md §3.2 "Job payload").
func jobPayload(datasetID, question string) *pyvalue.Dict {
	payload := pyvalue.NewDict()
	payload.Set("dataset_ids", []any{datasetID})
	payload.Set("question", question)
	payload.Set("page", big.NewInt(1))
	payload.Set("page_size", big.NewInt(10))
	payload.Set("top_k", big.NewInt(10))
	payload.Set("similarity_threshold", 0.0)
	payload.Set("vector_similarity_weight", 0.3)
	return payload
}

// probeT1 is the T1 world with a probe shell (fixed request id). KB1 is at
// vision generation 17 (P-RC267 U5 O3): the shared frame file carries a value
// the route read from the row, not the seeded default.
func probeT1(t *testing.T) *t1 {
	t.Helper()
	v := newT1(t, "T1 text, one dataset")
	setVisionGeneration(t, v.db, v.g.IDMap["KB1"], 17)
	v.shell.Probe = true
	v.shell.NewRequestID = func() string { return "probe-frame-1" }
	return v
}

func legsOf(domains ...string) FrameLegs {
	if len(domains) == 0 {
		return FrameLegs{}
	}
	return FrameLegs{SymbolDomains: domains}
}

// W1: a frame without legs marshals without the key (every Serve frame stays
// byte-identical); with legs, null domains marshal as null.
func TestFrameLegsOmitted(t *testing.T) {
	plain, _ := json.Marshal(&RetrieveFrame{Type: "retrieve"})
	if bytes.Contains(plain, []byte("legs")) {
		t.Fatalf("a frame without legs carries the key: %s", plain)
	}
	withNull, _ := json.Marshal(&RetrieveFrame{Legs: &FrameLegs{}})
	if !bytes.HasSuffix(withNull, []byte(`"legs":{"symbol_domains":null,"retrieval_by_children":false}}`)) {
		t.Fatalf("legs = %s", withNull)
	}
}

// W7: the job payload through the real RetrieveLegs builds the frame the
// jobs' fork retrievals need, and it equals the shared frame file.
func TestRetrieveLegsJobFrame(t *testing.T) {
	var frames []any
	for _, legs := range []FrameLegs{legsOf(), legsOf("tcm")} {
		v := probeT1(t)
		answer, err := v.shell.RetrieveLegs(context.Background(), v.g.IDMap["TA"], time.Time{},
			jobPayload(v.g.IDMap["KB1"], "cold herb decoction"), legs)
		if err != nil {
			t.Fatalf("RetrieveLegs: %v", err)
		}
		if len(v.worker.frames) != 1 || len(answer.Chunks) == 0 {
			t.Fatalf("frames %d chunks %d", len(v.worker.frames), len(answer.Chunks))
		}
		frame := v.worker.frames[0]
		var params map[string]any
		raw, _ := json.Marshal(frame.Params)
		decoder := json.NewDecoder(bytes.NewReader(raw))
		decoder.UseNumber()
		if err := decoder.Decode(&params); err != nil {
			t.Fatal(err)
		}
		want := map[string]any{"question": "cold herb decoction", "page": json.Number("1"), "size": json.Number("10"),
			"similarity_threshold": json.Number("0.0"), "vector_similarity_weight": json.Number("0.3"), "doc_ids": nil,
			"knn_top_k": json.Number("10"), "knn_num_candidates": json.Number("2048"), "highlight": false,
			"rerank_candidates_count": nil, "include_knowledge_compilation": true}
		if !reflect.DeepEqual(params, want) {
			t.Errorf("params\n got %#v\nwant %#v", params, want)
		}
		if frame.Models.Rerank != nil || frame.Legs == nil || !reflect.DeepEqual(*frame.Legs, legs) {
			t.Errorf("rerank %#v legs %#v", frame.Models.Rerank, frame.Legs)
		}
		frame.Token = "token-a-0123456789abcdef" // the registry's random token
		body, _ := json.Marshal(frame)
		frames = append(frames, json.RawMessage(body))
	}
	numbers := func(text []byte) any {
		decoder := json.NewDecoder(bytes.NewReader(text))
		decoder.UseNumber()
		var out any
		if err := decoder.Decode(&out); err != nil {
			t.Fatal(err)
		}
		return out
	}
	raw, err := os.ReadFile(probeFramesFile)
	if err != nil {
		t.Fatal(err)
	}
	got, _ := json.Marshal(frames)
	want, _ := numbers(raw).(map[string]any)
	// Numbers compare as written (0.0 stays 0.0, the float the worker reads).
	if !reflect.DeepEqual(want["frames"], numbers(got)) {
		t.Errorf("the shared frame file differs from Go's frames; Go's:\n%s", got)
	}
}

// W8, W8b: legs only on the probe shell, the probe shell only with legs,
// refused before any read and any worker call.
func TestLegsScope(t *testing.T) {
	v := newT1(t, "T1 text, one dataset")
	payload := jobPayload(v.g.IDMap["KB1"], "q")
	_, err := v.shell.RetrieveLegs(context.Background(), v.g.IDMap["TA"], time.Time{}, payload, legsOf())
	var routeErr *Error
	if !errors.As(err, &routeErr) || routeErr.Lab != FailLegsScope || routeErr.Code != codeException {
		t.Errorf("RetrieveLegs on the interactive shell: %v", err)
	}
	p := probeT1(t)
	if _, err := p.shell.Retrieve(context.Background(), p.g.IDMap["TA"], time.Time{}, jobPayload(p.g.IDMap["KB1"], "q")); !errors.As(err, &routeErr) || routeErr.Lab != FailLegsRequired {
		t.Errorf("Retrieve on the probe shell: %v", err)
	}
	resp := p.serve(t)
	wantAnswer(t, resp, 200, "100", labMessage(failed(FailLegsRequired)))
	if len(v.worker.frames)+len(p.worker.frames) != 0 || v.deleg.released+p.deleg.released != 0 {
		t.Errorf("a refused request reached the worker or the registry")
	}
}

// FailLegs: domains that are neither null nor a sorted list of distinct
// names are refused before the pipeline.
func TestRetrieveLegsRefusesBadDomains(t *testing.T) {
	for _, legs := range []FrameLegs{{SymbolDomains: []string{}}, legsOf("tcm", "music"), legsOf("tcm", "tcm")} {
		v := probeT1(t)
		_, err := v.shell.RetrieveLegs(context.Background(), v.g.IDMap["TA"], time.Time{}, jobPayload(v.g.IDMap["KB1"], "q"), legs)
		var routeErr *Error
		if !errors.As(err, &routeErr) || routeErr.Lab != FailLegs || len(v.worker.frames) != 0 {
			t.Errorf("legs %#v: %v", legs, err)
		}
	}
	v := probeT1(t)
	if _, err := v.shell.RetrieveLegs(context.Background(), "", time.Time{}, jobPayload(v.g.IDMap["KB1"], "q"), legsOf()); err == nil {
		t.Error("a request without a user was served")
	}
}

// LegsAnswer keeps the worker's values in the Python value domain (1.0 stays
// a float, an int a *big.Int), vector popped; its errors carry the jobs'
// failure classes.
func TestRetrieveLegsAnswerAndErrorClasses(t *testing.T) {
	v := probeT1(t)
	kb, doc := v.g.IDMap["KB1"], v.g.IDMap["D1"]
	v.answerWith(func(frame *RetrieveFrame, _ *WorkerResult) (*WorkerResult, error) {
		ranks := `{"total":3,"chunks":[{"chunk_id":"c1","content_with_weight":"y","kb_id":"` + kb + `","doc_id":"` + doc +
			`","page_num_int":[123456789012345678901234567890],"similarity":1.0,"vector":[1.5]}],"doc_aggs":[]}`
		return &WorkerResult{Type: "result", RequestID: frame.RequestID, OK: true, Ranks: []byte(ranks)}, nil
	})
	answer, err := v.shell.RetrieveLegs(context.Background(), v.g.IDMap["TA"], time.Time{}, jobPayload(kb, "q"), legsOf())
	if err != nil {
		t.Fatal(err)
	}
	if answer.Total != 3 || len(answer.Chunks) != 1 {
		t.Fatalf("answer %#v", answer)
	}
	chunk := answer.Chunks[0]
	similarity, _ := chunk.Get("similarity")
	pages, _ := chunk.Get("page_num_int")
	if _, isFloat := similarity.(float64); !isFloat || chunk.Has("vector") {
		t.Errorf("similarity %#v vector kept %v", similarity, chunk.Has("vector"))
	}
	if n, isBig := pages.([]any)[0].(*big.Int); !isBig || n.String() != "123456789012345678901234567890" {
		t.Errorf("page %#v", pages)
	}
	cases := []struct {
		name   string
		answer func(*RetrieveFrame) (*WorkerResult, error)
		check  func(*Error) bool
	}{
		{"output boundary", func(f *RetrieveFrame) (*WorkerResult, error) {
			return &WorkerResult{Type: "result", RequestID: f.RequestID, Boundary: "output_nonfinite"}, nil
		}, func(e *Error) bool { return e.Lab == FailBoundary && e.Boundary == "output_nonfinite" && !e.Exception }},
		{"worker exception", func(f *RetrieveFrame) (*WorkerResult, error) {
			return &WorkerResult{Type: "result", RequestID: f.RequestID, Error: &ErrorFrame{Type: "builtins.RuntimeError",
				Repr: "RuntimeError('embedding down')", Str: "embedding down", Code: json.RawMessage("null")}}, nil
		}, func(e *Error) bool {
			return e.Exception && e.Code == codeException && e.Lab == "" && e.Str == "embedding down" &&
				e.Message == "RuntimeError('embedding down')"
		}},
		{"busy", func(*RetrieveFrame) (*WorkerResult, error) { return nil, worker.ErrBusy },
			func(e *Error) bool { return e.Lab == FailBusy && !e.Exception }},
		{"deadline", func(*RetrieveFrame) (*WorkerResult, error) { return nil, worker.ErrDeadline },
			func(e *Error) bool { return e.Lab == FailDeadline }},
	}
	for _, tc := range cases {
		v := probeT1(t)
		v.worker.answer = tc.answer
		_, err := v.shell.RetrieveLegs(context.Background(), v.g.IDMap["TA"], time.Time{}, jobPayload(kb, "q"), legsOf())
		var routeErr *Error
		if !errors.As(err, &routeErr) || !tc.check(routeErr) {
			t.Errorf("%s: %#v", tc.name, routeErr)
		}
	}
}

// fakeCaller records the probe frames and answers them.
type fakeCaller struct {
	frames [][]byte
	answer func(request map[string]any) ([]byte, error)
}

func (f *fakeCaller) Call(_ context.Context, request []byte) ([]byte, error) {
	f.frames = append(f.frames, request)
	var decoded map[string]any
	_ = json.Unmarshal(request, &decoded)
	return f.answer(decoded)
}

func okAnswer(key string, value string) func(map[string]any) ([]byte, error) {
	return func(request map[string]any) ([]byte, error) {
		return []byte(`{"type":"result","request_id":"` + request["request_id"].(string) + `","ok":true,"rerank_fallback":[],"` +
			key + `":` + value + `}`), nil
	}
}

func loads(t *testing.T, text string) any {
	t.Helper()
	v, err := pyvalue.JSONLoads(text, maxJSONDepth, pyvalue.SurrogatePass)
	if err != nil {
		t.Fatal(err)
	}
	return v
}

// W14: chunks travel to ground and score as JSONDumps of the worker's values
// (1.0 stays 1.0, a big int stays exact, non-ASCII text unescaped).
func TestProbeFramesAreJSONDumps(t *testing.T) {
	chunk := loads(t, `{"content_with_weight":"Ω 督脉 yin","similarity":1.0,"docnm_kwd":"b.pdf","page_num_int":[123456789012345678901234567890],"doc_id":"d"}`).(*pyvalue.Dict)
	caller := &fakeCaller{answer: okAnswer("ground", `{"rank":1,"term":"yin","branch":"text"}`)}
	p := &Probe{Pool: caller, NewRequestID: func() string { return "p-1" }}
	got, err := p.Ground(context.Background(), []*pyvalue.Dict{chunk}, []string{"yin", "督脉"})
	if err != nil || *got != (Ground{Rank: 1, Term: "yin", Branch: "text"}) {
		t.Fatalf("ground %#v %v", got, err)
	}
	want := `{"type": "ground", "request_id": "p-1", "chunks": [{"content_with_weight": "Ω 督脉 yin", "similarity": 1.0, ` +
		`"docnm_kwd": "b.pdf", "page_num_int": [123456789012345678901234567890], "doc_id": "d"}], "terms": ["yin", "督脉"]}`
	if string(caller.frames[0]) != want {
		t.Errorf("ground frame\n got %s\nwant %s", caller.frames[0], want)
	}
	caller.answer = okAnswer("score", `{"question":"q","recall":1.0,"mrr":1.0}`)
	gold := loads(t, `{"question":"q","gold_citations":[{"doc":"b.pdf","page":3,"region":null}],"negatives":[]}`).(*pyvalue.Dict)
	row, err := p.Score(context.Background(), gold, []*pyvalue.Dict{chunk})
	if err != nil {
		t.Fatal(err)
	}
	if recall, _ := row.Get("recall"); recall != 1.0 {
		t.Errorf("row %s", pyvalue.JSONDumps(row))
	}
	want = `{"type": "score", "request_id": "p-1", "case": {"question": "q", "gold_citations": [{"doc": "b.pdf", "page": 3, ` +
		`"region": null}], "negatives": []}, "chunks": [{"docnm_kwd": "b.pdf", "doc_id": "d", "page_num_int": ` +
		`[123456789012345678901234567890]}]}`
	if string(caller.frames[1]) != want {
		t.Errorf("score frame\n got %s\nwant %s", caller.frames[1], want)
	}
}

// sentCase is the case of the last score frame.
func sentCase(t *testing.T, caller *fakeCaller) map[string]any {
	t.Helper()
	var frame map[string]any
	if err := json.Unmarshal(caller.frames[len(caller.frames)-1], &frame); err != nil {
		t.Fatal(err)
	}
	return frame["case"].(map[string]any)
}

// W15a-W15d: the case's citations projected and normalised as the fork's
// _gold_citations reads them; the normalised forms are the ones the U3
// golden scored equal to the fork's raw values.
func TestScoreProjectsTheCase(t *testing.T) {
	raw, err := os.ReadFile(probeComputeFile)
	if err != nil {
		t.Fatal(err)
	}
	var golden struct {
		Score []struct {
			Name string         `json:"name"`
			Case map[string]any `json:"case"`
		} `json:"score"`
		Overflow []struct {
			Error string `json:"error"`
		} `json:"overflow"`
	}
	if err := json.Unmarshal(raw, &golden); err != nil {
		t.Fatal(err)
	}
	goldenCase := func(prefix string) map[string]any {
		for _, cell := range golden.Score {
			if strings.HasPrefix(cell.Name, prefix) {
				return cell.Case
			}
		}
		t.Fatalf("no golden cell %s", prefix)
		return nil
	}
	caller := &fakeCaller{answer: okAnswer("score", `{"question":"q"}`)}
	p := &Probe{Pool: caller}
	score := func(text string, chunks ...string) (*pyvalue.Dict, error) {
		var list []*pyvalue.Dict
		for _, c := range chunks {
			list = append(list, loads(t, c).(*pyvalue.Dict))
		}
		return p.Score(context.Background(), loads(t, text).(*pyvalue.Dict), list)
	}
	// W15a: unread keys of the case, its citations and the chunks are not sent (Infinity among them).
	if _, err := score(`{"question":"q","id":"x","source":"managed","turns":[NaN],"gold_citations":[{"doc":"b.pdf","page":3,`+
		`"region":"","note":Infinity,"excerpt":"t"}],"negatives":[]}`, `{"docnm_kwd":"b.pdf","similarity":NaN,"vector":[1.0],`+
		`"content_with_weight":"x","positions":[[3,1,2,3,4]]}`); err != nil {
		t.Fatal(err)
	}
	got := sentCase(t, caller)
	if want := map[string]any{"question": "q", "gold_citations": []any{map[string]any{"doc": "b.pdf", "page": 3.0, "region": ""}},
		"negatives": []any{}}; !reflect.DeepEqual(got, want) {
		t.Errorf("W15a case %#v", got)
	}
	if last := string(caller.frames[len(caller.frames)-1]); strings.Contains(last, "similarity") || strings.Contains(last, "vector") ||
		!strings.Contains(last, `"positions": [[3, 1, 2, 3, 4]]`) {
		t.Errorf("W15a chunk %s", last)
	}
	// W15b: a ±Infinity page answers the fork's error row without a frame (in either list).
	for _, text := range []string{
		`{"question":"  q  ","gold_citations":[{"doc":"b.pdf","page":Infinity}],"negatives":[]}`,
		`{"question":"  q  ","gold_citations":[],"negatives":[{"doc":"b.pdf","page":-Infinity}]}`,
	} {
		before := len(caller.frames)
		row, err := score(text)
		if err != nil || len(caller.frames) != before {
			t.Fatalf("W15b: %v, %d frames sent", err, len(caller.frames)-before)
		}
		if pyvalue.JSONDumps(row) != `{"question": "q", "error": "`+golden.Overflow[0].Error+`"}` {
			t.Errorf("W15b row %s", pyvalue.JSONDumps(row))
		}
	}
	// A citation whose doc is empty is skipped before its page is read: no overflow.
	if row, err := score(`{"question":"q","gold_citations":[{"doc":"  ","page":Infinity},null,{}],"negatives":[]}`); err != nil || row.Has("error") {
		t.Errorf("empty-doc citation: %v %v", row, err)
	}
	if got := sentCase(t, caller); len(got["gold_citations"].([]any)) != 0 {
		t.Errorf("empty-doc citations sent: %#v", got)
	}
	// W15c: a NaN page is sent as null; the fork scored the same case (the golden's).
	if _, err := score(`{"question":"q","gold_citations":[{"doc":"Neurobiology of Acupuncture.pdf","page":NaN,"region":null}],"negatives":[]}`); err != nil {
		t.Fatal(err)
	}
	if got, want := sentCase(t, caller), goldenCase("W15c"); !reflect.DeepEqual(got, want) {
		t.Errorf("W15c case %#v, golden %#v", got, want)
	}
	// W15d: a non-finite doc or region is sent as its str().
	if _, err := score(`{"question":"q","gold_citations":[{"doc":Infinity,"page":3,"region":NaN}],"negatives":[]}`); err != nil {
		t.Fatal(err)
	}
	if got, want := sentCase(t, caller), goldenCase("W15d"); !reflect.DeepEqual(got, want) {
		t.Errorf("W15d case %#v, golden %#v", got, want)
	}
	if _, err := score(`{"question":"q","gold_citations":[{"doc":"d","page":[NaN],"region":[-Infinity]}],"negatives":[]}`); err != nil {
		t.Fatal(err)
	}
	if got := sentCase(t, caller)["gold_citations"].([]any)[0]; !reflect.DeepEqual(got, map[string]any{"doc": "d", "page": nil, "region": "[-inf]"}) {
		t.Errorf("nested non-finite: %#v", got)
	}
	// A question holding a non-finite number, and any lone surrogate (not UTF-8: the worker's frame decoder would
	// end the worker), are refused before any call.
	for _, text := range []string{
		`{"question":NaN,"gold_citations":[],"negatives":[]}`,
		`{"question":"q\ud800","gold_citations":[],"negatives":[]}`,
		`{"question":"q","gold_citations":[{"doc":"b\udc00.pdf","page":1}],"negatives":[]}`,
	} {
		before := len(caller.frames)
		_, err := score(text)
		var routeErr *Error
		if !errors.As(err, &routeErr) || routeErr.Lab != FailProbeValue || len(caller.frames) != before {
			t.Errorf("%s: %v", text, err)
		}
	}
}

// Review r1 #1: a stored case the fork's _gold_citations cannot read is
// answered with the evaluation runner's row {question, error: str(exc)}: Go
// sends the malformed part unprojected (finite stand-in, nothing after it) and
// the worker's scorer raises; an Infinity page met first is Go's own row. The
// cells and rows are the vendored runner's (probe_compute_goldens.json
// "runner"); the Python side pins that the sent case raises that error.
func TestScoreMalformedCasesAreTheRunnersRows(t *testing.T) {
	raw, err := os.ReadFile(probeComputeFile)
	if err != nil {
		t.Fatal(err)
	}
	var golden struct {
		Runner []struct {
			Name    string            `json:"name"`
			RawJSON string            `json:"raw_json"`
			Sent    map[string]any    `json:"sent"`
			Row     map[string]string `json:"row"`
		} `json:"runner"`
	}
	if err := json.Unmarshal(raw, &golden); err != nil {
		t.Fatal(err)
	}
	if len(golden.Runner) < 12 {
		t.Fatalf("%d runner cells", len(golden.Runner))
	}
	for _, cell := range golden.Runner {
		t.Run(cell.Name, func(t *testing.T) {
			caller := &fakeCaller{answer: func(r map[string]any) ([]byte, error) {
				text, _ := json.Marshal(cell.Row["error"])
				return []byte(`{"type":"result","request_id":"` + r["request_id"].(string) + `","ok":false,"rerank_fallback":[],` +
					`"error":{"type":"builtins.AttributeError","repr":"x","str":` + string(text) + `,"code":null}}`), nil
			}}
			p := &Probe{Pool: caller}
			row, err := p.Score(context.Background(), loads(t, cell.RawJSON).(*pyvalue.Dict), nil)
			if err != nil {
				t.Fatal(err)
			}
			if cell.Sent == nil {
				if len(caller.frames) != 0 {
					t.Fatalf("a frame was sent for %s", cell.Name)
				}
			} else if got := sentCase(t, caller); !reflect.DeepEqual(got, cell.Sent) {
				t.Errorf("sent case %#v, want %#v", got, cell.Sent)
			}
			if want := `{"question": ` + pyvalue.JSONDumps(cell.Row["question"]) + `, "error": ` +
				pyvalue.JSONDumps(cell.Row["error"]) + `}`; pyvalue.JSONDumps(row) != want {
				t.Errorf("row %s, want %s", pyvalue.JSONDumps(row), want)
			}
		})
	}
}

// Review r1 (astra #4): a coverage_plan name holding a lone surrogate is
// refused before any call.
func TestCoveragePlanRefusesALoneSurrogate(t *testing.T) {
	caller := &fakeCaller{answer: okAnswer("plan", `{"unknown":true}`)}
	p := &Probe{Pool: caller}
	_, err := p.CoveragePlan(context.Background(), "tcm\xed\xa0\x80")
	var routeErr *Error
	if !errors.As(err, &routeErr) || routeErr.Lab != FailProbeValue || len(caller.frames) != 0 {
		t.Fatalf("lone surrogate: %v, %d frames", err, len(caller.frames))
	}
	if _, err := p.CoveragePlan(context.Background(), "tcm"); err != nil || len(caller.frames) != 1 {
		t.Fatalf("a valid name: %v", err)
	}
}

// The probe answers are decoded strictly; failures carry their class.
func TestProbeAnswers(t *testing.T) {
	caller := &fakeCaller{answer: okAnswer("maps", `{"maps":[{"name":"/m/tcm.json","sha256":"ab"},{"name":"/m/x.json","sha256":null}],`+
		`"available":["tcm","x"],"available_error":null,"known_domains":["tcm"],"listing_errors":[]}`)}
	p := &Probe{Pool: caller}
	maps, err := p.SymbolMaps(context.Background())
	if err != nil || len(maps.Maps) != 2 || maps.Maps[1].SHA256 != nil || !reflect.DeepEqual(maps.KnownDomains, []string{"tcm"}) {
		t.Fatalf("maps %#v %v", maps, err)
	}
	caller.answer = okAnswer("plan", `{"probes":[{"concept":"c","queries":["a b","a"],"terms":["a b","a"]}],"vocabulary_gaps":{"shen":["kidney","spirit"]}}`)
	plan, err := p.CoveragePlan(context.Background(), "tcm")
	if err != nil || plan.Unknown || len(plan.Probes) != 1 || !reflect.DeepEqual(plan.VocabularyGaps["shen"], []string{"kidney", "spirit"}) {
		t.Fatalf("plan %#v %v", plan, err)
	}
	if !strings.Contains(string(caller.frames[1]), `"symbol_map": "tcm"`) {
		t.Errorf("plan frame %s", caller.frames[1])
	}
	caller.answer = okAnswer("plan", `{"unknown":true}`)
	if plan, err := p.CoveragePlan(context.Background(), "x"); err != nil || !plan.Unknown {
		t.Errorf("unknown plan %#v %v", plan, err)
	}
	failures := []struct {
		name   string
		answer func(map[string]any) ([]byte, error)
		check  func(*Error) bool
	}{
		{"unknown key", okAnswer("maps", `{"maps":[],"available":[],"known_domains":[],"extra":1}`),
			func(e *Error) bool { return e.Lab == FailResult }},
		{"boundary", func(r map[string]any) ([]byte, error) {
			return []byte(`{"type":"result","request_id":"` + r["request_id"].(string) + `","ok":false,"boundary":"symbol_map","rerank_fallback":[]}`), nil
		}, func(e *Error) bool { return e.Lab == FailBoundary && e.Boundary == "symbol_map" }},
		{"exception", func(r map[string]any) ([]byte, error) {
			return []byte(`{"type":"result","request_id":"` + r["request_id"].(string) + `","ok":false,"error":{"type":"json.decoder.JSONDecodeError",` +
				`"repr":"JSONDecodeError('x')","str":"Expecting value","code":null},"rerank_fallback":[]}`), nil
		}, func(e *Error) bool {
			return e.Exception && e.Message == "Expecting value" && e.Str == "Expecting value" && e.Code == codeException
		}},
		{"busy", func(map[string]any) ([]byte, error) { return nil, worker.ErrBusy },
			func(e *Error) bool { return e.Lab == FailBusy }},
		{"not started", func(map[string]any) ([]byte, error) { return nil, worker.ErrNotStarted },
			func(e *Error) bool { return e.Lab == FailStart }},
		{"another request's answer", func(map[string]any) ([]byte, error) {
			return []byte(`{"type":"result","request_id":"other","ok":true,"rerank_fallback":[],"plan":{"unknown":true}}`), nil
		}, func(e *Error) bool { return e.Lab == FailResult }},
	}
	for _, tc := range failures {
		caller.answer = tc.answer
		_, err := p.CoveragePlan(context.Background(), "tcm")
		var routeErr *Error
		if !errors.As(err, &routeErr) || !tc.check(routeErr) {
			t.Errorf("%s: %#v", tc.name, err)
		}
	}
}

// The probe pool's checker admits a retrieve answer and each pure answer,
// and nothing else.
func TestCheckProbeResult(t *testing.T) {
	for _, ok := range []string{
		`{"type":"result","request_id":"r","ok":true,"ranks":{"total":0,"chunks":[]},"rerank_fallback":[]}`,
		`{"type":"result","request_id":"r","ok":true,"rerank_fallback":[],"maps":{"maps":[],"available":[],"available_error":null,"known_domains":[],"listing_errors":[]}}`,
		`{"type":"result","request_id":"r","ok":true,"rerank_fallback":[],"plan":{"unknown":true}}`,
		`{"type":"result","request_id":"r","ok":true,"rerank_fallback":[],"ground":{"rank":0,"term":"","branch":""}}`,
		`{"type":"result","request_id":"r","ok":true,"rerank_fallback":[],"score":{"question":"q"}}`,
		`{"type":"result","request_id":"r","ok":false,"rerank_fallback":[],"boundary":"legs"}`,
	} {
		if err := CheckProbeResult([]byte(ok)); err != nil {
			t.Errorf("%s: %v", ok, err)
		}
	}
	for _, bad := range []string{
		`{"type":"result","request_id":"r","ok":true,"rerank_fallback":[],"plan":{"unknown":true},"ground":{"rank":0,"term":"","branch":""}}`,
		`{"type":"result","request_id":"r","ok":true,"rerank_fallback":[],"maps":{"maps":[],"available":[],"known_domains":[],"x":1}}`,
		`{"type":"result","request_id":"r","ok":true,"rerank_fallback":[]}{}`,
		`{"type":"fatal","code":"x"}`,
	} {
		if err := CheckProbeResult([]byte(bad)); err == nil {
			t.Errorf("admitted %s", bad)
		}
	}
	if CheckResult([]byte(`{"type":"result","request_id":"r","ok":true,"rerank_fallback":[],"plan":{"unknown":true}}`)) == nil {
		t.Error("the query pool's checker admits a probe answer")
	}
}

// The probe start type announces the probe protocol over the query start frame.
func TestProbeStart(t *testing.T) {
	start := worker.Start{GatewayURL: "http://127.0.0.1:1", Allow: []worker.Endpoint{{Host: "127.0.0.1", Port: 1}}}
	probe := worker.ProbeStart{Start: start}
	a, _ := start.Frame()
	b, _ := probe.Frame()
	if !bytes.Equal(a, b) || probe.Protocol() != "fork-probe.v1" || probe.Name() != "canonical-probe" || start.Protocol() != "fork-query.v1" {
		t.Errorf("probe start %s %s %s", b, probe.Protocol(), probe.Name())
	}
}
