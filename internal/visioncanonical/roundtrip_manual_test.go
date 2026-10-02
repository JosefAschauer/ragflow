//go:build manual && linux

package visioncanonical

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"os"
	"os/exec"
	"testing"
)

// TestManualProcessorRoundTrip is a small coordinator handoff helper, not a
// parser fixture or an applier. Compile it with go test -c -tags manual, then
// invoke the binary in the coordinator's isolated network-none container:
//
// VISIONCANONICAL_CONFIG=/lab/trusted.json VISIONCANONICAL_REQUEST=/lab/request.json
// VISIONCANONICAL_RESULT=/lab/result.json ./helper -test.run=^TestManualProcessorRoundTrip$
//
// trusted.json contains {"command":Command,"expected":Expected,"limits":Limits}
// using exported Go field names inside each value. Timeout is nanoseconds.
// All paths/configuration are coordinator-owned. The result path must not exist;
// no result file is created if validation or computation fails. This helper does
// not set up isolation or claim durable persistence or parser parity.
func TestManualProcessorRoundTrip(t *testing.T) {
	configPath := os.Getenv("VISIONCANONICAL_CONFIG")
	if configPath == "" {
		t.Skip("explicit isolated coordinator configuration required")
	}
	config, err := readBoundedFile(configPath, 64<<10)
	if err != nil {
		t.Fatal("cannot read trusted configuration")
	}
	var c struct {
		Command  Command  `json:"command"`
		Expected Expected `json:"expected"`
		Limits   Limits   `json:"limits"`
	}
	if err := json.Unmarshal(config, &c); err != nil || !validExpected(c.Expected, c.Limits) {
		t.Fatal(ErrConfig)
	}
	if err := inspectJSON(config, c.Limits); err != nil {
		t.Fatal(ErrConfig)
	}
	request, err := readBoundedFile(os.Getenv("VISIONCANONICAL_REQUEST"), c.Limits.MaxRequestBytes)
	if err != nil {
		t.Fatal("cannot read request within configured bound")
	}
	r, err := Call(context.Background(), c.Command, request, c.Expected, c.Limits)
	if err != nil {
		t.Fatal(err)
	}
	f, err := os.OpenFile(os.Getenv("VISIONCANONICAL_RESULT"), os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		t.Fatal("cannot create result file")
	}
	_, writeErr := f.Write(r.Raw)
	closeErr := f.Close()
	if writeErr != nil || closeErr != nil {
		_ = os.Remove(os.Getenv("VISIONCANONICAL_RESULT"))
		t.Fatal("cannot write validated result")
	}
}

func readBoundedFile(path string, max int) ([]byte, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	b, err := io.ReadAll(io.LimitReader(f, int64(max)+1))
	if err != nil {
		return nil, err
	}
	if len(b) > max {
		return nil, ErrLimit
	}
	return b, nil
}

// This checks the coordinator helper with the Go subprocess fixture only.
// It does not count as an actual copied-fork/Python parser round trip.
func TestManualHelperFiles(t *testing.T) {
	for _, mode := range []string{"success", "failure"} {
		t.Run(mode, func(t *testing.T) {
			dir := t.TempDir()
			config, err := json.Marshal(struct {
				Command  Command  `json:"command"`
				Expected Expected `json:"expected"`
				Limits   Limits   `json:"limits"`
			}{helperCommand(t, mode), testExpected(), testLimits()})
			if err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(dir+"/config.json", config, 0600); err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(dir+"/request.json", testRequest(), 0600); err != nil {
				t.Fatal(err)
			}
			exe, err := os.Executable()
			if err != nil {
				t.Fatal(err)
			}
			cmd := exec.Command(exe, "-test.run=^TestManualProcessorRoundTrip$")
			cmd.Env = []string{"VISIONCANONICAL_CONFIG=" + dir + "/config.json", "VISIONCANONICAL_REQUEST=" + dir + "/request.json", "VISIONCANONICAL_RESULT=" + dir + "/result.json"}
			err = cmd.Run()
			result, readErr := os.ReadFile(dir + "/result.json")
			if mode == "failure" {
				if err == nil || !os.IsNotExist(readErr) {
					t.Fatal("failure created result artifact")
				}
			} else if err != nil || readErr != nil || !bytes.Equal(result, testResult()) {
				t.Fatal("manual helper did not preserve exact response")
			}
		})
	}
}
