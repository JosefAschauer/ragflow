package forkrun

import (
	"bytes"
	"encoding/json"
	"errors"

	"ragflow/internal/utility"
)

// foldMetadata folds a range's document-metadata delta into the run's delta
// the way the fork applies it to the stored record: E_i = update_metadata_to(
// delta_i, E_{i-1}) (task_executor.py:1723), the delta as the target and the
// earlier state merged into it. Applying the fold once with the same rule
// (docState.apply) equals applying each delta in turn: earlier values win for
// scalars, the later range's structured value wins, string lists keep the
// order delta_n..delta_1 then stored. The fork's ranges raced; the fixed range
// order is recorded in rebase invariant L21. The equivalence has one recorded
// exception: a stored scalar met by an earlier range's scalar and a later
// range's list keeps the earlier scalar in the folded list (the fork drops it).
// The only producer today is the whole-file outline, identical in every range.
func foldMetadata(fold, delta map[string]any) map[string]any {
	target := make(map[string]any, len(delta))
	for k, v := range delta {
		target[k] = v
	}
	if fold == nil {
		return target
	}
	return utility.UpdateMetadataTo(target, fold)
}

// decodeNumberPreserving decodes a JSON object keeping numbers as json.Number,
// so values and their spelling reach the metadata store unchanged (L2).
func decodeNumberPreserving(raw json.RawMessage) (map[string]any, error) {
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	var value map[string]any
	if err := decoder.Decode(&value); err != nil {
		return nil, err
	}
	if value == nil {
		return nil, errors.New("not a JSON object")
	}
	return value, nil
}
