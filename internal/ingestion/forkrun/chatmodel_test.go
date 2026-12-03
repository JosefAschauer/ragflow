package forkrun

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"reflect"
	"regexp"
	"strings"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/visioncanonical"

	"gorm.io/gorm"
)

// chatCases is the fork-side oracle of the chat model resolution: each case's
// rows and reference, and what the vendored resolve_model_config(tenant, CHAT,
// llm_id) returned for them, produced in the lab image by
// vision_sidecar/harness/gen_chat_resolution.py.
const chatCases = "../../../vision_sidecar/testdata/chat_resolution_cases.json"

// image2TextCases is the same oracle for the enrichment lane's model: what the
// vendored get_model_config_by_id(tenant, IMAGE2TEXT, id) returned (the same
// generator with the argument image2text).
const image2TextCases = "../../../vision_sidecar/testdata/image2text_resolution_cases.json"

// imageDefaultCases is the oracle for the tenant's image default: what the vendored
// get_tenant_default_model_by_type(tenant, VISION) returned for the tenant's
// tenant_img2txt_id (tenant_model_id) and img2txt_id (ref) (the same generator with
// the argument image_default; T1 design 4.3).
const imageDefaultCases = "../../../vision_sidecar/testdata/image_default_resolution_cases.json"

type chatCase struct {
	Name      string `json:"name"`
	Tenant    string `json:"tenant"`
	Ref       string `json:"ref"`
	Catalog   map[string]map[string]int
	Rows      chatRowSet     `json:"rows"`
	Fork      map[string]any `json:"fork"`
	ForkError string         `json:"fork_error"`
	// ForkPayload marks a config the fork resolved with an api_key_payload.
	ForkPayload bool `json:"fork_payload"`
	// TenantModelID is the tenant's tenant_img2txt_id (image_default cases only).
	TenantModelID *string `json:"tenant_model_id"`
}

type chatRowSet struct {
	Providers []entity.TenantModelProvider `json:"providers"`
	Instances []entity.TenantModelInstance `json:"instances"`
	Models    []entity.TenantModel         `json:"models"`
	// UserTenants and Tenants are the membership rows of the fork's
	// get_joined_tenants_by_user_id (P-PARSERS T2 U11, pins R2, R4).
	UserTenants []entity.UserTenant `json:"user_tenants"`
	Tenants     []entity.Tenant     `json:"tenants"`
}

func loadChatCases(t *testing.T) []chatCase {
	t.Helper()
	return loadResolutionCases(t, chatCases, 50)
}

func loadResolutionCases(t *testing.T, path string, least int) []chatCase {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var cases []chatCase
	if err := json.Unmarshal(raw, &cases); err != nil || len(cases) < least {
		t.Fatalf("fixture %s: %d cases, %v", path, len(cases), err)
	}
	return cases
}

// caseInsensitiveProviders rebuilds tenant_model_provider with a case-insensitive
// provider_name, as the production MySQL column compares (its default collation is
// case-insensitive); SQLite compares bytes. A reference may then spell the provider
// in another case than the stored row, as in the fork.
func caseInsensitiveProviders(t *testing.T, db *gorm.DB) {
	t.Helper()
	var ddl string
	must(t, db.Raw("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'tenant_model_provider'").Scan(&ddl).Error)
	rebuilt := regexp.MustCompile("(`?provider_name`? +[a-z]+(\\([0-9]+\\))?)").ReplaceAllString(ddl, "$1 COLLATE NOCASE")
	if rebuilt == ddl {
		t.Fatalf("provider_name column not found in %s", ddl)
	}
	must(t, db.Exec("DROP TABLE tenant_model_provider").Error)
	must(t, db.Exec(rebuilt).Error)
}

// catalogOf is the fixture's catalog in the shape of llm_factories.json, loaded
// by the production parser, so the fixture's lookups go through FactoryCatalog.
func catalogOf(t *testing.T, catalog map[string]map[string]int) *FactoryCatalog {
	t.Helper()
	type model struct {
		Name      string `json:"llm_name"`
		MaxTokens int    `json:"max_tokens"`
	}
	type factory struct {
		Name string  `json:"name"`
		LLM  []model `json:"llm"`
	}
	infos := []factory{{Name: "Placeholder"}}
	for name, models := range catalog {
		entry := factory{Name: name}
		for modelName, tokens := range models {
			entry.LLM = append(entry.LLM, model{modelName, tokens})
		}
		infos = append(infos, entry)
	}
	raw, err := json.Marshal(map[string]any{"factory_llm_infos": infos})
	must(t, err)
	parsed, err := parseFactoryCatalog(raw)
	must(t, err)
	return parsed
}

func seedChat(t *testing.T, c chatCase) *ChatModelResolver {
	t.Helper()
	db := modelDB(t)
	caseInsensitiveProviders(t, db)
	for i := range c.Rows.Providers {
		// The migrated shape: a provider belongs to its tenant's owner
		// (user_id backfilled from tenant_id; dao.TenantProviderByName).
		if c.Rows.Providers[i].UserID == "" {
			c.Rows.Providers[i].UserID = c.Rows.Providers[i].TenantID
		}
		must(t, db.Create(&c.Rows.Providers[i]).Error)
	}
	for i := range c.Rows.Instances {
		must(t, db.Create(&c.Rows.Instances[i]).Error)
	}
	for i := range c.Rows.Models {
		must(t, db.Create(&c.Rows.Models[i]).Error)
	}
	for i := range c.Rows.UserTenants {
		must(t, db.Create(&c.Rows.UserTenants[i]).Error)
	}
	for i := range c.Rows.Tenants {
		must(t, db.Create(&c.Rows.Tenants[i]).Error)
	}
	return &ChatModelResolver{DB: db, CatalogMaxTokens: catalogOf(t, c.Catalog).MaxTokens}
}

func must(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}

// TestChatModelResolverMatchesTheFork pins finding 51: for every row set the
// fork resolves, Go's config has the same model name (the LLM cache key binds
// it), factory, endpoint, limits, runtime name, profile and is_tools; where the
// fork raises, Go refuses.
func TestChatModelResolverMatchesTheFork(t *testing.T) {
	resolved, refused := matchTheFork(t, loadChatCases(t), visioncanonical.ChatModelType,
		func(r *ChatModelResolver, tenant, ref string) (visioncanonical.ChatModelConfig, error) {
			return r.ChatConfig(context.Background(), tenant, ref)
		})
	if resolved < 25 || refused < 10 {
		t.Fatalf("the fixture covers %d resolutions and %d refusals", resolved, refused)
	}
}

// TestImage2TextConfigMatchesTheFork pins P37 against the fork: for every row set
// get_model_config_by_id(tenant, IMAGE2TEXT, id) resolves, Go's lane config has
// the same fields with model_type image2text; where the fork raises (a chat-only,
// vision_retrieval-only or embedding-only row, a disabled or unsupported row,
// another tenant's provider, an unknown id), Go refuses.
func TestImage2TextConfigMatchesTheFork(t *testing.T) {
	resolved, refused := matchTheFork(t, loadResolutionCases(t, image2TextCases, 20), visioncanonical.VLMModelType,
		func(r *ChatModelResolver, tenant, ref string) (visioncanonical.ChatModelConfig, error) {
			return r.Image2TextConfig(context.Background(), tenant, ref)
		})
	if resolved < 10 || refused < 10 {
		t.Fatalf("the fixture covers %d resolutions and %d refusals", resolved, refused)
	}
}

// matchTheFork resolves every case with resolve and compares it with the fork's
// fields; it returns the counts of resolved and refused cases.
func matchTheFork(t *testing.T, cases []chatCase, modelType string,
	resolve func(*ChatModelResolver, string, string) (visioncanonical.ChatModelConfig, error)) (resolved, refused int) {
	t.Helper()
	for _, c := range cases {
		resolver := seedChat(t, c)
		got, err := resolve(resolver, c.Tenant, c.Ref)
		if c.Fork == nil {
			refused++
			if err == nil {
				t.Errorf("%s: Go resolved %+v where the fork raised %s", c.Name, got, c.ForkError)
			}
			if modelType == visioncanonical.VLMModelType && !errors.Is(err, ErrVLMModelRefused) {
				t.Errorf("%s: the lane's refusal %v is no ErrVLMModelRefused", c.Name, err)
			}
			continue
		}
		resolved++
		if err != nil {
			t.Errorf("%s: Go refused (%v) where the fork resolved %v", c.Name, err, c.Fork)
			continue
		}
		compareForkFields(t, c, got, modelType)
	}
	return resolved, refused
}

// compareForkFields compares a config Go resolved with the fork's fields: every
// field the fork set, ref, model type, no mode, and no credential or id.
func compareForkFields(t *testing.T, c chatCase, got visioncanonical.ChatModelConfig, modelType string) {
	t.Helper()
	wire, _ := json.Marshal(got)
	var gotFields map[string]any
	_ = json.Unmarshal(wire, &gotFields)
	for key, want := range c.Fork {
		have, present := gotFields[key]
		if want == nil {
			// null and absent are the same to the fork's .get().
			if present && have != nil {
				t.Errorf("%s: %s = %v, fork has null", c.Name, key, have)
			}
			continue
		}
		if !reflect.DeepEqual(have, want) {
			t.Errorf("%s: %s = %v, fork has %v", c.Name, key, have, want)
		}
	}
	if got.Ref != c.Ref || got.ModelType != modelType || got.Mode != "" {
		t.Errorf("%s: ref %q type %q mode %q", c.Name, got.Ref, got.ModelType, got.Mode)
	}
	for _, banned := range []string{"id", "api_key", "api_key_payload"} {
		if _, present := gotFields[banned]; present {
			t.Errorf("%s: the config carries %s", c.Name, banned)
		}
	}
}

// TestImageDefaultConfigMatchesTheFork pins D2 of the T1 design against the fork
// (pins R1 to R8f, R8b, R10 to R12): where the fork resolves the tenant's VISION
// default Go's config has the same fields with model_type vision and the name as
// ref; where the fork raises, Go answers ErrImageModelUnresolvable; where the fork
// resolves a key payload, Go refuses by name (ErrChatKeyPayload) and never answers
// unresolvable.
func TestImageDefaultConfigMatchesTheFork(t *testing.T) {
	cases := loadResolutionCases(t, imageDefaultCases, 40)
	resolved, unresolvable, refused := 0, 0, 0
	for _, c := range cases {
		got, err := seedChat(t, c).ImageDefaultConfig(context.Background(), c.Tenant, c.TenantModelID, c.Ref)
		switch {
		case c.Fork == nil:
			unresolvable++
			if !errors.Is(err, ErrImageModelUnresolvable) || isStoreFailure(err) {
				t.Errorf("%s: %+v, err = %v; the fork raised %s, want ErrImageModelUnresolvable", c.Name, got, err, c.ForkError)
			}
		case c.ForkPayload:
			refused++
			if !errors.Is(err, ErrChatKeyPayload) || errors.Is(err, ErrImageModelUnresolvable) {
				t.Errorf("%s: %+v, err = %v; want the refusal by name ErrChatKeyPayload", c.Name, got, err)
			}
		default:
			resolved++
			if err != nil {
				t.Errorf("%s: Go answered %v where the fork resolved %v", c.Name, err, c.Fork)
				continue
			}
			compareForkFields(t, c, got, visioncanonical.ImageModelType)
		}
	}
	if resolved < 20 || unresolvable < 15 || refused < 3 {
		t.Fatalf("the fixture covers %d resolutions, %d unresolvable defaults and %d refusals", resolved, unresolvable, refused)
	}
}

// TestImageDefaultConfigStoreErrorsAreNotUnresolvable pins R9: a failed read of
// the tenant_model, provider or instance table (the table is gone), on the id
// step and on the name step, is a store error, never ErrImageModelUnresolvable
// and never a refusal by name.
func TestImageDefaultConfigStoreErrorsAreNotUnresolvable(t *testing.T) {
	byName := map[string]chatCase{}
	for _, c := range loadResolutionCases(t, imageDefaultCases, 40) {
		byName[c.Name] = c
	}
	for _, name := range []string{"R2 by id: vision bit", "R3 composite name, defaults"} {
		base, ok := byName[name]
		if !ok {
			t.Fatalf("no case %q", name)
		}
		for _, table := range []string{"tenant_model", "tenant_model_provider", "tenant_model_instance"} {
			resolver := seedChat(t, base)
			must(t, resolver.DB.Exec("DROP TABLE "+table).Error)
			_, err := resolver.ImageDefaultConfig(context.Background(), base.Tenant, base.TenantModelID, base.Ref)
			if err == nil || errors.Is(err, ErrImageModelUnresolvable) || errors.Is(err, ErrChatKeyPayload) || !isStoreFailure(err) {
				t.Errorf("%s, %s dropped: err = %v, want a store error", name, table, err)
			}
		}
	}
}

// TestImage2TextConfigStoreErrorsAreNotRefusals pins review r1 F2: a failed
// read of the tenant_model, provider or instance table (here: the table is
// gone) is an error that does not wrap ErrVLMModelRefused, so the enrichment
// row retries it instead of ending the lane; the chat model's text is the
// read's own.
func TestImage2TextConfigStoreErrorsAreNotRefusals(t *testing.T) {
	var base chatCase
	for _, c := range loadResolutionCases(t, image2TextCases, 20) {
		if c.Name == "tcm shape: image2text bit, defaults" {
			base = c
		}
	}
	for _, table := range []string{"tenant_model", "tenant_model_provider", "tenant_model_instance"} {
		resolver := seedChat(t, base)
		must(t, resolver.DB.Exec("DROP TABLE "+table).Error)
		_, err := resolver.Image2TextConfig(context.Background(), base.Tenant, base.Ref)
		if err == nil || errors.Is(err, ErrVLMModelRefused) || !strings.Contains(err.Error(), "no such table") || !isStoreFailure(err) {
			t.Errorf("%s dropped: err = %v, want a store error that is no model refusal (code review r1 F2: waits on the store)", table, err)
		}
	}
}

// TestImage2TextConfigP37 names P37's cells on TCM-shaped rows: the dataset's
// 32-hex tenant_model id with the image2text bit resolves to the vlm_model_config
// shape (ref verbatim, model_type image2text, no mode: the caller applies it);
// a chat-only or vision_retrieval-only row, a disabled or unsupported row,
// another tenant's provider, an unknown id, an api_key_payload key and an empty
// id are refused.
func TestImage2TextConfigP37(t *testing.T) {
	const id = "62812a38b00c11f1b27127838a5dd4f4"
	var base chatCase
	for _, c := range loadResolutionCases(t, image2TextCases, 20) {
		if c.Name == "tcm shape: image2text bit, defaults" {
			base = c
		}
	}
	if base.Ref != id || base.Rows.Models[0].ModelType != imageToTextBit {
		t.Fatalf("no TCM-shaped base case: %+v", base)
	}
	got, err := seedChat(t, base).Image2TextConfig(context.Background(), base.Tenant, id)
	want := visioncanonical.ChatModelConfig{Ref: id, LLMFactory: "OpenAI-API-Compatible", LLMName: "vlm-x",
		ModelType: visioncanonical.VLMModelType, APIBase: "https://api.cloud.example/v1", MaxTokens: defaultChatMaxTokens,
		RuntimeModelName: got.RuntimeModelName}
	if err != nil || !reflect.DeepEqual(got, want) || got.RuntimeModelName == nil || *got.RuntimeModelName != "vlm-x" {
		t.Fatalf("TCM-shaped id = %+v, %v", got, err)
	}
	cases := map[string]struct {
		c    chatCase
		ref  string
		want error
	}{
		"chat-only bit":             {chatRows(base, func(c *chatCase) { c.Rows.Models[0].ModelType = chatBit }), id, nil},
		"vision_retrieval-only bit": {chatRows(base, func(c *chatCase) { c.Rows.Models[0].ModelType = 128 }), id, nil},
		"inactive":                  {chatRows(base, func(c *chatCase) { c.Rows.Models[0].Status = "inactive" }), id, nil},
		"unsupported":               {chatRows(base, func(c *chatCase) { c.Rows.Models[0].Status = "unsupported" }), id, nil},
		"provider of another tenant": {chatRows(base, func(c *chatCase) {
			c.Rows.Providers = c.Rows.Providers[:1]
			c.Rows.Providers[0].TenantID = "t2"
		}), id, ErrChatForeignProvider},
		"unknown id":      {base, "0123456789abcdef0123456789abcdef", ErrVLMLegacyModel},
		"api_key_payload": {chatRows(base, func(c *chatCase) { c.Rows.Instances[0].APIKey = `{"region":"x"}` }), id, ErrChatKeyPayload},
		"empty id":        {base, " ", nil},
	}
	for name, tc := range cases {
		got, err := seedChat(t, tc.c).Image2TextConfig(context.Background(), tc.c.Tenant, tc.ref)
		if err == nil || (tc.want != nil && !errors.Is(err, tc.want)) || !errors.Is(err, ErrVLMModelRefused) {
			t.Errorf("%s: %+v, err = %v, want a model refusal %v", name, got, err, tc.want)
		}
	}
	// A missing provider or instance row is a refusal the rows decide, too.
	for name, c := range map[string]chatCase{
		"provider row missing": chatRows(base, func(c *chatCase) { c.Rows.Models[0].ProviderID = "gone" }),
		"instance row missing": chatRows(base, func(c *chatCase) { c.Rows.Models[0].InstanceID = "gone" }),
	} {
		if _, err := seedChat(t, c).Image2TextConfig(context.Background(), c.Tenant, id); !errors.Is(err, ErrVLMModelRefused) {
			t.Errorf("%s: err = %v, want ErrVLMModelRefused", name, err)
		}
	}
	// Both capability bits resolve as the lane's model; the chat model by id still
	// refuses an image2text-only row (ChatConfig keeps the chat bit).
	both := chatRows(base, func(c *chatCase) { c.Rows.Models[0].ModelType = chatBit | imageToTextBit })
	if got, err := seedChat(t, both).Image2TextConfig(context.Background(), both.Tenant, id); err != nil || got.ModelType != visioncanonical.VLMModelType {
		t.Errorf("chat and image2text bits = %+v, %v", got, err)
	}
	if got, err := seedChat(t, base).ChatConfig(context.Background(), base.Tenant, id); err == nil {
		t.Errorf("ChatConfig resolved the image2text-only row by id: %+v", got)
	}
}

// chatRows returns a deep copy of c changed by mutate; the rows are never shared.
func chatRows(c chatCase, mutate func(*chatCase)) chatCase {
	raw, _ := json.Marshal(c.Rows)
	c.Rows = chatRowSet{}
	_ = json.Unmarshal(raw, &c.Rows)
	mutate(&c)
	return c
}

func baseChatCase(t *testing.T) chatCase {
	t.Helper()
	for _, c := range loadChatCases(t) {
		if c.Name == "provider path, defaults" {
			return c
		}
	}
	t.Fatal("no base case")
	return chatCase{}
}

// Where Go refuses on purpose although the fork resolves (the credential-free
// config cannot carry the value), and the named refusals of the legacy path.
func TestChatModelResolverRefusals(t *testing.T) {
	base := baseChatCase(t)
	byID := base
	byID.Ref = "m1"
	cases := map[string]struct {
		c    chatCase
		want error
	}{
		"api_key_payload":          {chatRows(base, func(c *chatCase) { c.Rows.Instances[0].APIKey = `{"api_key":"k","project":"p"}` }), ErrChatKeyPayload},
		"api_key_payload no key":   {chatRows(base, func(c *chatCase) { c.Rows.Instances[0].APIKey = `{"region":"x"}` }), ErrChatKeyPayload},
		"api_key_payload by id":    {chatRows(byID, func(c *chatCase) { c.Rows.Instances[0].APIKey = `{"region":"x"}` }), ErrChatKeyPayload},
		"bare name, no such id":    {chatRows(base, func(c *chatCase) { c.Ref = "gpt-x" }), ErrChatLegacyModel},
		"unknown provider":         {chatRows(base, func(c *chatCase) { c.Ref = "gpt-x@default@Other" }), ErrChatLegacyModel},
		"unknown instance":         {chatRows(base, func(c *chatCase) { c.Ref = "gpt-x@other@OpenAI-API-Compatible" }), ErrChatLegacyModel},
		"unknown model":            {chatRows(base, func(c *chatCase) { c.Ref = "nope@default@OpenAI-API-Compatible" }), ErrChatLegacyModel},
		"embedding-only model":     {chatRows(base, func(c *chatCase) { c.Rows.Models[0].ModelType = 2 }), ErrChatLegacyModel},
		"provider of other tenant": {chatRows(byID, func(c *chatCase) { c.Rows.Providers = c.Rows.Providers[:1]; c.Rows.Providers[0].TenantID = "t2" }), ErrChatForeignProvider},
		"max_tokens as string":     {chatRows(base, func(c *chatCase) { c.Rows.Models[0].Extra = `{"max_tokens":"4096"}` }), nil},
		"max_tokens fractional":    {chatRows(base, func(c *chatCase) { c.Rows.Models[0].Extra = `{"max_tokens":10.5}` }), nil},
		"max_tokens negative":      {chatRows(base, func(c *chatCase) { c.Rows.Models[0].Extra = `{"max_tokens":-5}` }), nil},
		"is_tools not a boolean":   {chatRows(base, func(c *chatCase) { c.Rows.Models[0].Extra = `{"is_tools":"yes"}` }), nil},
		"profile not a string":     {chatRows(base, func(c *chatCase) { c.Rows.Models[0].Extra = `{"profile":5}` }), nil},
		"base_url not a string":    {chatRows(base, func(c *chatCase) { c.Rows.Instances[0].Extra = `{"base_url":5}` }), nil},
		"model extra a list":       {chatRows(base, func(c *chatCase) { c.Rows.Models[0].Extra = `[1]` }), nil},
		"empty reference":          {chatRows(base, func(c *chatCase) { c.Ref = " " }), nil},
	}
	for name, tc := range cases {
		_, err := seedChat(t, tc.c).ChatConfig(context.Background(), tc.c.Tenant, tc.c.Ref)
		if err == nil || (tc.want != nil && !errors.Is(err, tc.want)) {
			t.Errorf("%s: err = %v, want %v", name, err, tc.want)
		}
	}
}

// The stored key is dropped, never refused: a cloud chat model has one, and the
// plain, JSON and is_tools-only forms resolve without it in the config.
func TestChatModelResolverDropsTheStoredKey(t *testing.T) {
	base := baseChatCase(t)
	for _, key := range []string{"", "sk-secret-value", `{"api_key":"sk-secret-value"}`, `{"api_key":"sk-secret-value","is_tools":true}`, `{}`} {
		c := chatRows(base, func(c *chatCase) { c.Rows.Instances[0].APIKey = key })
		got, err := seedChat(t, c).ChatConfig(context.Background(), c.Tenant, c.Ref)
		if err != nil {
			t.Errorf("key %q: %v", key, err)
			continue
		}
		if wire, _ := json.Marshal(got); strings.Contains(string(wire), "sk-secret-value") || strings.Contains(string(wire), "api_key") {
			t.Errorf("key %q reached the config: %s", key, wire)
		}
	}
}

// The chat to image2text fallback keeps the logical type chat, and a model that
// has both capabilities resolves by the chat bit first.
func TestChatModelResolverFallsBackToImageToText(t *testing.T) {
	base := baseChatCase(t)
	c := chatRows(base, func(c *chatCase) { c.Rows.Models[0].ModelType = imageToTextBit })
	got, err := seedChat(t, c).ChatConfig(context.Background(), c.Tenant, c.Ref)
	if err != nil || got.ModelType != "chat" || got.LLMName != "gpt-x" {
		t.Fatalf("image2text-only = %+v, %v", got, err)
	}
	// Only the chat type and the vision (image2text) bit qualify; the bit values are the fork's.
	if chatBit != 1 || imageToTextBit != 8 {
		t.Fatalf("capability bits chat=%d image2text=%d; the fork's ModelTypeBinary has CHAT=1 and VISION=8", chatBit, imageToTextBit)
	}
	for _, bit := range []int{2, 4, 16, 32, 64, 128, 256} {
		c := chatRows(base, func(c *chatCase) { c.Rows.Models[0].ModelType = bit })
		if _, err := seedChat(t, c).ChatConfig(context.Background(), c.Tenant, c.Ref); err == nil {
			t.Errorf("model type bit %d resolved as a chat model", bit)
		}
	}
}

// The catalog fallback is the fork's: the vendored llm_factories.json, looked up
// by the provider as the reference spells it (case-sensitive), 8192 when the
// model is not listed or lists no max_tokens, and a refusal for a listed 0.
func TestChatModelResolverCatalogFollowsTheReferenceSpelling(t *testing.T) {
	base := baseChatCase(t)
	catalog := catalogOf(t, map[string]map[string]int{"OpenAI-API-Compatible": {"gpt-x": 32000}, "openai-api-compatible": {"gpt-x": 64000}})
	cases := map[string]struct {
		ref  string
		want int
	}{
		"stored spelling":    {"gpt-x@default@OpenAI-API-Compatible", 32000},
		"reference spelling": {"gpt-x@default@openai-api-compatible", 64000},
		"unlisted spelling":  {"gpt-x@default@OPENAI-API-COMPATIBLE", 8192},
	}
	for name, c := range cases {
		seeded := chatRows(base, func(cc *chatCase) { cc.Ref = c.ref })
		resolver := seedChat(t, seeded)
		resolver.CatalogMaxTokens = catalog.MaxTokens
		got, err := resolver.ChatConfig(context.Background(), seeded.Tenant, seeded.Ref)
		if err != nil || got.MaxTokens != c.want || got.LLMFactory != "OpenAI-API-Compatible" {
			t.Errorf("%s: max_tokens %d factory %q (%v), want %d with the stored factory name", name, got.MaxTokens, got.LLMFactory, err, c.want)
		}
	}
	zero := catalogOf(t, map[string]map[string]int{"OpenAI-API-Compatible": {"gpt-x": 0}})
	resolver := seedChat(t, base)
	resolver.CatalogMaxTokens = zero.MaxTokens
	// The fork takes a listed 0 as is (_resolve_factory_max_tokens, no further default).
	if got, err := resolver.ChatConfig(context.Background(), base.Tenant, base.Ref); err != nil || got.MaxTokens != 0 {
		t.Fatalf("a catalog max_tokens of 0: %+v (%v), want 0 as the fork resolves it", got, err)
	}
	// A model with its own max_tokens never asks the catalog.
	own := chatRows(base, func(c *chatCase) { c.Rows.Models[0].Extra = `{"max_tokens":777}` })
	resolver = seedChat(t, own)
	resolver.CatalogMaxTokens = func(string, string) int { t.Error("the catalog was consulted"); return 1 }
	if got, err := resolver.ChatConfig(context.Background(), own.Tenant, own.Ref); err != nil || got.MaxTokens != 777 {
		t.Fatalf("own max_tokens = %+v, %v", got, err)
	}
}

// The catalog Go reads is the vendored file the fork loads, checked against the
// sidecar manifest; a changed file, a missing entry or a malformed catalog is
// refused.
func TestFactoryCatalogIsTheVendoredFile(t *testing.T) {
	const sidecarDir = "../../../vision_sidecar"
	manifest, err := os.ReadFile(sidecarDir + "/manifest.json")
	must(t, err)
	catalog, err := LoadFactoryCatalog(sidecarDir, manifest)
	must(t, err)
	// Entries read from the vendored file by an independent decode.
	var infos struct {
		Factories []struct {
			Name string `json:"name"`
			LLM  []struct {
				Name      string `json:"llm_name"`
				MaxTokens *int   `json:"max_tokens"`
			} `json:"llm"`
		} `json:"factory_llm_infos"`
	}
	raw, err := os.ReadFile(sidecarDir + "/vendor/conf/llm_factories.json")
	must(t, err)
	must(t, json.Unmarshal(raw, &infos))
	checked, unlisted := 0, 0
	for _, factory := range infos.Factories {
		for _, model := range factory.LLM {
			want := 8192
			if model.MaxTokens != nil {
				want = *model.MaxTokens
			}
			if got := catalog.MaxTokens(factory.Name, model.Name); got != want {
				t.Errorf("%s/%s = %d, want %d", factory.Name, model.Name, got, want)
			}
			checked++
			if model.MaxTokens == nil {
				unlisted++
			}
		}
	}
	if checked < 100 || unlisted == 0 {
		t.Fatalf("checked %d entries, %d without max_tokens", checked, unlisted)
	}
	if catalog.MaxTokens("NoSuchFactory", "m") != 8192 || catalog.MaxTokens(infos.Factories[0].Name, "no-such-model") != 8192 {
		t.Fatal("unlisted models must read 8192")
	}
	// Provenance: a catalog that differs from the manifest's record is refused.
	dir := t.TempDir()
	must(t, os.MkdirAll(dir+"/vendor/conf", 0o755))
	must(t, os.WriteFile(dir+"/vendor/conf/llm_factories.json", append(raw, ' '), 0o644))
	if _, err := LoadFactoryCatalog(dir, manifest); err == nil || !strings.Contains(err.Error(), "differs from the sidecar manifest") {
		t.Fatalf("changed catalog: err = %v", err)
	}
	must(t, os.WriteFile(dir+"/vendor/conf/llm_factories.json", raw, 0o644))
	if _, err := LoadFactoryCatalog(dir, manifest); err != nil {
		t.Fatalf("the same bytes elsewhere: %v", err)
	}
	// Each recorded value is checked on its own: the right bytes with a wrong size, and the right size with a wrong digest.
	var recorded struct {
		Files map[string]map[string]any `json:"files"`
	}
	must(t, json.Unmarshal(manifest, &recorded))
	entry := recorded.Files[factoryCatalogManifestKey]
	for field, wrong := range map[string]any{"bytes": entry["bytes"].(float64) + 1, "sha256": strings.Repeat("0", 64)} {
		changed := map[string]any{}
		for k, v := range entry {
			changed[k] = v
		}
		changed[field] = wrong
		doctored, err := json.Marshal(map[string]any{"files": map[string]any{factoryCatalogManifestKey: changed}})
		must(t, err)
		if _, err := LoadFactoryCatalog(dir, doctored); err == nil {
			t.Errorf("a manifest with a wrong %s was accepted", field)
		}
	}
	if _, err := LoadFactoryCatalog(dir, []byte(`{"files":{}}`)); err == nil {
		t.Fatal("a manifest without the catalog entry was accepted")
	}
	if _, err := LoadFactoryCatalog(t.TempDir(), manifest); err == nil {
		t.Fatal("a missing catalog file was accepted")
	}
	if _, err := LoadFactoryCatalog(dir, []byte(`not json`)); err == nil {
		t.Fatal("a malformed manifest was accepted")
	}
}

// First match wins, as in the fork's loop, with its default when that entry
// lists no max_tokens; a malformed max_tokens is refused at load.
func TestFactoryCatalogParse(t *testing.T) {
	catalog, err := parseFactoryCatalog([]byte(`{"factory_llm_infos":[
		{"name":"F","llm":[{"llm_name":"a","max_tokens":10},{"llm_name":"a","max_tokens":20},{"llm_name":"b"},{"llm_name":"b","max_tokens":30}]},
		{"name":"F","llm":[{"llm_name":"a","max_tokens":40},{"llm_name":"c","max_tokens":50}]}]}`))
	must(t, err)
	for model, want := range map[string]int{"a": 10, "b": 8192, "c": 50, "d": 8192} {
		if got := catalog.MaxTokens("F", model); got != want {
			t.Errorf("F/%s = %d, want %d", model, got, want)
		}
	}
	// A factory is listed with or without models.
	empty, err := parseFactoryCatalog([]byte(`{"factory_llm_infos":[{"name":"F","llm":[{"llm_name":"a"}]},{"name":"E","llm":[]}]}`))
	must(t, err)
	if !empty.HasFactory("F") || !empty.HasFactory("E") || empty.HasFactory("G") {
		t.Errorf("HasFactory: F=%v E=%v G=%v", empty.HasFactory("F"), empty.HasFactory("E"), empty.HasFactory("G"))
	}
	for _, bad := range []string{`{"factory_llm_infos":[]}`, `[]`, `{"factory_llm_infos":[{"name":"F","llm":[{"llm_name":"a","max_tokens":"7"}]}]}`,
		`{"factory_llm_infos":[{"name":"F","llm":[{"llm_name":"a","max_tokens":1.5}]}]}`, `{"factory_llm_infos":[{"name":"F","llm":[{"llm_name":"a","max_tokens":-1}]}]}`} {
		if _, err := parseFactoryCatalog([]byte(bad)); err == nil {
			t.Errorf("%s: admitted", bad)
		}
	}
}

// TestJoinedTenantReadErrorIsAStoreError pins P-PARSERS T2 U11 pin R5 on the
// three lanes of byID: when the membership read fails (the tenant table is
// gone), a provider of another tenant is a store read error, neither the
// fork's "foreign" refusal nor a resolution, and the image default does not
// fall through to its name step.
func TestJoinedTenantReadErrorIsAStoreError(t *testing.T) {
	pick := func(path string, least int, name string) chatCase {
		for _, c := range loadResolutionCases(t, path, least) {
			if c.Name == name {
				return c
			}
		}
		t.Fatalf("no case %q in %s", name, path)
		return chatCase{}
	}
	lanes := []struct {
		name string
		c    chatCase
		call func(*ChatModelResolver, chatCase) error
	}{
		{"chat", pick(chatCases, 50, "by id, R2 joined tenant's provider"), func(r *ChatModelResolver, c chatCase) error {
			_, err := r.ChatConfig(context.Background(), c.Tenant, c.Ref)
			return err
		}},
		{"image2text", pick(image2TextCases, 20, "R2 joined tenant's provider"), func(r *ChatModelResolver, c chatCase) error {
			_, err := r.Image2TextConfig(context.Background(), c.Tenant, c.Ref)
			return err
		}},
		{"image default", pick(imageDefaultCases, 40, "R8b-U11 id row of a provider of another tenant: R2 joined tenant's provider"),
			func(r *ChatModelResolver, c chatCase) error {
				_, err := r.ImageDefaultConfig(context.Background(), c.Tenant, c.TenantModelID, c.Ref)
				return err
			}},
	}
	for _, lane := range lanes {
		if lane.c.Fork == nil {
			t.Fatalf("%s: the fork does not resolve the joined case", lane.name)
		}
		resolver := seedChat(t, lane.c)
		if err := lane.call(resolver, lane.c); err != nil {
			t.Fatalf("%s: joined provider refused: %v", lane.name, err)
		}
		must(t, resolver.DB.Exec("DROP TABLE tenant").Error)
		err := lane.call(resolver, lane.c)
		if err == nil || !isStoreFailure(err) || errors.Is(err, ErrChatForeignProvider) || errors.Is(err, ErrVLMModelRefused) ||
			errors.Is(err, ErrImageModelUnresolvable) {
			t.Errorf("%s: err = %v, want a store read error", lane.name, err)
		}
	}
}
