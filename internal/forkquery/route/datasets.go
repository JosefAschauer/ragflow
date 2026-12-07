package route

import (
	"encoding/json"
	"errors"
	"strings"

	"ragflow/internal/forkquery"
	"ragflow/internal/pyvalue"
)

// ParserConfigs parses each row's fork parser_config as the fork's
// kb.parser_config (the route's get_by_ids step): a row without the fork
// profile, or whose stored text is not a JSON object, refuses RefuseProfile.
func ParserConfigs(rows []Knowledgebase) (map[string]*pyvalue.Dict, error) {
	configs := map[string]*pyvalue.Dict{}
	for i := range rows {
		if !rows[i].Profile {
			return nil, refused(RefuseProfile)
		}
		pc := pyvalue.NewDict()
		if rows[i].ParserConfig != "" {
			parsed, err := loadsColumn(rows[i].ParserConfig)
			obj, isObj := parsed.(*pyvalue.Dict)
			if err != nil || !isObj {
				return nil, refused(RefuseProfile)
			}
			pc = obj
		}
		configs[rows[i].ID] = pc
	}
	return configs, nil
}

// FrameKBs builds the frame's dataset rows and the delegation's datasets in
// the order of rows (a chat turn's dialog order); config is each row's parsed
// parser_config. A parser_config the worker's frame check would reject
// refuses RefuseParserConfig.
func FrameKBs(rows []Knowledgebase, configs map[string]*pyvalue.Dict) ([]FrameKB, []forkquery.Dataset, error) {
	kbs := make([]FrameKB, 0, len(rows))
	datasets := make([]forkquery.Dataset, 0, len(rows))
	for i := range rows {
		kb, err := frameKB(&rows[i], configs[rows[i].ID])
		if err != nil {
			return nil, nil, err
		}
		kbs = append(kbs, kb)
		datasets = append(datasets, forkquery.Dataset{ID: rows[i].ID, TenantID: rows[i].TenantID,
			VisionGeneration: rows[i].VisionGeneration})
	}
	return kbs, datasets, nil
}

// frameKB is one delegated dataset row of a frame: the row's columns and its
// parser_config encoded as the fork's json.dumps would.
func frameKB(row *Knowledgebase, config *pyvalue.Dict) (FrameKB, error) {
	// parser_config sits at depth 3 of the frame (frame, kbs, row).
	if !frameEncodable(config, 3) {
		return FrameKB{}, refused(RefuseParserConfig)
	}
	var pc strings.Builder
	encodePy(&pc, config)
	return FrameKB{ID: row.ID, TenantID: row.TenantID, Status: row.Status, EmbdID: row.EmbdID,
		TenantEmbdID: row.TenantEmbdID, Permission: row.Permission, ParserConfig: json.RawMessage(pc.String()),
		Name: row.Name, Language: row.Language, Pagerank: row.Pagerank, VisionGeneration: row.VisionGeneration}, nil
}

// DelegationFlags are a chat turn's delegation flags from the rows' fork
// parser_config alone: Vision when a dataset has enable_vision_rag truthy
// (the fork's is_vision_enabled, no model lookup), VisualGraph when that
// vision turn has a dataset with visual_graph_enabled truthy (the fork's
// master gate, search.py _expand_visual_neighbors).
func DelegationFlags(rows []Knowledgebase, configs map[string]*pyvalue.Dict) (vision, visualGraph bool) {
	for i := range rows {
		if value, _ := configs[rows[i].ID].Get("enable_vision_rag"); pyvalue.Truthy(value) {
			vision = true
		}
	}
	return vision, vision && visualGraphEnabled(rows, configs)
}

// visualGraphEnabled reports a dataset whose fork parser_config has the
// visual-graph master gate on.
func visualGraphEnabled(rows []Knowledgebase, configs map[string]*pyvalue.Dict) bool {
	for i := range rows {
		if configs[rows[i].ID] != nil && pyvalue.Truthy(getOr(configs[rows[i].ID], "visual_graph_enabled", nil)) {
			return true
		}
	}
	return false
}

// RefusalCode is the lab refusal code of err when a helper of this package
// refused (ParserConfigs, FrameKBs); ok is false for every other error.
func RefusalCode(err error) (code string, ok bool) {
	var lab *labError
	if errors.As(err, &lab) && lab.refusal {
		return lab.code, true
	}
	return "", false
}
