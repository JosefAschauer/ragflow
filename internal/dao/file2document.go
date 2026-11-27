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
//

package dao

import (
	"context"
	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// File2DocumentDAO file to document mapping data access object
type File2DocumentDAO struct{}

// NewFile2DocumentDAO create file2document DAO
func NewFile2DocumentDAO() *File2DocumentDAO {
	return &File2DocumentDAO{}
}

// GetKBInfoByFileID gets knowledge base info by file ID
func (dao *File2DocumentDAO) GetKBInfoByFileID(ctx context.Context, db *gorm.DB, fileID string) ([]map[string]interface{}, error) {
	var results []map[string]interface{}

	rows, err := db.WithContext(ctx).Model(&entity.File{}).
		Select("knowledgebase.id, knowledgebase.name, file2document.document_id").
		Joins("JOIN file2document ON file2document.file_id = ?", fileID).
		Joins("JOIN document ON document.id = file2document.document_id").
		Joins("JOIN knowledgebase ON knowledgebase.id = document.kb_id").
		Where("file.id = ?", fileID).
		Rows()
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	for rows.Next() {
		var kbID, kbName, docID string
		if err = rows.Scan(&kbID, &kbName, &docID); err != nil {
			continue
		}
		results = append(results, map[string]interface{}{
			"kb_id":       kbID,
			"kb_name":     kbName,
			"document_id": docID,
		})
	}

	return results, nil
}

// GetByFileID gets file2document mappings by file ID
func (dao *File2DocumentDAO) GetByFileID(ctx context.Context, db *gorm.DB, fileID string) ([]*entity.File2Document, error) {
	var mappings []*entity.File2Document
	err := db.WithContext(ctx).Where("file_id = ?", fileID).Find(&mappings).Error
	return mappings, err
}

// UnmappedFileIDs returns the ids of fileIDs that no file2document row maps,
// in their given order. It is a plain read: it takes no row locks.
func (dao *File2DocumentDAO) UnmappedFileIDs(ctx context.Context, db *gorm.DB, fileIDs []string) ([]string, error) {
	if len(fileIDs) == 0 {
		return nil, nil
	}
	var mapped []string
	if err := db.WithContext(ctx).Model(&entity.File2Document{}).
		Where("file_id IN ?", fileIDs).Distinct().Pluck("file_id", &mapped).Error; err != nil {
		return nil, err
	}
	isMapped := make(map[string]struct{}, len(mapped))
	for _, id := range mapped {
		isMapped[id] = struct{}{}
	}
	unmapped := make([]string, 0, len(fileIDs))
	for _, id := range fileIDs {
		if _, ok := isMapped[id]; !ok {
			unmapped = append(unmapped, id)
		}
	}
	return unmapped, nil
}

// DeleteByIDs deletes the file2document mappings with these ids. A delete
// removes the mappings it read, never every mapping of a file: a link that
// committed after that read stays (RC-171).
func (dao *File2DocumentDAO) DeleteByIDs(ctx context.Context, db *gorm.DB, ids []string) error {
	if len(ids) == 0 {
		return nil
	}
	return db.WithContext(ctx).Unscoped().Where("id IN ?", ids).Delete(&entity.File2Document{}).Error
}

// CountByFileID counts the file2document mappings naming a file.
func (dao *File2DocumentDAO) CountByFileID(ctx context.Context, db *gorm.DB, fileID string) (int64, error) {
	var n int64
	err := db.WithContext(ctx).Model(&entity.File2Document{}).Where("file_id = ?", fileID).Count(&n).Error
	return n, err
}

// GetByDocumentID gets file2document mappings by document ID
func (dao *File2DocumentDAO) GetByDocumentID(ctx context.Context, db *gorm.DB, docID string) ([]*entity.File2Document, error) {
	var mappings []*entity.File2Document
	err := db.WithContext(ctx).Where("document_id = ?", docID).Find(&mappings).Error
	return mappings, err
}

// DeleteByDocumentID deletes file2document mappings by document ID
func (dao *File2DocumentDAO) DeleteByDocumentID(ctx context.Context, db *gorm.DB, docID string) error {
	return db.WithContext(ctx).Unscoped().Where("document_id = ?", docID).Delete(&entity.File2Document{}).Error
}

// Create inserts a new file2document mapping record.
func (dao *File2DocumentDAO) Create(ctx context.Context, db *gorm.DB, mapping *entity.File2Document) error {
	return db.WithContext(ctx).Create(mapping).Error
}
