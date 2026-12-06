package forkrun

import (
	"context"
	"errors"
	"fmt"
	"net"
	"net/http"
	"time"

	"go.uber.org/zap"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/visioncanonical"
)

// AbstainBudget bounds one abstain call: canonical_bootstrap.BUDGETS["abstain"]
// (3 h, enrich mode's) with the index call's margin.
const AbstainBudget = 3*time.Hour + time.Minute

// AbstainExportAttempt scopes one export call (wp9_u11_design.md §3.5): the
// tenant's text collection, the dataset, the document and its parse
// generation, and the dataset's vision generation the dry run's vision read
// names. TaskID is the request id; it names no ingestion task.
type AbstainExportAttempt struct {
	TenantID, Collection, KBID, DocID, TaskID, Generation string
	VisionGeneration                                      int32
}

// AbstainABAttempt scopes one A/B call: the tenant's text collection, the
// dataset, the request id and the store's object reads. The admitted crop
// keys are the request's ObjectKeys, one slice for the sidecar and the gateway.
type AbstainABAttempt struct {
	TenantID, Collection, KBID, TaskID string
	GetObject                          func(ctx context.Context, bucket, key string) ([]byte, error)
	ObjectExists                       func(ctx context.Context, bucket, key string) (bool, error)
}

// AbstainCall is one abstain call's outcome: the validated result or the
// call's error, the gateway's first refusal (a 403: a write on the export's
// dry run, a key outside the A/B's set) and its first backend failure note.
type AbstainCall struct {
	Result  *visioncanonical.AbstainResult
	Err     error
	Refusal error
	Backend string
}

// AbstainExport runs the export op for one document over a dry-run enrichment
// attempt: the document's generation, no text ids (reads are not filtered by
// them, K4), no object keys. No tenant lock, run lease or settings fence: the
// fork's script reads without locks and the attempt admits reads only.
func (p *ProcessSidecar) AbstainExport(ctx context.Context, request visioncanonical.AbstainExportRequest, attempt AbstainExportAttempt) (*AbstainCall, error) {
	enrichment := forkindex.EnrichmentAttempt{Generation: attempt.Generation, DryRun: true}
	gateway, err := forkindex.New(forkindex.Attempt{TenantID: attempt.TenantID, Collection: attempt.Collection, KBID: attempt.KBID, DocID: attempt.DocID,
		TaskID: attempt.TaskID, DocEnabled: true, Enrichment: &enrichment, VisionGeneration: attempt.VisionGeneration}, p.QdrantURL,
		p.HTTPClient, p.State, enrichmentCheckpoint{}, p.RemoveObj, nil)
	if err != nil {
		return nil, err
	}
	return p.callAbstain(ctx, gateway, &request, attempt.TaskID)
}

// AbstainAB runs the A/B op over the dataset-scoped Abstain attempt, which
// admits GET /objects/get and /objects/exists of the request's object keys
// only. No lock, lease or fence (as AbstainExport).
func (p *ProcessSidecar) AbstainAB(ctx context.Context, request visioncanonical.AbstainABRequest, attempt AbstainABAttempt) (*AbstainCall, error) {
	if request.Scope.KBID != attempt.KBID {
		return nil, errors.New("abstain: the request and the attempt name different datasets")
	}
	gateway, err := forkindex.New(forkindex.Attempt{TenantID: attempt.TenantID, Collection: attempt.Collection, KBID: attempt.KBID, TaskID: attempt.TaskID,
		ObjectKeys: request.ObjectKeys, Abstain: true}, p.QdrantURL, p.HTTPClient, p.State, enrichmentCheckpoint{},
		p.RemoveObj, nil)
	if err != nil {
		return nil, err
	}
	gateway.GetObject, gateway.ObjectExists = attempt.GetObject, attempt.ObjectExists
	return p.callAbstain(ctx, gateway, &request, attempt.TaskID)
}

func (p *ProcessSidecar) callAbstain(ctx context.Context, gateway *forkindex.Gateway, request visioncanonical.AbstainRequest, taskID string) (*AbstainCall, error) {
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
	setAbstainGateway(request, "http://"+listener.Addr().String())
	result, callErr := visioncanonical.CallAbstain(ctx, p.Command, request, p.Limits.Abstain)
	stopCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), p.StopTimeout)
	defer cancel()
	stopErr := gateway.Stop(stopCtx)
	if server.Shutdown(stopCtx) != nil {
		_ = server.Close()
	}
	<-served
	call := &AbstainCall{Result: result, Err: callErr, Refusal: gateway.Refusal(), Backend: gateway.BackendFailure()}
	if stopErr != nil {
		call.Err = errors.Join(call.Err, fmt.Errorf("stop gateway: %w", stopErr))
	}
	if call.Refusal != nil {
		common.Warn("fork abstain gateway refused a sidecar request", zap.String("request_id", taskID), zap.Error(call.Refusal))
	}
	if call.Backend != "" {
		common.Warn("fork abstain gateway read failed on a backend", zap.String("request_id", taskID),
			zap.String("failure", call.Backend))
	}
	return call, nil
}

// setAbstainGateway sets the request's gateway URL (each request type's own
// field).
func setAbstainGateway(request visioncanonical.AbstainRequest, url string) {
	switch r := request.(type) {
	case *visioncanonical.AbstainExportRequest:
		r.GatewayURL = url
	case *visioncanonical.AbstainABRequest:
		r.GatewayURL = url
	}
}

// DatasetObjectInventory lists the (bucket, key) objects inventoried for any
// document of the dataset, in bucket and key order: the A/B's admitted crop
// keys (Decision 10, D21).
func (s SQLStore) DatasetObjectInventory(ctx context.Context, kbID string) ([][2]string, error) {
	var rows []entity.ForkObjectInventory
	if err := s.DB.WithContext(ctx).Where("kb_id = ?", kbID).Order("bucket, object_key").Find(&rows).Error; err != nil {
		return nil, err
	}
	keys := make([][2]string, 0, len(rows))
	seen := make(map[[2]string]bool, len(rows))
	for _, row := range rows {
		key := [2]string{row.Bucket, row.Key}
		if !seen[key] {
			seen[key] = true
			keys = append(keys, key)
		}
	}
	return keys, nil
}
