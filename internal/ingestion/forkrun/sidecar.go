package forkrun

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"sort"
	"strings"
	"time"

	"go.uber.org/zap"

	"ragflow/internal/common"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/visioncanonical"
)

// Limits are the per-mode sidecar bounds.
type Limits struct {
	Plan, Canonical, Index, Enrich, VisualGraph, Abstain visioncanonical.Limits
}

// Sidecar bounds. Sources follow canonical.py MAX_SOURCE (512 MiB, the
// fork's DOC_MAXIMUM_SIZE in the sidecar; a source above largeSource is read
// under the large-source gate); budgets follow canonical_bootstrap.BUDGETS
// (the fork's own build_chunks and task timeouts) with margin for process
// start and teardown, so the sidecar's own deadline always fires first.
const (
	maxSource  = 512 << 20
	maxRequest = (maxSource+2)/3*4 + 8<<20 // base64 source plus the envelope, as canonical.py MAX_INPUT
	// maxResult is the canonical result cap, which an index request's chunks can carry.
	maxResult = 64 << 20
	// maxIndexRequest is index mode's own cap: the base64 source (vision ranges
	// carry it), the chunks the canonical result can hold, and the envelope.
	// Paired with canonical_index.py INDEX_MAX_INPUT (791,325,356).
	maxIndexRequest = (maxSource+2)/3*4 + maxResult + 8<<20
	PlanBudget      = 150*time.Second + 20*time.Second
	CanonicalBudget = 80*time.Minute + time.Minute
	IndexBudget     = 3*time.Hour + time.Minute
	// VisualGraphBudget bounds one dataset visual-graph build:
	// canonical_bootstrap.BUDGETS["visual_graph"] (24 h, which includes the
	// collection-lock wait) with the index call's margin.
	VisualGraphBudget = 24*time.Hour + time.Minute
)

// SidecarLimits are the bounds of one sidecar call with the given budget.
func SidecarLimits(timeout time.Duration) visioncanonical.Limits {
	return visioncanonical.Limits{MaxRequestBytes: maxRequest, MaxResultBytes: maxResult, MaxSourceBytes: maxSource,
		MaxObjectBytes: forkindex.MaxObjectBytes, MaxTotalObjectBytes: 64 << 20, MaxChunks: 10000, MaxObjects: 2048,
		MaxIdentifierBytes: 255, MaxJSONDepth: 64, MaxNumberBytes: 4300, MaxStderrBytes: 64 << 10, Timeout: timeout}
}

// IndexLimits are the bounds of one index-mode call: SidecarLimits with the
// index request cap.
func IndexLimits(timeout time.Duration) visioncanonical.Limits {
	limits := SidecarLimits(timeout)
	limits.MaxRequestBytes = maxIndexRequest
	return limits
}

// ProcessLimits are the per-mode limits the ingestor runs the sidecar with.
func ProcessLimits() Limits {
	return Limits{Plan: SidecarLimits(PlanBudget), Canonical: SidecarLimits(CanonicalBudget), Index: IndexLimits(IndexBudget),
		Enrich: SidecarLimits(EnrichBudget), VisualGraph: SidecarLimits(VisualGraphBudget), Abstain: SidecarLimits(AbstainBudget)}
}

// VisionRuntimeLease is the lab-wide lease on the shared Jina runtime (operator
// decision 2026-10-07: at most one vision range in flight, because the lab
// shares production's jina-hf-runtime; operator decision 2026-11-08: up to
// fork_sidecar.vision_slots ranges, each holding one slot of it). A range with
// vision holds it for its whole index call; the order is run lease (L24), then
// the large-source gate (LargeSourceLease, a document above largeSource
// only), then this lease, then the tenant lock forkindex_<collection> (rebase
// invariant L26).
const VisionRuntimeLease = "fork_vision_runtime"

// VisionWait bounds the wait for the vision runtime lease. One holder keeps it
// for at most its index call, whose own deadline is IndexBudget, so a single
// waiter always outlasts one holder; with several waiters the unfair lock may
// let one starve, and its range then fails before any write with
// ErrVisionRuntimeBusy and is retried by redelivery or a rerun.
const VisionWait = IndexBudget

// ErrVisionRuntimeBusy reports that the vision runtime lease stayed with other
// ranges for the whole wait. The range failed before any write.
var ErrVisionRuntimeBusy = errors.New("fork profile: vision runtime lease not acquired in time")

// ErrVisionSettingsUnrecorded reports an existing vision collection whose
// dataset has no recorded create-time settings; nothing is inferred from the
// incoming range.
var ErrVisionSettingsUnrecorded = errors.New("fork profile: vision collection exists without recorded vision settings")

// VisionSettingsMismatch reports a range whose effective vision settings differ
// from the ones the dataset's vision collection was created with.
type VisionSettingsMismatch struct {
	Key, Recorded, Requested string
}

func (e *VisionSettingsMismatch) Error() string {
	return fmt.Sprintf("fork profile: vision setting %s is %q, the dataset's vision collection was created with %q", e.Key, e.Requested, e.Recorded)
}

// TenantCollection is the tenant's text collection ("ragflow_<tenant_id>",
// the fork's index_name), which every index call of the tenant writes.
func TenantCollection(tenantID string) string { return "ragflow_" + tenantID }

// IndexLockKey is the base key of the slotted lock an index call holds for its
// collection, forkindex_<collection> (rebase invariant L26); every index call
// of a tenant holds a slot of forkindex_ragflow_<tenant_id>, slot 0 with one
// slot. Enrichment, the visual-graph build and the dataset settings route
// (before a vision-setting change, Gate F F-f) hold it exclusive.
func IndexLockKey(collection string) string { return "forkindex_" + collection }

// SettingsLockWait bounds the settings route's try-acquire of the tenant's
// index lock: a holder is an index call that may run for IndexBudget, so the
// route refuses by name instead of waiting for it.
const SettingsLockWait = 5 * time.Second

// ErrSettingsChanged fails a run whose dataset's vision settings changed
// after the run read its configuration: every index call compares the
// settings generation the run started with against the dataset's current one
// under the tenant lock, before the gateway exists (Gate F F-f, plan v2.2
// "Fence").
var ErrSettingsChanged = errors.New("dataset vision settings changed during the run; re-run")

// ProcessSidecar runs the sidecar as a local child process per call (operator
// decision 2026-10-04: Python is bundled in the app image). Index calls serve
// a forkindex gateway on a loopback port for the call's duration. Every call
// takes Admission around its child, before any Kvrocks lease (admission.go,
// rebase invariant L26).
type ProcessSidecar struct {
	Command visioncanonical.Command
	Limits  Limits
	// Admission is the process's child admission, required: without it every
	// call fails before its child.
	Admission *ChildAdmission
	// Gateway collaborators.
	QdrantURL  string
	HTTPClient *http.Client
	State      forkindex.StateStore
	Tasks      forkindex.TaskCheckpoint
	RemoveObj  forkindex.ObjectRemover
	// CollectionLock returns the lock on one key of a tenant collection's
	// slotted lock (IndexLockKey), waiting up to wait. An index call holds it
	// for the whole call: shared on a ready collection, exclusive otherwise.
	CollectionLock func(key string, wait time.Duration) Lock
	// VisionLock returns the lock on one key of the lab-wide vision runtime
	// lease (VisionRuntimeLease), waiting up to wait. A range with vision
	// cannot run without it.
	VisionLock func(key string, wait time.Duration) Lock
	// IndexSlots and VisionSlots are fork_sidecar.index_slots and
	// vision_slots: how many index calls of one tenant collection, and how
	// many vision ranges, run at once. Zero is one.
	IndexSlots, VisionSlots int
	LockTTL                 time.Duration
	LockRenewEvery          time.Duration
	// StopTimeout bounds the wait for in-flight gateway mutations.
	StopTimeout time.Duration
}

// Plan runs plan mode. Its size n is the base64 source length, its parent
// bytes the same (the marshal inside CallPlan).
func (p *ProcessSidecar) Plan(ctx context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
	n := int64(len(request.Source.BytesB64))
	take := childTake{Kind: "plan", DocID: request.Scope.DocID, N: n, ParentBytes: n}
	if holder := admissionCallOf(ctx).holder; holder != nil {
		take.Payload = holder.payload(func() { request.Source.BytesB64 = "" }, func(b64 string) { request.Source.BytesB64 = b64 })
	}
	grant, command, err := p.admit(ctx, take)
	if err != nil {
		return nil, err
	}
	defer grant.Release()
	result, err := visioncanonical.CallPlan(ctx, command, request, p.Limits.Plan)
	if refusal := grant.Refusal(); refusal != nil {
		return nil, refusal
	}
	return result, err
}

// CanonicalWorkdirEnv carries a canonical call's Docling working directory to
// its child (canonical_bootstrap.CANONICAL_WORKDIR_ENV).
const CanonicalWorkdirEnv = "FORK_CANONICAL_WORKDIR"

// Canonical runs one range's canonical mode. A non-empty workdir reaches the
// child in CanonicalWorkdirEnv on a per-call copy of the command, so
// concurrent calls never share one environment. Its size n is the
// document's base64 source length, carried on the context by the runner
// (the request is marshalled bytes); its parent bytes 3.75 x the request,
// its tmpfs bytes the Docling copy; a look-ahead call is tryOnce.
func (p *ProcessSidecar) Canonical(ctx context.Context, request []byte, expected visioncanonical.Expected, workdir string) (*visioncanonical.Result, error) {
	call := admissionCallOf(ctx)
	if call.n <= 0 {
		return nil, errNoCanonicalSize
	}
	take := childTake{Kind: "canonical", DocID: expected.Scope.DocID, N: call.n, ParentBytes: canonicalParentBytes(int64(len(request))),
		TmpBytes: canonicalTmpBytes(call.n), Workdir: workdir}
	if call.holder != nil && call.rebuild != nil {
		var rebuildErr error
		take.Payload = call.holder.payload(func() { request = nil }, func(b64 string) {
			request, rebuildErr = call.rebuild(visioncanonical.Source{Name: call.holder.name, SHA256: call.holder.sha, BytesB64: b64})
		})
		restore := take.Payload.Restore
		take.Payload.Restore = func(ctx context.Context) error {
			if err := restore(ctx); err != nil {
				return err
			}
			return rebuildErr
		}
	}
	grant, command, err := p.admit(ctx, take)
	if err != nil {
		return nil, err
	}
	defer grant.Release()
	if workdir != "" {
		command.Env = append(append(make([]string, 0, len(p.Command.Env)+1), p.Command.Env...), CanonicalWorkdirEnv+"="+workdir)
	}
	result, err := visioncanonical.Call(ctx, command, request, expected, p.Limits.Canonical)
	if refusal := grant.Refusal(); refusal != nil {
		return nil, refusal
	}
	return result, err
}

// Index runs one range's index mode. The gateway admits exactly the range's
// rows and objects; on any failure it is stopped (in-flight mutations drained)
// and compensated before the error returns. A range with vision takes the
// vision runtime lease before the tenant lock, under one cancel context; the
// child admission is taken before either, and outlives both. Its size n is
// the base64 source length (a vision range carries it) plus the chunk cap
// every index request is bounded by; its parent bytes the request (the
// source, the chunks and the task) the boundary marshals.
func (p *ProcessSidecar) Index(ctx context.Context, request visioncanonical.IndexRequest, attempt IndexAttempt) (*visioncanonical.IndexResult, error) {
	vision := attempt.Vision
	if (vision != nil) != (request.VisionModelConfig != nil) {
		return nil, errors.New("index: the request and the attempt disagree on vision")
	}
	if (attempt.Chat != nil) != (request.ChatModelConfig != nil) {
		return nil, errors.New("index: the request and the attempt disagree on the chat model")
	}
	var b64 int64
	if request.Source != nil {
		b64 = int64(len(request.Source.BytesB64))
	}
	parent := b64 + int64(len(request.Task))
	for _, chunk := range request.Chunks {
		parent += int64(len(chunk))
	}
	take := childTake{Kind: "index", DocID: attempt.DocID, N: b64 + maxResult, ParentBytes: parent}
	if holder := admissionCallOf(ctx).holder; holder != nil && request.Source != nil {
		take.Payload = holder.payload(func() { request.Source.BytesB64 = "" }, func(b64 string) { request.Source.BytesB64 = b64 })
	}
	grant, command, err := p.admit(ctx, take)
	if err != nil {
		return nil, err
	}
	defer grant.Release()
	runCtx := ctx
	if vision != nil {
		if p.VisionLock == nil {
			return nil, errors.New("index: no vision runtime lease is configured")
		}
		visionLease := SlotLock{Key: VisionRuntimeLease, Locks: p.VisionLock, Wait: VisionWait, TTL: p.LockTTL, RenewEvery: p.LockRenewEvery}
		leased, releaseVision, err := visionLease.Shared(ctx, max(p.VisionSlots, 1))
		if errors.Is(err, ErrLeaseUnavailable) {
			return nil, ErrVisionRuntimeBusy
		}
		if err != nil {
			return nil, fmt.Errorf("vision runtime lease: %w", err)
		}
		defer releaseVision()
		runCtx = leased
		// Under the lease (a waiting range touches nothing) and before the
		// tenant lock, any write or any render. A run whose settings changed
		// after it read them fails as such, not as the mismatch its stale
		// settings would meet; the fence is checked again under the tenant
		// lock.
		if err := checkSettingsGeneration(runCtx, attempt); err != nil {
			return nil, leaseError(runCtx, err)
		}
		if err := p.earlySettingsCheck(runCtx, vision); err != nil {
			// A change committed after the check above shows as a mismatch:
			// read the generation again and report it as the settings change
			// it is (review_f_f_fix N5).
			var mismatch *VisionSettingsMismatch
			if errors.As(err, &mismatch) {
				if fence := checkSettingsGeneration(runCtx, attempt); errors.Is(fence, ErrSettingsChanged) {
					return nil, fence
				}
			}
			return nil, err
		}
	}
	held, release, shared, err := p.holdTenant(runCtx, attempt)
	if err != nil {
		return nil, fmt.Errorf("collection lock: %w", err)
	}
	defer release()
	// The settings fence: under the tenant lock a settings change cannot
	// commit, so a generation equal to the run's holds for the whole call.
	if err := checkSettingsGeneration(held, attempt); err != nil {
		return nil, leaseError(held, err)
	}

	gateway, err := p.newGateway(attempt, func() bool { return held.Err() != nil })
	if err != nil {
		return nil, err
	}
	gateway.Shared = shared
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return nil, err
	}
	server := &http.Server{Handler: gateway, ReadHeaderTimeout: 10 * time.Second, ReadTimeout: 2 * time.Minute}
	served := make(chan struct{})
	go func() {
		defer close(served)
		_ = server.Serve(listener)
	}()
	request.GatewayURL = "http://" + listener.Addr().String()

	result, callErr := visioncanonical.CallIndex(held, command, request, p.Limits.Index)
	stopCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), p.StopTimeout)
	defer cancel()
	stopErr := gateway.Stop(stopCtx)
	if server.Shutdown(stopCtx) != nil {
		_ = server.Close()
	}
	<-served
	// A lost lease cancels the call; report it as such, never as a user stop
	// (upstream maps context.Canceled to STOPPED). A child killed while it was
	// the cgroup is the permanent refusal.
	callErr = leaseError(held, callErr)
	if refusal := grant.Refusal(); refusal != nil {
		callErr = refusal
	}
	if callErr == nil && stopErr == nil {
		callErr = checkTOCResult(gateway.AdmittedTOCID(), result)
	}
	if refused := gateway.SharedRefusal(); callErr == nil && refused != nil {
		// The fork downgrades a refused ensure step to a warning and goes on;
		// a range that needed a schema step under a shared hold fails anyway.
		callErr = refused
	}
	cacheRefusals := gateway.CacheRefusals()
	if len(cacheRefusals) > 0 {
		common.Warn("fork index gateway counted LLM cache failures", zap.String("task_id", attempt.TaskID),
			zap.String("doc_id", attempt.DocID), zap.Any("refusals", cacheRefusals))
	}
	if refusal := gateway.Refusal(); refusal != nil {
		common.Warn("fork index gateway refused a sidecar request", zap.String("task_id", attempt.TaskID),
			zap.String("doc_id", attempt.DocID), zap.Error(refusal))
		if callErr != nil && !LeaseLost(held, callErr) {
			// The sidecar reduces its failure to a code. The refusal is context,
			// not a proven cause: the gateway tolerates some refusals the fork
			// swallows, so the sidecar's failure leads. Both stay reachable
			// through errors.As.
			callErr = fmt.Errorf("%w (after gateway refusal: %w)", callErr, refusal)
		}
	}
	if backend := gateway.BackendFailure(); backend != "" {
		common.Warn("fork index gateway check failed on a backend", zap.String("task_id", attempt.TaskID),
			zap.String("doc_id", attempt.DocID), zap.String("failure", backend))
		if callErr != nil && !LeaseLost(held, callErr) {
			// Text only (%s): a backend failure must never carry a context
			// error that the ingestor would read as a user stop.
			callErr = fmt.Errorf("%w (after gateway backend failure: %s)", callErr, backend)
		}
	}
	if callErr == nil && stopErr == nil {
		result.CacheRefusals = cacheRefusals
		return result, nil
	}
	if stopErr != nil {
		// In-flight mutations did not finish: compensation could miss a write,
		// so it is not attempted; the document purge owns the cleanup.
		return nil, errors.Join(callErr, fmt.Errorf("stop gateway: %w", stopErr))
	}
	if LeaseLost(held, callErr) {
		// The run, vision or collection lease may belong to another holder now,
		// whose writes to the same point ids compensation would delete. The ledger
		// written before the first range makes the next owner's pre-run purge
		// (or the sweep) remove this attempt's points instead.
		return nil, callErr
	}
	if compErr := gateway.Compensate(stopCtx); compErr != nil {
		return nil, errors.Join(callErr, fmt.Errorf("compensate: %w", compErr))
	}
	return nil, callErr
}

// tenantLock is a tenant collection's slotted lock. Contention waits up to a
// whole index call instead of failing the caller.
func (p *ProcessSidecar) tenantLock(collection string) SlotLock {
	return SlotLock{Key: IndexLockKey(collection), Locks: p.CollectionLock, Wait: IndexBudget, TTL: p.LockTTL,
		RenewEvery: p.LockRenewEvery}
}

// holdTenant takes the tenant collection's lock for an index call (rebase
// invariant L26). With one slot it is the single lock on IndexLockKey, as
// before slots. With more, a ready collection is held shared, and the
// predicate is read again under the hold; a collection that is not ready, or
// no longer is, is held exclusive. shared reports a shared hold, under which
// the gateway admits no schema mutation.
func (p *ProcessSidecar) holdTenant(ctx context.Context, attempt IndexAttempt) (held context.Context, release func(), shared bool, err error) {
	tenant := p.tenantLock(attempt.Collection)
	if p.IndexSlots <= 1 {
		held, release, err = tenant.Shared(ctx, 1)
		return held, release, false, err
	}
	if p.collectionReady(ctx, attempt) {
		held, release, err = tenant.Shared(ctx, p.IndexSlots)
		if err != nil {
			return nil, nil, false, err
		}
		if p.collectionReady(held, attempt) {
			return held, release, true, nil
		}
		release()
	}
	held, release, err = tenant.Exclusive(ctx)
	return held, release, false, err
}

// collectionReady reports whether an index call needs no schema step: the
// text collection exists and its lexical migration state is complete; for a
// range with vision, the vision collection exists and its create-time settings
// are recorded. A read error or a missing part is false.
func (p *ProcessSidecar) collectionReady(ctx context.Context, attempt IndexAttempt) bool {
	if p.HTTPClient == nil || p.State == nil {
		return false
	}
	if exists, err := p.collectionExists(ctx, attempt.Collection); err != nil || !exists {
		return false
	}
	rows, err := p.State.Get(ctx, forkindex.StatePrefix+attempt.Collection)
	if err != nil || len(rows) != 1 {
		return false
	}
	var state map[string]any
	if json.Unmarshal([]byte(rows[0].Value), &state) != nil || state["phase"] != "complete" {
		return false
	}
	if vision := attempt.Vision; vision != nil {
		if vision.Recorded == nil {
			return false
		}
		if exists, err := p.collectionExists(ctx, vision.Collection); err != nil || !exists {
			return false
		}
		if recorded, err := vision.Recorded(ctx); err != nil || len(recorded) == 0 {
			return false
		}
	}
	return true
}

// checkSettingsGeneration compares the run's settings generation with the
// dataset's current one. An attempt without a reader fails closed.
func checkSettingsGeneration(ctx context.Context, attempt IndexAttempt) error {
	if attempt.CurrentGeneration == nil {
		return errors.New("index: the attempt carries no settings fence")
	}
	current, err := attempt.CurrentGeneration(ctx)
	if err != nil {
		return fmt.Errorf("settings fence: %w", err)
	}
	if current != attempt.SettingsGeneration {
		return ErrSettingsChanged
	}
	return nil
}

// ErrTOCMismatch reports an index result whose TOC chunk is not the one point
// the gateway admitted for the TOC (or one side has a TOC and the other none).
// The attempt is compensated like any failed one.
var ErrTOCMismatch = errors.New("fork index: the result's TOC chunk differs from the TOC point the gateway admitted")

// checkTOCResult requires the sidecar's account of the TOC chunk (its id, the
// credit) to be the TOC point the gateway admitted: the same id on both sides,
// or no TOC on both. Go counts the chunk only from a result that passes.
func checkTOCResult(admitted string, result *visioncanonical.IndexResult) error {
	reported := ""
	if result.TOC != nil {
		reported = result.TOC.ID
	}
	if reported != admitted {
		return ErrTOCMismatch
	}
	return nil
}

// attemptChunks extracts what the gateway admits per canonical row: its id,
// available_int, compile marker, source blocks and image references.
func attemptChunks(rows []json.RawMessage) ([]forkindex.Chunk, error) {
	chunks := make([]forkindex.Chunk, 0, len(rows))
	for _, raw := range rows {
		chunk, err := forkindex.ChunkFromRow(raw)
		if err != nil {
			return nil, err
		}
		chunks = append(chunks, chunk)
	}
	return chunks, nil
}

// newGateway builds the attempt's gateway: the range's rows and canonical
// objects, and for a range with vision the dataset's vision collection, the
// range's pages and whether it has page units, the settings snapshot and the
// object and settings routes.
func (p *ProcessSidecar) newGateway(attempt IndexAttempt, canceled func() bool) (*forkindex.Gateway, error) {
	chunks, err := attemptChunks(attempt.Chunks)
	if err != nil {
		return nil, err
	}
	gatewayAttempt := forkindex.Attempt{Collection: attempt.Collection, KBID: attempt.KBID, DocID: attempt.DocID,
		TaskID: attempt.TaskID, DocEnabled: attempt.DocEnabled, Chunks: chunks, Objects: attempt.Objects}
	vision := attempt.Vision
	if vision != nil {
		gatewayAttempt.VisionCollection = vision.Collection
		gatewayAttempt.FromPage, gatewayAttempt.ToPage = vision.FromPage, vision.ToPage
		gatewayAttempt.PageUnits = vision.PageUnits
		gatewayAttempt.ObjectKeys = attempt.Objects
		gatewayAttempt.VisionSettings = vision.Settings
	}
	if attempt.Chat != nil {
		model := attempt.Chat.Model
		gatewayAttempt.Chat = &model
	}
	gateway, err := forkindex.New(gatewayAttempt, p.QdrantURL, p.HTTPClient, p.State, p.Tasks, p.RemoveObj, canceled)
	if err != nil {
		return nil, err
	}
	gateway.Status = attempt.Status
	if attempt.Chat != nil {
		gateway.LLMCacheGet, gateway.LLMCacheSet = attempt.Chat.Get, attempt.Chat.Set
	}
	if vision != nil {
		gateway.PutObject, gateway.GetObject = vision.PutObject, vision.GetObject
		gateway.VisionSettings = p.visionSettingsGate(vision)
	}
	return gateway, nil
}

// visionSettingsGate records or checks the dataset's create-time vision
// settings for the gateway, which calls it before every vision create and
// upsert while the tenant lock is held. A vision collection that does not exist
// yet is about to be created with this snapshot, so the snapshot is recorded
// (replacing a record a failed create left behind). An existing collection is
// compared with the record, key by key; an existing collection without a
// record is refused, never inferred from this range.
func (p *ProcessSidecar) visionSettingsGate(vision *VisionAttempt) func(context.Context, map[string]string) error {
	return func(ctx context.Context, snapshot map[string]string) error {
		exists, err := p.collectionExists(ctx, vision.Collection)
		if err != nil {
			return fmt.Errorf("vision collection check: %w", err)
		}
		if !exists {
			return vision.Record(ctx, snapshot)
		}
		recorded, err := vision.Recorded(ctx)
		if err != nil {
			return err
		}
		if len(recorded) == 0 {
			return forkindex.Verdict(ErrVisionSettingsUnrecorded)
		}
		// Only the verdicts are typed; a backend failure above stays a plain
		// error, which the gateway serves as a failure and never records.
		return forkindex.Verdict(compareVisionSettings(recorded, snapshot))
	}
}

// compareVisionSettings compares a snapshot with the recorded settings key by
// key in sorted order, so the first mismatch is deterministic.
func compareVisionSettings(recorded, snapshot map[string]string) error {
	keys := make([]string, 0, len(snapshot))
	for key := range snapshot {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	for _, key := range keys {
		if recorded[key] != snapshot[key] {
			return &VisionSettingsMismatch{Key: key, Recorded: recorded[key], Requested: snapshot[key]}
		}
	}
	return nil
}

// earlySettingsCheck fails a vision range whose settings differ from the record
// of an existing vision collection before any write or render.
// It records nothing (the gateway records before the create) and leaves an
// unreachable Qdrant, a missing collection, an unreadable state and an
// unrecorded collection to the gateway's own check, which stays as defence in
// depth.
func (p *ProcessSidecar) earlySettingsCheck(ctx context.Context, vision *VisionAttempt) error {
	if vision.Recorded == nil || p.HTTPClient == nil {
		return nil
	}
	exists, err := p.collectionExists(ctx, vision.Collection)
	if err != nil || !exists {
		return nil
	}
	recorded, err := vision.Recorded(ctx)
	if err != nil || len(recorded) == 0 {
		return nil
	}
	if err := compareVisionSettings(recorded, vision.Settings); err != nil {
		return fmt.Errorf("vision range refused before any write: %w", err)
	}
	return nil
}

// collectionExists asks Qdrant whether the collection exists.
func (p *ProcessSidecar) collectionExists(ctx context.Context, collection string) (bool, error) {
	target := strings.TrimRight(p.QdrantURL, "/") + "/collections/" + url.PathEscape(collection) + "/exists"
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, target, nil)
	if err != nil {
		return false, err
	}
	resp, err := p.HTTPClient.Do(req)
	if err != nil {
		return false, err
	}
	defer resp.Body.Close()
	var body struct {
		Result struct {
			Exists *bool `json:"exists"`
		} `json:"result"`
	}
	if resp.StatusCode != http.StatusOK || json.NewDecoder(io.LimitReader(resp.Body, 1<<16)).Decode(&body) != nil || body.Result.Exists == nil {
		return false, fmt.Errorf("unexpected exists response (status %d)", resp.StatusCode)
	}
	return *body.Result.Exists, nil
}

// leaseError reports a call that ended because the lease was lost as
// errLeaseLost, which does not wrap context.Canceled.
func leaseError(held context.Context, err error) error {
	if err != nil && errors.Is(context.Cause(held), errLeaseLost) {
		return fmt.Errorf("%w (index call: %v)", errLeaseLost, err)
	}
	return err
}
