package dao

import (
	"context"
	"errors"
	"fmt"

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

// GetVisionSettings returns the dataset's recorded create-time vision settings,
// or nil when none are recorded. A dataset without a fork profile is an error.
func (d ForkProfileDAO) GetVisionSettings(ctx context.Context, db *gorm.DB, kbID string) (map[string]string, error) {
	profile, err := d.Get(ctx, db, kbID)
	if err != nil {
		return nil, err
	}
	if profile == nil {
		return nil, fmt.Errorf("dataset %s has no fork profile", kbID)
	}
	if len(profile.VisionSettings) == 0 {
		return nil, nil
	}
	settings := make(map[string]string, len(profile.VisionSettings))
	for key, value := range profile.VisionSettings {
		text, ok := value.(string)
		if !ok {
			return nil, fmt.Errorf("dataset %s: recorded vision setting %s is not a string", kbID, key)
		}
		settings[key] = text
	}
	return settings, nil
}

// SetVisionSettings records the dataset's create-time vision settings. The
// caller holds the tenant lock that serializes vision collection creation.
func (ForkProfileDAO) SetVisionSettings(ctx context.Context, db *gorm.DB, kbID string, settings map[string]string) error {
	record := make(entity.JSONMap, len(settings))
	for key, value := range settings {
		record[key] = value
	}
	result := db.WithContext(ctx).Model(&entity.ForkDatasetProfile{}).Where("kb_id = ?", kbID).Update("vision_settings", record)
	if result.Error != nil {
		return result.Error
	}
	if result.RowsAffected == 0 {
		return fmt.Errorf("dataset %s has no fork profile", kbID)
	}
	return nil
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
