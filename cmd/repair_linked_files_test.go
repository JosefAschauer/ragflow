package main

import (
	"bytes"
	"encoding/json"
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
	}{
		{argv: []string{"--repair-linked-files"}},
		{argv: []string{"--repair-linked-files", "--apply"}, apply: true},
		{argv: []string{"--repair-linked-files", "--dataset", "kb1, kb2"}, datasets: "kb1|kb2"},
		{argv: []string{"--repair-linked-files", "--help"}},
	} {
		args, err := parseArgsFrom(append([]string{"ragflow_server"}, c.argv...))
		if err != nil {
			t.Errorf("%v: %v", c.argv, err)
			continue
		}
		if str(args.Mode) != "repair-linked-files" || args.RepairApply != c.apply || strings.Join(args.RepairDatasets, "|") != c.datasets || args.Dataset != nil {
			t.Errorf("%v: mode %s apply %v datasets %v dataset %s", c.argv, str(args.Mode), args.RepairApply, args.RepairDatasets, str(args.Dataset))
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
		{[]string{"--migrate", "--repair-linked-files"}, "combines with no mode flag"},
		{[]string{"--repair-linked-files", "--fork-abstain=export", "--dataset", "kb1"}, "combines with no mode flag"},
		{[]string{"--repair-linked-files", "--dataset", " , "}, "names no dataset"},
		{[]string{"--repair-linked-files", "--model", "m"}, "--model requires --fork-abstain"},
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
	for _, want := range []string{"--repair-linked-files [--apply]", "with the API, ingestor and syncer stopped",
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
