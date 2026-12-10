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

package entity

import (
	"encoding/json"
	"os"
	"reflect"
	"testing"
)

// TestModelTypeHumanReadableGolden pins the catalog's model-type names: the
// model lists answer each model's types as HumanReadable() names, and the web
// model selects filter on them (testdata/model_type_names.json, read by the
// web tests). One entry per model-type bit, keyed by the Go constant.
func TestModelTypeHumanReadableGolden(t *testing.T) {
	raw, err := os.ReadFile("testdata/model_type_names.json")
	if err != nil {
		t.Fatalf("read golden: %v", err)
	}
	var golden map[string]string
	if err := json.Unmarshal(raw, &golden); err != nil {
		t.Fatalf("parse golden: %v", err)
	}
	bits := map[string]ModelType{
		"ModelTypeChat":            ModelTypeChat,
		"ModelTypeEmbedding":       ModelTypeEmbedding,
		"ModelTypeSpeech2Text":     ModelTypeSpeech2Text,
		"ModelTypeImage2Text":      ModelTypeImage2Text,
		"ModelTypeRerank":          ModelTypeRerank,
		"ModelTypeTTS":             ModelTypeTTS,
		"ModelTypeOCR":             ModelTypeOCR,
		"ModelTypeVisionRetrieval": ModelTypeVisionRetrieval,
		"ModelTypeVisionRerank":    ModelTypeVisionRerank,
		"ModelTypeDecision":        ModelTypeDecision,
		"ModelTypeScoring":         ModelTypeScoring,
	}
	got := make(map[string]string, len(bits))
	listed := make(map[ModelType]bool, len(bits))
	for name, bit := range bits {
		if bit <= 0 || bit&(bit-1) != 0 {
			t.Fatalf("%s = %d, want a single bit", name, bit)
		}
		listed[bit] = true
		names := bit.HumanReadable()
		if len(names) != 1 {
			t.Fatalf("%s.HumanReadable() = %v, want one name", name, names)
		}
		got[name] = names[0]
	}
	// Every bit HumanReadable names is listed above, so a new model type
	// cannot reach the catalog without a golden name.
	for k := 0; k < 63; k++ {
		bit := ModelType(1) << k
		if names := bit.HumanReadable(); len(names) != 0 && !listed[bit] {
			t.Fatalf("bit 1<<%d is named %v by HumanReadable but not listed in bits", k, names)
		}
	}
	if !reflect.DeepEqual(got, golden) {
		t.Fatalf("HumanReadable names = %v, golden %v", got, golden)
	}
}
