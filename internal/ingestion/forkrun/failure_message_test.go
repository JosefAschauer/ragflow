package forkrun

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"
	"unicode/utf8"

	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/visioncanonical"
)

// forkMessage is the A1 OCR refusal as the fork's chunk_builder reports it.
const forkMessage = "Internal server error while chunking: OCR_REVIEW_REQUIRED: automatic language confidence 0.314 is below 0.700"

func failedRange() *visioncanonical.PlanResult {
	return &visioncanonical.PlanResult{QueueSuffix: "common", Refused: []string{}, Ranges: []visioncanonical.PlanRange{
		{FromPage: 12, ToPage: 24, Digest: "0123456789abcdef"}}}
}

func runFailedRange(t *testing.T, sidecar *fakeSidecar) error {
	t.Helper()
	store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1}}
	_, err := testRunner(sidecar, store, &fakePurger{}).Run(context.Background(), testInput(), nil)
	if err == nil {
		t.Fatal("the failed range did not fail the run")
	}
	return err
}

func checkRangeFailure(t *testing.T, err error, want, code, message string) {
	t.Helper()
	if err.Error() != want {
		t.Fatalf("err = %q\nwant  %q", err.Error(), want)
	}
	if !errors.Is(err, visioncanonical.ErrProcess) || visioncanonical.FailureCode(err) != code || visioncanonical.FailureMessage(err) != message {
		t.Fatalf("err %v: code %q, message %q; want %q, %q", err, visioncanonical.FailureCode(err), visioncanonical.FailureMessage(err), code, message)
	}
}

// TestRangeFailureCarriesTheForksMessage pins G6a and G6b: both range
// branches put the fork's message after the pages and before the chain that
// ends in the code.
func TestRangeFailureCarriesTheForksMessage(t *testing.T) {
	failure := &visioncanonical.ProcessError{Code: "parser_failure", Message: forkMessage}
	t.Run("canonical", func(t *testing.T) {
		err := runFailedRange(t, &fakeSidecar{plan: failedRange(), canonicalErr: failure})
		checkRangeFailure(t, err, "fork profile: range 12-24: "+forkMessage+": canonical: canonical transport: processor failed: parser_failure",
			"parser_failure", forkMessage)
	})
	t.Run("index", func(t *testing.T) {
		err := runFailedRange(t, &fakeSidecar{plan: failedRange(), canonical: recordedDocling(t), indexErr: failure})
		checkRangeFailure(t, err, "fork profile: range 12-24: "+forkMessage+": index: canonical transport: processor failed: parser_failure",
			"parser_failure", forkMessage)
	})
}

// TestRangeFailureWithoutAMessageKeepsTodaysText pins G7.
func TestRangeFailureWithoutAMessageKeepsTodaysText(t *testing.T) {
	failure := &visioncanonical.ProcessError{Code: "parser_failure"}
	err := runFailedRange(t, &fakeSidecar{plan: failedRange(), canonicalErr: failure})
	checkRangeFailure(t, err, "fork profile: range 12-24: canonical: canonical transport: processor failed: parser_failure", "parser_failure", "")
	err = runFailedRange(t, &fakeSidecar{plan: failedRange(), canonical: recordedDocling(t), indexErr: failure})
	checkRangeFailure(t, err, "fork profile: range 12-24: index: canonical transport: processor failed: parser_failure", "parser_failure", "")
	err = runFailedRange(t, &fakeSidecar{plan: failedRange(), canonicalErr: visioncanonical.ErrProcess})
	checkRangeFailure(t, err, "fork profile: range 12-24: canonical: canonical transport: processor failed", "", "")
}

// TestRangeFailureMessageSurvivesCompensationErrors pins G12: failed
// compensation deletes joined after the sidecar's failure stay after it; the
// terminal event's kept start (4000 runes, 16384 bytes) holds the range, the
// message at its 2000-rune bound and the code.
func TestRangeFailureMessageSurvivesCompensationErrors(t *testing.T) {
	message := strings.Repeat("é", 1999) + "…"
	var deletes []error
	for i := 0; i < 200; i++ {
		deletes = append(deletes, fmt.Errorf("remove object kb1/obj-%03d: storage unavailable", i))
	}
	failure := errors.Join(&visioncanonical.ProcessError{Code: "parser_failure", Message: message},
		fmt.Errorf("compensate: %w", errors.Join(deletes...)))
	err := runFailedRange(t, &fakeSidecar{plan: failedRange(), canonical: recordedDocling(t), indexErr: failure})
	head := "fork profile: range 12-24: " + message + ": index: canonical transport: processor failed: parser_failure\n"
	text := "Task failed: " + err.Error()
	if !strings.HasPrefix(err.Error(), head) || utf8.RuneCountInString(text) <= 4000 {
		t.Fatalf("err = %.200q...; want the range, message and code first and a text past the event bound", err.Error())
	}
	if kept := "Task failed: " + head; utf8.RuneCountInString(kept) > 4000 || len(kept) > 16384 {
		t.Fatalf("the range, message and code (%d runes, %d bytes) exceed the event's kept start", utf8.RuneCountInString(kept), len(kept))
	}
	if visioncanonical.FailureMessage(err) != message || visioncanonical.FailureCode(err) != "parser_failure" {
		t.Fatalf("message/code lost behind the joined compensation errors: %v", err)
	}
}

// TestClassifyEnrichmentIgnoresTheMessage pins G4's enrichment half: a
// message that holds a code line never changes the classification.
func TestClassifyEnrichmentIgnoresTheMessage(t *testing.T) {
	bare := ClassifyEnrichment(ClassifyInput{Call: &EnrichCall{Err: &visioncanonical.ProcessError{Code: "gateway_refused"}}})
	got := ClassifyEnrichment(ClassifyInput{Call: &EnrichCall{Err: &visioncanonical.ProcessError{Code: "gateway_refused",
		Message: "the fork said\ncanonical: resource_unavailable_embedding"}}})
	if fmt.Sprint(*got) != fmt.Sprint(*bare) || got.Cause != EnrichmentFailed || got.Code != "gateway_refused" {
		t.Fatalf("classification = %+v; want %+v", got, bare)
	}
}

// TestForkIndexMessageHelperProcess is a fake index-mode sidecar that fails as
// the real one does after a reported negative progress: the failure document
// on stdout and the code on stderr, after an admitted upsert (mode message)
// or a refused one (mode refuse-message).
func TestForkIndexMessageHelperProcess(t *testing.T) {
	mode := os.Getenv("FORKRUN_INDEX_HELPER")
	if mode != "message" && mode != "refuse-message" {
		return
	}
	var request visioncanonical.IndexRequest
	if err := json.NewDecoder(os.Stdin).Decode(&request); err != nil {
		os.Exit(3)
	}
	var row struct {
		ID string `json:"id"`
	}
	_ = json.Unmarshal(request.Chunks[0], &row)
	storage, _ := qdrant.StorageID(row.ID)
	body, want := fmt.Sprintf(`{"points":[{"id":%q,"vector":{"dense":[0.1],"sparse":{"indices":[],"values":[]},"text_lexical":{"indices":[],"values":[]}},"payload":{"id":%q,"kb_id":%q,"doc_id":%q,"available_int":1}}]}`,
		fmt.Sprint(storage), row.ID, request.Scope.KBID, request.Scope.DocID), http.StatusOK
	if mode == "refuse-message" {
		body, want = fmt.Sprintf(`{"points":[{"id":"ffffffff-ffff-ffff-ffff-ffffffffffff","vector":{"dense":[0.1]},"payload":{"id":"foreign","kb_id":%q,"doc_id":%q,"available_int":1}}]}`,
			request.Scope.KBID, request.Scope.DocID), http.StatusForbidden
	}
	req, _ := http.NewRequest(http.MethodPut, request.GatewayURL+"/qdrant/collections/"+request.Collection+"/points?wait=true",
		strings.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	resp, err := http.DefaultClient.Do(req)
	if err != nil || resp.StatusCode != want {
		os.Exit(4)
	}
	document, _ := json.Marshal(map[string]string{"schema": "fork-failure.v1", "progress_msg": "Insert chunk error: " + forkMessage})
	_, _ = os.Stdout.Write(append(document, '\n'))
	_, _ = os.Stderr.WriteString("canonical: parser_failure\n")
	os.Exit(1)
}

// TestIndexCompensatesAMessageBearingFailure pins G8: a failure that carries
// the fork's message is compensated, and annotated after a refusal, as one
// without it; the message stays reachable through both.
func TestIndexCompensatesAMessageBearingFailure(t *testing.T) {
	const message = "Insert chunk error: " + forkMessage
	for _, mode := range []string{"message", "refuse-message"} {
		t.Run(mode, func(t *testing.T) {
			executable, err := os.Executable()
			if err != nil {
				t.Fatal(err)
			}
			q := &recordingQdrant{upserted: make(chan struct{})}
			upstream := httptest.NewServer(q)
			t.Cleanup(upstream.Close)
			lock := &flakyLock{}
			lock.renew.Store(true)
			sidecar := &ProcessSidecar{
				Admission: permissiveAdmission(),
				Command: visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkIndexMessageHelperProcess$"},
					Env: []string{"FORKRUN_INDEX_HELPER=" + mode}},
				Limits: Limits{Index: testIndexLimits()}, QdrantURL: upstream.URL, HTTPClient: upstream.Client(),
				State: noState{}, Tasks: noTasks{}, RemoveObj: func(context.Context, string, string) error { return nil },
				CollectionLock: func(string, time.Duration) Lock { return lock },
				LockTTL:        time.Minute, LockRenewEvery: 20 * time.Second, StopTimeout: 5 * time.Second,
			}
			row, _ := json.Marshal(map[string]any{"id": "89ec5e71634ee480"})
			scope := visioncanonical.Scope{TenantID: "t1", KBID: "kb1", DocID: "doc1", Generation: "g1"}
			_, err = sidecar.Index(context.Background(), visioncanonical.IndexRequest{Schema: visioncanonical.IndexSchema, RequestID: "r1",
				Scope: scope, Profile: "p", Task: json.RawMessage(`{}`), Chunks: []json.RawMessage{row}, Collection: "ragflow_t1"},
				IndexAttempt{CurrentGeneration: noSettingsChange, TenantID: "t1", Collection: "ragflow_t1", KBID: "kb1", DocID: "doc1", TaskID: "task1", DocEnabled: true,
					Chunks: []json.RawMessage{bytes.Clone(row)}})
			if visioncanonical.FailureCode(err) != "parser_failure" || visioncanonical.FailureMessage(err) != message {
				t.Fatalf("Index error = %v; want the code and the fork's message", err)
			}
			if strings.Contains(err.Error(), forkMessage) {
				t.Fatalf("Index error text %q carries the message; only the range wrap adds it", err.Error())
			}
			switch mode {
			case "message":
				if deletes := q.deletes(); len(deletes) != 1 {
					t.Fatalf("compensating deletes = %v; want one", deletes)
				}
			case "refuse-message":
				if !strings.HasPrefix(err.Error(), "canonical transport: processor failed: parser_failure (after gateway refusal: ") {
					t.Fatalf("Index error = %q; want the sidecar's failure first and the refusal as context", err.Error())
				}
			}
		})
	}
}

// TestIndexBackendFailureKeepsTheForksMessage pins G8's backend cell: a
// message-bearing failure after a gateway backend failure (the vision settings
// gate's exists check fails) keeps the code and the message, carries the
// backend text as context, and wrote nothing to Qdrant.
func TestIndexBackendFailureKeepsTheForksMessage(t *testing.T) {
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	quantNone := visionSettings().Map()
	quantNone["vision_quantization"] = "none"
	q := &recordingQdrant{upserted: make(chan struct{})}
	existsFront := existsServer(t, func() (int, bool) { return http.StatusInternalServerError, false })
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasSuffix(r.URL.Path, "/exists") {
			existsFront.Config.Handler.ServeHTTP(w, r)
			return
		}
		q.ServeHTTP(w, r)
	}))
	t.Cleanup(upstream.Close)
	request, attempt := visionIndexInputs("t1")
	attempt.Vision.Settings = quantNone
	attempt.Vision.Recorded = func(context.Context) (map[string]string, error) { return nil, nil }
	attempt.Vision.Record = func(context.Context, map[string]string) error { return nil }
	sidecar := leaseSidecar(t, newMemLocks(), upstream.URL, executable, time.Second)
	sidecar.Command = visioncanonical.Command{Executable: executable, Args: []string{"-test.run=^TestForkIndexSettingsHelperProcess$"},
		Env: []string{"FORKRUN_INDEX_HELPER=settings-message"}}
	sidecar.LockTTL, sidecar.LockRenewEvery = time.Minute, 20*time.Second
	_, err = sidecar.Index(context.Background(), request, attempt)
	if visioncanonical.FailureCode(err) != "parser_failure" || visioncanonical.FailureMessage(err) != "Insert chunk error: "+forkMessage {
		t.Fatalf("Index error = %v; want the code and the fork's message", err)
	}
	if !strings.HasPrefix(err.Error(), "canonical transport: processor failed: parser_failure (after gateway backend failure: ") {
		t.Fatalf("Index error = %q; want the sidecar's failure first and the backend text as context", err.Error())
	}
	for _, path := range q.snapshot() {
		if strings.HasPrefix(path, "PUT ") {
			t.Fatalf("a failed settings check reached Qdrant: %v", q.snapshot())
		}
	}
}
