package main

import (
	"context"
	"fmt"
	"os"

	"ragflow/internal/dao"
	"ragflow/internal/forkeval/abstain"
	"ragflow/internal/server"
	"ragflow/internal/server/bootstrap"
	"ragflow/internal/storage"
)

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
