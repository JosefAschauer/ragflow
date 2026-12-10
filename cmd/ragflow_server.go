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
	"fmt"
	"io"
	_ "net/http/pprof"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/alecthomas/kingpin/v2"
	"github.com/gin-gonic/gin"
	"go.uber.org/zap"

	"ragflow/internal/admin"
	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/kvrocks"
	"ragflow/internal/entity/models"
	"ragflow/internal/forkmode"
	"ragflow/internal/ingestion/ingestor"
	"ragflow/internal/ingestion/knowledge_compile"
	_ "ragflow/internal/ingestion/wire"
	"ragflow/internal/migration"
	"ragflow/internal/server"
	apipkg "ragflow/internal/server/api"
	"ragflow/internal/server/bootstrap"
	chatterpkg "ragflow/internal/server/chatter"
	"ragflow/internal/server/config"
	"ragflow/internal/server/deepdoc"
	deepdocpkg "ragflow/internal/server/deepdoc"
	"ragflow/internal/server/desktop"
	"ragflow/internal/server/local"
	"ragflow/internal/service/billing"
	"ragflow/internal/storage"
	"ragflow/internal/syncer"
	"ragflow/internal/utility"
)

func isStandaloneDeepDocServer(serverType common.ServerType) bool {
	return serverType == common.ServerTypeDeepDocCPU || serverType == common.ServerTypeDeepDocGPU || serverType == common.ServerTypeDeepDocAscend
}

// parseArgsFrom parses argv (argv[0] is the program name, mirroring os.Args)
// into a bootstrap.ServerArgs using kingpin. An omitted port or log level
// leaves its field nil so configuration and environment values can take effect.
func parseArgsFrom(argv []string) (*bootstrap.ServerArgs, error) {

	args := &bootstrap.ServerArgs{}
	app := kingpin.New("ragflow_server", "RAGFlow server")

	args.ConfigPath = app.Flag("config", "Config path").Short('f').String()
	args.DataDir = app.Flag("data-dir", "Data directory for the in-process backends (desktop build only)").String()
	args.UI = app.Flag("ui", "Serve the bundled web UI on a loopback port (desktop build only)").Bool()
	args.UIReadyFile = app.Flag("ui-ready-file", "Where to publish the UI URL for the window shell (desktop build only)").String()
	args.DeepdocDevice = app.Flag("deepdoc-device", "DeepDoc inference device").String()
	args.EnablePProf = app.Flag("profile", "Enable pprof profiling").Bool()
	var logLevelSet, portSet bool
	args.LogLevel = app.Flag("log-level", "Log level").IsSetByUser(&logLevelSet).String()
	args.Port = app.Flag("port", "HTTP port (API by default, admin with --admin)").IsSetByUser(&portSet).Int()
	allowNewerDatabase := app.Flag("not-check-database", "Start against a newer metadata database").Hidden().Bool()
	validateFlags := registerEEFlags(app, args)
	// The lab's standalone commands (--fork-abstain, --repair-linked-files) and
	// their flags; a string flag the command line does not name stays nil.
	var forkAbstainSet, reportSet, datasetSet, docIDSet, modelSet, languageSet bool
	forkAbstain := app.Flag("fork-abstain", "Run a fork abstain command (export | ab) and exit").IsSetByUser(&forkAbstainSet).String()
	repairLinkedFiles := app.Flag("repair-linked-files", "Report (or with --apply repair) linked dataset files and exit").Bool()
	repairApply := app.Flag("apply", "Write the linked-file repair plan").Bool()
	repairReport := app.Flag("report", "File the linked-file repair report is written to").IsSetByUser(&reportSet).String()
	dataset := app.Flag("dataset", "Dataset id(s) of a standalone command").IsSetByUser(&datasetSet).String()
	docID := app.Flag("doc-id", "Document id of --fork-abstain=export").IsSetByUser(&docIDSet).String()
	model := app.Flag("model", "IMAGE2TEXT model of --fork-abstain=ab").IsSetByUser(&modelSet).String()
	language := app.Flag("language", "Answer language of --fork-abstain=ab").IsSetByUser(&languageSet).String()

	modes := []string{"admin", "api", "ingestor", "syncer", "chatter", "migrate"}
	modeFlags := make([]*bool, len(modes))
	for i, mode := range modes {
		modeFlags[i] = app.Flag(mode, fmt.Sprintf("Enable %s mode", mode)).Bool()
	}

	// kingpin owns --help itself, so registering another "help" flag above would
	// fail with "duplicate long flag --help". Handle -h/--help and -v/--version
	// ourselves: keep them out of app.Parse, and return early so no server-only
	// validation runs. Also return parse errors instead of letting MustParse
	// os.Exit (which kills the test binary and hides the failing case).
	help, version := false, false
	rest := make([]string, 0, len(argv))
	if len(argv) > 0 {
		rest = append(rest, argv[0])
	}
	for _, arg := range argv[1:] {
		switch arg {
		case "-h", "--help":
			help = true
		case "-v", "--version":
			version = true
		default:
			rest = append(rest, arg)
		}
	}
	args.HelpFlag = &help
	args.VersionFlag = &version

	if _, err := app.Parse(rest[1:]); err != nil {
		return nil, err
	}
	args.AllowNewerDatabase = *allowNewerDatabase
	// The lab's standalone commands are checked before the help return: a
	// command's --help prints that command's usage (printHelpTo by Mode).
	modeSet := false
	for _, enabled := range modeFlags {
		modeSet = modeSet || *enabled
	}
	for _, flag := range []struct {
		set    bool
		value  *string
		target **string
	}{
		{forkAbstainSet, forkAbstain, &args.ForkAbstain}, {datasetSet, dataset, &args.Dataset},
		{docIDSet, docID, &args.DocID}, {modelSet, model, &args.Model}, {languageSet, language, &args.Language},
	} {
		if flag.set {
			*flag.target = flag.value
		}
	}
	args.RepairLinkedFiles = *repairLinkedFiles
	args.RepairApply = *repairApply
	args.RepairReport = *repairReport
	if err := repairLinkedFilesArgs(args, modeSet, reportSet, help); err != nil {
		return nil, err
	}
	if err := forkAbstainArgs(args, modeSet, help); err != nil {
		return nil, err
	}
	if help || version {
		return args, nil
	}

	for i, enabled := range modeFlags {
		if !*enabled {
			continue
		}
		if args.Mode != nil {
			return nil, fmt.Errorf("only one mode flag may be specified: --%s and --%s", *args.Mode, modes[i])
		}
		args.Mode = &modes[i]
	}

	args.InitSuperUser = args.InitSuperUser || (args.Mode != nil && *args.Mode == "admin")
	if err := validateFlags(); err != nil {
		return nil, err
	}

	if logLevelSet {
		switch *args.LogLevel {
		case "debug", "info", "warn", "error":
		default:
			return nil, fmt.Errorf("invalid --log-level %s: must be debug, info, warn, or error", *args.LogLevel)
		}
	} else {
		args.LogLevel = nil
	}
	if portSet {
		if *args.Port < config.MinPort || *args.Port > config.MaxPort {
			return nil, fmt.Errorf("invalid --port %d: must be in [%d, %d]", *args.Port, config.MinPort, config.MaxPort)
		}
	} else {
		args.Port = nil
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

func printHelp(args *bootstrap.ServerArgs) {
	printHelpTo(os.Stderr, args)
}

// printHelpTo writes the usage: a lab standalone command's own usage when the
// command line names it, else the server's usage.
func printHelpTo(w io.Writer, args *bootstrap.ServerArgs) {
	switch {
	case args.Mode != nil && *args.Mode == "fork-abstain" && *args.ForkAbstain == "export":
		fmt.Fprintf(w, "Usage: %s --fork-abstain=export --dataset <id> [--doc-id <id>] [OPTIONS]\n\n", os.Args[0])
		fmt.Fprintf(w, "Export the abstain-grouping candidates of a fork dataset's DONE documents into its abstain-gold file\n")
		fmt.Fprintf(w, "(fork_sidecar.eval_store) for human labelling, keeping the labels of unchanged candidates.\n\n")
		fmt.Fprintf(w, "Options:\n")
		fmt.Fprintf(w, "  --dataset string\tDataset (knowledge base) id (required)\n")
		fmt.Fprintf(w, "  --doc-id string\tExport this document only (default: every DONE document)\n")
		fmt.Fprintf(w, "  -f --config string\tPath to config file\n")
		fmt.Fprintf(w, "  --log-level string\tLog level: debug, info, warn, error (default: warn)\n")
		fmt.Fprintf(w, "  -h, --help     \t\tShow this help message and exit\n")
	case args.Mode != nil && *args.Mode == "fork-abstain":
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
	case args.Mode != nil && *args.Mode == "repair-linked-files":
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
	default:
		fmt.Fprintf(w, "Usage: %s [OPTIONS]\n\n", os.Args[0])
		fmt.Fprintln(w, "RAGFlow Server - runs admin, API, ingestor, syncer and chatter in one process by default.")
		fmt.Fprintln(w, "Default startup runs database migrations and initializes the superuser automatically.")
		fmt.Fprintln(w, "Default ports: admin 9381, API 9380.")
		fmt.Fprintln(w)
		fmt.Fprintln(w, "Select at most one mode:")
		fmt.Fprintln(w, "  --admin            \tRun only the admin server and initialize the superuser")
		fmt.Fprintln(w, "  --api              \tRun only the API server")
		fmt.Fprintln(w, "  --ingestor         \tRun only the ingestion worker")
		fmt.Fprintln(w, "  --syncer           \tRun only the file syncer")
		fmt.Fprintln(w, "  --chatter          \tRun only the chat-channel service")
		fmt.Fprintln(w, "  --migrate          \tRun database migrations and exit")
		fmt.Fprintln(w, "  --fork-abstain export|ab\tExport abstain candidates or run the abstain A/B of a fork dataset, then exit")
		fmt.Fprintln(w, "  --repair-linked-files\tReport (or with --apply repair) linked dataset files, then exit")
		fmt.Fprintln(w, "Run --migrate before starting individual services.")
		fmt.Fprintln(w)
		fmt.Fprintln(w, "  -f, --config string\tPath to configuration file")
		fmt.Fprintln(w, "  --data-dir string  \tData directory for in-process backends (desktop build only)")
		fmt.Fprintln(w, "  --ui               \tServe the bundled web UI on a loopback port (desktop build only)")
		fmt.Fprintln(w, "  --ui-ready-file string\tPublish the UI URL to this file for the window shell")
		fmt.Fprintln(w, "  -v, --version      \tPrint version information and exit")
		fmt.Fprintln(w, "  --log-level string \tLog level: debug, info, warn, error (default: warn)")
		fmt.Fprintln(w, "  --port int         \tHTTP port: API by default, admin with --admin (1-65535)")
		fmt.Fprintln(w, "  --profile          \tEnable pprof server")
		fmt.Fprintln(w, "  -h, --help         \tShow this help message and exit")
		fmt.Fprintf(w, "Run '%s --fork-abstain=export --help' or '--fork-abstain=ab --help' for the abstain commands.\n", os.Args[0])
		fmt.Fprintf(w, "Run '%s --repair-linked-files --help' for the linked-file repair command.\n", os.Args[0])
		printEEHelp()
	}
}

func main() {
	ctx, cancel := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM, syscall.SIGQUIT)
	defer cancel()

	arguments, err := parseArgsFrom(os.Args)
	if err != nil {
		reportArgsError(os.Stdout, os.Stderr, os.Args, err)
		os.Exit(1)
	}

	if *arguments.HelpFlag {
		printHelp(arguments)
		return
	}

	if *arguments.VersionFlag {
		fmt.Printf("RAGFlow version: %s\n", common.GetRAGFlowVersion())
		return
	}

	// What the build tag changes: the desktop build boots its in-process
	// backends here, before the configuration is read, and stops them on the way
	// out. The server build starts none, so its stop function does nothing.
	stopBackends, err := desktop.StartDesktopBackends(ctx, arguments)
	if err != nil {
		fmt.Fprintf(os.Stderr, "Failed to start the desktop backends: %v\n", err)
		os.Exit(1)
	}
	defer stopBackends()

	// --ui (desktop build) serves the bundled frontend once the servers report
	// ready: the UI proxies to them, so it must not listen before they do. Every
	// service calls the hook, and startUIServer is idempotent.
	onReady := arguments.Ready
	arguments.Ready = func() error {
		if onReady != nil {
			if err := onReady(); err != nil {
				return err
			}
		}
		return desktop.StartUIServer(ctx, arguments)
	}

	if err = runServer(ctx, cancel, arguments); err != nil {
		fmt.Fprintf(os.Stderr, "Failed to start RAGFlow: %v\n", err)
		os.Exit(1)
	}
}

// applyServerPort applies --port to the HTTP port of the serving mode and
// resolves the final server name. api and admin embed their resolved HTTP port
// in the name: the --port value when set, otherwise the configured port.
// Standalone keeps serverName; its per-service names come from
// startStandaloneService.
func applyServerPort(cfg *config.Config, serverType common.ServerType, arguments *bootstrap.ServerArgs, serverName string) (string, error) {
	if arguments.Port != nil {
		if serverType == common.ServerTypeStandalone || serverType == common.ServerTypeAPI {
			if err := cfg.SetAPIServerHTTPPort(*arguments.Port); err != nil {
				return "", err
			}
		}
		if serverType == common.ServerTypeStandalone || serverType == common.ServerTypeAdmin {
			if err := cfg.SetAdminHTTPPort(*arguments.Port); err != nil {
				return "", err
			}
		}
	}
	if serverType == common.ServerTypeStandalone {
		return serverName, nil
	}

	var port int
	switch serverType {
	case common.ServerTypeAPI:
		port = cfg.GetAPIServerConfig().HTTPPort
	case common.ServerTypeAdmin:
		port = cfg.GetAdminServerConfig().HTTPPort
	}
	arguments.Name = cfg.GetServerName(*arguments.Mode)
	name, err := bootstrap.ResolveServerName(*arguments.Mode, arguments.Name, port)
	if err != nil {
		return "", err
	}
	arguments.Name = &name
	return name, nil
}

func runServer(ctx context.Context, _ context.CancelFunc, arguments *bootstrap.ServerArgs) error {
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()

	serverType := common.ServerTypeStandalone
	serverName := "ragflow_standalone"
	if arguments.Mode != nil {
		serverType = bootstrap.GetServerType(arguments)
		serverName = bootstrap.TempServerName(serverType, arguments.Name)
	}

	// Init local variables
	server.InitLocalVariables()

	// Init logger from arguments
	logLevel := bootstrap.GetLogLevel(arguments)
	if common.LogLevelHigherThanInfo(logLevel) {
		logLevel = "info"
	}
	common.InitLogger(logLevel, common.FileOutput{}, serverName)
	defer common.SyncLog()

	var configPath string
	if arguments.ConfigPath != nil {
		configPath = *arguments.ConfigPath
	}

	// Read config file
	if err := server.Init(configPath); err != nil {
		return fmt.Errorf("initialize configuration: %w", err)
	}

	// Set log level according to config file
	globalConfig := server.GetConfig()
	// The desktop build started its own cache, queue and object store; repoint
	// the parsed configuration at them before anything dials out. A no-op in
	// the server build.
	bootstrap.ApplyConfigOverrides(globalConfig)
	resolvedLogLevel, err := globalConfig.ResolveLogLevel(arguments.LogLevel)
	if err != nil {
		return err
	}
	globalConfig.SetLogLevel(resolvedLogLevel)

	serverName, err = applyServerPort(globalConfig, serverType, arguments, serverName)
	if err != nil {
		return err
	}
	server.SetServerName(serverName)
	bootstrap.SetLogger(serverName, resolvedLogLevel)
	onReady := arguments.Ready
	arguments.Ready = func() error {
		if err := common.SetLogLevel(resolvedLogLevel); err != nil {
			return fmt.Errorf("set runtime log level: %w", err)
		}
		if onReady != nil {
			return onReady()
		}
		return nil
	}
	if globalConfig.GetMode() == "debug" {
		gin.SetMode(gin.DebugMode)
	} else {
		gin.SetMode(gin.ReleaseMode)
	}
	local.InitAdminStatus()
	auditConfig := globalConfig.GetAuditConfig()
	if err = common.InitAudit(auditConfig.Type, auditConfig.GetFileOutput(), serverName); err != nil {
		return fmt.Errorf("initialize audit logger: %w", err)
	}
	defer common.SyncAudit()
	if *arguments.EnablePProf {
		if err = bootstrap.StartPProf(); err != nil {
			common.Error("pprof server failed", err)
			return err
		}
	}
	if isStandaloneDeepDocServer(serverType) {
		return deepdoc.StartServer(ctx, serverName, arguments)
	}

	common.Info("Starting RAGFlow", zap.String("server", serverName))
	// Keep the full configuration dump tied to the operator's chosen verbosity.
	if !common.LogLevelHigherThanInfo(resolvedLogLevel) {
		server.PrintAll()
	}
	defer func() {
		if dao.DB == nil {
			return
		}
		db, err := dao.DB.DB()
		if err != nil {
			common.Error("Failed to get database for shutdown", err)
			return
		}
		if err := db.Close(); err != nil {
			common.Error("Failed to close database", err)
		}
	}()

	initForkMode()
	// Under fork mode the processes run as separate modes: the standalone
	// process is refused.
	if serverType == common.ServerTypeStandalone && forkmode.Enabled() {
		return errors.New("fork mode is on: start each mode (--migrate, --admin, --api, --ingestor, --syncer, --chatter) as its own process")
	}
	if err = dao.InitDB(); err != nil {
		return fmt.Errorf("initialize database: %w", err)
	}
	allowNewerDatabase := serverType != common.ServerTypeMigrate && arguments.AllowNewerDatabase
	needsMigration, err := migration.NeedsMigration(ctx, dao.DB, allowNewerDatabase)
	if err != nil {
		return err
	}
	requireMigration := serverType == common.ServerTypeStandalone || serverType == common.ServerTypeMigrate
	// --migrate runs Migrate on every call: the lab's migrate hook is
	// idempotent and versionless. A pending lab step (the fork settings
	// backfill, the vision_generation columns, the enrichment verdicts) makes
	// NeedsMigration true, so every other mode refuses here, once.
	if needsMigration || serverType == common.ServerTypeMigrate {
		if !requireMigration {
			return errors.New("database migration required. Run ragflow_server --migrate before starting")
		}
		err = migration.Migrate(ctx, dao.DB)
		if err != nil {
			return err
		}
		common.Info("Database migrations completed")
	}
	if serverType == common.ServerTypeMigrate {
		return nil
	}
	if err = checkForkMode(ctx, serverType); err != nil {
		return fmt.Errorf("fork mode check: %w", err)
	}
	if err = models.InitProviderManager(filepath.Join(utility.ConfDir(), "models")); err != nil {
		return fmt.Errorf("load model providers: %w", err)
	}
	// The lab's standalone commands need the database, the model providers and
	// object storage only: no doc engine, Kvrocks or message queue. Each keeps
	// its own exit code (repair returns 2 on a failed entry).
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
	if err = engine.InitDocEngine(ctx); err != nil {
		return fmt.Errorf("initialize doc engine: %w", err)
	}
	defer func() {
		if err := engine.Close(); err != nil {
			common.Error("Failed to close doc engine", err)
		}
	}()
	if err = kvrocks.Init(ctx); err != nil {
		return fmt.Errorf("initialize Kvrocks: %w", err)
	}
	defer kvrocks.Close()
	if err = storage.Init(ctx); err != nil {
		return fmt.Errorf("initialize storage: %w", err)
	}
	defer storage.CloseStorage()
	if err = engine.InitMessageQueue(); err != nil {
		return fmt.Errorf("initialize message queue: %w", err)
	}
	// Document lifecycle events (delete, parse clear, enable/disable) publish
	// through the process-wide knowledge_compile publisher. It is installed once
	// here, on the initialized database and queue, for every process that
	// changes documents; the ingestor then replaces it with its provisioned
	// scheduler (knowledge_compile.Provision).
	knowledge_compile.InitializePublisher(dao.DB, engine.GetMessageQueueEngine())
	if closer, ok := engine.GetMessageQueueEngine().(io.Closer); ok {
		defer func() {
			if err := closer.Close(); err != nil {
				common.Error("Failed to close message queue", err)
			}
		}()
	}
	if err = server.InitVariables(kvrocks.Get()); err != nil {
		common.Warn("Failed to initialize server variables from Redis, using defaults", zap.Error(err))
	}

	needTokenizer := serverType == common.ServerTypeStandalone || serverType == common.ServerTypeAPI || serverType == common.ServerTypeIngestion
	if needTokenizer {
		if err = billing.Init(ctx, globalConfig.GetBillingConfig()); err != nil {
			return fmt.Errorf("initialize billing: %w", err)
		}
	}
	if serverType == common.ServerTypeStandalone || serverType == common.ServerTypeAPI {
		if err = billing.Start(ctx); err != nil {
			return fmt.Errorf("start billing: %w", err)
		}
	}

	if err = server.StartServer(ctx, cancel, serverName, serverType); err != nil {
		return err
	}
	defer func() {
		shutdownCtx, shutdownCancel := context.WithTimeout(context.WithoutCancel(ctx), 30*time.Second)
		defer shutdownCancel()
		if err := server.ShutdownServer(shutdownCtx); err != nil {
			common.Error("Failed to stop server services", err)
		}
	}()
	defer cancel()

	var services *bootstrap.AgentServices
	if needTokenizer {
		if err = deepdocpkg.RegisterNativeDeepDoc(arguments); err != nil {
			return fmt.Errorf("register in-process DeepDoc backend: %w", err)
		}
		closeTokenizer, err := bootstrap.InitializeAgentTokenizer()
		if err != nil {
			return err
		}
		defer closeTokenizer()
		bootstrap.SetIngestLog(serverName)
		defer common.SyncIngestLog()
		services = bootstrap.NewAgentServices()
	}
	// Stop and join service work before closing any process-wide resource.
	defer cancel()
	switch serverType {
	case common.ServerTypeStandalone:
		return standaloneRun(ctx, cancel, arguments, services)
	case common.ServerTypeAdmin:
		return admin.Run(ctx, serverType, serverName, arguments)
	case common.ServerTypeAPI:
		return apipkg.Run(ctx, serverName, arguments, services)
	case common.ServerTypeIngestion:
		return ingestor.Run(ctx, serverType, serverName, cancel, arguments, services)
	case common.ServerTypeFileSyncer:
		return syncer.Run(ctx, serverType, serverName, cancel, arguments)
	case common.ServerTypeChatter:
		return chatterpkg.Run(ctx, serverType, arguments)
	default:
		return fmt.Errorf("unsupported server mode %q", *arguments.Mode)
	}
}

func standaloneRun(ctx context.Context, cancel context.CancelFunc, arguments *bootstrap.ServerArgs, services *bootstrap.AgentServices) error {
	runCtx, failCause := context.WithCancelCause(ctx)
	fail := func(err error) {
		cancel()
		failCause(err)
	}
	defer fail(nil)

	var wg sync.WaitGroup

	for _, mode := range []string{"admin", "api", "ingestor", "syncer", "chatter"} {
		if runCtx.Err() != nil {
			break
		}
		if err := startStandaloneService(runCtx, fail, cancel, &wg, arguments, services, mode); err != nil {
			fail(err)
			break
		}
	}
	if runCtx.Err() == nil && arguments.Ready != nil {
		if err := arguments.Ready(); err != nil {
			fail(err)
		}
	}

	<-runCtx.Done()
	wg.Wait()

	cause := context.Cause(runCtx)
	if errors.Is(cause, context.Canceled) {
		return nil
	}
	return cause
}

func startStandaloneService(ctx context.Context, fail func(error), cancel context.CancelFunc, wg *sync.WaitGroup, arguments *bootstrap.ServerArgs, services *bootstrap.AgentServices, mode string) error {
	serviceArgs := *arguments
	serviceArgs.Mode = &mode
	serviceArgs.InitSuperUser = mode == "admin"

	globalConfig := server.GetConfig()

	var port int
	switch mode {
	case "admin":
		port = globalConfig.GetAdminServerConfig().HTTPPort
	case "api":
		port = globalConfig.GetAPIServerConfig().HTTPPort
	}
	name, err := bootstrap.ResolveServerName(mode, globalConfig.GetServerName(mode), port)
	if err != nil {
		return err
	}
	serviceArgs.Name = &name

	ready := make(chan struct{})
	serviceArgs.Ready = func() error { close(ready); return nil }

	wg.Add(1)
	go func() {
		defer wg.Done()
		var runErr error
		switch mode {
		case "admin":
			runErr = admin.Run(ctx, common.ServerTypeStandalone, "standalone_admin", &serviceArgs)
		case "api":
			runErr = apipkg.Run(ctx, "standalone_api", &serviceArgs, services)
		case "ingestor":
			runErr = ingestor.Run(ctx, common.ServerTypeStandalone, "standalone_ingestor", cancel, &serviceArgs, services)
		case "syncer":
			runErr = syncer.Run(ctx, common.ServerTypeStandalone, "standalone_syncer", cancel, &serviceArgs)
		case "chatter":
			runErr = chatterpkg.Run(ctx, common.ServerTypeStandalone, &serviceArgs)
		}
		if runErr != nil {
			if !(errors.Is(runErr, context.Canceled) && ctx.Err() != nil) {
				fail(fmt.Errorf("%s: %w", mode, runErr))
			}
		} else if ctx.Err() == nil {
			fail(fmt.Errorf("%s exited unexpectedly", mode))
		}
	}()

	timer := time.NewTimer(5 * time.Minute)
	defer timer.Stop()
	select {
	case <-ready:
		return nil
	case <-ctx.Done():
		return ctx.Err()
	case <-timer.C:
		return fmt.Errorf("%s startup timed out", mode)
	}
}
