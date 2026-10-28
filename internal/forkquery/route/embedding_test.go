package route

import (
	"context"
	"errors"
	"os"
	"strings"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"

	"gorm.io/gorm"
)

// embeddingWorld is the golden world of "T1 text, one dataset" (tenant TA's
// HuggingFace provider with its "default" instance and jina-embeddings-v4) and
// the sidecar's factory catalog.
func embeddingWorld(t *testing.T) (*gorm.DB, map[string]string, Catalog) {
	t.Helper()
	g := loadGoldens(t)
	var c *goldenCase
	for i := range g.Cases {
		if g.Cases[i].Name == "T1 text, one dataset" {
			c = &g.Cases[i]
		}
	}
	db := seed(t, g, c)
	manifest, err := os.ReadFile(sidecarDir + "/manifest.json")
	if err != nil {
		t.Fatal(err)
	}
	catalog, err := forkrun.LoadFactoryCatalog(sidecarDir, manifest)
	if err != nil {
		t.Fatal(err)
	}
	return db, g.IDMap, catalog
}

func dropLegacyRows(t *testing.T, db *gorm.DB) {
	t.Helper()
	if err := db.Where("1 = 1").Delete(&entity.TenantLLM{}).Error; err != nil {
		t.Fatal(err)
	}
}

func setColumn(t *testing.T, db *gorm.DB, model any, id, column string, value any) {
	t.Helper()
	if err := db.Model(model).Where("id = ?", id).Update(column, value).Error; err != nil {
		t.Fatal(err)
	}
}

// failingStore fails the provider read: the fork's OperationalError.
type failingStore struct{ Store }

func (failingStore) ProviderByTenantAndName(context.Context, string, string) (*entity.TenantModelProvider, error) {
	return nil, errors.New("db down")
}

// verify_embedding_availability (api_utils.py:654-699) through the ported
// resolve_model_config. Texts as the vendored resolver raises them
// (tenant_model_service.py:84-125, :495-526; review_fset4a_design_r1/r2).
func TestEmbeddingAvailabilityIsTheForks(t *testing.T) {
	ctx := context.Background()
	for _, tc := range []struct {
		name    string
		patch   func(t *testing.T, db *gorm.DB, ids map[string]string)
		tenant  string
		ref     string
		ok      bool
		message string
	}{
		{name: "B1 a Builtin ref", tenant: "TA", ref: "bge-m3@Builtin",
			message: "Tenant Model with name bge-m3@Builtin and type embedding not found"},
		{name: "B5 an unknown provider", tenant: "TA", ref: "unknown@NoSuchProvider",
			message: "Tenant Model with name unknown@NoSuchProvider and type embedding not found"},
		{name: "B3 the model by name", tenant: "TA", ref: "jina-embeddings-v4@default@HuggingFace", ok: true,
			patch: func(t *testing.T, db *gorm.DB, ids map[string]string) { dropLegacyRows(t, db) }},
		{name: "B4 the tenant_model id", tenant: "TA", ref: "EMBD_TM_ID", ok: true},
		{name: "B7 instance fallback to the only active instance", tenant: "TA", ref: "jina-embeddings-v4@HuggingFace", ok: true,
			patch: func(t *testing.T, db *gorm.DB, ids map[string]string) {
				setColumn(t, db, &entity.TenantModelInstance{}, ids["IA_HF"], "instance_name", "jina-runtime")
				dropLegacyRows(t, db)
			}},
		{name: "B8 the owner's instance from another tenant", tenant: "TB", ref: "jina-embeddings-v4@jina-runtime@HuggingFace",
			message: "Tenant Model with name jina-embeddings-v4@jina-runtime@HuggingFace and type embedding not found",
			patch: func(t *testing.T, db *gorm.DB, ids map[string]string) {
				setColumn(t, db, &entity.TenantModelInstance{}, ids["IA_HF"], "instance_name", "jina-runtime")
			}},
		{name: "B9 the model disabled, no legacy row (the lab: tenant_llm is empty)", tenant: "TA", ref: "jina-embeddings-v4@default@HuggingFace",
			message: "Tenant Model with name jina-embeddings-v4@default@HuggingFace and type embedding not found",
			patch: func(t *testing.T, db *gorm.DB, ids map[string]string) {
				setColumn(t, db, &entity.TenantModel{}, ids["EMBD_TM_ID"], "status", statusInactive)
				dropLegacyRows(t, db)
			}},
		{name: "B9 the model disabled, a legacy row of that name", tenant: "TA", ref: "jina-embeddings-v4@default@HuggingFace", ok: true,
			patch: func(t *testing.T, db *gorm.DB, ids map[string]string) {
				setColumn(t, db, &entity.TenantModel{}, ids["EMBD_TM_ID"], "status", statusInactive)
			}},
		{name: "B10 an https instance the worker cannot serve", tenant: "TA", ref: "jina-embeddings-v4@default@HuggingFace", ok: true,
			patch: func(t *testing.T, db *gorm.DB, ids map[string]string) {
				setColumn(t, db, &entity.TenantModelInstance{}, ids["IA_HF"], "extra", `{"base_url": "https://embed.invalid"}`)
			}},
		{name: "an undecodable instance extra (RefuseModelExtra)", tenant: "TA", ref: "jina-embeddings-v4@default@HuggingFace",
			message: MessageInternalError,
			patch: func(t *testing.T, db *gorm.DB, ids map[string]string) {
				setColumn(t, db, &entity.TenantModelInstance{}, ids["IA_HF"], "extra", `not json`)
			}},
		{name: "a decode site the lab cannot represent (recorded gap)", tenant: "TA", ref: "jina-embeddings-v4@default@HuggingFace",
			message: MessageInternalError,
			patch: func(t *testing.T, db *gorm.DB, ids map[string]string) {
				setColumn(t, db, &entity.TenantModelInstance{}, ids["IA_HF"], "extra", `{"x": "\ud800"}`)
			}},
		{name: "a decode site: instance extra nested past maxJSONDepth (recorded gap)", tenant: "TA", ref: "jina-embeddings-v4@default@HuggingFace",
			message: MessageInternalError,
			patch: func(t *testing.T, db *gorm.DB, ids map[string]string) {
				setColumn(t, db, &entity.TenantModelInstance{}, ids["IA_HF"], "extra", strings.Repeat("[", maxJSONDepth+2)+strings.Repeat("]", maxJSONDepth+2))
			}},
		{name: "a decode site: api_key nested past maxJSONDepth (recorded gap)", tenant: "TA", ref: "jina-embeddings-v4@default@HuggingFace",
			message: MessageInternalError,
			patch: func(t *testing.T, db *gorm.DB, ids map[string]string) {
				setColumn(t, db, &entity.TenantModelInstance{}, ids["IA_HF"], "api_key", strings.Repeat("[", maxJSONDepth+2)+strings.Repeat("]", maxJSONDepth+2))
			}},
		{name: "a decode site: api_key not UTF-8 (recorded gap)", tenant: "TA", ref: "jina-embeddings-v4@default@HuggingFace",
			message: MessageInternalError,
			patch: func(t *testing.T, db *gorm.DB, ids map[string]string) {
				setColumn(t, db, &entity.TenantModelInstance{}, ids["IA_HF"], "api_key", string([]byte{0xff, 0xfe}))
			}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			db, ids, catalog := embeddingWorld(t)
			if tc.patch != nil {
				tc.patch(t, db, ids)
			}
			ref := tc.ref
			if id, named := ids[ref]; named {
				ref = id
			}
			ok, message := EmbeddingAvailability(ctx, DBStore{DB: db}, catalog, ids[tc.tenant], ref)
			if ok != tc.ok || message != tc.message {
				t.Errorf("availability = %v %q, want %v %q", ok, message, tc.ok, tc.message)
			}
		})
	}
	t.Run("B6 a store read error", func(t *testing.T) {
		db, ids, catalog := embeddingWorld(t)
		ok, message := EmbeddingAvailability(ctx, failingStore{DBStore{DB: db}}, catalog, ids["TA"], "jina-embeddings-v4@default@HuggingFace")
		if ok || message != MessageDatabaseFailed {
			t.Errorf("availability = %v %q, want the OperationalError answer", ok, message)
		}
	})
}

// update_dataset's tenant_embd_id: get_by_id, else resolve_model_id
// (tenant_model_service.py:681-705).
func TestEmbeddingModelIDIsTheForks(t *testing.T) {
	ctx := context.Background()
	db, ids, _ := embeddingWorld(t)
	store := DBStore{DB: db}
	if id, err := EmbeddingModelID(ctx, store, ids["TA"], ids["EMBD_TM_ID"]); err != nil || id != ids["EMBD_TM_ID"] {
		t.Errorf("an id ref = %q %v", id, err)
	}
	if id, err := EmbeddingModelID(ctx, store, ids["TA"], "jina-embeddings-v4@default@HuggingFace"); err != nil || id != ids["EMBD_TM_ID"] {
		t.Errorf("a name ref = %q %v", id, err)
	}
	setColumn(t, db, &entity.TenantModelInstance{}, ids["IA_HF"], "instance_name", "jina-runtime")
	if id, err := EmbeddingModelID(ctx, store, ids["TA"], "jina-embeddings-v4@HuggingFace"); err != nil || id != ids["EMBD_TM_ID"] {
		t.Errorf("the instance fallback = %q %v", id, err)
	}
	for ref, text := range map[string]string{
		"jina-embeddings-v4":                   "Provider name is required to resolve model id for jina-embeddings-v4.",
		"jina-embeddings-v4@default@NoSuch":    "Provider NoSuch not found for model jina-embeddings-v4@default@NoSuch.",
		"jina-embeddings-v4@other@HuggingFace": "Instance other not found for model jina-embeddings-v4@other@HuggingFace.",
		"bge-m3@jina-runtime@HuggingFace":      "Model bge-m3@jina-runtime@HuggingFace not found for type embedding.",
	} {
		_, err := EmbeddingModelID(ctx, store, ids["TA"], ref)
		var exc *pyExc
		if !errors.As(err, &exc) || !isLookupError(exc) || exc.Str != text {
			t.Errorf("%s: %v, want LookupError %q", ref, err, text)
		}
		if EmbeddingModelIDFailure(err) != MessageInternalError {
			t.Errorf("%s: failure %q", ref, EmbeddingModelIDFailure(err))
		}
	}
	if _, err := EmbeddingModelID(ctx, failingStore{store}, ids["TA"], "jina-embeddings-v4@default@HuggingFace"); EmbeddingModelIDFailure(err) != MessageDatabaseFailed {
		t.Errorf("a store error = %v", err)
	}
}
