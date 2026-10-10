package forksettings

// Turn2JSONSchema ports the fork's turn2jsonschema (common/metadata_utils.py)
// with metadata_schema, _is_json_schema and _is_metadata_list: a JSON schema
// object is returned as it is; a metadata list ({key, description |
// descriptions, enum}) becomes an object schema; anything else is {}. The
// document list projects a truthy parser_config.metadata through it
// (document_api.py:936-937). The upstream common.Turn2JSONSchema serves the
// upstream extractor prompt from typed fields and has a different contract.
func Turn2JSONSchema(obj any) map[string]any {
	if m, ok := obj.(map[string]any); ok && isJSONSchema(m) {
		return m
	}
	list, ok := obj.([]any)
	if !ok || !isMetadataList(list) {
		return map[string]any{}
	}
	normalized := make([]map[string]any, 0, len(list))
	for _, raw := range list {
		item := raw.(map[string]any)
		description := item["description"]
		if !truthy(description) {
			description = item["descriptions"]
		}
		if !truthy(description) {
			description = ""
		}
		entry := map[string]any{"key": item["key"], "description": description}
		if enum, ok := item["enum"]; ok && enum != nil {
			entry["enum"] = enum
		}
		normalized = append(normalized, entry)
	}
	return metadataSchema(normalized)
}

func isJSONSchema(obj map[string]any) bool {
	if _, ok := obj["$schema"]; ok {
		return true
	}
	_, props := obj["properties"].(map[string]any)
	return pyEqual(obj["type"], "object") && props
}

func isMetadataList(list []any) bool {
	if len(list) == 0 {
		return false
	}
	for _, raw := range list {
		item, ok := raw.(map[string]any)
		if !ok {
			return false
		}
		if key, ok := item["key"].(string); !ok || key == "" {
			return false
		}
		if enum, ok := item["enum"]; ok && enum != nil {
			if _, isList := enum.([]any); !isList {
				return false
			}
		}
		for _, field := range []string{"description", "descriptions"} {
			if v, ok := item[field]; ok && v != nil {
				if _, isStr := v.(string); !isStr {
					return false
				}
			}
		}
	}
	return true
}

func metadataSchema(metadata []map[string]any) map[string]any {
	if len(metadata) == 0 {
		return map[string]any{}
	}
	properties := map[string]any{}
	for _, item := range metadata {
		key, _ := item["key"].(string)
		if key == "" {
			continue
		}
		prop := map[string]any{"description": deepCopy(get(item, "description", ""))}
		if enum, ok := item["enum"]; ok && truthy(enum) {
			prop["enum"] = deepCopy(enum)
			prop["type"] = "string"
		}
		properties[key] = prop
	}
	return map[string]any{"type": "object", "properties": properties, "additionalProperties": false}
}

// ProjectListedMetadata ports the document list's projection
// (document_api.py:936-937) on one listed document config, in place: a truthy
// metadata is replaced by its turn2jsonschema.
func ProjectListedMetadata(config map[string]any) {
	if truthy(config["metadata"]) {
		config["metadata"] = Turn2JSONSchema(config["metadata"])
	}
}
