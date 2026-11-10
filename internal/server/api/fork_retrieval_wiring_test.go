package api

import (
	"reflect"
	"testing"
	"time"

	forkretrieval "ragflow/internal/forkquery/retrieval"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/server/config"
)

// recordingOwner records the fork retrieval it is given.
type recordingOwner struct {
	calls int
	got   forkretrieval.Retriever
}

func (o *recordingOwner) SetForkRetrieval(r forkretrieval.Retriever) {
	o.calls++
	o.got = r
}

// P17: with the query workers each of the four upstream retrieval owners gets
// the adapter over the route shell; without them none gets one (and each
// refuses fork datasets with ErrForkRetrieval).
func TestWireForkRetrieval(t *testing.T) {
	owners := []*recordingOwner{{}, {}, {}, {}}
	wireForkRetrieval(nil, owners[0], owners[1], owners[2], owners[3])
	wireForkRetrieval(&forkGateway{}, owners[0], owners[1], owners[2], owners[3])
	for i, o := range owners {
		if o.calls != 0 {
			t.Errorf("owner %d given a fork retrieval without the query workers", i)
		}
	}
	shell := &route.Shell{}
	wireForkRetrieval(&forkGateway{shell: shell}, owners[0], owners[1], owners[2], owners[3])
	for i, o := range owners {
		adapter, ok := o.got.(*forkretrieval.Adapter)
		if o.calls != 1 || !ok || adapter == nil || adapter != owners[0].got {
			t.Errorf("owner %d: calls %d, retrieval %#v", i, o.calls, o.got)
		}
	}
}

// U5 (wp9_design.md §3.3): the probe pool runs canonical_probe.py with the
// probe start type (fork-probe.v1) on the query pool's gateway, the probe
// block's bounds and endpoints, the probe answer checker and the query pool's
// lifetimes; NewPool accepts the composed config.
func TestForkProbePoolConfig(t *testing.T) {
	sidecar := config.ForkSidecarConfig{Python: "/lab-python/bin/python", Dir: "/sidecar", Env: []string{"A=1"},
		QdrantTextSparse: config.ForkQdrantTextSparse{SparseModel: "token", SparseVocabSize: 1 << 32, TextIndexTokenizer: "multilingual"},
		Probe: config.ForkProbeConfig{Workers: 1, Queue: 2, StartupBudget: 120 * time.Second, Timeout: 120 * time.Second,
			MaxRSSBytes: 2048 << 20, Endpoints: []config.ForkEndpoint{{Host: "model-egress", Port: 18080}}}}
	cfg := forkProbePoolConfig(sidecar, 9384)
	if cfg.Executable != "/lab-python/bin/python" || !reflect.DeepEqual(cfg.Args, []string{"-B", "/sidecar/canonical_probe.py"}) ||
		cfg.Dir != "/sidecar" || !reflect.DeepEqual(cfg.Env, sidecar.Env) || cfg.Workers != 1 || cfg.Queue != 2 ||
		cfg.StartupBudget != 120*time.Second || cfg.MaxRSSBytes != 2048<<20 || cfg.RSSInterval != forkWorkerRSSInterval ||
		cfg.StopGrace != forkWorkerStopGrace || cfg.RestartBackoff != forkWorkerRestartBackoff ||
		cfg.MaxRestartBackoff != forkWorkerMaxRestartBackoff {
		t.Fatalf("pool config = %+v", cfg)
	}
	start, ok := cfg.Start.(worker.ProbeStart)
	if !ok || start.Protocol() != worker.ProbeProtocol || start.Name() != "canonical-probe" ||
		start.GatewayURL != "http://127.0.0.1:9384" ||
		!reflect.DeepEqual(start.Allow, []worker.Endpoint{{Host: "127.0.0.1", Port: 9384}, {Host: "model-egress", Port: 18080}}) ||
		start.Qdrant != worker.QdrantSettings(sidecar.QdrantTextSparse) {
		t.Fatalf("start %#v", cfg.Start)
	}
	if reflect.ValueOf(cfg.CheckAnswer).Pointer() != reflect.ValueOf(route.CheckProbeResult).Pointer() {
		t.Fatal("the probe pool does not check answers with route.CheckProbeResult")
	}
	pool, err := worker.NewPool(cfg)
	if err != nil {
		t.Fatalf("NewPool refuses the composed config: %v", err)
	}
	pool.Stop()
}
