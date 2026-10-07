package forkrun

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/entity"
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
	if err := json.Unmarshal(raw, &cases); err != nil || len(cases) < 40 {
		t.Fatalf("fixture: %d cases, %v", len(cases), err)
	}
	return cases
}

func seedChat(t *testing.T, c chatCase) *ChatModelResolver {
	t.Helper()
	db := modelDB(t)
	for i := range c.Rows.Providers {
		must(t, db.Create(&c.Rows.Providers[i]).Error)
	}
	for i := range c.Rows.Instances {
		must(t, db.Create(&c.Rows.Instances[i]).Error)
	}
	for i := range c.Rows.Models {
		must(t, db.Create(&c.Rows.Models[i]).Error)
	}
	return &ChatModelResolver{DB: db, CatalogMaxTokens: func(provider, model string) int { return c.Catalog[provider][model] }}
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
