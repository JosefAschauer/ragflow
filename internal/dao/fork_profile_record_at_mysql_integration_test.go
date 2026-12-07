//go:build integration

package dao

import (
	"fmt"
	"strings"
	"testing"

	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
)

// P23b (P-RC267 U9 §8): the same settings recorded twice at the run's
// generation succeed on MySQL, which reports 0 affected rows for an unchanged
// value; and §9's binding, the EXPLAIN of the record's locking read. They run
// through docker/go-lab-mysql-it.sh.

func TestRecordVisionSettingsAtSameValueOnMySQL(t *testing.T) {
	db := mysqltest.Open(t, "rc267_u9_p23b", "&loc=Local")
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	checkRecordAtSameValue(t, db)
}

func TestRecordVisionSettingsAtExplainOnMySQL(t *testing.T) {
	db := mysqltest.Open(t, "rc267_u9_p23x", "&loc=Local")
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	if err := NewForkProfileDAO().Create(t.Context(), db, &entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1, SettingsGeneration: 6}); err != nil {
		t.Fatal(err)
	}
	const read = "SELECT `settings_generation` FROM `fork_dataset_profile` WHERE kb_id = ? LIMIT ? FOR UPDATE"
	for _, kbID := range []string{"kb-1", "kb-absent"} {
		rows, err := db.Raw("EXPLAIN "+read, kbID, 1).Rows()
		if err != nil {
			t.Fatal(err)
		}
		columns, _ := rows.Columns()
		var out []string
		for rows.Next() {
			values := make([]any, len(columns))
			pointers := make([]any, len(columns))
			for i := range values {
				pointers[i] = &values[i]
			}
			if err := rows.Scan(pointers...); err != nil {
				t.Fatal(err)
			}
			for i, column := range columns {
				value := values[i]
				if b, ok := value.([]byte); ok {
					value = string(b)
				}
				out = append(out, fmt.Sprintf("%s=%v", column, value))
			}
		}
		_ = rows.Close()
		row := strings.Join(out, " ")
		t.Logf("EXPLAIN %s [%s]: %s", read, kbID, row)
		if kbID == "kb-1" && (!strings.Contains(row, "type=const") || !strings.Contains(row, "key=PRIMARY")) {
			t.Fatalf("EXPLAIN [%s]: %s; want a const read on PRIMARY", kbID, row)
		}
	}
}
