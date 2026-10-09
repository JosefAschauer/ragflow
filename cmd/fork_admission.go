package main

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/ingestion/forkrun"
	ingestion "ragflow/internal/ingestion/service"
	"ragflow/internal/server/config"
	"ragflow/internal/service/document"
	"ragflow/internal/storage"
	"ragflow/internal/visioncanonical"

	"go.uber.org/zap"
)

// startForkAdmission starts the re-parse admission worker pool of the API mode
// (fork-admit.v1, rebase invariant L32) and installs forkrun.Admitters on it.
// When fork_sidecar.admit is not enabled it changes nothing: Admitters keeps
// its default, and every re-parse of a fork-profile document is refused by
// name. The syncer never calls it (it refuses those re-parses by design). stop
// restores the default, then ends the workers; it is called after the API
// server has shut down.
func startForkAdmission(cfg *config.Config) (stop func(), err error) {
	sidecar := cfg.GetForkSidecarConfig()
	if !sidecar.Admit.Enabled() {
		return func() {}, nil
	}
	if !sidecar.Enabled() {
		return nil, errors.New("fork admission: fork_sidecar.python and fork_sidecar.dir are required")
	}
	if sidecar.ChatModel != config.ForkChatModelStub && sidecar.ChatModel != config.ForkChatModelCloud {
		return nil, fmt.Errorf("fork admission: fork_sidecar.chat_model %q is neither stub nor cloud", sidecar.ChatModel)
	}
	manifest, err := os.ReadFile(filepath.Join(sidecar.Dir, "manifest.json"))
	if err != nil {
		return nil, fmt.Errorf("fork admission: read sidecar manifest: %w", err)
	}
	catalog, err := forkrun.LoadFactoryCatalog(sidecar.Dir, manifest)
	if err != nil {
		return nil, fmt.Errorf("fork admission: %w", err)
	}
	objects := storage.GetStorageFactory().GetStorage()
	if objects == nil || dao.DB == nil {
		return nil, errors.New("fork admission: object storage and the database are required")
	}
	pool, err := visioncanonical.NewAdmitPool(forkAdmitPoolConfig(sidecar))
	if err != nil {
		return nil, fmt.Errorf("fork admission: %w", err)
	}
	pool.Start()
	admissions := forkAdmissions(sidecar, pool, objects, ingestion.NewForkModels(catalog))
	forkrun.Admitters = func() (*forkrun.Admissions, error) { return admissions, nil }
	common.Info("fork re-parse admission served", zap.Int("workers", sidecar.Admit.Workers))
	return func() {
		forkrun.Admitters = func() (*forkrun.Admissions, error) { return nil, forkrun.ErrAdmissionNotConfigured }
		pool.Stop()
	}, nil
}

// forkAdmitPoolConfig is the admission pool's worker configuration: the
// sidecar's interpreter and directory, the fork_sidecar.admit bounds, and the
// query pool's lifetimes. NewAdmitPool sets the contract and the answer check.
func forkAdmitPoolConfig(sidecar config.ForkSidecarConfig) worker.Config {
	return worker.Config{
		Executable:        sidecar.Python,
		Args:              []string{"-B", filepath.Join(sidecar.Dir, "canonical_admit.py")},
		Env:               sidecar.Env,
		Dir:               sidecar.Dir,
		Workers:           sidecar.Admit.Workers,
		Queue:             sidecar.Admit.Queue,
		StartupBudget:     sidecar.Admit.StartupBudget,
		MaxRSSBytes:       sidecar.Admit.MaxRSSBytes,
		RSSInterval:       forkWorkerRSSInterval,
		StopGrace:         forkWorkerStopGrace,
		RestartBackoff:    forkWorkerRestartBackoff,
		MaxRestartBackoff: forkWorkerMaxRestartBackoff,
	}
}

// forkAdmissions is what a re-parse request admits with: the pool (one
// frame's call bounded by fork_sidecar.admit.timeout), the fork's records, the
// source objects at the address the run reads, the run's model resolution and
// chat mode.
func forkAdmissions(sidecar config.ForkSidecarConfig, pool visioncanonical.AdmitCaller, objects storage.Storage, models forkrun.Models) *forkrun.Admissions {
	return &forkrun.Admissions{
		Admitter:      forkrun.PoolAdmitter{Pool: pool, Timeout: sidecar.Admit.Timeout},
		Store:         forkrun.SQLStore{DB: dao.DB},
		Objects:       objects,
		SourceAddress: document.NewDocumentService().GetDocumentStorageAddress,
		Models:        models,
		ChatMode:      sidecar.ChatModel,
		ChatStubURL:   sidecar.ChatStubURL,
	}
}
