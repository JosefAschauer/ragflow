package dataset

import (
	"encoding/json"
	"reflect"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
)

func forkProfileText(t *testing.T, kbID string) string {
	t.Helper()
	var texts []string
	if err := dao.DB.Table("fork_dataset_profile").Where("kb_id = ?", kbID).Pluck("parser_config", &texts).Error; err != nil || len(texts) != 1 {
		t.Fatalf("profile of %s: %v, %v", kbID, texts, err)
	}
	return texts[0]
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

	result, code, err := svc.GetDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), forkID)
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("GetDataset = %d, %v", code, err)
	}
	if result["fork_profile"] != entity.ForkProfileV1 || result["chunk_method"] != "naive" {
		t.Fatalf("fork_profile = %#v, chunk_method = %#v; want the marker and the fork's id", result["fork_profile"], result["chunk_method"])
	}
	if got, _ := json.Marshal(result["fork_parser_config"]); string(got) != `{"layout_recognize":"Docling","w":2.0}` {
		t.Fatalf("fork_parser_config = %s", got)
	}
	if !reflect.DeepEqual(result["parser_config"], entity.JSONMap{"chunk_token_num": float64(128)}) {
		t.Fatalf("parser_config = %#v, want the upstream column", result["parser_config"])
	}

	result, _, err = svc.GetDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), plainID)
	if err != nil {
		t.Fatal(err)
	}
	for _, key := range []string{"fork_profile", "fork_parser_config", "chunk_method"} {
		if _, ok := result[key]; ok {
			t.Fatalf("non-fork dataset carries %s", key)
		}
	}
}
