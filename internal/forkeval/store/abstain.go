package store

import (
	"path/filepath"

	"ragflow/internal/common"
	"ragflow/internal/forkeval/py"
	"ragflow/internal/pyvalue"

	"go.uber.org/zap"
)

// corruptDetail stands for the json.JSONDecodeError text the fork appends to
// its corrupt-file messages (CPython's scanner position text is not ported;
// named deviation in wp9_mutation.md U6).
const corruptDetail = "invalid JSON"

// ReadRecords is artifact_gold_service.read_records (the S4 read port U11
// consumes): the records that are objects with a truthy candidate_key, as
// pyvalue.JSONLoads values (key order, 1.0, NaN/±Infinity, big ints kept). A
// missing file is empty; an unparsable one raises RuntimeError with the fork's
// message; an unsafe dataset id raises ValueError.
func (s *Store) ReadRecords(datasetID string) ([]*pyvalue.Dict, error) {
	if !s.Enabled() {
		return nil, ErrNotConfigured
	}
	path, err := s.ArtifactPath(datasetID)
	if err != nil {
		return nil, err
	}
	data, found, syntax, err := loadJSON(path)
	if err != nil {
		return nil, err
	}
	if !found {
		return []*pyvalue.Dict{}, nil
	}
	if syntax {
		return nil, &py.Exc{Type: "RuntimeError", Msg: "artifact gold file is corrupt, refusing to proceed (would destroy labels): " +
			path + ": " + corruptDetail}
	}
	records := data
	if d, isDict := data.(*pyvalue.Dict); isDict {
		records, _ = d.Get("records")
	}
	items, err := py.IterOr(records)
	if err != nil {
		return nil, err
	}
	out := []*pyvalue.Dict{}
	for _, item := range items {
		r, isDict := item.(*pyvalue.Dict)
		if !isDict {
			continue
		}
		if key, _ := r.Get("candidate_key"); pyvalue.Truthy(key) {
			out = append(out, r)
		}
	}
	return out, nil
}

// LabelledRecords is artifact_gold_service.labelled_records: the records
// whose label is the str "merge" or "split".
func LabelledRecords(records []*pyvalue.Dict) []*pyvalue.Dict {
	out := []*pyvalue.Dict{}
	for _, r := range records {
		if label, _ := r.Get("label"); label == "merge" || label == "split" {
			out = append(out, r)
		}
	}
	return out
}

// GoldSummary is artifact_gold_service.gold_summary over records:
// {total, merge, split, unsure, unlabelled, invalid}; an invalid hand-edited
// label is counted and logged.
func GoldSummary(datasetID string, records []*pyvalue.Dict) *pyvalue.Dict {
	counts := map[string]int64{}
	for _, r := range records {
		label, _ := r.Get("label")
		switch label {
		case "merge", "split", "unsure":
			counts[label.(string)]++
		case nil:
			counts["unlabelled"]++
		default:
			counts["invalid"]++
			key, _ := r.Get("candidate_key")
			common.Warn("artifact_gold: dataset has an invalid hand-edited label", zap.String("dataset_id", datasetID),
				zap.String("label", pyvalue.Repr(label)), zap.String("candidate_key", pyvalue.Str(key)))
		}
	}
	out := pyvalue.NewDict()
	out.Set("total", bigInt(int64(len(records))))
	for _, k := range []string{"merge", "split", "unsure", "unlabelled", "invalid"} {
		out.Set(k, bigInt(counts[k]))
	}
	return out
}

// ReadABResult is abstain_eval_service.read_ab_result: the stored A/B run (any
// JSON value), nil when absent; an unparsable file raises RuntimeError with
// the fork's message. The path is the fork's (the safe id, no realpath check).
func (s *Store) ReadABResult(datasetID string) (any, error) {
	if !s.Enabled() {
		return nil, ErrNotConfigured
	}
	ds, err := ArtifactSafeID(datasetID)
	if err != nil {
		return nil, err
	}
	path := filepath.Join(s.cfg.ArtifactGoldDir, ds+".abtest.json")
	data, found, syntax, err := loadJSON(path)
	if err != nil {
		return nil, err
	}
	if !found {
		return nil, nil
	}
	if syntax {
		return nil, &py.Exc{Type: "RuntimeError", Msg: "abstain A/B result file is corrupt: " + path + ": " + corruptDetail}
	}
	return data, nil
}
