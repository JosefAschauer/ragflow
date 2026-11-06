package locktest

import (
	"fmt"
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
	"gorm.io/gorm/logger"
)

type row struct {
	ID   string `gorm:"primaryKey"`
	Note string
}

func recorderDB(t *testing.T) *gorm.DB {
	t.Helper()
	db, err := gorm.Open(sqlite.Open(fmt.Sprintf("file:%s?mode=memory&cache=shared", t.Name())),
		&gorm.Config{Logger: logger.Discard})
	if err != nil {
		t.Fatal(err)
	}
	for _, table := range []string{"document", "ingestion_task", "knowledgebase", "fork_dataset_profile", "task"} {
		if err := db.Table(table).AutoMigrate(&row{}); err != nil {
			t.Fatal(err)
		}
	}
	return db
}

// TestRecorderGroupsByTransaction pins the recorder's transaction grouping
// (lock-order design B.4): autocommit statements and plain reads lock
// nothing across statements and are dropped; each transaction's locking
// statements form their own sequence, in the order the transactions first
// locked a ranked row; a locking read counts.
func TestRecorderGroupsByTransaction(t *testing.T) {
	db := recorderDB(t)
	rec := Record(t, db)
	if err := db.Table("document").Create(&row{ID: "autocommit"}).Error; err != nil {
		t.Fatal(err)
	}
	var autocommit []row
	if err := db.Table("document").Clauses(clause.Locking{Strength: "UPDATE"}).Find(&autocommit).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Transaction(func(tx *gorm.DB) error {
		var rows []row
		if err := tx.Table("task").Find(&rows).Error; err != nil {
			return err
		}
		if err := tx.Table("document").Clauses(clause.Locking{Strength: "UPDATE"}).Find(&rows).Error; err != nil {
			return err
		}
		if err := tx.Table("ingestion_task").Create(&row{ID: "t"}).Error; err != nil {
			return err
		}
		return tx.Table("knowledgebase").Create(&row{ID: "k"}).Error
	}); err != nil {
		t.Fatal(err)
	}
	if err := db.Transaction(func(tx *gorm.DB) error {
		return tx.Table("task").Create(&row{ID: "m"}).Error
	}); err != nil {
		t.Fatal(err)
	}
	rec.AssertSequences(t, []string{"document", "ingestion_task", "knowledgebase"}, []string{"task"})
	rec.Reset()
	rec.AssertSequence(t)
}

// TestRecorderFirstTouchesDropTheRetouch pins AssertFirstTouches: a table the
// transaction locked before is not recorded again.
func TestRecorderFirstTouchesDropTheRetouch(t *testing.T) {
	db := recorderDB(t)
	rec := Record(t, db)
	if err := db.Transaction(func(tx *gorm.DB) error {
		for i, table := range []string{"knowledgebase", "fork_dataset_profile", "task", "fork_dataset_profile"} {
			if err := tx.Table(table).Create(&row{ID: fmt.Sprint(i)}).Error; err != nil {
				return err
			}
		}
		return nil
	}); err != nil {
		t.Fatal(err)
	}
	rec.AssertFirstTouches(t, []string{"knowledgebase", "fork_dataset_profile", "task"})
}
