package dao

import (
	"reflect"
	"testing"

	"ragflow/internal/entity"
)

// TestForkProfileDeleteScopes pins that dataset and document deletes remove
// exactly their own fork rows (rebase invariant L18).
func TestForkProfileDeleteScopes(t *testing.T) {
	db := setupTaskTestDB(t)
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}, &entity.ForkDocumentConfig{}, &entity.ForkObjectInventory{}); err != nil {
		t.Fatal(err)
	}
	ctx := t.Context()
	dao := NewForkProfileDAO()
	for _, kb := range []string{"kb-1", "kb-2"} {
		if err := dao.Create(ctx, db, &entity.ForkDatasetProfile{KbID: kb, Profile: entity.ForkProfileV1}); err != nil {
			t.Fatal(err)
		}
	}
	for doc, kb := range map[string]string{"doc-1": "kb-1", "doc-2": "kb-1", "doc-3": "kb-2"} {
		if err := db.Create(&entity.ForkDocumentConfig{DocID: doc, KbID: kb}).Error; err != nil {
			t.Fatal(err)
		}
	}
	if profile, err := dao.Get(ctx, db, "missing"); err != nil || profile != nil {
		t.Fatalf("absent profile = %+v, %v; want nil, nil", profile, err)
	}

	if err := dao.DeleteDocumentConfigs(ctx, db, []string{"doc-2"}); err != nil {
		t.Fatal(err)
	}
	if row, _ := dao.GetDocumentConfig(ctx, db, "doc-2"); row != nil {
		t.Fatal("document config survived its document delete")
	}
	if row, _ := dao.GetDocumentConfig(ctx, db, "doc-1"); row == nil {
		t.Fatal("document delete removed another document's config")
	}

	if err := dao.DeleteByDataset(ctx, db, "kb-1"); err != nil {
		t.Fatal(err)
	}
	if profile, _ := dao.Get(ctx, db, "kb-1"); profile != nil {
		t.Fatal("profile survived its dataset delete")
	}
	if row, _ := dao.GetDocumentConfig(ctx, db, "doc-1"); row != nil {
		t.Fatal("dataset delete left a document config")
	}
	if profile, _ := dao.Get(ctx, db, "kb-2"); profile == nil {
		t.Fatal("dataset delete removed another dataset's profile")
	}
	if row, _ := dao.GetDocumentConfig(ctx, db, "doc-3"); row == nil {
		t.Fatal("dataset delete removed another dataset's document config")
	}
}

// TestForkProfileVisionSettingsRecord pins the create-time vision settings
// column: absent until recorded, replaced by a later record, scoped to the
// dataset, and gone with the profile.
func TestForkProfileVisionSettingsRecord(t *testing.T) {
	db := setupTaskTestDB(t)
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}, &entity.ForkDocumentConfig{}, &entity.ForkObjectInventory{}); err != nil {
		t.Fatal(err)
	}
	ctx := t.Context()
	dao := NewForkProfileDAO()
	for _, kb := range []string{"kb-1", "kb-2"} {
		if err := dao.Create(ctx, db, &entity.ForkDatasetProfile{KbID: kb, Profile: entity.ForkProfileV1}); err != nil {
			t.Fatal(err)
		}
	}
	if got, err := dao.GetVisionSettings(ctx, db, "kb-1"); err != nil || got != nil {
		t.Fatalf("unrecorded settings = %v, %v; want nil, nil", got, err)
	}
	first := map[string]string{"vision_quantization": "int8", "vision_sparse_mode": "off", "vision_sparse_model_id": "", "vision_retrieval_id": "m@i@p"}
	if err := dao.SetVisionSettings(ctx, db, "kb-1", first); err != nil {
		t.Fatal(err)
	}
	if got, err := dao.GetVisionSettings(ctx, db, "kb-1"); err != nil || !reflect.DeepEqual(got, first) {
		t.Fatalf("recorded = %v, %v; want %v", got, err, first)
	}
	if got, _ := dao.GetVisionSettings(ctx, db, "kb-2"); got != nil {
		t.Fatalf("another dataset's settings = %v; want none", got)
	}
	second := map[string]string{"vision_quantization": "binary", "vision_sparse_mode": "off", "vision_sparse_model_id": "", "vision_retrieval_id": "m@i@p"}
	if err := dao.SetVisionSettings(ctx, db, "kb-1", second); err != nil {
		t.Fatal(err)
	}
	if got, _ := dao.GetVisionSettings(ctx, db, "kb-1"); !reflect.DeepEqual(got, second) {
		t.Fatalf("replaced = %v; want %v", got, second)
	}
	if err := dao.SetVisionSettings(ctx, db, "missing", first); err == nil {
		t.Fatal("recording settings for a dataset without a profile must fail")
	}
	if _, err := dao.GetVisionSettings(ctx, db, "missing"); err == nil {
		t.Fatal("reading settings of a dataset without a profile must fail")
	}
	if err := db.Model(&entity.ForkDatasetProfile{}).Where("kb_id = ?", "kb-2").Update("vision_settings", entity.JSONMap{"vision_quantization": 5}).Error; err != nil {
		t.Fatal(err)
	}
	if _, err := dao.GetVisionSettings(ctx, db, "kb-2"); err == nil {
		t.Fatal("a recorded setting that is not a string must be an error, not coerced")
	}
	if err := dao.DeleteByDataset(ctx, db, "kb-1"); err != nil {
		t.Fatal(err)
	}
	if _, err := dao.GetVisionSettings(ctx, db, "kb-1"); err == nil {
		t.Fatal("the record survived its dataset's delete")
	}
}

// TestForkProfileMigrationAddsTheVisionSettingsColumn pins that a lab database
// created before the column existed gains it through the ordinary migration.
func TestForkProfileMigrationAddsTheVisionSettingsColumn(t *testing.T) {
	db := setupTaskTestDB(t)
	if err := db.Exec("CREATE TABLE fork_dataset_profile (kb_id varchar(32) PRIMARY KEY, profile varchar(32) NOT NULL, parser_config longtext, create_time integer, create_date datetime, update_time integer, update_date datetime)").Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("INSERT INTO fork_dataset_profile (kb_id, profile) VALUES ('kb-old', ?)", entity.ForkProfileV1).Error; err != nil {
		t.Fatal(err)
	}
	if db.Migrator().HasColumn(&entity.ForkDatasetProfile{}, "vision_settings") {
		t.Fatal("the fixture already has the column")
	}
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	if !db.Migrator().HasColumn(&entity.ForkDatasetProfile{}, "vision_settings") {
		t.Fatal("the migration did not add vision_settings")
	}
	dao := NewForkProfileDAO()
	if got, err := dao.GetVisionSettings(t.Context(), db, "kb-old"); err != nil || got != nil {
		t.Fatalf("an existing profile's settings = %v, %v; want none", got, err)
	}
	if err := dao.SetVisionSettings(t.Context(), db, "kb-old", map[string]string{"vision_quantization": "none"}); err != nil {
		t.Fatal(err)
	}
}
