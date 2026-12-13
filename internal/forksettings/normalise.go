package forksettings

import "ragflow/internal/pyvalue"

// NormalizeLegacyRaptorConfig ports _normalize_legacy_raptor_config
// (document_api.py) on a document PATCH body, in place: in
// parser_config.raptor the aliases in raptor.ext move to raptor when raptor
// lacks them and are removed from ext either way; `threshold` becomes
// clustering_threshold unless that is set. It is idempotent.
func NormalizeLegacyRaptorConfig(body map[string]any) {
	parserConfig, ok := body["parser_config"].(map[string]any)
	if !ok {
		return
	}
	raptor, ok := parserConfig["raptor"].(map[string]any)
	if !ok {
		return
	}
	if legacyExt, ok := raptor["ext"].(map[string]any); ok {
		for _, field := range raptorExtAliases {
			v, inExt := legacyExt[field]
			if _, inRaptor := raptor[field]; inExt && !inRaptor {
				raptor[field] = v
			}
			delete(legacyExt, field)
		}
	}
	if threshold, ok := raptor["threshold"]; ok {
		if _, set := raptor["clustering_threshold"]; !set {
			raptor["clustering_threshold"] = threshold
		}
		delete(raptor, "threshold")
	}
}

const templateGroupKey = "compilation_template_group_id"

// normalizeGroupIDList is the inner _normalize: a string is a one-item list;
// strings are stripped, blanks and repeats dropped, order kept.
func normalizeGroupIDList(raw any) []any {
	if s, ok := raw.(string); ok {
		raw = []any{s}
	}
	list, ok := raw.([]any)
	if !ok {
		return []any{}
	}
	ids := []any{}
	seen := map[string]bool{}
	for _, item := range list {
		gid, ok := item.(string)
		if !ok {
			continue
		}
		gid = pyvalue.Strip(gid)
		if gid != "" && !seen[gid] {
			seen[gid] = true
			ids = append(ids, gid)
		}
	}
	return ids
}

// TemplateGroupIDs ports _parser_config_compilation_template_group_ids
// (chunk_post_processor.py): the config's knowledge-compilation template
// group ids, read from the top level, else from the legacy `ext` form.
func TemplateGroupIDs(parserConfig map[string]any) []any {
	if parserConfig == nil {
		return []any{}
	}
	if raw, ok := parserConfig[templateGroupKey]; ok {
		return normalizeGroupIDList(raw)
	}
	if ext, ok := parserConfig["ext"].(map[string]any); ok {
		return normalizeGroupIDList(ext[templateGroupKey])
	}
	return []any{}
}

// normalizeTemplateGroupIDs ports
// _normalize_parser_config_compilation_template_group_ids (document_api.py)
// in place: when the config (or its ext) carries the key, both are set to the
// normalised list. It reports whether the key was present.
func normalizeTemplateGroupIDs(parserConfig map[string]any) bool {
	if parserConfig == nil {
		return false
	}
	ext, extIsObj := parserConfig["ext"].(map[string]any)
	_, top := parserConfig[templateGroupKey]
	_, inExt := ext[templateGroupKey]
	if !top && !(extIsObj && inExt) {
		return false
	}
	ids := TemplateGroupIDs(parserConfig)
	parserConfig[templateGroupKey] = ids
	if extIsObj && inExt {
		ext[templateGroupKey] = deepCopy(ids)
	}
	return true
}

// templateGroupIDsChanged ports _compilation_template_group_id_changed
// (document_api.py): the normalised id lists differ (order matters).
func templateGroupIDsChanged(oldConfig, newConfig map[string]any) bool {
	return !pyEqual(TemplateGroupIDs(oldConfig), TemplateGroupIDs(newConfig))
}

// normalizeOCRConfig ports normalize_ocr_config (ocr_config.py): the
// engine-neutral {mode, languages, scan_policy} shape; unknown values fall
// back to auto.
func normalizeOCRConfig(config any) map[string]any {
	raw, _ := config.(map[string]any)
	mode := ocrWord(raw["mode"])
	if mode != "auto" && mode != "explicit" && mode != "inherit" {
		mode = "auto"
	}
	languages := []any{}
	seen := map[string]bool{}
	if list, ok := raw["languages"].([]any); ok {
		for _, item := range list {
			language, ok := item.(string)
			if !ok {
				continue
			}
			language = pyvalue.Strip(language)
			if language != "" && !seen[language] {
				seen[language] = true
				languages = append(languages, language)
			}
		}
	}
	scanPolicy := ocrWord(raw["scan_policy"])
	if scanPolicy != "auto" && scanPolicy != "force" && scanPolicy != "never" {
		scanPolicy = "auto"
	}
	return map[string]any{"mode": mode, "languages": languages, "scan_policy": scanPolicy}
}

// ocrWord is str(value or "auto").strip().lower() for a value compared with
// lower-case words: a non-string's str() never equals one, so it reads as
// "auto".
func ocrWord(v any) string {
	if !truthy(v) {
		return "auto"
	}
	s, ok := v.(string)
	if !ok {
		return "auto"
	}
	return pyvalue.Lower(pyvalue.Strip(s))
}

// documentOCROverrideChanged ports document_ocr_override_changed
// (ocr_config.py): whether a submitted (merged) document config changes the
// normalised ocr_override; an absent or non-object override is `inherit`.
// Only a submitted config that carries ocr_override can change it.
func documentOCROverrideChanged(oldConfig, submitted any) bool {
	newConfig, _ := submitted.(map[string]any)
	if _, ok := newConfig["ocr_override"]; !ok {
		return false
	}
	old, _ := oldConfig.(map[string]any)
	return !pyEqual(normalizeOCRConfig(ocrOverride(old)), normalizeOCRConfig(ocrOverride(newConfig)))
}

// ActiveOCROverride returns a document config's stored ocr_override, as it
// is and not normalised, when it is an override: an object whose normalised
// mode is not `inherit`. An absent key, null, a non-object or an `inherit`
// object is no override (ok false).
func ActiveOCROverride(config map[string]any) (map[string]any, bool) {
	override, ok := config["ocr_override"].(map[string]any)
	if !ok || normalizeOCRConfig(override)["mode"] == "inherit" {
		return nil, false
	}
	return override, true
}

func ocrOverride(config map[string]any) map[string]any {
	if override, ok := config["ocr_override"].(map[string]any); ok {
		return override
	}
	return map[string]any{"mode": "inherit", "languages": []any{}, "scan_policy": "auto"}
}
