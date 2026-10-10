package dao

import (
	"errors"
	"reflect"
	"testing"

	"ragflow/internal/entity"

	"gorm.io/gorm"
)

func setRawDocumentConfig(t *testing.T, db *gorm.DB, docID, text string) {
	t.Helper()
	if err := db.Create(&entity.ForkDocumentConfig{DocID: docID, KbID: "kb-1"}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("UPDATE fork_document_config SET parser_config = ?, update_time = 1 WHERE doc_id = ?", text, docID).Error; err != nil {
		t.Fatal(err)
	}
}

func documentConfigUpdateTime(t *testing.T, db *gorm.DB, docID string) int64 {
	t.Helper()
	var times []int64
	if err := db.Table("fork_document_config").Where("doc_id = ?", docID).Pluck("update_time", &times).Error; err != nil || len(times) != 1 {
		t.Fatalf("update_time of %s: %v %v", docID, times, err)
	}
	return times[0]
}

// TestUpdateDocumentConfigMergesIntoTheExistingRow pins the document-row
// writer of Gate F F-e (the PATCH, apply_kb): it reads the row FOR UPDATE with
// number tokens kept, stores apply's full result, writes nothing when apply
// declines or returns the same config, and refuses a document without a row
// without creating one (no partial row, F2).
func TestUpdateDocumentConfigMergesIntoTheExistingRow(t *testing.T) {
	db := setupForkSettingsDB(t)
	ctx := t.Context()
	profiles := NewForkProfileDAO()
	setRawDocumentConfig(t, db, "doc-1", `{"a": 2.0, "keep": 1}`)
	locks := recordLocks(t, db, "fork_document_config")

	var seen map[string]any
	after, err := profiles.UpdateDocumentConfig(ctx, db, "doc-1", func(_ *gorm.DB, stored map[string]any) (map[string]any, bool, error) {
		seen = stored
		return map[string]any{"a": stored["a"], "keep": stored["keep"], "b": "new"}, true, nil
	})
	if err != nil {
		t.Fatal(err)
	}
	locked := append([]bool(nil), locks.locked...)
	if text, _ := rawConfig(t, db, "fork_document_config", "doc_id", "doc-1"); text != `{"a":2.0,"b":"new","keep":1}` {
		t.Fatalf("row = %s", text)
	}
	if after["b"] != "new" || !reflect.DeepEqual(locked, []bool{true}) || seen["a"] == nil {
		t.Fatalf("after = %v, locked = %v, seen = %v", after, locked, seen)
	}

	if err := db.Exec("UPDATE fork_document_config SET update_time = 1 WHERE doc_id = ?", "doc-1").Error; err != nil {
		t.Fatal(err)
	}
	for name, apply := range map[string]func(*gorm.DB, map[string]any) (map[string]any, bool, error){
		"declined": func(*gorm.DB, map[string]any) (map[string]any, bool, error) {
			return map[string]any{"x": 1}, false, nil
		},
		"same config": func(_ *gorm.DB, stored map[string]any) (map[string]any, bool, error) { return stored, true, nil },
	} {
		if _, err := profiles.UpdateDocumentConfig(ctx, db, "doc-1", apply); err != nil {
			t.Fatalf("%s: %v", name, err)
		}
		if documentConfigUpdateTime(t, db, "doc-1") != 1 {
			t.Fatalf("%s: the row was rewritten", name)
		}
	}

	applyErr := errors.New("refused")
	if _, err := profiles.UpdateDocumentConfig(ctx, db, "doc-1", func(*gorm.DB, map[string]any) (map[string]any, bool, error) {
		return map[string]any{"y": 1}, true, applyErr
	}); !errors.Is(err, applyErr) {
		t.Fatalf("apply error = %v", err)
	}

	called := false
	if _, err := profiles.UpdateDocumentConfig(ctx, db, "doc-none", func(*gorm.DB, map[string]any) (map[string]any, bool, error) {
		called = true
		return map[string]any{"z": 1}, true, nil
	}); !errors.Is(err, ErrNoDocumentConfig) || called {
		t.Fatalf("missing row = %v (apply called %v)", err, called)
	}
	if _, found := rawConfig(t, db, "fork_document_config", "doc_id", "doc-none"); found {
		t.Fatal("a row was created for a document without one")
	}
}
