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

package document

import (
	"context"
	"fmt"
	"sort"
	"strings"

	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
	kccommon "ragflow/internal/ingestion/component/knowledge_compiler/common"
	"ragflow/internal/ingestion/knowledge_compile"
)

func (s *DocumentService) documentKnowledgeCompileTypes(ctx context.Context, tenantID, datasetID, documentID string) ([]string, []string, error) {
	compile := s.compileStore()
	if compile == nil {
		return nil, nil, nil
	}
	seenVariants := make(map[string]struct{})
	seenTaskTypes := make(map[string]struct{})
	fields := []string{"compile_kwd", "compilation_template_kind_kwd", "type_kwd"}
	err := engine.VisitChunkGroups(ctx, compile, types.ChunkGroupRequest{
		IndexName:          fmt.Sprintf("ragflow_%s", tenantID),
		DatasetID:          datasetID,
		Fields:             fields,
		ScalarFields:       fields,
		Filter:             map[string]any{"doc_id": []string{documentID}},
		RequireAnyField:    []string{"compile_kwd", "compilation_template_kind_kwd"},
		IncludeUnavailable: true,
	}, cleanupBatchTimeout, func(group types.ChunkGroup) error {
		row := group.Fields
		if types.IsNavigationRow(row) {
			return nil
		}
		kind := types.CompilationKind(row)
		variant, variantErr := kccommon.KindToVariant(kind)
		if variantErr != nil {
			variant, variantErr = knowledge_compile.KwdToVariant(strings.TrimSpace(documentStoreString(row["compile_kwd"])))
		}
		if variantErr == nil {
			seenVariants[string(variant)] = struct{}{}
			taskType, taskTypeErr := kccommon.KindToTaskType(kind)
			if taskTypeErr != nil {
				taskType = kccommon.VariantToTaskType(variant)
			}
			if taskType != "" {
				seenTaskTypes[taskType] = struct{}{}
			}
		}
		return nil
	})
	if err != nil {
		return nil, nil, err
	}
	variants := make([]string, 0, len(seenVariants))
	for variant := range seenVariants {
		variants = append(variants, variant)
	}
	sort.Strings(variants)
	taskTypes := make([]string, 0, len(seenTaskTypes))
	for taskType := range seenTaskTypes {
		taskTypes = append(taskTypes, taskType)
	}
	sort.Strings(taskTypes)
	return variants, taskTypes, nil
}
