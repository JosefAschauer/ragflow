package visioncanonical

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"sync/atomic"
	"time"
	"unicode/utf8"
)

// Command is trusted coordinator configuration, never decoded from a request.
// Env is the entire child environment; nil means empty, not parent inheritance.
// The coordinator must provide an executable it trusts and isolate side effects.
// This caller is a process boundary, not a sandbox or a durable mutation applier.
type Command struct {
	Executable string
	Args       []string
	Env        []string
	Dir        string
	// Supervise observes the child from its start to its reap (nil observes
	// nothing): the ingestor's child admission samples the child's process
	// group through it. It is per call: a caller that runs calls at once
	// sets it on a per-call copy of the command.
	Supervise Supervisor
}

// Supervisor is told the child's pid right after it started and its state
// right after it was reaped, before its process group is killed off. A
// child that failed to start reaches neither.
type Supervisor interface {
	Started(pid int)
	Reaped(state *os.ProcessState)
}

// Call sends exactly one validated JSON request to one processor, then returns
// only a fully validated result. No output or partial result escapes on failure.
func Call(ctx context.Context, command Command, request []byte, expected Expected, limits Limits) (*Result, error) {
	if ctx == nil || !filepath.IsAbs(command.Executable) || (command.Dir != "" && !filepath.IsAbs(command.Dir)) {
		return nil, ErrConfig
	}
	if !validExpected(expected, limits) {
		return nil, ErrConfig
	}
	if len(request) > limits.MaxRequestBytes {
		return nil, ErrLimit
	}
	// Freeze input before validation and execution; never remarshal fork task data.
	request = bytes.Clone(request)
	if _, err := ValidateRequest(request, expected, limits); err != nil {
		return nil, err
	}
	output, err := runProcess(ctx, command, request, limits.MaxResultBytes, limits.MaxStderrBytes, limits.Timeout)
	if err != nil {
		return nil, err
	}
	result, err := ValidateResult(output, expected, limits)
	if err != nil {
		return nil, err
	}
	// Cancellation during validation fails closed too.
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	return result, nil
}

// runProcess runs one processor with the frozen request on stdin and returns
// its complete stdout. Output beyond the bounds, a nonzero exit, cancellation
// and the timeout all fail without returning partial output. A failure with a
// reported code may carry the fork's message from a strict fork-failure.v1
// stdout document (failureMessage); no other stdout of a failure is read.
func runProcess(ctx context.Context, command Command, request []byte, maxResult, maxStderr int, timeout time.Duration) ([]byte, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	processCtx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()
	cmd := exec.CommandContext(processCtx, command.Executable, command.Args...)
	cmd.Env = append([]string{}, command.Env...)
	cmd.Dir = command.Dir
	cmd.Stdin = bytes.NewReader(request)
	cmd.WaitDelay = 200 * time.Millisecond
	if err := configureProcess(cmd); err != nil {
		return nil, err
	}
	var exceeded atomic.Bool
	stdout := &boundedOutput{max: maxResult, capture: true, cancel: cancel, exceeded: &exceeded}
	stderr := &boundedOutput{max: maxStderr, capture: true, cancel: cancel, exceeded: &exceeded}
	cmd.Stdout, cmd.Stderr = stdout, stderr
	err := cmd.Start()
	if err == nil {
		// Wait always reaps after a successful Start.
		if command.Supervise != nil {
			command.Supervise.Started(cmd.Process.Pid)
		}
		err = cmd.Wait()
		if command.Supervise != nil {
			command.Supervise.Reaped(cmd.ProcessState)
		}
	}
	cleanupProcess(cmd)
	if exceeded.Load() {
		return nil, ErrLimit
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	if err := processCtx.Err(); err != nil {
		return nil, err
	}
	if err != nil {
		if reason := lastLine(stderr.buf.Bytes()); reason != "" {
			return nil, &ProcessError{Code: reason, Message: failureMessage(stdout.buf.Bytes())}
		}
		return nil, ErrProcess
	}
	return stdout.buf.Bytes(), nil
}

// ProcessError is a processor failure that reported its code (boundaryCode).
// It is ErrProcess for errors.Is. Message is the fork's last negative-progress
// text from the failure document ("" when there is none or it is invalid); it
// is diagnostic text, never read for a code, and Error() leaves it out.
type ProcessError struct {
	Code    string
	Message string
}

func (e *ProcessError) Error() string { return fmt.Sprintf("%v: %s", ErrProcess, e.Code) }

func (e *ProcessError) Unwrap() error { return ErrProcess }

// FailureCode is the code a failed processor reported ("" when err carries
// none).
func FailureCode(err error) string {
	var failure *ProcessError
	if errors.As(err, &failure) {
		return failure.Code
	}
	return ""
}

// FailureMessage is the fork's message a failed processor reported in its
// failure document ("" when err carries none).
func FailureMessage(err error) string {
	var failure *ProcessError
	if errors.As(err, &failure) {
		return failure.Message
	}
	return ""
}

// The failure document's bounds (canonical.py failure_document): the sidecar
// cuts the message to 2000 code points at the source, ASCII-escaped well under
// 32 KiB; Go refuses anything larger rather than cutting it again.
const (
	failureSchema          = "fork-failure.v1"
	maxFailureDocument     = 32 << 10
	maxFailureMessageRunes = 2000
	maxFailureMessageBytes = 8000
)

// failureDocumentLimits bound the document's JSON: one flat object.
var failureDocumentLimits = Limits{MaxJSONDepth: 1, MaxNumberBytes: 64}

// failureMessage is progress_msg of a strict fork-failure.v1 document, or "":
// valid UTF-8 and JSON with valid escapes, no duplicate or trailing value,
// exactly the two keys in exact case, the schema, and a string of 1 to 2000
// runes and at most 8000 bytes. A bad document drops the message, never the
// code.
func failureMessage(data []byte) string {
	if len(data) > maxFailureDocument || inspectJSON(data, failureDocumentLimits) != nil ||
		!exactKeys(data, "schema", "progress_msg") {
		return ""
	}
	var fields map[string]json.RawMessage
	var schema, message string
	if json.Unmarshal(data, &fields) != nil || json.Unmarshal(fields["schema"], &schema) != nil ||
		json.Unmarshal(fields["progress_msg"], &message) != nil || schema != failureSchema {
		return ""
	}
	if n := utf8.RuneCountInString(message); n == 0 || n > maxFailureMessageRunes || len(message) > maxFailureMessageBytes {
		return ""
	}
	return message
}

// boundaryCode is the processor's failure code when its last stderr line is
// exactly "canonical: <code>" in the sidecar's own grammar (canonical.py
// failure_code: a boundary code, missing_dependency:<module> or
// runtime_failure:<Class>:<module>, never an exception message). Any other
// output is never reported, so a failure cannot reflect input, credentials or
// arbitrary processor output. The fork's message comes only from the stdout
// failure document (failureMessage) and is never matched for a code.
var boundaryCode = regexp.MustCompile(`^canonical: ([a-z_]{1,64}|missing_dependency:[A-Za-z0-9_.]{1,128}|runtime_failure:[A-Za-z_][A-Za-z0-9_]{0,63}:[A-Za-z0-9_.]{1,128})$`)

func lastLine(data []byte) string {
	lines := strings.Split(strings.TrimSpace(string(data)), "\n")
	if match := boundaryCode.FindStringSubmatch(strings.TrimSpace(lines[len(lines)-1])); match != nil {
		return match[1]
	}
	return ""
}

// Each writer is called by one exec copy goroutine. Only exceeded is shared.
type boundedOutput struct {
	buf      bytes.Buffer
	n        int
	max      int
	capture  bool
	cancel   context.CancelFunc
	exceeded *atomic.Bool
}

func (w *boundedOutput) Write(p []byte) (int, error) {
	if len(p) > w.max-w.n {
		w.exceeded.Store(true)
		w.cancel()
		return 0, ErrLimit
	}
	w.n += len(p)
	if w.capture {
		return w.buf.Write(p)
	}
	return len(p), nil
}
