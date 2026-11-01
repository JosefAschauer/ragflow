package visioncanonical

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"sync/atomic"
	"time"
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
// and the timeout all fail without returning partial output.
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
	err := cmd.Run() // Run always waits/reaps after a successful Start.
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
			return nil, &ProcessError{Code: reason}
		}
		return nil, ErrProcess
	}
	return stdout.buf.Bytes(), nil
}

// ProcessError is a processor failure that reported its code (boundaryCode).
// It is ErrProcess for errors.Is.
type ProcessError struct {
	Code string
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

// boundaryCode is the processor's failure code when its last stderr line is
// exactly "canonical: <code>" in the sidecar's own grammar (canonical.py
// failure_code: a boundary code, missing_dependency:<module> or
// runtime_failure:<Class>:<module>, never an exception message). Any other
// output is never reported, so a failure cannot reflect input, credentials or
// arbitrary processor output.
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
