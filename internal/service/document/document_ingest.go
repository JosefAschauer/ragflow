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

package document

import (
	"context"
	"errors"
	"fmt"
	"ragflow/internal/dao"
	"ragflow/internal/service"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/permission"
	permissionresponse "ragflow/internal/permission/response"
)

func (s *DocumentService) ListIngestionTasks(ctx context.Context, datasetID *string, page, pageSize int) ([]*entity.IngestionTask, error) {
	return s.ingestionTaskSvc.List(ctx, datasetID, page, pageSize)
}

func (s *DocumentService) IngestDocuments(ctx context.Context, datasetID string, docIDs []string) ([]*service.ParseDocumentResponse, error) {
	if permission.UserIDFromContext(ctx) == "" {
		return nil, permission.ErrUnauthenticated
	}
	if _, err := s.kbDAO.GetByID(ctx, dao.DB, datasetID); err != nil {
		if dao.IsNotFoundErr(err) {
			return nil, permission.ErrResourceNotFound
		}
		return nil, fmt.Errorf("failed to fetch dataset: %w", err)
	}
	for _, docID := range common.Deduplicate(docIDs) {
		doc, err := s.documentDAO.GetByDocumentIDAndDatasetID(ctx, dao.DB, docID, datasetID)
		if err != nil {
			if dao.IsNotFoundErr(err) {
				continue
			}
			return nil, fmt.Errorf("failed to fetch document: %w", err)
		}
		if doc == nil {
			continue
		}
		if err := requireDocumentParserFeature(ctx, doc); err != nil {
			return nil, err
		}
		if err := service.CheckDocumentWrite(ctx, docID, datasetID, permission.OperationRun, ""); err != nil {
			_, permissionErr := permissionresponse.Normalize(err)
			return nil, permissionErr
		}
	}
	responses, err := s.ingestionTaskSvc.CreateForDocuments(ctx, datasetID, docIDs)
	if err != nil {
		return nil, err
	}
	common.Info(fmt.Sprintf("parse documents, dataset: %s, documents: %v", datasetID, docIDs))
	return responses, nil
}

func (s *DocumentService) StopIngestionTasks(ctx context.Context, tasks []string) ([]*entity.IngestionTask, error) {
	return s.stopIngestionTasks(ctx, tasks)
}

func (s *DocumentService) RemoveIngestionTasks(ctx context.Context, tasks []string) ([]map[string]string, error) {
	userID := permission.UserIDFromContext(ctx)
	return s.ingestionTaskSvc.RemoveMany(ctx, tasks, &userID)
}

func (s *DocumentService) Ingest(ctx context.Context, req *IngestDocumentRequest) (common.ErrorCode, error) {
	// _run_sync's first check (document_api.py:1570-1571).
	visionToggle, err := ingestVisionToggle(req.EnableVisionRAG)
	if err != nil {
		return common.CodeArgumentError, err
	}
	run := fmt.Sprint(req.Run)

	docs, err := s.documentDAO.GetByIDs(ctx, dao.DB, req.DocIDs)
	if err != nil {
		return common.CodeExceptionError, fmt.Errorf("fail to get documents: %w", err)
	}

	docsByID := make(map[string]*entity.Document, len(docs))
	for _, doc := range docs {
		if doc != nil {
			docsByID[doc.ID] = doc
		}
	}

	// First pass: validate every document exists before mutating any state, so
	// a single invalid doc rejects the whole request. Collect the distinct
	// datasets once so their rows are fetched in one query; a batch often
	// contains many documents from the same KB. Authorization stays on the
	// per-document seam in the ordered loop below — dataset rows are batched,
	// but the write check is not.
	kbIDs := make([]string, 0, len(req.DocIDs))
	seenKB := make(map[string]struct{}, len(req.DocIDs))
	for _, docID := range req.DocIDs {
		doc := docsByID[docID]
		if doc == nil {
			// Existence is reported by the ordered validation loop below so a
			// missing dataset on an earlier document still wins.
			continue
		}
		if _, seen := seenKB[doc.KbID]; seen {
			continue
		}
		seenKB[doc.KbID] = struct{}{}
		kbIDs = append(kbIDs, doc.KbID)
	}
	loadedKBs, loadErr := service.LoadKBsInOrder(ctx, dao.DB, s.kbDAO, kbIDs)
	if loadErr != nil {
		return common.CodeDataError, fmt.Errorf("dataset not found")
	}
	kbByID := make(map[string]*entity.Knowledgebase, len(loadedKBs))
	for i, kb := range loadedKBs {
		if kb != nil {
			kbByID[kbIDs[i]] = kb
		}
	}

	type validatedDoc struct {
		doc *entity.Document
		kb  *entity.Knowledgebase
	}
	validated := make([]validatedDoc, 0, len(req.DocIDs))
	validatedIDs := make([]string, 0, len(req.DocIDs))
	for _, docID := range req.DocIDs {
		doc := docsByID[docID]
		if doc == nil {
			return common.CodeDataError, fmt.Errorf("document not found")
		}
		kb := kbByID[doc.KbID]
		if kb == nil {
			return common.CodeDataError, fmt.Errorf("dataset not found")
		}
		if err := service.CheckDocumentWrite(ctx, docID, doc.KbID, permission.OperationRun, ""); err != nil {
			code, permissionErr := permissionresponse.Normalize(err)
			return code, permissionErr
		}
		validated = append(validated, validatedDoc{doc, kb})
		validatedIDs = append(validatedIDs, docID)
	}
	// A fork document without its fork row cannot take enable_vision_rag:
	// refused before any document of the request changes.
	if visionToggle != nil {
		for _, vd := range validated {
			if _, err := checkForkDocumentRow(ctx, vd.doc, "enable_vision_rag"); err != nil {
				return common.CodeDataError, err
			}
		}
	}

	// Start parsing: filter out in-flight documents (RUNNING, SCHEDULED,
	// CREATED, STOPPING) so active parses continue undisturbed, and skip
	// already COMPLETED documents when delete is false to avoid duplicate
	// chunk errors. Only documents requiring a new parse run are started.
	if run == string(entity.TaskStatusRunning) {
		taskMap := make(map[string]*entity.IngestionTask, len(validatedIDs))
		if s.ingestionTaskDAO != nil && len(validatedIDs) > 0 {
			taskMap, err = s.ingestionTaskDAO.GetLatestByDocumentIDs(ctx, dao.DB, validatedIDs)
			if err != nil {
				return common.CodeExceptionError, fmt.Errorf("fail to get ingestion tasks: %w", err)
			}
		}

		// ordered keeps the request's order of the documents started and of
		// the completed ones that only take the toggle, so the writes happen
		// in the fork's loop order (review_f_f_fix N4).
		type ingestStep struct {
			validatedDoc
			toggleOnly bool
		}
		toStart := make([]validatedDoc, 0, len(validated))
		ordered := make([]ingestStep, 0, len(validated))
		for _, vd := range validated {
			task := taskMap[vd.doc.ID]
			if task != nil && common.IsActiveTaskStatus(task.Status) {
				common.Debug(fmt.Sprintf("skip document %s ingestion, active task status: %s", vd.doc.ID, task.Status))
				continue
			}
			if !req.Delete && task != nil && task.Status == common.COMPLETED {
				common.Debug(fmt.Sprintf("skip document %s ingestion, already completed and delete is false", vd.doc.ID))
				// The fork's loop stores enable_vision_rag for such a document
				// too (_run_sync writes it before deciding anything else).
				if visionToggle != nil {
					ordered = append(ordered, ingestStep{validatedDoc: vd, toggleOnly: true})
				}
				continue
			}
			toStart = append(toStart, vd)
			ordered = append(ordered, ingestStep{validatedDoc: vd})
		}

		if skipped := len(validated) - len(toStart); skipped > 0 {
			common.Info(fmt.Sprintf("batch ingest: requested %d, started %d, skipped %d", len(validated), len(toStart), skipped))
		}

		if len(ordered) == 0 {
			return common.CodeSuccess, nil
		}

		opts := StartParseOptions{ApplyKB: req.ApplyKB, RerunWithDelete: req.Delete, EnableVisionRAG: visionToggle}
		if req.Delete {
			// A re-parse with delete takes one guard over the batch's fork-profile
			// documents and admits them all before the first clear (rebase
			// invariant L32): a refusal changes no document of the request.
			docs := make([]*entity.Document, 0, len(toStart))
			kbs := make(map[string]*entity.Knowledgebase, len(toStart))
			for _, vd := range toStart {
				docs = append(docs, vd.doc)
				kbs[vd.kb.ID] = vd.kb
			}
			var overlay map[string]any
			if visionToggle != nil {
				overlay = map[string]any{"enable_vision_rag": *visionToggle}
			}
			guard, admission, err := s.PrepareForkReparseWith(ctx, docs, kbs, overlay)
			if err != nil {
				if errors.Is(err, forkrun.ErrNotAdmitted) {
					return common.CodeDataError, err
				}
				return common.CodeExceptionError, err
			}
			defer guard.Release()
			ctx = forkrun.WithGuard(ctx, guard)
			opts.Admission = admission
		}
		for _, step := range ordered {
			doc := step.doc
			kb := step.kb
			if step.toggleOnly {
				if err := applyForkVisionToggle(ctx, doc, *visionToggle); err != nil {
					return common.CodeExceptionError, err
				}
				continue
			}
			if err = s.StartParseDocuments(ctx, doc, kb, opts); err != nil {
				common.Error(fmt.Sprintf("go side, doc %s, start parse", doc.ID), err)
				return common.CodeExceptionError, err
			}
		}
		return common.CodeSuccess, nil
	}

	for _, vd := range validated {
		doc := vd.doc
		kb := vd.kb

		// Cancel: RequestStop (STOPPING) and update doc state. Do NOT
		// delete the ingestion task or chunks here — deletion races with
		// the worker's async markStopped/settleToTerminal flow. Once the
		// worker detects STOPPING and transitions to STOPPED, the task
		// is terminal and can be safely cleaned up.
		if run == string(entity.TaskStatusCancel) {
			if err = s.CancelDocParse(ctx, doc); err != nil {
				common.Error(fmt.Sprintf("go side, start to process %s, run is cancel", doc.ID), err)
				if errors.Is(err, ErrParseNotRunning) {
					// Mirror the Python /documents/ingest endpoint's message.
					return common.CodeDataError, errors.New("Cannot cancel a task that is not in RUNNING status")
				}
				return common.CodeDataError, err
			}
			if err = s.documentDAO.UpdateByID(ctx, dao.DB, doc.ID, map[string]interface{}{
				"progress": 0,
				// The content this document holds is about to be replaced by the run,
				// so the marker saying it was replayed from a dataset version no
				// longer describes it.
				"restored_version": nil,
			}); err != nil {
				common.Error(fmt.Sprintf("go side, doc %s, UpdateByID failed", doc.ID), err)
				return common.CodeExceptionError, err
			}
			if visionToggle != nil {
				if err := applyForkVisionToggle(ctx, doc, *visionToggle); err != nil {
					return common.CodeExceptionError, err
				}
			}
			continue
		}

		// Delete-only: user asked to remove prior parse results without
		// starting a new parse. RUNNING already continued above. The results
		// go first, so a refused clear (rebase invariant L24) leaves the
		// document as it was. The clear is serialized with StartParseDocuments
		// so a concurrent parse cannot reuse the task while its old cache
		// state is being removed.
		if req.Delete {
			unlock := lockDocumentParse(doc.ID)
			err := s.clearDocumentParseResults(ctx, doc, kb.TenantID, taskTerminalMessageParseResultsDeleted)
			unlock()
			if err != nil {
				return common.CodeExceptionError, err
			}
		}
		if err = s.documentDAO.UpdateByID(ctx, dao.DB, doc.ID, map[string]interface{}{
			"progress": 0,
			// The content this document holds is about to be replaced by the run,
			// so the marker saying it was replayed from a dataset version no longer
			// describes it.
			"restored_version": nil,
		}); err != nil {
			common.Error(fmt.Sprintf("go side, doc %s, UpdateByID failed", doc.ID), err)
			return common.CodeExceptionError, err
		}
		// The fork stores enable_vision_rag whatever `run` is.
		if visionToggle != nil {
			if err := applyForkVisionToggle(ctx, doc, *visionToggle); err != nil {
				return common.CodeExceptionError, err
			}
		}
	}

	return common.CodeSuccess, nil
}
