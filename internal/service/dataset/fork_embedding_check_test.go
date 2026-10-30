package dataset

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math/big"
	"reflect"
	"strings"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/engine"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/pyvalue"

	"gorm.io/gorm"
)

// The candidate of the check pins: tm-1 of forkModelWorld on the keyless
// runtime endpoint.
const checkRef = "jina-embeddings-v4@jina-runtime@HuggingFace"

var checkEndpoints = []worker.Endpoint{{Host: "model-egress", Port: 18080}}

// fakeCheckWorker is the query worker side: it records the frames and
// answers as scripted.
type fakeCheckWorker struct {
	frames []*route.EmbeddingCheckFrame
	answer *route.CheckAnswer
	err    error
	// onCheck runs at each check with its number (a writer between the
	// check and the next pass, an ordering journal).
	onCheck func(n int)
}

func (f *fakeCheckWorker) EmbeddingCheck(_ context.Context, frame *route.EmbeddingCheckFrame) (*route.CheckAnswer, error) {
	f.frames = append(f.frames, frame)
	if f.onCheck != nil {
		f.onCheck(len(f.frames))
	}
	return f.answer, f.err
}

func passing() *route.CheckAnswer {
	return &route.CheckAnswer{OK: true, Verdict: &route.Verdict{Status: "true", Data: json.RawMessage(`{"summary":{}}`)}}
}

// fakeSampleStore is the sampler's Qdrant reads.
type fakeSampleStore struct {
	ids       []any
	chunks    map[string]any
	scrollErr error
	getErr    error
	scrolls   []string
	gets      []string
}

func (s *fakeSampleStore) ScrollAvailableIDs(_ context.Context, collection, kbID string) ([]any, error) {
	s.scrolls = append(s.scrolls, collection+"/"+kbID)
	return s.ids, s.scrollErr
}

func (s *fakeSampleStore) GetChunk(_ context.Context, baseName, chunkID string, datasetIDs []string) (interface{}, error) {
	s.gets = append(s.gets, chunkID)
	if s.getErr != nil {
		return nil, s.getErr
	}
	if c, ok := s.chunks[chunkID]; ok {
		return c, nil
	}
	return nil, nil
}

// checkWorld is a fork update fixture (kb-f of tenant-1, chunkNum chunks,
// model world tm-1) with the check's worker and sampler reads faked.
func checkWorld(t *testing.T, chunkNum int64) (*DatasetService, *gorm.DB, *fakeCheckWorker, *fakeSampleStore) {
	t.Helper()
	svc, db := forkUpdateFixture(t, `{}`, chunkNum)
	forkModelWorld(t, db, svc)
	w, store := useCheck(t, svc)
	return svc, db, w, store
}

// useCheck installs a passing fake worker (on the keyless runtime endpoint)
// and empty sampler reads.
func useCheck(t *testing.T, svc *DatasetService) (*fakeCheckWorker, *fakeSampleStore) {
	t.Helper()
	w := &fakeCheckWorker{answer: passing()}
	svc.forkCheck = &forkCheck{worker: w, endpoints: checkEndpoints, timeout: time.Minute}
	store := &fakeSampleStore{}
	previous := forkEmbeddingStoreOf
	forkEmbeddingStoreOf = func(engine.DocEngine) forkEmbeddingStore { return store }
	t.Cleanup(func() { forkEmbeddingStoreOf = previous })
	return w, store
}

// useOffsets replaces the sampler's draw; calls records (limit, n).
func useOffsets(t *testing.T, offsets func(limit, n int) []int) *[][2]int {
	t.Helper()
	calls := &[][2]int{}
	previous := forkSampleOffsets
	forkSampleOffsets = func(limit, n int) []int {
		*calls = append(*calls, [2]int{limit, n})
		return offsets(limit, n)
	}
	t.Cleanup(func() { forkSampleOffsets = previous })
	return calls
}

func firstN(_, n int) []int {
	out := make([]int, n)
	for i := range out {
		out[i] = i
	}
	return out
}

func ids(n int) []any {
	out := make([]any, n)
	for i := range out {
		out[i] = "c" + big.NewInt(int64(i)).String()
	}
	return out
}

func check(svc *DatasetService, requester, embdID, checkNum string) ForkCheckAnswer {
	if checkNum == "" {
		return svc.CheckForkEmbedding(context.Background(), "kb-f", requester, embdID, nil, false)
	}
	value, err := pyvalue.JSONLoads(checkNum, 64, pyvalue.SurrogatePass)
	if err != nil {
		panic(err)
	}
	return svc.CheckForkEmbedding(context.Background(), "kb-f", requester, embdID, value, true)
}

func assertAnswer(t *testing.T, label string, got ForkCheckAnswer, code common.ErrorCode, message string) {
	t.Helper()
	if got.Code != code || got.Message != message {
		t.Fatalf("%s: answer %d %q, want %d %q", label, got.Code, got.Message, code, message)
	}
}

// N1, N2: pyInt is int() of the JSON value the route reads.
func TestPyInt(t *testing.T) {
	for raw, want := range map[string]string{
		"3": "3", `"3"`: "3", `" 3 "`: "3", `"1_0"`: "10", "2.7": "2", "-2.7": "-2", "true": "1", "false": "0", "0": "0",
		"9007199254740993": "9007199254740993", "1e20": "100000000000000000000", "1e23": "99999999999999991611392",
		`"-7"`: "-7",
	} {
		value, err := pyvalue.JSONLoads(raw, 64, pyvalue.SurrogatePass)
		if err != nil {
			t.Fatal(err)
		}
		n, err := pyInt(value, true)
		if err != nil || n.String() != want {
			t.Errorf("int(%s) = %v %v, want %s", raw, n, err, want)
		}
	}
	if n, err := pyInt(nil, false); err != nil || n.Int64() != defaultForkCheckNum {
		t.Errorf("absent: %v %v", n, err)
	}
	for _, raw := range []string{`"x"`, `"2.5"`, `"1__0"`, "null", "[]", "{}", "1e400", "NaN", `""`} {
		value, err := pyvalue.JSONLoads(raw, 64, pyvalue.SurrogatePass)
		if err != nil {
			t.Fatal(err)
		}
		if n, err := pyInt(value, true); err == nil {
			t.Errorf("int(%s) = %v, want an exception", raw, n)
		}
	}
}

// N2: an int() failure is the route's except before the sampler: 102
// "Internal server error", no read, no frame.
func TestForkCheckNumRaisesBeforeTheSampler(t *testing.T) {
	svc, _, w, store := checkWorld(t, 5)
	for _, raw := range []string{`"x"`, `"2.5"`, `"1__0"`, "null", "[]", "{}"} {
		assertAnswer(t, raw, check(svc, "tenant-1", checkRef, raw), common.CodeDataError, route.MessageInternalError)
	}
	if len(w.frames) != 0 || len(store.scrolls) != 0 {
		t.Fatalf("frames %d, scrolls %v", len(w.frames), store.scrolls)
	}
}

// S1, E9: one scroll, the offsets drawn over min(total, 1000) for
// min(n, total), each sampled id read by its external id ("c1" is not a
// UUID), and the sample dicts the fork builds; the frame carries them with
// the owner's model and the dataset.
func TestForkSamplerBuildsTheForksSampleDicts(t *testing.T) {
	svc, _, w, store := checkWorld(t, 5)
	store.ids = []any{"c0", "c1", "c2", "c3"}
	store.chunks = map[string]any{
		"c1": map[string]any{"id": "c1", "kb_id": "kb-f", "doc_id": "d1", "docnm_kwd": "Doc", "content_with_weight": "text",
			"question_kwd": []any{"q?"}, "page_num_int": []any{float64(2)}, "position_int": []any{[]any{float64(2), float64(1)}},
			"top_int": []any{float64(7)}, "available_int": float64(1), "q_3_vec": []any{0.5, float64(1), 0.25}},
		// Falsy stored values take the fork's `or ""` / `or []`.
		"c3": map[string]any{"id": "c3", "kb_id": "kb-f", "content_with_weight": float64(0), "question_kwd": false},
	}
	calls := useOffsets(t, func(int, int) []int { return []int{1, 2, 3} })
	assertAnswer(t, "check", check(svc, "tenant-1", checkRef, "3"), common.CodeSuccess, "")
	if !reflect.DeepEqual(*calls, [][2]int{{4, 3}}) || !reflect.DeepEqual(store.scrolls, []string{"ragflow_tenant-1/kb-f"}) ||
		!reflect.DeepEqual(store.gets, []string{"c1", "c2", "c3"}) {
		t.Fatalf("draws %v, scrolls %v, gets %v", *calls, store.scrolls, store.gets)
	}
	if len(w.frames) != 1 {
		t.Fatalf("frames %d", len(w.frames))
	}
	raw, err := json.Marshal(w.frames[0])
	if err != nil {
		t.Fatal(err)
	}
	var frame map[string]any
	_ = json.Unmarshal(raw, &frame)
	if !strings.HasPrefix(frame["request_id"].(string), "c-") {
		t.Errorf("request_id %v", frame["request_id"])
	}
	delete(frame, "request_id")
	var want map[string]any
	_ = json.Unmarshal([]byte(`{"type":"embedding_check","kb":{"id":"kb-f","tenant_id":"tenant-1"},"embd_id":"`+checkRef+`",
		"model":{"llm_factory":"HuggingFace","llm_name":"jina-embeddings-v4","model_type":"embedding",
		  "api_base":"http://model-egress:18080","max_tokens":8192,"profile":null,"runtime_model_name":"jina-embeddings-v4"},
		"samples":[
		 {"chunk_id":"c1","kb_id":"kb-f","doc_id":"d1","doc_name":"Doc","vector_field":"q_3_vec","vector_dim":3,
		  "vector":[0.5,1,0.25],"page_num_int":[2],"position_int":[[2,1]],"top_int":[7],"content_with_weight":"text",
		  "question_kwd":["q?"]},
		 {"chunk_id":"c2","kb_id":"kb-f","doc_id":null,"doc_name":null,"vector_field":null,"vector_dim":0,"vector":[],
		  "page_num_int":null,"position_int":null,"top_int":null,"content_with_weight":"","question_kwd":[]},
		 {"chunk_id":"c3","kb_id":"kb-f","doc_id":null,"doc_name":null,"vector_field":null,"vector_dim":0,"vector":[],
		  "page_num_int":null,"position_int":null,"top_int":null,"content_with_weight":"","question_kwd":[]}]}`), &want)
	if !reflect.DeepEqual(frame, want) {
		t.Fatalf("frame:\n got %s", raw)
	}
}

// S1: n = min(n, total), limit = min(total, 1000); the real draw is n
// distinct sorted offsets below limit.
func TestForkSamplerWindow(t *testing.T) {
	for _, tc := range []struct {
		total    int
		checkNum string
		want     [2]int
	}{
		{4, "", [2]int{4, 4}},
		{10, "", [2]int{10, 5}},
		{1500, "3", [2]int{1000, 3}},
		{1500, "1000", [2]int{1000, 1000}},
		{700, "9007199254740993", [2]int{700, 700}},
	} {
		t.Run(fmt.Sprintf("%d_%s", tc.total, tc.checkNum), func(t *testing.T) {
			svc, _, w, store := checkWorld(t, 5)
			store.ids = ids(tc.total)
			calls := useOffsets(t, firstN)
			assertAnswer(t, tc.checkNum, check(svc, "tenant-1", checkRef, tc.checkNum), common.CodeSuccess, "")
			if !reflect.DeepEqual(*calls, [][2]int{tc.want}) || len(w.frames[0].Samples) != tc.want[1] {
				t.Errorf("total %d check_num %q: draws %v, samples %d", tc.total, tc.checkNum, *calls, len(w.frames[0].Samples))
			}
		})
	}
	offsets := forkSampleOffsets(1000, 50)
	seen := map[int]bool{}
	for i, o := range offsets {
		if o < 0 || o >= 1000 || seen[o] || (i > 0 && offsets[i-1] > o) {
			t.Fatalf("offsets %v", offsets)
		}
		seen[o] = true
	}
}

// S2: with points, a negative n or n over the window is random.sample's
// ValueError: 102 "Internal server error", no frame.
func TestForkSamplerSampleErrors(t *testing.T) {
	for _, tc := range []struct {
		total    int
		checkNum string
	}{{3, "-1"}, {3, "-2.7"}, {1500, "1001"}, {1500, "9007199254740993"}} {
		t.Run(fmt.Sprintf("%d_%s", tc.total, tc.checkNum), func(t *testing.T) {
			svc, _, w, store := checkWorld(t, 5)
			store.ids = ids(tc.total)
			assertAnswer(t, tc.checkNum, check(svc, "tenant-1", checkRef, tc.checkNum), common.CodeDataError, route.MessageInternalError)
			if len(w.frames) != 0 {
				t.Errorf("total %d check_num %s sent a frame", tc.total, tc.checkNum)
			}
		})
	}
}

// E3, E5, S3: no available points (a missing collection reads the same) or
// n = 0 send the frame with no samples: the copied verdict answers "No
// embedded chunks are available to compare.", which the route maps to 102.
func TestForkSamplerEmptySampleListStillAsksTheWorker(t *testing.T) {
	noChunks := &route.CheckAnswer{OK: true, Verdict: &route.Verdict{Status: "false", Message: "No embedded chunks are available to compare."}}
	for _, tc := range []struct {
		name     string
		ids      []any
		checkNum string
	}{{"no points", []any{}, ""}, {"missing collection", nil, ""}, {"negative n, no points", nil, "-1"},
		{"huge n, no points", nil, "9007199254740993"}, {"n = 0", ids(4), "0"}, {"false", ids(4), "false"}} {
		t.Run(tc.name, func(t *testing.T) {
			svc, _, w, store := checkWorld(t, 5)
			store.ids = tc.ids
			w.answer = noChunks
			calls := useOffsets(t, firstN)
			assertAnswer(t, tc.name, check(svc, "tenant-1", checkRef, tc.checkNum), common.CodeDataError, "No embedded chunks are available to compare.")
			if len(w.frames) != 1 || w.frames[0].Samples == nil || len(w.frames[0].Samples) != 0 || len(store.gets) != 0 {
				t.Errorf("%s: frames %d gets %v", tc.name, len(w.frames), store.gets)
			}
			if tc.ids == nil && len(*calls) != 0 {
				t.Errorf("%s: draw before the total check", tc.name)
			}
		})
	}
}

// X1: a store error, a sampled point without a payload id (its storage id
// is not the chunk's: GetChunk's ErrScope) and a non-text id raise: 102
// "Internal server error", no frame.
func TestForkSamplerStoreFailures(t *testing.T) {
	for name, setup := range map[string]func(*fakeSampleStore){
		"scroll error": func(s *fakeSampleStore) { s.scrollErr = errors.New("qdrant 503") },
		"no payload id": func(s *fakeSampleStore) {
			s.ids = []any{"a7f3a2b0-1c2d-5e6f-8a9b-0c1d2e3f4a5b"}
			s.getErr = qdrant.ErrScope
		},
		"numeric id": func(s *fakeSampleStore) { s.ids = []any{float64(12)} },
		"two vector keys": func(s *fakeSampleStore) {
			s.ids = []any{"c0"}
			s.chunks = map[string]any{"c0": map[string]any{"q_2_vec": []any{1.0, 2.0}, "x_vec": []any{1.0}}}
		},
	} {
		t.Run(name, func(t *testing.T) {
			svc, _, w, store := checkWorld(t, 5)
			setup(store)
			useOffsets(t, firstN)
			assertAnswer(t, name, check(svc, "tenant-1", checkRef, ""), common.CodeDataError, route.MessageInternalError)
			if len(w.frames) != 0 {
				t.Errorf("%s sent a frame", name)
			}
		})
	}
}

// E1, E2, E7 (mapping): the worker's verdicts as the route answers them.
func TestForkCheckRouteMapsTheVerdict(t *testing.T) {
	svc, _, w, _ := checkWorld(t, 5)
	data := json.RawMessage(`{"summary":{"avg_cos_sim":0.5},"results":[]}`)
	w.answer = &route.CheckAnswer{OK: true, Verdict: &route.Verdict{Status: "true", Data: data}}
	got := check(svc, "tenant-1", checkRef, "")
	if got.Code != common.CodeSuccess || string(got.Data) != string(data) {
		t.Fatalf("true: %+v", got)
	}
	w.answer = &route.CheckAnswer{OK: true, Verdict: &route.Verdict{Status: "not_effective", Code: 10, Message: "below 0.9", Data: data}}
	got = check(svc, "tenant-1", checkRef, "")
	if got.Code != common.CodeNotEffective || got.Message != "below 0.9" || string(got.Data) != string(data) {
		t.Fatalf("not_effective: %+v", got)
	}
	w.answer = &route.CheckAnswer{OK: true, Verdict: &route.Verdict{Status: "false", Message: "Embedding failure. boom"}}
	assertAnswer(t, "false", check(svc, "tenant-1", checkRef, ""), common.CodeDataError, "Embedding failure. boom")
}

// P1: the worker's failures. An exception escaping the verdict and every
// transport error are the route's except; a boundary or gateway refusal is
// the lab's, by name.
func TestForkCheckWorkerFailures(t *testing.T) {
	svc, _, w, _ := checkWorld(t, 5)
	for name, tc := range map[string]struct {
		answer  *route.CheckAnswer
		err     error
		message string
	}{
		"error":    {answer: &route.CheckAnswer{Error: &route.ErrorFrame{Type: "builtins.ValueError"}}, message: route.MessageInternalError},
		"deadline": {err: context.DeadlineExceeded, message: route.MessageInternalError},
		"busy":     {err: worker.ErrBusy, message: route.MessageInternalError},
		"boundary": {answer: &route.CheckAnswer{Boundary: "embedding_check_samples"}, message: "the query worker refused the embedding check (embedding_check_samples) (lab refusal fork_embedding_check_boundary)"},
		"refused":  {answer: &route.CheckAnswer{Refused: true}, message: "the query worker refused the embedding check (gateway_refusal) (lab refusal fork_embedding_check_boundary)"},
	} {
		w.answer, w.err = tc.answer, tc.err
		assertAnswer(t, name, check(svc, "tenant-1", checkRef, ""), common.CodeDataError, tc.message)
	}
}

// accessStore is the route store with the dataset's access and row
// scripted (R4) or the owner's provider hidden (R6).
type accessStore struct {
	route.DBStore
	accessible  bool
	missingRow  bool
	hideOwnerOf string
}

func (s accessStore) Accessible(context.Context, string, string) (bool, error) {
	return s.accessible, nil
}

func (s accessStore) KnowledgebaseByID(ctx context.Context, id string) (*route.Knowledgebase, error) {
	if s.missingRow {
		return nil, nil
	}
	return s.DBStore.KnowledgebaseByID(ctx, id)
}

func (s accessStore) ProviderByTenantAndName(ctx context.Context, tenantID, name string) (*entity.TenantModelProvider, error) {
	if tenantID == s.hideOwnerOf {
		return nil, nil
	}
	return s.DBStore.ProviderByTenantAndName(ctx, "tenant-1", name)
}

// R4, R5, R6: the fork's order before any frame: accessible ("no
// authorization"), get_by_id ("Invalid Dataset ID"), embd_id, the
// requester's availability (its text), the owner's resolution (a
// LookupError raises: "Internal server error").
func TestForkCheckPreSteps(t *testing.T) {
	svc, db, w, store := checkWorld(t, 5)
	assertAnswer(t, "other tenant", check(svc, "tenant-2", checkRef, ""), common.CodeDataError, "no authorization")
	if r := svc.CheckForkEmbedding(context.Background(), "kb-gone", "tenant-1", checkRef, nil, false); r.Message != "no authorization" {
		t.Fatalf("unknown dataset: %+v", r)
	}
	svc.forkModels.store = accessStore{DBStore: route.DBStore{DB: db}, accessible: true, missingRow: true}
	assertAnswer(t, "row vanished", check(svc, "tenant-1", checkRef, ""), common.CodeDataError, "Invalid Dataset ID")
	svc.forkModels.store = route.DBStore{DB: db}
	assertAnswer(t, "no embd_id", check(svc, "tenant-1", "", ""), common.CodeDataError, "`embd_id` is required.")
	assertAnswer(t, "availability", check(svc, "tenant-1", "bge-m3@Builtin", ""), common.CodeDataError, builtinRefusal)
	// The requester (tenant-2, with access) resolves the candidate; the owner
	// tenant-1 does not: resolve_model_config's LookupError is not caught.
	svc.forkModels.store = accessStore{DBStore: route.DBStore{DB: db}, accessible: true, hideOwnerOf: "tenant-1"}
	assertAnswer(t, "owner", check(svc, "tenant-2", checkRef, ""), common.CodeDataError, route.MessageInternalError)
	if len(w.frames) != 0 || len(store.scrolls) != 0 {
		t.Fatalf("frames %d, scrolls %v", len(w.frames), store.scrolls)
	}
}

// R7: the lab's admission of the candidate after int(check_num): an endpoint
// the query worker cannot reach, a stored key that is not the worker's key,
// or no query workers at all, each by name before any read or frame.
func TestForkCheckLabAdmission(t *testing.T) {
	svc, db, w, store := checkWorld(t, 5)
	svc.forkCheck.endpoints = []worker.Endpoint{{Host: "jina-egress", Port: 8080}}
	assertAnswer(t, "endpoint", check(svc, "tenant-1", checkRef, ""), common.CodeDataError,
		"the embedding check cannot run model '"+checkRef+"' in the lab: its endpoint is not one the query worker may reach (lab refusal fork_embedding_check_model)")
	svc.forkCheck.endpoints = checkEndpoints
	svc.forkCheck.key = "worker-key"
	assertAnswer(t, "key", check(svc, "tenant-1", checkRef, ""), common.CodeDataError,
		"the embedding check cannot run model '"+checkRef+"' in the lab: its stored API key is not the query worker's key (lab refusal fork_embedding_check_model)")
	if err := db.Model(&entity.TenantModelInstance{}).Where("id = ?", "inst-rt").Update("api_key", "worker-key").Error; err != nil {
		t.Fatal(err)
	}
	assertAnswer(t, "same key", check(svc, "tenant-1", checkRef, ""), common.CodeSuccess, "")
	// int(check_num) raises before the lab admission (r2-2).
	svc.forkCheck.key = "other"
	assertAnswer(t, "int first", check(svc, "tenant-1", checkRef, `"x"`), common.CodeDataError, route.MessageInternalError)
	svc.forkCheck = nil
	assertAnswer(t, "no workers", check(svc, "tenant-1", checkRef, ""), common.CodeDataError, refusalCheckUnavailable)
	if len(w.frames) != 1 || len(store.scrolls) != 1 {
		t.Fatalf("frames %d, scrolls %v", len(w.frames), store.scrolls)
	}
}

// R8: a frame over the pool's request bound is the lab's refusal by name,
// and the pool is never called.
func TestForkCheckFrameOverTheBound(t *testing.T) {
	svc, _, _, store := checkWorld(t, 5)
	calls := 0
	svc.forkCheck.worker = route.PoolWorker{Pool: callerFunc(func(context.Context, []byte) ([]byte, error) {
		calls++
		return nil, errors.New("unreachable")
	})}
	store.ids = []any{"c0", "c1"}
	text := strings.Repeat("x", worker.MaxRequestFrame/2+1)
	store.chunks = map[string]any{"c0": map[string]any{"content_with_weight": text}, "c1": map[string]any{"content_with_weight": text}}
	useOffsets(t, firstN)
	assertAnswer(t, "frame", check(svc, "tenant-1", checkRef, ""), common.CodeDataError, refusalCheckFrame)
	if calls != 0 {
		t.Fatalf("pool called %d times", calls)
	}
}

// callerFunc is a route.Caller.
type callerFunc func(ctx context.Context, request []byte) ([]byte, error)

func (f callerFunc) Call(ctx context.Context, request []byte) ([]byte, error) { return f(ctx, request) }
