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

package knowledge_compile

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"sort"
	"strings"
	"sync"

	"ragflow/internal/common"
	"ragflow/internal/engine"
	enginetypes "ragflow/internal/engine/types"
	kccommon "ragflow/internal/ingestion/component/knowledge_compiler/common"
)

const wikiContributionCompileKWD = "wiki_contribution_state"

type wikiContributionPage struct {
	Key       string `json:"key"`
	Slug      string `json:"slug"`
	PageType  string `json:"page_type"`
	Signature string `json:"signature"`
}

type wikiDocumentContribution struct {
	DocumentID string                 `json:"document_id"`
	Pages      []wikiContributionPage `json:"pages"`
}

type wikiContributionStore interface {
	Get(ctx context.Context, tenantID, datasetID, documentID string) (wikiDocumentContribution, bool, error)
	Put(ctx context.Context, tenantID, datasetID string, contribution wikiDocumentContribution) error
	// GetMany returns the stored contribution of every listed document that has
	// one; a document without a contribution is absent from the map.
	GetMany(ctx context.Context, tenantID, datasetID string, documentIDs []string) (map[string]wikiDocumentContribution, error)
	Delete(ctx context.Context, tenantID, datasetID, documentID string) error
	ClearDataset(ctx context.Context, tenantID, datasetID string) error
}

// wikiContributionBatchStore is the optional batch write a store can offer. A
// restore rebuilds one baseline per document of the version, under the
// per-dataset lock, so a store that cannot batch pays a round trip per document.
type wikiContributionBatchStore interface {
	PutMany(ctx context.Context, tenantID, datasetID string, contributions []wikiDocumentContribution) error
}

type engineWikiContributionStore struct {
	engine engine.DocEngine
}

// newWikiContributionStore returns the engine-backed store. A nil engine is a
// wiring mistake: the store then fails fast on every access instead of
// silently degrading to an in-memory map, which would diff contributions
// against empty state and ack a batch that merged nothing.
func newWikiContributionStore(docEngine engine.DocEngine) wikiContributionStore {
	if docEngine == nil {
		return unconfiguredWikiContributionStore{}
	}
	return &engineWikiContributionStore{engine: docEngine}
}

// unconfiguredWikiContributionStore fails fast when the consumer was assembled
// without a doc engine (see WithDocEngine).
type unconfiguredWikiContributionStore struct{}

func (unconfiguredWikiContributionStore) Get(context.Context, string, string, string) (wikiDocumentContribution, bool, error) {
	return wikiDocumentContribution{}, false, errEngineNotConfigured
}

func (unconfiguredWikiContributionStore) GetMany(context.Context, string, string, []string) (map[string]wikiDocumentContribution, error) {
	return nil, errEngineNotConfigured
}

func (unconfiguredWikiContributionStore) Put(context.Context, string, string, wikiDocumentContribution) error {
	return errEngineNotConfigured
}

func (unconfiguredWikiContributionStore) Delete(context.Context, string, string, string) error {
	return errEngineNotConfigured
}

func (unconfiguredWikiContributionStore) ClearDataset(context.Context, string, string) error {
	return errEngineNotConfigured
}

func (s *engineWikiContributionStore) Get(ctx context.Context, tenantID, datasetID, documentID string) (wikiDocumentContribution, bool, error) {
	key := wikiContributionStateID(datasetID, documentID)
	result, err := s.engine.Search(ctx, &enginetypes.SearchRequest{
		IndexNames:   []string{fmt.Sprintf("ragflow_%s", tenantID)},
		KbIDs:        []string{datasetID},
		Limit:        1,
		SelectFields: []string{"id", "compile_kwd", "type_kwd", "content_with_weight"},
		Filter: map[string]any{
			"id":            []string{key},
			"type_kwd":      wikiContributionCompileKWD,
			"available_int": 0,
		},
	})
	if err != nil {
		return wikiDocumentContribution{}, false, err
	}
	if result == nil || len(result.Chunks) == 0 {
		return wikiDocumentContribution{}, false, nil
	}
	var contribution wikiDocumentContribution
	if err := json.Unmarshal([]byte(mapStoreString(result.Chunks[0]["content_with_weight"])), &contribution); err != nil {
		return wikiDocumentContribution{}, false, fmt.Errorf("decode Wiki contribution for document %s: %w", documentID, err)
	}
	return contribution, true, nil
}

// wikiContributionGetManyChunk bounds the state ids of one GetMany search.
const wikiContributionGetManyChunk = 200

// GetMany reads the contributions of the listed documents with one search per
// chunk of state ids. The search limit is the chunk length: the engine defaults
// an unset limit to a smaller page.
func (s *engineWikiContributionStore) GetMany(ctx context.Context, tenantID, datasetID string, documentIDs []string) (map[string]wikiDocumentContribution, error) {
	found := make(map[string]wikiDocumentContribution)
	stateIDs := make([]string, 0, len(documentIDs))
	seen := make(map[string]struct{}, len(documentIDs))
	for _, documentID := range documentIDs {
		if _, dup := seen[documentID]; dup {
			continue
		}
		seen[documentID] = struct{}{}
		stateIDs = append(stateIDs, wikiContributionStateID(datasetID, documentID))
	}
	for start := 0; start < len(stateIDs); start += wikiContributionGetManyChunk {
		chunk := stateIDs[start:min(start+wikiContributionGetManyChunk, len(stateIDs))]
		result, err := s.engine.Search(ctx, &enginetypes.SearchRequest{
			IndexNames:   []string{fmt.Sprintf("ragflow_%s", tenantID)},
			KbIDs:        []string{datasetID},
			Limit:        len(chunk),
			SelectFields: []string{"id", "compile_kwd", "type_kwd", "content_with_weight"},
			Filter: map[string]any{
				"id":            chunk,
				"type_kwd":      wikiContributionCompileKWD,
				"available_int": 0,
			},
		})
		if err != nil {
			return nil, err
		}
		if result == nil {
			continue
		}
		for _, row := range result.Chunks {
			var contribution wikiDocumentContribution
			if err := json.Unmarshal([]byte(mapStoreString(row["content_with_weight"])), &contribution); err != nil {
				return nil, fmt.Errorf("decode Wiki contribution %s: %w", mapStoreString(row["id"]), err)
			}
			if _, wanted := seen[contribution.DocumentID]; wanted {
				found[contribution.DocumentID] = contribution
			}
		}
	}
	return found, nil
}

func (s *engineWikiContributionStore) Put(ctx context.Context, tenantID, datasetID string, contribution wikiDocumentContribution) error {
	row, err := wikiContributionRow(datasetID, contribution)
	if err != nil {
		return err
	}
	_, err = s.engine.InsertChunks(ctx, []map[string]any{row}, fmt.Sprintf("ragflow_%s", tenantID), datasetID, "")
	return err
}

// PutMany writes many baselines in batched engine calls. A restore rebuilds one
// per document of the version under the per-dataset lock, so a write per
// document would hold the lock for as many round trips as the dataset has
// documents.
func (s *engineWikiContributionStore) PutMany(ctx context.Context, tenantID, datasetID string, contributions []wikiDocumentContribution) error {
	if len(contributions) == 0 {
		return nil
	}
	const batchSize = 200
	rows := make([]map[string]any, 0, min(batchSize, len(contributions)))
	flush := func() error {
		if len(rows) == 0 {
			return nil
		}
		_, err := s.engine.InsertChunks(ctx, rows, fmt.Sprintf("ragflow_%s", tenantID), datasetID, "")
		rows = rows[:0]
		return err
	}
	for _, contribution := range contributions {
		row, err := wikiContributionRow(datasetID, contribution)
		if err != nil {
			return err
		}
		rows = append(rows, row)
		if len(rows) >= batchSize {
			if err := flush(); err != nil {
				return err
			}
		}
	}
	return flush()
}

// wikiContributionRow is the engine row one baseline is stored as.
func wikiContributionRow(datasetID string, contribution wikiDocumentContribution) (map[string]any, error) {
	if contribution.DocumentID == "" {
		return nil, fmt.Errorf("save Wiki contribution: document_id is required")
	}
	payload, err := json.Marshal(contribution)
	if err != nil {
		return nil, fmt.Errorf("encode Wiki contribution: %w", err)
	}
	return map[string]any{
		"id":                  wikiContributionStateID(datasetID, contribution.DocumentID),
		"doc_id":              "wiki_contribution:" + contribution.DocumentID,
		"kb_id":               datasetID,
		"compile_kwd":         "wiki",
		"type_kwd":            wikiContributionCompileKWD,
		"scope_kwd":           "doc",
		"source_doc_ids":      []string{contribution.DocumentID},
		"content_with_weight": string(payload),
		"available_int":       0,
	}, nil
}

func (s *engineWikiContributionStore) Delete(ctx context.Context, tenantID, datasetID, documentID string) error {
	_, err := s.engine.DeleteChunks(ctx, map[string]any{
		"id":    []string{wikiContributionStateID(datasetID, documentID)},
		"kb_id": datasetID,
	}, fmt.Sprintf("ragflow_%s", tenantID), datasetID)
	return err
}

func (s *engineWikiContributionStore) ClearDataset(ctx context.Context, tenantID, datasetID string) error {
	_, err := s.engine.DeleteChunks(ctx, map[string]any{
		"kb_id":         datasetID,
		"type_kwd":      wikiContributionCompileKWD,
		"available_int": 0,
	}, fmt.Sprintf("ragflow_%s", tenantID), datasetID)
	return err
}

func wikiContributionStateID(datasetID, documentID string) string {
	sum := sha256.Sum256([]byte(datasetID + "\x00" + documentID + "\x00wiki-contribution"))
	return hex.EncodeToString(sum[:])
}

type memoryWikiContributionStore struct {
	mu    sync.Mutex
	items map[string]wikiDocumentContribution
}

func (s *memoryWikiContributionStore) Get(_ context.Context, _, datasetID, documentID string) (wikiDocumentContribution, bool, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	item, ok := s.items[datasetID+"\x00"+documentID]
	return item, ok, nil
}

func (s *memoryWikiContributionStore) GetMany(_ context.Context, _, datasetID string, documentIDs []string) (map[string]wikiDocumentContribution, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	found := make(map[string]wikiDocumentContribution)
	for _, documentID := range documentIDs {
		if item, ok := s.items[datasetID+"\x00"+documentID]; ok {
			found[documentID] = item
		}
	}
	return found, nil
}

func (s *memoryWikiContributionStore) Put(_ context.Context, _, datasetID string, contribution wikiDocumentContribution) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.items[datasetID+"\x00"+contribution.DocumentID] = contribution
	return nil
}

func (s *memoryWikiContributionStore) Delete(_ context.Context, _, datasetID, documentID string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	delete(s.items, datasetID+"\x00"+documentID)
	return nil
}

func (s *memoryWikiContributionStore) ClearDataset(_ context.Context, _, datasetID string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	prefix := datasetID + "\x00"
	for key := range s.items {
		if strings.HasPrefix(key, prefix) {
			delete(s.items, key)
		}
	}
	return nil
}

func buildWikiDocumentContribution(documentID string, products []kccommon.Product) wikiDocumentContribution {
	pagesByKey := make(map[string]wikiContributionPage)
	for _, product := range products {
		if product.Variant != kccommon.VariantWiki || kccommon.MetaString(product.Meta, "kind") != "page" {
			continue
		}
		key := wikiPageMergeKey(product)
		if key == "" {
			continue
		}
		pagesByKey[key] = wikiContributionPage{
			Key:       key,
			Slug:      strings.TrimSpace(kccommon.MetaString(product.Meta, "slug")),
			PageType:  strings.ToLower(strings.TrimSpace(kccommon.MetaString(product.Meta, "page_type"))),
			Signature: wikiContributionSignature(product),
		}
	}
	keys := make([]string, 0, len(pagesByKey))
	for key := range pagesByKey {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	pages := make([]wikiContributionPage, 0, len(keys))
	for _, key := range keys {
		pages = append(pages, pagesByKey[key])
	}
	return wikiDocumentContribution{DocumentID: documentID, Pages: pages}
}

func diffWikiDocumentContribution(previous, current wikiDocumentContribution) (map[string]struct{}, map[string]struct{}) {
	previousByKey := make(map[string]wikiContributionPage, len(previous.Pages))
	for _, page := range previous.Pages {
		previousByKey[page.Key] = page
	}
	currentByKey := make(map[string]wikiContributionPage, len(current.Pages))
	for _, page := range current.Pages {
		currentByKey[page.Key] = page
	}
	affectedKeys := make(map[string]struct{})
	affectedSlugs := make(map[string]struct{})
	for key, page := range currentByKey {
		old, exists := previousByKey[key]
		if exists && old.Signature == page.Signature {
			continue
		}
		affectedKeys[key] = struct{}{}
		if page.Slug != "" {
			affectedSlugs[page.Slug] = struct{}{}
		}
	}
	for key, page := range previousByKey {
		if _, exists := currentByKey[key]; exists {
			continue
		}
		affectedKeys[key] = struct{}{}
		if page.Slug != "" {
			affectedSlugs[page.Slug] = struct{}{}
		}
	}
	return affectedKeys, affectedSlugs
}

func wikiContributionSignature(product kccommon.Product) string {
	normalized := struct {
		Content        string
		Title          string
		Topic          string
		Summary        string
		EntityNames    []string
		RelatedKBPages []string
		Outlinks       []string
		SourceChunkIDs []string
	}{
		Content:        strings.TrimSpace(product.Content),
		Title:          strings.TrimSpace(kccommon.MetaString(product.Meta, "title")),
		Topic:          kccommon.NormalizeWikiTopicPath(kccommon.MetaString(product.Meta, "topic")),
		Summary:        strings.TrimSpace(kccommon.MetaString(product.Meta, "summary")),
		EntityNames:    common.DeduplicateSorted(kccommon.MetaStringSlice(product.Meta, "entity_names")),
		RelatedKBPages: common.DeduplicateSorted(kccommon.MetaStringSlice(product.Meta, "related_kb_pages")),
		Outlinks:       common.DeduplicateSorted(kccommon.MetaStringSlice(product.Meta, "outlinks")),
		SourceChunkIDs: common.DeduplicateSorted(kccommon.MetaStringSlice(product.Meta, "source_chunk_ids")),
	}
	payload, _ := json.Marshal(normalized)
	sum := sha256.Sum256(payload)
	return hex.EncodeToString(sum[:])
}

type wikiContributionDiffResult struct {
	productsByDoc map[string][]kccommon.Product
	currentByDoc  map[string]wikiDocumentContribution
	affectedKeys  map[string]struct{}
	affectedSlugs map[string]struct{}
}

// prepareWikiContributionDiff diffs the current contribution of each completed
// document against its stored one. Every page of a replaced document's previous
// contribution is affected too: its rows can be absent from another batch's page
// load, which drops the document from the merged page while its stored
// contribution keeps the key, and an identical new signature would leave that
// disagreement in place.
func (c *Consumer) prepareWikiContributionDiff(ctx context.Context, tenantID, datasetID string, completed []BacklogEntry, deleted, replaced []string) (wikiContributionDiffResult, error) {
	if c.contributions == nil {
		// NewConsumer always installs a store (the unconfigured sentinel when
		// WithDocEngine was not passed); a nil here means the Consumer struct
		// was assembled by hand. Fail fast rather than silently diffing
		// against empty state.
		return wikiContributionDiffResult{}, errEngineNotConfigured
	}
	result := wikiContributionDiffResult{
		productsByDoc: make(map[string][]kccommon.Product, len(completed)),
		currentByDoc:  make(map[string]wikiDocumentContribution, len(completed)),
		affectedKeys:  map[string]struct{}{},
		affectedSlugs: map[string]struct{}{},
	}
	completedByDoc := make(map[string]BacklogEntry, len(completed))
	completedDocIDs := make([]string, 0, len(completed))
	seenDoc := make(map[string]struct{})
	for _, entry := range completed {
		completedByDoc[entry.DocID] = entry // last entry per doc wins, as before
		if _, ok := seenDoc[entry.DocID]; !ok {
			seenDoc[entry.DocID] = struct{}{}
			completedDocIDs = append(completedDocIDs, entry.DocID)
		}
	}
	// One query for every completed document instead of one query per document.
	productsByDocAll, err := c.reader.LoadDocProductsByDocs(ctx, tenantID, datasetID, completedDocIDs)
	if err != nil {
		return wikiContributionDiffResult{}, err
	}
	for docID, entry := range completedByDoc {
		products := productsByDocAll[docID]
		result.productsByDoc[docID] = products
		wikiProducts := products
		if len(entry.Variants) > 0 && !variantsContain(entry.Variants, "wiki") {
			wikiProducts = nil
		}
		result.currentByDoc[docID] = buildWikiDocumentContribution(docID, wikiProducts)
	}

	allDocIDs := make([]string, 0, len(completed)+len(deleted))
	for docID := range completedByDoc {
		allDocIDs = append(allDocIDs, docID)
	}
	allDocIDs = append(allDocIDs, deleted...)
	sort.Strings(allDocIDs)

	previousByDoc := make(map[string]wikiDocumentContribution, len(allDocIDs))
	missingPrevious := make(map[string]struct{})
	for _, docID := range allDocIDs {
		previous, exists, err := c.contributions.Get(ctx, tenantID, datasetID, docID)
		if err != nil {
			return wikiContributionDiffResult{}, err
		}
		if exists {
			previousByDoc[docID] = previous
		} else {
			missingPrevious[docID] = struct{}{}
		}
	}

	// Upgrade legacy datasets lazily. Before contribution snapshots existed, the
	// only durable ownership record was source_doc_ids on merged pages. Recover
	// enough page identity from those rows to retract a deleted/disabled document
	// correctly on its first post-upgrade event.
	if len(missingPrevious) > 0 {
		if reader, ok := c.reader.(mergedWikiPageReader); ok {
			mergedPages, err := reader.LoadMergedWikiPages(ctx, tenantID, datasetID)
			if err != nil {
				return wikiContributionDiffResult{}, err
			}
			legacyProducts := make(map[string][]kccommon.Product, len(missingPrevious))
			for _, page := range mergedPages {
				for _, docID := range kccommon.MetaStringSlice(page.Meta, "source_doc_ids") {
					if _, wanted := missingPrevious[docID]; wanted {
						legacyProducts[docID] = append(legacyProducts[docID], page)
					}
				}
			}
			for docID, products := range legacyProducts {
				previousByDoc[docID] = buildWikiDocumentContribution(docID, products)
			}
		}
	}

	for _, docID := range allDocIDs {
		previous := previousByDoc[docID]
		current, completedNow := result.currentByDoc[docID]
		if !completedNow {
			current = wikiDocumentContribution{DocumentID: docID}
		}
		keys, slugs := diffWikiDocumentContribution(previous, current)
		for key := range keys {
			result.affectedKeys[key] = struct{}{}
		}
		for slug := range slugs {
			result.affectedSlugs[slug] = struct{}{}
		}
	}
	for _, docID := range replaced {
		for _, page := range previousByDoc[docID].Pages {
			result.affectedKeys[page.Key] = struct{}{}
			if page.Slug != "" {
				result.affectedSlugs[page.Slug] = struct{}{}
			}
		}
	}
	return result, nil
}

// selectWikiPagesForMerge keeps the loaded document-level page rows that belong
// in the rewritten merged pages. A row is a (document, key) pair and must carry an
// affected key; then:
//  1. a document completed in this batch keeps the key only if the contribution
//     this batch commits holds it;
//  2. a document retracted in this batch (deleted or disabled) keeps nothing;
//  3. any other document that has a stored contribution keeps the key only if
//     that contribution holds it;
//  4. any other document keeps its rows if it has no database to read, or a
//     document row whose status is not 0 (NULL included).
//
// The page load itself does not read the document status, so a status change that
// commits during the batch cannot make the merged page disagree with the
// contribution the batch commits.
func (c *Consumer) selectWikiPagesForMerge(ctx context.Context, tenantID, datasetID string, pages []kccommon.Product, diff wikiContributionDiffResult, retracted []string) ([]kccommon.Product, error) {
	retractedSet := make(map[string]struct{}, len(retracted))
	for _, docID := range retracted {
		retractedSet[docID] = struct{}{}
	}
	var affected []kccommon.Product
	var outsideDocs []string
	seenOutside := make(map[string]struct{})
	for _, page := range pages {
		if _, ok := diff.affectedKeys[wikiPageMergeKey(page)]; !ok {
			continue
		}
		affected = append(affected, page)
		if _, completedNow := diff.currentByDoc[page.DocID]; completedNow {
			continue
		}
		if _, gone := retractedSet[page.DocID]; gone {
			continue
		}
		if _, dup := seenOutside[page.DocID]; !dup {
			seenOutside[page.DocID] = struct{}{}
			outsideDocs = append(outsideDocs, page.DocID)
		}
	}
	sort.Strings(outsideDocs)
	var stored map[string]wikiDocumentContribution
	if len(outsideDocs) > 0 {
		var err error
		if stored, err = c.contributions.GetMany(ctx, tenantID, datasetID, outsideDocs); err != nil {
			return nil, err
		}
	}
	var withoutContribution []string
	for _, docID := range outsideDocs {
		if _, ok := stored[docID]; !ok {
			withoutContribution = append(withoutContribution, docID)
		}
	}
	var statuses map[string]sql.NullString
	if c.db != nil && len(withoutContribution) > 0 {
		var err error
		if statuses, err = c.documentStatuses(ctx, withoutContribution); err != nil {
			return nil, fmt.Errorf("knowledge_compile: read document status for dataset %s: %w", datasetID, err)
		}
	}
	kept := make([]kccommon.Product, 0, len(affected))
	for _, page := range affected {
		key := wikiPageMergeKey(page)
		if current, completedNow := diff.currentByDoc[page.DocID]; completedNow {
			if contributionHoldsKey(current, key) {
				kept = append(kept, page)
			}
			continue
		}
		if _, gone := retractedSet[page.DocID]; gone {
			continue
		}
		if contribution, ok := stored[page.DocID]; ok {
			if contributionHoldsKey(contribution, key) {
				kept = append(kept, page)
			}
			continue
		}
		if c.db == nil {
			kept = append(kept, page)
			continue
		}
		if status, found := statuses[page.DocID]; found && !(status.Valid && status.String == "0") {
			kept = append(kept, page)
		}
	}
	return kept, nil
}

func contributionHoldsKey(contribution wikiDocumentContribution, key string) bool {
	for _, page := range contribution.Pages {
		if page.Key == key {
			return true
		}
	}
	return false
}

func (c *Consumer) commitWikiContributions(ctx context.Context, tenantID, datasetID string, current map[string]wikiDocumentContribution, deleted []string) error {
	for documentID, contribution := range current {
		if len(contribution.Pages) == 0 {
			if err := c.contributions.Delete(ctx, tenantID, datasetID, documentID); err != nil {
				return fmt.Errorf("delete Wiki contribution for document %s: %w", documentID, err)
			}
			continue
		}
		if err := c.contributions.Put(ctx, tenantID, datasetID, contribution); err != nil {
			return fmt.Errorf("save Wiki contribution for document %s: %w", documentID, err)
		}
	}
	for _, documentID := range deleted {
		if err := c.contributions.Delete(ctx, tenantID, datasetID, documentID); err != nil {
			return fmt.Errorf("delete Wiki contribution for document %s: %w", documentID, err)
		}
	}
	return nil
}
