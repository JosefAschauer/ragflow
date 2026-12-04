package config

import (
	"fmt"
	"net"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/spf13/viper"
)

// ForkSidecarConfig locates the fork's Python sidecar, which the ingestor runs
// as a local child process per call (rebase invariant L24). All paths are
// absolute and trusted configuration; Env is the child's whole environment.
type ForkSidecarConfig struct {
	Python string   `mapstructure:"python"`
	Dir    string   `mapstructure:"dir"`
	Env    []string `mapstructure:"env"`
	// ChatModel selects the chat endpoint of a document with TOC extraction:
	// "stub" (the default) sends the configured local stub's URL, "cloud" keeps
	// the tenant chat model's own base_url. Nothing calls the cloud model unless
	// the operator sets "cloud" explicitly.
	ChatModel string `mapstructure:"chat_model"`
	// ImageModel selects the endpoint of figure description (the tenant's image
	// default), with the same values: "stub" (the default) sends ChatStubURL,
	// "cloud" keeps the image model's own base_url. Every other slot follows
	// ChatModel.
	ImageModel string `mapstructure:"image_model"`
	// ChatStubURL is the stub chat server's http base URL (stub mode).
	ChatStubURL string `mapstructure:"chat_stub_url"`
	// EnrichmentVLMCallCap is the residual-VLM lane's per-run call cap of an
	// artifact-enrichment run (fork_sidecar.enrichment_vlm_call_cap, default 0:
	// a document with a lane model and an unsettled candidate ends "lane:
	// capped" until the operator raises it). It is read at start-up.
	EnrichmentVLMCallCap int `mapstructure:"enrichment_vlm_call_cap"`
	// IndexSlots is how many index calls of one tenant collection run at once
	// (fork_sidecar.index_slots, default 1); VisionSlots is how many ranges
	// with vision run at once lab-wide (fork_sidecar.vision_slots, default 1).
	// The ingestor bounds both by the slotted lock's slot count (rebase
	// invariant L26).
	IndexSlots  int `mapstructure:"index_slots"`
	VisionSlots int `mapstructure:"vision_slots"`
	// CanonicalParallel is how many of a document's ranges have their
	// canonical call running or done ahead of its index
	// (fork_sidecar.canonical_parallel, K, default 1);
	// CanonicalLookaheadSlots is how many look-ahead canonical calls run at once
	// lab-wide (fork_sidecar.canonical_lookahead_slots, C, default 0).
	// K = 1 or C = 0 runs every document's ranges one after another. The
	// ingestor bounds C by the slotted lock's slot count (rebase invariant L26).
	CanonicalParallel       int `mapstructure:"canonical_parallel"`
	CanonicalLookaheadSlots int `mapstructure:"canonical_lookahead_slots"`
	// CanonicalLookaheadChildren is the ingestor's child budget
	// (fork_sidecar.canonical_lookahead_children, B, default 5, at least 1):
	// fork runs plus look-ahead canonical calls in flight. A look-ahead call
	// starts only within it; a run entering over it preempts the newest
	// look-ahead call (rebase invariant L26).
	CanonicalLookaheadChildren int `mapstructure:"canonical_lookahead_children"`
	// ChildSampleInterval is the child admission's sampling cadence
	// (fork_sidecar.child_sample_interval, a duration): how often an in-flight
	// sidecar child's process group is sampled for its live and peak bytes.
	// Required by the ingestor (no code default); a present key must be a
	// positive duration.
	ChildSampleInterval time.Duration `mapstructure:"child_sample_interval"`
	// Query serves the fork's POST /api/v1/retrieval (Gate Q1) when Workers > 0.
	Query ForkQueryConfig
	// Admit runs the fork's admission verdict (fork-admit.v1) for a
	// fork-profile re-parse before anything is purged, when Workers > 0.
	Admit ForkAdmitConfig
	// Validate runs the fork's request models (fork-validate.v1) for the
	// settings routes of fork-profile datasets, when Workers > 0.
	Validate ForkValidateConfig
	// Answer runs the fork's chat turns (fork-answer.v1) for fork-profile
	// datasets, when Workers > 0.
	Answer ForkAnswerConfig
	// QdrantTextSparse is the fork's text sparse triple, sent in every index
	// request and in the query workers' start frame: the one source of both.
	QdrantTextSparse ForkQdrantTextSparse
	// SymbolMapDirs are the directories GET /api/v1/symbol_maps lists, in the
	// fork's order (_symbol_map_dirs): the bundled maps the sidecar loads, then
	// the operator's /config/symbol_maps; RAGFLOW_SYMBOL_MAP_PATHS follows them.
	SymbolMapDirs []string `mapstructure:"symbol_map_dirs"`
	// EvalStore is the root of the fork's evaluation stores (feedback journal,
	// gold sets, abstain records, persisted runs), when Dir is set.
	EvalStore ForkEvalStoreConfig
	// Probe runs the coverage and evaluation jobs' retrievals and pure frames
	// (fork-probe.v1) when Workers > 0; it needs Query and EvalStore.
	Probe ForkProbeConfig
	// Abstain is the abstain producers' model endpoint allow list.
	Abstain ForkAbstainConfig
	// EmbeddingRuntimeEndpoints (fork_sidecar.embedding_runtime_endpoints) are
	// the jina runtime endpoints the HuggingFace driver's runtime branch may
	// reach on a private address, as canonical "host:port" keys (lowercase
	// host without a trailing dot, decimal port). Empty exempts nothing.
	EmbeddingRuntimeEndpoints []string
}

// ForkEvalStoreConfig is fork_sidecar.eval_store: one directory that holds
// every fork evaluation store in the fork's layout. Dir is absolute; the three
// overrides (the fork's EVAL_CITATION_FEEDBACK_PATH, GOLD_SET_DIR and
// ARTIFACT_GOLD_DIR) are relative to it and stay inside it. The fields below
// are the effective absolute paths. The filesystem check (exists, writable,
// not tmpfs, no path leaving the root) runs at start-up, not here.
type ForkEvalStoreConfig struct {
	Dir             string
	FeedbackPath    string
	GoldSetDir      string
	ArtifactGoldDir string
	// RunsDir holds the persisted coverage and evaluation runs (not overridable).
	RunsDir string
}

// Enabled reports whether the evaluation stores are configured.
func (e ForkEvalStoreConfig) Enabled() bool { return e.Dir != "" }

// The fork's store names under the root (eval_feedback_service.py,
// gold_set_service.py, artifact_gold_service.py defaults relative to logs/).
const (
	forkEvalFeedbackName     = "eval_citation_feedback.jsonl"
	forkEvalGoldSetName      = "gold_sets"
	forkEvalArtifactGoldName = "artifact_gold"
	forkEvalRunsName         = "eval_runs"
)

// ForkProbeConfig is fork_sidecar.probe: the probe workers (canonical_probe.py)
// that the coverage and evaluation jobs retrieve through, and the jobs' fork
// constants. An absent block starts none. In a present block, absent keys take
// the defaults below; a present key with an invalid value fails start-up.
type ForkProbeConfig struct {
	// Workers is the number of probe workers: 0 starts none, at most 1.
	Workers int
	// Queue is how many calls may wait beyond the busy workers.
	Queue         int
	StartupBudget time.Duration
	// Timeout is one call's budget: queue wait plus computation.
	Timeout     time.Duration
	MaxRSSBytes int64
	// Endpoints are the model endpoints the probe workers may reach besides
	// the gateway.
	Endpoints []ForkEndpoint
	// The fork's job constants (coverage_api.py COVERAGE_TOP_K,
	// COVERAGE_MAX_QUERIES, COVERAGE_COVERED_RANK; evaluation_api.py
	// EVAL_TOP_K), with the fork's defaults.
	CoverageTopK        int
	CoverageMaxQueries  int
	CoverageCoveredRank int
	EvalTopK            int
}

// Enabled reports whether the probe workers run.
func (p ForkProbeConfig) Enabled() bool { return p.Workers > 0 }

// Defaults of fork_sidecar.probe (wp9_design.md §3.3, §3.4): queue 2, the
// query pool's start-up budget, a 120 s call (one 10-chunk retrieval without a
// reranker), a 2048 MiB RSS bound, and the fork's job constants.
const (
	defaultForkProbeQueue               = 2
	defaultForkProbeStartupBudget       = 120 * time.Second
	defaultForkProbeTimeout             = 120 * time.Second
	defaultForkProbeMaxRSSMiB           = 2048
	defaultForkProbeCoverageTopK        = 10
	defaultForkProbeCoverageMaxQueries  = 0
	defaultForkProbeCoverageCoveredRank = 3
	defaultForkProbeEvalTopK            = 10
)

// ForkAbstainConfig is fork_sidecar.abstain: the model endpoints the abstain
// producers may call. An absent block admits none.
type ForkAbstainConfig struct {
	Endpoints []ForkEndpoint
}

// ForkQdrantTextSparse is fork_sidecar.qdrant_text_sparse: the keys of the
// fork's settings.QDRANT that decide its text sparse vector (sparse_vector.py
// _sparse_config) and its text index tokenizer (qdrant_conn.py
// _text_index_tokenizer). Only production's values are admitted, here at start-up
// as by the sidecar's validator (canonical_bootstrap.read_settings); absent keys
// take them (defaultForkQdrantTextSparse).
type ForkQdrantTextSparse struct {
	SparseModel        string
	SparseVocabSize    int64
	TextIndexTokenizer string
}

// defaultForkQdrantTextSparse is production's triple: the qdrant section of the
// running fork's service_conf.yaml (ragflow_test /ragflow/conf/service_conf.yaml
// lines 51-53, rendered from docker/service_conf.yaml.template).
var defaultForkQdrantTextSparse = ForkQdrantTextSparse{SparseModel: "token", SparseVocabSize: 1 << 32,
	TextIndexTokenizer: "multilingual"}

// ForkQueryConfig is fork_sidecar.query: the fork's retrieval route and its
// query workers (vision_sidecar/QUERY.md). Absent keys take the defaults below;
// a present key with an invalid value fails start-up.
type ForkQueryConfig struct {
	// Workers is the number of query workers; 0 serves upstream's route.
	Workers int
	// Queue is how many requests may wait beyond the busy workers.
	Queue         int
	StartupBudget time.Duration
	// Timeout is one request's budget: queue wait plus computation.
	Timeout     time.Duration
	MaxRSSBytes int64
	// Endpoints are the model endpoints the workers may reach (their start
	// frame's allow list besides the gateway): lowercase host, port.
	Endpoints []ForkEndpoint
	// MaxContentLength is the route's request body limit (the fork's
	// MAX_CONTENT_LENGTH).
	MaxContentLength int64
}

// ForkEndpoint is one model endpoint of the query workers' allow list.
type ForkEndpoint struct {
	Host string
	Port int
}

// Enabled reports whether the fork's retrieval route is served.
func (q ForkQueryConfig) Enabled() bool { return q.Workers > 0 }

// Defaults of fork_sidecar.query: the fork's 600 s budget (plan v2.1 R14),
// production's MAX_CONTENT_LENGTH, the measured worker start-up (~22 s) and
// resident size (1.5-1.8 GiB).
const (
	defaultForkQueryQueue            = 4
	defaultForkQueryStartupBudget    = 120 * time.Second
	defaultForkQueryTimeout          = 600 * time.Second
	defaultForkQueryMaxRSSMiB        = 3072
	defaultForkQueryMaxContentLength = 1_000_000_000
	// maxForkQueryEndpoints leaves the gateway its place among the worker's 16.
	maxForkQueryEndpoints = 15
)

// ForkAdmitConfig is fork_sidecar.admit: the admission workers of a
// fork-profile re-parse (vision_sidecar/ADMIT.md). An absent block admits
// nothing: every fork-profile re-parse is refused by name. In a present block,
// absent keys take the defaults below; a present key with an invalid value
// fails start-up. Admission reads no network, so the block has no endpoints.
type ForkAdmitConfig struct {
	// Workers is the number of admission workers; 0 refuses every
	// fork-profile re-parse.
	Workers int
	// Queue is how many requests may wait beyond the busy workers.
	Queue         int
	StartupBudget time.Duration
	// Timeout is one call's budget: queue wait plus computation.
	Timeout     time.Duration
	MaxRSSBytes int64
}

// Enabled reports whether fork-profile re-parses are admitted at all.
func (a ForkAdmitConfig) Enabled() bool { return a.Workers > 0 }

// Defaults of fork_sidecar.admit (plan-before-purge v2 §2.2.3). Workers and
// queue are the plan's. The rest follow the §7 step 0 sizing rule on the
// measured worker (docs/develop/audits/go_query_seam_20261008/measurements.md
// M4: cold start 26.7 s, 1,475 MiB RSS, 0.46 ms per document at most): start-up
// budget max(30 s, 3 × cold start) = 81 s; timeout max(10 s, 20 × max
// per-document wall × 256 documents) = 10 s; RSS bound 1.5 × RSS rounded up
// to 64 MiB = 2,240 MiB.
const (
	defaultForkAdmitWorkers       = 1
	defaultForkAdmitQueue         = 8
	defaultForkAdmitStartupBudget = 81 * time.Second
	defaultForkAdmitTimeout       = 10 * time.Second
	defaultForkAdmitMaxRSSMiB     = 2240
)

// ForkValidateConfig is fork_sidecar.validate: the validator workers of the
// fork-profile settings routes (vision_sidecar/VALIDATE.md; Gate F plan v2
// §F1). An absent block starts none: every create, update and document PATCH
// of a fork-profile dataset then fails by name (plan F24). In a present block,
// absent keys take the defaults below; a present key with an invalid value
// fails start-up. Validation reads no network, so the block has no endpoints.
type ForkValidateConfig struct {
	// Workers is the number of validator workers; 0 starts none.
	Workers int
	// Queue is how many requests may wait beyond the busy workers.
	Queue         int
	StartupBudget time.Duration
	// Timeout is one call's budget: queue wait plus computation.
	Timeout     time.Duration
	MaxRSSBytes int64
}

// Enabled reports whether the validator workers run.
func (v ForkValidateConfig) Enabled() bool { return v.Workers > 0 }

// Defaults of fork_sidecar.validate: workers and queue as admit's; the rest by
// admit's sizing rule (plan-before-purge v2 §7 step 0) on the measured
// validator (Gate F f_b_report.md: ready after about 4 s, about 65 MiB RSS):
// start-up budget max(30 s, 3 × 4 s) = 30 s; timeout 10 s (one model
// validation, no I/O); RSS bound 1.5 × 65 MiB rounded up to 64 MiB = 128 MiB.
const (
	defaultForkValidateWorkers       = 1
	defaultForkValidateQueue         = 8
	defaultForkValidateStartupBudget = 30 * time.Second
	defaultForkValidateTimeout       = 10 * time.Second
	defaultForkValidateMaxRSSMiB     = 128
)

// ForkAnswerConfig is fork_sidecar.answer: the answer workers of fork chats
// (vision_sidecar/ANSWER.md). An absent block starts none. In a present block,
// absent keys take the defaults below; a present key with an invalid value
// fails start-up. The workers share the query route's registry and read
// gateway, so they need fork_sidecar.query.
type ForkAnswerConfig struct {
	// Workers is the number of answer workers; 0 starts none.
	Workers int
	// Queue is how many turns may wait beyond the busy workers.
	Queue         int
	StartupBudget time.Duration
	// Timeout is the outer cap of a turn that announces no silence bound (a
	// non-stream turn, or a setup failure): the fork's effective bound,
	// nginx's 3600 s read timeout (inv-199a). A stream turn's bound frame
	// replaces it by the fork's silence bound.
	Timeout time.Duration
	// QueueTimeout bounds a turn's wait for a free worker.
	QueueTimeout time.Duration
	// DrainTimeout bounds the drain after a turn's answer (the draining frame
	// to the terminal frame); past it Go answers from the draining frame.
	DrainTimeout time.Duration
	MaxRSSBytes  int64
	// Endpoints are the model endpoints the workers may reach besides the
	// gateway (the database endpoint is admitted separately by the worker).
	Endpoints []ForkEndpoint
	// DBUser is the SELECT-only MySQL user the workers read the lab database
	// as; DBMaxConnections bounds each worker's connection pool.
	DBUser           string
	DBMaxConnections int
}

// Enabled reports whether the answer workers run.
func (a ForkAnswerConfig) Enabled() bool { return a.Workers > 0 }

// Defaults of fork_sidecar.answer (w2d_design.md §6.3), by admit's sizing rule
// on the measured answer worker (W2a: 23.7 s start-up, peak 2,280 MiB RSS,
// TCM turns up to 813 s): queue 2; start-up budget the query pool's 120 s
// (above max(30 s, 3 × 23.7 s)); timeout 3600 s (nginx's read timeout in front
// of the fork), queue timeout 900 s (W2a's former per-turn cap) and drain
// timeout 120 s (inv-199a); RSS bound 1.5 × 2,280 MiB rounded up to 64 MiB =
// 3,456 MiB; four connections, the worker admitting 1-64.
const (
	defaultForkAnswerQueue            = 2
	defaultForkAnswerStartupBudget    = 120 * time.Second
	defaultForkAnswerTimeout          = 3600 * time.Second
	defaultForkAnswerQueueTimeout     = 900 * time.Second
	defaultForkAnswerDrainTimeout     = 120 * time.Second
	defaultForkAnswerMaxRSSMiB        = 3456
	defaultForkAnswerDBMaxConnections = 4
	maxForkAnswerDBConnections        = 64
)

// forkAnswerDBUser is the worker's identifier rule for database.user.
var forkAnswerDBUser = regexp.MustCompile(`^[A-Za-z0-9_]{1,32}$`)

// forkEndpointHost is the worker's host pattern, lowercase: the worker
// compares its allow list with the lowercased hostname of a model's api_base.
var forkEndpointHost = regexp.MustCompile(`^[a-z0-9.-]{1,253}$`)

// Endpoint modes of ForkSidecarConfig.ChatModel and ImageModel.
const (
	ForkChatModelStub  = "stub"
	ForkChatModelCloud = "cloud"
)

// Enabled reports whether the sidecar is configured.
func (f ForkSidecarConfig) Enabled() bool { return f.Python != "" && f.Dir != "" }

func (c *Config) parseForkSidecarConfig(v *viper.Viper) error {
	c.forkSidecar = ForkSidecarConfig{ChatModel: ForkChatModelStub, ImageModel: ForkChatModelStub, QdrantTextSparse: defaultForkQdrantTextSparse, IndexSlots: 1,
		VisionSlots: 1, CanonicalParallel: 1, CanonicalLookaheadChildren: 5}
	if !v.IsSet("fork_sidecar") {
		return nil
	}
	sub := v.Sub("fork_sidecar")
	if sub == nil {
		return nil
	}
	c.forkSidecar.Python = sub.GetString("python")
	c.forkSidecar.Dir = sub.GetString("dir")
	c.forkSidecar.Env = sub.GetStringSlice("env")
	c.forkSidecar.ChatModel = ForkChatModelStub
	if sub.IsSet("chat_model") {
		c.forkSidecar.ChatModel = sub.GetString("chat_model")
	}
	if sub.IsSet("image_model") {
		c.forkSidecar.ImageModel = sub.GetString("image_model")
	}
	c.forkSidecar.ChatStubURL = sub.GetString("chat_stub_url")
	if sub.IsSet("enrichment_vlm_call_cap") {
		capValue, err := configInt(sub.Get("enrichment_vlm_call_cap"), 0)
		if err != nil {
			return fmt.Errorf("fork_sidecar.enrichment_vlm_call_cap: %w", err)
		}
		c.forkSidecar.EnrichmentVLMCallCap = capValue
	}
	for _, slots := range []struct {
		key    string
		target *int
		low    int
	}{{"index_slots", &c.forkSidecar.IndexSlots, 1}, {"vision_slots", &c.forkSidecar.VisionSlots, 1},
		{"canonical_parallel", &c.forkSidecar.CanonicalParallel, 1},
		{"canonical_lookahead_slots", &c.forkSidecar.CanonicalLookaheadSlots, 0},
		{"canonical_lookahead_children", &c.forkSidecar.CanonicalLookaheadChildren, 1}} {
		if sub.IsSet(slots.key) {
			n, err := configInt(sub.Get(slots.key), slots.low)
			if err != nil {
				return fmt.Errorf("fork_sidecar.%s: %w", slots.key, err)
			}
			*slots.target = n
		}
	}
	if sub.IsSet("child_sample_interval") {
		interval, err := configDuration(sub.Get("child_sample_interval"))
		if err != nil || interval <= 0 {
			return fmt.Errorf("fork_sidecar.child_sample_interval: must be a positive duration, got %v", sub.Get("child_sample_interval"))
		}
		c.forkSidecar.ChildSampleInterval = interval
	}
	c.forkSidecar.SymbolMapDirs = sub.GetStringSlice("symbol_map_dirs")
	for _, dir := range c.forkSidecar.SymbolMapDirs {
		if !filepath.IsAbs(dir) {
			return fmt.Errorf("fork_sidecar.symbol_map_dirs: %q is not an absolute path", dir)
		}
	}
	query, err := parseForkQuery(sub.Get("query"))
	if err != nil {
		return fmt.Errorf("fork_sidecar.query: %w", err)
	}
	if query.Enabled() && !c.forkSidecar.Enabled() {
		return fmt.Errorf("fork_sidecar.query: workers %d needs fork_sidecar.python and fork_sidecar.dir", query.Workers)
	}
	c.forkSidecar.Query = query
	admit, err := parseForkAdmit(sub.Get("admit"))
	if err != nil {
		return fmt.Errorf("fork_sidecar.admit: %w", err)
	}
	if admit.Enabled() && !c.forkSidecar.Enabled() {
		return fmt.Errorf("fork_sidecar.admit: workers %d needs fork_sidecar.python and fork_sidecar.dir", admit.Workers)
	}
	c.forkSidecar.Admit = admit
	validate, err := parseForkValidate(sub.Get("validate"))
	if err != nil {
		return fmt.Errorf("fork_sidecar.validate: %w", err)
	}
	if validate.Enabled() && !c.forkSidecar.Enabled() {
		return fmt.Errorf("fork_sidecar.validate: workers %d needs fork_sidecar.python and fork_sidecar.dir", validate.Workers)
	}
	c.forkSidecar.Validate = validate
	answer, err := parseForkAnswer(sub.Get("answer"))
	if err != nil {
		return fmt.Errorf("fork_sidecar.answer: %w", err)
	}
	if answer.Enabled() && !c.forkSidecar.Enabled() {
		return fmt.Errorf("fork_sidecar.answer: workers %d needs fork_sidecar.python and fork_sidecar.dir", answer.Workers)
	}
	if answer.Enabled() && !query.Enabled() {
		return fmt.Errorf("fork_sidecar.answer: workers %d needs fork_sidecar.query workers (the query route's registry and read gateway)", answer.Workers)
	}
	c.forkSidecar.Answer = answer
	store, err := parseForkEvalStore(sub.Get("eval_store"))
	if err != nil {
		return fmt.Errorf("fork_sidecar.eval_store: %w", err)
	}
	c.forkSidecar.EvalStore = store
	probe, err := parseForkProbe(sub.Get("probe"))
	if err != nil {
		return fmt.Errorf("fork_sidecar.probe: %w", err)
	}
	if probe.Enabled() && !c.forkSidecar.Enabled() {
		return fmt.Errorf("fork_sidecar.probe: workers %d needs fork_sidecar.python and fork_sidecar.dir", probe.Workers)
	}
	if probe.Enabled() && !query.Enabled() {
		return fmt.Errorf("fork_sidecar.probe: workers %d needs fork_sidecar.query workers (the query route's registry and read gateway)", probe.Workers)
	}
	if probe.Enabled() && !store.Enabled() {
		return fmt.Errorf("fork_sidecar.probe: workers %d needs fork_sidecar.eval_store", probe.Workers)
	}
	c.forkSidecar.Probe = probe
	abstain, err := parseForkAbstain(sub.Get("abstain"))
	if err != nil {
		return fmt.Errorf("fork_sidecar.abstain: %w", err)
	}
	c.forkSidecar.Abstain = abstain
	sparse, err := parseForkQdrantTextSparse(sub.Get("qdrant_text_sparse"))
	if err != nil {
		return fmt.Errorf("fork_sidecar.qdrant_text_sparse: %w", err)
	}
	c.forkSidecar.QdrantTextSparse = sparse
	endpoints, err := parseEmbeddingRuntimeEndpoints(sub.Get("embedding_runtime_endpoints"))
	if err != nil {
		return fmt.Errorf("fork_sidecar.embedding_runtime_endpoints: %w", err)
	}
	c.forkSidecar.EmbeddingRuntimeEndpoints = endpoints
	return nil
}

// parseEmbeddingRuntimeEndpoints reads fork_sidecar.embedding_runtime_endpoints:
// absent is empty; otherwise a list of "host:port" strings, each canonicalised
// (host lowercased with one trailing dot removed, port re-rendered in decimal).
// A non-list value, an entry without a port, with an empty host, with an IPv6
// zone or with a port outside 1-65535 is an error naming the entry.
func parseEmbeddingRuntimeEndpoints(raw any) ([]string, error) {
	if raw == nil {
		return nil, nil
	}
	list, ok := raw.([]any)
	if !ok {
		return nil, fmt.Errorf("must be a list of \"host:port\" strings, got %v", raw)
	}
	out := make([]string, 0, len(list))
	for _, item := range list {
		text, ok := item.(string)
		if !ok {
			return nil, fmt.Errorf("%v is not a \"host:port\" string", item)
		}
		host, portText, err := net.SplitHostPort(strings.TrimSpace(text))
		if err != nil {
			return nil, fmt.Errorf("%q is not \"host:port\": %v", text, err)
		}
		host = strings.TrimSuffix(strings.ToLower(host), ".")
		if host == "" {
			return nil, fmt.Errorf("%q has an empty host", text)
		}
		if strings.Contains(host, "%") {
			return nil, fmt.Errorf("%q has an IPv6 zone", text)
		}
		port, err := strconv.Atoi(portText)
		if err != nil || port < 1 || port > 65535 || strings.TrimLeft(portText, "0123456789") != "" {
			return nil, fmt.Errorf("%q has no decimal port in 1-65535", text)
		}
		out = append(out, net.JoinHostPort(host, strconv.Itoa(port)))
	}
	return out, nil
}

// parseForkQdrantTextSparse reads fork_sidecar.qdrant_text_sparse strictly:
// unknown keys, wrong types and any value other than production's fail
// start-up (the sidecar would refuse every index request and the query
// workers' start); absent keys keep production's values.
func parseForkQdrantTextSparse(raw any) (ForkQdrantTextSparse, error) {
	t := defaultForkQdrantTextSparse
	if raw == nil {
		return t, nil
	}
	block, ok := raw.(map[string]any)
	if !ok {
		return t, fmt.Errorf("must be a mapping")
	}
	keys := make([]string, 0, len(block))
	for key := range block {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	for _, key := range keys {
		value := block[key]
		var err error
		switch key {
		case "sparse_model":
			t.SparseModel, err = configString(value)
		case "sparse_vocab_size":
			var n int
			if n, err = configInt(value, 1); err == nil {
				t.SparseVocabSize = int64(n)
			}
		case "text_index_tokenizer":
			t.TextIndexTokenizer, err = configString(value)
		default:
			err = fmt.Errorf("unknown key")
		}
		if err != nil {
			return t, fmt.Errorf("%s: %w", key, err)
		}
	}
	if t != defaultForkQdrantTextSparse {
		return t, fmt.Errorf("must be production's triple (sparse_model %q, sparse_vocab_size %d, text_index_tokenizer %q), the only one the sidecar admits",
			defaultForkQdrantTextSparse.SparseModel, defaultForkQdrantTextSparse.SparseVocabSize, defaultForkQdrantTextSparse.TextIndexTokenizer)
	}
	return t, nil
}

func configString(value any) (string, error) {
	text, ok := value.(string)
	if !ok {
		return "", fmt.Errorf("%v is not a string", value)
	}
	return text, nil
}

// parseForkValidate reads fork_sidecar.validate strictly, with admit's keys
// and rules. An absent block is the zero value (no workers).
func parseForkValidate(raw any) (ForkValidateConfig, error) {
	if raw == nil {
		return ForkValidateConfig{}, nil
	}
	a, err := parseForkPool(raw, ForkAdmitConfig{Workers: defaultForkValidateWorkers, Queue: defaultForkValidateQueue,
		StartupBudget: defaultForkValidateStartupBudget, Timeout: defaultForkValidateTimeout,
		MaxRSSBytes: defaultForkValidateMaxRSSMiB << 20})
	return ForkValidateConfig(a), err
}

// parseForkAdmit reads fork_sidecar.admit strictly, as parseForkQuery reads
// query. An absent block is the zero value (no workers).
func parseForkAdmit(raw any) (ForkAdmitConfig, error) {
	if raw == nil {
		return ForkAdmitConfig{}, nil
	}
	return parseForkPool(raw, ForkAdmitConfig{Workers: defaultForkAdmitWorkers, Queue: defaultForkAdmitQueue,
		StartupBudget: defaultForkAdmitStartupBudget, Timeout: defaultForkAdmitTimeout,
		MaxRSSBytes: defaultForkAdmitMaxRSSMiB << 20})
}

// parseForkPool reads a worker block without endpoints (admit, validate):
// the keys workers, queue, startup_budget, timeout and max_rss_mib over the
// block's defaults a.
func parseForkPool(raw any, a ForkAdmitConfig) (ForkAdmitConfig, error) {
	block, ok := raw.(map[string]any)
	if !ok {
		return a, fmt.Errorf("must be a mapping")
	}
	keys := make([]string, 0, len(block))
	for key := range block {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	for _, key := range keys {
		value := block[key]
		var err error
		switch key {
		case "workers":
			a.Workers, err = configInt(value, 0)
		case "queue":
			a.Queue, err = configInt(value, 0)
		case "startup_budget":
			a.StartupBudget, err = configDuration(value)
		case "timeout":
			a.Timeout, err = configDuration(value)
		case "max_rss_mib":
			var mib int
			if mib, err = configInt(value, 1); err == nil {
				a.MaxRSSBytes = int64(mib) << 20
			}
		default:
			err = fmt.Errorf("unknown key")
		}
		if err != nil {
			return a, fmt.Errorf("%s: %w", key, err)
		}
	}
	return a, nil
}

// parseForkQuery reads fork_sidecar.query strictly: unknown keys, wrong types
// and out-of-range values are errors, never zero.
func parseForkQuery(raw any) (ForkQueryConfig, error) {
	q := ForkQueryConfig{Queue: defaultForkQueryQueue, StartupBudget: defaultForkQueryStartupBudget,
		Timeout: defaultForkQueryTimeout, MaxRSSBytes: defaultForkQueryMaxRSSMiB << 20,
		MaxContentLength: defaultForkQueryMaxContentLength}
	if raw == nil {
		return q, nil
	}
	block, ok := raw.(map[string]any)
	if !ok {
		return q, fmt.Errorf("must be a mapping")
	}
	keys := make([]string, 0, len(block))
	for key := range block {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	for _, key := range keys {
		value := block[key]
		var err error
		switch key {
		case "workers":
			q.Workers, err = configInt(value, 0)
		case "queue":
			q.Queue, err = configInt(value, 0)
		case "startup_budget":
			q.StartupBudget, err = configDuration(value)
		case "timeout":
			q.Timeout, err = configDuration(value)
		case "max_rss_mib":
			var mib int
			if mib, err = configInt(value, 1); err == nil {
				q.MaxRSSBytes = int64(mib) << 20
			}
		case "max_content_length":
			var n int
			if n, err = configInt(value, 1); err == nil {
				q.MaxContentLength = int64(n)
			}
		case "endpoints":
			q.Endpoints, err = configEndpoints(value)
		default:
			err = fmt.Errorf("unknown key")
		}
		if err != nil {
			return q, fmt.Errorf("%s: %w", key, err)
		}
	}
	if q.Enabled() && len(q.Endpoints) == 0 {
		return q, fmt.Errorf("endpoints: at least one model endpoint is needed when workers > 0")
	}
	return q, nil
}

// parseForkEvalStore reads fork_sidecar.eval_store strictly: dir is an
// absolute path; each override is a relative path that, cleaned, stays strictly
// inside dir. An absent block is the zero value (no stores).
func parseForkEvalStore(raw any) (ForkEvalStoreConfig, error) {
	if raw == nil {
		return ForkEvalStoreConfig{}, nil
	}
	block, ok := raw.(map[string]any)
	if !ok {
		return ForkEvalStoreConfig{}, fmt.Errorf("must be a mapping")
	}
	overrides := map[string]string{"feedback_path": forkEvalFeedbackName, "gold_set_dir": forkEvalGoldSetName,
		"artifact_gold_dir": forkEvalArtifactGoldName}
	keys := make([]string, 0, len(block))
	for key := range block {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	dir := ""
	for _, key := range keys {
		text, err := configString(block[key])
		if err != nil {
			return ForkEvalStoreConfig{}, fmt.Errorf("%s: %w", key, err)
		}
		switch key {
		case "dir":
			if !filepath.IsAbs(text) {
				return ForkEvalStoreConfig{}, fmt.Errorf("dir: %q is not an absolute path", text)
			}
			dir = filepath.Clean(text)
		case "feedback_path", "gold_set_dir", "artifact_gold_dir":
			rel, err := forkEvalStoreRelative(text)
			if err != nil {
				return ForkEvalStoreConfig{}, fmt.Errorf("%s: %w", key, err)
			}
			overrides[key] = rel
		default:
			return ForkEvalStoreConfig{}, fmt.Errorf("%s: unknown key", key)
		}
	}
	if dir == "" {
		return ForkEvalStoreConfig{}, fmt.Errorf("dir: the store root is required")
	}
	return ForkEvalStoreConfig{Dir: dir, FeedbackPath: filepath.Join(dir, overrides["feedback_path"]),
		GoldSetDir: filepath.Join(dir, overrides["gold_set_dir"]), ArtifactGoldDir: filepath.Join(dir, overrides["artifact_gold_dir"]),
		RunsDir: filepath.Join(dir, forkEvalRunsName)}, nil
}

// forkEvalStoreRelative cleans an override and refuses one that is absolute,
// the root itself, or escapes it with "..".
func forkEvalStoreRelative(text string) (string, error) {
	if text == "" || filepath.IsAbs(text) {
		return "", fmt.Errorf("%q is not a relative path inside the store root", text)
	}
	rel := filepath.Clean(text)
	if rel == "." || rel == ".." || strings.HasPrefix(rel, "../") {
		return "", fmt.Errorf("%q is not a relative path inside the store root", text)
	}
	return rel, nil
}

// parseForkProbe reads fork_sidecar.probe strictly: the pool keys of
// fork_sidecar.query without max_content_length, plus the jobs' constants. An
// absent block is the zero value (no workers).
func parseForkProbe(raw any) (ForkProbeConfig, error) {
	if raw == nil {
		return ForkProbeConfig{}, nil
	}
	p := ForkProbeConfig{Queue: defaultForkProbeQueue, StartupBudget: defaultForkProbeStartupBudget,
		Timeout: defaultForkProbeTimeout, MaxRSSBytes: defaultForkProbeMaxRSSMiB << 20,
		CoverageTopK: defaultForkProbeCoverageTopK, CoverageMaxQueries: defaultForkProbeCoverageMaxQueries,
		CoverageCoveredRank: defaultForkProbeCoverageCoveredRank, EvalTopK: defaultForkProbeEvalTopK}
	block, ok := raw.(map[string]any)
	if !ok {
		return p, fmt.Errorf("must be a mapping")
	}
	keys := make([]string, 0, len(block))
	for key := range block {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	for _, key := range keys {
		value := block[key]
		var err error
		switch key {
		case "workers":
			// One worker at most: the symbol_maps cache names the worker that
			// answers by the pool's generation, which identifies it only in a
			// one-worker pool (review r1, wp9_design.md §3.3a).
			if p.Workers, err = configInt(value, 0); err == nil && p.Workers > 1 {
				err = fmt.Errorf("%d out of range 0-1 (the symbol_maps cache assumes one probe worker)", p.Workers)
			}
		case "queue":
			p.Queue, err = configInt(value, 0)
		case "startup_budget":
			p.StartupBudget, err = configDuration(value)
		case "timeout":
			p.Timeout, err = configDuration(value)
		case "max_rss_mib":
			var mib int
			if mib, err = configInt(value, 1); err == nil {
				p.MaxRSSBytes = int64(mib) << 20
			}
		case "endpoints":
			p.Endpoints, err = configEndpoints(value)
		case "coverage_top_k":
			p.CoverageTopK, err = configInt(value, 1)
		case "coverage_max_queries":
			p.CoverageMaxQueries, err = configInt(value, 0)
		case "coverage_covered_rank":
			p.CoverageCoveredRank, err = configInt(value, 1)
		case "eval_top_k":
			p.EvalTopK, err = configInt(value, 1)
		default:
			err = fmt.Errorf("unknown key")
		}
		if err != nil {
			return p, fmt.Errorf("%s: %w", key, err)
		}
	}
	if p.Enabled() && len(p.Endpoints) == 0 {
		return p, fmt.Errorf("endpoints: at least one model endpoint is needed when workers > 0")
	}
	return p, nil
}

// parseForkAbstain reads fork_sidecar.abstain strictly: endpoints only. An
// absent block admits no endpoint.
func parseForkAbstain(raw any) (ForkAbstainConfig, error) {
	if raw == nil {
		return ForkAbstainConfig{}, nil
	}
	block, ok := raw.(map[string]any)
	if !ok {
		return ForkAbstainConfig{}, fmt.Errorf("must be a mapping")
	}
	var a ForkAbstainConfig
	for key, value := range block {
		if key != "endpoints" {
			return ForkAbstainConfig{}, fmt.Errorf("%s: unknown key", key)
		}
		endpoints, err := configEndpoints(value)
		if err != nil {
			return ForkAbstainConfig{}, fmt.Errorf("endpoints: %w", err)
		}
		a.Endpoints = endpoints
	}
	return a, nil
}

// parseForkAnswer reads fork_sidecar.answer strictly, as parseForkQuery reads
// query. An absent block is the zero value (no workers).
func parseForkAnswer(raw any) (ForkAnswerConfig, error) {
	if raw == nil {
		return ForkAnswerConfig{}, nil
	}
	a := ForkAnswerConfig{Queue: defaultForkAnswerQueue, StartupBudget: defaultForkAnswerStartupBudget,
		Timeout: defaultForkAnswerTimeout, QueueTimeout: defaultForkAnswerQueueTimeout,
		DrainTimeout: defaultForkAnswerDrainTimeout, MaxRSSBytes: defaultForkAnswerMaxRSSMiB << 20,
		DBMaxConnections: defaultForkAnswerDBMaxConnections}
	block, ok := raw.(map[string]any)
	if !ok {
		return a, fmt.Errorf("must be a mapping")
	}
	keys := make([]string, 0, len(block))
	for key := range block {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	for _, key := range keys {
		value := block[key]
		var err error
		switch key {
		case "workers":
			a.Workers, err = configInt(value, 0)
		case "queue":
			a.Queue, err = configInt(value, 0)
		case "startup_budget":
			a.StartupBudget, err = configDuration(value)
		case "timeout":
			a.Timeout, err = configDuration(value)
		case "queue_timeout":
			a.QueueTimeout, err = configDuration(value)
		case "drain_timeout":
			a.DrainTimeout, err = configDuration(value)
		case "max_rss_mib":
			var mib int
			if mib, err = configInt(value, 1); err == nil {
				a.MaxRSSBytes = int64(mib) << 20
			}
		case "endpoints":
			a.Endpoints, err = configEndpoints(value)
		case "db_user":
			if a.DBUser, err = configString(value); err == nil && !forkAnswerDBUser.MatchString(a.DBUser) {
				err = fmt.Errorf("%q is not an identifier", a.DBUser)
			}
		case "db_max_connections":
			if a.DBMaxConnections, err = configInt(value, 1); err == nil && a.DBMaxConnections > maxForkAnswerDBConnections {
				err = fmt.Errorf("%d out of range 1-%d", a.DBMaxConnections, maxForkAnswerDBConnections)
			}
		default:
			err = fmt.Errorf("unknown key")
		}
		if err != nil {
			return a, fmt.Errorf("%s: %w", key, err)
		}
	}
	if a.Enabled() && len(a.Endpoints) == 0 {
		return a, fmt.Errorf("endpoints: at least one model endpoint is needed when workers > 0")
	}
	if a.Enabled() && a.DBUser == "" {
		return a, fmt.Errorf("db_user: the SELECT-only database user is needed when workers > 0")
	}
	return a, nil
}

func configInt(value any, low int) (int, error) {
	var n int64
	switch v := value.(type) {
	case int:
		n = int64(v)
	case int64:
		n = v
	default:
		return 0, fmt.Errorf("%v is not an integer", value)
	}
	if n < int64(low) || n > 1<<40 {
		return 0, fmt.Errorf("%d out of range", n)
	}
	return int(n), nil
}

func configDuration(value any) (time.Duration, error) {
	text, ok := value.(string)
	if !ok {
		return 0, fmt.Errorf("%v is not a duration string such as \"600s\"", value)
	}
	d, err := time.ParseDuration(text)
	if err != nil || d <= 0 {
		return 0, fmt.Errorf("%q is not a positive duration", text)
	}
	return d, nil
}

func configEndpoints(value any) ([]ForkEndpoint, error) {
	list, ok := value.([]any)
	if !ok || len(list) > maxForkQueryEndpoints {
		return nil, fmt.Errorf("must be a list of at most %d \"host:port\" strings", maxForkQueryEndpoints)
	}
	var out []ForkEndpoint
	seen := map[ForkEndpoint]bool{}
	for _, item := range list {
		text, ok := item.(string)
		host, portText, cut := strings.Cut(text, ":")
		port, err := strconv.Atoi(portText)
		if !ok || !cut || !forkEndpointHost.MatchString(host) || err != nil || port < 1 || port > 65535 ||
			strconv.Itoa(port) != portText {
			return nil, fmt.Errorf("%v is not \"host:port\" with a lowercase host", item)
		}
		e := ForkEndpoint{Host: host, Port: port}
		if seen[e] {
			return nil, fmt.Errorf("%s is listed twice", text)
		}
		seen[e] = true
		out = append(out, e)
	}
	return out, nil
}

// GetForkSidecarConfig returns the fork sidecar configuration.
func (c *Config) GetForkSidecarConfig() ForkSidecarConfig {
	return c.forkSidecar
}
