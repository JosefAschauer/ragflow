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
	"strings"
	"testing"

	"github.com/spf13/viper"
)

// redactYAML loads yaml the way PrintAll receives it: viper lowercases every key.
func redactYAML(t *testing.T, yaml string) (in, got map[string]interface{}) {
	t.Helper()
	v := viper.New()
	v.SetConfigType("yaml")
	if err := v.ReadConfig(strings.NewReader(yaml)); err != nil {
		t.Fatal(err)
	}
	in = v.AllSettings()
	return in, redactSettings(in)
}

func TestRedactSettings(t *testing.T) {
	const yaml = `
mysql: {host: db, password: pw-mysql, port: 3306}
minio:
  user: admin
  password: 123456
  nested: {Secret_Key: s3, region: eu, token: tok-1, secretKey: s4, secret_id: sid-1}
mcp: {host_api_key: k-mcp, http_app_key: app-1, http_secret_key: sec-1, enabled: true}
keys: {apikey: ak-1, private_key: pk-1, access_token: at-1, empty_token: "", dbPassword: dp-1, clientSecret: cs-1, authToken: tk-2, access_key_id: aki-1, auth: basic-1, ssh_key: sk-1, public_key: pub-1}
api_key: {value: k-nested, list: [x, ""], n: 7, on: true}
oauth: {token_url: "https://idp.example.com/token", authorization_url: "https://idp.example.com/authorize", disable_password_login: true, client_id: cid, max_tokens: 512}
es:
  host: "https://user:pw@es:9200"
  hosts: ["https://u:p2@a:9200", "http://plain:9200", "https://u:p#4@a:9200", "https://TOKEN9@a:9200", "https://:pw8@a", "https://u:/p9@a/x", "https://u:p@ss@host", "http://a:9200,http://u:p@b:9200", "https://h/path?api_key=abc@tail", "https://h/c?sig=a@b&x=1", "https://u:pre/x://tail:more@host"]
dsn: {go: "user:pw5@tcp(db:3306)/x", bare: "u:p6@db:5432", relative: "//u:p7@db/x", at: "u:p@ss@tcp(h)/db", nested: "u:pw@tcp(db)/x?cb=https://h", mixed: "https://plain:9200 u:pw@tcp(db:3306)/x", query: "u:pw@tcp(h)/x?password=a@b"}
blob: {sas: "https://acct.blob.core.windows.net/c?sv=1&sig=abc%2Bdef&sp=r&access_token=zz", bad: "https://h/c?sig=x%ZZ;sp=r", s3: "https://s3/x?X-Amz-Signature=abc&api%5Fkey=k1&key=g1&a=b", azure: "DefaultEndpointsProtocol=https;AccountName=n;AccountKey=ak=="}
plain: {url: "https://host.example.com:9200/path?a=b"}
fork_sidecar:
  env: [HF_TOKEN=hf-1, API_KEY=ak-2, PGPASSWORD=pg-1, MYSQL_PWD=my-1, LOG_LEVEL=debug, EMPTY_SECRET=, "DB=https://u:p3@db/x"]
nodes:
  - {name: a, password: pw-a}
  - {name: b, access_key: ak-b}
`
	in, got := redactYAML(t, yaml)
	again, _ := redactYAML(t, yaml)
	if !reflect.DeepEqual(in, again) {
		t.Fatalf("input was mutated: %v", in)
	}
	want := map[string]interface{}{
		"mysql": map[string]interface{}{"host": "db", "password": "<redacted>", "port": 3306},
		"minio": map[string]interface{}{
			"user":     "admin",
			"password": "<redacted>",
			"nested":   map[string]interface{}{"secret_key": "<redacted>", "region": "eu", "token": "<redacted>", "secretkey": "<redacted>", "secret_id": "<redacted>"},
		},
		"mcp": map[string]interface{}{"host_api_key": "<redacted>", "http_app_key": "<redacted>", "http_secret_key": "<redacted>", "enabled": true},
		"keys": map[string]interface{}{"apikey": "<redacted>", "private_key": "<redacted>", "access_token": "<redacted>", "empty_token": "",
			"dbpassword": "<redacted>", "clientsecret": "<redacted>", "authtoken": "<redacted>", "access_key_id": "<redacted>", "auth": "<redacted>", "ssh_key": "<redacted>", "public_key": "pub-1"},
		"api_key": map[string]interface{}{"value": "<redacted>", "list": []interface{}{"<redacted>", ""}, "n": "<redacted>", "on": "<redacted>"},
		"oauth": map[string]interface{}{
			"token_url":              "https://idp.example.com/token",
			"authorization_url":      "https://idp.example.com/authorize",
			"disable_password_login": true,
			"client_id":              "cid",
			"max_tokens":             512,
		},
		"es": map[string]interface{}{
			"host":  "https://user:<redacted>@es:9200",
			"hosts": []interface{}{"https://u:<redacted>@a:9200", "http://plain:9200", "https://u:<redacted>@a:9200", "https://<redacted>@a:9200", "https://:<redacted>@a", "https://u:<redacted>@a/x", "https://u:<redacted>@host", "http://a:9200,http://u:<redacted>@b:9200", "https://h/path?api_key=<redacted>", "https://h/c?sig=<redacted>&x=1", "https://u:<redacted>@host"},
		},
		"dsn": map[string]interface{}{"go": "user:<redacted>@tcp(db:3306)/x", "bare": "u:<redacted>@db:5432", "relative": "//u:<redacted>@db/x",
			"at": "u:<redacted>@tcp(h)/db", "nested": "u:<redacted>@tcp(db)/x?cb=https://h", "mixed": "https://plain:9200 u:<redacted>@tcp(db:3306)/x", "query": "u:<redacted>@tcp(h)/x?password=<redacted>"},
		"blob": map[string]interface{}{"sas": "https://acct.blob.core.windows.net/c?sv=1&sig=<redacted>&sp=r&access_token=<redacted>", "bad": "https://h/c?sig=<redacted>;sp=r",
			"s3": "https://s3/x?X-Amz-Signature=<redacted>&api%5Fkey=<redacted>&key=<redacted>&a=b", "azure": "DefaultEndpointsProtocol=https;AccountName=n;AccountKey=<redacted>"},
		"plain": map[string]interface{}{"url": "https://host.example.com:9200/path?a=b"},
		"fork_sidecar": map[string]interface{}{
			"env": []interface{}{"HF_TOKEN=<redacted>", "API_KEY=<redacted>", "PGPASSWORD=<redacted>", "MYSQL_PWD=<redacted>", "LOG_LEVEL=debug", "EMPTY_SECRET=", "DB=https://u:<redacted>@db/x"},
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
