//go:build integration

package route

import (
	"context"
	"os"
	"strings"
	"testing"

	"ragflow/internal/entity"

	"gorm.io/driver/mysql"
	"gorm.io/gorm"
	"gorm.io/gorm/logger"
)

// mysqlTestDB opens a fresh database on the MySQL server of
// FORKQUERY_TEST_MYSQL_DSN (a server DSN ending in "/", the lab's image and
// server flags; never the lab's own database) and makes openTestDB answer it,
// emptied, for every case.
func mysqlTestDB(t *testing.T) *gorm.DB {
	t.Helper()
	dsn := os.Getenv("FORKQUERY_TEST_MYSQL_DSN")
	if dsn == "" {
		t.Skip("FORKQUERY_TEST_MYSQL_DSN is not set")
	}
	config := &gorm.Config{TranslateError: true, Logger: logger.Default.LogMode(logger.Silent)}
	server, err := gorm.Open(mysql.Open(dsn), config)
	if err != nil {
		t.Fatal(err)
	}
	if err := server.Exec("CREATE DATABASE forkquery_it").Error; err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { server.Exec("DROP DATABASE forkquery_it") })
	db, err := gorm.Open(mysql.Open(dsn+"forkquery_it?charset=utf8mb4&parseTime=True"), config)
	if err != nil {
		t.Fatal(err)
	}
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
		// peewee passes "7abc" through (IntegerField.adapt), MySQL compares it as 7:
		// the fork resolves legacy row 7, which the lab refuses by name.
		v := newT1(t, "T1 text, one dataset")
		if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", v.g.IDMap["KB1"]).
			Update("tenant_embd_id", "7abc").Error; err != nil {
			t.Fatal(err)
		}
		wantAnswer(t, v.serve(t), 200, "102", labMessage(refused(RefuseLegacyModel)))
	})
}
