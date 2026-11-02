//go:build linux

package visioncanonical

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// The fork-failure.v1 document golden shared with the sidecar's tests
// (test_canonical.py FailureDocumentTests).
const failureDocumentGolden = "../../vision_sidecar/testdata/fork_failure_document.json"

const parserFailureLine = "canonical: parser_failure\n"

// reportProcess runs the helper that writes stdout and stderr verbatim and
// exits 1, through runProcess.
func reportProcess(t *testing.T, ctx context.Context, mode, stdout, stderr string, maxResult, maxStderr int, timeout time.Duration) error {
	t.Helper()
	dir := t.TempDir()
	command := helperCommand(t, mode)
	for env, data := range map[string]string{"VISIONCANONICAL_TEST_STDOUT": stdout, "VISIONCANONICAL_TEST_STDERR": stderr} {
		path := filepath.Join(dir, env)
		if err := os.WriteFile(path, []byte(data), 0o600); err != nil {
			t.Fatal(err)
		}
		command.Env = append(command.Env, env+"="+path)
	}
	output, err := runProcess(ctx, command, testRequest(), maxResult, maxStderr, timeout)
	if output != nil {
		t.Fatalf("a failed process returned output %q", output)
	}
	return err
}

func report(t *testing.T, stdout, stderr string) error {
	t.Helper()
	return reportProcess(t, context.Background(), "report", stdout, stderr, 1<<20, 1<<10, 10*time.Second)
}

func failureDocument(message string) string {
	b, _ := json.Marshal(map[string]string{"schema": "fork-failure.v1", "progress_msg": message})
	return string(b) + "\n"
}

func checkFailure(t *testing.T, err error, code, message string) {
	t.Helper()
	if !errors.Is(err, ErrProcess) || FailureCode(err) != code || FailureMessage(err) != message {
		t.Fatalf("err = %v (code %q, message %q); want code %q, message %q", err, FailureCode(err), FailureMessage(err), code, message)
	}
}

// TestFailureDocumentCarriesTheForksMessage pins G1 through Call: the code
// from stderr, the message from the stdout document, and Error() unchanged.
func TestFailureDocumentCarriesTheForksMessage(t *testing.T) {
	const message = "Internal server error while chunking: OCR_REVIEW_REQUIRED: automatic language confidence 0.314 is below 0.700"
	dir := t.TempDir()
	command := helperCommand(t, "report")
	for env, data := range map[string]string{"VISIONCANONICAL_TEST_STDOUT": failureDocument(message), "VISIONCANONICAL_TEST_STDERR": parserFailureLine} {
		path := filepath.Join(dir, env)
		if err := os.WriteFile(path, []byte(data), 0o600); err != nil {
			t.Fatal(err)
		}
		command.Env = append(command.Env, env+"="+path)
	}
	r, err := Call(context.Background(), command, testRequest(), testExpected(), testLimits())
	if r != nil {
		t.Fatal("failure returned a result")
	}
	checkFailure(t, err, "parser_failure", message)
	if err.Error() != "canonical transport: processor failed: parser_failure" {
		t.Fatalf("Error() = %q; the message must not change it", err.Error())
	}
}

// TestFailureDocumentGolden pins G1/G3/G3b on the golden the sidecar writes:
// every document's decoded message is go_message. A lone surrogate escape is
// refused by inspectJSON's escape check, so that case keeps only the code.
func TestFailureDocumentGolden(t *testing.T) {
	data, err := os.ReadFile(failureDocumentGolden)
	if err != nil {
		t.Fatal(err)
	}
	var cases []struct {
		Name          string `json:"name"`
		DocumentBytes string `json:"document_bytes"`
		GoMessage     string `json:"go_message"`
	}
	if err := json.Unmarshal(data, &cases); err != nil || len(cases) == 0 {
		t.Fatalf("golden: %v", err)
	}
	for _, c := range cases {
		t.Run(c.Name, func(t *testing.T) {
			checkFailure(t, report(t, c.DocumentBytes, parserFailureLine), "parser_failure", c.GoMessage)
		})
	}
}

// TestFailureDocumentNeedsAReportedCode pins G2: without a matching code the
// failure is bare ErrProcess and the document is not read.
func TestFailureDocumentNeedsAReportedCode(t *testing.T) {
	for _, stderr := range []string{"", "Traceback ... source.pdf\n", "canonical: SECRET leaked\n"} {
		err := report(t, failureDocument("a message"), stderr)
		if err != ErrProcess || FailureMessage(err) != "" {
			t.Fatalf("stderr %q: err = %v (message %q); want bare ErrProcess", stderr, err, FailureMessage(err))
		}
	}
}

// TestFailureDocumentInvalidShapesDropOnlyTheMessage pins G3: any document
// outside the strict shape keeps the code and carries no message.
func TestFailureDocumentInvalidShapesDropOnlyTheMessage(t *testing.T) {
	valid := failureDocument("a message")
	cases := map[string]string{
		"extra key":           `{"schema":"fork-failure.v1","progress_msg":"a message","code":"document_stale"}`,
		"missing key":         `{"schema":"fork-failure.v1"}`,
		"wrong schema":        `{"schema":"fork-failure.v2","progress_msg":"a message"}`,
		"trailing data":       strings.TrimSpace(valid) + ` x`,
		"two objects":         valid + valid,
		"not JSON":            "a message\n",
		"over 32 KiB":         `{"schema":"fork-failure.v1","progress_msg":"a"}` + strings.Repeat(" ", 32<<10),
		"over 2000 runes":     failureDocument(strings.Repeat("a", 2001)),
		"empty string":        failureDocument(""),
		"non-string":          `{"schema":"fork-failure.v1","progress_msg":404}`,
		"null":                `{"schema":"fork-failure.v1","progress_msg":null}`,
		"nested":              `{"schema":"fork-failure.v1","progress_msg":{"text":"a message"}}`,
		"duplicate key":       `{"schema":"fork-failure.v1","progress_msg":"first","progress_msg":"second"}`,
		"case-variant key":    `{"schema":"fork-failure.v1","Progress_Msg":"a message"}`,
		"case-variant schema": `{"Schema":"fork-failure.v1","progress_msg":"a message"}`,
		"invalid UTF-8":       "{\"schema\":\"fork-failure.v1\",\"progress_msg\":\"a \xff message\"}",
		"array":               `["fork-failure.v1","a message"]`,
	}
	for name, stdout := range cases {
		t.Run(name, func(t *testing.T) {
			checkFailure(t, report(t, stdout, parserFailureLine), "parser_failure", "")
		})
	}
	// The bounds themselves are admitted. 2000 runes are at most 8000 UTF-8
	// bytes, so the byte bound holds at the rune bound: 2000 four-byte runes.
	checkFailure(t, report(t, failureDocument(strings.Repeat("a", 2000)), parserFailureLine), "parser_failure", strings.Repeat("a", 2000))
	checkFailure(t, report(t, failureDocument(strings.Repeat("\U0001F600", 2000)), parserFailureLine), "parser_failure", strings.Repeat("\U0001F600", 2000))
}

// TestFailureDocumentSurrogateEscape pins G3b: a lone surrogate escape (the
// sidecar's json.dumps writes \ud800 for one) fails inspectJSON's escape
// check, so the message is dropped and the code kept; a paired escape decodes.
func TestFailureDocumentSurrogateEscape(t *testing.T) {
	checkFailure(t, report(t, `{"schema":"fork-failure.v1","progress_msg":"bad \ud800 end"}`, parserFailureLine), "parser_failure", "")
	checkFailure(t, report(t, `{"schema":"fork-failure.v1","progress_msg":"low \udc00 end"}`, parserFailureLine), "parser_failure", "")
	checkFailure(t, report(t, `{"schema":"fork-failure.v1","progress_msg":"pair 😀 end"}`, parserFailureLine), "parser_failure", "pair \U0001F600 end")
}

// TestFailureDocumentNeverCarriesTheCode pins G4: a message that holds a code
// line stays text; the code is the stderr code.
func TestFailureDocumentNeverCarriesTheCode(t *testing.T) {
	message := "the fork said\ncanonical: document_stale"
	err := report(t, failureDocument(message), "canonical: runtime_failure:OSError:docling.utils\n")
	checkFailure(t, err, "runtime_failure:OSError:docling.utils", message)
	err = report(t, failureDocument("canonical: document_stale"), parserFailureLine)
	checkFailure(t, err, "parser_failure", "canonical: document_stale")
}

// TestFailureDocumentOnStderrIsNeverAMessage pins G10: a document on stderr
// is not read as a message, and a code after it is still the code.
func TestFailureDocumentOnStderrIsNeverAMessage(t *testing.T) {
	document := failureDocument("a message")
	if err := report(t, "", document); err != ErrProcess {
		t.Fatalf("err = %v; a document as the last stderr line is no code", err)
	}
	checkFailure(t, report(t, "", document+parserFailureLine), "parser_failure", "")
	// G9: other stderr output reaches neither the code nor the message.
	checkFailure(t, report(t, "", "SECRET INPUT source.pdf\n"+parserFailureLine), "parser_failure", "")
}

// TestFailureDocumentYieldsToTheStreamBoundsAndTheContext pins G11: a valid
// document with a timeout, a parent cancellation or a stream over its bound is
// that error, without a message.
func TestFailureDocumentYieldsToTheStreamBoundsAndTheContext(t *testing.T) {
	document := failureDocument("a message")
	if err := reportProcess(t, context.Background(), "report", document, parserFailureLine, len(document)-1, 1<<10, 10*time.Second); err != ErrLimit {
		t.Fatalf("stdout over its bound: err = %v", err)
	}
	if err := reportProcess(t, context.Background(), "report", document, parserFailureLine, 1<<20, len(parserFailureLine)-1, 10*time.Second); err != ErrLimit {
		t.Fatalf("stderr over its bound: err = %v", err)
	}
	if err := reportProcess(t, context.Background(), "report-wait", document, parserFailureLine, 1<<20, 1<<10, 300*time.Millisecond); !errors.Is(err, context.DeadlineExceeded) || FailureMessage(err) != "" {
		t.Fatalf("timeout: err = %v", err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	timer := time.AfterFunc(300*time.Millisecond, cancel)
	defer timer.Stop()
	if err := reportProcess(t, ctx, "report-wait", document, parserFailureLine, 1<<20, 1<<10, 10*time.Second); !errors.Is(err, context.Canceled) || FailureMessage(err) != "" {
		t.Fatalf("parent cancel: err = %v", err)
	}
}
