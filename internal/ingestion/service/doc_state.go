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
//

package service

import (
	"context"
	"fmt"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/ingestion/forkrun"
	taskpkg "ragflow/internal/ingestion/task"
	documentpkg "ragflow/internal/service/document"
	"ragflow/internal/utility"
)

// docStateSvc is the subset of *service.DocumentService needed to finalize a
// pipeline run's effect on document state. Extracted as an interface so tests
// can inject a stub without constructing a real DocumentService (which depends
// on initialized server config).
type docStateSvc interface {
	GetDocumentMetadataByID(ctx context.Context, docID string) (map[string]any, error)
	SetDocumentMetadata(ctx context.Context, docID string, meta map[string]any) error
	// WithDocumentMetadataLock holds the document's metadata lock across fn's
	// read and write (rebase invariant L6).
	WithDocumentMetadataLock(ctx context.Context, docID string, fn func(context.Context) error) error
	ApplyDocCounts(ctx context.Context, docID, kbID string, chunkNum, tokenNum int, duration float64) error
}

// docStateUpdater applies a pipeline run's results to document state: it
// merges the pipeline-produced metadata (filling only keys not already present)
// and bumps the document/dataset chunk and token counters. Both steps are
// best-effort; failures are logged and do not fail the task.
type docStateUpdater struct {
	docSvc docStateSvc
}

// newDocStateUpdater creates a docStateUpdater with the real DocumentService
// injected at construction time. Tests inject stubs via the docSvc field.
func newDocStateUpdater() *docStateUpdater {
	return &docStateUpdater{
		docSvc: documentpkg.NewDocumentService(),
	}
}

func (u *docStateUpdater) apply(ctx context.Context, r *taskpkg.PipelineResult) {
	if r == nil {
		return
	}
	if len(r.Metadata) > 0 {
		if err := mergeDocMetadata(ctx, u.docSvc, r.DocID, r.Metadata); err != nil {
			common.Warn(fmt.Sprintf("failed to update document metadata: %v", err))
		}
	}
	// Built-in metadata (update_time / file_name) is applied on top of the
	// LLM-extracted metadata, mirroring Python apply_built_in_metadata
	// (task_executor_refactor/chunk_post_processor.py): it runs when
	// auto-metadata is enabled and built-in fields are configured, and its
	// values overwrite whatever is already stored.
	if r.AutoMetadataEnabled && len(r.BuiltInMetadataConfig) > 0 {
		if err := applyBuiltInMetadata(ctx, u.docSvc, r.DocID, r.DocName, r.BuiltInMetadataConfig); err != nil {
			common.Warn(fmt.Sprintf("failed to apply built-in metadata: %v", err))
		}
	}
	if err := u.docSvc.ApplyDocCounts(ctx, r.DocID, r.KbID, r.ChunkCount, r.TokenConsumption, r.Duration); err != nil {
		common.Warn(fmt.Sprintf("failed to apply doc counts: %v", err))
	}
}

// mergeDocMetadata reads existing metadata, unions it with the freshly
// aggregated doc metadata (list values merged + de-duplicated, scalars from the
// stored map winning — matching Python task_executor.py:572
// update_metadata_to(metadata, existing_meta)) and writes the merged map back;
// SetDocumentMetadata splits combined values once, as the fork's
// update_document_metadata does. A read failure aborts the merge: SetDocumentMetadata
// is a full overwrite, so writing with an empty baseline would destroy existing
// keys.
func mergeDocMetadata(ctx context.Context, svc docStateSvc, docID string, metadata map[string]any) error {
	return svc.WithDocumentMetadataLock(ctx, docID, func(ctx context.Context) error {
		existing, err := svc.GetDocumentMetadataByID(ctx, docID)
		if err != nil {
			return err
		}
		if existing == nil {
			existing = map[string]any{}
		}
		merged := utility.UpdateMetadataTo(metadata, existing)
		return svc.SetDocumentMetadata(ctx, docID, merged)
	})
}

// replayForkMetadata applies a fork run's metadata writes to the stored record
// under the document's metadata lock (P-PARSERS T2 design D4): one read, the
// replay with the fork's rule per writer (forkrun.ReplayMetadata), one write.
// Nothing is read or written without a write. A read error aborts with nothing
// written (SetDocumentMetadata is a full overwrite), as mergeDocMetadata does.
func replayForkMetadata(ctx context.Context, svc docStateSvc, docID string, writes []forkrun.MetadataWrite) error {
	if len(writes) == 0 {
		return nil
	}
	return svc.WithDocumentMetadataLock(ctx, docID, func(ctx context.Context) error {
		stored, err := svc.GetDocumentMetadataByID(ctx, docID)
		if err != nil {
			return err
		}
		record, err := forkrun.ReplayMetadata(stored, writes)
		if err != nil {
			return err
		}
		return svc.SetDocumentMetadata(ctx, docID, record)
	})
}

// applyBuiltInMetadata writes the configured built-in metadata fields into the
// document's metadata, overwriting existing values. Mirrors Python
// apply_built_in_metadata (task_executor_refactor/chunk_post_processor.py):
//   - update_time -> current timestamp "2006-01-02 15:04:05"
//   - file_name   -> the document name
func applyBuiltInMetadata(ctx context.Context, svc docStateSvc, docID, docName string, config []any) error {
	builtIn := make(map[string]any, 2)
	for _, raw := range config {
		item, ok := raw.(map[string]any)
		if !ok {
			continue
		}
		key, _ := item["key"].(string)
		switch key {
		case "update_time":
			builtIn["update_time"] = time.Now().Format("2006-01-02 15:04:05")
		case "file_name":
			if docName != "" {
				builtIn["file_name"] = docName
			}
		}
	}
	if len(builtIn) == 0 {
		return nil
	}
	return svc.WithDocumentMetadataLock(ctx, docID, func(ctx context.Context) error {
		existing, err := svc.GetDocumentMetadataByID(ctx, docID)
		if err != nil {
			return err
		}
		if existing == nil {
			existing = map[string]any{}
		}
		merged := utility.UpdateMetadataTo(existing, builtIn)
		return svc.SetDocumentMetadata(ctx, docID, merged)
	})
}
