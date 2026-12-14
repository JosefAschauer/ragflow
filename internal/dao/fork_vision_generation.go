package dao

import (
	"context"
	"fmt"

	"ragflow/internal/common"
	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// DatasetVisionGeneration reads knowledgebase.vision_generation of the
// dataset; no row is an error.
func DatasetVisionGeneration(ctx context.Context, db *gorm.DB, kbID string) (int64, error) {
	var values []int32
	if err := db.WithContext(ctx).Model(&entity.Knowledgebase{}).Where("id = ?", kbID).Limit(1).
		Pluck("vision_generation", &values).Error; err != nil {
		return 0, fmt.Errorf("vision generation of dataset %s: %w", kbID, err)
	}
	if len(values) == 0 {
		return 0, fmt.Errorf("vision generation of dataset %s: no knowledgebase row", kbID)
	}
	return int64(values[0]), nil
}

// DocumentVisionGenerations is current followed by every other distinct
// vision_generation of the document's ledger and enrichment rows, ascending
// (P-RC267 U9 C1): a run stamps its ledger with the generation it wrote its
// points in, and an enrichment row the generation of its verdict, so a purge
// at these generations reaches every point the document's runs wrote, also
// after a bump. These are the rows the purge deletes last; a failed read fails
// the purge before any change.
func DocumentVisionGenerations(ctx context.Context, db *gorm.DB, docID string, current int64) ([]int64, error) {
	var stamped []int32
	if err := db.WithContext(ctx).Model(&entity.Task{}).Where("doc_id = ? AND task_type IN ?", docID, []string{"", common.TaskTypeArtifactEnrichment}).
		Distinct().Order("vision_generation").Pluck("vision_generation", &stamped).Error; err != nil {
		return nil, fmt.Errorf("vision generations of document %s: %w", docID, err)
	}
	generations := []int64{current}
	for _, value := range stamped {
		if at := int64(value); at != current {
			generations = append(generations, at)
		}
	}
	return generations, nil
}

// DatasetVisionGenerations is current followed by every other distinct
// vision_generation that a ledger or enrichment row of any document of the
// dataset names, ascending: DocumentVisionGenerations over the dataset. It is
// the generation set of a read that does not know the owning document (the
// legacy image route). Its task predicate is DocumentVisionGenerations' and it
// has no document.status filter, so the generations of one document are a
// subset of it. task has no kb_id column; the dataset's documents come from a
// subquery.
func DatasetVisionGenerations(ctx context.Context, db *gorm.DB, kbID string, current int64) ([]int64, error) {
	var stamped []int32
	docs := db.Model(&entity.Document{}).Select("id").Where("kb_id = ?", kbID)
	if err := db.WithContext(ctx).Model(&entity.Task{}).Where("doc_id IN (?) AND task_type IN ?", docs, []string{"", common.TaskTypeArtifactEnrichment}).
		Distinct().Order("vision_generation").Pluck("vision_generation", &stamped).Error; err != nil {
		return nil, fmt.Errorf("vision generations of dataset %s: %w", kbID, err)
	}
	generations := []int64{current}
	for _, value := range stamped {
		if at := int64(value); at != current {
			generations = append(generations, at)
		}
	}
	return generations, nil
}
