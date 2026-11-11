package main

import (
	"context"
	"fmt"
	"io"
	"os"
	"strings"

	"ragflow/internal/dao"
	"ragflow/internal/forkeval/abstain"
	"ragflow/internal/server"
	"ragflow/internal/server/bootstrap"
	"ragflow/internal/storage"
)

// reportArgsError prints a command-line parse error: one stderr line
// "fork-abstain: args: <detail>" when the command line names --fork-abstain
// (in any flag form, before a "--" terminator; parsing may fail before the
// flag is read), else the server's "Failed to parse arguments" line on stdout.
func reportArgsError(stdout, stderr io.Writer, argv []string, err error) {
	if len(argv) > 0 {
		for _, arg := range argv[1:] {
			if arg == "--" {
				break
			}
			name, _, _ := strings.Cut(strings.TrimPrefix(strings.TrimPrefix(arg, "-"), "-"), "=")
			if strings.HasPrefix(arg, "-") && name == "fork-abstain" {
				fmt.Fprintf(stderr, "fork-abstain: args: %v\n", err)
				return
			}
		}
	}
	fmt.Fprintf(stdout, "Failed to parse arguments: %v\n", err)
}

// runForkAbstain runs --fork-abstain=export or =ab after the database is open
// (wp9_u11_design.md §3.2): object storage, then the command. It returns the
// exit code; a configuration failure is one "fork-abstain: config:" line.
func runForkAbstain(ctx context.Context, args *bootstrap.ServerArgs) int {
	configFailure := func(err error) int {
		fmt.Fprintf(os.Stderr, "fork-abstain: config: %v\n", err)
		return 1
	}
	if err := storage.Init(ctx); err != nil {
		return configFailure(fmt.Errorf("object storage: %w", err))
	}
	defer storage.CloseStorage()
	cfg := server.GetConfig()
	commands, err := abstain.NewCommands(cfg.GetForkSidecarConfig(), cfg.GetQdrantConfig().Endpoint(), dao.DB,
		storage.GetStorageFactory().GetStorage())
	if err != nil {
		return configFailure(err)
	}
	if *args.ForkAbstain == "export" {
		return commands.Export(ctx, *args.Dataset, args.DocID)
	}
	return commands.AB(ctx, *args.Dataset, *args.Model, *args.Language)
}
