package document

import (
	"context"
	"encoding/json"
	"fmt"
	"sort"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forksettings"
	"ragflow/internal/permission"
	permissionresponse "ragflow/internal/permission/response"
	"ragflow/internal/pyvalue"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// applyForkDatasetParserConfig is apply-parser-config on a fork-profile
// dataset (D15 §12.2, option A). The fork has no bulk apply; this one writes
// what a fork upload of the file would get today: the document's
// fork_document_config row becomes the dataset config's upload snapshot
// (document table keys and vision keys kept as the row has them,
// forksettings.DatasetConfigForDocument) and document.parser_id becomes
// get_parser's choice (forksettings.DocumentParserID). A change the fork's
// document PATCH would answer with a reset (method, OCR override, template
// groups) is written only on a document without parse output (chunk_num 0
// and progress <= 0); a parsed one keeps its settings and is counted in
// ReparseRequiredDocuments. No purge, task, counter or enrichment write.
//
// One transaction in the order of rebase invariant L18: every document row,
// then their ingestion tasks in id order (any active task refuses), the
// knowledgebase row, the profile row, then each fork_document_config row,
// planned from the locked row. A document without a fork row refuses the request before any write
// (L31). The update grant is checked again on the transaction just before the
// first write (the routing's check ran without locks). The parser_id write
// re-touches a document row held since the start.
func (s *DocumentService) applyForkDatasetParserConfig(ctx context.Context, userID, datasetID string) (*ApplyDatasetParserConfigResponse, common.ErrorCode, error) {
	result := &ApplyDatasetParserConfigResponse{DatasetID: datasetID}
	code := common.CodeServerError
	profiles := dao.NewForkProfileDAO()
	err := dao.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var docs []entity.Document
		lastID := ""
		for {
			var page []entity.Document
			if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).
				Where("kb_id = ? AND id > ?", datasetID, lastID).
				Order("id").Limit(200).Find(&page).Error; err != nil {
				return err
			}
			if len(page) == 0 {
				break
			}
			docs = append(docs, page...)
			lastID = page[len(page)-1].ID
		}
		// The documents' ingestion tasks are locked after every document row,
		// in id order (the lock order of rebase invariant L18): locking each
		// page's tasks before the next page's documents would wait in a cycle
		// with admin user delete, which locks documents, then tasks. A task
		// created since the read below belongs to a document held here, so its
		// run request waits for this transaction (it locks the document first).
		var taskIDs []string
		for start := 0; start < len(docs); start += 1000 {
			page := docs[start:min(start+1000, len(docs))]
			ids := make([]string, len(page))
			for i := range page {
				ids[i] = page[i].ID
			}
			var pageTaskIDs []string
			if err := tx.Model(&entity.IngestionTask{}).Where("document_id IN ?", ids).Pluck("id", &pageTaskIDs).Error; err != nil {
				return err
			}
			taskIDs = append(taskIDs, pageTaskIDs...)
		}
		sort.Strings(taskIDs)
		for start := 0; start < len(taskIDs); start += 1000 {
			var tasks []entity.IngestionTask
			if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).
				Where("id IN ?", taskIDs[start:min(start+1000, len(taskIDs))]).Order("id").Find(&tasks).Error; err != nil {
				return err
			}
			for _, task := range tasks {
				if !common.IsTerminalTaskStatus(task.Status) {
					code = common.CodeConflict
					return fmt.Errorf("document %s has ingestion status %q; stop parsing or wait for it to finish before applying parser settings", task.DocumentID, task.Status)
				}
			}
		}

		var kb entity.Knowledgebase
		if err := tx.Clauses(clause.Locking{Strength: "UPDATE"}).
			Where("id = ? AND status = ?", datasetID, string(entity.StatusValid)).Take(&kb).Error; err != nil {
			if dao.IsNotFoundErr(err) {
				var normalized error
				code, normalized = permissionresponse.NormalizeHidden(permission.ErrResourceNotFound)
				return normalized
			}
			return err
		}
		datasetConfig, found, err := profiles.LockProfileConfig(ctx, tx, datasetID)
		if err != nil {
			return err
		}
		if !found {
			code = common.CodeDataError
			return fmt.Errorf("dataset %s has no fork profile", datasetID)
		}

		for start := 0; start < len(docs); start += 200 {
			page := docs[start:min(start+200, len(docs))]
			ids := make([]string, len(page))
			for i := range page {
				ids[i] = page[i].ID
			}
			configs, err := profiles.DocumentConfigs(ctx, tx, datasetID, ids)
			if err != nil {
				return err
			}
			for _, id := range ids {
				if _, ok := configs[id]; !ok {
					code = common.CodeDataError
					return fmt.Errorf("%w: %s", dao.ErrNoDocumentConfig, id)
				}
			}
		}
		if s.afterForkApplyPreflight != nil {
			s.afterForkApplyPreflight(tx)
		}
		subject := permission.Subject{UserID: userID, TenantID: kb.TenantID}
		ref := permission.ResourceRef{Kind: permission.ResourceKindDataset, ID: datasetID}
		if err := permission.NewDatabaseChecker(tx).CheckResource(ctx, subject, ref, permission.OperationUpdate); err != nil {
			var normalized error
			code, normalized = permissionresponse.NormalizeHidden(err)
			return normalized
		}

		for i := range docs {
			doc := &docs[i]
			target := forksettings.DocumentParserID(doc.Type, ptrString(doc.Name), kb.ParserID)
			parserChanged := pyvalue.Lower(entity.LegacyParserID(doc.ParserID)) != pyvalue.Lower(entity.LegacyParserID(target))
			parsed := doc.ChunkNum != 0 || doc.Progress > 0
			var updated, reparse bool
			_, err := profiles.UpdateDocumentConfig(ctx, tx, doc.ID, func(_ *gorm.DB, stored map[string]any) (map[string]any, bool, error) {
				next, configReset := forksettings.DatasetConfigForDocument(stored, datasetConfig)
				if parsed && (parserChanged || configReset) {
					reparse = true
					return stored, false, nil
				}
				before, err := json.Marshal(stored)
				if err != nil {
					return nil, false, err
				}
				after, err := json.Marshal(next)
				if err != nil {
					return nil, false, err
				}
				updated = parserChanged || string(before) != string(after)
				return next, updated, nil
			})
			if err != nil {
				return err
			}
			result.TotalDocuments++
			switch {
			case reparse:
				result.ReparseRequiredDocuments++
				continue
			case !updated:
				result.UnchangedDocuments++
				continue
			}
			if parserChanged {
				if err := tx.Model(&entity.Document{}).Where("id = ?", doc.ID).Update("parser_id", target).Error; err != nil {
					return err
				}
			}
			result.UpdatedDocuments++
		}
		return nil
	})
	if err != nil {
		return nil, code, err
	}
	return result, common.CodeSuccess, nil
}
