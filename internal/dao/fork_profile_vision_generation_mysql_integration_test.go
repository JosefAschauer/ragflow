//go:build integration

package dao

import (
	"testing"

	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// MySQL halves of P1 and P2 (P-RC267 U3): the joined snapshot reads on the
// lab's server. They run through docker/go-lab-mysql-it.sh.

func visionGenerationReadsMySQL(t *testing.T, database string) *gorm.DB {
	t.Helper()
	db := mysqltest.Open(t, database, "&loc=Local")
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}, &entity.Knowledgebase{}); err != nil {
		t.Fatal(err)
	}
	return db
}

func TestForkProfileGetWithVisionGenerationOnMySQL(t *testing.T) {
	checkGetWithVisionGeneration(t, visionGenerationReadsMySQL(t, "rc267_u3_p1"))
}

func TestForkProfileGenerationsOnMySQL(t *testing.T) {
	checkGenerations(t, visionGenerationReadsMySQL(t, "rc267_u3_p2"))
}

func TestForkProfileVisionConvergeRowOnMySQL(t *testing.T) {
	checkVisionConvergeRow(t, visionGenerationReadsMySQL(t, "rc267_u8_b16"))
}
