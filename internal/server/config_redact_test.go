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
				"nested":   map[string]interface{}{"Secret_Key": "s3", "region": "eu", "token": "tok-1"},
			},
			"mcp":     map[string]interface{}{"host_api_key": "k-mcp", "http_app_key": "app-1", "http_secret_key": "sec-1", "enabled": true},
			"keys":    map[string]interface{}{"apikey": "ak-1", "private_key": "pk-1", "access_token": "at-1", "empty_token": ""},
			"api_key": map[string]interface{}{"value": "k-nested", "list": []interface{}{"x", ""}, "n": 7},
			"oauth": map[string]interface{}{
				"token_url":              "https://idp.example.com/token",
				"authorization_url":      "https://idp.example.com/authorize",
				"disable_password_login": true,
			},
			"es": map[string]interface{}{
				"host":  "https://user:pw@es:9200",
				"hosts": []interface{}{"https://u:p2@a:9200", "http://plain:9200", "https://u:p#4@a:9200"},
			},
			"blob":  map[string]interface{}{"sas": "https://acct.blob.core.windows.net/c?sv=1&sig=abc%2Bdef&sp=r&access_token=zz"},
			"plain": map[string]interface{}{"url": "https://host.example.com:9200/path?a=b"},
			"fork_sidecar": map[string]interface{}{
				"env": []string{"HF_TOKEN=hf-1", "API_KEY=ak-2", "LOG_LEVEL=debug", "EMPTY_SECRET=", "DB=https://u:p3@db/x"},
			},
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
			"nested":   map[string]interface{}{"Secret_Key": "<redacted>", "region": "eu", "token": "<redacted>"},
		},
		"mcp":     map[string]interface{}{"host_api_key": "<redacted>", "http_app_key": "<redacted>", "http_secret_key": "<redacted>", "enabled": true},
		"keys":    map[string]interface{}{"apikey": "<redacted>", "private_key": "<redacted>", "access_token": "<redacted>", "empty_token": ""},
		"api_key": map[string]interface{}{"value": "<redacted>", "list": []interface{}{"<redacted>", ""}, "n": 7},
		"oauth": map[string]interface{}{
			"token_url":              "https://idp.example.com/token",
			"authorization_url":      "https://idp.example.com/authorize",
			"disable_password_login": true,
		},
		"es": map[string]interface{}{
			"host":  "https://user:<redacted>@es:9200",
			"hosts": []interface{}{"https://u:<redacted>@a:9200", "http://plain:9200", "<redacted>"},
		},
		"blob":  map[string]interface{}{"sas": "https://acct.blob.core.windows.net/c?access_token=<redacted>&sig=<redacted>&sp=r&sv=1"},
		"plain": map[string]interface{}{"url": "https://host.example.com:9200/path?a=b"},
		"fork_sidecar": map[string]interface{}{
			"env": []interface{}{"HF_TOKEN=<redacted>", "API_KEY=<redacted>", "LOG_LEVEL=debug", "EMPTY_SECRET=", "DB=https://u:<redacted>@db/x"},
		},
		"nodes": []interface{}{
			map[string]interface{}{"name": "a", "password": "<redacted>"},
			map[string]interface{}{"name": "b", "access_key": "<redacted>"},
		},
	}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("redacted settings mismatch:\n got: %v\nwant: %v", got, want)
	}
}

func TestIsSecretKey(t *testing.T) {
	for _, key := range []string{"password", "mysql_password", "secret_key", "http_secret_key", "access_token", "api_key", "apikey", "host_api_key", "access_key", "private_key", "app_key", "http_app_key", "apiKey", "clientSecret", "AccessKey", "db.password", "api-key"} {
		if !isSecretKey(key) {
			t.Errorf("%q should be secret", key)
		}
	}
	for _, key := range []string{"token_url", "authorization_url", "disable_password_login", "host", "primary_key", "keyword", "token_limit", ""} {
		if isSecretKey(key) {
			t.Errorf("%q should not be secret", key)
		}
	}
}
