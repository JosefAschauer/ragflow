package visioncanonical

import (
	"bytes"
	"context"
	"os/exec"
	"path/filepath"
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
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	processCtx, cancel := context.WithTimeout(ctx, limits.Timeout)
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
	stdout := &boundedOutput{max: limits.MaxResultBytes, capture: true, cancel: cancel, exceeded: &exceeded}
	stderr := &boundedOutput{max: limits.MaxStderrBytes, cancel: cancel, exceeded: &exceeded}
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
		return nil, ErrProcess
	}
	result, err := ValidateResult(stdout.buf.Bytes(), expected, limits)
	if err != nil {
		return nil, err
	}
	if err := processCtx.Err(); err != nil {
		return nil, err
	}
	return result, nil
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
