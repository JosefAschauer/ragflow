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
	"testing"

	"ragflow/internal/entity"
)

// TestRebuildConnectorDeletesOnlyUnmappedFiles pins the File rows a rebuild
// deletes: the rebuilt document's own File row goes (P21), a legacy File row
// still mapped to a document of another dataset stays (P20).
func TestRebuildConnectorDeletesOnlyUnmappedFiles(t *testing.T) {
	db := setupForkSettingsDB(t)
	if err := db.AutoMigrate(&entity.Connector{}, &entity.SyncLogs{}, &entity.File{}, &entity.File2Document{}); err != nil {
		t.Fatal(err)
	}
	f := backfillFixture{db: db}
	f.kb(t, "kb-a", "general", "tenant-1", `{}`)
	f.kb(t, "kb-b", "general", "tenant-1", `{}`)
	f.doc(t, "a-doc", "kb-a")
	f.doc(t, "b-link", "kb-b")
	f.doc(t, "b-own", "kb-b")
	for _, id := range []string{"shared-file", "b-own-file"} {
		location := id + ".pdf"
		if err := db.Create(&entity.File{ID: id, ParentID: "folder", TenantID: "tenant-1", CreatedBy: "tenant-1", Name: id,
			Location: &location, SourceType: string(entity.FileSourceKnowledgebase), Type: "pdf"}).Error; err != nil {
			t.Fatal(err)
		}
	}
	for _, row := range [][2]string{{"shared-file", "a-doc"}, {"shared-file", "b-link"}, {"b-own-file", "b-own"}} {
		fileID, docID := row[0], row[1]
		if err := db.Create(&entity.File2Document{ID: fileID + "-" + docID, FileID: &fileID, DocumentID: &docID}).Error; err != nil {
			t.Fatal(err)
		}
	}
	connector := &entity.Connector{ID: "conn-1", TenantID: "tenant-1", Name: "c", Source: "rest_api", InputType: "poll",
		Config: entity.ConnectorConfig{}, Status: string(entity.TaskStatusDone)}
	if err := db.Create(connector).Error; err != nil {
		t.Fatal(err)
	}
	var documents []*entity.Document
	if err := db.Where("kb_id = ?", "kb-b").Order("id").Find(&documents).Error; err != nil || len(documents) != 2 {
		t.Fatalf("documents = %d, %v", len(documents), err)
	}
	if _, _, err := NewConnectorDAO().RebuildConnector(t.Context(), db, connector, "kb-b", documents); err != nil {
		t.Fatal(err)
	}
	for id, want := range map[string]int64{"shared-file": 1, "b-own-file": 0} {
		var count int64
		if err := db.Model(&entity.File{}).Where("id = ?", id).Count(&count).Error; err != nil || count != want {
			t.Fatalf("File %s rows = %d, %v; want %d", id, count, err, want)
		}
	}
}
