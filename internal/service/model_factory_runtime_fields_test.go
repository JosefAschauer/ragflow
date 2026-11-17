package service

import (
	"errors"
	"strings"
	"testing"

	"ragflow/internal/entity"
)

// resolveTenantModel carries profile and runtime_model_name into the
// APIConfig with the fork's config_dict rules (E9a-d), and refuses a non-string
// value that counts, naming the key (E14).
func TestResolveTenantModelCarriesRuntimeFields(t *testing.T) {
	str := func(s string) *string { return &s }
	for _, c := range []struct {
		pin, modelExtra, instanceExtra string
		profile, runtimeName           *string
		refusedKey                     string
	}{
		{pin: "E9a instance only", modelExtra: `{}`, instanceExtra: `{"profile":"jina_v4_retrieval","runtime_model_name":"jinaai/jina-embeddings-v4"}`,
			profile: str("jina_v4_retrieval"), runtimeName: str("jinaai/jina-embeddings-v4")},
		{pin: "E9b model over instance", modelExtra: `{"profile":"p-model","runtime_model_name":"n-model"}`, instanceExtra: `{"profile":"p-inst","runtime_model_name":"n-inst"}`,
			profile: str("p-model"), runtimeName: str("n-model")},
		{pin: "E9c empty model profile wins", modelExtra: `{"profile":""}`, instanceExtra: `{"profile":"jina_v4_retrieval"}`,
			profile: str("")},
		{pin: "E9c null model profile wins", modelExtra: `{"profile":null}`, instanceExtra: `{"profile":"jina_v4_retrieval"}`},
		{pin: "E9d empty model runtime name falls through", modelExtra: `{"runtime_model_name":""}`, instanceExtra: `{"runtime_model_name":"X"}`,
			runtimeName: str("X")},
		{pin: "E9d falsy non-string falls through", modelExtra: `{"runtime_model_name":0}`, instanceExtra: `{"runtime_model_name":false}`},
		{pin: "neither set", modelExtra: ``, instanceExtra: `{}`},
		{pin: "E14 profile 123", modelExtra: `{"profile":123}`, instanceExtra: `{}`, refusedKey: "profile"},
		{pin: "E14 runtime_model_name 5", modelExtra: `{"runtime_model_name":5}`, instanceExtra: `{}`, refusedKey: "runtime_model_name"},
	} {
		t.Run(c.pin, func(t *testing.T) {
			db := setupModelProviderServiceTestDB(t)
			useModelProviderServiceTestDB(t, db)
			seedModelProviderServiceScope(t, db)
			if err := db.Model(&entity.TenantModel{}).Where("id = ?", "model-1").Update("extra", c.modelExtra).Error; err != nil {
				t.Fatal(err)
			}
			if err := db.Model(&entity.TenantModelInstance{}).Where("id = ?", "instance-1").Update("extra", c.instanceExtra).Error; err != nil {
				t.Fatal(err)
			}
			ctx := serviceTestContext(t, "user-1", "user-1")
			target, err := NewModelFactory().resolveConfig(ctx, entity.ModelTypeChat, "model-1")
			if c.refusedKey != "" {
				if !errors.Is(err, errModelConfigUnavailable) || !strings.Contains(err.Error(), c.refusedKey+": must be a string") {
					t.Fatalf("err = %v; want refused naming %s", err, c.refusedKey)
				}
				return
			}
			if err != nil {
				t.Fatal(err)
			}
			for name, pair := range map[string][2]*string{
				"profile":            {target.APIConfig.Profile, c.profile},
				"runtime_model_name": {target.APIConfig.RuntimeModelName, c.runtimeName},
			} {
				got, want := pair[0], pair[1]
				if (got == nil) != (want == nil) || (got != nil && *got != *want) {
					t.Fatalf("%s = %v; want %v", name, deref(got), deref(want))
				}
			}
		})
	}
}

func deref(p *string) any {
	if p == nil {
		return nil
	}
	return *p
}
