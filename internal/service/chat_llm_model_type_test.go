package service

import (
	"testing"
)

// TestLLMSettingModelTypeReadsBothVocabularies pins that llm_setting.model_type
// selects image-to-text resolution in either vocabulary, as the fork's
// _validate_llm_id does: the models catalog's "vision" (what the chat form saves
// for a chat without a stored model_type) and the stored "image2text".
func TestLLMSettingModelTypeReadsBothVocabularies(t *testing.T) {
	setupChatPipelineToolSupportTestDB(t)
	const image2TextOnly = "model-image2text-tools"

	for _, tc := range []struct {
		name      string
		modelType interface{}
		resolves  bool
	}{
		{"catalog list", []interface{}{"chat", "vision"}, true},
		{"stored list", []interface{}{"chat", "image2text"}, true},
		{"catalog string", "vision", true},
		{"stored string", "image2text", true},
		{"typed catalog list", []string{"chat", "vision"}, true},
		{"chat list", []interface{}{"chat"}, false},
		{"chat string", "chat", false},
		{"non-string item", []interface{}{"chat", 1}, false},
		{"vision retrieval", []interface{}{"vision_retrieval"}, false},
		{"absent", nil, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			setting := map[string]interface{}{}
			if tc.modelType != nil {
				setting["model_type"] = tc.modelType
			}
			createID, createErr := resolveCreateLLMID(t.Context(), image2TextOnly, "tenant-1", setting)
			restID, restErr := (&ChatService{}).resolveRESTLLMID(t.Context(), image2TextOnly, "tenant-1", setting)
			for route, got := range map[string]struct {
				id  string
				err error
			}{"create": {createID, createErr}, "rest": {restID, restErr}} {
				if tc.resolves && (got.err != nil || got.id != image2TextOnly) {
					t.Errorf("%s: model_type %v resolved (%q, %v), want %q", route, tc.modelType, got.id, got.err, image2TextOnly)
				}
				if !tc.resolves && got.err == nil {
					t.Errorf("%s: model_type %v resolved an image2text-only model as chat (%q)", route, tc.modelType, got.id)
				}
			}
		})
	}
}
