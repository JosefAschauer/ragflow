package service

import (
	"encoding/json"
	"testing"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/permission"
)

// The llm_setting vision model pair pins (D24 slice B, B7): the fork's
// _normalize_vision_model_pairs on the chat create, PUT and PATCH routes, on
// the fixture of setupChatRESTUpdateServiceTestDB (seedChatVisionModels).

const (
	tcmGroundingName = "qwen/qwen3-vl-235b-a22b-instruct@def@OpenAI-API-Compatible"
	secondVisionName = "vision-second@default@OpenAI"
)

func createChatWithLLMSetting(t *testing.T, db *gorm.DB, id string, setting entity.JSONMap) {
	t.Helper()
	createChatRESTUpdateServiceTestChat(t, db, id, "user-1")
	if err := db.Model(&entity.Chat{}).Where("id = ?", id).Update("llm_setting", setting).Error; err != nil {
		t.Fatalf("failed to store llm_setting: %v", err)
	}
}

func storedLLMSetting(t *testing.T, svc *ChatService, id string) entity.JSONMap {
	t.Helper()
	chat, err := svc.chatDAO.GetByID(t.Context(), dao.DB, id)
	if err != nil {
		t.Fatalf("failed to fetch chat: %v", err)
	}
	return chat.LLMSetting
}

func assertSettingValue(t *testing.T, setting map[string]interface{}, key string, want interface{}) {
	t.Helper()
	got, ok := setting[key]
	if !ok {
		t.Fatalf("llm_setting has no %q: %+v", key, setting)
	}
	if got != want {
		t.Fatalf("llm_setting[%q] = %#v, want %#v (setting %+v)", key, got, want, setting)
	}
}

func assertRefused(t *testing.T, err error, want string) {
	t.Helper()
	if err == nil || err.Error() != want {
		t.Fatalf("error = %v, want %q", err, want)
	}
}

// putSetting PUTs llm_setting on a fresh chat-1 (stored temperature/top_p).
func putSetting(t *testing.T, setting map[string]interface{}) (*ChatService, error) {
	t.Helper()
	db := setupChatRESTUpdateServiceTestDB(t)
	createChatRESTUpdateServiceTestChat(t, db, "chat-1", "user-1")
	svc := NewChatService()
	_, err := svc.UpdateChat(permission.WithIdentity(t.Context(), "user-1", "user-1"), "chat-1", map[string]interface{}{"llm_setting": setting})
	return svc, err
}

// V1: a TCM-shaped composite name of an image2text row is admitted and fills
// the tenant id with that row's id.
func TestVisionPairPUTCompositeNameFillsTenantID(t *testing.T) {
	svc, err := putSetting(t, map[string]interface{}{"vision_grounding_id": tcmGroundingName})
	if err != nil {
		t.Fatalf("UpdateChat failed: %v", err)
	}
	setting := storedLLMSetting(t, svc, "chat-1")
	assertSettingValue(t, setting, "vision_grounding_id", tcmGroundingName)
	assertSettingValue(t, setting, "tenant_vision_grounding_id", "vision-a")
}

// V1b: the unchanged TCM-shaped form save (B5 body: stored keys, budget mode
// and null tenant ids): the grounding name is kept, its tenant id resolved,
// the rerank pair cleared, every other key stored as sent.
func TestVisionPairPUTUnchangedTCMSave(t *testing.T) {
	svc, err := putSetting(t, map[string]interface{}{
		"temperature":                  float64(0.1),
		"rerank_window":                float64(40),
		"vision_grounding_id":          tcmGroundingName,
		"vision_rerank_id":             "",
		"vision_grounding_budget_mode": "fixed",
		"tenant_vision_grounding_id":   nil,
		"tenant_vision_rerank_id":      nil,
	})
	if err != nil {
		t.Fatalf("UpdateChat failed: %v", err)
	}
	setting := storedLLMSetting(t, svc, "chat-1")
	assertSettingValue(t, setting, "vision_grounding_id", tcmGroundingName)
	assertSettingValue(t, setting, "tenant_vision_grounding_id", "vision-a")
	assertSettingValue(t, setting, "vision_rerank_id", "")
	assertSettingValue(t, setting, "tenant_vision_rerank_id", nil)
	assertSettingValue(t, setting, "vision_grounding_budget_mode", "fixed")
	assertSettingValue(t, setting, "rerank_window", float64(40))
	assertSettingValue(t, setting, "temperature", float64(0.1))
	// inv-214 (RC-37): the PUT merges over the stored map, so the stored
	// top_p the body does not carry survives.
	assertSettingValue(t, setting, "top_p", float64(0.9))
	if len(setting) != 8 {
		t.Fatalf("stored llm_setting has keys beyond the body and the stored map: %+v", setting)
	}
}

// V1c: a name that is a tenant-model id (production "psychology" shape) is
// resolved by the strict id lookup first: the name stays the id.
func TestVisionPairPUTNameHoldingTenantModelID(t *testing.T) {
	svc, err := putSetting(t, map[string]interface{}{"vision_grounding_id": "vision-a"})
	if err != nil {
		t.Fatalf("UpdateChat failed: %v", err)
	}
	setting := storedLLMSetting(t, svc, "chat-1")
	assertSettingValue(t, setting, "vision_grounding_id", "vision-a")
	assertSettingValue(t, setting, "tenant_vision_grounding_id", "vision-a")
}

// V2: an unknown grounding name is refused with the fork text on every route
// and nothing is written.
func TestVisionPairUnknownNameRefused(t *testing.T) {
	const unknown = "missing-model@def@OpenAI-API-Compatible"
	const want = "`vision_grounding_id` " + unknown + " doesn't exist"
	for _, route := range []string{"put", "patch", "create"} {
		t.Run(route, func(t *testing.T) {
			db := setupChatRESTUpdateServiceTestDB(t)
			createChatRESTUpdateServiceTestChat(t, db, "chat-1", "user-1")
			svc := NewChatService()
			body := map[string]interface{}{"llm_setting": map[string]interface{}{
				"temperature": float64(0.7), "vision_grounding_id": unknown}}
			var err error
			switch route {
			case "put":
				_, err = svc.UpdateChat(permission.WithIdentity(t.Context(), "user-1", "user-1"), "chat-1", body)
			case "patch":
				_, err = svc.PatchChat(permission.WithIdentity(t.Context(), "user-1", "user-1"), "chat-1", body)
			case "create":
				body["name"] = "vision chat"
				var code common.ErrorCode
				_, code, err = svc.Create(permission.WithIdentity(t.Context(), "user-1", "user-1"), body)
				if code != common.CodeDataError {
					t.Fatalf("create code = %v", code)
				}
			}
			assertRefused(t, err, want)
			var count int64
			if err := db.Model(&entity.Chat{}).Count(&count).Error; err != nil || count != 1 {
				t.Fatalf("chat rows = %d (%v), want the seeded one", count, err)
			}
			setting := storedLLMSetting(t, svc, "chat-1")
			if _, ok := setting["vision_grounding_id"]; ok || setting["temperature"] != float64(0.1) {
				t.Fatalf("refused save changed the row: %+v", setting)
			}
		})
	}
}

// V3: an empty grounding name clears a stale tenant id.
func TestVisionPairPUTEmptyNameClearsTenantID(t *testing.T) {
	svc, err := putSetting(t, map[string]interface{}{"vision_grounding_id": "", "tenant_vision_grounding_id": "vision-a"})
	if err != nil {
		t.Fatalf("UpdateChat failed: %v", err)
	}
	setting := storedLLMSetting(t, svc, "chat-1")
	assertSettingValue(t, setting, "vision_grounding_id", "")
	assertSettingValue(t, setting, "tenant_vision_grounding_id", nil)
}

// V4a: an id alone fills the composite name model@instance@provider.
func TestVisionPairPUTTenantIDOnlyFillsCompositeName(t *testing.T) {
	svc, err := putSetting(t, map[string]interface{}{"tenant_vision_grounding_id": "vision-a"})
	if err != nil {
		t.Fatalf("UpdateChat failed: %v", err)
	}
	setting := storedLLMSetting(t, svc, "chat-1")
	assertSettingValue(t, setting, "vision_grounding_id", tcmGroundingName)
	assertSettingValue(t, setting, "tenant_vision_grounding_id", "vision-a")
}

// V4b: an unknown id alone is refused with the id text.
func TestVisionPairPUTUnknownTenantIDRefused(t *testing.T) {
	_, err := putSetting(t, map[string]interface{}{"tenant_vision_grounding_id": "missing-id"})
	assertRefused(t, err, "`tenant_vision_grounding_id` must be a valid tenant model id")
}

// V4c: the id lookup is strict (fork get_model_config_by_id): a composite
// name in the id field is no tenant-model id, although ResolveInfo resolves it.
func TestVisionPairPUTCompositeNameInTenantIDRefused(t *testing.T) {
	_, err := putSetting(t, map[string]interface{}{"tenant_vision_grounding_id": tcmGroundingName})
	assertRefused(t, err, "`tenant_vision_grounding_id` must be a valid tenant model id")
}

// V5: a rerank-only (type 16) model is no vision reranker (bit 256).
func TestVisionPairPUTRerankOnlyModelIsNoVisionReranker(t *testing.T) {
	_, err := putSetting(t, map[string]interface{}{"vision_rerank_id": "rerank-test@default@OpenAI"})
	assertRefused(t, err, "`vision_rerank_id` rerank-test@default@OpenAI doesn't exist")
}

// V6: a non-string name and a bool id are refused with the type texts.
func TestVisionPairPUTTypeRefusals(t *testing.T) {
	t.Run("numeric name", func(t *testing.T) {
		_, err := putSetting(t, map[string]interface{}{"vision_grounding_id": float64(5)})
		assertRefused(t, err, "`vision_grounding_id` must be a string")
	})
	t.Run("bool id", func(t *testing.T) {
		_, err := putSetting(t, map[string]interface{}{"tenant_vision_grounding_id": true})
		assertRefused(t, err, "`tenant_vision_grounding_id` must be a tenant model id")
	})
	t.Run("fractional id", func(t *testing.T) {
		_, err := putSetting(t, map[string]interface{}{"tenant_vision_grounding_id": float64(4.5)})
		assertRefused(t, err, "`tenant_vision_grounding_id` must be a tenant model id")
	})
}

// V6b: a PATCH with a falsy id and no name (stored or sent) clears the pair
// without a lookup.
func TestVisionPairPATCHFalsyTenantIDClears(t *testing.T) {
	for name, id := range map[string]interface{}{"null": nil, "empty": ""} {
		t.Run(name, func(t *testing.T) {
			db := setupChatRESTUpdateServiceTestDB(t)
			createChatRESTUpdateServiceTestChat(t, db, "chat-1", "user-1")
			svc := NewChatService()
			_, err := svc.PatchChat(permission.WithIdentity(t.Context(), "user-1", "user-1"), "chat-1", map[string]interface{}{
				"llm_setting": map[string]interface{}{"tenant_vision_grounding_id": id}})
			if err != nil {
				t.Fatalf("PatchChat failed: %v", err)
			}
			setting := storedLLMSetting(t, svc, "chat-1")
			assertSettingValue(t, setting, "vision_grounding_id", "")
			assertSettingValue(t, setting, "tenant_vision_grounding_id", nil)
			assertSettingValue(t, setting, "temperature", float64(0.1))
		})
	}
}

// V6c: an integer id resolves on PUT (whole-number float64, ShouldBindJSON)
// and on create (json.Number, UseNumber); the name is filled, the id kept.
func TestVisionPairIntegerTenantID(t *testing.T) {
	t.Run("put float64", func(t *testing.T) {
		svc, err := putSetting(t, map[string]interface{}{"tenant_vision_grounding_id": float64(42)})
		if err != nil {
			t.Fatalf("UpdateChat failed: %v", err)
		}
		setting := storedLLMSetting(t, svc, "chat-1")
		assertSettingValue(t, setting, "vision_grounding_id", secondVisionName)
		assertSettingValue(t, setting, "tenant_vision_grounding_id", float64(42))
	})
	t.Run("create json.Number", func(t *testing.T) {
		setupChatRESTUpdateServiceTestDB(t)
		svc := NewChatService()
		resp, _, err := svc.Create(permission.WithIdentity(t.Context(), "user-1", "user-1"), map[string]interface{}{
			"name":        "vision chat",
			"llm_setting": map[string]interface{}{"tenant_vision_grounding_id": json.Number("42")},
		})
		if err != nil {
			t.Fatalf("Create failed: %v", err)
		}
		setting := storedLLMSetting(t, svc, resp["id"].(string))
		assertSettingValue(t, setting, "vision_grounding_id", secondVisionName)
		assertSettingValue(t, setting, "tenant_vision_grounding_id", float64(42))
	})
}

// V7: a PATCH without the pair keys keeps a valid stored pair.
func TestVisionPairPATCHWithoutPairKeepsStoredPair(t *testing.T) {
	db := setupChatRESTUpdateServiceTestDB(t)
	createChatWithLLMSetting(t, db, "chat-1", entity.JSONMap{
		"temperature": float64(0.1), "vision_grounding_id": tcmGroundingName, "tenant_vision_grounding_id": "vision-a"})
	svc := NewChatService()
	if _, err := svc.PatchChat(permission.WithIdentity(t.Context(), "user-1", "user-1"), "chat-1", map[string]interface{}{
		"llm_setting": map[string]interface{}{"temperature": float64(0.5)}}); err != nil {
		t.Fatalf("PatchChat failed: %v", err)
	}
	setting := storedLLMSetting(t, svc, "chat-1")
	assertSettingValue(t, setting, "vision_grounding_id", tcmGroundingName)
	assertSettingValue(t, setting, "tenant_vision_grounding_id", "vision-a")
	assertSettingValue(t, setting, "temperature", float64(0.5))
}

// V8: without llm_setting nothing is resolved, so a stored dangling name does
// not block an unrelated save.
func TestVisionPairNoLLMSettingNoLookup(t *testing.T) {
	for _, route := range []string{"put", "patch"} {
		t.Run(route, func(t *testing.T) {
			db := setupChatRESTUpdateServiceTestDB(t)
			createChatWithLLMSetting(t, db, "chat-1", entity.JSONMap{"vision_grounding_id": "gone@def@OpenAI-API-Compatible"})
			svc := NewChatService()
			body := map[string]interface{}{"name": "renamed"}
			var err error
			if route == "put" {
				_, err = svc.UpdateChat(permission.WithIdentity(t.Context(), "user-1", "user-1"), "chat-1", body)
			} else {
				_, err = svc.PatchChat(permission.WithIdentity(t.Context(), "user-1", "user-1"), "chat-1", body)
			}
			if err != nil {
				t.Fatalf("%s failed: %v", route, err)
			}
			assertSettingValue(t, storedLLMSetting(t, svc, "chat-1"), "vision_grounding_id", "gone@def@OpenAI-API-Compatible")
		})
	}
}

// V9: a PATCH sending only a tenant id is merged over the stored name first,
// then normalized: the stored name wins and fixes the tenant id (fork order).
func TestVisionPairPATCHMergesBeforeNormalizing(t *testing.T) {
	db := setupChatRESTUpdateServiceTestDB(t)
	createChatWithLLMSetting(t, db, "chat-1", entity.JSONMap{
		"vision_grounding_id": tcmGroundingName, "tenant_vision_grounding_id": "vision-a"})
	svc := NewChatService()
	if _, err := svc.PatchChat(permission.WithIdentity(t.Context(), "user-1", "user-1"), "chat-1", map[string]interface{}{
		"llm_setting": map[string]interface{}{"tenant_vision_grounding_id": "42"}}); err != nil {
		t.Fatalf("PatchChat failed: %v", err)
	}
	setting := storedLLMSetting(t, svc, "chat-1")
	assertSettingValue(t, setting, "vision_grounding_id", tcmGroundingName)
	assertSettingValue(t, setting, "tenant_vision_grounding_id", "vision-a")
}

// Create refuses an llm_setting that is not an object, as the fork's
// _normalize_vision_model_pairs.
func TestVisionPairCreateRejectsNonObjectLLMSetting(t *testing.T) {
	setupChatRESTUpdateServiceTestDB(t)
	_, code, err := NewChatService().Create(permission.WithIdentity(t.Context(), "user-1", "user-1"), map[string]interface{}{
		"name": "vision chat", "llm_setting": "invalid"})
	assertRefused(t, err, "`llm_setting` should be an object")
	if code != common.CodeDataError {
		t.Fatalf("code = %v", code)
	}
}
