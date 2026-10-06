package forkrun

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/http"
	"time"

	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/visioncanonical"
)

// Limits are the per-mode sidecar bounds.
type Limits struct {
	Plan, Canonical, Index visioncanonical.Limits
}

// Sidecar bounds. Sources follow the fork's DOC_MAXIMUM_SIZE
// (MAX_CONTENT_LENGTH, 128 MiB); budgets follow canonical_bootstrap.BUDGETS
// (the fork's own build_chunks and task timeouts) with margin for process
// start and teardown, so the sidecar's own deadline always fires first.
const (
	maxSource       = 128 << 20
	maxRequest      = (maxSource+2)/3*4 + 8<<20 // base64 source plus the envelope, as canonical.py MAX_INPUT
	PlanBudget      = 150*time.Second + 20*time.Second
	CanonicalBudget = 80*time.Minute + time.Minute
	IndexBudget     = 3*time.Hour + time.Minute
)

// SidecarLimits are the bounds of one sidecar call with the given budget.
func SidecarLimits(timeout time.Duration) visioncanonical.Limits {
	return visioncanonical.Limits{MaxRequestBytes: maxRequest, MaxResultBytes: 64 << 20, MaxSourceBytes: maxSource,
		MaxObjectBytes: 32 << 20, MaxTotalObjectBytes: 64 << 20, MaxChunks: 10000, MaxObjects: 2048,
		MaxIdentifierBytes: 255, MaxJSONDepth: 64, MaxNumberBytes: 4300, MaxStderrBytes: 64 << 10, Timeout: timeout}
}

// ProcessLimits are the per-mode limits the ingestor runs the sidecar with.
func ProcessLimits() Limits {
	return Limits{Plan: SidecarLimits(PlanBudget), Canonical: SidecarLimits(CanonicalBudget), Index: SidecarLimits(IndexBudget)}
}

// ProcessSidecar runs the sidecar as a local child process per call (operator
// decision 2026-10-04: Python is bundled in the app image). Index calls serve
// a forkindex gateway on a loopback port for the call's duration.
type ProcessSidecar struct {
	Command visioncanonical.Command
	Limits  Limits
	// Gateway collaborators.
	QdrantURL  string
	HTTPClient *http.Client
	State      forkindex.StateStore
	Tasks      forkindex.TaskCheckpoint
	RemoveObj  forkindex.ObjectRemover
	// CollectionLock returns the lock that serializes the fork's collection
	// create and readiness steps for one tenant collection.
	CollectionLock func(collection string) Lock
	LockTTL        time.Duration
	LockRenewEvery time.Duration
	// StopTimeout bounds the wait for in-flight gateway mutations.
	StopTimeout time.Duration
}

func (p *ProcessSidecar) Plan(ctx context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
	return visioncanonical.CallPlan(ctx, p.Command, request, p.Limits.Plan)
}

func (p *ProcessSidecar) Canonical(ctx context.Context, request []byte, expected visioncanonical.Expected) (*visioncanonical.Result, error) {
	return visioncanonical.Call(ctx, p.Command, request, expected, p.Limits.Canonical)
}

// Index runs one range's index mode. The gateway admits exactly the range's
// rows and objects; on any failure it is stopped (in-flight mutations drained)
// and compensated before the error returns.
func (p *ProcessSidecar) Index(ctx context.Context, request visioncanonical.IndexRequest, attempt IndexAttempt) (*visioncanonical.IndexResult, error) {
	chunks, err := attemptChunks(attempt.Chunks)
	if err != nil {
		return nil, err
	}
	held, release, err := hold(ctx, p.CollectionLock(attempt.Collection), p.LockTTL, p.LockRenewEvery)
	if err != nil {
		return nil, fmt.Errorf("collection lock: %w", err)
	}
	defer release()

	gateway, err := forkindex.New(forkindex.Attempt{Collection: attempt.Collection, KBID: attempt.KBID, DocID: attempt.DocID,
		TaskID: attempt.TaskID, DocEnabled: attempt.DocEnabled, Chunks: chunks, Objects: attempt.Objects},
		p.QdrantURL, p.HTTPClient, p.State, p.Tasks, p.RemoveObj, func() bool { return held.Err() != nil })
	if err != nil {
		return nil, err
	}
	gateway.Status = attempt.Status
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

	result, callErr := visioncanonical.CallIndex(held, p.Command, request, p.Limits.Index)
	stopCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), p.StopTimeout)
	defer cancel()
	stopErr := gateway.Stop(stopCtx)
	if server.Shutdown(stopCtx) != nil {
		_ = server.Close()
	}
	<-served
	// A lost lease cancels the call; report it as such, never as a user stop
	// (upstream maps context.Canceled to STOPPED).
	callErr = leaseError(held, callErr)
	if callErr == nil && stopErr == nil {
		return result, nil
	}
	if stopErr != nil {
		// In-flight mutations did not finish: compensation could miss a write,
		// so it is not attempted; the document purge owns the cleanup.
		return nil, errors.Join(callErr, fmt.Errorf("stop gateway: %w", stopErr))
	}
	if LeaseLost(held, callErr) {
		// The run or collection lease may belong to another holder now, whose
		// writes to the same point ids compensation would delete. The ledger
		// written before the first range makes the next owner's pre-run purge
		// (or the sweep) remove this attempt's points instead.
		return nil, callErr
	}
	if compErr := gateway.Compensate(stopCtx); compErr != nil {
		return nil, errors.Join(callErr, fmt.Errorf("compensate: %w", compErr))
	}
	return nil, callErr
}

// attemptChunks extracts what the gateway admits per row: the id, the row's
// own available_int and whether it is a compiled product.
func attemptChunks(rows []json.RawMessage) ([]forkindex.Chunk, error) {
	out := make([]forkindex.Chunk, 0, len(rows))
	for _, raw := range rows {
		var row map[string]json.RawMessage
		if err := json.Unmarshal(raw, &row); err != nil {
			return nil, fmt.Errorf("canonical row: %w", err)
		}
		var id string
		if err := json.Unmarshal(row["id"], &id); err != nil || id == "" {
			return nil, errors.New("canonical row without id")
		}
		chunk := forkindex.Chunk{ID: id}
		if v, ok := row["available_int"]; ok {
			chunk.AvailableInt = string(v)
		}
		_, chunk.Compiled = row["compile_kwd"]
		out = append(out, chunk)
	}
	return out, nil
}

// leaseError reports a call that ended because the lease was lost as
// errLeaseLost, which does not wrap context.Canceled.
func leaseError(held context.Context, err error) error {
	if err != nil && errors.Is(context.Cause(held), errLeaseLost) {
		return fmt.Errorf("%w (index call: %v)", errLeaseLost, err)
	}
	return err
}
