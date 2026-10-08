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

	"gorm.io/gorm"
)

// chatCases is the fork-side oracle of the chat model resolution: each case's
// rows and reference, and what the vendored resolve_model_config(tenant, CHAT,
// llm_id) returned for them, produced in the lab image by
// vision_sidecar/harness/gen_chat_resolution.py.
const chatCases = "../../../vision_sidecar/testdata/chat_resolution_cases.json"

type chatCase struct {
	Name      string `json:"name"`
	Tenant    string `json:"tenant"`
	Ref       string `json:"ref"`
	Catalog   map[string]map[string]int
	Rows      chatRowSet     `json:"rows"`
	Fork      map[string]any `json:"fork"`
	ForkError string         `json:"fork_error"`
}

type chatRowSet struct {
	Providers []entity.TenantModelProvider `json:"providers"`
	Instances []entity.TenantModelInstance `json:"instances"`
	Models    []entity.TenantModel         `json:"models"`
}

func loadChatCases(t *testing.T) []chatCase {
	t.Helper()
	raw, err := os.ReadFile(chatCases)
	if err != nil {
		t.Fatal(err)
	}
	var cases []chatCase
	if err := json.Unmarshal(raw, &cases); err != nil || len(cases) < 50 {
		t.Fatalf("fixture: %d cases, %v", len(cases), err)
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
		must(t, db.Create(&c.Rows.Providers[i]).Error)
	}
	for i := range c.Rows.Instances {
		must(t, db.Create(&c.Rows.Instances[i]).Error)
	}
	for i := range c.Rows.Models {
		must(t, db.Create(&c.Rows.Models[i]).Error)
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
	var resolved, refused int
	for _, c := range loadChatCases(t) {
		resolver := seedChat(t, c)
		got, err := resolver.ChatConfig(context.Background(), c.Tenant, c.Ref)
		if c.Fork == nil {
			refused++
			if err == nil {
				t.Errorf("%s: Go resolved %+v where the fork raised %s", c.Name, got, c.ForkError)
			}
			continue
		}
		resolved++
		if err != nil {
			t.Errorf("%s: Go refused (%v) where the fork resolved %v", c.Name, err, c.Fork)
			continue
		}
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
		if got.Ref != c.Ref || got.ModelType != "chat" {
			t.Errorf("%s: ref %q type %q", c.Name, got.Ref, got.ModelType)
		}
		for _, banned := range []string{"id", "api_key", "api_key_payload"} {
			if _, present := gotFields[banned]; present {
				t.Errorf("%s: the config carries %s", c.Name, banned)
			}
		}
	}
	if resolved < 25 || refused < 10 {
		t.Fatalf("the fixture covers %d resolutions and %d refusals", resolved, refused)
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
