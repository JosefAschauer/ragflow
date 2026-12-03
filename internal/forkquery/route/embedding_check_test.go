package route

import (
	"context"
	"errors"
	"strings"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/pyvalue"
)

const (
	checkData   = `{"summary":{"kb_id":"kb1","avg_cos_sim":0.95},"results":[]}`
	checkPrefix = `{"type":"result","request_id":"c1","ok":true,"check":`
)

// P5 and the verdict shapes: a check answer carries rerank_fallback, always
// empty; missing or non-empty ends the worker. Each status carries the fork's
// result shape.
func TestCheckResultAcceptsTheCheckAnswer(t *testing.T) {
	accepted := map[string]string{
		"true":          checkPrefix + `{"status":true,"result":` + checkData + `},"rerank_fallback":[]}`,
		"not_effective": checkPrefix + `{"status":"not_effective","result":{"code":10,"message":"m","data":` + checkData + `}},"rerank_fallback":[]}`,
		"false":         checkPrefix + `{"status":false,"result":"No embedded chunks are available to compare."},"rerank_fallback":[]}`,
		"error":         `{"type":"result","request_id":"c1","ok":false,"error":{"type":"builtins.ValueError","repr":"r","str":"s","code":null},"rerank_fallback":[]}`,
		"boundary":      `{"type":"result","request_id":"c1","ok":false,"boundary":"embedding_check_samples","rerank_fallback":[]}`,
	}
	for name, frame := range accepted {
		if err := CheckResult([]byte(frame)); err != nil {
			t.Errorf("%s: CheckResult = %v", name, err)
		}
		answer, err := decodeCheck([]byte(frame))
		if err != nil {
			t.Fatalf("%s: decodeCheck = %v", name, err)
		}
		if answer.Verdict != nil && answer.Verdict.Status != name {
			t.Errorf("%s: status %q", name, answer.Verdict.Status)
		}
	}
	answer, _ := decodeCheck([]byte(accepted["not_effective"]))
	if v := answer.Verdict; v.Code != 10 || v.Message != "m" || string(v.Data) != checkData {
		t.Errorf("not_effective verdict %+v", v)
	}
	answer, _ = decodeCheck([]byte(accepted["false"]))
	if v := answer.Verdict; v.Message != "No embedded chunks are available to compare." || v.Data != nil {
		t.Errorf("false verdict %+v", v)
	}
	answer, _ = decodeCheck([]byte(accepted["true"]))
	if v := answer.Verdict; string(v.Data) != checkData {
		t.Errorf("true verdict %+v", v)
	}
}

// P5, P2: the frames a check answer must not be; each ends the worker.
func TestCheckResultRejectsMalformedCheckAnswers(t *testing.T) {
	verdict := `{"status":true,"result":` + checkData + `}`
	rejected := map[string]string{
		"rerank_fallback missing":    checkPrefix + verdict + `}`,
		"rerank_fallback non-empty":  checkPrefix + verdict + `,"rerank_fallback":[{"kind":"multimodal","error":"x"}]}`,
		"unknown key":                checkPrefix + verdict + `,"rerank_fallback":[],"extra":1}`,
		"ranks and check":            checkPrefix + verdict + `,"ranks":{},"rerank_fallback":[]}`,
		"unknown verdict key":        checkPrefix + `{"status":true,"result":` + checkData + `,"x":1},"rerank_fallback":[]}`,
		"status other":               checkPrefix + `{"status":"maybe","result":` + checkData + `},"rerank_fallback":[]}`,
		"true with a string":         checkPrefix + `{"status":true,"result":"x"},"rerank_fallback":[]}`,
		"false with a dict":          checkPrefix + `{"status":false,"result":{}},"rerank_fallback":[]}`,
		"not_effective without code": checkPrefix + `{"status":"not_effective","result":{"message":"m","data":{}}},"rerank_fallback":[]}`,
		"ok false with a check":      `{"type":"result","request_id":"c1","ok":false,"check":` + verdict + `,"rerank_fallback":[]}`,
		"trailing data":              checkPrefix + verdict + `,"rerank_fallback":[]} {}`,
	}
	for name, frame := range rejected {
		if err := CheckResult([]byte(frame)); err == nil {
			t.Errorf("%s: CheckResult accepted %s", name, frame)
		}
	}
	// decodeResult stays ranks-only: a check answer is not a retrieval answer.
	if _, err := decodeResult([]byte(checkPrefix + verdict + `,"rerank_fallback":[]}`)); err == nil {
		t.Error("decodeResult accepted a check answer")
	}
	// The check decoder requires the field the retrieval decoder tolerates absent.
	if _, err := decodeCheck([]byte(`{"type":"result","request_id":"c1","ok":false,"boundary":"x"}`)); err == nil {
		t.Error("decodeCheck accepted an answer without rerank_fallback")
	}
}

// R8 (route half): a frame over the pool's request bound is refused by name
// before any pool call; one under it reaches the pool.
func TestEmbeddingCheckFrameBound(t *testing.T) {
	calls := 0
	pool := PoolWorker{Pool: callerFunc(func(_ context.Context, request []byte) ([]byte, error) {
		calls++
		return []byte(`{"type":"result","request_id":"c1","ok":false,"boundary":"x","rerank_fallback":[]}`), nil
	})}
	frame := &EmbeddingCheckFrame{Type: "embedding_check", RequestID: "c1",
		Samples: []EmbeddingCheckSample{{ChunkID: "c", ContentWithWeight: strings.Repeat("x", worker.MaxRequestFrame)}}}
	if _, err := pool.EmbeddingCheck(context.Background(), frame); !errors.Is(err, ErrCheckFrameSize) || calls != 0 {
		t.Fatalf("over the bound: %v, %d calls", err, calls)
	}
	frame.Samples[0].ContentWithWeight = "x"
	answer, err := pool.EmbeddingCheck(context.Background(), frame)
	if err != nil || calls != 1 || answer.Boundary != "x" {
		t.Fatalf("under the bound: %+v %v, %d calls", answer, err, calls)
	}
}

// R7 (key half): the stored credential as _decode_api_key_config reads it.
func TestCheckModelKeyIs(t *testing.T) {
	for _, tc := range []struct {
		raw, key string
		want     bool
	}{
		{"", "", true},
		{"", "k", false},
		{"k", "k", true},
		{"k", "", false},
		{`{"api_key":"k","is_tools":true}`, "k", true},
		{`{"api_key":"k"}`, "other", false},
		{`{"is_tools":false}`, "", true},
		{`{"api_key":null}`, "", true},
		{`{"api_key":"k","region":"eu"}`, "k", false},
		{`"k"`, `"k"`, true},
		{`{not json`, `{not json`, true},
	} {
		if got := (&CheckModel{rawKey: tc.raw}).KeyIs(tc.key); got != tc.want {
			t.Errorf("KeyIs(%q) on %q = %v, want %v", tc.key, tc.raw, got, tc.want)
		}
	}
}

// R6, R7: the owner resolution's failures are the fork's exceptions, a failed
// read, or the lab's refusal of a config the fork would serve.
func TestCheckModelFailure(t *testing.T) {
	raised, database, reason := CheckModelFailure(lookupError("Model x not found"))
	if !raised || database || reason != "" {
		t.Errorf("LookupError: %v %v %q", raised, database, reason)
	}
	raised, database, _ = CheckModelFailure(errors.New("read failed"))
	if !raised || !database {
		t.Errorf("store error: %v %v", raised, database)
	}
	raised, _, _ = CheckModelFailure(refused(RefuseModelExtra))
	if !raised {
		t.Error("an undecodable extra is the fork's exception")
	}
	raised, _, reason = CheckModelFailure(refused(RefuseModelConfig))
	if raised || !strings.Contains(reason, "cannot be served by the lab") {
		t.Errorf("model_config: %v %q", raised, reason)
	}
}

func TestEndpointAllowed(t *testing.T) {
	endpoints := []worker.Endpoint{{Host: "model-egress", Port: 18080}}
	for base, want := range map[string]bool{
		"http://model-egress:18080":       true,
		"http://MODEL-EGRESS:18080/v1":    true,
		"http://model-egress:18081":       false,
		"https://model-egress:18080":      false,
		"http://api.jina.ai/v1/embedding": false,
		// P-PARSERS T2 U10 (pin EP5): the shared endpoint rule. A bracket in the
		// userinfo is urlsplit's ValueError; an embedded tab is removed.
		"http://a[@model-egress:18080/v1": false,
		"http://model-\tegress:18080/v1":  true,
	} {
		if got := EndpointAllowed(base, endpoints); got != want {
			t.Errorf("EndpointAllowed(%q) = %v", base, got)
		}
	}
}

// TestBuildConfigAppliesTheEndpointRule pins the query worker's model configs
// to the shared endpoint rule (P-PARSERS T2 pin EP5): a base the sidecar's
// urlsplit raises on is refused as the model's config; an embedded tab is
// removed as urlsplit removes it.
func TestBuildConfigAppliesTheEndpointRule(t *testing.T) {
	for base, ok := range map[string]bool{
		"http://model-egress:18080/v1":    true,
		"http://model-\tegress:18080/v1":  true,
		"http://a[@model-egress:18080/v1": false,
		"http://u\uff0fx@model-egress/v1": false,
	} {
		extra := pyvalue.NewDict()
		extra.Set("base_url", base)
		_, err := buildConfig("p", &entity.TenantModel{}, "embedding", extra, pyvalue.NewDict(), func() int { return 8192 })
		if (err == nil) != ok {
			t.Errorf("buildConfig(%q): err = %v, want ok %v", base, err, ok)
		}
	}
}
