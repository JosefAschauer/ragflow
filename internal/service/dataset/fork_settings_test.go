package dataset

import (
	"encoding/json"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forksettings"
	"ragflow/internal/service"
)

func forkProfileText(t *testing.T, kbID string) string {
	t.Helper()
	var texts []string
	if err := dao.DB.Table("fork_dataset_profile").Where("kb_id = ?", kbID).Pluck("parser_config", &texts).Error; err != nil || len(texts) != 1 {
		t.Fatalf("profile of %s: %v, %v", kbID, texts, err)
	}
	return texts[0]
}

// TestCreateDatasetStoresTheForksFullConfig pins Gate F F3 at create: a fork
// dataset's profile holds create_with_name's config for the method in the
// fork's vocabulary (Go stores general, the fork computes naive), the
// requested flat keys over the defaults, the tenant's llm_id, the lab's
// sparse defaults (ProductionEnv, F12); component-scoped keys stay upstream.
func TestCreateDatasetStoresTheForksFullConfig(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertCreateDatasetTenant(t, "tenant-1")
	svc := testDatasetCreateService(t)
	svc.docEngine = qdrantTypedDocEngine{}
	chunkMethod := "naive"
	parseType := 1

	result, code, err := svc.CreateDataset(t.Context(), &service.CreateDatasetRequest{
		Name: "ds-fork", ParserID: &chunkMethod, ParseType: &parseType,
	}, "tenant-1")
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("CreateDataset = %d, %v", code, err)
	}
	kbID := result["id"].(string)
	var kb entity.Knowledgebase
	if err := db.Where("id = ?", kbID).First(&kb).Error; err != nil || kb.ParserID != "general" {
		t.Fatalf("stored parser_id = %q, %v; want Go's general", kb.ParserID, err)
	}
	want, err := forksettings.DatasetParserConfig("naive", map[string]any{}, "llm-default", forksettings.ProductionEnv())
	if err != nil {
		t.Fatal(err)
	}
	wantText, _ := json.Marshal(want)
	if got := forkProfileText(t, kbID); got != string(wantText) {
		t.Fatalf("profile config =\n%s\nwant\n%s", got, wantText)
	}
	stored, _ := forksettings.DecodeConfig([]byte(forkProfileText(t, kbID)))
	if stored["llm_id"] != "llm-default" || stored["vision_sparse_mode"] != "sentence_transformers" || stored["layout_recognize"] != "DeepDOC" {
		t.Fatalf("profile config misses the fork's defaults: %v", stored)
	}

	result, code, err = svc.CreateDataset(t.Context(), &service.CreateDatasetRequest{
		Name: "ds-fork-config", ParserID: &chunkMethod, ParseType: &parseType,
		ParserConfig: map[string]interface{}{"chunk_token_num": float64(1024)},
	}, "tenant-1")
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("CreateDataset with parser_config = %d, %v", code, err)
	}
	stored, _ = forksettings.DecodeConfig([]byte(forkProfileText(t, result["id"].(string))))
	if stored["chunk_token_num"] != json.Number("1024") {
		t.Fatalf("requested chunk_token_num = %#v, want 1024 over the default", stored["chunk_token_num"])
	}
	for key := range stored {
		if strings.Contains(key, ":") {
			t.Fatalf("component-scoped key %q reached the fork config", key)
		}
	}
}

// TestForkProfileParserConfigLeavesUpstreamKeysOut pins the create helper the
// route slice feeds: component-scoped keys stay out, flat keys go in, and a
// request llm_id suppresses the tenant's.
func TestForkProfileParserConfigLeavesUpstreamKeysOut(t *testing.T) {
	got, err := forkProfileParserConfig("general", map[string]interface{}{
		"Parser:Abc": map[string]interface{}{"x": 1}, "llm_id": "own", "chunk_token_num": float64(256),
	}, "tenant-chat")
	if err != nil {
		t.Fatal(err)
	}
	if _, ok := got["Parser:Abc"]; ok || got["llm_id"] != "own" || got["chunk_token_num"] != json.Number("256") {
		t.Fatalf("config = %v", got)
	}
}

// TestCreateDatasetRefusesAudioBeforeWriting pins F-SET-11 at create (plan
// v2.3 V22-4): the fork has no audio defaults, so the lab refuses by name and
// writes no dataset row.
func TestCreateDatasetRefusesAudioBeforeWriting(t *testing.T) {
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertCreateDatasetTenant(t, "tenant-1")
	svc := testDatasetCreateService(t)
	svc.docEngine = qdrantTypedDocEngine{}
	chunkMethod := "audio"
	parseType := 1
	_, code, err := svc.CreateDataset(t.Context(), &service.CreateDatasetRequest{
		Name: "ds-audio", ParserID: &chunkMethod, ParseType: &parseType,
	}, "tenant-1")
	if err == nil || code != common.CodeDataError || !strings.Contains(err.Error(), "F-SET-11") {
		t.Fatalf("audio create = %d, %v; want the named F-SET-11 refusal", code, err)
	}
	var n int64
	if err := db.Model(&entity.Knowledgebase{}).Count(&n).Error; err != nil || n != 0 {
		t.Fatalf("knowledgebase rows = %d, %v; want none", n, err)
	}
}

// TestGetDatasetAddsTheForkConfig pins Gate F F3/F15 on GET: a fork dataset
// adds fork_profile and fork_parser_config (number tokens kept), parser_config
// stays the upstream column; other datasets carry neither key.
func TestGetDatasetAddsTheForkConfig(t *testing.T) {
	db := setupDatasetUpdateTestDB(t)
	pushServiceDB(t, db)
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	forkID := "11111111111141118111111111111111"
	plainID := "22222222222242228222222222222222"
	insertDatasetUpdateKB(t, forkID, "tenant-1", "Fork")
	insertDatasetUpdateKB(t, plainID, "tenant-1", "Plain")
	if err := db.Create(&entity.ForkDatasetProfile{KbID: forkID, Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", `{"w":2.0,"layout_recognize":"Docling"}`, forkID).Error; err != nil {
		t.Fatal(err)
	}
	svc := testDatasetUpdateService(t)

	result, code, err := svc.GetDataset(t.Context(), forkID, "tenant-1")
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("GetDataset = %d, %v", code, err)
	}
	if result["fork_profile"] != entity.ForkProfileV1 {
		t.Fatalf("fork_profile = %#v", result["fork_profile"])
	}
	if got, _ := json.Marshal(result["fork_parser_config"]); string(got) != `{"layout_recognize":"Docling","w":2.0}` {
		t.Fatalf("fork_parser_config = %s", got)
	}
	if !reflect.DeepEqual(result["parser_config"], entity.JSONMap{"chunk_token_num": float64(128)}) {
		t.Fatalf("parser_config = %#v, want the upstream column", result["parser_config"])
	}

	result, _, err = svc.GetDataset(t.Context(), plainID, "tenant-1")
	if err != nil {
		t.Fatal(err)
	}
	for _, key := range []string{"fork_profile", "fork_parser_config"} {
		if _, ok := result[key]; ok {
			t.Fatalf("non-fork dataset carries %s", key)
		}
	}
}
