package main

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/server/bootstrap"
	"ragflow/internal/service/document"
)

// --repair-linked-files is its own mode: --apply and --dataset (comma
// separated) are its flags, and it combines with no other mode.
func TestParseArgsRepairLinkedFiles(t *testing.T) {
	for _, c := range []struct {
		argv     []string
		apply    bool
		datasets string
		report   string
	}{
		{argv: []string{"--repair-linked-files", "--report", "r.jsonl"}, report: "r.jsonl"},
		{argv: []string{"--repair-linked-files", "--report=r.jsonl", "--apply"}, apply: true, report: "r.jsonl"},
		{argv: []string{"--repair-linked-files", "--report", "r.jsonl", "--dataset", "kb1, kb2"}, datasets: "kb1|kb2", report: "r.jsonl"},
		{argv: []string{"--repair-linked-files", "--help"}},
	} {
		args, err := parseArgsFrom(append([]string{"ragflow_server"}, c.argv...))
		if err != nil {
			t.Errorf("%v: %v", c.argv, err)
			continue
		}
		if str(args.Mode) != "repair-linked-files" || args.RepairApply != c.apply || strings.Join(args.RepairDatasets, "|") != c.datasets || args.Dataset != nil ||
			args.RepairReport != c.report {
			t.Errorf("%v: mode %s apply %v datasets %v dataset %s report %q", c.argv, str(args.Mode), args.RepairApply, args.RepairDatasets, str(args.Dataset), args.RepairReport)
		}
		if bootstrap.GetServerType(args) != common.ServerTypeRepairLinkedFiles {
			t.Errorf("%v: server type %s", c.argv, bootstrap.GetServerType(args))
		}
	}
	for _, c := range []struct {
		argv []string
		want string
	}{
		{[]string{"--api", "--apply"}, "--apply requires --repair-linked-files"},
		{[]string{"--api", "--report", "r.jsonl"}, "--report requires --repair-linked-files"},
		{[]string{"--repair-linked-files"}, "requires --report <path>"},
		{[]string{"--repair-linked-files", "--apply"}, "requires --report <path>"},
		{[]string{"--repair-linked-files", "--report", " "}, "requires --report <path>"},
		{[]string{"--migrate", "--repair-linked-files", "--report", "r.jsonl"}, "combines with no mode flag"},
		{[]string{"--repair-linked-files", "--report", "r.jsonl", "--fork-abstain=export", "--dataset", "kb1"}, "combines with no mode flag"},
		{[]string{"--repair-linked-files", "--report", "r.jsonl", "--dataset", " , "}, "names no dataset"},
		{[]string{"--repair-linked-files", "--report", "r.jsonl", "--model", "m"}, "--model requires --fork-abstain"},
	} {
		if _, err := parseArgsFrom(append([]string{"ragflow_server"}, c.argv...)); err == nil || !strings.Contains(err.Error(), c.want) {
			t.Errorf("%v: %v, want %q", c.argv, err, c.want)
		}
	}
	if name, err := bootstrap.ResolveServerName("repair-linked-files", nil, 0); err != nil || name != "repair_linked_files" {
		t.Errorf("server name %q %v", name, err)
	}
	args, _ := parseArgsFrom([]string{"ragflow_server", "--repair-linked-files", "--help"})
	var out bytes.Buffer
	printHelpTo(&out, args)
	for _, want := range []string{"--repair-linked-files --report <path> [--apply]", "with the API, ingestor and syncer stopped",
		"totals line in the --report file\n(logs stay on stdout)", "--report string\tFile the JSON report is written to (required; refused if it exists)",
		"no dataset object is removed or overwritten", "unmapped LOCAL\nfiles of deleted users (owner-gone)",
		"The one exception is owner-gone: --apply removes those\nLOCAL files with their objects", "empty folder buckets"} {
		if !strings.Contains(out.String(), want) {
			t.Errorf("usage lacks %q:\n%s", want, out.String())
		}
	}
}

// The report is one JSON line per entry, then the totals.
func TestRepairReportWriter(t *testing.T) {
	var out bytes.Buffer
	report := &document.LinkedFileRepairReport{
		Entries: []document.LinkedFileRepairEntry{{State: document.RepairCopied, FileID: "f", DocumentID: "d", Dataset: "kb", Key: "k"}},
		Totals:  map[string]int{document.RepairCopied: 1},
	}
	writer := newRepairReportWriter(&out)
	for _, e := range report.Entries {
		writer.entry(e)
	}
	if err := writer.totals(report, false); err != nil {
		t.Fatal(err)
	}
	lines := strings.Split(strings.TrimSpace(out.String()), "\n")
	if len(lines) != 2 {
		t.Fatalf("report lines = %q", lines)
	}
	var entry map[string]any
	if err := json.Unmarshal([]byte(lines[0]), &entry); err != nil || entry["state"] != "copied" || entry["document_id"] != "d" || entry["key"] != "k" {
		t.Fatalf("entry line %s, %v", lines[0], err)
	}
	if lines[1] != `{"totals":{"copied":1},"apply":false}` {
		t.Fatalf("totals line %s", lines[1])
	}
}

// fakeRepair decides one entry and returns its totals; ran records the call.
func fakeRepair(ran *bool) func(context.Context, document.LinkedFileRepairOptions) (*document.LinkedFileRepairReport, error) {
	return func(_ context.Context, opts document.LinkedFileRepairOptions) (*document.LinkedFileRepairReport, error) {
		*ran = true
		entry := document.LinkedFileRepairEntry{State: document.RepairCopied, FileID: "f", DocumentID: "d", Dataset: "kb", Key: "k"}
		opts.OnEntry(entry)
		return &document.LinkedFileRepairReport{Entries: []document.LinkedFileRepairEntry{entry},
			Totals: map[string]int{document.RepairCopied: 1}}, nil
	}
}

// captureStdout returns what fn writes to os.Stdout.
func captureStdout(t *testing.T, fn func()) string {
	t.Helper()
	r, w, err := os.Pipe()
	if err != nil {
		t.Fatal(err)
	}
	previous := os.Stdout
	os.Stdout = w
	done := make(chan string)
	go func() {
		data, _ := io.ReadAll(r)
		done <- string(data)
	}()
	defer func() { os.Stdout = previous }()
	fn()
	os.Stdout = previous
	_ = w.Close()
	return <-done
}

// The report goes to the --report file, which the logs do not share; nothing
// of it reaches stdout.
func TestRepairLinkedFilesWritesTheReportToItsFile(t *testing.T) {
	path := filepath.Join(t.TempDir(), "report.jsonl")
	args := &bootstrap.ServerArgs{RepairLinkedFiles: true, RepairReport: path}
	var stderr bytes.Buffer
	ran := false
	code := 0
	stdout := captureStdout(t, func() {
		code = repairLinkedFilesToReport(t.Context(), args, &stderr, fakeRepair(&ran))
	})
	if code != 0 || !ran {
		t.Fatalf("exit %d, ran %v, stderr %q", code, ran, stderr.String())
	}
	if stdout != "" {
		t.Fatalf("stdout = %q, want nothing", stdout)
	}
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	lines := strings.Split(strings.TrimSpace(string(data)), "\n")
	if len(lines) != 2 || !strings.Contains(lines[0], `"state":"copied"`) || lines[1] != `{"totals":{"copied":1},"apply":false}` {
		t.Fatalf("report file = %q", data)
	}
}

// An existing report file is refused before the repair runs and stays as it
// was: a previous run's report is never overwritten.
func TestRepairLinkedFilesRefusesAnExistingReport(t *testing.T) {
	path := filepath.Join(t.TempDir(), "report.jsonl")
	if err := os.WriteFile(path, []byte("previous run\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	args := &bootstrap.ServerArgs{RepairLinkedFiles: true, RepairReport: path, RepairApply: true}
	var stderr bytes.Buffer
	ran := false
	if code := repairLinkedFilesToReport(t.Context(), args, &stderr, fakeRepair(&ran)); code != 1 || ran {
		t.Fatalf("exit %d, ran %v; want 1 and no repair", code, ran)
	}
	if data, err := os.ReadFile(path); err != nil || string(data) != "previous run\n" {
		t.Fatalf("report file = %q, %v; want it unchanged", data, err)
	}
	if !strings.Contains(stderr.String(), "repair-linked-files: report:") {
		t.Fatalf("stderr = %q", stderr.String())
	}
}
