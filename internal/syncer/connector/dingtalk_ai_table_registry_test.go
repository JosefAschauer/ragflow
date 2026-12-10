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

package connector

import (
	"context"
	"errors"
	"net/http"
	"testing"
)

// The lab keeps the DingTalk AI Table connector that upstream v1.1.0 moved to the
// enterprise edition (PLAN D7, unit U7): the community registry must open it.
func TestRegisterBuiltInsOpensDingTalkAITable(t *testing.T) {
	registry := NewRegistry()
	RegisterBuiltIns(registry)

	connector, err := registry.OpenFromConfig("dingtalk_ai_table", map[string]any{
		"table_id":    "table-1",
		"operator_id": "operator-1",
		"credentials": map[string]any{"access_token": "token-1"},
	})
	if err != nil {
		t.Fatalf("OpenFromConfig failed: %v", err)
	}
	dingTalk, ok := connector.(*DingTalkAITableConnector)
	if !ok || dingTalk.tableID != "table-1" || dingTalk.operatorID != "operator-1" || dingTalk.accessToken != "token-1" {
		t.Fatalf("connector = %#v, want a DingTalk AI Table connector with the given config", connector)
	}
}

func TestDingTalkAITableAPIBaseURLRequiresTheDingTalkHost(t *testing.T) {
	err := validateDingTalkAITableAPIBaseURL("https://example.com")
	var validationErr *ConnectorValidationError
	if !errors.As(err, &validationErr) {
		t.Fatalf("error = %v, want ConnectorValidationError", err)
	}
	if err := validateDingTalkAITableAPIBaseURL(dingTalkAITableAPIBaseURL); err != nil {
		t.Fatalf("default base URL rejected: %v", err)
	}
}

type dingTalkAITableFailingTransport struct{}

func (dingTalkAITableFailingTransport) RoundTrip(*http.Request) (*http.Response, error) {
	return nil, errors.New("no network in this test")
}

// ValidateConnectorSetting checks the unsaved request config, not the receiver's.
func TestDingTalkAITableValidateConnectorSettingReadsTheRequest(t *testing.T) {
	receiver := &DingTalkAITableConnector{
		tableID:     "table-1",
		operatorID:  "operator-1",
		accessToken: "token-1",
		batchSize:   10,
		apiBaseURL:  dingTalkAITableAPIBaseURL,
		httpClient:  &http.Client{Transport: dingTalkAITableFailingTransport{}},
	}

	err := receiver.ValidateConnectorSetting(context.Background(), map[string]any{
		"table_id":    "table-1",
		"operator_id": "operator-1",
		"credentials": map[string]any{},
	})
	var credErr *ConnectorMissingCredentialError
	if !errors.As(err, &credErr) {
		t.Fatalf("error = %v, want ConnectorMissingCredentialError from the request config", err)
	}
}
