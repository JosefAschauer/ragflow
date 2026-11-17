//go:build integration

package service

import (
	"context"
	"encoding/json"
	"errors"
	"sync/atomic"
	"testing"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/engine"
	natsengine "ragflow/internal/engine/nats"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/visioncanonical"
)

// Unit 4 pins 47, 48 and 49 on a real JetStream broker (an embedded server,
// setupRealNatsCluster): the enrichment handler's acks, nacks and redeliveries
// against the rows' writes. The database is the unit tier's SQLite.

// ctxEnricher answers each enrichment call with fn, which sees the run's context.
type ctxEnricher struct {
	calls atomic.Int32
	fn    func(ctx context.Context, call int32) (*forkrun.EnrichCall, error)
}

func (e *ctxEnricher) Enrich(ctx context.Context, _ visioncanonical.EnrichRequest, _ forkrun.EnrichAttempt) (*forkrun.EnrichCall, error) {
	return e.fn(ctx, e.calls.Add(1))
}

// natsEnrichFixture is the enrichment fixture on a real broker: the global MQ
// engine is set before the fixture's ingestor is built (newUnitIngestor
// snapshots it), and the fixture's runner calls enricher.
func natsEnrichFixture(t *testing.T, enricher *ctxEnricher) (*enrichFixture, *natsengine.NatsEngine) {
	t.Helper()
	host, port := setupRealNatsCluster(t)
	mq := natsengine.NewNatsEngine(host, port)
	if err := mq.Init(); err != nil {
		t.Fatal(err)
	}
	if err := mq.InitConsumer(common.TaskSubject); err != nil {
		t.Fatal(err)
	}
	previous := engine.GetMessageQueueEngine()
	engine.SetMessageQueueEngine(mq)
	t.Cleanup(func() { engine.SetMessageQueueEngine(previous) })
	f := newEnrichFixture(t, &scriptedEnricher{}, forkrun.EnrichmentVerdict{})
	f.ingestor.fork.Enricher = enricher
	return f, mq
}

func (f *enrichFixture) publish(t *testing.T, mq *natsengine.NatsEngine) {
	t.Helper()
	payload, _ := json.Marshal(common.TaskMessage{TaskID: f.rowID, TaskType: common.TaskTypeForkEnrichment})
	if err := mq.PublishTask(common.TaskSubject, payload); err != nil {
		t.Fatal(err)
	}
}

// awaitRow polls the row until ok holds or the deadline passes.
func (f *enrichFixture) awaitRow(t *testing.T, what string, within time.Duration, ok func(*entity.Task, forkrun.EnrichmentVerdict) bool) {
	t.Helper()
	deadline := time.Now().Add(within)
	for {
		row, v := f.row(t)
		if ok(row, v) {
			return
		}
		if time.Now().After(deadline) {
			t.Fatalf("%s: row %v verdict %+v", what, row.Progress, v)
		}
		time.Sleep(50 * time.Millisecond)
	}
}

func startIngestor(t *testing.T, ingestor *Ingestor) {
	t.Helper()
	if err := ingestor.Start(); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		ingestor.Stop(ctx)
	})
}

// TestForkEnrichmentShutdownHandsBackOnNATS pins pin 47 (design §6): an
// ingestor that stops during the run with the run lease held hands the row
// back to queued and nacks; the next ingestor's delivery runs it at once (one
// more execution, done), never as an interrupted row.
func TestForkEnrichmentShutdownHandsBackOnNATS(t *testing.T) {
	running := make(chan struct{})
	enricher := &ctxEnricher{fn: func(ctx context.Context, call int32) (*forkrun.EnrichCall, error) {
		if call == 1 {
			close(running)
			<-ctx.Done()
			return nil, ctx.Err()
		}
		return doneEnrichCall("7"), nil
	}}
	f, mq := natsEnrichFixture(t, enricher)
	if err := f.ingestor.Start(); err != nil {
		t.Fatal(err)
	}
	f.publish(t, mq)
	select {
	case <-running:
	case <-time.After(20 * time.Second):
		t.Fatal("the run never started")
	}
	stopCtx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	f.ingestor.Stop(stopCtx)
	cancel()
	f.awaitRow(t, "handed back", 5*time.Second, func(row *entity.Task, v forkrun.EnrichmentVerdict) bool {
		return row.Progress == 0 && v.Published && v.Executions == 1
	})
	next := newUnitIngestor("test-enrich-2", 1, []string{"pdf"})
	next.fork = f.ingestor.fork
	startIngestor(t, next)
	f.awaitRow(t, "run by the next delivery", 30*time.Second, func(row *entity.Task, v forkrun.EnrichmentVerdict) bool {
		return row.Progress == 1 && v.Executions == 2
	})
	if enricher.calls.Load() != 2 {
		t.Fatalf("enrichment calls %d; want 2", enricher.calls.Load())
	}
}

// TestForkEnrichmentLostLeaseInterruptsOnNATS pins pin 47's other half: a run
// whose lease was lost writes nothing and nacks; the redelivery finds the 0.01
// row and makes it wait, interrupted, without a second run.
func TestForkEnrichmentLostLeaseInterruptsOnNATS(t *testing.T) {
	lost := collectionLeaseLost(t)
	enricher := &ctxEnricher{fn: func(context.Context, int32) (*forkrun.EnrichCall, error) {
		return &forkrun.EnrichCall{Err: lost}, nil
	}}
	f, mq := natsEnrichFixture(t, enricher)
	startIngestor(t, f.ingestor)
	f.publish(t, mq)
	f.awaitRow(t, "interrupted on redelivery", 30*time.Second, func(row *entity.Task, v forkrun.EnrichmentVerdict) bool {
		return row.Progress == -1 && v.Wait != nil && v.Wait.Class == forkrun.WaitInterrupted
	})
	time.Sleep(time.Second)
	if enricher.calls.Load() != 1 {
		t.Fatalf("enrichment calls %d; want 1 (no run of the 0.01 row)", enricher.calls.Load())
	}
}

// TestForkEnrichmentFailedFinishReconcilesOnNATS pins pin 48: the run wrote the
// stamp (W8), its Finish failed and the message was nacked; the redelivery
// makes the row done by reconcile in Claim, without starting the sidecar.
func TestForkEnrichmentFailedFinishReconcilesOnNATS(t *testing.T) {
	var failNext atomic.Bool
	var f *enrichFixture
	enricher := &ctxEnricher{fn: func(context.Context, int32) (*forkrun.EnrichCall, error) {
		if err := f.db.Model(&entity.Document{}).Where("id = ?", f.docID).Update("artifact_enrichment_version", "7").Error; err != nil {
			return nil, err
		}
		failNext.Store(true)
		return doneEnrichCall("7"), nil
	}}
	f, mq := natsEnrichFixture(t, enricher)
	if err := f.db.Callback().Update().Before("gorm:update").Register("u4_fail_finish", func(tx *gorm.DB) {
		if tx.Statement.Table == "task" && failNext.CompareAndSwap(true, false) {
			_ = tx.AddError(errors.New("injected: the finish write failed"))
		}
	}); err != nil {
		t.Fatal(err)
	}
	startIngestor(t, f.ingestor)
	f.publish(t, mq)
	f.awaitRow(t, "done by reconcile", 30*time.Second, func(row *entity.Task, _ forkrun.EnrichmentVerdict) bool {
		return row.Progress == 1
	})
	if enricher.calls.Load() != 1 {
		t.Fatalf("enrichment calls %d; want 1 (the redelivery reconciles without a run)", enricher.calls.Load())
	}
	if row, v := f.row(t); v.Executions != 1 || *row.ProgressMsg != "done at claim: the document already carries the expected version" {
		t.Fatalf("executions %d, message %q; want 1, done by the claim's reconcile", v.Executions, *row.ProgressMsg)
	}
}

// TestForkEnrichmentRedeliveryAgainstAFailingRunOnNATS pins pin 49: a run that
// failed on a resource waits; redeliveries of its message are duplicates (one
// execution); the sweep releases it only once its yield is due, and then it runs.
func TestForkEnrichmentRedeliveryAgainstAFailingRunOnNATS(t *testing.T) {
	const runFor = 3 * time.Second
	enricher := &ctxEnricher{fn: func(_ context.Context, call int32) (*forkrun.EnrichCall, error) {
		if call == 1 {
			time.Sleep(runFor)
			return &forkrun.EnrichCall{Err: &visioncanonical.ProcessError{Code: "resource_unavailable_embedding"}}, nil
		}
		return doneEnrichCall("7"), nil
	}}
	f, mq := natsEnrichFixture(t, enricher)
	startIngestor(t, f.ingestor)
	f.publish(t, mq)
	f.awaitRow(t, "waiting on the embedding endpoint", 30*time.Second, func(row *entity.Task, v forkrun.EnrichmentVerdict) bool {
		return row.Progress == -1 && v.Cause == forkrun.EnrichmentWaiting
	})
	f.publish(t, mq)
	f.publish(t, mq)
	time.Sleep(500 * time.Millisecond)
	f.ingestor.sweepForkEnrichment(f.db)
	if row, v := f.row(t); enricher.calls.Load() != 1 || v.Executions != 1 || row.Progress != -1 {
		t.Fatalf("calls %d, executions %d, row %v; want one execution and the row waiting before its due time",
			enricher.calls.Load(), v.Executions, row.Progress)
	}
	time.Sleep(runFor)
	f.ingestor.sweepForkEnrichment(f.db)
	f.awaitRow(t, "run after its yield", 30*time.Second, func(row *entity.Task, v forkrun.EnrichmentVerdict) bool {
		return row.Progress == 1 && v.Executions == 2
	})
}
