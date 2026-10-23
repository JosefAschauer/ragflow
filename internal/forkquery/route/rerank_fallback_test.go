package route

import (
	"encoding/json"
	"errors"
	"os"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/common"

	"go.uber.org/zap"
	"go.uber.org/zap/zapcore"
	"go.uber.org/zap/zaptest/observer"
)

// rerankFallbackFile is the frame the query worker answered for a rerank that
// fell back (test_canonical_query.py test_rerank_fallback_on_every_result).
const rerankFallbackFile = sidecarDir + "/testdata/q1_rerank_fallback_result.json"

var stubFallback = []RerankFallback{{Kind: "multimodal", Error: "stub rerank failure"}}

func observeLogs(t *testing.T) *observer.ObservedLogs {
	t.Helper()
	core, logs := observer.New(zapcore.DebugLevel)
	old := common.Logger
	common.Logger = zap.New(core)
	t.Cleanup(func() { common.Logger = old })
	return logs
}

// The worker's own frame passes the pool's strict check and carries the records.
func TestRerankFallbackGoldenFrame(t *testing.T) {
	raw, err := os.ReadFile(rerankFallbackFile)
	if err != nil {
		t.Fatal(err)
	}
	if err := CheckResult(raw); err != nil {
		t.Fatalf("CheckResult: %v", err)
	}
	result, err := decodeResult(raw)
	if err != nil {
		t.Fatal(err)
	}
	if !result.OK || !reflect.DeepEqual(result.RerankFallback, stubFallback) {
		t.Errorf("ok %v, rerank_fallback %+v", result.OK, result.RerankFallback)
	}
}

// A record is decoded as strictly as the frame: any other key or shape ends the worker.
func TestRerankFallbackRecordsAreStrict(t *testing.T) {
	base := `{"type":"result","request_id":"r","ok":false,"boundary":"kb_scope","rerank_fallback":%s}`
	if _, err := decodeResult([]byte(strings.Replace(base, "%s", `[]`, 1))); err != nil {
		t.Errorf("empty list: %v", err)
	}
	if _, err := decodeResult([]byte(`{"type":"result","request_id":"r","ok":false,"boundary":"kb_scope"}`)); err != nil {
		t.Errorf("absent key (a worker before RC-21): %v", err)
	}
	for _, records := range []string{
		`[{"kind":"multimodal","error":"x","extra":1}]`,
		`[{"kind":"multimodal","error":1}]`,
		`["multimodal"]`,
		`{"kind":"multimodal","error":"x"}`,
	} {
		if _, err := decodeResult([]byte(strings.Replace(base, "%s", records, 1))); !errors.Is(err, ErrMalformedResult) {
			t.Errorf("%s: err %v, want ErrMalformedResult", records, err)
		}
	}
}

func wantFallbackWarning(t *testing.T, logs *observer.ObservedLogs) {
	t.Helper()
	entries := logs.FilterMessage("fork query rerank fell back to the fused order").All()
	if len(entries) != 1 {
		t.Fatalf("%d rerank fallback warnings, want 1", len(entries))
	}
	entry := entries[0]
	fields := entry.ContextMap()
	if entry.Level != zapcore.WarnLevel || fields["request_id"] == "" ||
		!reflect.DeepEqual(fields["kinds"], []any{"multimodal"}) ||
		!reflect.DeepEqual(fields["errors"], []any{"stub rerank failure"}) {
		t.Errorf("warning %s %v", entry.Level, fields)
	}
}

// An answer whose rerank fell back is the same answer plus a top-level marker,
// and the fallback is logged once.
func TestRerankFallbackMarksTheAnswer(t *testing.T) {
	plain := newT1(t, "T1 text, one dataset").serve(t)
	logs := observeLogs(t)
	v := newT1(t, "T1 text, one dataset")
	v.answerWith(func(_ *RetrieveFrame, golden *WorkerResult) (*WorkerResult, error) {
		golden.RerankFallback = stubFallback
		return golden, nil
	})
	marked := v.serve(t)
	wantFallbackWarning(t, logs)
	body := bodyOf(t, marked)
	want := bodyOf(t, plain)
	if _, ok := want["rerank_fallback"]; ok {
		t.Fatalf("an answer without fallback is marked: %s", plain.Body)
	}
	if body["rerank_fallback"] != true {
		t.Errorf("no marker: %s", marked.Body)
	}
	delete(body, "rerank_fallback")
	if marked.Status != plain.Status || !reflect.DeepEqual(body, want) {
		t.Errorf("marked answer differs beyond the marker:\n got %s\nwant %s", marked.Body, plain.Body)
	}
}

// Refusals and errors are not answers: no marker, the fallback still logged.
func TestRerankFallbackOnOtherOutcomes(t *testing.T) {
	for _, tc := range []struct {
		name   string
		answer func(frame *RetrieveFrame) *WorkerResult
		code   string
		msg    string
	}{
		{"error frame", func(frame *RetrieveFrame) *WorkerResult {
			return &WorkerResult{Type: "result", RequestID: frame.RequestID, RerankFallback: stubFallback,
				Error: &ErrorFrame{Type: "x.E", Repr: "TypeError('boom')", Str: "boom", Code: json.RawMessage("null")}}
		}, "100", "TypeError('boom')"},
		{"refused", func(frame *RetrieveFrame) *WorkerResult {
			return &WorkerResult{Type: "result", RequestID: frame.RequestID, Refused: true, RerankFallback: stubFallback}
		}, "100", labMessage(failed(FailGateway))},
		{"boundary", func(frame *RetrieveFrame) *WorkerResult {
			return &WorkerResult{Type: "result", RequestID: frame.RequestID, Boundary: "kb_scope", RerankFallback: stubFallback}
		}, "100", labMessage(failed(FailBoundary))},
	} {
		t.Run(tc.name, func(t *testing.T) {
			logs := observeLogs(t)
			v := newT1(t, "T1 text, one dataset")
			v.answerWith(func(frame *RetrieveFrame, _ *WorkerResult) (*WorkerResult, error) {
				return tc.answer(frame), nil
			})
			resp := v.serve(t)
			wantAnswer(t, resp, 200, tc.code, tc.msg)
			if _, ok := bodyOf(t, resp)["rerank_fallback"]; ok {
				t.Errorf("marked: %s", resp.Body)
			}
			wantFallbackWarning(t, logs)
		})
	}
}
