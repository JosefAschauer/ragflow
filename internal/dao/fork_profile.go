package dao

import (
	"context"
	"errors"

	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// ForkProfileDAO reads and writes the fork-owned profile tables.
type ForkProfileDAO struct{}

func NewForkProfileDAO() *ForkProfileDAO { return &ForkProfileDAO{} }

// Get returns the dataset's fork profile, or nil when the dataset has none.
func (ForkProfileDAO) Get(ctx context.Context, db *gorm.DB, kbID string) (*entity.ForkDatasetProfile, error) {
	var row entity.ForkDatasetProfile
	err := db.WithContext(ctx).Where("kb_id = ?", kbID).First(&row).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &row, nil
}

// Create writes the profile row; callers pass the dataset's create transaction.
func (ForkProfileDAO) Create(ctx context.Context, tx *gorm.DB, row *entity.ForkDatasetProfile) error {
	return tx.WithContext(ctx).Create(row).Error
}

// GetDocumentConfig returns a document's fork parser_config overrides, or nil.
func (ForkProfileDAO) GetDocumentConfig(ctx context.Context, db *gorm.DB, docID string) (*entity.ForkDocumentConfig, error) {
	var row entity.ForkDocumentConfig
	err := db.WithContext(ctx).Where("doc_id = ?", docID).First(&row).Error
	if errors.Is(err, gorm.ErrRecordNotFound) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &row, nil
}

// DeleteByDataset removes a dataset's profile, its documents' configs and its
// fork object inventory.
func (ForkProfileDAO) DeleteByDataset(ctx context.Context, db *gorm.DB, kbID string) error {
	if err := db.WithContext(ctx).Where("kb_id = ?", kbID).Delete(&entity.ForkObjectInventory{}).Error; err != nil {
		return err
	}
	if err := db.WithContext(ctx).Where("kb_id = ?", kbID).Delete(&entity.ForkDocumentConfig{}).Error; err != nil {
		return err
	}
	return db.WithContext(ctx).Where("kb_id = ?", kbID).Delete(&entity.ForkDatasetProfile{}).Error
}

// DeleteDocumentConfigs removes documents' fork parser_config overrides.
func (ForkProfileDAO) DeleteDocumentConfigs(ctx context.Context, db *gorm.DB, docIDs []string) error {
	if len(docIDs) == 0 {
		return nil
	}
	return db.WithContext(ctx).Where("doc_id IN ?", docIDs).Delete(&entity.ForkDocumentConfig{}).Error
}
