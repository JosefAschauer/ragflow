package route

import (
	"context"
	"testing"

	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// checkAPITokenUser is RV-2 on db (TestAPITokenUserMySQL on MySQL): an
// api_token row whose user_id is NULL or the empty string names no user, a row
// with a user id names that user, and an unknown token names none; none of
// them is an error.
func checkAPITokenUser(t *testing.T, db *gorm.DB) {
	t.Helper()
	if err := db.AutoMigrate(&entity.APIToken{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Session(&gorm.Session{AllowGlobalUpdate: true}).Delete(&entity.APIToken{}).Error; err != nil {
		t.Fatal(err)
	}
	user, empty := "user-1", ""
	for _, row := range []entity.APIToken{
		{TenantID: "tenant-1", Token: "token-null", UserID: &user},
		{TenantID: "tenant-1", Token: "token-empty", UserID: &empty},
		{TenantID: "tenant-1", Token: "token-user", UserID: &user},
	} {
		if err := db.Create(&row).Error; err != nil {
			t.Fatalf("seed %s: %v", row.Token, err)
		}
	}
	if err := db.Exec("UPDATE api_token SET user_id = NULL WHERE token = ?", "token-null").Error; err != nil {
		t.Fatal(err)
	}
	for _, check := range []struct{ token, where string }{
		{"token-null", "user_id IS NULL"},
		{"token-empty", "user_id = ''"},
	} {
		var n int64
		if err := db.Raw("SELECT COUNT(*) FROM api_token WHERE token = ? AND "+check.where, check.token).Scan(&n).Error; err != nil || n != 1 {
			t.Fatalf("seeded %s: %d rows with %s (%v); want 1", check.token, n, check.where, err)
		}
	}
	store := DBStore{DB: db}
	for _, c := range []struct {
		name, token, wantID string
		wantFound           bool
	}{
		{"NULL user_id", "token-null", "", false},
		{"empty user_id", "token-empty", "", false},
		{"user id", "token-user", "user-1", true},
		{"unknown token", "token-unknown", "", false},
	} {
		t.Run(c.name, func(t *testing.T) {
			id, found, err := store.APITokenUser(context.Background(), c.token)
			if err != nil || found != c.wantFound || id != c.wantID {
				t.Fatalf("APITokenUser(%q) = %q, %v, %v; want %q, %v, no error", c.token, id, found, err, c.wantID, c.wantFound)
			}
		})
	}
}

// RV-2: DBStore.APITokenUser on SQLite.
func TestAPITokenUser(t *testing.T) {
	checkAPITokenUser(t, openTestDB(t))
}
