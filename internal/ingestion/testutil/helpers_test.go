package testutil

import (
	"testing"

	"ragflow/internal/entity"
)

// TestSetupTestDBGivesEveryCallItsOwnDatabase pins that a second SetupTestDB
// call under the same test name (a -count>1 rerun) starts empty.
func TestSetupTestDBGivesEveryCallItsOwnDatabase(t *testing.T) {
	first := SetupTestDB(t, &entity.Tenant{})
	if err := first.Create(&entity.Tenant{ID: "tenant-1"}).Error; err != nil {
		t.Fatalf("create tenant: %v", err)
	}
	second := SetupTestDB(t, &entity.Tenant{})
	var count int64
	if err := second.Model(&entity.Tenant{}).Count(&count).Error; err != nil {
		t.Fatalf("count tenants: %v", err)
	}
	if count != 0 {
		t.Fatalf("second database holds %d tenant rows of the first", count)
	}
	if err := second.Create(&entity.Tenant{ID: "tenant-1"}).Error; err != nil {
		t.Fatalf("create tenant in the second database: %v", err)
	}
}
