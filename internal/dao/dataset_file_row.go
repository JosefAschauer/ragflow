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

import "ragflow/internal/entity"

// DatasetDocumentFile is the File row a dataset document owns in its
// dataset's folder, in the shape addFileFromKB writes: named, typed, sized
// and located as the document, owned by the dataset's tenant. The create time
// is left to the insert.
func DatasetDocumentFile(id string, doc *entity.Document, datasetFolderID, tenantID string) *entity.File {
	name, location := "", ""
	if doc.Name != nil {
		name = *doc.Name
	}
	if doc.Location != nil {
		location = *doc.Location
	}
	return &entity.File{
		ID:         id,
		ParentID:   datasetFolderID,
		UserID:     tenantID,
		TenantID:   tenantID,
		CreatedBy:  tenantID,
		Name:       name,
		Type:       doc.Type,
		Size:       doc.Size,
		Location:   &location,
		SourceType: string(entity.FileSourceKnowledgebase),
	}
}
