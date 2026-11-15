package forksettings

import (
	"bytes"
	"encoding/json"
	"fmt"
)

// DatasetParserConfig ports the dataset config KnowledgebaseService.
// create_with_name stores (knowledgebase_service.py:499-502):
// get_parser_config(method, requested), then llm_id = the owner tenant's
// llm_id when neither llm_id nor tenant_llm_id is truthy. The method is the
// fork's id (entity.LegacyParserID); "" is naive. The lab's create path and
// the one-time profile backfill both store this; on a stored full config it
// changes nothing (get_parser_config puts the defaults under the stored
// values), so the backfill is idempotent.
func DatasetParserConfig(method string, requested map[string]any, tenantLLMID string, env Env) (map[string]any, error) {
	config, err := GetParserConfig(method, requested, env)
	if err != nil {
		return nil, err
	}
	if !truthy(config["llm_id"]) && !truthy(config["tenant_llm_id"]) {
		config["llm_id"] = tenantLLMID
	}
	return config, nil
}

// UploadSnapshot ports the document config the fork's insert paths store:
// a copy of the dataset's config (document_api.py:657,710,
// file2document_api.py:80, file_service.py:591-595,669), with an upload's
// allow-listed form keys shallow-merged over it ({**kb.parser_config,
// **override}, file_service.py:593). The caller passes the override the
// upload route admitted (table_column_mode, table_column_roles,
// document_api.py:742-753) or, on a dataset-file link, the source
// document's active ocr_override (ActiveOCROverride); nil on every other
// path. Override values are deep-copied: the snapshot shares no state with
// the caller's maps.
func UploadSnapshot(datasetConfig, override map[string]any) map[string]any {
	snapshot := copyObject(datasetConfig)
	if snapshot == nil {
		snapshot = map[string]any{}
	}
	for k, v := range override {
		snapshot[k] = deepCopy(v)
	}
	return snapshot
}

// DecodeConfig decodes a stored fork config with the ports' value model
// (json.Number, so 2.0 stays a float token). An empty text or JSON null is
// an empty config; any other non-object is an error.
func DecodeConfig(raw []byte) (map[string]any, error) {
	if len(bytes.TrimSpace(raw)) == 0 {
		return map[string]any{}, nil
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	var value any
	if err := dec.Decode(&value); err != nil {
		return nil, fmt.Errorf("forksettings: decode stored config: %w", err)
	}
	switch v := value.(type) {
	case nil:
		return map[string]any{}, nil
	case map[string]any:
		return v, nil
	}
	return nil, fmt.Errorf("%w: stored parser_config is not an object", ErrNotObject)
}
