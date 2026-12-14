//
// Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.
//

package syncer

import (
	"errors"
	"fmt"
	"testing"
	"time"

	"go.uber.org/zap"
	"go.uber.org/zap/zapcore"
	"go.uber.org/zap/zaptest/observer"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/service"
	syncerconnector "ragflow/internal/syncer/connector"
	connectormock "ragflow/internal/syncer/connector/mock"
)

// rc68Run executes one sync task over a mock connector whose first batch is the lazy documents
// a, b and c. fetchErr is what Fetch returns for b. A positive syncErrAt makes the next NextBatch fail.
func rc68Run(t *testing.T, fetchErr error, syncErrAt int) (*fakeSink, SyncCheckpointStore, TaskOutcome, error) {
	t.Helper()
	db := setupSyncerDB(t)
	insertTaskContext(t, db, "conn-1", "kb-1", "task-1", dao.TaskTypeSync)
	if err := db.Model(&entity.SyncLogs{}).Where("id = ?", "task-1").Update("status", dao.SyncStatusRunning).Error; err != nil {
		t.Fatalf("set running task: %v", err)
	}
	taskDAO := dao.NewSyncTaskDAO(db)
	taskService := service.NewSyncTaskService(taskDAO)
	checkpoints := newMemorySyncCheckpointStore()
	at := time.Date(2026, 8, 12, 1, 0, 0, 0, time.UTC)
	lazy := func(id string) syncerconnector.SourceDocument {
		return syncerconnector.SourceDocument{SourceID: "source-" + id, FetchRef: &syncerconnector.FetchReference{Key: id}, UpdatedAt: at}
	}
	connector := &connectormock.Connector{
		SyncErrAt: syncErrAt,
		SyncBatches: []syncerconnector.SyncBatch{{
			Documents:  []syncerconnector.SourceDocument{lazy("a"), lazy("b"), lazy("c")},
			Checkpoint: &syncerconnector.SyncCheckpoint{Cursor: "cursor-1", UpdatedAt: &at, SourceID: "source-c"},
		}},
		FetchBlobs:  map[string][]byte{"a": []byte("A"), "b": []byte("B"), "c": []byte("C")},
		FetchErrors: map[string]error{"b": fetchErr},
	}
	sink := &fakeSink{}
	coordinator := newCoordinatorWithCheckpoints(taskDAO, taskService, newTestRegistry(map[string]*connectormock.Connector{"conn-1": connector}), sink, nil, fakeStore{}, checkpoints)
	taskContext, err := taskDAO.GetTaskContext(t.Context(), "task-1")
	if err != nil {
		t.Fatalf("load task context: %v", err)
	}
	outcome, err := coordinator.Execute(t.Context(), taskContext, testLockLease())
	return sink, checkpoints, outcome, err
}

// rc68SinkDocs maps a sink's recorded upserts by source id.
func rc68SinkDocs(sink *fakeSink) map[string]syncerconnector.SourceDocument {
	sink.mu.Lock()
	defer sink.mu.Unlock()
	docs := map[string]syncerconnector.SourceDocument{}
	for _, call := range sink.calls {
		docs[call.SourceDocument.SourceID] = call.SourceDocument
	}
	return docs
}

func rc68WantAC(t *testing.T, sink *fakeSink) {
	t.Helper()
	docs := rc68SinkDocs(sink)
	if len(docs) != 2 {
		t.Fatalf("sink saw %d documents, want a and c only: %+v", len(docs), docs)
	}
	for id, blob := range map[string]string{"source-a": "A", "source-c": "C"} {
		doc, ok := docs[id]
		if !ok || string(doc.Blob) != blob || doc.Fingerprint != "" {
			t.Fatalf("%s reached the sink as %+v, want the fetched blob %q and an empty fingerprint", id, doc, blob)
		}
	}
}

// R1: a gone document is skipped; the run completes and the rest of the batch is written.
func TestRC68R1_GoneDocumentIsSkippedRunCompletes(t *testing.T) {
	gone := fmt.Errorf("webdav file b: %w", syncerconnector.ErrSourceDocumentGone)
	t.Run("completes", func(t *testing.T) {
		core, logs := observer.New(zapcore.WarnLevel)
		old := common.Logger
		common.Logger = zap.New(core)
		t.Cleanup(func() { common.Logger = old })
		sink, _, outcome, err := rc68Run(t, gone, 0)
		if err != nil {
			t.Fatalf("run failed: %v", err)
		}
		if outcome.NextTaskID == "" {
			t.Fatalf("CompleteSync was not reached: no next task")
		}
		rc68WantAC(t, sink)
		// recordTaskEvent is a no-op in this build; the server log is the skip's only evidence.
		skips := logs.FilterMessage("source document no longer exists; skipped").All()
		if len(skips) != 1 {
			t.Fatalf("gone-skip warnings = %d, want 1 (all warnings: %+v)", len(skips), logs.All())
		}
		fields := skips[0].ContextMap()
		if fields["task_id"] != "task-1" || fields["doc_id"] == "" || len(fields) != 2 {
			t.Fatalf("gone-skip warning fields = %+v, want task_id task-1 and a doc_id only", fields)
		}
	})
	t.Run("checkpoint", func(t *testing.T) {
		// The next NextBatch fails, so the saved checkpoint is the one of the batch holding the gone document.
		sink, checkpoints, _, err := rc68Run(t, gone, 2)
		if err == nil {
			t.Fatalf("run succeeded, want the NextBatch failure")
		}
		rc68WantAC(t, sink)
		state, loadErr := checkpoints.LoadSyncCheckpoint(t.Context(), "task-1")
		if loadErr != nil || state == nil || state.Checkpoint == nil {
			t.Fatalf("checkpoint was not saved: %+v, %v", state, loadErr)
		}
		if state.Checkpoint.Cursor != "cursor-1" || state.Added != 2 || state.Skipped != 1 {
			t.Fatalf("checkpoint = %+v added/skipped = %d/%d, want cursor-1 and 2/1", state.Checkpoint, state.Added, state.Skipped)
		}
	})
}

// R2: any other fetch error fails the run; the rest of the batch is still written, its checkpoint is not.
func TestRC68R2_PlainFetchErrorFailsRun(t *testing.T) {
	plain := errors.New("webdav request failed with status 500")
	sink, checkpoints, outcome, err := rc68Run(t, plain, 0)
	if err == nil || !errors.Is(err, plain) {
		t.Fatalf("run err = %v, want the fetch error", err)
	}
	if outcome.NextTaskID != "" {
		t.Fatalf("CompleteSync was reached: next task %q", outcome.NextTaskID)
	}
	rc68WantAC(t, sink)
	state, loadErr := checkpoints.LoadSyncCheckpoint(t.Context(), "task-1")
	if loadErr != nil {
		t.Fatalf("load checkpoint: %v", loadErr)
	}
	if state != nil && state.Checkpoint != nil {
		t.Fatalf("checkpoint of the failed batch was saved: %+v", state.Checkpoint)
	}
}

// R3: the sentinel is matched with errors.Is, through any wrapping depth.
func TestRC68R3_DoublyWrappedGoneIsSkipped(t *testing.T) {
	gone := fmt.Errorf("outer: %w", fmt.Errorf("inner: %w", syncerconnector.ErrSourceDocumentGone))
	sink, _, outcome, err := rc68Run(t, gone, 0)
	if err != nil {
		t.Fatalf("run failed: %v", err)
	}
	if outcome.NextTaskID == "" {
		t.Fatalf("CompleteSync was not reached")
	}
	rc68WantAC(t, sink)
}
