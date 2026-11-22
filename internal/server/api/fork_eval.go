package api

import (
	"context"
	"fmt"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/forkeval/jobs"
	"ragflow/internal/forkeval/store"
	"ragflow/internal/forkeval/symbols"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/handler"
	"ragflow/internal/permission"
	"ragflow/internal/pyvalue"
	"ragflow/internal/server/config"
	"ragflow/internal/service"

	"go.uber.org/zap"
)

// forkEvalDatasets reads a dataset row's tenant (route.Store's get_by_id).
type forkEvalDatasets struct{ rows route.Store }

func (d forkEvalDatasets) Dataset(ctx context.Context, id string) (string, bool, error) {
	kb, err := d.rows.KnowledgebaseByID(ctx, id)
	if err != nil || kb == nil {
		return "", false, err
	}
	return kb.TenantID, true, nil
}

// forkEvalKBs is symbols.KBReader over the fork profile's parser_config: a
// dataset without the profile reads as an empty parser_config, and a stored
// parser_config that cannot be parsed as a JSON object (ParserConfigs'
// RefuseProfile) fails with symbols.ErrConfigUnreadable.
type forkEvalKBs struct{ rows route.Store }

func (k forkEvalKBs) ParserConfig(ctx context.Context, id string) (*pyvalue.Dict, bool, error) {
	kb, err := k.rows.KnowledgebaseByID(ctx, id)
	if err != nil || kb == nil {
		return nil, false, err
	}
	if !kb.Profile {
		return pyvalue.NewDict(), true, nil
	}
	configs, err := route.ParserConfigs([]route.Knowledgebase{*kb})
	if code, refused := route.RefusalCode(err); refused && code == route.RefuseProfile {
		return nil, false, fmt.Errorf("%w: %w", symbols.ErrConfigUnreadable, err)
	}
	if err != nil {
		return nil, false, err
	}
	return configs[kb.ID], true, nil
}

// forkEvalDocMeta is symbols.DocMetaReader over the lab's flattened document
// metadata (the doc engine's ragflow_doc_meta_<tenant>).
type forkEvalDocMeta struct{ meta *service.MetadataService }

func (m forkEvalDocMeta) DomainValues(ctx context.Context, kbIDs []string) ([]string, error) {
	flat, err := m.meta.GetFlattedMetaByKBs(ctx, kbIDs)
	if err != nil {
		return nil, err
	}
	var out []string
	for value := range flat["domain"] {
		out = append(out, value)
	}
	return out, nil
}

// startForkEval builds the fork's evaluation routes (WP9 U9): the stores
// (fork_sidecar.eval_store; persisted runs still "running" become errors,
// D2), the job runner on the probe pool (fork_sidecar.probe, through gw), the
// lab permission checker and R9's chat service. Without the stores every
// route refuses by name; without the probe pool R2/R6 refuse. stop ends the
// jobs.
func startForkEval(sidecar config.ForkSidecarConfig, gw *forkGateway, chats *service.ChatSessionService) (*handler.ForkEvalHandler, func()) {
	rows := route.DBStore{DB: dao.DB}
	h := &handler.ForkEvalHandler{Permissions: permission.NewDatabaseChecker(dao.DB), Datasets: forkEvalDatasets{rows: rows},
		Feedback: chats}
	stop := func() {}
	if !sidecar.EvalStore.Enabled() {
		return h, stop
	}
	h.Store = store.New(sidecar.EvalStore, nil, nil)
	if n, err := h.Store.SweepInterrupted(); err != nil {
		common.Warn("fork eval: start-up sweep failed", zap.Error(err))
	} else if n > 0 {
		common.Info("fork eval: interrupted runs marked", zap.Int("runs", n))
	}
	kbs, meta := forkEvalKBs{rows: rows}, forkEvalDocMeta{meta: service.NewMetadataService()}
	h.Detect = func(ctx context.Context, kbIDs []string, known []string) ([]string, error) {
		return symbols.Detect(ctx, kbIDs, known, kbs, meta)
	}
	if gw == nil || gw.probe == nil {
		return h, stop
	}
	probe := sidecar.Probe
	runner := jobs.New(jobs.Config{Workers: probe.Workers, CallTimeout: probe.Timeout, StartupBudget: probe.StartupBudget,
		CoverageTopK: probe.CoverageTopK, CoverageMaxQueries: probe.CoverageMaxQueries,
		CoverageCoveredRank: probe.CoverageCoveredRank, EvalTopK: probe.EvalTopK},
		jobs.Deps{Retriever: gw.probe.shell, Probe: gw.probe.client, Maps: gw.probe.maps, Store: h.Store,
			Domains: jobs.DomainDetector(h.Detect), Now: time.Now})
	h.Jobs = runner
	h.Maps = gw.probe.maps
	return h, runner.Stop
}
