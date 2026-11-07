package dao

import (
	"errors"
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/entity"
)

// TestTenantProviderByNameReadsTheOwnersProvider pins the lab's tenant provider
// rule since providers are per user (#21740): the tenant owner's provider; a
// member's provider of the same name is not the tenant's; a tenant without an
// owner row falls back to user_id = tenant_id (GetOwnerByTenantID).
func TestTenantProviderByNameReadsTheOwnersProvider(t *testing.T) {
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.UserTenant{}, &entity.TenantModelProvider{}); err != nil {
		t.Fatal(err)
	}
	status := entity.TenantMembershipStatusJoined
	for _, row := range []any{
		&entity.UserTenant{ID: "ut1", UserID: "owner-1", TenantID: "t1", Role: "owner", InvitedBy: "owner-1", Status: &status},
		&entity.UserTenant{ID: "ut2", UserID: "member-1", TenantID: "t1", Role: "normal", InvitedBy: "owner-1", Status: &status},
		&entity.TenantModelProvider{ID: "p-member", ProviderName: "HuggingFace", TenantID: "t1", UserID: "member-1"},
		&entity.TenantModelProvider{ID: "p-owner", ProviderName: "HuggingFace", TenantID: "t1", UserID: "owner-1"},
		&entity.TenantModelProvider{ID: "p-t2", ProviderName: "HuggingFace", TenantID: "t2", UserID: "t2"},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	got, err := TenantProviderByName(t.Context(), db, "t1", "HuggingFace")
	if err != nil || got.ID != "p-owner" {
		t.Fatalf("t1 provider = %+v, %v; want the owner's p-owner", got, err)
	}
	got, err = TenantProviderByName(t.Context(), db, "t2", "HuggingFace")
	if err != nil || got.ID != "p-t2" {
		t.Fatalf("t2 (no owner row) provider = %+v, %v; want p-t2", got, err)
	}
	if _, err := TenantProviderByName(t.Context(), db, "t1", "OpenAI"); !errors.Is(err, gorm.ErrRecordNotFound) {
		t.Fatalf("unknown provider err = %v; want record not found", err)
	}
}
