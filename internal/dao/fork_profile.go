package dao

import (
	"context"
	"errors"
	"fmt"

	"ragflow/internal/common"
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

// AnyForkProfile reports whether any of the datasets carries a fork profile.
func (ForkProfileDAO) AnyForkProfile(ctx context.Context, db *gorm.DB, kbIDs []string) (bool, error) {
	if len(kbIDs) == 0 {
		return false, nil
	}
	var n int64
	err := db.WithContext(ctx).Model(&entity.ForkDatasetProfile{}).Where("kb_id IN ?", kbIDs).Count(&n).Error
	return n > 0, err
}

// The lab's named refusals of upstream paths over fork-profile datasets
// (Gate Q1, plan q1d3 v4 C3 and C12). Neither text contains "not_found", "401"
// or "unauthorized", which upstream's error mappings react to.
var (
	// ErrForkRetrieval refuses an upstream retrieval entry: the fork's own
	// route serves these datasets.
	ErrForkRetrieval = errors.New("fork datasets are retrieved through POST /api/v1/retrieval (Gate Q1)")
	// ErrForkChat refuses a chat over fork-profile datasets until Gate Q2
	// serves it; a coded error so every chat route answers it in its envelope.
	ErrForkChat = common.NewCodedError(common.CodeDataError, "fork-profile chats are served from Gate Q2 (lab refusal fork_profile_chat)")
)

// ForkGuard is the predicate a retrieval entry holds: nil when none of kbIDs
// carries a fork profile, the entry's refusal when one does, the database
// error otherwise. A nil db means the process-wide DB.
type ForkGuard func(ctx context.Context, db *gorm.DB, kbIDs []string) error

// NewForkGuard builds the ForkGuard that answers refusal.
func NewForkGuard(refusal error) ForkGuard {
	return func(ctx context.Context, db *gorm.DB, kbIDs []string) error {
		if db == nil {
			db = DB
		}
		if db == nil {
			return errors.New("fork guard: no database")
		}
		fork, err := NewForkProfileDAO().AnyForkProfile(ctx, db, kbIDs)
		if err != nil {
			return fmt.Errorf("fork guard: %w", err)
		}
		if fork {
			return refusal
		}
		return nil
	}
}
