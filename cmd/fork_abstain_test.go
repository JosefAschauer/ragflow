package main

import (
	"bytes"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/server/bootstrap"
)

func str(p *string) string {
	if p == nil {
		return "<nil>"
	}
	return *p
}

// The abstain commands' flags (WP9 U11f, wp9_u11_design.md §0, §3.4 step 1):
// each command is its own mode; --model is required for ab and may be empty;
// --language defaults to English; --doc-id belongs to export, --model and
// --language to ab; with --help the required flags may be absent.
func TestParseArgsForkAbstain(t *testing.T) {
	for _, c := range []struct {
		argv                                  []string
		dataset, docID, model, language, help string
	}{
		{argv: []string{"--fork-abstain=export", "--dataset", "kb1"}, dataset: "kb1", docID: "<nil>", model: "<nil>", language: "<nil>"},
		{argv: []string{"--fork-abstain", "export", "--dataset=kb1", "--doc-id", "d1"}, dataset: "kb1", docID: "d1", model: "<nil>", language: "<nil>"},
		{argv: []string{"--fork-abstain=ab", "--dataset", "kb1", "--model", ""}, dataset: "kb1", docID: "<nil>", model: "", language: "English"},
		{argv: []string{"--fork-abstain=ab", "--dataset", "kb1", "--model", " m ", "--language", "Deutsch"}, dataset: "kb1", docID: "<nil>", model: " m ", language: "Deutsch"},
		{argv: []string{"--fork-abstain=export", "--help"}, dataset: "<nil>", docID: "<nil>", model: "<nil>", language: "<nil>", help: "yes"},
		{argv: []string{"--fork-abstain=ab", "--help"}, dataset: "<nil>", docID: "<nil>", model: "<nil>", language: "English", help: "yes"},
	} {
		args, err := parseArgsFrom(append([]string{"ragflow_server"}, c.argv...))
		if err != nil {
			t.Errorf("%v: %v", c.argv, err)
			continue
		}
		if str(args.Mode) != "fork-abstain" || str(args.Dataset) != c.dataset || str(args.DocID) != c.docID ||
			str(args.Model) != c.model || str(args.Language) != c.language || *args.HelpFlag != (c.help != "") {
			t.Errorf("%v: mode %s dataset %s doc %s model %q language %s help %v", c.argv, str(args.Mode), str(args.Dataset),
				str(args.DocID), str(args.Model), str(args.Language), *args.HelpFlag)
		}
		if bootstrap.GetServerType(args) != common.ServerTypeForkAbstain {
			t.Errorf("%v: server type %s", c.argv, bootstrap.GetServerType(args))
		}
	}
	for _, c := range []struct {
		argv []string
		want string
	}{
		{[]string{"--fork-abstain=import", "--dataset", "kb1"}, `invalid --fork-abstain "import"`},
		{[]string{"--fork-abstain=export"}, "requires --dataset"},
		{[]string{"--fork-abstain=ab", "--dataset", "kb1"}, "requires --model"},
		{[]string{"--fork-abstain=ab", "--dataset", "kb1", "--model", "m", "--doc-id", "d"}, "--doc-id belongs to --fork-abstain=export"},
		{[]string{"--fork-abstain=export", "--dataset", "kb1", "--model", "m"}, "belong to --fork-abstain=ab"},
		{[]string{"--fork-abstain=export", "--dataset", "kb1", "--language", "x"}, "belong to --fork-abstain=ab"},
		{[]string{"--ingestor", "--fork-abstain=export", "--dataset", "kb1"}, "combines with no mode flag"},
		{[]string{"--fork-abstain=export", "--dataset", "kb1", "--migrate"}, "combines with no mode flag"},
		{[]string{"--ingestor", "--dataset", "kb1"}, "--dataset requires --fork-abstain"},
		{[]string{"--api", "--model", "m"}, "--model requires --fork-abstain"},
	} {
		if _, err := parseArgsFrom(append([]string{"ragflow_server"}, c.argv...)); err == nil || !strings.Contains(err.Error(), c.want) {
			t.Errorf("%v: %v, want %q", c.argv, err, c.want)
		}
	}
	if name, err := bootstrap.ResolveServerName("fork-abstain", nil, 0); err != nil || name != "fork_abstain" {
		t.Errorf("server name %q %v", name, err)
	}
}

// --fork-abstain=export --help and =ab --help print each command's usage;
// the general usage names both.
func TestPrintHelpForkAbstain(t *testing.T) {
	for _, c := range []struct {
		argv []string
		want []string
	}{
		{[]string{"--fork-abstain=export", "--help"}, []string{"--fork-abstain=export --dataset <id> [--doc-id <id>]", "--doc-id string"}},
		{[]string{"--fork-abstain=ab", "--help"}, []string{"--fork-abstain=ab --dataset <id> --model <ref> [--language <l>]", "--language string"}},
		{[]string{"--help"}, []string{"--fork-abstain export|ab", "--fork-abstain=export --help"}},
	} {
		args, err := parseArgsFrom(append([]string{"ragflow_server"}, c.argv...))
		if err != nil {
			t.Fatal(err)
		}
		var out bytes.Buffer
		printHelpTo(&out, args)
		for _, want := range c.want {
			if !strings.Contains(out.String(), want) {
				t.Errorf("%v: usage lacks %q:\n%s", c.argv, want, out.String())
			}
		}
	}
	args, _ := parseArgsFrom([]string{"ragflow_server", "--fork-abstain=export", "--help"})
	var out bytes.Buffer
	printHelpTo(&out, args)
	if strings.Contains(out.String(), "--model") {
		t.Errorf("export usage names --model:\n%s", out.String())
	}
}

// A parse error of a command line naming --fork-abstain (any flag form, also
// when parsing fails before the flag) is one stderr line
// "fork-abstain: args: <detail>"; any other command line keeps the server's
// "Failed to parse arguments" line on stdout, as does --fork-abstain after a
// "--" terminator.
func TestReportArgsError(t *testing.T) {
	for _, c := range []struct {
		argv           []string
		stdout, stderr string
	}{
		{[]string{"--fork-abstain=export"}, "", "fork-abstain: args: --fork-abstain=export requires --dataset\n"},
		// The parser reads the single-dash form as -f (--config) "ork-abstain=ab".
		{[]string{"-fork-abstain=ab", "--dataset", "kb1"}, "", "fork-abstain: args: --dataset requires --fork-abstain or --repair-linked-files\n"},
		{[]string{"--fork-abstain", "export", "--dataset", "kb1", "--bogus"}, "", "fork-abstain: args: unknown long flag '--bogus'\n"},
		{[]string{"--bogus", "--fork-abstain=export", "--dataset", "kb1"}, "", "fork-abstain: args: unknown long flag '--bogus'\n"},
		{[]string{"--api", "--port", "x"}, "Failed to parse arguments: strconv.ParseFloat: parsing \"x\": invalid syntax\n", ""},
		{[]string{"--api", "--", "--fork-abstain=export"}, "Failed to parse arguments: unexpected --fork-abstain=export\n", ""},
		{[]string{"--api", "--dataset", "kb1"}, "Failed to parse arguments: --dataset requires --fork-abstain or --repair-linked-files\n", ""},
		{[]string{"--api", "--dataset", "fork-abstain"}, "Failed to parse arguments: --dataset requires --fork-abstain or --repair-linked-files\n", ""},
	} {
		argv := append([]string{"ragflow_server"}, c.argv...)
		_, err := parseArgsFrom(argv)
		if err == nil {
			t.Fatalf("%v: parsed", c.argv)
		}
		var stdout, stderr bytes.Buffer
		reportArgsError(&stdout, &stderr, argv, err)
		if stdout.String() != c.stdout || stderr.String() != c.stderr {
			t.Errorf("%v: stdout %q stderr %q", c.argv, stdout.String(), stderr.String())
		}
	}
}
