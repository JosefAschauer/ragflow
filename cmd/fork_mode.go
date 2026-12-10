package main

import (
	"context"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity/models"
	"ragflow/internal/forkmode"
	"ragflow/internal/server"
)

// initForkMode decides the process's fork mode from the effective document
// engine (DOC_ENGINE over service_conf doc_engine), before the database opens,
// and installs the jina runtime endpoint allow-list
// (fork_sidecar.embedding_runtime_endpoints) for the HuggingFace driver.
func initForkMode() {
	forkmode.Init(server.GetConfig().DocEngineType())
	models.SetRuntimeEndpoints(server.GetConfig().GetForkSidecarConfig().EmbeddingRuntimeEndpoints)
}

// checkForkMode runs the fork-mode startup check (dao.CheckForkProfiles) in
// the processes that serve upstream paths over fork tables: api, ingestor,
// admin, syncer, chatter, and the standalone process that runs them all. Like
// every mode, the standalone process runs it after its migration.
func checkForkMode(ctx context.Context, serverType common.ServerType) error {
	switch serverType {
	case common.ServerTypeAPI, common.ServerTypeIngestion, common.ServerTypeAdmin, common.ServerTypeFileSyncer,
		common.ServerTypeChatter, common.ServerTypeStandalone:
		return dao.CheckForkProfiles(ctx, dao.DB, server.GetConfig().DocEngineType())
	}
	return nil
}
