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

// TestLocationNamedInKB pins the storage-key query the dataset-file link and
// the object removals ask: does another document of this dataset name the key.
func TestLocationNamedInKB(t *testing.T) {
	db := setupDocumentTestDB(t)
	for _, doc := range []struct{ id, kb, location string }{
		{"a", "kb-1", "report.pdf"},
		{"b", "kb-1", "report.pdf"},
		{"c", "kb-1", "only-c.pdf"},
		{"d", "kb-2", "other.pdf"},
		{"e", "kb-1", ""},
		{"f", "kb-1", ""},
	} {
		location := doc.location
		if err := db.Create(&entity.Document{ID: doc.id, KbID: doc.kb, Location: &location, CreatedBy: "u", ParserConfig: entity.JSONMap{}}).Error; err != nil {
			t.Fatal(err)
		}
	}
	for _, test := range []struct {
		name     string
		kb       string
		location string
		exclude  []string
		want     bool
	}{
		{name: "named, no exclusions", kb: "kb-1", location: "only-c.pdf", want: true},
		{name: "named by another document", kb: "kb-1", location: "report.pdf", exclude: []string{"a"}, want: true},
		{name: "named only by excluded documents", kb: "kb-1", location: "report.pdf", exclude: []string{"a", "b"}, want: false},
		{name: "named only by the excluded document", kb: "kb-1", location: "only-c.pdf", exclude: []string{"c"}, want: false},
		{name: "named in another dataset only", kb: "kb-1", location: "other.pdf", want: false},
		{name: "empty key is never named", kb: "kb-1", location: "", want: false},
		{name: "unnamed key", kb: "kb-1", location: "missing.pdf", want: false},
	} {
		t.Run(test.name, func(t *testing.T) {
			got, err := NewDocumentDAO().LocationNamedInKB(t.Context(), db, test.kb, test.location, test.exclude...)
			if err != nil || got != test.want {
				t.Fatalf("LocationNamedInKB(%s, %q, %v) = %v, %v; want %v", test.kb, test.location, test.exclude, got, err, test.want)
			}
		})
	}
}
