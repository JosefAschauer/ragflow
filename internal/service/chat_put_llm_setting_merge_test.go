package service

import (
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/permission"
)

// The chat PUT llm_setting merge pins (inv-214, RC-37, r36): fork chat_api.py
// _merge_put_llm_setting on the fixture of setupChatRESTUpdateServiceTestDB.

func putOver(t *testing.T, stored entity.JSONMap, submitted map[string]interface{}) (entity.JSONMap, error) {
	t.Helper()
	db := setupChatRESTUpdateServiceTestDB(t)
	createChatWithLLMSetting(t, db, "chat-1", stored)
	svc := NewChatService()
	if _, err := svc.UpdateChat(permission.WithIdentity(t.Context(), "user-1", "user-1"), "chat-1", map[string]interface{}{"llm_setting": submitted}); err != nil {
		return nil, err
	}
	return storedLLMSetting(t, svc, "chat-1"), nil
}

// C1: a stored key the PUT does not carry survives; a submitted key is set.
func TestChatPutMergesOverTheStoredLLMSetting(t *testing.T) {
	setting, err := putOver(t, entity.JSONMap{"temperature": float64(0.1), "rerank_window": float64(40)},
		map[string]interface{}{"temperature": float64(0.4)})
	if err != nil {
		t.Fatalf("UpdateChat failed: %v", err)
	}
	assertSettingValue(t, setting, "temperature", float64(0.4))
	assertSettingValue(t, setting, "rerank_window", float64(40))
	if len(setting) != 2 {
		t.Fatalf("setting %+v", setting)
	}
}

// C2: a submitted null removes the key and is not validated as a number.
func TestChatPutNullRemovesTheKey(t *testing.T) {
	setting, err := putOver(t, entity.JSONMap{"temperature": float64(0.1), "top_p": float64(0.9)},
		map[string]interface{}{"temperature": nil, "max_tokens": nil, "top_p": float64(0.5)})
	if err != nil {
		t.Fatalf("UpdateChat failed: %v", err)
	}
	if _, ok := setting["temperature"]; ok {
		t.Fatalf("temperature kept: %+v", setting)
	}
	if _, ok := setting["max_tokens"]; ok {
		t.Fatalf("a null for an absent key was stored: %+v", setting)
	}
	assertSettingValue(t, setting, "top_p", float64(0.5))
}

// C3: a submitted <key> drops a stored <key>_enabled the PUT does not carry;
// a carried <key>_enabled stays.
func TestChatPutValueDropsTheStoredEnabledSwitch(t *testing.T) {
	setting, err := putOver(t, entity.JSONMap{"temperature": float64(0.1), "temperature_enabled": false,
		"top_p": float64(0.9), "top_p_enabled": false},
		map[string]interface{}{"temperature": float64(0.4), "top_p": float64(0.8), "top_p_enabled": true})
	if err != nil {
		t.Fatalf("UpdateChat failed: %v", err)
	}
	if _, ok := setting["temperature_enabled"]; ok {
		t.Fatalf("stored temperature_enabled kept: %+v", setting)
	}
	assertSettingValue(t, setting, "top_p_enabled", true)
}

// C4: a submitted pair replaces the stored pair whole and is normalized; a
// stored pair the PUT does not carry is kept as stored, not re-resolved.
func TestChatPutReplacesOnlyTheSubmittedPair(t *testing.T) {
	stored := entity.JSONMap{"vision_grounding_id": "stale-model@def@OpenAI-API-Compatible",
		"tenant_vision_grounding_id": "stale-id", "vision_rerank_id": "old-rerank", "tenant_vision_rerank_id": "old-rerank-id"}
	setting, err := putOver(t, stored, map[string]interface{}{"temperature": float64(0.2)})
	if err != nil {
		t.Fatalf("a stale stored pair blocked a PUT that does not carry it: %v", err)
	}
	assertSettingValue(t, setting, "vision_grounding_id", "stale-model@def@OpenAI-API-Compatible")
	assertSettingValue(t, setting, "tenant_vision_grounding_id", "stale-id")

	setting, err = putOver(t, stored, map[string]interface{}{"vision_grounding_id": tcmGroundingName})
	if err != nil {
		t.Fatalf("UpdateChat failed: %v", err)
	}
	assertSettingValue(t, setting, "vision_grounding_id", tcmGroundingName)
	assertSettingValue(t, setting, "tenant_vision_grounding_id", "vision-a")
	assertSettingValue(t, setting, "vision_rerank_id", "old-rerank")

	// The submitted id alone defines the pair: the stored (stale) name is dropped
	// with it, so the name is derived from the id instead of overriding it.
	setting, err = putOver(t, stored, map[string]interface{}{"tenant_vision_grounding_id": "vision-a"})
	if err != nil {
		t.Fatalf("the stored name of a replaced pair was resolved: %v", err)
	}
	assertSettingValue(t, setting, "tenant_vision_grounding_id", "vision-a")
	if setting["vision_grounding_id"] == "stale-model@def@OpenAI-API-Compatible" {
		t.Fatalf("stored pair name kept: %+v", setting)
	}

	// A submitted null pair key stays for the normalizer, which clears the pair.
	setting, err = putOver(t, stored, map[string]interface{}{"vision_grounding_id": nil})
	if err != nil {
		t.Fatalf("UpdateChat failed: %v", err)
	}
	assertSettingValue(t, setting, "vision_grounding_id", "")
	assertSettingValue(t, setting, "tenant_vision_grounding_id", nil)
}

// C5: PATCH is unchanged: it merges over the stored map, and a null is stored.
func TestChatPatchKeepsItsMerge(t *testing.T) {
	db := setupChatRESTUpdateServiceTestDB(t)
	createChatWithLLMSetting(t, db, "chat-1", entity.JSONMap{"temperature": float64(0.1), "rerank_window": float64(40)})
	svc := NewChatService()
	if _, err := svc.PatchChat(permission.WithIdentity(t.Context(), "user-1", "user-1"), "chat-1", map[string]interface{}{
		"llm_setting": map[string]interface{}{"rerank_window": float64(20)}}); err != nil {
		t.Fatalf("PatchChat failed: %v", err)
	}
	setting := storedLLMSetting(t, svc, "chat-1")
	assertSettingValue(t, setting, "temperature", float64(0.1))
	assertSettingValue(t, setting, "rerank_window", float64(20))
	if _, err := svc.PatchChat(permission.WithIdentity(t.Context(), "user-1", "user-1"), "chat-1", map[string]interface{}{
		"llm_setting": map[string]interface{}{"temperature": nil}}); err == nil {
		t.Fatal("PATCH accepted a null temperature (PATCH validates every submitted value, as before)")
	}
}
