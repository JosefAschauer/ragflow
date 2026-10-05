package forkrun

import (
	"context"
	"fmt"
	"strings"

	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/storage"

	"gorm.io/gorm"
)

// EnginePurger removes a document's fork-run output, in the order of the
// fork's _purge_document_chunks (document_service.py:1406-1470): chunk images,
// text rows, document metadata, then the run's ledger rows only after every
// other step succeeded. Each step is idempotent, so a failed purge is retried.
// Vision points are not purged here: vision is refused (fail closed), so a
// fork run never writes them yet.
type EnginePurger struct {
	DB      *gorm.DB
	Engine  engine.DocEngine
	Objects storage.Storage
}

func (p EnginePurger) PurgeDocument(ctx context.Context, tenantID, kbID, docID string) error {
	index := "ragflow_" + tenantID
	objects := map[[2]string]bool{}
	var inventory []entity.ForkObjectInventory
	if err := p.DB.WithContext(ctx).Where("doc_id = ?", docID).Find(&inventory).Error; err != nil {
		return fmt.Errorf("read object inventory: %w", err)
	}
	for _, row := range inventory {
		objects[[2]string{row.Bucket, row.Key}] = true
	}
	exists, err := p.Engine.ChunkStoreExists(ctx, index, kbID)
	if err != nil {
		return fmt.Errorf("check text collection: %w", err)
	}
	if exists {
		refs, err := p.imageRefs(ctx, index, kbID, docID)
		if err != nil {
			return err
		}
		for _, ref := range refs {
			objects[ref] = true
		}
	}
	for object := range objects {
		if err := p.Objects.Remove(ctx, object[0], object[1]); err != nil {
			return fmt.Errorf("remove object %s/%s: %w", object[0], object[1], err)
		}
	}
	if exists {
		if _, err := p.Engine.DeleteChunks(ctx, map[string]any{"doc_id": docID}, index, kbID); err != nil {
			return fmt.Errorf("delete text rows: %w", err)
		}
	}
	metadataExists, err := p.Engine.MetadataStoreExists(ctx, tenantID)
	if err != nil {
		return fmt.Errorf("check metadata store: %w", err)
	}
	if metadataExists {
		if _, err := p.Engine.DeleteMetadata(ctx, map[string]any{"id": docID}, tenantID); err != nil {
			return fmt.Errorf("delete document metadata: %w", err)
		}
	}
	return p.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		if err := tx.Where("doc_id = ?", docID).Delete(&entity.ForkObjectInventory{}).Error; err != nil {
			return err
		}
		return tx.Where("doc_id = ? AND task_type = ''", docID).Delete(&entity.Task{}).Error
	})
}

// imageRefs reads the document's img_id and display_img_id references. An
// image name is "<kb_id>-<key>" (the fork's image2id); only names in this
// dataset's bucket are taken, never split on another hyphen.
func (p EnginePurger) imageRefs(ctx context.Context, index, kbID, docID string) ([][2]string, error) {
	result, err := p.Engine.Search(ctx, &types.SearchRequest{IndexNames: []string{index}, KbIDs: []string{kbID},
		Filter: map[string]any{"doc_id": docID}, SelectFields: []string{"img_id", "display_img_id"},
		IncludeUnavailable: true, Limit: 1 << 30})
	if err != nil {
		return nil, fmt.Errorf("read image references: %w", err)
	}
	var refs [][2]string
	prefix := kbID + "-"
	for _, chunk := range result.Chunks {
		for _, field := range []string{"img_id", "display_img_id"} {
			name, _ := chunk[field].(string)
			if key, ok := strings.CutPrefix(name, prefix); ok && key != "" {
				refs = append(refs, [2]string{kbID, key})
			}
		}
	}
	return refs, nil
}
