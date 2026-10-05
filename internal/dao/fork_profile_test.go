package dao

import (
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
