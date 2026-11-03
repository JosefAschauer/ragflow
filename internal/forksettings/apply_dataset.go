package forksettings

import (
	"regexp"

	"ragflow/internal/entity"
)

// get_parser's suffix patterns: case-sensitive, and Python's `$` also matches
// before one trailing newline.
var (
	presentationSuffix = regexp.MustCompile(`\.(ppt|pptx|pages)\n?\z`)
	emailSuffix        = regexp.MustCompile(`\.(msg|eml)\n?\z`)
)

// DocumentParserID ports FileService.get_parser(doc_type, filename, default)
// (file_service.py:736-745) with the dataset's chunk method as the default,
// as the fork's insert paths call it: the file type first (visual -> picture,
// aural -> audio), then the name (ppt/pptx/pages -> presentation, msg/eml ->
// email), else the dataset's method. datasetParserID and the result are Go
// ids (entity.GoParserID).
func DocumentParserID(docType, filename, datasetParserID string) string {
	id := entity.LegacyParserID(datasetParserID)
	switch {
	case docType == "visual":
		id = "picture"
	case docType == "aural":
		id = "audio"
	case presentationSuffix.MatchString(filename):
		id = "presentation"
	case emailSuffix.MatchString(filename):
		id = "email"
	}
	return entity.GoParserID(id)
}

// DatasetConfigForDocument is the fork config the dataset's settings give an
// existing document (the lab's apply-parser-config on fork datasets): the
// upload snapshot of the dataset config with the document's own upload form
// keys (table_column_mode, table_column_roles) over it, and every
// VISION_PARSER_CONFIG_KEYS key exactly as stored has it (absent stays
// absent), so the apply never writes a vision key. configReset reports that
// the change would make the fork's document PATCH reset the document: the
// normalised ocr_override or the compilation-template group ids differ, a
// removal included (an absent override is inherit, absent groups are none).
func DatasetConfigForDocument(stored, datasetConfig map[string]any) (target map[string]any, configReset bool) {
	kept := map[string]any{}
	for _, k := range []string{"table_column_mode", "table_column_roles"} {
		if v, ok := stored[k]; ok {
			kept[k] = v
		}
	}
	for k := range visionParserConfigKeys {
		if v, ok := stored[k]; ok {
			kept[k] = v
		}
	}
	target = UploadSnapshot(datasetConfig, kept)
	for k := range visionParserConfigKeys {
		if _, ok := stored[k]; !ok {
			delete(target, k)
		}
	}
	return target, ocrOverrideDiffers(stored, target) || templateGroupIDsChanged(stored, target)
}

// ocrOverrideDiffers compares the normalised ocr_override of two whole
// configs; unlike documentOCROverrideChanged, a config without the key is
// inherit, not "unchanged".
func ocrOverrideDiffers(oldConfig, newConfig map[string]any) bool {
	return !pyEqual(normalizeOCRConfig(ocrOverride(oldConfig)), normalizeOCRConfig(ocrOverride(newConfig)))
}
