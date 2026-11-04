package api

import (
	"context"
	"errors"
	"fmt"
	"path/filepath"
	"strconv"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkanswer"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/server/config"

	"go.uber.org/zap"
)

// startForkAnswer starts the answer worker pool of the API mode
// (fork-answer.v1, vision_sidecar/ANSWER.md) on the fork retrieval's read
// gateway. When fork_sidecar.answer is not enabled it starts nothing and
// answers a nil service: chats over fork-profile datasets stay refused by
// name. Otherwise the service carries the pool's Answerer, the gateway's
// registry and the turn bounds for ChatSessionService.SetForkAnswer. stop
// ends the workers; it is called after the API server has shut down and
// before the gateway stops.
func startForkAnswer(cfg *config.Config, gw *forkGateway) (answer *forkanswer.Service, stop func(), err error) {
	sidecar := cfg.GetForkSidecarConfig()
	if !sidecar.Answer.Enabled() {
		return nil, func() {}, nil
	}
	if !sidecar.Enabled() {
		return nil, nil, errors.New("fork answer: fork_sidecar.python and fork_sidecar.dir are required")
	}
	if gw == nil {
		return nil, nil, errors.New("fork answer: the fork retrieval's gateway is required (fork_sidecar.query workers)")
	}
	mysql := cfg.GetMySQLConfig()
	if mysql.Host == "" || mysql.Port < 1 || mysql.Port > 65535 || mysql.DatabaseName == "" {
		return nil, nil, errors.New("fork answer: the mysql host, port and name are required")
	}
	poolCfg, start := forkAnswerPoolConfig(sidecar, mysql, gw.port)
	pool, err := forkanswer.NewPool(poolCfg, start)
	if err != nil {
		return nil, nil, fmt.Errorf("fork answer: %w", err)
	}
	pool.Start()
	common.Info("fork answer workers started", zap.Int("workers", sidecar.Answer.Workers), zap.Int("gateway_port", gw.port))
	tenantDefaults := func(ctx context.Context, tenantID string) (*entity.UserTenant, error) {
		return dao.TenantDefaultModels(ctx, dao.DB, tenantID)
	}
	return &forkanswer.Service{Answerer: forkanswer.PoolAnswerer{Pool: pool}, Delegations: gw.registry,
		TenantDefaults: tenantDefaults, Timeout: sidecar.Answer.Timeout, DrainTimeout: sidecar.Answer.DrainTimeout}, pool.Stop, nil
}

// forkAnswerPoolConfig is the answer pool's worker configuration and start
// frame: the sidecar's interpreter and directory, the fork_sidecar.answer
// bounds, the query pool's lifetimes; the gateway first in the allow list,
// then answer.endpoints; the lab database as answer.db_user.
func forkAnswerPoolConfig(sidecar config.ForkSidecarConfig, mysql config.MySQLConfig, gatewayPort int) (worker.Config, forkanswer.Start) {
	answer := sidecar.Answer
	allow := []worker.Endpoint{{Host: "127.0.0.1", Port: gatewayPort}}
	for _, e := range answer.Endpoints {
		allow = append(allow, worker.Endpoint{Host: e.Host, Port: e.Port})
	}
	start := forkanswer.Start{GatewayURL: "http://127.0.0.1:" + strconv.Itoa(gatewayPort), Allow: allow,
		Qdrant: worker.QdrantSettings(sidecar.QdrantTextSparse),
		Database: forkanswer.Database{Host: mysql.Host, Port: mysql.Port, Name: mysql.DatabaseName, User: answer.DBUser,
			MaxConnections: answer.DBMaxConnections}}
	return worker.Config{
		Executable:        sidecar.Python,
		Args:              []string{"-B", filepath.Join(sidecar.Dir, "canonical_answer.py")},
		Env:               sidecar.Env,
		Dir:               sidecar.Dir,
		Workers:           answer.Workers,
		Queue:             answer.Queue,
		QueueTimeout:      answer.QueueTimeout,
		StartupBudget:     answer.StartupBudget,
		MaxRSSBytes:       answer.MaxRSSBytes,
		RSSInterval:       forkWorkerRSSInterval,
		StopGrace:         forkWorkerStopGrace,
		RestartBackoff:    forkWorkerRestartBackoff,
		MaxRestartBackoff: forkWorkerMaxRestartBackoff,
	}, start
}
