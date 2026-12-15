//
//  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
//  Licensed under the Apache License, Version 2.0 (the "License");
//  you may not use this file except in compliance with the License.
//  You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
//  Unless required by applicable law or agreed to in writing, software
//  distributed under the License is distributed on an "AS IS" BASIS,
//  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
//  See the License for the specific language governing permissions and
//  limitations under the License.

// Package knowledge_compile implements the dataset-level post-processing consumer described in
// docs/develop/knowledge_compile_design.md §11 (Option E).
//
// Pipeline (KnowledgeCompiler, per document) writes compiled chunks with
// available_int=0. Its completion/deletion is recorded by appending a
// BacklogEntry to knowledge_compile_docs_backlog under the KB's scheduling row
// lock (knowledge_compile_docs), then waking idle workers over NATS. A cluster of
// competing workers claims a closed batch (backlog -> inflight) per KB, runs
// dataset-level dedup on that batch, and writes the merged dataset-level
// products with available_int=1. The MySQL scheduling row and its backlog and
// inflight tables are the scheduling system of record; the row lock serializes
// same-KB processing.
package knowledge_compile

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"

	"gorm.io/gorm"
)

// Subjects and event types for the knowledge-compile stream. Both sit under the
// knowledge.compile.events.> prefix declared on the NATS stream/consumer.
const (
	SubjectCompleted = "knowledge.compile.events.completed"
	SubjectDeleted   = "knowledge.compile.events.deleted"
)

// EventType enumerates the KC event kinds.
type EventType string

const (
	EventTypeCompleted EventType = "doc_completed"
	EventTypeDeleted   EventType = "doc_deleted"
	EventTypeEnabled   EventType = "doc_enabled"
	EventTypeDisabled  EventType = "doc_disabled"
)

// KCCompileEvent is the payload published when a document's pipeline finishes,
// its availability changes, or it is deleted. It is intentionally decoupled
// from common.TaskMessage because the consumer reads the raw JSON body.
type KCCompileEvent struct {
	TenantID  string `json:"tenant_id"`
	DatasetID string `json:"dataset_id"` // the KB scope
	DocID     string `json:"doc_id"`     // the contributing document
	EventType string `json:"event_type"` // EventType value
	Timestamp int64  `json:"ts"`
}

// Subject returns the NATS subject for this event.
func (e KCCompileEvent) Subject() string {
	if EventType(e.EventType) == EventTypeDeleted {
		return SubjectDeleted
	}
	return SubjectCompleted
}

// Marshal serializes the event to JSON.
func (e KCCompileEvent) Marshal() ([]byte, error) { return json.Marshal(e) }

// ParseEvent deserializes a KCCompileEvent from raw message bytes.
func ParseEvent(data []byte) (KCCompileEvent, error) {
	var e KCCompileEvent
	if err := json.Unmarshal(data, &e); err != nil {
		return KCCompileEvent{}, err
	}
	return e, nil
}

// defaultPublisher is the package-level Publisher used by the publishing path
// (PublishCompleted / PublishDeleted). It is installed by Provision (called
// once by the owning Ingestor at startup). Until then, publishing is a no-op.
var defaultPublisher Publisher

// defaultClaimer is the package-level Claimer handed to the consumer workers.
// It is the same underlying instance as defaultPublisher (a *mysqlScheduler
// satisfies both roles), set together by SetScheduler.
var defaultClaimer Claimer

// SetScheduler installs the package-level Publisher and Claimer used for
// publishing and consuming. The same *mysqlScheduler satisfies both interfaces;
// a Publisher that is not a Claimer (nil included) clears the Claimer, so
// SetScheduler(previous) restores both.
func SetScheduler(s Publisher) {
	defaultPublisher = s
	defaultClaimer, _ = s.(Claimer)
}

// DefaultPublisher returns the package-level Publisher used by the producer path.
func DefaultPublisher() Publisher { return defaultPublisher }

// DefaultClaimer returns the package-level Claimer used by consumer workers.
func DefaultClaimer() Claimer { return defaultClaimer }

// PublishCompleted records a doc_completed event: it appends the doc to the
// KB's durable MySQL backlog and wakes idle workers over NATS. variants carries
// the doc-level compile types (tree/structure/wiki/mindmap) produced by this
// doc so the consumer can dispatch to the matching dataset-level path. It is a
// no-op when no Publisher has been installed (e.g. DB unavailable). A failure is
// returned so callers can log but never fail the pipeline on it.
func PublishCompleted(ctx context.Context, tenantID, datasetID, docID string, variants, taskTypes []string) error {
	if defaultPublisher == nil {
		return nil
	}
	return defaultPublisher.Publish(ctx, tenantID, datasetID, docID, string(EventTypeCompleted), variants, taskTypes)
}

// PublishDeleted records a doc_deleted event the same way (Publish handles the
// append + notify pairing). variants and taskTypes identify the document-level
// artifacts that were removed before the event was published.
func PublishDeleted(ctx context.Context, tenantID, datasetID, docID string, variants, taskTypes []string) error {
	// A deletion event without artifact variants cannot be scoped safely. Do not
	// enqueue it: the consumer treats empty routing metadata as a legacy
	// all-variants event, which could rebuild unrelated dataset artifacts.
	if defaultPublisher == nil || len(variants) == 0 {
		return nil
	}
	return defaultPublisher.Publish(ctx, tenantID, datasetID, docID, string(EventTypeDeleted), variants, taskTypes)
}

// PublishEnabled records that a document with compiled products became
// available again and must be merged into dataset-level products.
func PublishEnabled(ctx context.Context, tenantID, datasetID, docID string, variants, taskTypes []string) error {
	if defaultPublisher == nil {
		return nil
	}
	return defaultPublisher.Publish(ctx, tenantID, datasetID, docID, string(EventTypeEnabled), variants, taskTypes)
}

// PublishDisabled records that a document with compiled products became
// unavailable. The consumer retracts only its dataset-level contributions;
// document-level compiled rows remain available for a later re-enable.
func PublishDisabled(ctx context.Context, tenantID, datasetID, docID string, variants, taskTypes []string) error {
	if defaultPublisher == nil {
		return nil
	}
	return defaultPublisher.Publish(ctx, tenantID, datasetID, docID, string(EventTypeDisabled), variants, taskTypes)
}

// failedRetrier is the retry role, satisfied by *mysqlScheduler and
// FakeScheduler. It is asserted on the installed publisher so the Publisher and
// Claimer interfaces stay unchanged.
type failedRetrier interface {
	RetryFailed(ctx context.Context, datasetID string) (bool, error)
}

// RetryFailed re-arms a failed dataset (failed -> pending, attempt budget
// restarted, workers woken). It reports false, with no change, for a dataset
// that is not failed or has no scheduling row, and when no publisher is
// installed.
func RetryFailed(ctx context.Context, datasetID string) (bool, error) {
	if defaultPublisher == nil {
		return false, nil
	}
	r, ok := defaultPublisher.(failedRetrier)
	if !ok {
		return false, fmt.Errorf("knowledge_compile: publisher %T does not support retry", defaultPublisher)
	}
	return r.RetryFailed(ctx, datasetID)
}

// EnqueueOptions tunes one EnqueueTx call.
type EnqueueOptions struct {
	// OnlyIfScheduled makes a dataset without a scheduling row a no-op instead
	// of an error: the caller wants the events only where the dataset is
	// already scheduled.
	OnlyIfScheduled bool
	// NoRearm keeps a failed dataset failed even when an entry's event type
	// would re-arm it.
	NoRearm bool
}

// txEnqueuer is the transactional enqueue role, satisfied by *mysqlScheduler
// and FakeScheduler. Like failedRetrier it is asserted on the installed
// publisher so the Publisher interface stays unchanged.
type txEnqueuer interface {
	EnqueueTx(tx *gorm.DB, tenantID, datasetID string, entries []BacklogEntry, opts EnqueueOptions) (func(), error)
	EnsureScheduled(ctx context.Context, tenantID, datasetID string) error
}

// errDatasetNotScheduled is the error of an EnqueueTx without OnlyIfScheduled
// for a dataset that has no scheduling row.
var errDatasetNotScheduled = errors.New("knowledge_compile: dataset has no scheduling row")

func noAfter() {}

// EnqueueTx appends entries to the dataset's backlog inside the caller's
// transaction tx, so the enqueue commits or rolls back with the caller's own
// writes. The dataset row must already exist (see EnsureScheduled); the call
// locks it, numbers the entries from its position counter and applies the
// state switch of Publish, except that NoRearm keeps a failed row failed.
//
// The returned after func is never nil. The caller runs it once after tx has
// committed: it logs the enqueued entries and wakes idle workers. Nothing is
// sent before it runs, and a rolled back tx must not run it.
//
// With no publisher installed the call is a no-op. A publisher that cannot
// enqueue transactionally is an error: dropping the events silently would
// leave the caller's change committed without its compile work.
func EnqueueTx(tx *gorm.DB, tenantID, datasetID string, entries []BacklogEntry, opts EnqueueOptions) (after func(), err error) {
	if defaultPublisher == nil {
		return noAfter, nil
	}
	e, ok := defaultPublisher.(txEnqueuer)
	if !ok {
		return noAfter, fmt.Errorf("knowledge_compile: publisher %T does not support transactional enqueue", defaultPublisher)
	}
	after, err = e.EnqueueTx(tx, tenantID, datasetID, entries, opts)
	if after == nil {
		after = noAfter
	}
	return after, err
}

// EnsureScheduled creates the dataset's scheduling row when it is missing and
// leaves an existing row unchanged. It is a no-op with no publisher
// installed, and an error for a publisher that cannot enqueue transactionally.
func EnsureScheduled(ctx context.Context, tenantID, datasetID string) error {
	if defaultPublisher == nil {
		return nil
	}
	e, ok := defaultPublisher.(txEnqueuer)
	if !ok {
		return fmt.Errorf("knowledge_compile: publisher %T does not support transactional enqueue", defaultPublisher)
	}
	return e.EnsureScheduled(ctx, tenantID, datasetID)
}
