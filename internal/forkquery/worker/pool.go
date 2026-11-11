// Package worker runs the fork's long-lived sidecar workers on one frame
// protocol: the query worker (vision_sidecar/QUERY.md, fork-query.v1), the
// settings validator (vision_sidecar/VALIDATE.md, fork-validate.v1) and the
// answer worker (vision_sidecar/ANSWER.md, fork-answer.v1, streamed). Workers are
// children of the API process, started at API start and replaced after any
// failure. The parent owns every budget: the start-up budget, each request's
// deadline (queue wait included) and the resident size bound; a request never
// shares a worker with another. A Contract names what differs per worker kind.
package worker

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"path/filepath"
	"regexp"
	"sync"
	"sync/atomic"
	"time"

	"ragflow/internal/common"

	"go.uber.org/zap"
)

// ErrBusy reports that every worker is busy and the queue is full.
var ErrBusy = errors.New("worker: all workers busy and the queue is full")

// ErrStopped reports a pool that was stopped.
var ErrStopped = errors.New("worker: pool stopped")

// ErrQueueTimeout reports a request that waited Config.QueueTimeout for a
// worker without getting one.
var ErrQueueTimeout = errors.New("worker: no worker became free within the queue timeout")

// ErrNotStarted reports that no worker has ever reached ready within the
// start-up budget of the request's wait (plan q1d3 v2 A10): the pool is
// still starting, or cannot start.
var ErrNotStarted = errors.New("worker: no worker has started")

// Endpoint is one [host, port] of the start frame's allow list.
type Endpoint struct {
	Host string
	Port int
}

func (e Endpoint) MarshalJSON() ([]byte, error) { return json.Marshal([]any{e.Host, e.Port}) }

// QdrantSettings is the fork's text sparse triple (fork_sidecar.qdrant_text_sparse,
// production's service_conf.yaml qdrant keys; the sidecar admits exactly those values).
type QdrantSettings struct {
	SparseModel        string `json:"sparse_model"`
	SparseVocabSize    int64  `json:"sparse_vocab_size"`
	TextIndexTokenizer string `json:"text_index_tokenizer"`
}

// Settings are the fork settings a sidecar mode sets before it runs the fork:
// the "settings" of the query start frame and of the index request, read by
// one validator (canonical_bootstrap.read_settings).
type Settings struct {
	Qdrant QdrantSettings `json:"qdrant"`
}

// Contract is what differs between worker kinds on the shared frames: the
// start frame, the protocol the ready frame announces, and the worker's stderr
// name (its lines read "<name>: <code>").
type Contract interface {
	Frame() ([]byte, error)
	Protocol() string
	Name() string
}

// workerName is the stderr name grammar.
var workerName = regexp.MustCompile(`^[a-z][a-z-]{0,62}$`)

// QueryProtocol is the query worker's wire version (QUERY.md).
const QueryProtocol = "fork-query.v1"

// Start is the query worker's start frame (QUERY.md "start").
type Start struct {
	GatewayURL string
	Allow      []Endpoint
	Qdrant     QdrantSettings
}

func (s Start) Frame() ([]byte, error) {
	return json.Marshal(map[string]any{"type": "start", "gateway_url": s.GatewayURL, "allow": s.Allow,
		"settings": Settings{Qdrant: s.Qdrant}})
}

func (Start) Protocol() string { return QueryProtocol }

func (Start) Name() string { return "canonical-query" }

// ProbeProtocol is the probe worker's wire version (vision_sidecar/PROBE.md).
const ProbeProtocol = "fork-probe.v1"

// ProbeStart is the probe worker's start frame: the query worker's frame,
// another protocol and stderr name.
type ProbeStart struct{ Start }

func (ProbeStart) Protocol() string { return ProbeProtocol }

func (ProbeStart) Name() string { return "canonical-probe" }

// Config is trusted configuration. Env is the child's whole environment.
type Config struct {
	Executable string
	Args       []string
	Env        []string
	Dir        string
	Start      Contract
	// Workers is the number of processes (fork_sidecar.query_workers, >= 1).
	Workers int
	// Queue is how many requests may wait beyond the busy workers.
	Queue int
	// StartupBudget bounds start frame to ready.
	StartupBudget time.Duration
	// MaxRSSBytes bounds a worker's resident size; RSSInterval is how often a
	// running request checks it.
	MaxRSSBytes int64
	RSSInterval time.Duration
	// StopGrace is how long Stop waits for a worker to end after EOF.
	StopGrace time.Duration
	// CheckAnswer, when set, validates a result frame's whole shape; a frame
	// it rejects is a protocol error that ends the worker (QUERY.md).
	CheckAnswer func(answer []byte) error
	// CheckTerminal, when set, validates a streamed request's terminal frame
	// (Stream); a frame it rejects is a protocol error that ends the worker.
	CheckTerminal func(terminal []byte) error
	// StreamFrames are the frame types besides "event" that Stream relays to
	// its onFrame (the answer protocol's liveness frames); any other type is a
	// protocol error. They are read under MaxResultFrame.
	StreamFrames []string
	// QueueTimeout bounds a request's wait for a free worker (not its
	// computation); 0 leaves the wait to the request's context.
	QueueTimeout time.Duration
	// RestartBackoff and MaxRestartBackoff space failed starts.
	RestartBackoff    time.Duration
	MaxRestartBackoff time.Duration
}

func (c *Config) validate() error {
	switch {
	case !filepath.IsAbs(c.Executable), c.Dir != "" && !filepath.IsAbs(c.Dir):
		return errors.New("worker: executable and dir must be absolute")
	case c.Start == nil || c.Start.Protocol() == "" || !workerName.MatchString(c.Start.Name()):
		return errors.New("worker: invalid contract")
	case c.Workers < 1, c.Queue < 0, c.QueueTimeout < 0, c.StartupBudget <= 0, c.MaxRSSBytes <= 0, c.RSSInterval <= 0,
		c.StopGrace <= 0, c.RestartBackoff <= 0, c.MaxRestartBackoff < c.RestartBackoff:
		return errors.New("worker: invalid bounds")
	}
	return nil
}

// Pool hands one idle worker to each request.
type Pool struct {
	cfg    Config
	start  []byte
	name   string
	ctx    context.Context
	cancel context.CancelFunc
	// idle passes a ready worker from its slot to one request.
	idle chan *lease
	// admit bounds the requests inside Call (busy + queued).
	admit chan struct{}
	wg    sync.WaitGroup
	mu    sync.Mutex
	live  map[*process]bool
	// everReady is set once any slot has reached ready; until then a request
	// waits at most StartupBudget for a worker.
	everReady atomic.Bool
	// generation counts the workers that reached ready (Generation).
	generation atomic.Uint64
}

// Generation is how many workers have reached ready since the pool was
// created: it changes exactly when a (re)started worker becomes ready, so a
// caller can cache what a worker answers for its whole life (the probe pool's
// symbol_maps, wp9_design.md §3.3a). 0 before any worker is ready.
func (p *Pool) Generation() uint64 { return p.generation.Load() }

// lease is one worker lent to one request; back returns it to its slot.
type lease struct {
	p    *process
	back chan struct{}
}

// NewPool validates cfg; Start launches the workers.
func NewPool(cfg Config) (*Pool, error) {
	if err := cfg.validate(); err != nil {
		return nil, err
	}
	start, err := cfg.Start.Frame()
	if err != nil {
		return nil, err
	}
	ctx, cancel := context.WithCancel(context.Background())
	return &Pool{cfg: cfg, start: start, name: cfg.Start.Name(), ctx: ctx, cancel: cancel, idle: make(chan *lease),
		admit: make(chan struct{}, cfg.Workers+cfg.Queue), live: map[*process]bool{}}, nil
}

// Start launches the worker slots in the background. Requests arriving before
// a worker is ready wait within their own deadline.
func (p *Pool) Start() {
	for i := 0; i < p.cfg.Workers; i++ {
		p.wg.Add(1)
		go p.slot(i)
	}
}

// Stop ends every worker and waits for the slots.
func (p *Pool) Stop() {
	p.cancel()
	p.mu.Lock()
	for w := range p.live {
		go w.stop(p.cfg.StopGrace)
	}
	p.mu.Unlock()
	p.wg.Wait()
}

// slot keeps one worker alive: start, lend, replace.
func (p *Pool) slot(index int) {
	defer p.wg.Done()
	backoff := p.cfg.RestartBackoff
	for p.ctx.Err() == nil {
		w, err := spawn(p.ctx, &p.cfg, p.start)
		if err != nil {
			common.Warn("fork worker start failed", zap.String("worker", p.name), zap.Int("slot", index), zap.Error(err))
			select {
			case <-time.After(backoff):
			case <-p.ctx.Done():
				return
			}
			backoff = min(2*backoff, p.cfg.MaxRestartBackoff)
			continue
		}
		backoff = p.cfg.RestartBackoff
		w.generation = p.generation.Add(1)
		p.everReady.Store(true)
		fields := []zap.Field{zap.String("worker", p.name), zap.Int("slot", index), zap.Float64("import_seconds", w.ready.ImportSeconds),
			zap.Int64("rss_bytes", w.ready.RSSBytes)}
		if len(w.ready.Masked) > 0 {
			// The answer worker's narrowing result (ANSWER.md "ready"): its own logs go to /dev/null.
			fields = append(fields, zap.String("masked", string(w.ready.Masked)))
		}
		common.Info("fork worker ready", fields...)
		p.track(w, true)
		p.serve(w)
		p.track(w, false)
		w.stop(p.cfg.StopGrace)
		if code := w.code(); code != "" {
			common.Warn("fork worker ended", zap.String("worker", p.name), zap.Int("slot", index), zap.String("stderr", code))
		}
	}
}

// serve lends w to one request at a time until it dies or the pool stops.
func (p *Pool) serve(w *process) {
	l := &lease{p: w, back: make(chan struct{}, 1)}
	for w.alive() {
		select {
		case p.idle <- l:
		case <-w.exited:
			return
		case <-p.ctx.Done():
			return
		}
		<-l.back
	}
}

func (p *Pool) track(w *process, on bool) {
	p.mu.Lock()
	defer p.mu.Unlock()
	if on {
		p.live[w] = true
		if p.ctx.Err() != nil {
			go w.stop(p.cfg.StopGrace)
		}
	} else {
		delete(p.live, w)
	}
}

// Call sends one request frame to an idle worker and returns its answer
// frame. ctx bounds the wait for a worker and the computation; when it ends
// the worker is killed and replaced. While no worker has ever reached ready,
// the wait is also bounded by StartupBudget (ErrNotStarted). Every error is
// the lab's (busy, deadline, not started, crash, protocol, memory), never a
// fork answer.
func (p *Pool) Call(ctx context.Context, request []byte) ([]byte, error) {
	answer, _, err := p.CallGeneration(ctx, request)
	return answer, err
}

// CallGeneration is Call that also answers the Generation the answering
// worker reached ready as (0 when no worker answered): what a worker answers
// for its whole life can be cached under it (wp9_design.md §3.3a).
func (p *Pool) CallGeneration(ctx context.Context, request []byte) ([]byte, uint64, error) {
	var generation uint64
	answer, err := p.run(ctx, request, func(w *process, requestID string) ([]byte, error) {
		generation = w.generation
		answer, err := w.call(ctx, request, p.cfg.MaxRSSBytes, p.cfg.RSSInterval)
		if err == nil {
			// QUERY.md: the answer is this request's result frame; anything else (a
			// fatal frame, another request's answer, an extra frame) is a protocol
			// error that ends the worker.
			var got frameHead
			if json.Unmarshal(answer, &got) != nil || got.Type != "result" || got.RequestID != requestID {
				w.kill()
				answer, err = nil, fmt.Errorf("%w: answer is not the request's result frame (%s)", ErrProtocol, w.code())
			} else if p.cfg.CheckAnswer != nil {
				if cerr := p.cfg.CheckAnswer(answer); cerr != nil {
					w.kill()
					answer, err = nil, fmt.Errorf("%w: malformed result frame: %v", ErrProtocol, cerr)
				}
			}
		}
		return answer, err
	})
	if err != nil {
		return nil, 0, err
	}
	return answer, generation, nil
}

// Stream sends one request frame and relays the worker's frames until its
// terminal frame, which it returns (ANSWER.md "Frames"). onFrame receives the
// bytes of every event frame and every Config.StreamFrames frame in order; an
// onFrame error ends the call and kills the worker. Admission, queueing,
// deadlines and the error set are Call's; a frame out of order, another
// request's frame, a fatal or unknown frame, an event over MaxEventFrame and a
// terminal frame CheckTerminal rejects are protocol errors that end the
// worker. A terminal frame announcing retirement ends the worker before it can
// be lent again.
func (p *Pool) Stream(ctx context.Context, request []byte, onFrame func(frame []byte) error) ([]byte, error) {
	return p.run(ctx, request, func(w *process, requestID string) ([]byte, error) {
		return w.stream(ctx, request, requestID, p.cfg.CheckTerminal, p.cfg.StreamFrames, onFrame, p.cfg.MaxRSSBytes,
			p.cfg.RSSInterval)
	})
}

// run admits one request, waits for an idle live worker within ctx (and the
// start-up budget while no worker has ever been ready) and lends it to use,
// once; the worker returns to its slot when use returns.
func (p *Pool) run(ctx context.Context, request []byte, use func(w *process, requestID string) ([]byte, error)) ([]byte, error) {
	if len(request) == 0 || len(request) > MaxRequestFrame {
		return nil, fmt.Errorf("%w: request of %d bytes", errFrameSize, len(request))
	}
	select {
	case p.admit <- struct{}{}:
	default:
		return nil, ErrBusy
	}
	defer func() { <-p.admit }()
	var head frameHead
	if json.Unmarshal(request, &head) != nil || head.RequestID == "" {
		return nil, fmt.Errorf("%w: request frame without request_id", ErrProtocol)
	}
	var startup, queue <-chan time.Time
	if !p.everReady.Load() {
		timer := time.NewTimer(p.cfg.StartupBudget)
		defer timer.Stop()
		startup = timer.C
	}
	if p.cfg.QueueTimeout > 0 {
		timer := time.NewTimer(p.cfg.QueueTimeout)
		defer timer.Stop()
		queue = timer.C
	}
	for {
		var l *lease
		select {
		case l = <-p.idle:
		case <-ctx.Done():
			return nil, contextFailure(ctx)
		case <-queue:
			return nil, ErrQueueTimeout
		case <-startup:
			if p.everReady.Load() {
				startup = nil // a worker became ready meanwhile: the request's own deadline applies
				continue
			}
			return nil, ErrNotStarted
		case <-p.ctx.Done():
			return nil, ErrStopped
		}
		if !l.p.alive() {
			l.back <- struct{}{}
			continue
		}
		if ctx.Err() != nil {
			// select chose the idle worker over the ended context: hand it back unused.
			l.back <- struct{}{}
			return nil, contextFailure(ctx)
		}
		return lend(l, head.RequestID, use)
	}
}

// contextFailure is a request's error when its context ends: ErrDeadline for
// a deadline or a cancel without a cause, else the caller's cancel cause (the
// fork chat turn names why it cancelled and dispatches on that cause).
func contextFailure(ctx context.Context) error {
	cause := context.Cause(ctx)
	if cause == nil || errors.Is(cause, context.DeadlineExceeded) || errors.Is(cause, context.Canceled) {
		return fmt.Errorf("%w: %v", ErrDeadline, ctx.Err())
	}
	return cause
}

// lend runs use on the leased worker and returns the lease to its slot, also
// when use panics (the slot would otherwise wait for it forever).
func lend(l *lease, requestID string, use func(w *process, requestID string) ([]byte, error)) ([]byte, error) {
	defer func() { l.back <- struct{}{} }()
	return use(l.p, requestID)
}

// frameHead is what the pool reads of a frame.
type frameHead struct {
	Type      string `json:"type"`
	RequestID string `json:"request_id"`
}

// streamHead is what the pool reads of a streamed frame (ANSWER.md "Frames").
type streamHead struct {
	Type      string `json:"type"`
	RequestID string `json:"request_id"`
	Seq       int64  `json:"seq"`
	Retire    *bool  `json:"retire"`
}
