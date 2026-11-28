package handler

import (
	"encoding/json"
	"fmt"
	"net/http"
	"reflect"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"
	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/permission/testsupport"
	"ragflow/internal/service"
)

// RC-174 and RC-175: the dataset-kind rule of the retrieval entries
// (forkprofile.Scope, dao.ErrForkMixedRetrieval) answers the dify route with
// a 400 and refuses a dialog or search-app save of a mixed set. The pins go
// through the handlers; the fork mode is process-wide, so none runs parallel.
//
// Shapes x paths (one pin per cell):
//
//	shape                | chat POST | chat PUT | chat PATCH | search PUT | dify POST
//	all fork             | saved     | saved    | saved      | saved      | TestDifyRetrievalForkDatasetIsServed
//	all upstream         | saved     | saved    | saved      | saved      | TestDifyRetrievalPlainDatasetTakesTheUpstreamPath
//	mixed                | refused   | refused  | refused    | refused    | TestDifyRetrievalRefusesAMixedSelectionWith400
//	empty                | saved     | saved    | saved      | saved      | TestDifyRetrieval_MissingArgs
//	unknown id (alone, or next to a fork id) | the access refusal on all four, not the kind refusal | TestDifyRetrieval_KBNotFound
//	inaccessible fork id (alone, or next to an upstream id) | search PUT: the access refusal, as an unknown id
//	untrimmed ids        | -         | -        | -          | stored trimmed | n/a
//	kb_ids not submitted | n/a       | saved    | saved      | saved      | n/a
//	mixed, fork mode off | saved     | -        | -          | saved      | (forkmode_off_test.go)

// mixedSaveDB is a database with user-1's tenant, a chat model, two
// fork-profile datasets (kb-fork-a, kb-fork-b) and two datasets without a
// profile (kb-up-a, kb-up-b), all parsed and on one embedding model, the chat
// chat-1 and the search app search-1, both without datasets, and user-2's
// private fork-profile dataset kb-foreign-fork. Fork mode is on.
func mixedSaveDB(t *testing.T) *gorm.DB {
	t.Helper()
	forkmodetest.On(t)
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{TranslateError: true})
	if err != nil {
		t.Fatalf("open sqlite: %v", err)
	}
	if err = db.AutoMigrate(&entity.Chat{}, &entity.Search{}, &entity.Tenant{}, &entity.UserTenant{}, &entity.Knowledgebase{},
		&entity.TenantModelProvider{}, &entity.TenantModelInstance{}, &entity.TenantModel{},
		&entity.ForkDatasetProfile{}); err != nil {
		t.Fatalf("migrate: %v", err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })

	status := string(entity.StatusValid)
	chatName := "chat-1"
	rows := []interface{}{
		&entity.Tenant{ID: "user-1", ParserIDs: "naive", Status: &status},
		&entity.UserTenant{ID: "owner-user-1", UserID: "user-1", TenantID: "user-1", Role: "owner", Status: &status,
			LLMID: "model-a", EmbdID: "embd-a", ASRID: "asr-a", Img2TxtID: "img2txt-a", RerankID: "rerank-a"},
		&entity.TenantModelProvider{ID: "provider-a", UserID: "user-1", TenantID: "user-1", ProviderName: "OpenAI"},
		&entity.TenantModelInstance{ID: "instance-a", ProviderID: "provider-a", InstanceName: "default", APIKey: "sk-test",
			Status: "active", Extra: "{}"},
		&entity.TenantModel{ID: "model-a", ProviderID: "provider-a", InstanceID: "instance-a", ModelName: "gpt-test",
			ModelType: int(entity.ModelTypeChat), Status: "active", Extra: "{}"},
		&entity.Chat{ID: "chat-1", TenantID: "user-1", Name: &chatName, LLMID: "model-a", LLMSetting: entity.JSONMap{},
			PromptType: "simple", PromptConfig: entity.JSONMap{"system": "sys"}, KBIDs: entity.JSONSlice{}, Status: &status},
		&entity.Search{ID: "search-1", TenantID: "user-1", CreatedBy: "user-1", Name: "search-1",
			SearchConfig: entity.JSONMap{}, Status: &status},
	}
	for _, id := range []string{"kb-fork-a", "kb-fork-b", "kb-up-a", "kb-up-b"} {
		rows = append(rows, &entity.Knowledgebase{ID: id, TenantID: "user-1", CreatedBy: "user-1", Name: id, EmbdID: "embd-a",
			ChunkNum: 1, Permission: string(entity.TenantPermissionMe), Status: &status})
	}
	rows = append(rows, &entity.Tenant{ID: "user-2", Status: &status},
		&entity.UserTenant{ID: "owner-user-2", UserID: "user-2", TenantID: "user-2", Role: "owner", Status: &status},
		&entity.Knowledgebase{ID: "kb-foreign-fork", TenantID: "user-2", CreatedBy: "user-2", Name: "kb-foreign-fork",
			EmbdID: "embd-a", ChunkNum: 1, Permission: string(entity.TenantPermissionMe), Status: &status})
	for _, id := range []string{"kb-fork-a", "kb-fork-b", "kb-foreign-fork"} {
		rows = append(rows, &entity.ForkDatasetProfile{KbID: id, Profile: entity.ForkProfileV1, ParserConfig: entity.JSONMap{}})
	}
	for _, row := range rows {
		if err = db.Create(row).Error; err != nil {
			t.Fatalf("seed %T: %v", row, err)
		}
	}
	if err = testsupport.PrepareEnterprisePermissionFixture(db, "user-1", "user-1"); err != nil {
		t.Fatalf("permission fixture: %v", err)
	}
	return db
}

// saveEnvelope decodes a save's answer.
func saveEnvelope(t *testing.T, body []byte) (float64, string, map[string]interface{}) {
	t.Helper()
	var resp map[string]interface{}
	if err := json.Unmarshal(body, &resp); err != nil {
		t.Fatalf("body %s: %v", body, err)
	}
	code, _ := resp["code"].(float64)
	message, _ := resp["message"].(string)
	data, _ := resp["data"].(map[string]interface{})
	return code, message, data
}

// chatSave runs one dialog save through its handler and returns the answer's
// code and message and the saved dialog's id ("" when none is known).
func chatSave(t *testing.T, method, body string) (float64, string, string) {
	t.Helper()
	h := NewChatHandler(service.NewChatService(), service.NewUserService())
	path := "/api/v1/chats"
	if method != http.MethodPost {
		path += "/chat-1"
	}
	c, w := setupGinContextWithUser(method, path, body)
	switch method {
	case http.MethodPost:
		h.Create(c)
	case http.MethodPut:
		c.Params = []gin.Param{{Key: "chat_id", Value: "chat-1"}}
		h.UpdateChat(c)
	default:
		c.Params = []gin.Param{{Key: "chat_id", Value: "chat-1"}}
		h.PatchChat(c)
	}
	code, message, data := saveEnvelope(t, w.Body.Bytes())
	id, _ := data["id"].(string)
	return code, message, id
}

// searchSave runs one search-app save through its handler.
func searchSave(t *testing.T, body string) (float64, string) {
	t.Helper()
	h := NewSearchHandler(service.NewSearchService(), service.NewUserService())
	c, w := setupGinContextWithUser(http.MethodPut, "/api/v1/searches/search-1", body)
	c.Params = []gin.Param{{Key: "search_id", Value: "search-1"}}
	h.UpdateSearch(c)
	code, message, _ := saveEnvelope(t, w.Body.Bytes())
	return code, message
}

// storedChatKBs are the dialog's stored dataset ids.
func storedChatKBs(t *testing.T, db *gorm.DB, id string) []string {
	t.Helper()
	var chat entity.Chat
	if err := db.Take(&chat, "id = ?", id).Error; err != nil {
		t.Fatalf("chat %s: %v", id, err)
	}
	ids := []string{}
	for _, raw := range chat.KBIDs {
		ids = append(ids, raw.(string))
	}
	return ids
}

// storedSearchKBs are the search app's stored dataset ids; nil when the
// config has no kb_ids.
func storedSearchKBs(t *testing.T, db *gorm.DB) []string {
	t.Helper()
	var search entity.Search
	if err := db.Take(&search, "id = ?", "search-1").Error; err != nil {
		t.Fatalf("search-1: %v", err)
	}
	raw, ok := search.SearchConfig["kb_ids"].([]interface{})
	if !ok {
		return nil
	}
	ids := []string{}
	for _, item := range raw {
		ids = append(ids, item.(string))
	}
	return ids
}

func jsonIDs(ids []string) string {
	text, _ := json.Marshal(ids)
	return string(text)
}

// The kinds a save admits and the mixed sets it refuses, on every dialog
// writer (POST, PUT, PATCH) under both body names.
func TestChatSaveDatasetKinds(t *testing.T) {
	mixedRefusal := dao.ErrForkMixedRetrieval.Error()
	shapes := []struct {
		name    string
		ids     []string
		refused bool
	}{
		{"all fork", []string{"kb-fork-a", "kb-fork-b"}, false},
		{"one fork", []string{"kb-fork-a"}, false},
		{"all upstream", []string{"kb-up-a", "kb-up-b"}, false},
		{"empty", []string{}, false},
		{"mixed", []string{"kb-fork-a", "kb-up-a"}, true},
		{"mixed, upstream first", []string{"kb-up-b", "kb-fork-b", "kb-fork-a"}, true},
	}
	for _, method := range []string{http.MethodPost, http.MethodPut, http.MethodPatch} {
		for _, field := range []string{"dataset_ids", "kb_ids"} {
			for _, shape := range shapes {
				t.Run(method+" "+field+" "+shape.name, func(t *testing.T) {
					db := mixedSaveDB(t)
					if method != http.MethodPost {
						// The stored set a refused update must leave alone.
						if err := db.Model(&entity.Chat{}).Where("id = ?", "chat-1").
							Update("kb_ids", entity.JSONSlice{"kb-up-b"}).Error; err != nil {
							t.Fatal(err)
						}
					}
					code, message, id := chatSave(t, method, `{"name": "kinds", "`+field+`": `+jsonIDs(shape.ids)+`}`)
					if shape.refused {
						if code != float64(common.CodeDataError) || message != mixedRefusal {
							t.Fatalf("code %v message %q, want the mixed refusal", code, message)
						}
						if method == http.MethodPost {
							var n int64
							if err := db.Model(&entity.Chat{}).Count(&n).Error; err != nil || n != 1 {
								t.Errorf("a refused create left %d dialog(s) (%v), want the seeded one", n, err)
							}
						} else if got := storedChatKBs(t, db, "chat-1"); !reflect.DeepEqual(got, []string{"kb-up-b"}) {
							t.Errorf("a refused update stored %v", got)
						}
						return
					}
					if code != float64(common.CodeSuccess) {
						t.Fatalf("code %v message %q, want the save", code, message)
					}
					if method != http.MethodPost {
						id = "chat-1"
					}
					if got := storedChatKBs(t, db, id); !reflect.DeepEqual(got, shape.ids) {
						t.Errorf("stored %v, want %v", got, shape.ids)
					}
				})
			}
		}
	}
}

// An id without a dataset keeps its own refusal on every dialog writer, alone
// and next to a fork dataset: the kind rule runs after the access checks.
func TestChatSaveUnknownDatasetIsNotAKindRefusal(t *testing.T) {
	for _, method := range []string{http.MethodPost, http.MethodPut, http.MethodPatch} {
		for _, ids := range [][]string{{"kb-absent"}, {"kb-fork-a", "kb-absent"}} {
			t.Run(method+" "+jsonIDs(ids), func(t *testing.T) {
				db := mixedSaveDB(t)
				code, message, _ := chatSave(t, method, `{"name": "kinds", "dataset_ids": `+jsonIDs(ids)+`}`)
				if code == float64(common.CodeSuccess) || message == dao.ErrForkMixedRetrieval.Error() || message == "" {
					t.Fatalf("code %v message %q, want the unknown dataset's own refusal", code, message)
				}
				var n int64
				if err := db.Model(&entity.Chat{}).Count(&n).Error; err != nil || n != 1 {
					t.Errorf("%d dialog(s) (%v), want the seeded one", n, err)
				}
				if got := storedChatKBs(t, db, "chat-1"); len(got) != 0 {
					t.Errorf("stored %v", got)
				}
			})
		}
	}
}

// A dialog update that submits no dataset ids is not classified: a dialog
// stored with a mixed set stays editable, and keeps the set.
func TestChatUpdateWithoutDatasetIDsKeepsAStoredMixedSet(t *testing.T) {
	for _, method := range []string{http.MethodPut, http.MethodPatch} {
		t.Run(method, func(t *testing.T) {
			db := mixedSaveDB(t)
			mixed := entity.JSONSlice{"kb-fork-a", "kb-up-a"}
			if err := db.Model(&entity.Chat{}).Where("id = ?", "chat-1").Update("kb_ids", mixed).Error; err != nil {
				t.Fatal(err)
			}
			code, message, _ := chatSave(t, method, `{"name": "renamed"}`)
			if code != float64(common.CodeSuccess) {
				t.Fatalf("code %v message %q, want the save", code, message)
			}
			if got := storedChatKBs(t, db, "chat-1"); !reflect.DeepEqual(got, []string{"kb-fork-a", "kb-up-a"}) {
				t.Errorf("stored %v", got)
			}
		})
	}
}

// The search app's writer: the kinds it admits, the mixed sets it refuses,
// and a save without kb_ids, which is not checked. A dataset the caller
// cannot use is refused before the set is classified, with the answer of an
// id without a dataset: the kind refusal tells nothing about it.
func TestSearchSaveDatasetKinds(t *testing.T) {
	const saved, mixed, access = 0, 1, 2
	shapes := []struct {
		name string
		ids  []string
		want int
	}{
		{"all fork", []string{"kb-fork-a", "kb-fork-b"}, saved},
		{"all upstream", []string{"kb-up-a", "kb-up-b"}, saved},
		{"empty", []string{}, saved},
		{"mixed", []string{"kb-fork-a", "kb-up-a"}, mixed},
		{"mixed, upstream first", []string{"kb-up-b", "kb-fork-b"}, mixed},
		{"unknown id", []string{"kb-absent"}, access},
		{"fork and unknown id", []string{"kb-fork-a", "kb-absent"}, access},
		{"inaccessible fork", []string{"kb-foreign-fork"}, access},
		{"upstream and inaccessible fork", []string{"kb-up-a", "kb-foreign-fork"}, access},
	}
	accessAnswers := map[string]bool{}
	for _, shape := range shapes {
		t.Run(shape.name, func(t *testing.T) {
			db := mixedSaveDB(t)
			stored := entity.JSONMap{"kb_ids": []interface{}{"kb-up-b"}, "summary": true}
			if err := db.Model(&entity.Search{}).Where("id = ?", "search-1").Update("search_config", stored).Error; err != nil {
				t.Fatal(err)
			}
			code, message := searchSave(t, `{"name": "renamed", "search_config": {"kb_ids": `+jsonIDs(shape.ids)+`}}`)
			var search entity.Search
			if err := db.Take(&search, "id = ?", "search-1").Error; err != nil {
				t.Fatal(err)
			}
			if shape.want != saved {
				if shape.want == mixed && (code != float64(common.CodeDataError) || message != dao.ErrForkMixedRetrieval.Error()) {
					t.Fatalf("code %v message %q, want the mixed refusal", code, message)
				}
				if shape.want == access {
					if code == float64(common.CodeSuccess) || message == "" || message == dao.ErrForkMixedRetrieval.Error() {
						t.Fatalf("code %v message %q, want the access refusal", code, message)
					}
					accessAnswers[fmt.Sprintf("%v %s", code, message)] = true
				}
				if got := storedSearchKBs(t, db); !reflect.DeepEqual(got, []string{"kb-up-b"}) || search.Name != "search-1" {
					t.Errorf("a refused save stored kb_ids %v, name %q", got, search.Name)
				}
				return
			}
			if code != float64(common.CodeSuccess) {
				t.Fatalf("code %v message %q, want the save", code, message)
			}
			if got := storedSearchKBs(t, db); !reflect.DeepEqual(got, shape.ids) || search.Name != "renamed" {
				t.Errorf("stored kb_ids %v, name %q; want %v", got, search.Name, shape.ids)
			}
		})
	}

	// An unknown and an inaccessible dataset are one answer.
	if len(accessAnswers) != 1 {
		t.Errorf("access refusals %v, want one answer", accessAnswers)
	}

	// The ids are stored as the question path reads them: an untrimmed id
	// would fail the ask route's exact-id access lookup.
	t.Run("untrimmed ids are stored trimmed", func(t *testing.T) {
		db := mixedSaveDB(t)
		code, message := searchSave(t, `{"name": "renamed", "search_config": {"kb_ids": ["  kb-up-a ", "", "kb-up-b"]}}`)
		if code != float64(common.CodeSuccess) {
			t.Fatalf("code %v message %q, want the save", code, message)
		}
		if got := storedSearchKBs(t, db); !reflect.DeepEqual(got, []string{"kb-up-a", "kb-up-b"}) {
			t.Errorf("stored %q", got)
		}
	})

	// A checker error that is not a permission decision (the dataset's tenant
	// has no active owner) answers a safe message: no tenant id, no checker text.
	t.Run("ownerless tenant's dataset answers no checker text", func(t *testing.T) {
		db := mixedSaveDB(t)
		status := "1"
		if err := db.Create(&entity.Tenant{ID: "tenant-ownerless", Status: &status}).Error; err != nil {
			t.Fatal(err)
		}
		if err := db.Create(&entity.UserTenant{ID: "member-user-1", UserID: "user-1", TenantID: "tenant-ownerless",
			Role: "normal", Status: &status}).Error; err != nil {
			t.Fatal(err)
		}
		if err := db.Create(&entity.Knowledgebase{ID: "kb-ownerless", TenantID: "tenant-ownerless", CreatedBy: "user-9",
			Name: "kb-ownerless", EmbdID: "embd-a", ChunkNum: 1, Permission: string(entity.TenantPermissionTeam),
			Status: &status}).Error; err != nil {
			t.Fatal(err)
		}
		code, message := searchSave(t, `{"name": "renamed", "search_config": {"kb_ids": ["kb-ownerless"]}}`)
		if code == float64(common.CodeSuccess) {
			t.Fatalf("code %v message %q, want a refusal", code, message)
		}
		if strings.Contains(message, "tenant-ownerless") || strings.Contains(message, "owner") {
			t.Fatalf("message %q leaks the checker's text", message)
		}
		if got := storedSearchKBs(t, db); len(got) != 0 {
			t.Errorf("a refused save stored kb_ids %v", got)
		}
	})

	t.Run("kb_ids not submitted", func(t *testing.T) {
		db := mixedSaveDB(t)
		stored := entity.JSONMap{"kb_ids": []interface{}{"kb-fork-a", "kb-up-a", "kb-foreign-fork", "kb-absent"}}
		if err := db.Model(&entity.Search{}).Where("id = ?", "search-1").Update("search_config", stored).Error; err != nil {
			t.Fatal(err)
		}
		code, message := searchSave(t, `{"name": "renamed", "search_config": {"summary": true}}`)
		if code != float64(common.CodeSuccess) {
			t.Fatalf("code %v message %q, want the save", code, message)
		}
		if got := storedSearchKBs(t, db); !reflect.DeepEqual(got, []string{"kb-fork-a", "kb-up-a", "kb-foreign-fork", "kb-absent"}) {
			t.Errorf("stored %v", got)
		}
	})
}

// Off fork mode no dataset carries a profile: the saves classify nothing and
// run no fork-table statement.
func TestSavesOffForkModeDoNotClassify(t *testing.T) {
	db := mixedSaveDB(t)
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
	code, message, id := chatSave(t, http.MethodPost, `{"name": "kinds", "dataset_ids": ["kb-fork-a", "kb-up-a"]}`)
	if code != float64(common.CodeSuccess) {
		t.Fatalf("chat: code %v message %q, want the save", code, message)
	}
	if got := storedChatKBs(t, db, id); !reflect.DeepEqual(got, []string{"kb-fork-a", "kb-up-a"}) {
		t.Errorf("chat stored %v", got)
	}
	if code, message := searchSave(t, `{"name": "renamed", "search_config": {"kb_ids": ["kb-fork-a", "kb-up-a"]}}`); code != float64(common.CodeSuccess) {
		t.Fatalf("search: code %v message %q, want the save", code, message)
	}
	if got := storedSearchKBs(t, db); !reflect.DeepEqual(got, []string{"kb-fork-a", "kb-up-a"}) {
		t.Errorf("search stored %v", got)
	}
}

// RC-174: the dify route refuses a mixed classification by name with a 400,
// before the embedding model, Go retrieval or the fork route is reached.
func TestDifyRetrievalRefusesAMixedSelectionWith400(t *testing.T) {
	fork := &difyForkRetrieval{}
	h, classified := forkDifyHandler(t, fork)
	h.forkScope = forkScopeOf(dao.ForkMixed, classified)
	status, resp := difyPost(t, h, `{"knowledge_id": "kb1", "query": "q", "retrieval_setting": {"top_k": 5}}`)
	if status != http.StatusBadRequest || resp["code"] != float64(common.CodeDataError) ||
		resp["message"] != dao.ErrForkMixedRetrieval.Error() {
		t.Errorf("status %d body %v, want 400 with the mixed refusal", status, resp)
	}
	if len(fork.reqs) != 0 || len(*classified) != 1 {
		t.Errorf("fork requests %d, classified %v", len(fork.reqs), *classified)
	}
}
