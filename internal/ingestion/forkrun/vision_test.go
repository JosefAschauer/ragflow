package forkrun

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"reflect"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/visioncanonical"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// ---- runner: the vision inputs of a range ----

func visionSettings() *visioncanonical.VisionSettings {
	return &visioncanonical.VisionSettings{Quantization: "int8", SparseMode: "sentence_transformers",
		SparseModelID: visioncanonical.SparseModelSPLADE, RetrievalID: "jina@default@HuggingFace"}
}

func visionPlan() *visioncanonical.PlanResult {
	plan := twoRanges()
	plan.Vision, plan.VisionSettings = true, visionSettings()
	return plan
}

func visionStore() *fakeStore {
	return &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1},
		objects: map[string][]byte{}}
}

// TestRunnerVisionRangesCarryTheVisionInputs pins the request fields of a
// range with vision (all three set together) and what the gateway may do for it.
func TestRunnerVisionRangesCarryTheVisionInputs(t *testing.T) {
	canonical := recordedDocling(t)
	sidecar := &fakeSidecar{plan: visionPlan(), canonical: canonical}
	store := visionStore()
	models := &fakeModels{}
	runner := testRunner(sidecar, store, &fakePurger{})
	runner.Models = models
	if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(models.asked, []string{"trial-tenant|jina@default@HuggingFace"}) {
		t.Fatalf("vision model lookups = %v; want one, for the plan's retrieval id", models.asked)
	}
	wantObjects := make([][2]string, 0, len(canonical.Objects))
	for _, o := range canonical.Objects {
		wantObjects = append(wantObjects, [2]string{o.Bucket, o.Key})
	}
	for i, request := range sidecar.requests {
		sum := sha256.Sum256([]byte("%PDF-fixture"))
		if request.Source == nil || request.Source.BytesB64 != base64.StdEncoding.EncodeToString([]byte("%PDF-fixture")) ||
			request.Source.SHA256 != hex.EncodeToString(sum[:]) || request.Source.Name == "" {
			t.Fatalf("range %d source = %+v; want the PDF as a canonical request carries it", i, request.Source)
		}
		if !reflect.DeepEqual(request.ObjectKeys, wantObjects) || request.VisionModelConfig == nil || request.VisionModelConfig.Ref != "jina@default@HuggingFace" {
			t.Fatalf("range %d object keys = %v, model = %+v", i, request.ObjectKeys, request.VisionModelConfig)
		}
		attempt := sidecar.indexed[i]
		rng := visionPlan().Ranges[i]
		// The gateway derives the vision names from TenantID; Collection is its text collection.
		if attempt.TenantID != "trial-tenant" || attempt.Collection != TenantCollection(attempt.TenantID) {
			t.Fatalf("range %d attempt tenant %q, collection %q", i, attempt.TenantID, attempt.Collection)
		}
		if attempt.Vision == nil || attempt.Vision.Collection != "ragflow_trial-tenant_trial-kb_vision" ||
			attempt.Vision.FromPage != int(rng.FromPage) || attempt.Vision.ToPage != int(rng.ToPage) ||
			!reflect.DeepEqual(attempt.Vision.Settings, visionSettings().Map()) || !reflect.DeepEqual(attempt.Objects, wantObjects) ||
			!attempt.Vision.PageUnits {
			t.Fatalf("range %d vision attempt = %+v", i, attempt.Vision)
		}
	}
}

// epubInput is testInput as an uploaded EPUB: type doc (FilenameType), an
// .epub name.
func epubInput() Input {
	in := testInput()
	doc := *in.Doc
	name := "unit.epub"
	doc.Type, doc.Name = "doc", &name
	in.Doc = &doc
	return in
}

// sentinelVisionPlan is a vision plan with the fork's one non-PDF task.
func sentinelVisionPlan() *visioncanonical.PlanResult {
	plan := visionPlan()
	plan.Ranges = []visioncanonical.PlanRange{{FromPage: 0, ToPage: 100000000, Digest: "0123456789abcdef"}}
	return plan
}

// TestRunnerAdmitsTheNonPDFSentinelForVision pins G1 and G4: a vision document
// without page units (an EPUB, type doc) runs on the fork's sentinel range and
// its attempt has no page units; the same range on a PDF stays refused before
// the ledger.
func TestRunnerAdmitsTheNonPDFSentinelForVision(t *testing.T) {
	sidecar := &fakeSidecar{plan: sentinelVisionPlan(), canonical: recordedDocling(t)}
	runner := testRunner(sidecar, visionStore(), &fakePurger{})
	runner.Models = &fakeModels{}
	if _, err := runner.Run(context.Background(), epubInput(), nil); err != nil {
		t.Fatal(err)
	}
	if len(sidecar.indexed) != 1 {
		t.Fatalf("indexed %d ranges, want 1", len(sidecar.indexed))
	}
	if v := sidecar.indexed[0].Vision; v == nil || v.PageUnits || v.FromPage != 0 || v.ToPage != 100000000 {
		t.Fatalf("vision attempt = %+v; want the sentinel range without page units", v)
	}
	store := visionStore()
	sidecar = &fakeSidecar{plan: sentinelVisionPlan(), canonical: recordedDocling(t)}
	runner = testRunner(sidecar, store, &fakePurger{})
	runner.Models = &fakeModels{}
	if _, err := runner.Run(context.Background(), testInput(), nil); err == nil || !strings.Contains(err.Error(), "exceeds the vision gateway") ||
		len(store.ledger) != 0 || len(sidecar.canonCall) != 0 {
		t.Fatalf("PDF sentinel range: err = %v, ledger = %d; want the span refusal before any work", err, len(store.ledger))
	}
}

// pageUnits is the fork's renderer scope (_render_vision_units): PDF and
// VISUAL documents only.
func TestPageUnitsFollowTheForksRenderer(t *testing.T) {
	for docType, want := range map[string]bool{"pdf": true, "visual": true, "doc": false, "aural": false, "": false} {
		if got := pageUnits(docType); got != want {
			t.Errorf("pageUnits(%q) = %v, want %v", docType, got, want)
		}
	}
}

// goldenIndexRequest is the vision index request the real runner sends,
// shared with the sidecar's tests (vision_sidecar/testdata): Go pins that it
// sends exactly these bytes, Python that its reader admits them. A contract
// drift on either side fails one of the two (Gate V acceptance 3 found one).
const goldenIndexRequest = "../../../vision_sidecar/testdata/go_vision_index_request.json"

func TestVisionIndexRequestIsWhatTheSidecarReads(t *testing.T) {
	sidecar := &fakeSidecar{plan: visionPlan(), canonical: recordedDocling(t)}
	store := visionStore()
	store.visionGeneration = wireGeneration // the golden's case is at gN, N≠0
	runner := testRunner(sidecar, store, &fakePurger{})
	runner.Models = &fakeModels{}
	in := testInput()
	language := "English" // dataset create defaults it; the sidecar refuses an empty language
	in.KB.Language = &language
	if _, err := runner.Run(context.Background(), in, nil); err != nil {
		t.Fatal(err)
	}
	request := sidecar.requests[0]
	// ProcessSidecar.Index sets the attempt's gateway URL; any http URL.
	request.GatewayURL = "http://gateway:8080"
	got, err := json.MarshalIndent(request, "", " ")
	if err != nil {
		t.Fatal(err)
	}
	if os.Getenv("FORKRUN_UPDATE_GOLDEN") == "1" {
		if err := os.WriteFile(goldenIndexRequest, append(got, '\n'), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	want, err := os.ReadFile(goldenIndexRequest)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(append(got, '\n'), want) {
		t.Fatalf("the vision index request differs from %s (the sidecar's reader is pinned against that file)", goldenIndexRequest)
	}
}

// A range of a document without vision sends all three fields null and no
// vision attempt, so the sidecar's all-or-none rule holds.
func TestRunnerNonVisionRangeCarriesNoVisionFields(t *testing.T) {
	sidecar := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
	models := &fakeModels{}
	runner := testRunner(sidecar, visionStore(), &fakePurger{})
	runner.Models = models
	if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
		t.Fatal(err)
	}
	for i, request := range sidecar.requests {
		if request.Source != nil || request.ObjectKeys != nil || request.VisionModelConfig != nil || sidecar.indexed[i].Vision != nil {
			t.Fatalf("range %d carries vision fields: %+v / %+v", i, request, sidecar.indexed[i].Vision)
		}
	}
	if len(models.asked) != 0 {
		t.Fatalf("a document without vision resolved the vision model: %v", models.asked)
	}
}

// The vision model is resolved before the ledger is written, so a refusal
// leaves nothing; each of these failures stops the run.
func TestRunnerRefusesVisionBeforeTheLedger(t *testing.T) {
	long := visionPlan()
	long.Ranges = []visioncanonical.PlanRange{{FromPage: 0, ToPage: forkindex.MaxVisionRangePages + 1, Digest: "0123456789abcdef"}}
	noSettings := visionPlan()
	noSettings.VisionSettings = nil
	other := visioncanonical.VisionModelConfig{Ref: "other@default@HuggingFace", ModelType: visioncanonical.VisionModelType}
	wrongType := visioncanonical.VisionModelConfig{Ref: "jina@default@HuggingFace", ModelType: "embedding"}
	cases := map[string]struct {
		plan   *visioncanonical.PlanResult
		models *fakeModels
	}{
		"model refused":      {visionPlan(), &fakeModels{visionErr: ErrVisionAPIKey}},
		"other model":        {visionPlan(), &fakeModels{vision: &other}},
		"wrong model type":   {visionPlan(), &fakeModels{vision: &wrongType}},
		"vision no settings": {noSettings, &fakeModels{}},
		"range too long":     {long, &fakeModels{}},
	}
	for name, c := range cases {
		store := visionStore()
		sidecar := &fakeSidecar{plan: c.plan, canonical: recordedDocling(t)}
		runner := testRunner(sidecar, store, &fakePurger{})
		runner.Models = c.models
		if _, err := runner.Run(context.Background(), testInput(), nil); err == nil || len(store.ledger) != 0 || len(sidecar.canonCall) != 0 {
			t.Errorf("%s: err = %v, ledger = %d, canonical calls = %d; want a refusal before any work", name, err, len(store.ledger), len(sidecar.canonCall))
		}
	}
	// Named reasons reach the caller.
	runner := testRunner(&fakeSidecar{plan: visionPlan()}, visionStore(), &fakePurger{})
	runner.Models = &fakeModels{visionErr: ErrVisionKeyPayload}
	if _, err := runner.Run(context.Background(), testInput(), nil); !errors.Is(err, ErrVisionKeyPayload) {
		t.Fatalf("err = %v; want ErrVisionKeyPayload", err)
	}
}

// TestVisionAttemptRoutes pins the gateway callbacks the runner hands out:
// put inventories first and then stores, get reads the store, and the settings
// record goes to the dataset's row, at the run's settings generation (P-RC267
// U9 P27b: not 0, not a live read).
func TestVisionAttemptRoutes(t *testing.T) {
	sidecar := &fakeSidecar{plan: visionPlan(), canonical: recordedDocling(t)}
	store := visionStore()
	store.profile.SettingsGeneration = 6
	store.objects["trial-kb/canon"] = []byte("canonical bytes")
	if _, err := testRunner(sidecar, store, &fakePurger{}).Run(context.Background(), testInput(), nil); err != nil {
		t.Fatal(err)
	}
	vision := sidecar.indexed[1].Vision
	store.events = nil
	if err := vision.PutObject(context.Background(), "trial-kb", "unit-1", []byte("jpeg")); err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(store.events, []string{"record trial-kb/unit-1", "put trial-kb/unit-1"}) {
		t.Fatalf("put events = %v; want the inventory row before the store", store.events)
	}
	store.events, store.recordErr = nil, errors.New("db down")
	if err := vision.PutObject(context.Background(), "trial-kb", "unit-2", []byte("jpeg")); err == nil || len(store.events) != 0 {
		t.Fatalf("put with a failed inventory: err = %v, events = %v; want no store call", err, store.events)
	}
	if data, err := vision.GetObject(context.Background(), "trial-kb", "canon"); err != nil || string(data) != "canonical bytes" {
		t.Fatalf("get = %q, %v", data, err)
	}
	if recorded, err := vision.Recorded(context.Background()); err != nil || recorded != nil {
		t.Fatalf("recorded before any record = %v, %v", recorded, err)
	}
	store.generations, store.recordedAt = []int64{9}, nil
	if err := vision.Record(context.Background(), map[string]string{"vision_quantization": "int8"}); err != nil {
		t.Fatal(err)
	}
	if recorded, _ := vision.Recorded(context.Background()); !reflect.DeepEqual(recorded, map[string]string{"vision_quantization": "int8"}) {
		t.Fatalf("recorded = %v", recorded)
	}
	if !reflect.DeepEqual(store.recordedAt, []int64{6}) {
		t.Fatalf("recorded at %v; want [6], the run's settings generation", store.recordedAt)
	}
}

// ---- limits ----

// TestIndexRequestCapPairsWithThePythonCap pins the index-mode cap
// (base64 of the largest source + the canonical result cap + the envelope)
// against canonical_index.py INDEX_MAX_INPUT, and that only index mode has it.
func TestIndexRequestCapPairsWithThePythonCap(t *testing.T) {
	const pythonIndexMaxInput = 791325356 // canonical_index.py INDEX_MAX_INPUT
	const pythonMaxInput = 724216492      // canonical.py MAX_INPUT
	if want := (512<<20+2)/3*4 + 64<<20 + 8<<20; want != pythonIndexMaxInput || maxIndexRequest != pythonIndexMaxInput {
		t.Fatalf("index cap = %d, formula = %d; want %d", maxIndexRequest, want, pythonIndexMaxInput)
	}
	limits := ProcessLimits()
	if limits.Index.MaxRequestBytes != pythonIndexMaxInput || limits.Plan.MaxRequestBytes != pythonMaxInput || limits.Canonical.MaxRequestBytes != pythonMaxInput {
		t.Fatalf("caps = plan %d, canonical %d, index %d", limits.Plan.MaxRequestBytes, limits.Canonical.MaxRequestBytes, limits.Index.MaxRequestBytes)
	}
	if limits.Index.MaxObjectBytes != forkindex.MaxObjectBytes || limits.Index.MaxResultBytes != 64<<20 {
		t.Fatalf("index object cap %d, result cap %d", limits.Index.MaxObjectBytes, limits.Index.MaxResultBytes)
	}
}

// ---- model resolver ----

var modelDBs atomic.Int64

func modelDB(t *testing.T) *gorm.DB {
	t.Helper()
	name := fmt.Sprintf("%s_%d", strings.ReplaceAll(t.Name(), "/", "_"), modelDBs.Add(1))
	db, err := gorm.Open(sqlite.Open("file:"+name+"?mode=memory&cache=shared"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.TenantModelProvider{}, &entity.TenantModelInstance{}, &entity.TenantModel{}, &entity.UserTenant{},
		&entity.Tenant{}); err != nil {
		t.Fatal(err)
	}
	return db
}

type modelRows struct {
	apiKey, instanceExtra, modelExtra, status, instanceStatus string
	modelType                                                 int
}

func seedVisionModel(t *testing.T, db *gorm.DB, rows modelRows) {
	t.Helper()
	if rows.instanceExtra == "" {
		rows.instanceExtra = `{"base_url":"http://egress:8080"}`
	}
	if rows.modelExtra == "" {
		rows.modelExtra = `{}`
	}
	if rows.status == "" {
		rows.status = "active"
	}
	if rows.instanceStatus == "" {
		rows.instanceStatus = "active"
	}
	if rows.modelType == 0 {
		rows.modelType = int(entity.ModelTypeVisionRetrieval)
	}
	for _, row := range []any{
		&entity.TenantModelProvider{ID: "prov1", ProviderName: "HuggingFace", TenantID: "t1", UserID: "t1"},
		&entity.TenantModelProvider{ID: "prov2", ProviderName: "HuggingFace", TenantID: "t2", UserID: "t2"},
		&entity.TenantModelInstance{ID: "inst1", InstanceName: "default", ProviderID: "prov1", APIKey: rows.apiKey, Status: rows.instanceStatus, Extra: rows.instanceExtra},
		&entity.TenantModel{ID: "m1", ModelName: "jina-embeddings-v4", ProviderID: "prov1", InstanceID: "inst1", ModelType: rows.modelType, Status: rows.status, Extra: rows.modelExtra},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
}

const visionRef = "jina-embeddings-v4@default@HuggingFace"

func TestVisionModelResolverMirrorsTheForksConfig(t *testing.T) {
	db := modelDB(t)
	seedVisionModel(t, db, modelRows{instanceExtra: `{"base_url":"http://egress:8080","profile":"inst-profile","runtime_model_name":"inst-runtime"}`,
		modelExtra: `{"max_tokens":4096,"runtime_model_name":"model-runtime"}`})
	got, err := VisionModelResolver{DB: db}.VisionConfig(context.Background(), "t1", visionRef)
	if err != nil {
		t.Fatal(err)
	}
	profile, runtime := "inst-profile", "model-runtime"
	want := visioncanonical.VisionModelConfig{Ref: visionRef, LLMFactory: "HuggingFace", LLMName: "jina-embeddings-v4", ModelType: "vision_retrieval",
		APIBase: "http://egress:8080", MaxTokens: 4096, Profile: &profile, RuntimeModelName: &runtime}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("config = %+v, want %+v", got, want)
	}
	raw, _ := json.Marshal(got)
	for _, banned := range []string{`"id"`, "api_key"} {
		if strings.Contains(string(raw), banned) {
			t.Fatalf("the config carries %s: %s", banned, raw)
		}
	}
}

func TestVisionModelResolverDefaults(t *testing.T) {
	db := modelDB(t)
	seedVisionModel(t, db, modelRows{})
	resolver := VisionModelResolver{DB: db}
	got, err := resolver.VisionConfig(context.Background(), "t1", visionRef)
	if err != nil || got.MaxTokens != 8192 || got.Profile != nil || got.RuntimeModelName == nil || *got.RuntimeModelName != "jina-embeddings-v4" {
		t.Fatalf("defaults = %+v, %v; want 8192 tokens, no profile, the model name as runtime name", got, err)
	}
	resolver.CatalogMaxTokens = func(provider, model string) int {
		if provider != "HuggingFace" || model != "jina-embeddings-v4" {
			t.Errorf("catalog asked for %s/%s", provider, model)
		}
		return 32768
	}
	if got, _ := resolver.VisionConfig(context.Background(), "t1", visionRef); got.MaxTokens != 32768 {
		t.Fatalf("catalog max_tokens = %d, want 32768", got.MaxTokens)
	}
}

// The vision resolver shares the fork's catalog rule: the factory is looked up by
// the provider as the reference spells it (not the stored name), and a listed 0
// is refused.
func TestVisionModelResolverCatalogFollowsTheReferenceSpelling(t *testing.T) {
	db := modelDB(t)
	caseInsensitiveProviders(t, db)
	seedVisionModel(t, db, modelRows{})
	var asked []string
	resolver := VisionModelResolver{DB: db, CatalogMaxTokens: func(provider, model string) int {
		asked = append(asked, provider+"/"+model)
		return 32768
	}}
	ref := "jina-embeddings-v4@default@huggingface"
	got, err := resolver.VisionConfig(context.Background(), "t1", ref)
	if err != nil || got.MaxTokens != 32768 || got.LLMFactory != "HuggingFace" || !reflect.DeepEqual(asked, []string{"huggingface/jina-embeddings-v4"}) {
		t.Fatalf("config %+v (%v), catalog asked %v; want the reference's spelling asked and the stored name reported", got, err, asked)
	}
	resolver.CatalogMaxTokens = func(string, string) int { return 0 }
	if got, err := resolver.VisionConfig(context.Background(), "t1", ref); err != nil || got.MaxTokens != 0 {
		t.Fatalf("a catalog max_tokens of 0: %+v (%v), want 0 as the fork resolves it", got, err)
	}
}

func TestVisionModelResolverProfilePrecedence(t *testing.T) {
	db := modelDB(t)
	seedVisionModel(t, db, modelRows{instanceExtra: `{"base_url":"http://egress:8080","profile":"inst"}`, modelExtra: `{"profile":null}`})
	got, err := VisionModelResolver{DB: db}.VisionConfig(context.Background(), "t1", visionRef)
	if err != nil || got.Profile != nil {
		t.Fatalf("profile = %v, %v; want the model's explicit null to win", got.Profile, err)
	}
	db = modelDB(t)
	seedVisionModel(t, db, modelRows{instanceExtra: `{"base_url":"http://egress:8080","profile":"inst"}`, modelExtra: `{"profile":"model"}`})
	if got, _ := (VisionModelResolver{DB: db}).VisionConfig(context.Background(), "t1", visionRef); got.Profile == nil || *got.Profile != "model" {
		t.Fatalf("profile = %v; want the model's", got.Profile)
	}
	db = modelDB(t)
	seedVisionModel(t, db, modelRows{instanceExtra: `{"base_url":"http://egress:8080","profile":"inst"}`})
	if got, _ := (VisionModelResolver{DB: db}).VisionConfig(context.Background(), "t1", visionRef); got.Profile == nil || *got.Profile != "inst" {
		t.Fatalf("profile = %v; want the instance's", got.Profile)
	}
}

func TestVisionModelResolverRefusals(t *testing.T) {
	cases := map[string]struct {
		rows   modelRows
		tenant string
		ref    string
		want   error // nil: any error
	}{
		"legacy ref (two parts)":  {modelRows{}, "t1", "jina-embeddings-v4@HuggingFace", ErrVisionLegacyModel},
		"bare ref":                {modelRows{}, "t1", "jina-embeddings-v4", ErrVisionLegacyModel},
		"plain stored key":        {modelRows{apiKey: "sk-secret"}, "t1", visionRef, ErrVisionAPIKey},
		"json key with api_key":   {modelRows{apiKey: `{"api_key":"sk-secret"}`}, "t1", visionRef, ErrVisionAPIKey},
		"api_key_payload":         {modelRows{apiKey: `{"api_key":"k","project":"p"}`}, "t1", visionRef, ErrVisionKeyPayload},
		"api_key_payload no key":  {modelRows{apiKey: `{"region":"x"}`}, "t1", visionRef, ErrVisionKeyPayload},
		"disabled model":          {modelRows{status: "inactive"}, "t1", visionRef, nil},
		"unsupported model":       {modelRows{status: "unsupported"}, "t1", visionRef, nil},
		"embedding-only model":    {modelRows{modelType: 2}, "t1", visionRef, nil},
		"unknown model":           {modelRows{}, "t1", "other@default@HuggingFace", nil},
		"unknown instance":        {modelRows{}, "t1", "jina-embeddings-v4@other@HuggingFace", nil},
		"unknown provider":        {modelRows{}, "t1", "jina-embeddings-v4@default@Other", nil},
		"another tenant":          {modelRows{}, "t2", visionRef, nil},
		"no base url":             {modelRows{instanceExtra: `{}`}, "t1", visionRef, nil},
		"https base url":          {modelRows{instanceExtra: `{"base_url":"https://x"}`}, "t1", visionRef, nil},
		"profile not a string":    {modelRows{modelExtra: `{"profile":5}`}, "t1", visionRef, nil},
		"model extra not json":    {modelRows{modelExtra: `{`}, "t1", visionRef, nil},
		"instance extra not json": {modelRows{instanceExtra: `{`}, "t1", visionRef, nil},
	}
	for name, c := range cases {
		db := modelDB(t)
		seedVisionModel(t, db, c.rows)
		_, err := VisionModelResolver{DB: db}.VisionConfig(context.Background(), c.tenant, c.ref)
		if err == nil || (c.want != nil && !errors.Is(err, c.want)) {
			t.Errorf("%s: err = %v, want %v", name, err, c.want)
		}
	}
	// An empty key and the plain JSON key form with no key are the lab runtime's.
	for _, key := range []string{"", `{}`, `{"api_key":"","is_tools":true}`} {
		db := modelDB(t)
		seedVisionModel(t, db, modelRows{apiKey: key})
		if _, err := (VisionModelResolver{DB: db}).VisionConfig(context.Background(), "t1", visionRef); err != nil {
			t.Errorf("key %q: %v", key, err)
		}
	}
}

// The fork resolves the legacy instance name "default" to the provider's only
// active instance (_resolve_instance_for_model).
func TestVisionModelResolverDefaultInstanceFallback(t *testing.T) {
	db := modelDB(t)
	seedVisionModel(t, db, modelRows{})
	if err := db.Model(&entity.TenantModelInstance{}).Where("id = ?", "inst1").Update("instance_name", "main").Error; err != nil {
		t.Fatal(err)
	}
	resolver := VisionModelResolver{DB: db}
	if _, err := resolver.VisionConfig(context.Background(), "t1", visionRef); err != nil {
		t.Fatalf("one active instance: %v", err)
	}
	// An inactive instance does not count against the fallback.
	if err := db.Create(&entity.TenantModelInstance{ID: "inst3", InstanceName: "retired", ProviderID: "prov1", Status: "inactive", Extra: "{}"}).Error; err != nil {
		t.Fatal(err)
	}
	if _, err := resolver.VisionConfig(context.Background(), "t1", visionRef); err != nil {
		t.Fatalf("one active and one inactive instance: %v", err)
	}
	// Two active instances are ambiguous, even when both carry the model.
	for _, row := range []any{
		&entity.TenantModelInstance{ID: "inst2", InstanceName: "second", ProviderID: "prov1", Status: "active", Extra: `{"base_url":"http://egress:8080"}`},
		&entity.TenantModel{ID: "m2", ModelName: "jina-embeddings-v4", ProviderID: "prov1", InstanceID: "inst2", ModelType: int(entity.ModelTypeVisionRetrieval), Status: "active", Extra: "{}"},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	if _, err := resolver.VisionConfig(context.Background(), "t1", visionRef); err == nil {
		t.Fatal("two active instances must not fall back")
	}
	if _, err := resolver.VisionConfig(context.Background(), "t1", "jina-embeddings-v4@missing@HuggingFace"); err == nil {
		t.Fatal("only the name default falls back")
	}
}

// '@' inside the model name stays in the name (right-anchored split).
func TestVisionModelResolverRightAnchoredSplit(t *testing.T) {
	db := modelDB(t)
	seedVisionModel(t, db, modelRows{})
	if err := db.Model(&entity.TenantModel{}).Where("id = ?", "m1").Update("model_name", "name@q8").Error; err != nil {
		t.Fatal(err)
	}
	got, err := VisionModelResolver{DB: db}.VisionConfig(context.Background(), "t1", "name@q8@default@HuggingFace")
	if err != nil || got.LLMName != "name@q8" || got.Ref != "name@q8@default@HuggingFace" {
		t.Fatalf("config = %+v, %v", got, err)
	}
}

// ---- lease order and exclusion ----

// memLocks is an in-memory lease registry with the Lock contract of the
// Kvrocks lock: mutual exclusion by name, a bounded wait, an event log.
type memLocks struct {
	mu     sync.Mutex
	held   map[string]bool
	events []string
}

func newMemLocks() *memLocks { return &memLocks{held: map[string]bool{}} }

func (r *memLocks) log(event string) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.events = append(r.events, event)
}

func (r *memLocks) snapshot() []string {
	r.mu.Lock()
	defer r.mu.Unlock()
	return append([]string(nil), r.events...)
}

type memLock struct {
	reg  *memLocks
	name string
	wait time.Duration
}

func (r *memLocks) lock(name string, wait time.Duration) Lock {
	return &memLock{reg: r, name: name, wait: wait}
}

func (l *memLock) AcquireWithin(ctx context.Context) (bool, error) {
	deadline := time.Now().Add(l.wait)
	for {
		l.reg.mu.Lock()
		if !l.reg.held[l.name] {
			l.reg.held[l.name] = true
			l.reg.events = append(l.reg.events, "acquire "+l.name)
			l.reg.mu.Unlock()
			return true, nil
		}
		l.reg.mu.Unlock()
		if time.Now().After(deadline) {
			return false, nil
		}
		select {
		case <-ctx.Done():
			return false, ctx.Err()
		case <-time.After(5 * time.Millisecond):
		}
	}
}
func (l *memLock) Renew(context.Context) bool { return true }
func (l *memLock) Release(context.Context) bool {
	l.reg.mu.Lock()
	defer l.reg.mu.Unlock()
	delete(l.reg.held, l.name)
	l.reg.events = append(l.reg.events, "release "+l.name)
	return true
}

// visionIndexInputs is a valid index request and attempt of a range with
// vision for tenant, whose canonical row id is the helper's.
func visionIndexInputs(tenant string) (visioncanonical.IndexRequest, IndexAttempt) {
	row, _ := json.Marshal(map[string]any{"id": "89ec5e71634ee480"})
	sum := sha256.Sum256([]byte("%PDF-fixture"))
	source := visioncanonical.Source{Name: "doc.pdf", SHA256: hex.EncodeToString(sum[:]), BytesB64: base64.StdEncoding.EncodeToString([]byte("%PDF-fixture"))}
	profile := "p"
	collection := "ragflow_" + tenant
	request := visioncanonical.IndexRequest{Schema: visioncanonical.IndexSchema, RequestID: "r-" + tenant,
		Scope:   visioncanonical.Scope{TenantID: tenant, KBID: "kb1", DocID: "doc1", Generation: "g1"},
		Profile: "p", Task: json.RawMessage(`{}`), Chunks: []json.RawMessage{row}, Collection: collection,
		Source: &source, ObjectKeys: [][2]string{},
		VisionModelConfig: &visioncanonical.VisionModelConfig{Ref: "jina@default@HuggingFace", LLMFactory: "HuggingFace", LLMName: "jina",
			ModelType: visioncanonical.VisionModelType, APIBase: "http://egress:1", MaxTokens: 1, Profile: &profile}}
	attempt := IndexAttempt{CurrentGeneration: noSettingsChange, TenantID: tenant, Collection: collection, KBID: "kb1", DocID: "doc1", TaskID: "task1", DocEnabled: true,
		Chunks: []json.RawMessage{row},
		Vision: &VisionAttempt{Collection: collection + "_kb1_vision", FromPage: 1, ToPage: 3, PageUnits: true, Settings: visionSettings().Map(),
			PutObject: func(context.Context, string, string, []byte) error { return nil },
			GetObject: func(context.Context, string, string) ([]byte, error) { return nil, errors.New("none") },
			Recorded:  func(context.Context) (map[string]string, error) { return nil, nil },
			Record:    func(context.Context, map[string]string) error { return nil }}}
	return request, attempt
}

// leaseSidecar is a sidecar whose child fails to start (nothing runs) and whose
// locks come from reg; the events record the lock order alone.
func leaseSidecar(t *testing.T, reg *memLocks, qdrantURL string, command string, visionWait time.Duration) *ProcessSidecar {
	t.Helper()
	return &ProcessSidecar{
		Admission: permissiveAdmission(),
		Command:   visioncanonical.Command{Executable: command, Args: []string{"-test.run=^TestForkIndexHelperProcess$"}, Env: []string{indexHelperEnv}},
		Limits:    Limits{Index: testIndexLimits()}, QdrantURL: qdrantURL, HTTPClient: http.DefaultClient,
		State: noState{}, Tasks: noTasks{}, RemoveObj: func(context.Context, string, string) error { return nil },
		CollectionLock: func(key string, _ time.Duration) Lock { return reg.lock(key, time.Second) },
		VisionLock:     func(key string, _ time.Duration) Lock { return reg.lock(key, visionWait) },
		LockTTL:        150 * time.Millisecond, LockRenewEvery: 50 * time.Millisecond, StopTimeout: 5 * time.Second,
	}
}

func idleQdrant(t *testing.T) (*httptest.Server, *recordingQdrant) {
	t.Helper()
	q := &recordingQdrant{upserted: make(chan struct{})}
	server := httptest.NewServer(q)
	t.Cleanup(server.Close)
	return server, q
}

// TestVisionLeaseOrderIsRunVisionTenant pins L26's order inside Index: the vision
// runtime lease, then the tenant lock; released in the reverse order. A range
// without vision never touches the vision lease.
func TestVisionLeaseOrderIsRunVisionTenant(t *testing.T) {
	server, _ := idleQdrant(t)
	reg := newMemLocks()
	sidecar := leaseSidecar(t, reg, server.URL, "/nonexistent/sidecar", time.Second)
	request, attempt := visionIndexInputs("t1")
	if _, err := sidecar.Index(context.Background(), request, attempt); err == nil {
		t.Fatal("the fake sidecar cannot start; Index must report it")
	}
	want := []string{"acquire fork_vision_runtime", "acquire forkindex_ragflow_t1", "release forkindex_ragflow_t1", "release fork_vision_runtime"}
	if got := reg.snapshot(); !reflect.DeepEqual(got, want) {
		t.Fatalf("lock events = %v, want %v", got, want)
	}

	text := newMemLocks()
	textSidecar := leaseSidecar(t, text, server.URL, "/nonexistent/sidecar", time.Second)
	textRequest, textAttempt := visionIndexInputs("t1")
	textRequest.Source, textRequest.ObjectKeys, textRequest.VisionModelConfig, textAttempt.Vision = nil, nil, nil, nil
	if _, err := textSidecar.Index(context.Background(), textRequest, textAttempt); err == nil {
		t.Fatal("the fake sidecar cannot start")
	}
	if got := text.snapshot(); !reflect.DeepEqual(got, []string{"acquire forkindex_ragflow_t1", "release forkindex_ragflow_t1"}) {
		t.Fatalf("text-only lock events = %v; want the tenant lock alone", got)
	}
}

// One cancel context: the vision lease is lost under a running call, and the
// call ends as a lost lease (no compensation, never a user stop).
func TestLostVisionLeaseStopsTheRange(t *testing.T) {
	server, q := idleQdrant(t)
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	reg := newMemLocks()
	vision := &flakyLock{}
	vision.renew.Store(true)
	sidecar := leaseSidecar(t, reg, server.URL, executable, time.Second)
	sidecar.VisionLock = func(key string, _ time.Duration) Lock { return &loggedLock{flakyLock: vision, reg: reg, name: key} }
	go func() {
		select {
		case <-q.upserted:
			vision.renew.Store(false)
		case <-time.After(20 * time.Second):
		}
	}()
	request, attempt := visionIndexInputs("t1")
	_, err = sidecar.Index(context.Background(), request, attempt)
	if !LeaseLost(context.Background(), err) {
		t.Fatalf("Index error = %v; want a lost lease", err)
	}
	if deletes := q.deletes(); len(deletes) != 0 {
		t.Fatalf("compensated after a lost vision lease: %v", deletes)
	}
}

type loggedLock struct {
	*flakyLock
	reg  *memLocks
	name string
}

func (l *loggedLock) AcquireWithin(context.Context) (bool, error) {
	l.reg.log("acquire " + l.name)
	return true, nil
}
func (l *loggedLock) Release(context.Context) bool { l.reg.log("release " + l.name); return true }

// TestVisionRuntimeExcludesTwoTenants pins the operator's rule: while one
// tenant's vision range runs, another tenant's vision range waits, and on
// timeout fails before it takes the tenant lock or touches Qdrant.
func TestVisionRuntimeExcludesTwoTenants(t *testing.T) {
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	reg := newMemLocks()
	serverA, qA := idleQdrant(t)
	serverB, qB := idleQdrant(t)
	first := leaseSidecar(t, reg, serverA.URL, executable, time.Second)
	second := leaseSidecar(t, reg, serverB.URL, "/nonexistent/sidecar", 150*time.Millisecond)

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	firstDone := make(chan error, 1)
	requestA, attemptA := visionIndexInputs("t1")
	go func() { _, err := first.Index(ctx, requestA, attemptA); firstDone <- err }()
	select {
	case <-qA.upserted:
	case <-time.After(20 * time.Second):
		t.Fatal("the first range never reached the gateway")
	}

	requestB, attemptB := visionIndexInputs("t2")
	if _, err := second.Index(context.Background(), requestB, attemptB); !errors.Is(err, ErrVisionRuntimeBusy) {
		t.Fatalf("second tenant's range: err = %v; want ErrVisionRuntimeBusy", err)
	}
	for _, event := range reg.snapshot() {
		if strings.Contains(event, "ragflow_t2") {
			t.Fatalf("the waiting range took its tenant lock: %v", reg.snapshot())
		}
	}
	if len(qB.paths) != 0 {
		t.Fatalf("the waiting range reached Qdrant: %v", qB.paths)
	}

	cancel()
	if err := <-firstDone; err == nil {
		t.Fatal("the cancelled first range must report it")
	}
	// The lease is free again.
	if _, err := second.Index(context.Background(), requestB, attemptB); errors.Is(err, ErrVisionRuntimeBusy) {
		t.Fatalf("after the first range ended: err = %v; want the lease acquired", err)
	}
	events := reg.snapshot()
	want := []string{"acquire fork_vision_runtime", "acquire forkindex_ragflow_t1"}
	if !reflect.DeepEqual(events[:2], want) || !strings.HasPrefix(strings.Join(events, ","), strings.Join(want, ",")) {
		t.Fatalf("lock events = %v", events)
	}
	if got := events[len(events)-4:]; !reflect.DeepEqual(got, []string{"acquire fork_vision_runtime", "acquire forkindex_ragflow_t2", "release forkindex_ragflow_t2", "release fork_vision_runtime"}) {
		t.Fatalf("the second range's lock events = %v", got)
	}
}

func TestIndexRefusesWhatItCannotRunSafely(t *testing.T) {
	server, _ := idleQdrant(t)
	reg := newMemLocks()
	sidecar := leaseSidecar(t, reg, server.URL, "/nonexistent/sidecar", time.Second)
	request, attempt := visionIndexInputs("t1")

	noLease := *sidecar
	noLease.VisionLock = nil
	if _, err := noLease.Index(context.Background(), request, attempt); err == nil || len(reg.snapshot()) != 0 {
		t.Fatalf("vision without a lease configured: err = %v, events = %v; want a refusal before any lock", err, reg.snapshot())
	}
	textOnlyRequest := request
	textOnlyRequest.VisionModelConfig = nil
	if _, err := sidecar.Index(context.Background(), textOnlyRequest, attempt); err == nil || len(reg.snapshot()) != 0 {
		t.Fatalf("a vision attempt with a text request: err = %v, events = %v", err, reg.snapshot())
	}
	textAttempt := attempt
	textAttempt.Vision = nil
	if _, err := sidecar.Index(context.Background(), request, textAttempt); err == nil || len(reg.snapshot()) != 0 {
		t.Fatalf("a vision request with a text attempt: err = %v, events = %v", err, reg.snapshot())
	}
}

// ---- settings record ----

func existsServer(t *testing.T, exists func() (int, bool)) *httptest.Server {
	return existsServerBody(t, func() (int, string) {
		status, ok := exists()
		return status, fmt.Sprintf(`{"result":{"exists":%t},"status":"ok"}`, ok)
	})
}

func existsServerBody(t *testing.T, reply func() (int, string)) *httptest.Server {
	t.Helper()
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet || r.URL.Path != "/collections/ragflow_t1_kb1_vision/exists" {
			http.Error(w, "unexpected "+r.Method+" "+r.URL.Path, http.StatusTeapot)
			return
		}
		status, body := reply()
		w.WriteHeader(status)
		_, _ = fmt.Fprint(w, body)
	}))
	t.Cleanup(server.Close)
	return server
}

type settingsRecord struct {
	record  map[string]string
	writes  []map[string]string
	readErr error
}

func (s *settingsRecord) attempt() *VisionAttempt {
	return &VisionAttempt{Collection: "ragflow_t1_kb1_vision",
		Recorded: func(context.Context) (map[string]string, error) { return s.record, s.readErr },
		Record: func(_ context.Context, snapshot map[string]string) error {
			s.record = snapshot
			s.writes = append(s.writes, snapshot)
			return nil
		}}
}

func TestVisionSettingsGate(t *testing.T) {
	snapshot := visionSettings().Map()
	exists := true
	status := http.StatusOK
	server := existsServer(t, func() (int, bool) { return status, exists })
	sidecar := &ProcessSidecar{QdrantURL: server.URL, HTTPClient: server.Client()}
	run := func(rec *settingsRecord, snap map[string]string) error {
		return sidecar.visionSettingsGate(rec.attempt())(context.Background(), snap)
	}

	// No collection yet: the snapshot is recorded; a record a failed create
	// left behind is replaced.
	exists = false
	first := &settingsRecord{}
	if err := run(first, snapshot); err != nil || !reflect.DeepEqual(first.record, snapshot) {
		t.Fatalf("first create: err = %v, record = %v", err, first.record)
	}
	stale := &settingsRecord{record: map[string]string{"vision_quantization": "binary"}}
	if err := run(stale, snapshot); err != nil || !reflect.DeepEqual(stale.record, snapshot) {
		t.Fatalf("create after a failed create: err = %v, record = %v", err, stale.record)
	}

	// An existing collection is compared with the record, never recorded.
	exists = true
	if err := run(first, snapshot); err != nil || len(first.writes) != 1 {
		t.Fatalf("matching record: err = %v, writes = %d", err, len(first.writes))
	}
	for _, key := range []string{"vision_quantization", "vision_sparse_mode", "vision_sparse_model_id", "vision_retrieval_id"} {
		changed := map[string]string{}
		for k, v := range snapshot {
			changed[k] = v
		}
		changed[key] = "different"
		err := run(&settingsRecord{record: snapshot}, changed)
		var mismatch *VisionSettingsMismatch
		if !errors.As(err, &mismatch) || mismatch.Key != key || mismatch.Recorded != snapshot[key] || mismatch.Requested != "different" {
			t.Errorf("%s changed: err = %v; want a mismatch naming it", key, err)
		}
	}
	unrecorded := &settingsRecord{}
	if err := run(unrecorded, snapshot); !errors.Is(err, ErrVisionSettingsUnrecorded) || len(unrecorded.writes) != 0 {
		t.Fatalf("existing collection without a record: err = %v, writes = %d; want a refusal, nothing recorded", err, len(unrecorded.writes))
	}
	partial := &settingsRecord{record: map[string]string{"vision_quantization": "int8"}}
	if err := run(partial, snapshot); err == nil {
		t.Fatal("a record missing keys must not match")
	}
	if err := run(&settingsRecord{readErr: errors.New("db down")}, snapshot); err == nil {
		t.Fatal("an unreadable record must refuse")
	}

	// Qdrant failures refuse and record nothing, whatever the body says.
	exists = false
	status = http.StatusInternalServerError
	failing := &settingsRecord{}
	if err := run(failing, snapshot); err == nil || len(failing.writes) != 0 {
		t.Fatalf("exists check failed: err = %v, writes = %d", err, len(failing.writes))
	}
	for name, body := range map[string]string{"no result": `{"status":"ok"}`, "no exists": `{"result":{}}`, "not json": `<html>`} {
		odd := existsServerBody(t, func() (int, string) { return http.StatusOK, body })
		gate := (&ProcessSidecar{QdrantURL: odd.URL, HTTPClient: odd.Client()}).visionSettingsGate
		rec := &settingsRecord{}
		if err := gate(rec.attempt())(context.Background(), snapshot); err == nil || len(rec.writes) != 0 {
			t.Errorf("%s: err = %v, writes = %d; want a refusal that records nothing", name, err, len(rec.writes))
		}
	}
}

// TestNewGatewayWiresTheVisionRoutes pins that the attempt's callbacks reach
// the gateway: the canonical objects are readable and nothing else is, a page
// unit's image is stored through the attempt, and the settings gate is the
// record-or-check above.
func TestNewGatewayWiresTheVisionRoutes(t *testing.T) {
	server := existsServer(t, func() (int, bool) { return http.StatusOK, false })
	sidecar := &ProcessSidecar{QdrantURL: server.URL, HTTPClient: server.Client(), State: noState{}, Tasks: noTasks{},
		RemoveObj: func(context.Context, string, string) error { return nil }}
	_, attempt := visionIndexInputs("t1")
	attempt.Objects = [][2]string{{"kb1", "canon"}}
	// A second row with a source block adds a structural unit to the set.
	attempt.Chunks = append(attempt.Chunks, json.RawMessage(`{"id":"1a2b3c4d5e6f7a8b","source_blocks_json":[{"id":"b1","text":"t","positions":[[2,0,1,0,1]]}]}`))
	var puts []string
	var recorded []map[string]string
	attempt.Vision.PutObject = func(_ context.Context, bucket, key string, body []byte) error {
		puts = append(puts, bucket+"/"+key+"/"+string(body))
		return nil
	}
	attempt.Vision.GetObject = func(_ context.Context, bucket, key string) ([]byte, error) {
		return []byte("bytes:" + bucket + "/" + key), nil
	}
	attempt.Vision.Record = func(_ context.Context, snapshot map[string]string) error {
		recorded = append(recorded, snapshot)
		return nil
	}
	gateway, err := sidecar.newGateway(attempt, func() bool { return false })
	if err != nil {
		t.Fatal(err)
	}
	front := httptest.NewServer(gateway)
	defer front.Close()
	do := func(method, path, body string) (int, string) {
		req, _ := http.NewRequest(method, front.URL+path, strings.NewReader(body))
		resp, err := front.Client().Do(req)
		if err != nil {
			t.Fatal(err)
		}
		defer resp.Body.Close()
		var sb strings.Builder
		buf := make([]byte, 512)
		for {
			n, err := resp.Body.Read(buf)
			sb.Write(buf[:n])
			if err != nil {
				break
			}
		}
		return resp.StatusCode, sb.String()
	}
	if code, body := do(http.MethodGet, "/objects/get?bucket=kb1&key=canon", ""); code != 200 || body != "bytes:kb1/canon" {
		t.Fatalf("get a canonical object = %d %q", code, body)
	}
	if code, _ := do(http.MethodGet, "/objects/get?bucket=kb1&key=other", ""); code == 200 {
		t.Fatal("an object outside the range's canonical set was readable")
	}
	// The units are the pages of (1, 3], the two chunks' region units and the
	// structural unit of the block; every one but the region units takes an
	// image through /objects/put.
	units := gateway.VisionUnits()
	jpeg := "\xff\xd8\xff\xe0jpeg"
	var stored []string
	for _, unit := range units {
		if code, _ := do(http.MethodPost, "/objects/put?bucket=kb1&key="+unit, jpeg); code == 200 {
			stored = append(stored, "kb1/"+unit+"/"+jpeg)
		}
	}
	if len(units) != 5 || len(stored) != 3 || !reflect.DeepEqual(puts, stored) {
		t.Fatalf("units = %v, stored = %v, puts = %v; want the page and structural images stored through the attempt", units, stored, puts)
	}
	if err := gateway.VisionSettings(context.Background(), visionSettings().Map()); err != nil || len(recorded) != 1 {
		t.Fatalf("settings gate: err = %v, recorded = %v; want the first snapshot recorded", err, recorded)
	}
}

// TestNewGatewayCarriesPageUnits pins that newGateway copies PageUnits: on the
// fork's non-PDF sentinel range an attempt without page units builds a gateway
// with region units only, and the same range with page units is refused.
func TestNewGatewayCarriesPageUnits(t *testing.T) {
	server := existsServer(t, func() (int, bool) { return http.StatusOK, false })
	sidecar := &ProcessSidecar{QdrantURL: server.URL, HTTPClient: server.Client(), State: noState{}, Tasks: noTasks{},
		RemoveObj: func(context.Context, string, string) error { return nil }}
	_, attempt := visionIndexInputs("t1")
	attempt.Vision.FromPage, attempt.Vision.ToPage, attempt.Vision.PageUnits = 0, 100000000, false
	gateway, err := sidecar.newGateway(attempt, func() bool { return false })
	if err != nil {
		t.Fatal(err)
	}
	if units := gateway.VisionUnits(); len(units) != 1 {
		t.Fatalf("units = %v; want the one region unit", units)
	}
	attempt.Vision.PageUnits = true
	if _, err := sidecar.newGateway(attempt, func() bool { return false }); err == nil {
		t.Fatal("a sentinel range with page units was admitted")
	}
}

// TestVisionModelIDIsTheResolvedTenantModel pins Gate F F13's write-time
// check: the reference resolves as the run resolves it, and its tenant_model
// id is what the dataset route stores as tenant_vision_retrieval_id; a
// reference the run refuses is refused here too.
func TestVisionModelIDIsTheResolvedTenantModel(t *testing.T) {
	db := modelDB(t)
	seedVisionModel(t, db, modelRows{})
	id, err := VisionModelResolver{DB: db}.VisionModelID(context.Background(), "t1", visionRef)
	if err != nil || id != "m1" {
		t.Fatalf("VisionModelID = %q, %v; want m1", id, err)
	}
	if _, err := (VisionModelResolver{DB: db}).VisionModelID(context.Background(), "t1", "jina-embeddings-v4@HuggingFace"); !errors.Is(err, ErrVisionLegacyModel) {
		t.Fatalf("legacy ref = %v", err)
	}
	if _, err := (VisionModelResolver{DB: db}).VisionModelID(context.Background(), "t2", visionRef); err == nil {
		t.Fatal("another tenant's model resolved")
	}
}
