//go:build integration

package route

import (
	"context"
	"strings"
	"testing"

	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// mysqlTestDB opens the integration test's database (mysqltest.Open: a
// throwaway database on the server of FORKQUERY_TEST_MYSQL_DSN, or the one
// FORKQUERY_TEST_MYSQL_DB names; never the lab's own database) and makes
// openTestDB answer it, emptied, for every case.
func mysqlTestDB(t *testing.T) *gorm.DB {
	t.Helper()
	db := mysqltest.Open(t, "forkquery_it", "")
	previous := openTestDB
	openTestDB = func(t *testing.T) *gorm.DB {
		for _, table := range seededTables {
			if db.Migrator().HasTable(table) {
				if err := db.Session(&gorm.Session{AllowGlobalUpdate: true}).Delete(table).Error; err != nil {
					t.Fatal(err)
				}
			}
		}
		return db
	}
	t.Cleanup(func() { openTestDB = previous })
	return db
}

// The whole golden suite over DBStore on MySQL: the store's SQL is the same
// on both engines, the answers too.
func TestGoldensMySQL(t *testing.T) {
	mysqlTestDB(t)
	runGoldens(t)
}

// P1m (P-RC267 U5): DBStore reads each row's vision generation on MySQL.
func TestDBStoreReadsEachRowsVisionGenerationMySQL(t *testing.T) {
	mysqlTestDB(t)
	checkStoreVisionGenerations(t, openTestDB(t))
}

// RV-2 on MySQL: api_token.user_id is nullable after AutoMigrate, and
// DBStore.APITokenUser answers the SQLite twin's cells (TestAPITokenUser).
func TestAPITokenUserMySQL(t *testing.T) {
	db := mysqlTestDB(t)
	if err := db.AutoMigrate(&entity.APIToken{}); err != nil {
		t.Fatal(err)
	}
	var columns []struct{ Field, Null string }
	if err := db.Raw("SHOW COLUMNS FROM api_token LIKE 'user_id'").Scan(&columns).Error; err != nil {
		t.Fatal(err)
	}
	if len(columns) != 1 || columns[0].Null != "YES" {
		t.Fatalf("api_token.user_id columns %+v; want one nullable column", columns)
	}
	checkAPITokenUser(t, db)
}

// RC-798 P4 on MySQL: the API key of an inactive owner answers no user.
func TestRC798P4m_APIKeyOfInactiveOwnerAnswersNoUserMySQL(t *testing.T) {
	db := mysqlTestDB(t)
	checkRC798APITokenOwner(t, db, "0", "")
}

// RC-798 C4 on MySQL: the API key of an active owner answers the owner.
func TestRC798C4m_APIKeyOfActiveOwnerAnswersTheOwnerMySQL(t *testing.T) {
	db := mysqlTestDB(t)
	checkRC798APITokenOwner(t, db, "1", "rc798-user")
}

// What MySQL does that SQLite does not, and the shell relies on.
func TestDBStoreMySQLCollation(t *testing.T) {
	db := mysqlTestDB(t)
	var collation string
	if err := db.Raw("SELECT @@collation_server").Scan(&collation).Error; err != nil {
		t.Fatal(err)
	}
	// utf8mb4_unicode_ci (the lab) pads, utf8mb4_0900_ai_ci (production) does not.
	padSpace := !strings.HasPrefix(collation, "utf8mb4_0900")
	t.Logf("collation_server %s, PAD SPACE %v", collation, padSpace)

	t.Run("upper-case dataset id", func(t *testing.T) {
		v := newT1(t, "T1 text, one dataset")
		req := requestWith(t, v, map[string]any{"dataset_ids": []string{strings.ToUpper(v.g.IDMap["KB1"])}})
		wantAnswer(t, v.shell.Serve(context.Background(), req), 200, "102", labMessage(refused(RefuseDatasetIDSpelling)))
		if len(v.worker.frames) != 0 {
			t.Errorf("worker called")
		}
	})
	t.Run("exact and upper-case spellings of one dataset", func(t *testing.T) {
		v := newT1(t, "T1 text, one dataset")
		id := v.g.IDMap["KB1"]
		req := requestWith(t, v, map[string]any{"dataset_ids": []string{id, strings.ToUpper(id)}})
		wantAnswer(t, v.shell.Serve(context.Background(), req), 200, "102", labMessage(refused(RefuseDatasetIDSpelling)))
	})
	t.Run("dataset id with a trailing space", func(t *testing.T) {
		v := newT1(t, "T1 text, one dataset")
		id := v.g.IDMap["KB1"] + " "
		resp := v.shell.Serve(context.Background(), requestWith(t, v, map[string]any{"dataset_ids": []string{id}}))
		if padSpace {
			wantAnswer(t, resp, 200, "102", labMessage(refused(RefuseDatasetIDSpelling)))
		} else {
			wantAnswer(t, resp, 200, "102", "You don't own the dataset "+id+".")
		}
	})
	t.Run("legacy id cast to the integer key", func(t *testing.T) {
		// The fork's ORM passes "7abc" through (IntegerField.adapt), MySQL compares
		// it as 7:
		// the fork resolves legacy row 7, which the lab refuses by name.
		v := newT1(t, "T1 text, one dataset")
		if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", v.g.IDMap["KB1"]).
			Update("tenant_embd_id", "7abc").Error; err != nil {
			t.Fatal(err)
		}
		wantAnswer(t, v.serve(t), 200, "102", labMessage(refused(RefuseLegacyModel)))
	})
}

// H-coll (WP17 U4, r3 and r3a): under the collation a case or trailing-space
// variant of a readable dataset id passes the dataset check (the row is read
// by the request id, the checker runs on the stored id) and the
// readable-document reads (they take the stored ids), and answers the
// spelling refusal, with and without document_ids.
func TestU4CollatedDatasetIDMySQL(t *testing.T) {
	db := mysqlTestDB(t)
	var collation string
	if err := db.Raw("SELECT @@collation_server").Scan(&collation).Error; err != nil {
		t.Fatal(err)
	}
	if strings.HasPrefix(collation, "utf8mb4_0900") {
		t.Fatalf("collation_server %s does not pad; the trailing-space cells need PAD SPACE", collation)
	}
	for _, spelling := range []struct {
		name string
		of   func(string) string
	}{{"upper case", strings.ToUpper}, {"trailing space", func(id string) string { return id + " " }}} {
		for _, docs := range []string{"no document_ids", "document_ids"} {
			t.Run(spelling.name+", "+docs, func(t *testing.T) {
				v := newT1(t, "T1 text, one dataset")
				fields := map[string]any{"dataset_ids": []string{spelling.of(v.g.IDMap["KB1"])}}
				if docs == "document_ids" {
					fields["document_ids"] = []string{v.g.IDMap["D1"]}
				}
				wantAnswer(t, v.shell.Serve(context.Background(), requestWith(t, v, fields)), 200, "102",
					labMessage(refused(RefuseDatasetIDSpelling)))
				if len(v.worker.frames) != 0 {
					t.Errorf("worker called")
				}
			})
		}
	}
}
