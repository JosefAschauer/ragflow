package route

import (
	"context"
	"testing"

	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// checkRC798APITokenOwner is RC-798 on db (P4m/C4m run it on MySQL): an API
// token resolves through DBStore and Authenticate to its owner only while the
// owner is active. The inactive owner keeps a valid status and a non-empty
// access_token, so only the is_active condition can refuse it.
func checkRC798APITokenOwner(t *testing.T, db *gorm.DB, isActive, want string) {
	t.Helper()
	if err := db.AutoMigrate(&entity.User{}, &entity.APIToken{}); err != nil {
		t.Fatal(err)
	}
	for _, table := range []any{&entity.User{}, &entity.APIToken{}} {
		if err := db.Session(&gorm.Session{AllowGlobalUpdate: true}).Delete(table).Error; err != nil {
			t.Fatal(err)
		}
	}
	status, userID := string(entity.StatusValid), "rc798-user"
	access := "rc798-live-access-token-0123456789"
	for _, row := range []any{
		&entity.User{ID: userID, Email: "rc798@example.com", Nickname: "RC798", AccessToken: &access, IsActive: isActive, Status: &status},
		&entity.APIToken{TenantID: "rc798-tenant", UserID: &userID, Token: "rc798-api-key"},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatalf("seed %T: %v", row, err)
		}
	}
	var stored []string
	if err := db.Model(&entity.User{}).Where("id = ?", userID).Pluck("is_active", &stored).Error; err != nil || len(stored) != 1 || stored[0] != isActive {
		t.Fatalf("seeded is_active %v (%v), want %q", stored, err, isActive)
	}
	got := Authenticate(context.Background(), DBStore{DB: db}, fixedSecret("rc798-secret"), "Bearer rc798-api-key")
	if got != want {
		t.Fatalf("Authenticate(API key of an owner with is_active=%q) = %q, want %q", isActive, got, want)
	}
}

func TestRC798P4_APIKeyOfInactiveOwnerAnswersNoUser(t *testing.T) {
	checkRC798APITokenOwner(t, openTestDB(t), "0", "")
}

func TestRC798C4_APIKeyOfActiveOwnerAnswersTheOwner(t *testing.T) {
	checkRC798APITokenOwner(t, openTestDB(t), "1", "rc798-user")
}
