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

package service

import (
	"context"
	"ragflow/internal/permission"

	"ragflow/internal/entity"
	modelModule "ragflow/internal/entity/models"
)

// ForkIndexModel is what the fork's index mode reads of a tenant model: its
// provider and model names, its API configuration and its context length
// (the persisted max_tokens, the fork's llm max_tokens).
type ForkIndexModel struct {
	ProviderName  string
	ModelName     string
	APIConfig     *modelModule.APIConfig
	ContextLength int
}

// ResolveForkIndexModel resolves modelRef for the tenant's background work, as
// the ingestor does for every other model. The tenant travels in ctx
// (permission.WithTenantID); a tenant ctx already carries is the same one, the
// ingestor's task tenant.
func (f *ModelFactory) ResolveForkIndexModel(ctx context.Context, tenantID string, modelType entity.ModelType, modelRef string) (ForkIndexModel, error) {
	target, err := f.resolveConfig(permission.WithTenantID(ctx, tenantID), modelType, modelRef)
	if err != nil {
		return ForkIndexModel{}, err
	}
	return ForkIndexModel{ProviderName: target.ProviderName, ModelName: target.ModelName, APIConfig: target.APIConfig,
		ContextLength: target.ContextLength}, nil
}
