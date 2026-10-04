package forkindex

import (
	"context"
	"errors"

	"ragflow/internal/dao"
	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// SQLStateStore writes migration state to system_settings through the upstream
// DAO, with the fork's semantics: insert fails on an existing row, update of a
// missing row changes nothing.
type SQLStateStore struct {
	DB  *gorm.DB
	DAO *dao.SystemSettingsDAO
}

func (s SQLStateStore) Get(ctx context.Context, name string) ([]StateRow, error) {
	rows, err := s.DAO.GetByName(ctx, s.DB, name)
	if err != nil {
		return nil, err
	}
	out := make([]StateRow, 0, len(rows))
	for _, row := range rows {
		out = append(out, StateRow{Name: row.Name, Value: row.Value, Source: row.Source, DataType: row.DataType})
	}
	return out, nil
}

func (s SQLStateStore) Insert(ctx context.Context, row StateRow) error {
	return s.DAO.Create(ctx, s.DB, &entity.SystemSettings{Name: row.Name, Value: row.Value, Source: row.Source, DataType: row.DataType})
}

func (s SQLStateStore) Update(ctx context.Context, row StateRow) error {
	return s.DAO.UpdateByName(ctx, s.DB, row.Name, &entity.SystemSettings{Name: row.Name, Value: row.Value, Source: row.Source, DataType: row.DataType})
}

func (s SQLStateStore) Delete(ctx context.Context, name string) error {
	return s.DAO.DeleteByName(ctx, s.DB, name)
}

// SQLTaskCheckpoint reads and writes task.chunk_ids through the upstream DAO.
type SQLTaskCheckpoint struct {
	DB  *gorm.DB
	DAO *dao.TaskDAO
}

func (c SQLTaskCheckpoint) ChunkIDs(ctx context.Context, taskID string) (*string, error) {
	task, err := c.DAO.GetByID(ctx, c.DB, taskID)
	if err != nil {
		return nil, err
	}
	return task.ChunkIDs, nil
}

// SetChunkIDs requires the attempt's task to exist (checked by row, since
// MySQL reports changed rather than matched rows), then replaces chunk_ids.
func (c SQLTaskCheckpoint) SetChunkIDs(ctx context.Context, taskID string, chunkIDs *string) error {
	var count int64
	if err := c.DB.WithContext(ctx).Model(&entity.Task{}).Where("id = ?", taskID).Count(&count).Error; err != nil {
		return err
	}
	if count != 1 {
		return errors.New("forkindex: task not found")
	}
	if chunkIDs == nil {
		return c.DB.WithContext(ctx).Model(&entity.Task{}).Where("id = ?", taskID).Update("chunk_ids", gorm.Expr("NULL")).Error
	}
	return c.DAO.UpdateChunkIDs(ctx, c.DB, taskID, *chunkIDs)
}
