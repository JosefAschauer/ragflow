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

package utility

import "encoding/json"

// UpdateMetadataTo merges meta into target and returns target, mirroring the
// fork's common.metadata_utils.update_metadata_to exactly (rebase invariant L7):
//
//   - an all-string list is de-duplicated and merged; an empty one is skipped;
//   - a structured list (any non-string element, e.g. a PDF outline) or a
//     structured value (dict) is set only when the key is absent;
//   - a string, bool, number or nil is set when absent; when present it is
//     appended into an all-string target list, left alone in a structured
//     target list, and otherwise replaces the target value.
//
// Empty strings are values, not omissions. All-string lists are returned as
// []string. A meta that is not an object leaves target unchanged; the fork's
// json_repair decoding of string input has no Go caller and is not ported.
func UpdateMetadataTo(target map[string]any, meta any) map[string]any {
	if target == nil {
		return nil
	}
	metaMap, ok := meta.(map[string]any)
	if !ok || len(metaMap) == 0 {
		return target
	}
	for k, v := range metaMap {
		if items, isList := listItems(v); isList {
			strs, allStrings := stringItems(items)
			if !allStrings {
				if _, exists := target[k]; !exists {
					target[k] = v
				}
				continue
			}
			if len(strs) == 0 {
				continue
			}
			v = dedupeStrings(strs)
		} else if !isMetadataScalar(v) {
			if _, exists := target[k]; !exists {
				target[k] = v
			}
			continue
		}

		existing, exists := target[k]
		if !exists {
			target[k] = v
			continue
		}
		incomingStrings, incomingIsStrings := v.([]string)
		incoming, incomingIsString := v.(string)
		if existingItems, existingIsList := listItems(existing); existingIsList && (incomingIsStrings || incomingIsString) {
			existingStrings, allStrings := stringItems(existingItems)
			if !allStrings {
				continue
			}
			if incomingIsString {
				incomingStrings = []string{incoming}
			}
			target[k] = dedupeStrings(append(existingStrings, incomingStrings...))
			continue
		}
		target[k] = v
	}
	return target
}

// listItems reports whether v is a list and returns its elements.
func listItems(v any) ([]any, bool) {
	switch list := v.(type) {
	case []any:
		return list, true
	case []string:
		items := make([]any, len(list))
		for i, s := range list {
			items[i] = s
		}
		return items, true
	default:
		return nil, false
	}
}

// stringItems returns the elements as strings when every element is a string.
func stringItems(items []any) ([]string, bool) {
	strs := make([]string, 0, len(items))
	for _, item := range items {
		s, ok := item.(string)
		if !ok {
			return nil, false
		}
		strs = append(strs, s)
	}
	return strs, true
}

// isMetadataScalar matches the fork's (str, bool, int, float) or None.
func isMetadataScalar(v any) bool {
	switch v.(type) {
	case nil, string, bool, json.Number,
		int, int8, int16, int32, int64, uint, uint8, uint16, uint32, uint64, float32, float64:
		return true
	default:
		return false
	}
}

// dedupeStrings removes duplicates while preserving first occurrence order.
func dedupeStrings(input []string) []string {
	seen := make(map[string]struct{}, len(input))
	out := make([]string, 0, len(input))
	for _, s := range input {
		if _, ok := seen[s]; !ok {
			seen[s] = struct{}{}
			out = append(out, s)
		}
	}
	return out
}
