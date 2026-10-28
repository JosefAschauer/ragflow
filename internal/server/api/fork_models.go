package api

import (
	"fmt"
	"os"
	"path/filepath"

	"ragflow/internal/dao"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/server/config"
	"ragflow/internal/service/dataset"
)

// wireForkModels gives the fork-profile settings routes the fork's model
// resolver (F-SET-4a): the query route's store and the sidecar's factory
// catalog, loaded whenever the fork profile and the sidecar are configured,
// independent of the query route. Without fork_sidecar.dir the routes refuse
// an embedding change by name.
func wireForkModels(cfg *config.Config, datasets *dataset.DatasetService) error {
	sidecar := cfg.GetForkSidecarConfig()
	if !datasets.ForkSettingsMode() || !sidecar.Enabled() {
		return nil
	}
	manifest, err := os.ReadFile(filepath.Join(sidecar.Dir, "manifest.json"))
	if err != nil {
		return fmt.Errorf("fork models: read sidecar manifest: %w", err)
	}
	catalog, err := forkrun.LoadFactoryCatalog(sidecar.Dir, manifest)
	if err != nil {
		return fmt.Errorf("fork models: %w", err)
	}
	datasets.SetForkModels(route.DBStore{DB: dao.DB}, catalog)
	return nil
}
