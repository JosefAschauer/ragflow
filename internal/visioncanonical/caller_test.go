//go:build linux

package visioncanonical

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"os"
	"os/exec"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"
)

// TestProcessorHelper is a real subprocess fixture, never a Python parser.
func TestProcessorHelper(t *testing.T) {
	mode := os.Getenv("VISIONCANONICAL_TEST_HELPER")
	if mode == "" {
		return
	}
	data, err := io.ReadAll(os.Stdin)
	if err != nil {
		os.Exit(2)
	}
	if !bytes.Equal(data, testRequest()) {
		os.Exit(3)
	}
	if marker := os.Getenv("VISIONCANONICAL_TEST_PID"); marker != "" {
		if os.WriteFile(marker, []byte(strconv.Itoa(os.Getpid())), 0600) != nil {
			os.Exit(4)
		}
	}
	switch mode {
	case "success":
		_, _ = os.Stdout.Write(testResult())
	case "failure":
		_, _ = os.Stdout.Write(testResult())
		_, _ = os.Stderr.WriteString("SECRET INPUT " + string(data))
		os.Exit(5)
	case "malformed":
		_, _ = os.Stdout.WriteString(`{"secret":"PRIVATE","schema":`)
	case "scope":
		_, _ = os.Stdout.Write(bytes.Replace(testResult(), []byte(`"tenant_id":"tenant"`), []byte(`"tenant_id":"foreign"`), 1))
	case "stdout":
		_, _ = os.Stdout.WriteString(strings.Repeat("x", 2<<20))
		time.Sleep(time.Minute)
	case "stderr":
		_, _ = os.Stderr.WriteString(strings.Repeat("SECRET", 10000))
		time.Sleep(time.Minute)
	case "wait":
		time.Sleep(time.Minute)
	case "report", "report-wait":
		// A failed run's two streams, as files: the failure document cases
		// carry bytes an environment variable cannot.
		for _, stream := range []struct {
			env string
			out *os.File
		}{{"VISIONCANONICAL_TEST_STDOUT", os.Stdout}, {"VISIONCANONICAL_TEST_STDERR", os.Stderr}} {
			if path := os.Getenv(stream.env); path != "" {
				b, err := os.ReadFile(path)
				if err != nil {
					os.Exit(9)
				}
				_, _ = stream.out.Write(b)
			}
		}
		if mode == "report-wait" {
			time.Sleep(time.Minute)
		}
		os.Exit(1)
	case "environment":
		if os.Getenv("VISIONCANONICAL_PARENT_SECRET") != "" {
			os.Exit(6)
		}
		_, _ = os.Stdout.Write(testResult())
	case "descendant":
		child := exec.Command(os.Args[0], "-test.run=^TestProcessorHelper$")
		child.Env = []string{"VISIONCANONICAL_TEST_HELPER=wait", "VISIONCANONICAL_TEST_PID=" + os.Getenv("VISIONCANONICAL_TEST_CHILD_PID")}
		child.Stdin = bytes.NewReader(testRequest())
		child.Stdout, child.Stderr = os.Stdout, os.Stderr
		if child.Start() != nil {
			os.Exit(7)
		}
		_ = child.Wait() // Parent and child are killed together on cancellation.
	default:
		os.Exit(8)
	}
	os.Exit(0)
}

func helperCommand(t *testing.T, mode string) Command {
	t.Helper()
	exe, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	return Command{Executable: exe, Args: []string{"-test.run=^TestProcessorHelper$"}, Env: []string{"VISIONCANONICAL_TEST_HELPER=" + mode}}
}

func TestCallSuccess(t *testing.T) {
	r, err := Call(context.Background(), helperCommand(t, "success"), testRequest(), testExpected(), testLimits())
	if err != nil || r == nil || !bytes.Contains(r.Chunks[0], []byte("900719925474099312345")) {
		t.Fatalf("round trip: %v", err)
	}
	var fixture Result
	_ = json.Unmarshal(testResult(), &fixture)
	if !bytes.Equal(r.Chunks[0], fixture.Chunks[0]) || r.Objects[0] != fixture.Objects[0] {
		t.Fatal("round trip rewrote canonical data")
	}
	t.Setenv("VISIONCANONICAL_PARENT_SECRET", "should not reach processor")
	if _, err := Call(context.Background(), helperCommand(t, "environment"), testRequest(), testExpected(), testLimits()); err != nil {
		t.Fatal(err)
	}
}

func TestCallFailuresReturnNothing(t *testing.T) {
	for _, mode := range []string{"failure", "malformed", "scope", "stdout", "stderr"} {
		t.Run(mode, func(t *testing.T) {
			start := time.Now()
			r, err := Call(context.Background(), helperCommand(t, mode), testRequest(), testExpected(), testLimits())
			if r != nil || err == nil {
				t.Fatal("failure returned output")
			}
			if strings.Contains(err.Error(), "SECRET") || strings.Contains(err.Error(), "PRIVATE") || strings.Contains(err.Error(), "source.pdf") {
				t.Fatal("error reflected process output or input")
			}
			if (mode == "stdout" || mode == "stderr") && err != ErrLimit {
				t.Fatalf("overflow: %v", err)
			}
			if time.Since(start) > 2*time.Second {
				t.Fatal("overflow failed to stop process promptly")
			}
		})
	}
}

func waitPID(t *testing.T, path string) int {
	t.Helper()
	deadline := time.Now().Add(2 * time.Second)
	for time.Now().Before(deadline) {
		b, err := os.ReadFile(path)
		if err == nil {
			pid, err := strconv.Atoi(string(b))
			if err == nil {
				return pid
			}
		}
		time.Sleep(5 * time.Millisecond)
	}
	t.Fatal("processor did not start")
	return 0
}

func TestCallCancellationReapsProcess(t *testing.T) {
	command := helperCommand(t, "wait")
	marker := t.TempDir() + "/pid"
	command.Env = append(command.Env, "VISIONCANONICAL_TEST_PID="+marker)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := make(chan error, 1)
	go func() {
		r, err := Call(ctx, command, testRequest(), testExpected(), testLimits())
		if r != nil {
			done <- errors.New("partial result")
		} else {
			done <- err
		}
	}()
	pid := waitPID(t, marker)
	cancel()
	select {
	case err := <-done:
		if !errors.Is(err, context.Canceled) {
			t.Fatalf("cancel: %v", err)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("cancel did not finish")
	}
	if err := syscall.Kill(pid, 0); !errors.Is(err, syscall.ESRCH) {
		t.Fatalf("processor not reaped: %v", err)
	}
}

func TestCallDeadlineAndPreCancellation(t *testing.T) {
	l := testLimits()
	l.Timeout = 50 * time.Millisecond
	r, err := Call(context.Background(), helperCommand(t, "wait"), testRequest(), testExpected(), l)
	if r != nil || !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("deadline: %v", err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	r, err = Call(ctx, helperCommand(t, "success"), testRequest(), testExpected(), l)
	if r != nil || !errors.Is(err, context.Canceled) {
		t.Fatalf("pre-cancel: %v", err)
	}
}

func TestCallKillsProcessGroup(t *testing.T) {
	command := helperCommand(t, "descendant")
	dir := t.TempDir()
	command.Env = append(command.Env, "VISIONCANONICAL_TEST_PID="+dir+"/parent", "VISIONCANONICAL_TEST_CHILD_PID="+dir+"/child")
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := make(chan error, 1)
	go func() { _, err := Call(ctx, command, testRequest(), testExpected(), testLimits()); done <- err }()
	parent := waitPID(t, dir+"/parent")
	child := waitPID(t, dir+"/child")
	cancel()
	select {
	case err := <-done:
		if !errors.Is(err, context.Canceled) {
			t.Fatal(err)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("descendant held pipes open")
	}
	if err := syscall.Kill(parent, 0); !errors.Is(err, syscall.ESRCH) {
		t.Fatal("parent was not reaped")
	}
	// Orphan descendants are reaped by the host init, not by os/exec. They must
	// already be dead (or awaiting init's reap), never still executing.
	status, err := os.ReadFile("/proc/" + strconv.Itoa(child) + "/status")
	if err == nil && !bytes.Contains(status, []byte("State:\tZ")) {
		t.Fatal("descendant still running")
	}
}

func TestCallTrustedConfig(t *testing.T) {
	command := helperCommand(t, "success")
	command.Executable = "sh"
	if r, err := Call(context.Background(), command, testRequest(), testExpected(), testLimits()); r != nil || err != ErrConfig {
		t.Fatal("relative executable accepted")
	}
	command = helperCommand(t, "success")
	command.Executable = "/does/not/exist/PRIVATE"
	if r, err := Call(context.Background(), command, testRequest(), testExpected(), testLimits()); r != nil || err != ErrProcess {
		t.Fatal("unsafe start error")
	}
}

// TestProcessFailureReportsOnlyABoundaryCode pins that a failed processor's
// error carries its boundary code and nothing else of its output.
func TestProcessFailureReportsOnlyABoundaryCode(t *testing.T) {
	for stderr, want := range map[string]string{
		"noise\ncanonical: unsupported_parser\n":              "unsupported_parser",
		"canonical: SECRET leaked\n":                          "",
		"canonical: runtime_failure:OSError:docling.utils\n":  "runtime_failure:OSError:docling.utils",
		"canonical: missing_dependency:zai\n":                 "missing_dependency:zai",
		"canonical: runtime_failure:OSError:mod with space\n": "",
		"Traceback ... source.pdf\n":                          "",
		"":                                                    "",
	} {
		if got := lastLine([]byte(stderr)); got != want {
			t.Errorf("lastLine(%q) = %q, want %q", stderr, got, want)
		}
	}
}
