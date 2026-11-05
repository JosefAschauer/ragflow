package labdata

import (
	"strings"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/entity"
)

func TestMapDocument(t *testing.T) {
	doc, err := mapDocument(fixtureDocumentRow(), 50)
	if err != nil {
		t.Fatal(err)
	}
	if doc.ParserID != "general" || doc.ChunkNum != 50 || doc.TokenNum != 17947 || doc.Progress != 1 || doc.PipelineID != nil {
		t.Fatalf("document %+v", doc)
	}
	if doc.ParserConfig["chunk_token_num"].(interface{ String() string }).String() != "512" {
		t.Fatalf("parser_config not verbatim: %v", doc.ParserConfig)
	}
	if doc.ProcessBeginAt == nil || doc.ProcessBeginAt.Year() != 2026 || *doc.CreateTime != 1789723100000 || doc.Thumbnail == nil {
		t.Fatalf("times/thumbnail %+v", doc)
	}
	// P36 (design r2 Q5): the production row's enrichment stamp ("2" in the fixture) is dropped, so the
	// lab's enrichment follow-up runs on the re-parsed points; the manifest text names the column and why.
	if doc.ArtifactEnrichmentVersion != nil {
		t.Fatalf("artifact_enrichment_version copied: %q", *doc.ArtifactEnrichmentVersion)
	}
	if text := ColumnMaps["document"]; !strings.Contains(text, "drop artifact_enrichment_version on purpose") ||
		!strings.Contains(text, "re-parsed in the lab") {
		t.Fatalf("manifest text does not name the dropped stamp and the reason: %q", text)
	}
	for name, mutate := range map[string]func(Row){
		"unparsed":        func(r Row) { v := "0"; r["run"] = &v },
		"in progress":     func(r Row) { v := "0.5"; r["progress"] = &v },
		"custom pipeline": func(r Row) { v := "abc"; r["pipeline_id"] = &v },
		"unknown column":  func(r Row) { v := "x"; r["new_production_column"] = &v },
		"missing column":  func(r Row) { delete(r, "suffix") },
	} {
		r := fixtureDocumentRow()
		mutate(r)
		if _, err := mapDocument(r, 1); err == nil {
			t.Errorf("%s accepted", name)
		}
	}
}

func TestMapKnowledgebase(t *testing.T) {
	config, err := labKnowledgebaseParserConfig("general", "")
	if err != nil {
		t.Fatal(err)
	}
	kb, err := mapKnowledgebase(fixtureKnowledgebaseRow(), KBCounts{DocNum: 17, ChunkNum: 15923, TokenNum: 123}, config)
	if err != nil {
		t.Fatal(err)
	}
	if kb.ParserID != "general" || kb.DocNum != 17 || kb.ChunkNum != 15923 || kb.TokenNum != 123 || kb.RaptorTaskID != nil || kb.Status == nil || *kb.Status != "1" {
		t.Fatalf("kb %+v", kb)
	}
	if kb.TenantEmbdID == nil || *kb.TenantEmbdID != "2c388462a7a111f19b903bcfa63b3c9b" || kb.EmbdID != "2c388462a7a111f19b903bcfa63b3c9b" {
		t.Fatalf("embedding refs %+v", kb)
	}
	// The create path's component-scoped shape (rc2: parent_child lives on the
	// chunker node, no flat key).
	for _, key := range []string{"File", "Parser:HipSignsRhyme", "Extractor:AutoExtractDefault", "GeneralChunker:SixApplesFall", "Tokenizer:LegalReadersDecide"} {
		if _, ok := config[key]; !ok {
			t.Errorf("parser_config lacks %s: %v", key, sortedKeys(config))
		}
	}
	for _, flatKey := range []string{"chunk_token_num", "parent_child"} {
		if _, ok := config[flatKey]; ok {
			t.Errorf("flat key %s in knowledgebase.parser_config", flatKey)
		}
	}
	chunker, _ := config["GeneralChunker:SixApplesFall"].(map[string]any)
	if pc, _ := chunker["parent_child"].(map[string]any); pc["use_parent_child"] != false {
		t.Errorf("chunker parent_child %v", chunker["parent_child"])
	}
	extractor, _ := config["Extractor:AutoExtractDefault"].(map[string]any)
	meta, _ := extractor["metadata"].(map[string]any)
	if meta["enabled"] != false {
		t.Errorf("extractor metadata %v", extractor)
	}
	if _, has := config["metadata"]; has {
		t.Error("dataset metadata list kept")
	}
	withLLM, _ := labKnowledgebaseParserConfig("general", "lab-chat-stub@chat-stub@OpenAI-API-Compatible")
	if withLLM["Extractor:AutoExtractDefault"].(map[string]any)["llm_id"] != "lab-chat-stub@chat-stub@OpenAI-API-Compatible" {
		t.Error("tenant llm not applied to the extractor")
	}
	r := fixtureKnowledgebaseRow()
	v := "canvas"
	r["pipeline_id"] = &v
	if _, err := mapKnowledgebase(r, KBCounts{}, config); err == nil {
		t.Error("pipeline dataset accepted")
	}
	// inv-230 (r36): a production row carrying structure_published maps; the column is dropped, not copied.
	r = fixtureKnowledgebaseRow()
	published := `[{"template_id":"t1","compile_kwd":"tree","kind":"tree"}]`
	r["structure_published"] = &published
	if _, err := mapKnowledgebase(r, KBCounts{}, config); err != nil {
		t.Errorf("structure_published row refused: %v", err)
	}
	r = fixtureKnowledgebaseRow()
	r["brand_new"] = &v
	if _, err := mapKnowledgebase(r, KBCounts{}, config); err == nil {
		t.Error("unknown column accepted")
	}
}

func TestMapIdentityAndModels(t *testing.T) {
	tenant, err := mapTenant(fixtureTenantRow())
	if err != nil {
		t.Fatal(err)
	}
	if tenant.ParserIDs != labParserIDs || tenant.Credit != 512 || *tenant.Name != "Joe's Kingdom" {
		t.Fatalf("tenant %+v", tenant)
	}
	user, err := mapUser(fixtureUserRow())
	if err != nil {
		t.Fatal(err)
	}
	if user.Email != LabEmail || user.Password != nil || user.AccessToken != nil || user.Nickname != "Joe" || *user.IsSuperuser || *user.LoginChannel != "password" {
		t.Fatalf("user %+v", user)
	}
	leaked := fixtureUserRow()
	pw := "hash"
	leaked["password"] = &pw
	if _, err := mapUser(leaked); err == nil {
		t.Fatal("exported password accepted")
	}
	ut, err := mapUserTenant(fixtureUserTenantRow(), TenantDefaults{LLMID: "lab-chat-stub@chat-stub@OpenAI-API-Compatible"})
	if err != nil || ut.Role != "owner" || ut.LLMID != "lab-chat-stub@chat-stub@OpenAI-API-Compatible" || ut.EmbdID != "" || ut.TenantEmbdID != nil {
		t.Fatalf("user_tenant %+v %v", ut, err)
	}
	inst, err := mapInstance(fixtureInstanceRow())
	if err != nil {
		t.Fatal(err)
	}
	if inst.Extra != `{"base_url":"http://model-egress:18080"}` || inst.APIKey != "" || inst.InstanceName != "default" || inst.ID != "290fe40f604311f1a650e1f56dd3f4e6" {
		t.Fatalf("instance %+v", inst)
	}
	withKey := fixtureInstanceRow()
	withKey["api_key"] = &pw
	if _, err := mapInstance(withKey); err == nil {
		t.Fatal("exported api_key accepted")
	}
	extraHost := fixtureInstanceRow()
	hostExtra := `{"base_url": "http://jina-hf-runtime:8080", "fallback": "http://jina-hf-runtime:8081"}`
	extraHost["extra"] = &hostExtra
	if _, err := mapInstance(extraHost); err == nil {
		t.Fatal("an instance extra keeping a production endpoint was accepted")
	}
	other := fixtureInstanceRow()
	name := "embedder-80"
	other["instance_name"] = &name
	if _, err := mapInstance(other); err == nil {
		t.Fatal("an instance other than default was accepted")
	}
	model, err := mapTenantModel(fixtureTenantModelRow())
	if err != nil || model.Extra != `{"max_tokens": 4096}` || model.ModelType != 130 {
		t.Fatalf("model %+v %v", model, err)
	}
	hosted := fixtureTenantModelRow()
	extra := `{"base_url": "http://jina-hf-runtime:8080"}`
	hosted["extra"] = &extra
	if _, err := mapTenantModel(hosted); err == nil {
		t.Fatal("a model extra naming a production host was accepted")
	}
	if err := assertNoProductionHost(`{"base_url": "http://model-egress:18080"}`); err != nil {
		t.Fatal(err)
	}
	for _, extra := range []string{`{"api_base": "jina-hf-runtime:8000"}`, `{"nested": {"urls": ["https://api.example.com/v1"]}}`, `{"base_url": "http://172.18.0.9:9997"}`} {
		if err := assertNoProductionHost(extra); err == nil {
			t.Errorf("%s accepted", extra)
		}
	}
	setting, err := mapSystemSetting(fixtureSystemSettingRow())
	if err != nil || !strings.HasPrefix(setting.Name, "qdrant.text_lexical_migration.") {
		t.Fatalf("setting %+v %v", setting, err)
	}
	provider, err := mapProvider(fixtureProviderRow())
	if err != nil || provider.ProviderName != "HuggingFace" {
		t.Fatalf("provider %+v %v", provider, err)
	}
	for _, r := range fixtureFileRows() {
		if _, err := mapFile(r); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := mapFile2Document(fixtureFile2DocumentRow()); err != nil {
		t.Fatal(err)
	}
	if canonicalParserID("naive") != "general" || canonicalParserID("book") != "book" {
		t.Fatal("parser id canonicalization")
	}
}

func TestVisionSettingsFor(t *testing.T) {
	var vision map[string]any
	if err := readJSON("../testdata/vision_collection_info.json", &vision); err != nil {
		t.Fatal(err)
	}
	flat, _ := flatParserConfig(fixtureKnowledgebaseRow(), "knowledgebase")
	settings, err := visionSettingsFor(flat, vision)
	if err != nil {
		t.Fatal(err)
	}
	want := map[string]string{"vision_quantization": "none", "vision_sparse_mode": "sentence_transformers", "vision_sparse_model_id": "naver/splade-v3-distilbert", "vision_retrieval_id": "jinaai/jina-embeddings-v4@default@HuggingFace"}
	for k, v := range want {
		if settings[k] != v {
			t.Errorf("%s = %q, want %q", k, settings[k], v)
		}
	}
	if len(settings) != 4 {
		t.Errorf("settings %v", settings)
	}
	quantized := cloneMap(flat)
	quantized["vision_quantization"] = "int8"
	if _, err := visionSettingsFor(quantized, vision); err == nil {
		t.Error("int8 accepted against an unquantized collection")
	}
	noSparse := cloneMap(flat)
	noSparse["vision_sparse_mode"] = "off"
	if _, err := visionSettingsFor(noSparse, vision); err == nil {
		t.Error("sparse off accepted against a collection with a sparse vector")
	}
	disabled := cloneMap(flat)
	disabled["enable_vision_rag"] = false
	if _, err := visionSettingsFor(disabled, vision); err == nil {
		t.Error("vision disabled accepted")
	}
}

func TestFinishedParseMirrorsTheRunner(t *testing.T) {
	doc, _ := mapDocument(fixtureDocumentRow(), 52)
	kb := &entity.Knowledgebase{ID: fixtureKB, TenantID: fixtureTenant}
	record := finishedParse(doc, kb, "task0000000000000000000000000001", "log00000000000000000000000000001", "copied", time.Now())
	if record.Task.Status != common.COMPLETED || record.Task.UserID != fixtureTenant || record.Task.DatasetID != fixtureKB || record.Task.ComponentTotal != 2 || *record.Task.PipelineLogID != record.Log.ID || record.Task.Schema != nil {
		t.Fatalf("task %+v", record.Task)
	}
	log := record.Log
	if log.OperationStatus != "3" || log.TaskType != "Parse" || *log.RunCount != 1 || log.Progress != 1 || log.SourceFrom != "webdav" || *log.PipelineTitle != "general" || log.ParserID != "general" || log.DocumentSuffix != "epub" || log.DocumentType != "pdf" || log.Avatar == nil || log.PipelineID != nil || len(log.DSL) != 0 || *log.Status != "1" {
		t.Fatalf("log %+v", log)
	}
	if log.ProcessBeginAt == nil || log.ProcessDuration != 550326 {
		t.Fatalf("log timing %+v", log)
	}
	lifecycle, messages, terminal := 0, 0, 0
	for _, e := range record.Events {
		switch e["event_type"] {
		case 0:
			lifecycle++
			if e["component"] == "" || e["phase"] != 1 {
				t.Errorf("lifecycle event %v", e)
			}
		case 1:
			messages++
		case 2:
			terminal++
			if e["message"] != "Task completed." {
				t.Errorf("terminal %v", e)
			}
		}
	}
	if lifecycle != record.Task.ComponentTotal || messages != 2 || terminal != 1 || len(record.Events) != 5 {
		t.Fatalf("events lifecycle=%d messages=%d terminal=%d", lifecycle, messages, terminal)
	}
}
