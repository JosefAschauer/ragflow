//
//  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
//  Licensed under the Apache License, Version 2.0 (the "License");
//  you may not use this file except in compliance with the License.
//  You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
//  Unless required by applicable law or agreed to in writing, software
//  distributed under the License is distributed on an "AS IS" BASIS,
//  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
//  See the License for the specific language governing permissions and
//  limitations under the License.
//

package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
	"net"
	"net/http"
	_ "net/http/pprof"
	"os"
	"os/signal"
	"strconv"
	"strings"
	"syscall"

	"go.uber.org/zap"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/kvrocks"
	"ragflow/internal/ingestion/knowledge_compile"
	_ "ragflow/internal/ingestion/wire"
	"ragflow/internal/server"
	"ragflow/internal/server/admin"
	apipkg "ragflow/internal/server/api"
	"ragflow/internal/server/bootstrap"
	deepdocpkg "ragflow/internal/server/deepdoc"
	ingestorpkg "ragflow/internal/server/ingestor"
	syncerpkg "ragflow/internal/server/syncer"
	billing "ragflow/internal/service/billing"
	"ragflow/internal/storage"
)

// isStandaloneDeepDocServer reports whether st is a standalone DeepDoc
// inference server (CPU/GPU/Ascend). These boot the ONNX runtime only and never
// the full RAGFlow infrastructure, so main() returns early for them before
// initializing Redis/DB/engine/cache/storage/MQ. Every other server type — and
// the unknown sentinel — returns false.
func isStandaloneDeepDocServer(st common.ServerType) bool {
	return st == common.ServerTypeDeepDocCPU ||
		st == common.ServerTypeDeepDocGPU ||
		st == common.ServerTypeDeepDocAscend
}

// ErrPProfBindFailed is returned by startPProf when the profiling port is
// unavailable. Callers treat it as non-fatal: the inference server matters more
// than profiling, so a bind failure is logged and startup continues.
var ErrPProfBindFailed = errors.New("pprof bind failed")

// startPProf opens a TCP listener on addr and serves the pprof handlers
// (registered by the blank "net/http/pprof" import) for the process lifetime.
// It returns ErrPProfBindFailed if addr is already taken instead of crashing
// the server. The address is configurable via pprofAddr so tests (and ops) can
// avoid the hard-coded localhost:6060 clash.
func startPProf(addr string) error {
	ln, err := net.Listen("tcp", addr)
	if err != nil {
		return fmt.Errorf("%w: %v", ErrPProfBindFailed, err)
	}
	go func() {
		common.Info("Starting pprof server", zap.String("addr", addr))
		if pprofErr := http.Serve(ln, nil); pprofErr != nil {
			common.Error("pprof server failed", pprofErr)
		}
	}()
	return nil
}

// pprofAddr returns the listen address for the pprof server. It honors
// RAGFLOW_PPROF_ADDR so callers/tests can override the default localhost:6060,
// eliminating hard-coded-port clashes between concurrent tests and processes.
func pprofAddr() string {
	if a := os.Getenv("RAGFLOW_PPROF_ADDR"); a != "" {
		return a
	}
	return "localhost:6060"
}

// parseArgsFrom parses argv (argv[0] is the program name, mirroring os.Args)
// into a bootstrap.ServerArgs using the standard library flag package. The accepted
// syntax is exactly the standard one: every flag works as "-flag value",
// "-flag=value", "--flag value" and "--flag=value"; boolean flags also accept
// "=true"/"=false". Flags absent from argv leave their bootstrap.ServerArgs field nil,
// which callers use to distinguish "unspecified" from an explicit zero value.
func parseArgsFrom(argv []string) (*bootstrap.ServerArgs, error) {
	fs := flag.NewFlagSet("ragflow_server", flag.ContinueOnError)
	// Suppress the standard usage/error dump: main prints its own one-line
	// error and printHelp owns the usage text.
	fs.SetOutput(io.Discard)
	fs.Usage = func() {}

	args := &bootstrap.ServerArgs{}

	var (
		logLevel           string
		configPath         string
		adminHost          string
		name               string
		port               int
		deepdocConcurrency int
		ingestorWorkers    int
		pageConcurrency    int
		cpuCores           int
		initSuperUser      bool
		enablePProf        bool
		helpFlag           bool
		versionFlag        bool
		modes              []string
		forkAbstain        string
		repairLinkedFiles  bool
		repairApply        bool
		repairReport       string
		dataset            string
		docID              string
		model              string
		language           string
	)

	fs.StringVar(&logLevel, "log-level", "", "")
	fs.StringVar(&configPath, "config", "", "")
	fs.StringVar(&configPath, "f", "", "")
	fs.StringVar(&adminHost, "admin-host", "", "")
	fs.StringVar(&name, "name", "", "")
	fs.IntVar(&port, "port", 0, "")
	fs.IntVar(&port, "p", 0, "")
	fs.IntVar(&deepdocConcurrency, "deepdoc-inference-concurrency", 0, "")
	fs.IntVar(&ingestorWorkers, "ingestor-concurrent-workers", 0, "")
	fs.IntVar(&pageConcurrency, "ingestor-page-concurrency", 0, "")
	fs.IntVar(&cpuCores, "deepdoc-inference-cpu-cores", 0, "")
	fs.BoolVar(&initSuperUser, "init-superuser", false, "")
	fs.BoolVar(&enablePProf, "profile", false, "")
	fs.BoolVar(&helpFlag, "help", false, "")
	fs.BoolVar(&helpFlag, "h", false, "")
	fs.BoolVar(&versionFlag, "version", false, "")
	fs.BoolVar(&versionFlag, "v", false, "")
	fs.StringVar(&forkAbstain, "fork-abstain", "", "")
	fs.BoolVar(&repairLinkedFiles, "repair-linked-files", false, "")
	fs.BoolVar(&repairApply, "apply", false, "")
	fs.StringVar(&repairReport, "report", "", "")
	fs.StringVar(&dataset, "dataset", "", "")
	fs.StringVar(&docID, "doc-id", "", "")
	fs.StringVar(&model, "model", "", "")
	fs.StringVar(&language, "language", "", "")
	for _, mode := range []string{"admin", "api", "ingestor", "syncer", "deepdoc", "migrate"} {
		fs.Var(modeFlag{name: mode, seen: &modes}, mode, "")
	}

	if len(argv) > 0 {
		if err := fs.Parse(argv[1:]); err != nil {
			return nil, err
		}
	}
	// The flag package silently stops at the first positional argument, which
	// would hide a mistyped mode (e.g. "ragflow_server apii" starting with no
	// mode). This binary has no positional arguments, so reject them.
	if fs.NArg() > 0 {
		return nil, fmt.Errorf("unexpected argument: %s", fs.Arg(0))
	}

	// Visit visits exactly the flags present on the command line, which
	// preserves the "unspecified" (nil) vs explicit-zero distinction.
	seen := map[string]bool{}
	fs.Visit(func(f *flag.Flag) {
		seen[f.Name] = true
		switch f.Name {
		case "log-level":
			args.LogLevel = &logLevel
		case "config", "f":
			args.ConfigPath = &configPath
		case "name":
			args.Name = &name
		case "port", "p":
			args.Port = &port
		case "deepdoc-inference-concurrency":
			args.DeepdocInferenceConcurrency = &deepdocConcurrency
		case "ingestor-concurrent-workers":
			args.IngestorConcurrentWorkers = &ingestorWorkers
		case "ingestor-page-concurrency":
			args.IngestorPageConcurrency = &pageConcurrency
		case "deepdoc-inference-cpu-cores":
			args.DeepdocInferenceCPUCores = &cpuCores
		case "init-superuser":
			args.InitSuperUser = initSuperUser
		case "profile":
			args.EnablePProf = enablePProf
		case "help", "h":
			args.HelpFlag = helpFlag
		case "version", "v":
			args.VersionFlag = versionFlag
		case "fork-abstain":
			args.ForkAbstain = &forkAbstain
		case "repair-linked-files":
			args.RepairLinkedFiles = repairLinkedFiles
		case "apply":
			args.RepairApply = repairApply
		case "report":
			args.RepairReport = repairReport
		case "dataset":
			args.Dataset = &dataset
		case "doc-id":
			args.DocID = &docID
		case "model":
			args.Model = &model
		case "language":
			args.Language = &language
		}
	})

	if seen["admin-host"] {
		parts := strings.SplitN(adminHost, ":", 2)
		if len(parts) != 2 || parts[0] == "" || parts[1] == "" {
			return nil, errors.New("--admin-host must be in the form 'ip:port'")
		}
		adminPort, convErr := strconv.Atoi(parts[1])
		if convErr != nil {
			return nil, fmt.Errorf("failed to parse admin port: %w", convErr)
		}
		args.AdminHost = &parts[0]
		args.AdminPort = &adminPort
	}

	// Mode flags share one slot; the last one on the command line wins.
	if len(modes) > 0 {
		mode := modes[len(modes)-1]
		args.Mode = &mode
	}
	if err := repairLinkedFilesArgs(args, len(modes) > 0, seen["report"], helpFlag); err != nil {
		return nil, err
	}
	if err := forkAbstainArgs(args, len(modes) > 0, helpFlag); err != nil {
		return nil, err
	}

	if args.LogLevel != nil {
		if err := validateLogLevel(*args.LogLevel); err != nil {
			return nil, err
		}
	}
	if args.Port != nil && (*args.Port <= 0 || *args.Port > 65535) {
		return nil, fmt.Errorf("invalid port: %d", *args.Port)
	}
	if args.DeepdocInferenceConcurrency != nil && *args.DeepdocInferenceConcurrency <= 0 {
		return nil, fmt.Errorf("invalid --deepdoc-inference-concurrency %d: must be positive", *args.DeepdocInferenceConcurrency)
	}
	if args.IngestorConcurrentWorkers != nil && *args.IngestorConcurrentWorkers <= 0 {
		return nil, fmt.Errorf("invalid --ingestor-concurrent-workers %d: must be positive", *args.IngestorConcurrentWorkers)
	}
	if args.IngestorPageConcurrency != nil && *args.IngestorPageConcurrency <= 0 {
		return nil, fmt.Errorf("invalid --ingestor-page-concurrency %d: must be positive", *args.IngestorPageConcurrency)
	}
	if args.DeepdocInferenceCPUCores != nil && *args.DeepdocInferenceCPUCores < 0 {
		return nil, fmt.Errorf("invalid --deepdoc-inference-cpu-cores %d: must be >= 0 (0 means all cores)", *args.DeepdocInferenceCPUCores)
	}

	return args, nil
}

// forkAbstainArgs checks the standalone abstain commands' flags
// (wp9_u11_design.md §0): --fork-abstain=export --dataset <id> [--doc-id <id>]
// and --fork-abstain=ab --dataset <id> --model <ref> [--language <l>]
// (default English; --model "" is a model). The command is its own mode and
// combines with no mode flag; the command flags need it. With --help the
// required flags may be absent, so the usage prints.
func forkAbstainArgs(args *bootstrap.ServerArgs, modeSet, help bool) error {
	if args.ForkAbstain == nil {
		for name, set := range map[string]bool{"dataset": args.Dataset != nil, "doc-id": args.DocID != nil,
			"model": args.Model != nil, "language": args.Language != nil} {
			if set {
				if name == "dataset" {
					return errors.New("--dataset requires --fork-abstain or --repair-linked-files")
				}
				return fmt.Errorf("--%s requires --fork-abstain", name)
			}
		}
		return nil
	}
	op := *args.ForkAbstain
	switch {
	case op != "export" && op != "ab":
		return fmt.Errorf("invalid --fork-abstain %q: must be export or ab", op)
	case modeSet:
		return fmt.Errorf("--fork-abstain=%s is a standalone command and combines with no mode flag", op)
	case op == "export" && (args.Model != nil || args.Language != nil):
		return errors.New("--model and --language belong to --fork-abstain=ab")
	case op == "ab" && args.DocID != nil:
		return errors.New("--doc-id belongs to --fork-abstain=export")
	case !help && args.Dataset == nil:
		return fmt.Errorf("--fork-abstain=%s requires --dataset", op)
	case !help && op == "ab" && args.Model == nil:
		return errors.New("--fork-abstain=ab requires --model")
	}
	if op == "ab" && args.Language == nil {
		english := "English"
		args.Language = &english
	}
	mode := "fork-abstain"
	args.Mode = &mode
	return nil
}

// repairLinkedFilesArgs checks the standalone linked-file repair command:
// --repair-linked-files --report <path> [--apply] [--dataset <id>[,<id>...]].
// It is its own mode, combines with no mode flag nor --fork-abstain, and takes
// --dataset as its scope. The report goes to its own file because the logs
// share stdout. With --help the report may be absent, so the usage prints.
func repairLinkedFilesArgs(args *bootstrap.ServerArgs, modeSet, reportSet, help bool) error {
	if !args.RepairLinkedFiles {
		if args.RepairApply {
			return errors.New("--apply requires --repair-linked-files")
		}
		if reportSet {
			return errors.New("--report requires --repair-linked-files")
		}
		return nil
	}
	if modeSet || args.ForkAbstain != nil {
		return errors.New("--repair-linked-files is a standalone command and combines with no mode flag")
	}
	if !help && strings.TrimSpace(args.RepairReport) == "" {
		return errors.New("--repair-linked-files requires --report <path>")
	}
	if args.Dataset != nil {
		for _, id := range strings.Split(*args.Dataset, ",") {
			if id = strings.TrimSpace(id); id != "" {
				args.RepairDatasets = append(args.RepairDatasets, id)
			}
		}
		if len(args.RepairDatasets) == 0 {
			return errors.New("--dataset names no dataset")
		}
		args.Dataset = nil
	}
	mode := "repair-linked-files"
	args.Mode = &mode
	return nil
}

func parseArgs() (*bootstrap.ServerArgs, error) {
	return parseArgsFrom(os.Args)
}

// modeFlag is a boolean flag that records which mode flag was set and in what
// order, so the last mode on the command line wins (matching the previous
// hand-rolled parser). "=false" selects nothing.
type modeFlag struct {
	name string
	seen *[]string
}

func (m modeFlag) String() string   { return "" }
func (m modeFlag) IsBoolFlag() bool { return true }

func (m modeFlag) Set(value string) error {
	on, err := strconv.ParseBool(value)
	if err != nil {
		return err
	}
	if on {
		*m.seen = append(*m.seen, m.name)
	}
	return nil
}

func validateLogLevel(level string) error {
	switch level {
	case "debug", "info", "warn", "error":
		return nil
	default:
		return fmt.Errorf("invalid --log-level %q: must be debug, info, warn, or error", level)
	}
}

func printHelp(args *bootstrap.ServerArgs) {
	printHelpTo(os.Stderr, args)
}

func printHelpTo(w io.Writer, args *bootstrap.ServerArgs) {
	switch {
	case args.Mode == nil || *args.Mode == "migrate":
		fmt.Fprintf(w, "Usage: %s --api|--admin|--ingestor|--syncer|--deepdoc [OPTIONS]\n", os.Args[0])
		fmt.Fprintf(w, "       %s --migrate [OPTIONS]\n\n", os.Args[0])
		fmt.Fprintf(w, "RAGFlow Server - Open-source RAG engine based on deep document understanding\n\n")
		fmt.Fprintf(w, "Mode selection (default: --api):\n")
		fmt.Fprintf(w, "  --api          \tRun as API server\n")
		fmt.Fprintf(w, "  --admin        \tRun as admin server\n")
		fmt.Fprintf(w, "  --ingestor     \tRun as ingestion worker\n")
		fmt.Fprintf(w, "  --syncer       \tRun as file sync service\n")
		fmt.Fprintf(w, "  --deepdoc      \tRun as DeepDoc server\n\n")
		fmt.Fprintf(w, "Standalone action (mutually exclusive with a mode):\n")
		fmt.Fprintf(w, "  --migrate      \tRun database migrations and exit\n")
		fmt.Fprintf(w, "  --fork-abstain export|ab\tExport abstain candidates or run the abstain A/B of a fork dataset, then exit\n")
		fmt.Fprintf(w, "  --repair-linked-files\tReport (or with --apply repair) linked dataset files, then exit\n\n")
		fmt.Fprintf(w, "Common options:\n")
		fmt.Fprintf(w, "  -f, --config string\tPath to configuration file\n")
		fmt.Fprintf(w, "  -p, --port int \tServer port (overrides config file)\n")
		fmt.Fprintf(w, "  --admin-host string\tAdmin server host:port (ingestor, syncer, deepdoc)\n")
		fmt.Fprintf(w, "  --name string  \tServer name (ingestor, syncer, deepdoc)\n")
		fmt.Fprintf(w, "  --ingestor-concurrent-workers int\tIngestor NATS worker count K, range [1, 256] (default: 1)\n")
		fmt.Fprintf(w, "  --ingestor-page-concurrency int\tProcess-wide page concurrency N, range [1, 16] (default: 2)\n")
		fmt.Fprintf(w, "  --init-superuser\tInitialize superuser account (admin)\n")
		fmt.Fprintf(w, "  -v, --version  \tPrint version information and exit\n")
		fmt.Fprintf(w, "  --log-level string\tLog level: debug, info, warn, error (default: warn)\n")
		fmt.Fprintf(w, "  --profile      \tEnable pprof server\n")
		fmt.Fprintf(w, "  -h, --help     \tShow this help message and exit\n\n")
		fmt.Fprintln(w, "MCP settings: service_conf.yaml mcp section or RAGFLOW_MCP_* environment variables.")
		fmt.Fprintf(w, "Run '%s --api --help' for API server options.\n", os.Args[0])
		fmt.Fprintf(w, "Run '%s --admin --help' for admin server options.\n", os.Args[0])
		fmt.Fprintf(w, "Run '%s --ingestor --help' for ingester options.\n", os.Args[0])
		fmt.Fprintf(w, "Run '%s --syncer --help' for syncer options.\n", os.Args[0])
		fmt.Fprintf(w, "Run '%s --deepdoc --help' for DeepDoc server options.\n", os.Args[0])
		fmt.Fprintf(w, "Run '%s --fork-abstain=export --help' or '--fork-abstain=ab --help' for the abstain commands.\n", os.Args[0])
	case *args.Mode == "fork-abstain" && *args.ForkAbstain == "export":
		fmt.Fprintf(w, "Usage: %s --fork-abstain=export --dataset <id> [--doc-id <id>] [OPTIONS]\n\n", os.Args[0])
		fmt.Fprintf(w, "Export the abstain-grouping candidates of a fork dataset's DONE documents into its abstain-gold file\n")
		fmt.Fprintf(w, "(fork_sidecar.eval_store) for human labelling, keeping the labels of unchanged candidates.\n\n")
		fmt.Fprintf(w, "Options:\n")
		fmt.Fprintf(w, "  --dataset string\tDataset (knowledge base) id (required)\n")
		fmt.Fprintf(w, "  --doc-id string\tExport this document only (default: every DONE document)\n")
		fmt.Fprintf(w, "  -f --config string\tPath to config file\n")
		fmt.Fprintf(w, "  --log-level string\tLog level: debug, info, warn, error (default: warn)\n")
		fmt.Fprintf(w, "  -h, --help     \t\tShow this help message and exit\n")
	case *args.Mode == "fork-abstain":
		fmt.Fprintf(w, "Usage: %s --fork-abstain=ab --dataset <id> --model <ref> [--language <l>] [OPTIONS]\n\n", os.Args[0])
		fmt.Fprintf(w, "Run the abstain-adjudication A/B of a fork dataset: the IMAGE2TEXT model adjudicates every labelled\n")
		fmt.Fprintf(w, "candidate from its stored crops; the result is written beside the abstain-gold file.\n\n")
		fmt.Fprintf(w, "Options:\n")
		fmt.Fprintf(w, "  --dataset string\tDataset (knowledge base) id (required)\n")
		fmt.Fprintf(w, "  --model string \tIMAGE2TEXT model id to adjudicate with (required; empty: the lane does not run)\n")
		fmt.Fprintf(w, "  --language string\tAnswer language (default: English)\n")
		fmt.Fprintf(w, "  -f --config string\tPath to config file\n")
		fmt.Fprintf(w, "  --log-level string\tLog level: debug, info, warn, error (default: warn)\n")
		fmt.Fprintf(w, "  -h, --help     \t\tShow this help message and exit\n")
	case *args.Mode == "repair-linked-files":
		fmt.Fprintf(w, "Usage: %s --repair-linked-files --report <path> [--apply] [--dataset <id>[,<id>...]] [OPTIONS]\n\n", os.Args[0])
		fmt.Fprintf(w, "Report the dataset files whose mappings break one document per dataset file, and the unmapped LOCAL\n")
		fmt.Fprintf(w, "files of deleted users (owner-gone), one JSON line per entry and a totals line in the --report file\n")
		fmt.Fprintf(w, "(logs stay on stdout). The file must not exist yet; it is created before any write. With --apply,\n")
		fmt.Fprintf(w, "give each linked document its own File row, copying the owner's object where the document has none;\n")
		fmt.Fprintf(w, "no dataset object is removed or overwritten. The one exception is owner-gone: --apply removes those\n")
		fmt.Fprintf(w, "LOCAL files with their objects (unless another file names the object) and their empty folder buckets.\n")
		fmt.Fprintf(w, "Run --apply only with the API, ingestor and syncer stopped.\n\n")
		fmt.Fprintf(w, "Options:\n")
		fmt.Fprintf(w, "  --report string\tFile the JSON report is written to (required; refused if it exists)\n")
		fmt.Fprintf(w, "  --apply        \tWrite the plan (default: report only)\n")
		fmt.Fprintf(w, "  --dataset string\tComma-separated dataset ids whose documents' pairs to evaluate (default: all)\n")
		fmt.Fprintf(w, "  -f --config string\tPath to config file\n")
		fmt.Fprintf(w, "  --log-level string\tLog level: debug, info, warn, error (default: warn)\n")
		fmt.Fprintf(w, "  -h, --help     \t\tShow this help message and exit\n")
	case *args.Mode == "api":
		fmt.Fprintf(w, "Usage: %s --api [OPTIONS]\n\n", os.Args[0])
		fmt.Fprintf(w, "RAGFlow API Server\n\n")
		fmt.Fprintf(w, "Options:\n")
		fmt.Fprintf(w, "  --port int     	\tServer port (overrides config file)\n")
		fmt.Fprintf(w, "  -f --config string\tPath to configuration file\n")
		fmt.Fprintf(w, "  -v, --version 	 \tPrint version information and exit\n")
		fmt.Fprintf(w, "  --log-level string\tLog level: debug, info, warn, error (default: warn)\n")
		fmt.Fprintf(w, "  --profile          \t\tEnable pprof server\n")
		fmt.Fprintf(w, "  -h, --help       	  \tShow this help message and exit\n")
		fmt.Fprintln(w, "\nMCP settings: service_conf.yaml mcp section or RAGFLOW_MCP_* environment variables.")
	case *args.Mode == "admin":
		fmt.Fprintf(w, "Usage: %s --admin [OPTIONS]\n\n", os.Args[0])
		fmt.Fprintf(w, "RAGFlow Admin Server\n\n")
		fmt.Fprintf(w, "Options:\n")
		fmt.Fprintf(w, "  -f --config string\t\tPath to configuration file\n")
		fmt.Fprintf(w, "  --port int    \t\t\tServer port (overrides config file)\n")
		fmt.Fprintf(w, "  --init-superuser\t\t\tInitialize superuser account\n")
		fmt.Fprintf(w, "  -v, --version  \t\t\tPrint version information and exit\n")
		fmt.Fprintf(w, "  --log-level string\t\tLog level: debug, info, warn, error (default: warn)\n")
		fmt.Fprintf(w, "  --profile      \t\t\tEnable pprof server\n")
		fmt.Fprintf(w, "  -h, --help     \t\t\tShow this help message and exit\n")
	case *args.Mode == "ingestor":
		fmt.Fprintf(w, "Usage: %s --ingestor [OPTIONS]\n\n", os.Args[0])
		fmt.Fprintf(w, "RAGFlow Ingestion Worker - Document ingestion processing\n\n")
		fmt.Fprintf(w, "Options:\n")
		fmt.Fprintf(w, "  -f --config string\tPath to config file\n")
		fmt.Fprintf(w, "  --name string\t\t\tIngestion server name (default: \"default_ingestion\")\n")
		fmt.Fprintf(w, "  --ingestor-concurrent-workers int\tIngestor NATS worker count K, range [1, 256] (default: 1)\n")
		fmt.Fprintf(w, "  --ingestor-page-concurrency int\tProcess-wide page concurrency N, range [1, 16] (default: 2)\n")
		fmt.Fprintf(w, "  --admin-host string\tAdmin server host:port (overrides config file)\n")
		fmt.Fprintf(w, "  -v, --version  \t\tPrint version information and exit\n")
		fmt.Fprintf(w, "  --log-level string\tLog level: debug, info, warn, error (default: warn)\n")
		fmt.Fprintf(w, "  --profile      \t\tEnable pprof server\n")
		fmt.Fprintf(w, "  -h, --help     \t\tShow this help message and exit\n")
	case *args.Mode == "syncer":
		fmt.Fprintf(w, "Usage: %s --syncer [OPTIONS]\n\n", os.Args[0])
		fmt.Fprintf(w, "RAGFlow Sync Service - Sync files from source to RAGFlow\n\n")
		fmt.Fprintf(w, "Options:\n")
		fmt.Fprintf(w, "  -f --config string\tPath to config file\n")
		fmt.Fprintf(w, "  --name string\t\t\tSync service server name (default: \"default_syncer\")\n")
		fmt.Fprintf(w, "  --admin-host string\tAdmin server host:port (overrides config file)\n")
		fmt.Fprintf(w, "  -v, --version  \t\tPrint version information and exit\n")
		fmt.Fprintf(w, "  --log-level string\tLog level: debug, info, warn, error (default: warn)\n")
		fmt.Fprintf(w, "  --profile      \t\tEnable pprof server\n")
		fmt.Fprintf(w, "  -h, --help     \t\tShow this help message and exit\n")
	case *args.Mode == "deepdoc":
		fmt.Fprintf(w, "Usage: %s --deepdoc [OPTIONS]\n\n", os.Args[0])
		fmt.Fprintf(w, "RAGFlow DeepDoc Inference Service - DeepDoc model inference service\n\n")
		fmt.Fprintf(w, "Options:\n")
		fmt.Fprintf(w, "  -f --config string\tPath to config file\n")
		fmt.Fprintf(w, "  --name string\t\t\tDeepDoc server name (default: \"deepdoc_server\")\n")
		fmt.Fprintf(w, "  --admin-host string\tAdmin server host:port (overrides config file)\n")
		fmt.Fprintf(w, "  -v, --version  \t\tPrint version information and exit\n")
		fmt.Fprintf(w, "  --profile      \t\tEnable pprof server\n")
		fmt.Fprintf(w, "  -h, --help     \t\tShow this help message and exit\n")
	}
}

func main() {
	ctx, cancel := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM, syscall.SIGQUIT)
	defer cancel()

	arguments, err := parseArgs()
	if err != nil {
		reportArgsError(os.Stdout, os.Stderr, os.Args, err)
		os.Exit(1)
	}

	if arguments.HelpFlag || arguments.Mode == nil {
		printHelp(arguments)
		os.Exit(1)
	}

	if arguments.VersionFlag {
		fmt.Printf("RAGFlow version: %s\n", common.GetRAGFlowVersion())
		os.Exit(1)
	}

	// Initialize local variables (runtime variables from Redis)
	err = server.InitLocalVariables()
	if err != nil {
		fmt.Printf("Failed to start %s server: %v\n", *arguments.Mode, err)
		os.Exit(1)
	}

	serverType := bootstrap.GetServerType(arguments)

	// Temporary logger name (pre-config): explicit --name wins, else
	// "<mode>_server". The final name (with the resolved port for api/admin)
	// is derived below after the configuration is loaded.
	serverName := bootstrap.TempServerName(serverType, arguments.Name)

	logLevel := bootstrap.SelectedLogLevel(arguments, "")
	higherThanInfo := common.LogLevelHigherThanInfo(logLevel)
	if higherThanInfo {
		logLevel = "info"
	}

	err = common.InitLogger(logLevel, common.FileOutput{}, serverName)
	if err != nil {
		panic("failed to initialize logger: " + err.Error())
	}

	// Initialize configuration
	var configPath string
	if arguments.ConfigPath != nil {
		configPath = *arguments.ConfigPath
	}

	if err = server.Init(configPath); err != nil {
		common.Error("Failed to initialize configuration", err)
		os.Exit(1)
	}

	globalConfig := server.GetConfig()

	// Resolve the effective log level once (CLI > config/env > default) and
	// validate the final value: an invalid level from the config file or the
	// environment must abort startup instead of being silently downgraded by
	// the logger. The early logger above stays CLI-only because the config is
	// not loaded yet at that point.
	resolvedLogLevel, err := globalConfig.ResolveLogLevel(arguments.LogLevel)
	if err != nil {
		fmt.Printf("Failed to resolve log level: %v\n", err)
		os.Exit(1)
	}
	globalConfig.SetLogLevel(resolvedLogLevel)

	var port int
	switch serverType {
	case common.ServerTypeAPI:
		port, err = globalConfig.ResolvePort(globalConfig.GetAPIServerConfig().HTTPPort, arguments.Port)
		if err != nil {
			fmt.Printf("Failed to resolve API server port: %v\n", port)
			os.Exit(1)
		}
		globalConfig.SetAPIServerHTTPPort(port)
	case common.ServerTypeAdmin:
		port, err = globalConfig.ResolvePort(globalConfig.GetAdminServerConfig().HTTPPort, arguments.Port)
		if err != nil {
			fmt.Printf("Failed to resolve admin server port: %v\n", err)
			os.Exit(1)
		}
		globalConfig.SetAdminHTTPPort(port)
	case common.ServerTypeIngestion, common.ServerTypeFileSyncer, common.ServerTypeDeepDocGPU, common.ServerTypeDeepDocAscend, common.ServerTypeDeepDocCPU, common.ServerTypeMigrate,
		common.ServerTypeForkAbstain, common.ServerTypeRepairLinkedFiles:
		// No port embedding; the final name is derived below.
	default:
		common.Error(fmt.Sprintf("invalid server mode: %v", serverType), nil)
		os.Exit(1)
	}

	serverName, err = bootstrap.ResolveServerName(*arguments.Mode, arguments.Name, port)
	if err != nil {
		common.Error("invalid server mode", err)
		os.Exit(1)
	}

	auditConfig := globalConfig.GetAuditConfig()
	err = common.InitAudit(auditConfig.Type, auditConfig.GetFileOutput(), serverName)
	if err != nil {
		common.Error("Failed to initialize audit logger", err)
		os.Exit(1)
	}
	defer func() {
		common.SyncAudit()
	}()

	// set server name and log file path
	server.SetServerName(serverName)

	switch serverType {
	case common.ServerTypeAPI, common.ServerTypeIngestion:
		err = deepdocpkg.RegisterNativeDeepDoc(arguments)
		if err != nil {
			common.Error("Failed to register in-process DeepDoc backend", err)
			common.SyncAudit()
			os.Exit(1)
		}
	case common.ServerTypeDeepDocCPU, common.ServerTypeDeepDocGPU, common.ServerTypeDeepDocAscend:
		err = runDeepDoc(ctx, serverName, arguments)
		if err != nil {
			fmt.Printf("Failed to start DEEPDOC: %v\n", err)
			common.SyncAudit()
			os.Exit(1)
		}

		// Start pprof server if requested
		if arguments.EnablePProf {
			err = startPProf(pprofAddr())
			if err != nil {
				common.Error("pprof server failed", err)
			}
		}
		return
	default:
	}

	// Print all configuration settings
	common.Info(fmt.Sprintf("Starting %v server: %s, mode: %s", serverType, serverName, globalConfig.GetMode()))
	server.PrintAll()

	initForkMode()

	// Initialize database.
	migrate := serverType == common.ServerTypeMigrate
	if migrate {
		common.Info("Running database migrations")
	}

	err = dao.InitDB(ctx, migrate)
	if err != nil {
		common.Fatal("Failed to initialize database", zap.Error(err))
	}
	if migrate {
		if err = migrateEnrichmentVerdicts(ctx); err != nil {
			common.Fatal("Failed to migrate enrichment verdicts", zap.Error(err))
		}
		common.Info("Database migrations completed")
		return
	}
	if err = checkForkMode(ctx, serverType); err != nil {
		common.Fatal("Fork mode check failed", zap.Error(err))
	}
	if err = checkEnrichmentVerdicts(ctx, serverType); err != nil {
		common.Fatal("Enrichment verdict check failed", zap.Error(err))
	}

	err = checkDatabaseVersion(ctx)
	if err != nil {
		common.Fatal("Database has a newer version", zap.Error(err))
	}

	// The abstain commands need the database and object storage only: no doc
	// engine, Kvrocks or message queue.
	if serverType == common.ServerTypeForkAbstain {
		code := runForkAbstain(ctx, arguments)
		common.SyncAudit()
		os.Exit(code)
	}
	if serverType == common.ServerTypeRepairLinkedFiles {
		code := runRepairLinkedFiles(ctx, arguments, os.Stderr)
		common.SyncAudit()
		os.Exit(code)
	}

	// Initialize doc engine
	err = engine.InitDocEngine(ctx)
	if err != nil {
		common.Fatal("Failed to initialize doc engine", zap.Error(err))
	}
	defer engine.Close()

	// Initialize Kvrocks cache
	err = kvrocks.Init(ctx)
	if err != nil {
		common.Fatal("Failed to initialize Kvrocks", zap.Error(err))
	}
	defer kvrocks.Close()

	err = storage.Init(ctx)
	if err != nil {
		common.Error("Failed to initialize storage factory", err)
	}
	defer storage.CloseStorage()

	err = engine.InitMessageQueue()
	if err != nil {
		common.Fatal("Failed to initialize message queue engine", zap.Error(err))
	}
	// Document lifecycle events (delete, parse clear, enable/disable) publish
	// through the process-wide knowledge_compile publisher. It is installed once
	// here, on the initialized database and queue, for every process that
	// changes documents; the ingestor then replaces it with its provisioned
	// scheduler (knowledge_compile.Provision).
	knowledge_compile.InitializePublisher(dao.DB, engine.GetMessageQueueEngine())

	err = server.InitVariables(kvrocks.Get())
	if err != nil {
		common.Warn("Failed to initialize server variables from Redis, using defaults", zap.String("error", err.Error()))
	}

	// Billing owns the plan catalogue and the points/quota state machine.
	// It needs the database, cache and MQ to be ready, and only the API server
	// serves billing routes.
	if arguments.Mode != nil && *arguments.Mode == "api" {
		if err = billing.Init(ctx, server.GetConfig().GetBillingConfig()); err != nil {
			common.Fatal("Failed to initialize billing", zap.Error(err))
		}
		if err = billing.Start(ctx); err != nil {
			common.Fatal("Failed to start billing", zap.Error(err))
		}
	}

	err = server.StartServer(ctx, cancel, serverName, serverType)
	if err != nil {
		common.Error("Failed to start EE server", err)
		common.SyncAudit()
		os.Exit(1)
	}
	defer server.ShutdownServer(ctx)

	if arguments.Name == nil {
		arguments.Name = &serverName
	}

	switch serverType {
	case common.ServerTypeAPI:
		err = apipkg.Run(ctx, serverName, arguments)
		if err != nil {
			fmt.Printf("Failed to start API server: %v\n", err)
			common.SyncAudit()
			os.Exit(1)
		}
	case common.ServerTypeAdmin:
		err = admin.Run(ctx, serverName, arguments)
		if err != nil {
			fmt.Printf("Failed to start ADMIN server: %v\n", err)
			common.SyncAudit()
			os.Exit(1)
		}
	case common.ServerTypeIngestion:
		err = ingestorpkg.Run(ctx, cancel, serverName, arguments)
		if err != nil {
			fmt.Printf("Failed to start INGESTION worker: %v\n", err)
			common.SyncAudit()
			os.Exit(1)
		}
	case common.ServerTypeFileSyncer:
		err = syncerpkg.Run(ctx, cancel, serverName, arguments)
		if err != nil {
			fmt.Printf("Failed to start SYNCER: %v\n", err)
			common.SyncAudit()
			os.Exit(1)
		}
	default:
		fmt.Printf("Invalid server mode: %v\n", serverType)
		common.SyncAudit()
		os.Exit(1)
	}
}

func checkDatabaseVersion(ctx context.Context) error {
	if common.DevModeEnabled() {
		common.Warn("Development mode is enabled, skipping the database downgrade check",
			zap.String("env", common.EnvRAGFlowDevMode))
		return nil
	}

	databaseVersion, err := dao.GetDatabaseMigrationVersion(ctx, dao.DB)
	if err != nil {
		return fmt.Errorf("read database version marker: %w", err)
	}
	if databaseVersion == "" {
		return nil
	}

	codeVersion := common.GetRAGFlowVersion()
	older, comparableVersion := common.IsOlderReleaseThan(codeVersion, databaseVersion)
	if !comparableVersion {
		common.Warn("Cannot compare code version with database version, skipping the downgrade check",
			zap.String("code_version", codeVersion),
			zap.String("database_version", databaseVersion))
		return nil
	}
	if older {
		return fmt.Errorf("code version %s is older than database version %s: upgrade this deployment to %s or newer before starting",
			codeVersion, databaseVersion, databaseVersion)
	}

	common.Info("Database version check passed",
		zap.String("code_version", codeVersion),
		zap.String("database_version", databaseVersion))
	return nil
}
