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

package document

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/engine"
	enginetypes "ragflow/internal/engine/types"
	kccommon "ragflow/internal/ingestion/component/knowledge_compiler/common"
	"ragflow/internal/ingestion/knowledge_compile"

	"go.uber.org/zap"
)

const sourceChunkAvailabilityBatchSize = 1000

// updateDocumentChunkAvailability changes retrieval visibility for every row a
// disabled/enabled document is allowed to expose: its ordinary source chunks and
// its per-document final compiled products (tree / structure / mindmap — the wiki
// variant is hidden at write time, see markCompiledProductsHidden). The TOC row,
// wiki staging rows and unknown-kwd rows are skipped; see
// loadAvailabilityToggleChunkIDs.
func (s *DocumentService) updateDocumentChunkAvailability(ctx context.Context, tenantID, datasetID, documentID string, available int) error {
	if s.docEngine == nil {
		return fmt.Errorf("document engine not initialized")
	}
	indexName := fmt.Sprintf("ragflow_%s", tenantID)
	stores, err := s.documentRowStores(ctx, datasetID)
	if err != nil {
		return err
	}
	// Each store's ids are loaded on that store and updated on it: the source
	// rows of a fork document sit in the router's fork store, its final
	// compiled products in the compile store.
	for _, de := range stores {
		ids, err := s.loadAvailabilityToggleChunkIDs(ctx, de, indexName, datasetID, documentID)
		if err != nil {
			return err
		}
		for start := 0; start < len(ids); start += sourceChunkAvailabilityBatchSize {
			end := min(start+sourceChunkAvailabilityBatchSize, len(ids))
			if err := de.UpdateChunks(ctx,
				map[string]any{"id": ids[start:end]},
				map[string]any{"available_int": available},
				indexName,
				datasetID,
			); err != nil {
				return err
			}
		}
	}
	return nil
}

// loadAvailabilityToggleChunkIDs returns the document's own rows whose
// availability follows the document status: source chunks (no compile_kwd) and
// final compiled products (a compile_kwd mapping to a non-wiki variant). Skipped:
// the TOC row (isTOCRow), the wiki variant (wiki_page / wiki_section), whose
// per-document rows are staging for the dataset-level merge, and unknown-kwd
// rows such as the wiki_map_active state row or the legacy, KB-scoped
// wiki_page_graph blob.
func (s *DocumentService) loadAvailabilityToggleChunkIDs(ctx context.Context, de engine.DocEngine, indexName, datasetID, documentID string) ([]string, error) {
	ids := make([]string, 0)
	for offset := 0; ; offset += sourceChunkAvailabilityBatchSize {
		searchCtx, cancel := context.WithTimeout(ctx, cleanupBatchTimeout)
		result, err := de.Search(searchCtx, &enginetypes.SearchRequest{
			IndexNames:   []string{indexName},
			KbIDs:        []string{datasetID},
			Offset:       offset,
			Limit:        sourceChunkAvailabilityBatchSize,
			SelectFields: []string{"id", "compile_kwd", "type_kwd", "toc_kwd"},
			Filter:       map[string]any{"doc_id": []string{documentID}},
		})
		cancel()
		if err != nil {
			return nil, err
		}
		if result == nil || len(result.Chunks) == 0 {
			break
		}
		for _, row := range result.Chunks {
			if enginetypes.IsNavigationRow(row) || isTOCRow(row) {
				continue
			}
			if kwd := strings.TrimSpace(documentStoreString(row["compile_kwd"])); kwd != "" {
				variant, variantErr := knowledge_compile.KwdToVariant(kwd)
				if variantErr != nil || variant == kccommon.VariantWiki {
					continue
				}
			}
			if id := strings.TrimSpace(documentStoreString(row["id"])); id != "" {
				ids = append(ids, id)
			}
		}
		if int64(offset+len(result.Chunks)) >= result.Total {
			break
		}
	}
	return ids, nil
}

// isTOCRow reports whether row is a document's TOC row: a non-blank toc_kwd
// value. The TOC row is stored at available_int 0 and read by doc_id and
// toc_kwd, never retrieved as evidence, so a status toggle leaves it alone.
func isTOCRow(row map[string]any) bool {
	switch v := row["toc_kwd"].(type) {
	case string:
		return strings.TrimSpace(v) != ""
	case []string:
		for _, s := range v {
			if strings.TrimSpace(s) != "" {
				return true
			}
		}
	case []any:
		for _, item := range v {
			if s, ok := item.(string); ok && strings.TrimSpace(s) != "" {
				return true
			}
		}
	}
	return false
}

// cleanupDeletePasses bounds the delete-and-rescan passes of a re-parse
// cleanup step: an offset scan does not guarantee its page order on every
// engine, so a row a pass skipped is found by the next scan.
const cleanupDeletePasses = 3

var (
	// errCompiledRowsRemain is ROWS-REMAIN: compiled rows of the document are
	// still in the store after every delete pass.
	errCompiledRowsRemain = errors.New("compiled rows remain after the delete passes")
	// errSourceRowsRemain is SOURCES-REMAIN: source chunks of the document are
	// still in the store after every delete pass.
	errSourceRowsRemain = errors.New("source chunks remain after the delete passes")
)

// isSourceChunkRow selects the document's source chunks: rows without a
// compile_kwd, navigation rows excepted.
func isSourceChunkRow(row map[string]any) bool {
	return !enginetypes.IsNavigationRow(row) && strings.TrimSpace(documentStoreString(row["compile_kwd"])) == ""
}

// isCompiledChunkRow selects the document's compiled rows in every stored
// shape (IsCompilationRow), navigation rows excepted.
func isCompiledChunkRow(row map[string]any) bool {
	return !enginetypes.IsNavigationRow(row) && enginetypes.IsCompilationRow(row)
}

// loadDocumentRowIDs scans the document's rows of de by doc_id, hidden rows
// included, and returns the ids of the rows keep selects. Every id is
// collected before the caller deletes any.
func (s *DocumentService) loadDocumentRowIDs(ctx context.Context, de engine.DocEngine, indexName, datasetID, documentID string, keep func(map[string]any) bool) ([]string, error) {
	ids := make([]string, 0)
	for offset := 0; ; offset += sourceChunkAvailabilityBatchSize {
		searchCtx, cancel := context.WithTimeout(ctx, cleanupBatchTimeout)
		result, err := de.Search(searchCtx, &enginetypes.SearchRequest{
			IndexNames:         []string{indexName},
			KbIDs:              []string{datasetID},
			Offset:             offset,
			Limit:              sourceChunkAvailabilityBatchSize,
			SelectFields:       []string{"id", "compile_kwd", "type_kwd"},
			Filter:             map[string]any{"doc_id": []string{documentID}},
			IncludeUnavailable: true,
		})
		cancel()
		if err != nil {
			return nil, err
		}
		if result == nil || len(result.Chunks) == 0 {
			break
		}
		for _, row := range result.Chunks {
			if !keep(row) {
				continue
			}
			if id := strings.TrimSpace(documentStoreString(row["id"])); id != "" {
				ids = append(ids, id)
			}
		}
		if int64(offset+len(result.Chunks)) >= result.Total {
			break
		}
	}
	return ids, nil
}

// deleteDocumentRows deletes the document's rows keep selects, on de, by
// {id, kb_id} in batches, rescans, and repeats up to cleanupDeletePasses times; rows
// still found after the last pass return remain.
func (s *DocumentService) deleteDocumentRows(ctx context.Context, de engine.DocEngine, tenantID, datasetID, documentID string, keep func(map[string]any) bool, remain error) error {
	if de == nil {
		return nil
	}
	indexName := fmt.Sprintf("ragflow_%s", tenantID)
	for pass := 0; ; pass++ {
		ids, err := s.loadDocumentRowIDs(ctx, de, indexName, datasetID, documentID, keep)
		if err != nil {
			return err
		}
		if len(ids) == 0 {
			return nil
		}
		if pass == cleanupDeletePasses {
			return fmt.Errorf("document %s: %d rows: %w", documentID, len(ids), remain)
		}
		for start := 0; start < len(ids); start += sourceChunkAvailabilityBatchSize {
			end := min(start+sourceChunkAvailabilityBatchSize, len(ids))
			batchCtx, cancel := context.WithTimeout(ctx, cleanupBatchTimeout)
			_, err = de.DeleteChunks(batchCtx, map[string]any{
				"id":    ids[start:end],
				"kb_id": datasetID,
			}, indexName, datasetID)
			cancel()
			if err != nil {
				return err
			}
		}
	}
}

// deleteSourceChunks removes the document's source chunks and verifies that
// none is left (SOURCES-REMAIN). Reparse is the migration boundary for
// parent-child IDs: the scan includes hidden parent rows so old hash(mom)
// rows are removed with their children before new document-scoped rows are
// written.
func (s *DocumentService) deleteSourceChunks(ctx context.Context, tenantID, datasetID, documentID string) error {
	return s.deleteDocumentRows(ctx, s.docEngine, tenantID, datasetID, documentID, isSourceChunkRow, errSourceRowsRemain)
}

// deleteDocumentCompiledChunks removes every compiled row of the document
// (wiki, tree, mind map, graph rows, hidden or visible, in every stored shape)
// and verifies that none is left (ROWS-REMAIN). Navigation rows are not among
// them; the document's nav_doc row is hidden, so the cleanup's available_int 0
// delete removes it, and no row of the document is left after a re-parse
// cleanup. The re-parse cleanup owns these rows: the consumer's doc_deleted
// retracts only dataset-level products.
func (s *DocumentService) deleteDocumentCompiledChunks(ctx context.Context, tenantID, datasetID, documentID string) error {
	return s.deleteDocumentRows(ctx, s.compileStore(), tenantID, datasetID, documentID, isCompiledChunkRow, errCompiledRowsRemain)
}

// deleteDocumentGeneratedChunks removes document-scoped compiler products from
// the compile store, without touching source chunks or dataset-level merged
// products. A fork document's rows in the fork store are already gone: its
// purge deleted every one of them.
func (s *DocumentService) deleteDocumentGeneratedChunks(ctx context.Context, tenantID, datasetID, documentID string) error {
	compile := s.compileStore()
	if compile == nil {
		return nil
	}
	batchCtx, cancel := context.WithTimeout(ctx, cleanupBatchTimeout)
	_, err := compile.DeleteChunks(batchCtx, map[string]any{
		"doc_id":        documentID,
		"kb_id":         datasetID,
		"available_int": 0,
	}, fmt.Sprintf("ragflow_%s", tenantID), datasetID)
	cancel()
	return err
}

func (s *DocumentService) markDocumentWikiDirty(ctx context.Context, tenantID, datasetID, documentID string) {
	markCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 15*time.Second)
	defer cancel()
	if err := knowledge_compile.MarkWikiDocumentDirty(markCtx, tenantID, datasetID, documentID, nil, 0); err != nil {
		common.Warn("document mutation: failed to schedule Wiki refresh",
			zap.String("document_id", documentID), zap.Error(err))
	}
}

func documentStoreString(value any) string {
	switch typed := value.(type) {
	case string:
		return typed
	case []string:
		if len(typed) == 1 {
			return typed[0]
		}
	case []any:
		if len(typed) == 1 {
			if text, ok := typed[0].(string); ok {
				return text
			}
		}
	}
	return ""
}
