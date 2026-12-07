package dao

import (
	"reflect"
	"testing"

	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// B19 (P-RC267 U7): BumpVisionGeneration is a compare-and-set. At the
// expected generation it moves the row by one and leaves update_time alone;
// with a stale from (or another id) it reports false and changes nothing.
func TestBumpVisionGenerationIsACompareAndSet(t *testing.T) {
	db := setupKBTestDB(t)
	testKnowledgebase(t, db, "kb-1", 0, 0, 0)
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-1").UpdateColumns(map[string]any{
		"vision_generation": 4, "update_time": 1000}).Error; err != nil {
		t.Fatal(err)
	}
	row := func() entity.Knowledgebase {
		t.Helper()
		var kb entity.Knowledgebase
		if err := db.Where("id = ?", "kb-1").First(&kb).Error; err != nil {
			t.Fatal(err)
		}
		return kb
	}
	dao := NewKnowledgebaseDAO()
	for _, c := range []struct {
		id   string
		from int32
	}{{"kb-1", 3}, {"kb-1", 5}, {"kb-2", 4}} {
		if moved, err := dao.BumpVisionGeneration(t.Context(), db, c.id, c.from); err != nil || moved {
			t.Fatalf("bump %s from %d = %v, %v; want false", c.id, c.from, moved, err)
		}
		if kb := row(); kb.VisionGeneration != 4 {
			t.Fatalf("a stale bump moved the row to %d", kb.VisionGeneration)
		}
	}
	if moved, err := dao.BumpVisionGeneration(t.Context(), db, "kb-1", 4); err != nil || !moved {
		t.Fatalf("bump from 4 = %v, %v; want true", moved, err)
	}
	if kb := row(); kb.VisionGeneration != 5 || kb.UpdateTime == nil || *kb.UpdateTime != 1000 {
		t.Fatalf("row after the bump: generation %d, update_time %v", kb.VisionGeneration, kb.UpdateTime)
	}
}

// B19 DryRun: the statement is exactly the compare-and-set on a bound string
// id, with no update_time.
func TestBumpVisionGenerationStatementDryRun(t *testing.T) {
	db := setupKBTestDB(t)
	result := bumpVisionGeneration(t.Context(), db.Session(&gorm.Session{DryRun: true}), "kb-1", 7)
	const want = "UPDATE `knowledgebase` SET `vision_generation`=vision_generation + 1 WHERE id = ? AND vision_generation = ?"
	if sql := result.Statement.SQL.String(); sql != want {
		t.Fatalf("SQL = %s\nwant  %s", sql, want)
	}
	if !reflect.DeepEqual(result.Statement.Vars, []any{"kb-1", int32(7)}) {
		t.Fatalf("vars = %#v", result.Statement.Vars)
	}
}
