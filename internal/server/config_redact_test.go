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

package server

import (
	"reflect"
	"testing"
)

func TestRedactSettings(t *testing.T) {
	build := func() map[string]interface{} {
		return map[string]interface{}{
			"mysql": map[string]interface{}{"host": "db", "password": "pw-mysql", "port": 3306},
			"minio": map[string]interface{}{
				"user":     "admin",
				"password": "pw-minio",
				"nested":   map[string]interface{}{"Secret_Key": "s3", "region": "eu", "token": ""},
			},
			"mcp": map[string]interface{}{"host_api_key": "k-mcp", "enabled": true},
			"nodes": []interface{}{
				map[string]interface{}{"name": "a", "password": "pw-a"},
				map[string]interface{}{"name": "b", "access_key": "ak-b"},
			},
		}
	}
	in := build()
	got := redactSettings(in)

	if !reflect.DeepEqual(in, build()) {
		t.Fatalf("input was mutated: %v", in)
	}
	want := map[string]interface{}{
		"mysql": map[string]interface{}{"host": "db", "password": "<redacted>", "port": 3306},
		"minio": map[string]interface{}{
			"user":     "admin",
			"password": "<redacted>",
			"nested":   map[string]interface{}{"Secret_Key": "<redacted>", "region": "eu", "token": ""},
		},
		"mcp": map[string]interface{}{"host_api_key": "<redacted>", "enabled": true},
		"nodes": []interface{}{
			map[string]interface{}{"name": "a", "password": "<redacted>"},
			map[string]interface{}{"name": "b", "access_key": "<redacted>"},
		},
	}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("redacted settings mismatch:\n got: %v\nwant: %v", got, want)
	}
}
