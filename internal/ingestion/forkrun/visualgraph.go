package forkrun

import (
	"context"
	"errors"
	"fmt"
	"net"
	"net/http"
	"sync"
	"sync/atomic"
	"time"

	"go.uber.org/zap"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/entity"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/visioncanonical"
)

// VisualGraphOutcome is how one dataset visual-graph build ended (VG design §1,
// unit plan U10). The caller writes the build row from it; this file writes no
// ledger row.
type VisualGraphOutcome string

const (
	// VisualGraphSuccess: the fork's build completed and the gateway refused
	// nothing.
	VisualGraphSuccess VisualGraphOutcome = "success"
	// VisualGraphSuperseded: the attempt's inputs changed under it, so it is
	// not a retry and the dataset stays due: the fence refused a mutation
	// because the purge token moved, the dataset row is gone or a purge waits
	// to move the token, or acquire() found the settings generation moved.
	VisualGraphSuperseded VisualGraphOutcome = "superseded"
	// VisualGraphContended: the tenant collection lock stayed with other
	// holders for the whole wait of the fork's acquire().
	VisualGraphContended VisualGraphOutcome = "contended"
	// VisualGraphFailed: any other failure, a failed wipe included.
	VisualGraphFailed VisualGraphOutcome = "failed"
	// VisualGraphLeaseLost: the build lease or the collection-lock hold was
	// lost; another holder may be writing, so nothing is wiped.
	VisualGraphLeaseLost VisualGraphOutcome = "lease_lost"
	// VisualGraphShutdown: the build's context ended for another reason than a
	// lost lease (the ingestor stopping). Nothing is wiped or written here.
	VisualGraphShutdown VisualGraphOutcome = "shutdown"
)

// errVisualGraphPurgePending refuses a build mutation while a purge of the
// dataset waits to bump its token: the purge gets the fence within one
// mutation (VG design §10.1 row 1). The token is about to move, so the fence
// returns it wrapped in forkindex.ErrVisualGraphSuperseded.
var errVisualGraphPurgePending = errors.New("visual graph build mutation refused: a purge of the dataset waits for the fence")

// errVisualGraphContended is the error of a contended build.
var errVisualGraphContended = errors.New("visual graph build: the tenant collection lock stayed with other holders for the whole wait")

var errVisualGraphHoldEnded = errors.New("visual graph build mutation refused: the collection lock is not held")

// vgBuildForwardTimeout bounds one build mutation's token read and forward,
// once its fence lock is held: well inside the fence lock's TTL (vgFenceTTL),
// which is not renewed, and, with the fence wait (vgBuildFenceWait), below the
// fork client's timeout (vgForkClientTimeout), so the child never gives up on
// a mutation Go still runs.
const vgBuildForwardTimeout = 40 * time.Second

// VisualGraphInput is one armed build: the dataset, the purge token and the
// build row it armed, the dataset's documents at the snapshot (the only
// values a row's source_id may name), the task's language and parser_config,
// the model slots (VisionModelConfig exactly when
// visioncanonical.VisualGraphNeedsVision), the fork's text sparse settings,
// the settings fence the collection lock is checked against, the database the
// fence reads and the engine that wipes the dataset's rows.
type VisualGraphInput struct {
	TenantID, KBID     string
	BuildID            string
	Token              string
	Documents          []string
	Language           string
	KBParserConfig     map[string]any
	ModelConfig        visioncanonical.IndexModelConfig
	VisionModelConfig  *visioncanonical.VisionModelConfig
	Settings           worker.Settings
	SettingsGeneration int64
	CurrentGeneration  func(ctx context.Context) (int64, error)
	// VisionGeneration is the dataset's vision generation, read with
	// SettingsGeneration (P-RC267 D2): the build reads that generation's
	// vision collection and its build row carries it.
	VisionGeneration int32
	DB               *gorm.DB
	Engine           engine.DocEngine
}

// VisualGraphInput resolves what a build of the dataset reads before it is
// armed, as a parse run of the dataset resolves it: the profile's
// parser_config as the dataset's, its settings generation and the live one,
// the vision generation read with the settings generation, the dataset's
// language, its embedding model and, exactly when the
// parser_config asks for it (visioncanonical.VisualGraphNeedsVision), the
// vision model of its vision_retrieval_id, and the fork's text sparse
// settings. The caller sets the build row, the token, the documents, the
// database and the engine when it arms the build.
func (r *Runner) VisualGraphInput(ctx context.Context, kb *entity.Knowledgebase) (VisualGraphInput, error) {
	profile, visionGeneration, err := r.Store.ProfileSnapshot(ctx, kb.ID)
	if err != nil {
		return VisualGraphInput{}, fmt.Errorf("fork profile: %w", err)
	}
	if profile == nil || profile.Profile != entity.ForkProfileV1 {
		return VisualGraphInput{}, errors.New("fork profile: dataset has no fork profile")
	}
	_, kbParserConfig := PlanConfigs(profile, nil)
	needs := modelNeeds{}
	if visioncanonical.VisualGraphNeedsVision(kbParserConfig) {
		needs.vision = true
		needs.settings = &visioncanonical.VisionSettings{RetrievalID: effectiveVisionRef(kbParserConfig, kbParserConfig)}
	}
	models, err := admitModels(ctx, r.Models, r.endpointModes(), kb.TenantID, kb, imageDefault{}, needs)
	if err != nil {
		return VisualGraphInput{}, err
	}
	in := VisualGraphInput{TenantID: kb.TenantID, KBID: kb.ID, Language: stringValue(kb.Language), KBParserConfig: kbParserConfig,
		ModelConfig: models.embedding, Settings: worker.Settings{Qdrant: r.QdrantTextSparse},
		SettingsGeneration: profile.SettingsGeneration, VisionGeneration: visionGeneration,
		CurrentGeneration: func(ctx context.Context) (int64, error) { return r.Store.SettingsGeneration(ctx, kb.ID) }}
	if models.vision != nil {
		model := models.vision.model
		in.VisionModelConfig = &model
	}
	return in, nil
}

// VisualGraphRun is one build's account: the outcome, the validated sidecar
// result (nil when the call failed), the 409 reason acquire() last sent, the
// gateway's first refusal and backend failure, whether a graph-row mutation was
// handed to Qdrant and whether the dataset's rows were wiped.
type VisualGraphRun struct {
	Outcome      VisualGraphOutcome
	Result       *visioncanonical.VisualGraphResult
	LeaseRefusal forkindex.VisualGraphLeaseRefusal
	Refusal      error
	Backend      string
	Mutated      bool
	Wiped        bool
}

// visualGraphWiper is the engine's visual-graph wipe; *qdrant.DocEngine
// implements it.
type visualGraphWiper interface {
	WipeVisualGraph(ctx context.Context, index, kbID string) error
}

// VisualGraph runs one dataset's visual-graph build under ctx, the build
// lease's context (forkvg_<kb>, held by the caller): a context ended with a
// lost lease is lease_lost, any other end is shutdown. The fork's build lease
// is answered from the collection lock (VG design V3, V4, R3-3): acquire()
// waits for it within its request, holds it on ctx and checks the settings
// fence under it; release() and the end of the call release it. Every build
// mutation passes the fence (unit plan D-g). No vision runtime lease is taken
// (V10). After a mutation, a superseded, contended or failed build wipes the
// dataset's vg1 rows and verifies none is left; a lost lease or a shutdown
// wipes nothing. The error is nil exactly for success; the outcome is always
// set. The child admission is taken from before the build lease until the
// call returned (its size and parent bytes are the request, one call per
// dataset); a wait ended by the build lease is lease_lost, by a stop
// shutdown, as after the call; the admission's permanent refusal is failed.
func (p *ProcessSidecar) VisualGraph(ctx context.Context, in VisualGraphInput) (VisualGraphRun, error) {
	run := VisualGraphRun{Outcome: VisualGraphFailed}
	wiper, ok := in.Engine.(visualGraphWiper)
	if !ok {
		return run, errors.New("visual graph: the engine has no visual-graph wipe")
	}
	if in.DB == nil || in.CurrentGeneration == nil || p.CollectionLock == nil {
		return run, errors.New("visual graph: no database, settings fence or collection lock is configured")
	}
	// Only a wait error is classified here: a lease lost after the take is
	// the call's outcome, with the reservation released.
	grant, command, err := p.admit(ctx, requestTake("visual_graph", in.KBID, visualGraphRequest(in, TenantCollection(in.TenantID))))
	switch {
	case err == nil:
	case errors.Is(err, errNoChildExclusion), errors.Is(err, ErrChildTooLarge):
		return run, err
	case LeaseLost(ctx, err):
		run.Outcome = VisualGraphLeaseLost
		return run, errors.Join(errLeaseLost, err)
	default:
		run.Outcome = VisualGraphShutdown
		return run, fmt.Errorf("visual graph build stopped: %w", err)
	}
	defer grant.Release()
	collection := TenantCollection(in.TenantID)
	lease := &vgLease{build: ctx, lock: p.tenantLock(collection), fence: func(held context.Context) error {
		return checkSettingsGeneration(held, IndexAttempt{SettingsGeneration: in.SettingsGeneration,
			CurrentGeneration: in.CurrentGeneration})
	}}
	defer lease.releaseHold()
	fence := &vgFence{db: in.DB, kb: in.KBID, token: in.Token, owner: "vg-" + in.BuildID, alive: lease.alive}
	attempt := forkindex.Attempt{TenantID: in.TenantID, Collection: collection, KBID: in.KBID, TaskID: in.BuildID,
		VisionGeneration: in.VisionGeneration, VisualGraph: &forkindex.VisualGraphAttempt{KB: in.KBID, Token: in.Token, Documents: in.Documents,
			Fence: fence.run, Acquire: lease.acquire,
			Extend:  func(context.Context) bool { return lease.alive() },
			Owned:   func(context.Context) bool { return lease.alive() },
			Release: func(context.Context) error { lease.releaseHold(); return nil }}}
	gateway, err := forkindex.New(attempt, p.QdrantURL, p.HTTPClient, p.State, visualGraphCheckpoint{}, p.RemoveObj,
		func() bool { return !lease.alive() })
	if err != nil {
		return run, err
	}
	request := visualGraphRequest(in, collection)
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return run, err
	}
	server := visualGraphServer(gateway)
	served := make(chan struct{})
	go func() {
		defer close(served)
		_ = server.Serve(listener)
	}()
	request.GatewayURL = "http://" + listener.Addr().String()

	result, callErr := visioncanonical.CallVisualGraph(ctx, command, request, p.Limits.VisualGraph)
	stopCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), p.StopTimeout)
	defer cancel()
	stopErr := gateway.Stop(stopCtx)
	if server.Shutdown(stopCtx) != nil {
		_ = server.Close()
	}
	<-served
	if refusal := grant.Refusal(); refusal != nil {
		callErr = refusal
	}
	run.Result, run.Refusal, run.Backend = result, gateway.Refusal(), gateway.BackendFailure()
	run.Mutated, run.LeaseRefusal = gateway.Mutated(), lease.refusal()
	if run.Refusal != nil {
		common.Warn("fork visual-graph gateway refused a sidecar request", zap.String("task_id", in.BuildID),
			zap.String("kb_id", in.KBID), zap.Error(run.Refusal))
	}
	if run.Backend != "" {
		common.Warn("fork visual-graph gateway check failed on a backend", zap.String("task_id", in.BuildID),
			zap.String("kb_id", in.KBID), zap.String("failure", run.Backend))
	}

	var runErr error
	switch {
	case LeaseLost(ctx, callErr) || lease.lost() || (result != nil && result.LeaseLost):
		run.Outcome, runErr = VisualGraphLeaseLost, errors.Join(errLeaseLost, callErr)
	case ctx.Err() != nil:
		run.Outcome, runErr = VisualGraphShutdown, fmt.Errorf("visual graph build stopped: %w", context.Cause(ctx))
	case gateway.Superseded():
		run.Outcome, runErr = VisualGraphSuperseded, forkindex.ErrVisualGraphSuperseded
		if errors.Is(run.Refusal, forkindex.ErrVisualGraphSuperseded) {
			runErr = run.Refusal
		}
	case run.LeaseRefusal == forkindex.VisualGraphLeaseSettings:
		// The settings generation moved since the build read it: its inputs
		// changed, so it is no retry; the dataset stays due.
		run.Outcome, runErr = VisualGraphSuperseded, errors.Join(forkindex.ErrVisualGraphSuperseded, ErrSettingsChanged)
	case run.LeaseRefusal == forkindex.VisualGraphLeaseContended:
		run.Outcome, runErr = VisualGraphContended, errVisualGraphContended
	case callErr == nil && stopErr == nil && result.Status == visioncanonical.VisualGraphOK && run.Refusal == nil &&
		run.Backend == "":
		run.Outcome = VisualGraphSuccess
	default:
		runErr = visualGraphFailure(run, callErr, stopErr)
	}
	switch run.Outcome {
	case VisualGraphSuperseded, VisualGraphContended, VisualGraphFailed:
		if !run.Mutated {
			break
		}
		// Never a partial graph (r1 M7). The wipe runs on the build lease's
		// context: a lease lost meanwhile stops it, since another holder may
		// be writing.
		if wipeErr := wiper.WipeVisualGraph(ctx, collection, in.KBID); wipeErr != nil {
			switch {
			case LeaseLost(ctx, wipeErr):
				run.Outcome, runErr = VisualGraphLeaseLost, errors.Join(errLeaseLost, wipeErr)
			case ctx.Err() != nil:
				run.Outcome, runErr = VisualGraphShutdown, fmt.Errorf("visual graph wipe stopped: %w", context.Cause(ctx))
			default:
				run.Outcome, runErr = VisualGraphFailed, errors.Join(runErr, fmt.Errorf("visual graph wipe: %w", wipeErr))
			}
			break
		}
		run.Wiped = true
	}
	return run, runErr
}

// visualGraphRequest is the build's request.
func visualGraphRequest(in VisualGraphInput, collection string) visioncanonical.VisualGraphRequest {
	return visioncanonical.VisualGraphRequest{Schema: visioncanonical.VisualGraphSchema, RequestID: "vg-" + in.BuildID,
		Scope: visioncanonical.VisualGraphScope{TenantID: in.TenantID, KBID: in.KBID, VisionGeneration: in.VisionGeneration}, Profile: visioncanonical.Profile,
		Task: visioncanonical.VisualGraphTask{ID: in.BuildID, TenantID: in.TenantID, KBID: in.KBID,
			TaskType: visioncanonical.VisualGraphTaskType, Language: in.Language, KBParserConfig: in.KBParserConfig},
		Collection: collection, ModelConfig: in.ModelConfig, VisionModelConfig: in.VisionModelConfig, Settings: in.Settings}
}

// visualGraphServer serves one build's gateway. It sets no whole-request
// ReadTimeout: net/http keeps that read deadline while a handler runs and
// cancels the request's context when it passes, and acquire() legitimately
// waits up to IndexBudget for the collection lock within its request. The
// header read stays bounded; the child's Qdrant client bounds its own calls.
func visualGraphServer(handler http.Handler) *http.Server {
	return &http.Server{Handler: handler, ReadHeaderTimeout: 10 * time.Second}
}

// visualGraphFailure is the error of a failed build: the call's error or the
// fork's own message, the gateway's refusal and backend failure, and a gateway
// that did not stop.
func visualGraphFailure(run VisualGraphRun, callErr, stopErr error) error {
	var errs []error
	switch {
	case callErr != nil:
		errs = append(errs, fmt.Errorf("visual graph call: %w", callErr))
	case run.Result != nil && run.Result.Status != visioncanonical.VisualGraphOK:
		errs = append(errs, fmt.Errorf("visual graph build failed: %s", run.Result.Error))
	}
	if run.Refusal != nil {
		errs = append(errs, fmt.Errorf("gateway refusal: %w", run.Refusal))
	}
	if run.Backend != "" {
		errs = append(errs, errors.New("gateway backend failure: "+run.Backend))
	}
	if stopErr != nil {
		errs = append(errs, fmt.Errorf("stop gateway: %w", stopErr))
	}
	if len(errs) == 0 {
		return errors.New("visual graph build failed")
	}
	return errors.Join(errs...)
}

// vgLease answers the fork's build lease from the tenant collection lock.
// The lock is held exclusive. The wait is bound to the acquire() request (and
// the build lease); the hold to the build lease's context (R3-3), renewed
// until release.
type vgLease struct {
	build context.Context
	lock  SlotLock
	fence func(held context.Context) error

	mu        sync.Mutex
	acquiring bool
	held      context.Context
	release   func()
	released  bool
	wasLost   bool
	sent      forkindex.VisualGraphLeaseRefusal
}

// acquire waits for the collection lock within ctx (at most IndexBudget, and
// no longer than the build lease), then checks the settings fence under it.
// A wait that ends without the lock is "contended"; a moved settings
// generation releases the lock and is "settings". A lock already held answers
// held.
func (l *vgLease) acquire(ctx context.Context) (forkindex.VisualGraphLeaseRefusal, error) {
	l.mu.Lock()
	switch {
	case l.aliveLocked():
		l.mu.Unlock()
		return "", nil
	case l.acquiring:
		l.mu.Unlock()
		return "", errors.New("visual graph: a second acquire while one waits")
	case l.build.Err() != nil:
		l.mu.Unlock()
		return "", fmt.Errorf("visual graph: the build lease ended: %w", context.Cause(l.build))
	}
	l.acquiring = true
	l.mu.Unlock()
	defer func() {
		l.mu.Lock()
		l.acquiring = false
		l.mu.Unlock()
	}()
	waitCtx, cancel := context.WithTimeout(ctx, IndexBudget)
	defer cancel()
	stop := context.AfterFunc(l.build, cancel)
	defer stop()
	held, release, err := l.lock.exclusiveSplit(waitCtx, l.build)
	if err != nil {
		timedOut := errors.Is(waitCtx.Err(), context.DeadlineExceeded) && ctx.Err() == nil && l.build.Err() == nil
		if errors.Is(err, ErrLeaseUnavailable) || timedOut {
			return l.refuse(forkindex.VisualGraphLeaseContended), nil
		}
		return "", fmt.Errorf("collection lock: %w", err)
	}
	if err := l.fence(held); err != nil {
		release()
		if errors.Is(err, ErrSettingsChanged) {
			return l.refuse(forkindex.VisualGraphLeaseSettings), nil
		}
		return "", err
	}
	l.mu.Lock()
	if l.held != nil && errors.Is(context.Cause(l.held), errLeaseLost) {
		l.wasLost = true
	}
	l.held, l.release, l.released = held, release, false
	l.mu.Unlock()
	return "", nil
}

func (l *vgLease) refuse(reason forkindex.VisualGraphLeaseRefusal) forkindex.VisualGraphLeaseRefusal {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.sent = reason
	return reason
}

// refusal is the 409 reason acquire() last sent ("" when none).
func (l *vgLease) refusal() forkindex.VisualGraphLeaseRefusal {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.sent
}

// alive reports whether the collection lock is held, its hold alive and the
// build lease alive: the stand-in's owned() and extend(), and the gateway's
// admission of mutations.
func (l *vgLease) alive() bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.aliveLocked()
}

func (l *vgLease) aliveLocked() bool {
	return l.held != nil && !l.released && l.held.Err() == nil && l.build.Err() == nil
}

// lost reports whether a hold of the collection lock ended because its
// renewal failed.
func (l *vgLease) lost() bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.wasLost || (l.held != nil && errors.Is(context.Cause(l.held), errLeaseLost))
}

// releaseHold releases the collection lock; idempotent.
func (l *vgLease) releaseHold() {
	l.mu.Lock()
	release := l.release
	if release == nil || l.released {
		l.mu.Unlock()
		return
	}
	l.released = true
	l.mu.Unlock()
	release()
}

// vgFence is the build-mutation fence (unit plan D-g, VG design §10.1 rows 1
// and 4): no purge pending, then the dataset's fence lock (vgBuildFenceWait),
// then the purge token and the dataset row read in a transaction opened under
// it and one forward, both bounded by vgBuildForwardTimeout.
type vgFence struct {
	db               *gorm.DB
	kb, token, owner string
	alive            func() bool
	calls            atomic.Int64
}

func (f *vgFence) run(ctx context.Context, forward func(context.Context) error) error {
	pending, err := BumpPending(ctx, f.kb)
	if err != nil {
		return err
	}
	if pending {
		return fmt.Errorf("%w: %w", forkindex.ErrVisualGraphSuperseded, errVisualGraphPurgePending)
	}
	lock, err := vgBuildFenceLocks(f.kb, fmt.Sprintf("%s-%d", f.owner, f.calls.Add(1)))
	if err != nil {
		return fmt.Errorf("visual graph fence of dataset %s: %w", f.kb, err)
	}
	acquired, err := lock.AcquireWithin(ctx)
	if err != nil {
		return fmt.Errorf("visual graph fence of dataset %s: %w", f.kb, err)
	}
	if !acquired {
		return fmt.Errorf("visual graph fence of dataset %s: %w", f.kb, ErrLeaseUnavailable)
	}
	defer lock.Release(context.WithoutCancel(ctx))
	heldCtx, cancel := context.WithTimeout(ctx, vgBuildForwardTimeout)
	defer cancel()
	var token string
	var exists bool
	// A new transaction, opened after the fence is held (§10.1 row 4): it sees
	// every bump committed before the fence was released to this mutation.
	if err := f.db.WithContext(heldCtx).Transaction(func(tx *gorm.DB) error {
		var err error
		token, exists, err = dao.ReadFence(heldCtx, tx, f.kb)
		return err
	}); err != nil {
		return fmt.Errorf("visual graph fence of dataset %s: %w", f.kb, err)
	}
	if !exists {
		return fmt.Errorf("%w: dataset %s is gone", forkindex.ErrVisualGraphSuperseded, f.kb)
	}
	if token != f.token {
		return fmt.Errorf("%w: the purge token of dataset %s moved", forkindex.ErrVisualGraphSuperseded, f.kb)
	}
	// The collection-lock hold may have ended during the fence wait.
	if !f.alive() {
		return forkindex.Verdict(errVisualGraphHoldEnded)
	}
	return forward(heldCtx)
}

// visualGraphCheckpoint refuses the task checkpoint: the build row's chunk_ids
// is Go's verdict (the gateway admits no checkpoint route on a visual-graph
// attempt).
type visualGraphCheckpoint struct{}

var errVisualGraphCheckpoint = errors.New("forkindex: a visual-graph build has no chunk checkpoint")

func (visualGraphCheckpoint) ChunkIDs(context.Context, string) (*string, error) {
	return nil, errVisualGraphCheckpoint
}

func (visualGraphCheckpoint) SetChunkIDs(context.Context, string, *string) error {
	return errVisualGraphCheckpoint
}
