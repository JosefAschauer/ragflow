package forkrun

import (
	"context"
	"errors"
	"fmt"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/storage"

	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// SQLStore is the production Store: the lab's MySQL through the upstream
// DAOs, and the configured object storage.
type SQLStore struct {
	DB      *gorm.DB
	Objects storage.Storage
	// SourceAddress resolves a document's (bucket, name) in object storage
	// (upstream DocumentService.GetDocumentStorageAddress).
	SourceAddress func(ctx context.Context, doc *entity.Document) (string, string, error)
}

func (s SQLStore) Profile(ctx context.Context, kbID string) (*entity.ForkDatasetProfile, error) {
	return dao.NewForkProfileDAO().Get(ctx, s.DB, kbID)
}

func (s SQLStore) ProfileSnapshot(ctx context.Context, kbID string) (*entity.ForkDatasetProfile, int32, error) {
	return dao.NewForkProfileDAO().GetWithVisionGeneration(ctx, s.DB, kbID)
}

func (s SQLStore) TenantDefaults(ctx context.Context, tenantID string) (*entity.UserTenant, error) {
	return dao.TenantDefaultModels(ctx, s.DB, tenantID)
}

func (s SQLStore) DocumentConfig(ctx context.Context, docID string) (*entity.ForkDocumentConfig, error) {
	return dao.NewForkProfileDAO().GetDocumentConfig(ctx, s.DB, docID)
}

func (s SQLStore) Ledger(ctx context.Context, docID string) ([]*entity.Task, error) {
	var rows []*entity.Task
	err := s.DB.WithContext(ctx).Where("doc_id = ? AND task_type = ''", docID).Order("from_page").Find(&rows).Error
	return rows, err
}

func (s SQLStore) PurgeOpen(ctx context.Context, docID string) (bool, error) {
	var ids []string
	err := s.DB.WithContext(ctx).Model(&entity.Task{}).Where("doc_id = ? AND task_type = ?", docID, dao.VisualGraphPurgingTaskType).
		Limit(1).Pluck("id", &ids).Error
	return len(ids) > 0, err
}

func (s SQLStore) CreateLedger(ctx context.Context, rows []*entity.Task) error {
	return s.DB.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		for _, row := range rows {
			if err := tx.Create(row).Error; err != nil {
				return err
			}
		}
		return nil
	})
}

func (s SQLStore) CompleteRange(ctx context.Context, taskID string) error {
	result := s.DB.WithContext(ctx).Model(&entity.Task{}).Where("id = ?", taskID).Update("progress", 1.0)
	if result.Error != nil {
		return result.Error
	}
	if result.RowsAffected == 0 {
		return fmt.Errorf("range task %s not found", taskID)
	}
	return nil
}

func (s SQLStore) RecordObject(ctx context.Context, docID, kbID, taskID, bucket, key string) error {
	// A repeated key in a later range (same chunk id) is the same object.
	return s.DB.WithContext(ctx).Clauses(clause.OnConflict{DoNothing: true}).Create(&entity.ForkObjectInventory{
		DocID: docID, Bucket: bucket, Key: key, KbID: kbID, TaskID: taskID}).Error
}

func (s SQLStore) PutObject(ctx context.Context, bucket, key string, data []byte) error {
	if s.Objects == nil {
		return errors.New("no object storage configured")
	}
	return s.Objects.Put(ctx, bucket, key, data)
}

func (s SQLStore) GetObject(ctx context.Context, bucket, key string) ([]byte, error) {
	if s.Objects == nil {
		return nil, errors.New("no object storage configured")
	}
	return s.Objects.Get(ctx, bucket, key)
}

func (s SQLStore) VisionSettings(ctx context.Context, kbID string) (map[string]string, error) {
	return dao.NewForkProfileDAO().GetVisionSettings(ctx, s.DB, kbID)
}

func (s SQLStore) SettingsGeneration(ctx context.Context, kbID string) (int64, error) {
	return dao.NewForkProfileDAO().SettingsGeneration(ctx, s.DB, kbID)
}

// RecordVisionSettings records the snapshot only while the dataset is at the
// run's settings generation; a newer one is the verdict ErrSettingsChanged, so
// the gateway refuses the request and the index call fails as a settings
// change (RC-544).
func (s SQLStore) RecordVisionSettings(ctx context.Context, kbID string, settingsGeneration int64, snapshot map[string]string) error {
	err := dao.NewForkProfileDAO().RecordVisionSettingsAt(ctx, s.DB, kbID, settingsGeneration, snapshot)
	if errors.Is(err, dao.ErrSettingsGenerationChanged) {
		return forkindex.Verdict(fmt.Errorf("%w (%v)", ErrSettingsChanged, err))
	}
	return err
}

func (s SQLStore) DocumentStatus(ctx context.Context, docID string) (string, error) {
	var doc entity.Document
	if err := s.DB.WithContext(ctx).Select("status").Where("id = ?", docID).First(&doc).Error; err != nil {
		return "", err
	}
	if doc.Status == nil {
		return "1", nil
	}
	return *doc.Status, nil
}

func (s SQLStore) SourceBytes(ctx context.Context, doc *entity.Document) ([]byte, error) {
	if s.Objects == nil {
		return nil, errors.New("no object storage configured")
	}
	bucket, name, err := s.SourceAddress(ctx, doc)
	if err != nil {
		return nil, err
	}
	data, err := s.Objects.Get(ctx, bucket, name)
	if err != nil {
		return nil, err
	}
	if len(data) == 0 {
		return nil, fmt.Errorf("source %s/%s is empty or missing", bucket, name)
	}
	return data, nil
}

func (s SQLStore) ObjectInventory(ctx context.Context, docID string) ([][2]string, error) {
	var rows []entity.ForkObjectInventory
	if err := s.DB.WithContext(ctx).Where("doc_id = ?", docID).Order("bucket, object_key").Find(&rows).Error; err != nil {
		return nil, err
	}
	keys := make([][2]string, 0, len(rows))
	for _, row := range rows {
		keys = append(keys, [2]string{row.Bucket, row.Key})
	}
	return keys, nil
}

func (s SQLStore) ObjectExists(ctx context.Context, bucket, key string) (bool, error) {
	if s.Objects == nil {
		return false, errors.New("no object storage configured")
	}
	return s.Objects.ObjectExists(ctx, bucket, key)
}
