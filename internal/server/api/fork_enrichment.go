package api

import (
	"errors"
	"path/filepath"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/server/config"
	"ragflow/internal/service"
	"ragflow/internal/service/document"
	"ragflow/internal/storage"
	"ragflow/internal/visioncanonical"
)

// startForkEnrichmentBackfill installs forkrun.EnrichmentBackfills for the API
// mode's document PATCH (TriggerEnrichmentBackfill): plan mode as a child
// process per backfill (the parse's own plan call), the run's store and the
// task publisher. Without fork_sidecar.python and dir it changes nothing and a
// backfill decision is logged as not configured. stop restores the default.
func startForkEnrichmentBackfill(cfg *config.Config) (stop func(), err error) {
	sidecar := cfg.GetForkSidecarConfig()
	if !sidecar.Enabled() {
		return func() {}, nil
	}
	objects := storage.GetStorageFactory().GetStorage()
	if objects == nil || dao.DB == nil {
		return nil, errors.New("fork enrichment backfill: object storage and the database are required")
	}
	backfill := &forkrun.EnrichmentBackfill{
		Planner: &forkrun.ProcessSidecar{Command: visioncanonical.Command{Executable: sidecar.Python,
			Args: []string{"-B", filepath.Join(sidecar.Dir, "canonical.py")}, Env: sidecar.Env, Dir: sidecar.Dir},
			Limits: forkrun.ProcessLimits()},
		Store: forkrun.SQLStore{DB: dao.DB, Objects: objects, SourceAddress: document.NewDocumentService().GetDocumentStorageAddress},
		Rows:  forkrun.EnrichmentRows{DB: dao.DB}, Publisher: service.NewMessageQueueTaskPublisher(), Owner: "api:" + common.GenerateUUID(),
	}
	forkrun.EnrichmentBackfills = func() (forkrun.EnrichmentBackfiller, error) { return backfill, nil }
	return func() {
		forkrun.EnrichmentBackfills = func() (forkrun.EnrichmentBackfiller, error) { return nil, forkrun.ErrEnrichmentBackfillNotConfigured }
	}, nil
}
