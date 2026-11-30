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
	"errors"
	"strings"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/permission"

	"go.uber.org/zap"
)

// AskEmbedding is the datasets' shared embedding binding Ask citations score
// with.
type AskEmbedding struct {
	// TenantIDs are the datasets' tenants in request order: the indexes the
	// chunk vectors are read from.
	TenantIDs []string
	// Load builds the model. Ask calls it only when a cited chunk carries a
	// vector; without one the citations score on tokens alone.
	Load func(ctx context.Context) (Embedder, error)
}

// AskEmbeddingResolver checks the datasets' embedding binding before Ask
// retrieves. Its error text is the user-facing message.
type AskEmbeddingResolver func(ctx context.Context, datasetIDs []string) (*AskEmbedding, error)

// Ask's binding refusals, the fork async_ask texts (dialog_service.py:5104-5128)
// without the "**ERROR**: " prefix the SSE error frame adds.
var (
	errAskNoDataset       = errors.New("No KB selected")
	errAskInvalidDataset  = errors.New("The selected KB is not valid")
	errAskMixedEmbedding  = errors.New("Knowledge bases use different embedding models.")
	errAskEmbeddingAbsent = errors.New("Embedding model not found for async_ask")
	errAskDatasetLookup   = errors.New("dataset lookup failed")
	// errAskRetrievalFailed is Ask's generic retrieval refusal. A dataset the
	// caller cannot use gets it, as when retrieval itself refused it, so the
	// answer does not tell a foreign dataset from a missing one.
	errAskRetrievalFailed = errors.New("retrieval failed")
)

// askEmbeddingBinding is the model reference, the tenant that owns it, and the
// datasets' tenants.
type askEmbeddingBinding struct {
	ownerTenantID string
	modelRef      string
	tenantIDs     []string
}

// bindAskEmbedding resolves the datasets' shared embedding model as the fork's
// async_ask does with _resolve_shared_kb_model_config (dialog_service.py:604-617):
// distinct tenant_embd_id first, then distinct embd_id; more than one is a
// mix, none is no model. The owner is the first dataset's tenant. kbs are the
// dataset rows in any order; the request order decides.
func bindAskEmbedding(datasetIDs []string, kbs []*entity.Knowledgebase) (*askEmbeddingBinding, error) {
	byID := make(map[string]*entity.Knowledgebase, len(kbs))
	for _, kb := range kbs {
		if kb != nil {
			byID[kb.ID] = kb
		}
	}
	var ordered []*entity.Knowledgebase
	for _, id := range datasetIDs {
		if kb, ok := byID[id]; ok {
			ordered = append(ordered, kb)
			delete(byID, id)
		}
	}
	if len(ordered) == 0 {
		if len(datasetIDs) == 0 {
			return nil, errAskNoDataset
		}
		return nil, errAskInvalidDataset
	}

	tenantModelIDs := distinctNonEmpty(ordered, func(kb *entity.Knowledgebase) string {
		if kb.TenantEmbdID == nil {
			return ""
		}
		return strings.TrimSpace(*kb.TenantEmbdID)
	})
	ref := ""
	switch {
	case len(tenantModelIDs) > 1:
		return nil, errAskMixedEmbedding
	case len(tenantModelIDs) == 1:
		ref = tenantModelIDs[0]
	default:
		names := distinctNonEmpty(ordered, func(kb *entity.Knowledgebase) string { return strings.TrimSpace(kb.EmbdID) })
		if len(names) > 1 {
			return nil, errAskMixedEmbedding
		}
		if len(names) == 1 {
			ref = names[0]
		}
	}
	if ref == "" {
		return nil, errAskEmbeddingAbsent
	}
	return &askEmbeddingBinding{
		ownerTenantID: ordered[0].TenantID,
		modelRef:      ref,
		tenantIDs:     distinctNonEmpty(ordered, func(kb *entity.Knowledgebase) string { return kb.TenantID }),
	}, nil
}

func distinctNonEmpty(kbs []*entity.Knowledgebase, field func(*entity.Knowledgebase) string) []string {
	seen := make(map[string]struct{})
	var out []string
	for _, kb := range kbs {
		v := field(kb)
		if v == "" {
			continue
		}
		if _, ok := seen[v]; ok {
			continue
		}
		seen[v] = struct{}{}
		out = append(out, v)
	}
	return out
}

// NewAskEmbeddingResolver reads the datasets and binds their embedding model;
// the model is built by factory in the owner tenant's scope. Each dataset must
// first pass the use check retrieval makes (RetrievalTest, the fork's
// _accessible_kbs): nothing is read from a dataset the caller cannot use.
func NewAskEmbeddingResolver(factory *ModelFactory) AskEmbeddingResolver {
	kbDAO := dao.NewKnowledgebaseDAO()
	return func(ctx context.Context, datasetIDs []string) (*AskEmbedding, error) {
		checker := permission.NewDatabaseChecker(dao.DB)
		for _, id := range datasetIDs {
			ref := permission.ResourceRef{Kind: permission.ResourceKindDataset, ID: id}
			if err := checker.CheckResource(ctx, ref, permission.OperationUse); err != nil {
				common.Warn("Ask embedding binding: dataset not usable", zap.String("datasetID", id), zap.Error(err))
				return nil, errAskRetrievalFailed
			}
		}
		var kbs []*entity.Knowledgebase
		if len(datasetIDs) > 0 {
			rows, err := kbDAO.GetByIDs(ctx, dao.DB, datasetIDs)
			if err != nil {
				common.Warn("Ask embedding binding: dataset lookup failed", zap.Error(err))
				return nil, errAskDatasetLookup
			}
			kbs = rows
		}
		binding, err := bindAskEmbedding(datasetIDs, kbs)
		if err != nil {
			return nil, err
		}
		return &AskEmbedding{
			TenantIDs: binding.tenantIDs,
			Load: func(ctx context.Context) (Embedder, error) {
				model, err := factory.NewEmbeddingModel(permission.WithTenantID(ctx, binding.ownerTenantID), binding.modelRef)
				if err != nil {
					return nil, err
				}
				return &embeddingModelEmbedder{embModel: model}, nil
			},
		}, nil
	}
}
