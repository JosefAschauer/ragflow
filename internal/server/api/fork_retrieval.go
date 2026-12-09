package api

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"time"
	"unicode/utf8"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine/kvrocks"
	"ragflow/internal/forkquery"
	forkretrieval "ragflow/internal/forkquery/retrieval"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/pyvalue"
	"ragflow/internal/server"
	"ragflow/internal/server/bootstrap"
	"ragflow/internal/server/config"
	"ragflow/internal/service"
	"ragflow/internal/storage"

	"github.com/gin-gonic/gin"
	"go.uber.org/zap"
)

// Lifetimes of the fork retrieval's own servers and workers (plan q1d3 v2
// A12, v4 C11): code constants, not configuration.
const (
	forkGatewayReadHeaderTimeout = 10 * time.Second
	forkGatewayIdleTimeout       = 60 * time.Second
	forkGatewayShutdown          = 5 * time.Second
	forkWorkerRSSInterval        = time.Second
	forkWorkerStopGrace          = 10 * time.Second
	forkWorkerRestartBackoff     = time.Second
	forkWorkerMaxRestartBackoff  = 60 * time.Second
)

// forkGateway is what the answer workers share with the fork retrieval: its
// delegation registry and the loopback port of its read gateway; what the
// fork settings routes' embedding check shares (F-SET-4 v2): the query worker
// pool, the endpoints its workers may reach and the request budget; and the
// route shell the upstream retrieval entries retrieve fork datasets through
// (L42).
type forkGateway struct {
	registry       *forkquery.Registry
	port           int
	queryPool      *worker.Pool
	queryEndpoints []worker.Endpoint
	queryTimeout   time.Duration
	shell          *route.Shell
	// probe is the coverage and evaluation jobs' probe pool (WP9), nil
	// without fork_sidecar.probe.
	probe *forkProbe
}

// forkProbe is the probe pool (fork-probe.v1) beside the query pool: its own
// workers on the same gateway and registry, the probe shell the jobs retrieve
// through (RetrieveLegs), the client of its pure frames and the symbol_maps
// cache keyed by the pool's worker generation (wp9_design.md §3.3, §3.3a).
type forkProbe struct {
	pool    *worker.Pool
	shell   *route.Shell
	client  *route.Probe
	maps    *route.SymbolMapsCache
	timeout time.Duration
}

// forkRetrievalOwner is an upstream retrieval entry that serves fork datasets
// through the fork retrieval it is given.
type forkRetrievalOwner interface {
	SetForkRetrieval(r forkretrieval.Retriever)
}

// wireForkRetrieval gives the four upstream retrieval owners the fork
// retrieval over the route shell (L42). Without the query workers (gw nil)
// none is given, and the owners refuse fork datasets with ErrForkRetrieval.
func wireForkRetrieval(gw *forkGateway, agent, retrievalTest, datasetSearch, dify forkRetrievalOwner) {
	if gw == nil || gw.shell == nil {
		return
	}
	adapter := forkretrieval.New(gw.shell)
	for _, owner := range []forkRetrievalOwner{agent, retrievalTest, datasetSearch, dify} {
		owner.SetForkRetrieval(adapter)
	}
}

// wireForkRetrievalEntries gives the fork retrieval to the upstream retrieval
// entries. The agent entry is the adapter bootstrap registered: the agent tools
// and the agentic-RAG bridge both hold that instance.
func wireForkRetrievalEntries(gw *forkGateway, agents *bootstrap.AgentServices, retrievalTest, datasetSearch, dify forkRetrievalOwner) {
	wireForkRetrieval(gw, agents.RetrievalAdapter, retrievalTest, datasetSearch, dify)
}

// forkModelKeyPath is the query workers' embedding and vision key
// (vision_sidecar/canonical_index.py MODEL_KEY_FILE).
const forkModelKeyPath = "/run/secrets/model-api-key"

// readForkModelKey reads the workers' embedding key as they read it
// (canonical_index.model_key): no file is the empty key, the text is
// stripped; an unreadable file fails the start.
func readForkModelKey(path string) (string, error) {
	raw, err := os.ReadFile(path)
	if errors.Is(err, os.ErrNotExist) {
		return "", nil
	}
	if err != nil {
		return "", fmt.Errorf("fork embedding check: read %s: %w", path, err)
	}
	if !utf8.Valid(raw) {
		return "", fmt.Errorf("fork embedding check: %s is not UTF-8", path)
	}
	return pyvalue.Strip(string(raw)), nil
}

// startForkRetrieval composes the fork's POST /api/v1/retrieval for the API
// mode (Gate Q1, slice Q1-d3): the delegation registry, the read gateway on a
// loopback server, the query worker pool and the route shell. It answers a
// nil handler and gateway when fork_sidecar.query is not enabled. stop ends
// the workers, then the gateway, and is called after the API server has shut
// down.
func startForkRetrieval(cfg *config.Config) (handler *route.Handler, gw *forkGateway, stop func(), err error) {
	sidecar := cfg.GetForkSidecarConfig()
	query := sidecar.Query
	if !query.Enabled() {
		// fork_sidecar.probe needs the query workers: the config parse refuses it without them.
		return nil, nil, func() {}, nil
	}
	if !sidecar.Enabled() {
		return nil, nil, nil, errors.New("fork retrieval: fork_sidecar.python and fork_sidecar.dir are required")
	}
	manifest, err := os.ReadFile(filepath.Join(sidecar.Dir, "manifest.json"))
	if err != nil {
		return nil, nil, nil, fmt.Errorf("fork retrieval: read sidecar manifest: %w", err)
	}
	var head struct {
		SourceHead string `json:"source_head"`
	}
	if err := json.Unmarshal(manifest, &head); err != nil || head.SourceHead == "" {
		return nil, nil, nil, errors.New("fork retrieval: sidecar manifest has no source_head")
	}
	catalog, err := forkrun.LoadFactoryCatalog(sidecar.Dir, manifest)
	if err != nil {
		return nil, nil, nil, fmt.Errorf("fork retrieval: %w", err)
	}
	objects := storage.GetStorageFactory().GetStorage()
	if objects == nil || dao.DB == nil {
		return nil, nil, nil, errors.New("fork retrieval: object storage and the database are required")
	}
	registry := forkquery.NewRegistry(dao.DB)
	gateway, err := forkquery.NewGateway(registry, cfg.GetQdrantConfig().Endpoint(), &http.Client{},
		func(ctx context.Context, bucket, key string) ([]byte, error) { return objects.Get(ctx, bucket, key) })
	if err != nil {
		return nil, nil, nil, fmt.Errorf("fork retrieval: %w", err)
	}
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return nil, nil, nil, fmt.Errorf("fork retrieval: listen gateway: %w", err)
	}
	gatewayServer := &http.Server{Handler: gateway, ReadHeaderTimeout: forkGatewayReadHeaderTimeout,
		ReadTimeout: query.Timeout, WriteTimeout: query.Timeout, IdleTimeout: forkGatewayIdleTimeout}
	go func() {
		if err := gatewayServer.Serve(listener); err != nil && !errors.Is(err, http.ErrServerClosed) {
			common.Error("fork retrieval gateway server failed", err)
		}
	}()
	stopGateway := func() {
		shutdownCtx, cancel := context.WithTimeout(context.Background(), forkGatewayShutdown)
		defer cancel()
		if err := gatewayServer.Shutdown(shutdownCtx); err != nil {
			_ = gatewayServer.Close()
			common.Warn("fork retrieval gateway shutdown", zap.Error(err))
		}
	}
	port := listener.Addr().(*net.TCPAddr).Port
	endpoints := make([]worker.Endpoint, 0, len(query.Endpoints))
	for _, e := range query.Endpoints {
		endpoints = append(endpoints, worker.Endpoint{Host: e.Host, Port: e.Port})
	}
	pool, err := worker.NewPool(worker.Config{
		Executable: sidecar.Python,
		Args:       []string{"-B", filepath.Join(sidecar.Dir, "canonical_query.py")},
		Env:        sidecar.Env,
		Dir:        sidecar.Dir,
		Start: worker.Start{GatewayURL: "http://127.0.0.1:" + strconv.Itoa(port),
			Allow:  append([]worker.Endpoint{{Host: "127.0.0.1", Port: port}}, endpoints...),
			Qdrant: worker.QdrantSettings(sidecar.QdrantTextSparse)},
		Workers:           query.Workers,
		Queue:             query.Queue,
		StartupBudget:     query.StartupBudget,
		MaxRSSBytes:       query.MaxRSSBytes,
		RSSInterval:       forkWorkerRSSInterval,
		StopGrace:         forkWorkerStopGrace,
		CheckAnswer:       route.CheckResult,
		RestartBackoff:    forkWorkerRestartBackoff,
		MaxRestartBackoff: forkWorkerMaxRestartBackoff,
	})
	if err != nil {
		stopGateway()
		return nil, nil, nil, fmt.Errorf("fork retrieval: %w", err)
	}
	pool.Start()
	shell := &route.Shell{Store: route.DBStore{DB: dao.DB}, Worker: route.PoolWorker{Pool: pool}, Delegations: registry,
		Catalog: catalog, Endpoints: endpoints, Timeout: query.Timeout}
	// The probe pool (WP9): started after the query pool, stopped before it. A
	// probe worker that never becomes ready does not fail the start; each use
	// gates on it (wp9_design.md §3.3a).
	var probe *forkProbe
	// cancelProbeLifetime ends the symbol_maps cache's background refresh
	// before the probe pool stops.
	cancelProbeLifetime := func() {}
	if sidecar.Probe.Enabled() {
		probeConfig := forkProbePoolConfig(sidecar, port)
		probePool, err := worker.NewPool(probeConfig)
		if err != nil {
			pool.Stop()
			stopGateway()
			return nil, nil, nil, fmt.Errorf("fork probe: %w", err)
		}
		probePool.Start()
		var lifetime context.Context
		lifetime, cancelProbeLifetime = context.WithCancel(context.Background())
		client := &route.Probe{Pool: probePool}
		probe = &forkProbe{pool: probePool, client: client, timeout: sidecar.Probe.Timeout,
			shell: &route.Shell{Store: route.DBStore{DB: dao.DB}, Worker: route.PoolWorker{Pool: probePool},
				Delegations: registry, Catalog: catalog, Endpoints: forkEndpoints(sidecar.Probe.Endpoints),
				Timeout: sidecar.Probe.Timeout, Probe: true},
			maps: &route.SymbolMapsCache{Probe: client, Generation: probePool.Generation, Lifetime: lifetime,
				RefreshBudget: sidecar.Probe.StartupBudget}}
		common.Info("fork probe workers started", zap.Int("workers", sidecar.Probe.Workers))
	}
	routeHandler := &route.Handler{Shell: shell, Auth: route.DBStore{DB: dao.DB},
		Secret:           func(ctx context.Context) (string, error) { return server.GetSecretKey(ctx, kvrocks.Get()) },
		MaxContentLength: query.MaxContentLength}
	common.Info("fork retrieval route served", zap.Int("workers", query.Workers), zap.Int("gateway_port", port),
		zap.String("fork_commit", head.SourceHead))
	// Order (plan v3 B5): the API server has stopped accepting requests; the
	// workers end (in-flight retrievals are cut), then the gateway.
	stop = func() {
		cancelProbeLifetime()
		if probe != nil {
			probe.pool.Stop()
		}
		pool.Stop()
		stopGateway()
	}
	return routeHandler, &forkGateway{registry: registry, port: port, queryPool: pool, queryEndpoints: endpoints,
		queryTimeout: query.Timeout, shell: shell, probe: probe}, stop, nil
}

// retrievalByKind serves /api/v1/retrieval by the kind of its datasets: a
// request fork.Upstream classifies as upstream's runs upstream's
// authentication, then upstream's retrieval; every other request is the
// fork route's, which authenticates it again on its own.
func retrievalByKind(fork *route.Handler, identify func(ctx context.Context, authorization string) string,
	auth, upstream gin.HandlerFunc) gin.HandlerFunc {
	forkRoute := gin.WrapH(fork)
	return func(c *gin.Context) {
		if !fork.Upstream(c.Writer, c.Request, identify) {
			forkRoute(c)
			return
		}
		auth(c)
		if c.IsAborted() {
			return
		}
		upstream(c)
	}
}

// upstreamRetrievalIdentity is the user upstream's AuthMiddleware resolves a
// header to (a user token, else an API token), "" when it resolves none. It
// applies none of the middleware's gates and writes nothing.
func upstreamRetrievalIdentity(users *service.UserService) func(ctx context.Context, authorization string) string {
	return func(ctx context.Context, authorization string) string {
		if authorization == "" {
			return ""
		}
		identity, _, err := users.ResolveAccessToken(ctx, authorization)
		if err != nil {
			identity, _, err = users.ResolveAPIToken(ctx, authorization)
		}
		if err != nil || identity == nil || identity.User == nil {
			return ""
		}
		return identity.User.ID
	}
}

// forkEndpoints are configured endpoints as the workers' allow list entries.
func forkEndpoints(configured []config.ForkEndpoint) []worker.Endpoint {
	out := make([]worker.Endpoint, 0, len(configured))
	for _, e := range configured {
		out = append(out, worker.Endpoint{Host: e.Host, Port: e.Port})
	}
	return out
}

// forkProbePoolConfig is the probe pool (fork-probe.v1): canonical_probe.py
// on the query pool's executable, gateway and text sparse settings, with the
// probe block's bounds and endpoints, the probe answer checker and the query
// pool's lifetimes.
func forkProbePoolConfig(sidecar config.ForkSidecarConfig, gatewayPort int) worker.Config {
	probe := sidecar.Probe
	return worker.Config{
		Executable: sidecar.Python,
		Args:       []string{"-B", filepath.Join(sidecar.Dir, "canonical_probe.py")},
		Env:        sidecar.Env,
		Dir:        sidecar.Dir,
		Start: worker.ProbeStart{Start: worker.Start{GatewayURL: "http://127.0.0.1:" + strconv.Itoa(gatewayPort),
			Allow:  append([]worker.Endpoint{{Host: "127.0.0.1", Port: gatewayPort}}, forkEndpoints(probe.Endpoints)...),
			Qdrant: worker.QdrantSettings(sidecar.QdrantTextSparse)}},
		Workers:           probe.Workers,
		Queue:             probe.Queue,
		StartupBudget:     probe.StartupBudget,
		MaxRSSBytes:       probe.MaxRSSBytes,
		RSSInterval:       forkWorkerRSSInterval,
		StopGrace:         forkWorkerStopGrace,
		CheckAnswer:       route.CheckProbeResult,
		RestartBackoff:    forkWorkerRestartBackoff,
		MaxRestartBackoff: forkWorkerMaxRestartBackoff,
	}
}
